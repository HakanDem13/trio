"""Core logic: snapshots, agent invocation, output parsing and metrics.

Kept free of MCP imports so it can be tested and reused directly.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from .profiles import Profile, get_profile, load_profiles, profiles_path

# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #

EXTRA_PATH_DIRS = [
    "~/.local/bin",          # agy installer default, Claude native installer
    "/opt/homebrew/bin",     # Homebrew on Apple silicon
    "/usr/local/bin",
    "~/.claude/local",
    "~/.npm-global/bin",
    "~/.bun/bin",
]

# Directories never copied into a non-git snapshot.
COPY_IGNORE = {
    ".git", ".gradle", "build", "node_modules", ".idea", ".venv", "venv",
    "__pycache__", ".peers", ".cxx", ".externalNativeBuild", "dist", "out",
}

AGENT_NAMES = ("claude", "gemini")


def _env_bool(name: str, default: bool) -> bool:
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() not in {"0", "false", "no", "off", ""}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass
class Settings:
    claude_bin: str | None = None
    agy_bin: str | None = None
    claude_model: str | None = "sonnet"
    agy_model: str | None = None
    agy_effort: str | None = None
    agy_sandbox: bool = True
    claude_extra_args: list[str] = field(default_factory=list)
    agy_extra_args: list[str] = field(default_factory=list)
    timeout_seconds: int = 600
    max_brief_words: int = 600
    max_text_chars: int = 4000
    snapshot_root: str | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            claude_bin=os.environ.get("PEERS_CLAUDE_BIN") or None,
            agy_bin=os.environ.get("PEERS_AGY_BIN") or None,
            claude_model=os.environ.get("PEERS_CLAUDE_MODEL", "sonnet") or None,
            agy_model=os.environ.get("PEERS_AGY_MODEL") or None,
            agy_effort=os.environ.get("PEERS_AGY_EFFORT") or None,
            agy_sandbox=_env_bool("PEERS_AGY_SANDBOX", True),
            claude_extra_args=shlex.split(os.environ.get("PEERS_CLAUDE_ARGS", "")),
            agy_extra_args=shlex.split(os.environ.get("PEERS_AGY_ARGS", "")),
            timeout_seconds=_env_int("PEERS_TIMEOUT_SECONDS", 600),
            max_brief_words=_env_int("PEERS_MAX_BRIEF_WORDS", 600),
            max_text_chars=_env_int("PEERS_MAX_TEXT_CHARS", 4000),
            snapshot_root=os.environ.get("PEERS_SNAPSHOT_ROOT") or None,
        )


def child_env() -> dict[str, str]:
    """Environment for the CLIs: inherit, make sure HOME and a useful PATH exist."""
    env = dict(os.environ)
    if not env.get("HOME"):
        env["HOME"] = str(Path("~").expanduser())
    parts = env.get("PATH", "").split(os.pathsep) if env.get("PATH") else []
    for d in EXTRA_PATH_DIRS:
        p = str(Path(d).expanduser())
        if p not in parts:
            parts.append(p)
    env["PATH"] = os.pathsep.join(parts)
    return env


def resolve_bin(explicit: str | None, name: str) -> str | None:
    if explicit:
        p = Path(explicit).expanduser()
        return str(p) if p.exists() else None
    return shutil.which(name, path=child_env()["PATH"])


# --------------------------------------------------------------------------- #
# Prompt and schema
# --------------------------------------------------------------------------- #

def response_schema(max_items: int) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "summary": {"type": "string", "description": "2-3 sentences"},
            "recommendations": {
                "type": "array",
                "maxItems": max_items,
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "detail": {"type": "string"},
                        "priority": {"type": "string", "enum": ["high", "medium", "low"]},
                        "files": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["title", "detail", "priority"],
                },
            },
            "risks": {"type": "array", "maxItems": 3, "items": {"type": "string"}},
            "open_questions": {"type": "array", "maxItems": 3, "items": {"type": "string"}},
        },
        "required": ["summary", "recommendations"],
    }


LANG_NAMES = {"tr": "Turkish", "en": "English", "de": "German"}


def build_prompt(role: str, brief: str, files: list[str], max_items: int,
                 max_words: int, language: str, project_context: str = "") -> str:
    lang = LANG_NAMES.get(language, language)
    file_block = "\n".join(f"- {f}" for f in files) if files else "- (none listed; look only at what the brief needs)"
    ctx = f"Project context:\n{project_context.strip()}\n\n" if project_context.strip() else ""
    return (
        f"Your role: {role}\n\n"
        "You are a READ-ONLY advisor to a lead agent that owns all code changes.\n"
        "Rules:\n"
        "- Do not create, modify, move or delete any file. Do not run commands that change state "
        "(no installs, builds that write files, git commits, formatting).\n"
        "- Read only the files listed below, plus at most a few directly related files if essential.\n"
        f"- Return at most {max_items} recommendations, each detail at most {max_words} words, "
        "ordered by priority. No preamble.\n"
        "- Answer in the requested JSON structure: summary, recommendations[title, detail, priority, files], "
        "risks, open_questions.\n"
        f"- Write the text fields in {lang}.\n\n"
        f"{ctx}"
        f"Relevant files (paths relative to the working directory):\n{file_block}\n\n"
        f"Brief from the lead agent:\n{brief.strip()}\n"
    )


# --------------------------------------------------------------------------- #
# Snapshots
# --------------------------------------------------------------------------- #

def _run(cmd: list[str], cwd: str | Path, check: bool = True) -> str:
    res = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True)
    if check and res.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed: {res.stderr.strip()}")
    return res.stdout


_GIT_LOCK = threading.Lock()


def _git_retry(cmd: list[str], cwd: str | Path, tries: int = 8) -> str:
    """Run a git command; retry with backoff on failure (e.g. a .lock held by another git
    process; `git stash create` fails on a lock with an empty stderr). Never fails silently."""
    delay = 0.1
    last = ""
    for _ in range(tries):
        res = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True)
        if res.returncode == 0:
            return res.stdout
        last = res.stderr.strip() or f"exit code {res.returncode}"
        time.sleep(delay)
        delay = min(delay * 2, 2.0)
    raise RuntimeError(f"{' '.join(cmd)} failed after {tries} attempts: {last}")


def is_git_repo(path: Path) -> bool:
    res = subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=str(path),
                         capture_output=True, text=True)
    return res.returncode == 0 and res.stdout.strip() == "true"


def manifest(root: Path) -> dict[str, str]:
    """Content hash of every file in the snapshot (excluding .git)."""
    out: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for fn in filenames:
            p = Path(dirpath) / fn
            rel = str(p.relative_to(root))
            if rel == ".git":
                continue
            try:
                h = hashlib.sha1()
                with open(p, "rb") as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        h.update(chunk)
                out[rel] = h.hexdigest()
            except OSError:
                out[rel] = "unreadable"
    return out


def diff_manifest(before: dict[str, str], after: dict[str, str]) -> list[str]:
    changed = []
    for k in sorted(set(before) | set(after)):
        if before.get(k) != after.get(k):
            state = "added" if k not in before else "deleted" if k not in after else "modified"
            changed.append(f"{state}: {k}")
    return changed


@dataclass
class Snapshot:
    path: Path
    repo: Path
    kind: str  # "git-worktree" or "copy"
    base: str

    def cleanup(self) -> None:
        if self.kind == "git-worktree":
            with _GIT_LOCK:
                try:
                    _git_retry(["git", "worktree", "remove", "--force", str(self.path)], self.repo)
                except RuntimeError:
                    pass
                shutil.rmtree(self.path, ignore_errors=True)
                try:
                    _git_retry(["git", "worktree", "prune"], self.repo)
                except RuntimeError:
                    pass
        shutil.rmtree(self.path, ignore_errors=True)


def make_snapshot(repo: Path, root: str | None = None) -> Snapshot:
    """Copy of the working tree (tracked changes + untracked, non-ignored files) in a temp dir."""
    base_dir = Path(root).expanduser() if root else Path(tempfile.gettempdir()) / "peers-mcp"
    base_dir.mkdir(parents=True, exist_ok=True)
    target = Path(tempfile.mkdtemp(prefix="snap-", dir=base_dir))

    has_commit = is_git_repo(repo) and subprocess.run(
        ["git", "rev-parse", "--verify", "-q", "HEAD"], cwd=str(repo), capture_output=True).returncode == 0
    if has_commit:
        top = Path(_run(["git", "rev-parse", "--show-toplevel"], repo).strip())
        shutil.rmtree(target)  # worktree add wants a non-existing (or empty) dir
        # Git operations that touch .git (index refresh, worktree registry) must not run
        # concurrently: parallel agents would fight over .git/index.lock. Serialize them
        # and retry while another process (e.g. the user's own git) holds the lock.
        with _GIT_LOCK:
            # `git stash create` makes a commit object of the dirty working tree without
            # touching the stash list or the working tree; empty output means clean.
            sha = _git_retry(["git", "stash", "create"], top).strip()
            if not sha:
                sha = _git_retry(["git", "rev-parse", "HEAD"], top).strip()
            _git_retry(["git", "worktree", "add", "--detach", str(target), sha], top)
            untracked = _git_retry(["git", "ls-files", "--others", "--exclude-standard", "-z"], top)
        for rel in filter(None, untracked.split("\0")):
            src = top / rel
            if src.is_file():
                dst = target / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
        # If repo_path was a subdirectory, keep working in the same subdirectory.
        sub = repo.resolve().relative_to(top.resolve())
        snap = Snapshot(path=target, repo=top, kind="git-worktree", base=sha)
        snap.workdir = target / sub  # type: ignore[attr-defined]
        return snap

    shutil.rmtree(target)
    shutil.copytree(repo, target, ignore=shutil.ignore_patterns(*COPY_IGNORE), symlinks=True)
    snap = Snapshot(path=target, repo=repo, kind="copy", base="(not a git repo)")
    snap.workdir = target  # type: ignore[attr-defined]
    return snap


# --------------------------------------------------------------------------- #
# Running the CLIs
# --------------------------------------------------------------------------- #

def claude_cmd(bin_: str, prompt: str, schema: dict, s: Settings) -> list[str]:
    cmd = [bin_, "-p", prompt,
           "--permission-mode", "plan",
           "--permission-prompts", "none",
           "--output-format", "json",
           "--json-schema", json.dumps(schema)]
    if s.claude_model:
        cmd += ["--model", s.claude_model]
    return cmd + s.claude_extra_args


def agy_cmd(bin_: str, prompt: str, schema: dict, s: Settings) -> list[str]:
    cmd = [bin_, "-p", prompt,
           "--mode", "plan",
           "--output-format", "json",
           "--json-schema", json.dumps(schema)]
    if s.agy_sandbox:
        cmd.append("--sandbox")
    if s.agy_model:
        cmd += ["--model", s.agy_model]
    if s.agy_effort:
        cmd += ["--effort", s.agy_effort]
    return cmd + s.agy_extra_args


async def run_process(cmd: list[str], cwd: Path, timeout: int) -> tuple[int | None, str, str, bool]:
    """Returns (returncode, stdout, stderr, timed_out). Kills the whole process group on timeout."""
    proc = await asyncio.create_subprocess_exec(
        *cmd, cwd=str(cwd), env=child_env(),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        return proc.returncode, out.decode(errors="replace"), err.decode(errors="replace"), False
    except asyncio.CancelledError:
        # The caller was cancelled (e.g. the user pressed Cancel): don't leave the CLI running.
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        raise
    except asyncio.TimeoutError:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            await asyncio.sleep(2)
            if proc.returncode is None:
                os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout=5)
        except Exception:  # noqa: BLE001
            out, err = b"", b""
        return None, out.decode(errors="replace"), err.decode(errors="replace"), True


def parse_json_output(stdout: str) -> dict | None:
    text = stdout.strip()
    if not text:
        return None
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        pass
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                continue
    return None


_FENCE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.S)


def extract_structured(text: str | None) -> dict | None:
    """Fallback when the CLI returned no structured_output: find a JSON object in the text."""
    if not text:
        return None
    m = _FENCE.search(text)
    candidates = [m.group(1)] if m else []
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start:end + 1])
    for c in candidates:
        try:
            obj = json.loads(c)
            if isinstance(obj, dict) and "recommendations" in obj:
                return obj
        except json.JSONDecodeError:
            continue
    return None


def _num(d: dict, *keys: str) -> int:
    for k in keys:
        v = d.get(k)
        if isinstance(v, (int, float)):
            return int(v)
    return 0


def normalize_usage(agent: str, raw: dict | None) -> dict[str, int]:
    raw = raw or {}
    if agent == "claude":
        u = {
            "input": _num(raw, "input_tokens"),
            "output": _num(raw, "output_tokens"),
            "cache_read": _num(raw, "cache_read_input_tokens"),
            "cache_write": _num(raw, "cache_creation_input_tokens"),
            "thinking": 0,
        }
        u["total"] = u["input"] + u["output"] + u["cache_read"] + u["cache_write"]
    else:
        u = {
            "input": _num(raw, "input_tokens"),
            "output": _num(raw, "output_tokens"),
            "cache_read": _num(raw, "cache_read_tokens"),
            "cache_write": 0,
            "thinking": _num(raw, "thinking_tokens"),
        }
        u["total"] = _num(raw, "total_tokens") or (u["input"] + u["output"] + u["thinking"] + u["cache_read"])
    return u


def interpret(agent: str, rc: int | None, stdout: str, stderr: str, timed_out: bool,
              max_text_chars: int) -> dict[str, Any]:
    data = parse_json_output(stdout)
    res: dict[str, Any] = {"ok": False}
    if timed_out:
        res["error"] = "timeout"
    if data is None:
        res.setdefault("error", f"no JSON on stdout (exit code {rc})")
        if stdout.strip():
            res["text"] = stdout.strip()[:max_text_chars]
        res["stderr_tail"] = stderr.strip()[-1500:]
        return res

    if agent == "claude":
        res["id"] = data.get("session_id")
        text = data.get("result")
        is_error = bool(data.get("is_error")) or data.get("subtype") not in (None, "success")
        res["cost_usd_estimate"] = data.get("total_cost_usd")
        res["num_turns"] = data.get("num_turns")
        if isinstance(data.get("duration_ms"), (int, float)):
            res["cli_duration_seconds"] = round(data["duration_ms"] / 1000, 2)
        denials = data.get("permission_denials")
    else:
        res["id"] = data.get("conversation_id")
        text = data.get("response")
        status = str(data.get("status", "")).upper()
        is_error = bool(data.get("error")) or (status not in ("", "SUCCESS"))
        res["status"] = data.get("status")
        if isinstance(data.get("duration_seconds"), (int, float)):
            res["cli_duration_seconds"] = round(float(data["duration_seconds"]), 2)
        res["num_turns"] = data.get("num_turns")
        denials = data.get("denied_actions")
        if data.get("error"):
            res["error"] = str(data.get("error"))[:1000]

    res["usage"] = normalize_usage(agent, data.get("usage"))
    if denials:
        res["denied_actions"] = denials if isinstance(denials, list) else [denials]

    structured = data.get("structured_output")
    if not isinstance(structured, dict):
        structured = extract_structured(text if isinstance(text, str) else None)
        if structured is not None:
            res["parsed_from_text"] = True
    if structured is not None:
        res["result"] = structured
    elif isinstance(text, str) and text.strip():
        res["text"] = text.strip()[:max_text_chars]

    if is_error and "error" not in res:
        res["error"] = (text or "CLI reported an error")[:1000] if isinstance(text, str) else "CLI reported an error"
    res["ok"] = not is_error and not timed_out and ("result" in res or "text" in res)
    if not res["ok"]:
        res["stderr_tail"] = stderr.strip()[-1500:]
    return res


@dataclass
class PeerRequest:
    repo_path: str
    brief: str
    files: list[str] = field(default_factory=list)
    agents: list[str] = field(default_factory=lambda: list(AGENT_NAMES))
    profile: str = "default"
    project_context: str = ""
    # None = take the value from the profile.
    claude_role: str | None = None
    gemini_role: str | None = None
    max_items: int | None = None
    max_words_per_item: int | None = None
    language: str | None = None
    timeout_seconds: int | None = None
    label: str = ""
    # Optional per-agent briefs ({"claude": "...", "gemini": "..."}); fall back to `brief`.
    briefs: dict[str, str] = field(default_factory=dict)


def resolve_request(req: PeerRequest) -> tuple[PeerRequest | None, Profile | None, str | None]:
    """Fill unset fields from the named profile."""
    prof, err = get_profile(req.profile)
    if prof is None:
        return None, None, err
    r = replace(
        req,
        claude_role=req.claude_role or prof.claude_role,
        gemini_role=req.gemini_role or prof.gemini_role,
        max_items=req.max_items or prof.max_items,
        max_words_per_item=req.max_words_per_item or prof.max_words_per_item,
        language=req.language or prof.language,
    )
    return r, prof, None


async def run_agent(agent: str, req: PeerRequest, s: Settings, schema: dict, repo: Path) -> dict[str, Any]:
    bin_ = resolve_bin(s.claude_bin if agent == "claude" else s.agy_bin,
                       "claude" if agent == "claude" else "agy")
    if not bin_:
        return {"ok": False, "error": f"{'claude' if agent == 'claude' else 'agy'} binary not found; "
                "set PEERS_CLAUDE_BIN / PEERS_AGY_BIN or fix PATH", "duration_seconds": 0}
    role = req.claude_role if agent == "claude" else req.gemini_role
    brief = req.briefs.get(agent) or req.brief
    prompt = build_prompt(role or "", brief, req.files, req.max_items or 5, req.max_words_per_item or 40,
                          req.language or "tr", req.project_context)
    timeout = req.timeout_seconds or s.timeout_seconds

    t0 = time.monotonic()
    snap = None
    try:
        snap = await asyncio.to_thread(make_snapshot, repo, s.snapshot_root)
        workdir: Path = snap.workdir  # type: ignore[attr-defined]
        before = await asyncio.to_thread(manifest, snap.path)
        cmd = (claude_cmd if agent == "claude" else agy_cmd)(bin_, prompt, schema, s)
        started = time.time()
        rc, out, err, timed_out = await run_process(cmd, workdir, timeout)
        finished = time.time()
        after = await asyncio.to_thread(manifest, snap.path)
        res = interpret(agent, rc, out, err, timed_out, s.max_text_chars)
        res["files_written"] = diff_manifest(before, after)
        res["started_at"], res["finished_at"] = round(started, 3), round(finished, 3)
        res["snapshot"] = {"kind": snap.kind, "base": snap.base}
        res["raw_stdout"] = out
        res["raw_stderr"] = err
    except Exception as exc:  # noqa: BLE001
        res = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    finally:
        if snap is not None:
            await asyncio.to_thread(snap.cleanup)
    res["duration_seconds"] = round(time.monotonic() - t0, 2)
    res["model"] = (s.claude_model if agent == "claude" else s.agy_model) or "default"
    return res


def validate_request(req: PeerRequest, prof: Profile, s: Settings) -> tuple[Path | None, str | None]:
    repo = Path(req.repo_path).expanduser()
    if not repo.is_absolute():
        return None, "repo_path must be an absolute path (use the lead agent's working directory)"
    if not repo.is_dir():
        return None, f"repo_path does not exist: {repo}"
    words = max([len(req.brief.split())] + [len(b.split()) for b in req.briefs.values()])
    limit = min(prof.max_brief_words, s.max_brief_words)
    if words == 0:
        return None, "brief is empty"
    if words > limit:
        return None, (f"brief has {words} words; limit is {limit} (profile '{prof.name}'). "
                      "Shorten it: goal, constraints, the decision question and file paths only.")
    ctx_words = len(req.project_context.split())
    if ctx_words > prof.max_context_words:
        return None, (f"project_context has {ctx_words} words; limit is {prof.max_context_words}. "
                      "Pass only the few facts reviewers need; they can read files themselves.")
    bad = [a for a in req.agents if a not in AGENT_NAMES]
    if bad or not req.agents:
        return None, f"agents must be a non-empty subset of {list(AGENT_NAMES)}"
    missing = [f for f in req.files if not (repo / f).exists()]
    if missing:
        return None, f"files not found relative to repo_path: {missing}"
    if not 1 <= (req.max_items or 0) <= 10:
        return None, "max_items must be between 1 and 10"
    return repo, None


async def ask_peers(req: PeerRequest, s: Settings | None = None) -> dict[str, Any]:
    s = s or Settings.from_env()
    resolved, prof, err = resolve_request(req)
    if err or resolved is None or prof is None:
        return {"ok": False, "error": err}
    req = resolved
    repo, err = validate_request(req, prof, s)
    if err:
        return {"ok": False, "error": err}
    assert repo is not None
    schema = response_schema(req.max_items or 5)
    run_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]

    t0 = time.monotonic()
    results = await asyncio.gather(*(run_agent(a, req, s, schema, repo) for a in req.agents))
    wall = round(time.monotonic() - t0, 2)
    agents = dict(zip(req.agents, results))

    # Raw outputs and metrics live OUTSIDE the repo, in a per-project state dir.
    pdir = project_state_dir(repo)
    run_dir = pdir / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    for name, r in agents.items():
        (run_dir / f"{name}.stdout.json").write_text(r.pop("raw_stdout", "") or "")
        (run_dir / f"{name}.stderr.txt").write_text(r.pop("raw_stderr", "") or "")
    (run_dir / "brief.md").write_text(req.brief + ("\n\n---\n" + req.project_context if req.project_context else ""))

    starts = [r.get("started_at") for r in results if r.get("started_at")]
    ends = [r.get("finished_at") for r in results if r.get("finished_at")]
    overlapped = len(starts) > 1 and max(starts) < min(ends)

    read_only_ok = all(not r.get("files_written") for r in results)
    summary = {
        "run_id": run_id,
        "label": req.label,
        "profile": prof.name,
        "ok": all(r.get("ok") for r in results),
        "wall_seconds": wall,
        "ran_in_parallel": overlapped if len(results) > 1 else None,
        "read_only_ok": read_only_ok,
        "agents": agents,
        "totals": {
            "tokens": sum(r.get("usage", {}).get("total", 0) for r in results),
            "claude_cost_usd_estimate": agents.get("claude", {}).get("cost_usd_estimate"),
        },
        "raw_outputs_dir": str(run_dir),
        "note": ("Claude cost is a client-side estimate; on a subscription it draws from plan limits. "
                 "Nothing was written to your working tree; agents ran in temporary snapshots."),
    }
    if not read_only_ok:
        summary["warning"] = ("An agent changed files in its snapshot (discarded, your tree is untouched). "
                              "See agents.*.files_written.")
    append_metrics(repo, {
        "type": "peers", "ts": time.time(), "run_id": run_id, "label": req.label, "profile": prof.name,
        "wall_seconds": wall, "parallel": overlapped, "read_only_ok": read_only_ok,
        "brief_words": len(req.brief.split()), "files": len(req.files),
        "agents": {n: {"ok": r.get("ok"), "id": r.get("id"), "model": r.get("model"),
                        "duration_seconds": r.get("duration_seconds"),
                        "usage": r.get("usage"), "cost_usd_estimate": r.get("cost_usd_estimate"),
                        "error": r.get("error")} for n, r in agents.items()},
    })
    return summary


# --------------------------------------------------------------------------- #
# Metrics: one directory per project, outside every repository
# --------------------------------------------------------------------------- #

def state_root() -> Path:
    return Path(os.environ.get("PEERS_STATE_DIR", "~/.local/state/peers-mcp")).expanduser()


def project_root(path: Path) -> Path:
    """Git top-level if inside a repo, else the directory itself (resolved)."""
    res = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=str(path), capture_output=True, text=True)
    if res.returncode == 0 and res.stdout.strip():
        return Path(res.stdout.strip()).resolve()
    return path.resolve()


def project_state_dir(path: Path) -> Path:
    """~/.local/state/peers-mcp/projects/<name>-<hash>/ ; subdirectories of one repo share it."""
    root = project_root(path)
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", root.name)[:40] or "project"
    digest = hashlib.sha1(str(root).encode()).hexdigest()[:10]
    d = state_root() / "projects" / f"{slug}-{digest}"
    d.mkdir(parents=True, exist_ok=True)
    meta = d / "project.json"
    if not meta.exists():
        meta.write_text(json.dumps({"path": str(root), "created": time.time()}, indent=2))
    return d


def append_metrics(repo: Path, record: dict) -> None:
    with open(project_state_dir(repo) / "metrics.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def log_experiment(repo_path: str, label: str, data: dict) -> dict:
    repo = Path(repo_path).expanduser()
    if not repo.is_dir():
        return {"ok": False, "error": f"repo_path does not exist: {repo}"}
    rec = {"type": "experiment", "ts": time.time(), "label": label, **data}
    append_metrics(repo, rec)
    return {"ok": True, "recorded": rec, "metrics_file": str(project_state_dir(repo) / "metrics.jsonl")}


def summarize_metrics(repo_path: str, label: str | None = None) -> dict:
    repo = Path(repo_path).expanduser()
    if not repo.is_dir():
        return {"ok": False, "error": f"repo_path does not exist: {repo}"}
    path = project_state_dir(repo) / "metrics.jsonl"
    if not path.exists():
        return {"ok": True, "peer_runs": 0, "note": "no metrics yet", "metrics_file": str(path)}
    peers_runs, experiments = [], []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if label is not None and rec.get("label") != label:
            continue
        (peers_runs if rec.get("type") == "peers" else experiments).append(rec)

    per_agent: dict[str, dict[str, Any]] = {}
    for rec in peers_runs:
        for name, a in rec.get("agents", {}).items():
            st = per_agent.setdefault(name, {"calls": 0, "ok": 0, "tokens": 0, "seconds": 0.0,
                                             "cost_usd_estimate": 0.0})
            st["calls"] += 1
            st["ok"] += 1 if a.get("ok") else 0
            st["tokens"] += (a.get("usage") or {}).get("total", 0)
            st["seconds"] += a.get("duration_seconds") or 0
            st["cost_usd_estimate"] += a.get("cost_usd_estimate") or 0
    for st in per_agent.values():
        st["avg_seconds"] = round(st["seconds"] / st["calls"], 2) if st["calls"] else 0
        st["seconds"] = round(st["seconds"], 2)
        st["cost_usd_estimate"] = round(st["cost_usd_estimate"], 4)
    return {
        "ok": True,
        "label": label,
        "metrics_file": str(path),
        "peer_runs": len(peers_runs),
        "wall_seconds_total": round(sum(r.get("wall_seconds", 0) for r in peers_runs), 2),
        "per_agent": per_agent,
        "experiments": experiments,
    }


# --------------------------------------------------------------------------- #
# Doctor
# --------------------------------------------------------------------------- #

TELEMETRY_VARS = ("DISABLE_TELEMETRY", "DISABLE_ERROR_REPORTING", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC")


async def doctor(live: bool = False, s: Settings | None = None) -> dict:
    """Offline by default: binaries, versions, profiles, state dir, telemetry env. live=True calls both agents."""
    s = s or Settings.from_env()
    profiles, perr = load_profiles()
    report: dict[str, Any] = {
        "git": shutil.which("git", path=child_env()["PATH"]) is not None,
        "profiles": sorted(profiles),
        "profiles_file": str(profiles_path()),
        "profiles_error": perr,
        "state_dir": str(state_root()),
        "claude_telemetry_env": {k: os.environ.get(k) for k in TELEMETRY_VARS},
        "agy_telemetry": "account-level setting (agy /config -> Enable Telemetry); not controllable from here",
    }
    for agent, explicit, name in (("claude", s.claude_bin, "claude"), ("gemini", s.agy_bin, "agy")):
        b = resolve_bin(explicit, name)
        entry: dict[str, Any] = {"binary": b}
        if b:
            rc, out, err, _ = await run_process([b, "--version"], Path.cwd(), 30)
            entry["version"] = (out or err).strip()[:200]
            entry["version_exit_code"] = rc
        report[agent] = entry
    if live:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q"], cwd=tmp)
            Path(tmp, "README.md").write_text("peers-mcp live check\n")
            req = PeerRequest(repo_path=tmp, brief="Reply with one recommendation titled OK. Do not read any file.",
                              max_items=1, timeout_seconds=180, label="doctor")
            report["live"] = await ask_peers(req, s)
    return report
