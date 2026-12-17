"""Trio orchestration: Codex plans -> (Claude + Gemini consult in parallel) -> approval -> Codex implements.

Codex stays the lead: it estimates complexity, decides whether to consult and whom, writes the briefs,
and is the only agent that edits files. Claude and Gemini run read-only in temporary snapshots.

Execution modes (honest mapping onto what the backend actually does):
  solo      Codex alone, never consults (baseline for comparisons).
  eco       Codex consults only if clearly necessary and at most ONE reviewer; short answers.
  balanced  Codex decides whether to consult and whom (default; v0.3 "trio").
  pro       Always consults every enabled reviewer; longer answers; stricter testing instructions.
"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import subprocess
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from peers_mcp.core import (_GIT_LOCK, _git_retry, PeerRequest, ask_peers, child_env, is_git_repo,
                            project_state_dir, resolve_bin, state_root)
from peers_mcp.profiles import get_profile

from . import memory as project_memory

# --------------------------------------------------------------------------- #
# Modes
# --------------------------------------------------------------------------- #

MODES: dict[str, dict[str, Any]] = {
    "solo":     {"consult": "never",  "max_reviewers": 0, "max_items": 0, "max_words": 0},
    "eco":      {"consult": "auto",   "max_reviewers": 1, "max_items": 3, "max_words": 25},
    "balanced": {"consult": "auto",   "max_reviewers": 2, "max_items": None, "max_words": None},
    "pro":      {"consult": "always", "max_reviewers": 2, "max_items": 6, "max_words": 50},
}
MODE_ALIASES = {"trio": "balanced"}
PLANNED_MODES = ("council", "overnight", "local")


def normalize_mode(mode: str) -> str:
    return MODE_ALIASES.get(mode, mode)


# --------------------------------------------------------------------------- #
# Schemas for Codex's structured final answers
# --------------------------------------------------------------------------- #

def _strict(obj: dict) -> dict:
    """OpenAI structured outputs want every property required and no extras."""
    if obj.get("type") == "object":
        props = obj.get("properties", {})
        obj["required"] = list(props)
        obj["additionalProperties"] = False
        for v in props.values():
            _strict(v)
    elif obj.get("type") == "array":
        _strict(obj.get("items", {}))
    return obj


CATEGORIES = ["feature", "bugfix", "refactor", "test", "docs", "config", "other"]

PLAN_SCHEMA = _strict({
    "type": "object",
    "properties": {
        "scope": {"type": "array", "items": {"type": "string"}},
        "complexity": {"type": "string", "enum": ["low", "medium", "high"]},
        "category": {"type": "string", "enum": CATEGORIES},
        "consult": {"type": "boolean"},
        "consult_agents": {"type": "array", "items": {"type": "string", "enum": ["claude", "gemini"]}},
        "consult_reason": {"type": "string"},
        "claude_brief": {"type": "string"},
        "gemini_brief": {"type": "string"},
        "files": {"type": "array", "items": {"type": "string"}},
        "project_context": {"type": "string"},
        "test_command": {"type": "string"},
    },
})

REPORT_SCHEMA = _strict({
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "files_changed": {"type": "array", "items": {"type": "string"}},
        "tests_command": {"type": "string"},
        "tests_passed": {"type": ["boolean", "null"]},
        "adopted": {"type": "array", "items": {"type": "object", "properties": {
            "source": {"type": "string", "enum": ["claude", "gemini"]},
            "title": {"type": "string"}, "how": {"type": "string"}}}},
        "rejected": {"type": "array", "items": {"type": "object", "properties": {
            "source": {"type": "string", "enum": ["claude", "gemini"]},
            "title": {"type": "string"}, "why": {"type": "string"}}}},
    },
})

TERMINAL_STATES = {"done", "failed", "cancelled", "rejected"}

# --------------------------------------------------------------------------- #
# Prompts
# --------------------------------------------------------------------------- #

def plan_prompt(task: str, mode: str, roles: tuple[str, str], max_brief_words: int,
                reviewers: list[str], memory_text: str = "", focus_files: list[str] | None = None) -> str:
    rules = MODES[mode]
    if mode == "solo" or not reviewers:
        consult_rule = "consult MUST be false and consult_agents empty (you work alone)."
    elif rules["consult"] == "always":
        consult_rule = (f"consult MUST be true. consult_agents MUST be {json.dumps(reviewers)}. "
                        "Write a brief for each.")
    elif mode == "eco":
        consult_rule = ("ECO MODE: minimise usage. Set consult=true ONLY if a wrong design decision would be "
                        "expensive to undo. If so, choose exactly ONE reviewer in consult_agents "
                        f"(from {json.dumps(reviewers)}) and leave the other brief empty.")
    else:
        consult_rule = ("Set consult=true only for a design decision, a change touching 3+ files, or a choice that "
                        "is expensive to reverse. Choose the reviewers that add value in consult_agents "
                        f"(subset of {json.dumps(reviewers)}). Simple tasks: consult=false, empty briefs.")
    mem = f"\nProject memory (curated notes; trust them unless the code contradicts them):\n{memory_text}\n" if memory_text else ""
    focus = ("\nThe user pointed at these files/folders first:\n" + "\n".join(f"- {f}" for f in focus_files) + "\n"
             if focus_files else "")
    return f"""You are the LEAD engineer for this repository. This is PHASE 1 of 2: PLAN ONLY.
Do not modify any file (the sandbox is read-only). Read only what you need.
{mem}{focus}
User task:
{task.strip()}

Produce a plan:
- scope: at most 10 concrete, ordered steps.
- complexity: low / medium / high, and category: one of {", ".join(CATEGORIES)}.
- {consult_rule}
- Each brief (at most {max_brief_words} words): goal (one sentence), constraints, the ONE decision question, out of scope.
  claude_brief is for this reviewer role: {roles[0]}
  gemini_brief is for this reviewer role: {roles[1]}
- files: at most 12 existing file paths (relative) that the reviewers should read. Empty if none.
- project_context: at most 100 words of project facts the reviewers need.
- test_command: the command that runs the tests, or "" if unknown.
- consult_reason: one sentence explaining your consult decision.
Write text fields in Turkish. Answer only with JSON matching the schema."""


def implement_prompt(task: str, plan: dict, consult: dict | None, note: str, mode: str = "balanced") -> str:
    advice = "No reviewers were consulted."
    if consult:
        compact = {}
        for name in ("claude", "gemini"):
            a = consult.get("agents", {}).get(name)
            if not a:
                continue
            if a.get("ok"):
                compact[name] = {"id": a.get("id"), **(a.get("result") or {"text": a.get("text")})}
            else:
                compact[name] = {"error": a.get("error")}
        advice = ("Reviewer recommendations (advisory only; you decide):\n"
                  + json.dumps(compact, ensure_ascii=False, indent=1))
    scope = "\n".join(f"{i + 1}. {s}" for i, s in enumerate(plan.get("scope", [])))
    decisions = (
        "- Write or append DECISIONS.md with three sections: \"Claude önerisi\" (with its session id), "
        "\"Gemini önerisi\" (with its conversation id), \"Karar ve gerekçe\". State disagreements explicitly.\n"
        if consult else "")
    pro = ("- PRO MODE: add or update tests for the change, run the full test suite, and review your own diff "
           "for regressions before answering.\n" if mode == "pro" else "")
    return f"""You are the LEAD engineer for this repository. This is PHASE 2 of 2: IMPLEMENT.
You are the only agent that edits files. Never discard or overwrite the user's existing uncommitted work
outside the approved scope.

User task:
{task.strip()}

Approved scope:
{scope or "(no scope)"}

{"User note on approval: " + note.strip() if note.strip() else ""}

{advice}

Instructions:
- Implement the approved scope with minimal, focused changes.
{decisions}{pro}- Run the tests ({plan.get("test_command") or "find the right command"}) and fix failures. If tests cannot run, say why.
- Final answer: JSON matching the schema. adopted/rejected list reviewer recommendations you used or
  did not use (empty if none were consulted). Write text fields in Turkish."""


# --------------------------------------------------------------------------- #
# Process streaming
# --------------------------------------------------------------------------- #

async def stream_process(cmd: list[str], cwd: Path, on_line: Callable[[str], None], timeout: int,
                         procs: set) -> tuple[int | None, str, bool]:
    """Run cmd, call on_line for each stdout line, return (rc, stderr, timed_out). Cancellable."""
    proc = await asyncio.create_subprocess_exec(
        *cmd, cwd=str(cwd), env=child_env(), stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, start_new_session=True,
        limit=16 * 1024 * 1024)
    procs.add(proc)
    err_chunks: list[bytes] = []

    async def read_out():
        assert proc.stdout
        async for raw in proc.stdout:
            on_line(raw.decode(errors="replace").rstrip("\n"))

    async def read_err():
        assert proc.stderr
        while chunk := await proc.stderr.read(65536):
            err_chunks.append(chunk)

    timed_out = False
    try:
        await asyncio.wait_for(asyncio.gather(read_out(), read_err(), proc.wait()), timeout=timeout)
    except asyncio.TimeoutError:
        timed_out = True
        _kill(proc)
        await proc.wait()
    except asyncio.CancelledError:
        _kill(proc)
        raise
    finally:
        procs.discard(proc)
    return proc.returncode, b"".join(err_chunks).decode(errors="replace"), timed_out


def _kill(proc) -> None:
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass


def add_usage(total: dict[str, int], usage: dict | None) -> None:
    for k, v in (usage or {}).items():
        if isinstance(v, (int, float)):
            total[k] = total.get(k, 0) + int(v)


def codex_total_tokens(u: dict[str, int]) -> int:
    # cached input is part of input; reasoning is reported separately from output
    return u.get("input_tokens", 0) + u.get("output_tokens", 0) + u.get("reasoning_output_tokens", 0)


# --------------------------------------------------------------------------- #
# Git helpers: status, checkpoints, diffs (never discard user changes)
# --------------------------------------------------------------------------- #

def git_changed(repo: Path) -> set[str]:
    if not is_git_repo(repo):
        return set()
    res = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=repo,
                         capture_output=True, text=True)
    return {line[3:] for line in res.stdout.splitlines() if len(line) > 3}


def git_branch(repo: Path) -> str | None:
    if not is_git_repo(repo):
        return None
    res = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo, capture_output=True, text=True)
    return res.stdout.strip() or None


def create_checkpoint(repo: Path, run_id: str) -> dict | None:
    """Record the working tree before Codex edits it, without touching the tree or the stash list.

    Saves a commit object under refs/trio/checkpoints/<run_id>. Untracked files are not included.
    """
    if not is_git_repo(repo):
        return None
    has_head = subprocess.run(["git", "rev-parse", "--verify", "-q", "HEAD"], cwd=repo,
                              capture_output=True).returncode == 0
    if not has_head:
        return None
    with _GIT_LOCK:
        sha = _git_retry(["git", "stash", "create", f"trio checkpoint {run_id}"], repo).strip()
        if not sha:
            sha = _git_retry(["git", "rev-parse", "HEAD"], repo).strip()
        ref = f"refs/trio/checkpoints/{run_id}"
        _git_retry(["git", "update-ref", ref, sha], repo)
    return {"sha": sha, "ref": ref}


DIFF_LIMIT = 400_000


def capture_diff(repo: Path, checkpoint: dict | None, changed: list[str], new_files: list[str]) -> str:
    if not is_git_repo(repo) or not changed:
        return ""
    parts: list[str] = []
    tracked = [f for f in changed if f not in new_files]
    if tracked and checkpoint:
        res = subprocess.run(["git", "diff", "--no-color", checkpoint["sha"], "--", *tracked], cwd=repo,
                             capture_output=True, text=True)
        parts.append(res.stdout)
    for f in new_files[:50]:
        if project_memory.is_sensitive_path(f):
            parts.append(f"diff --git a/{f} b/{f}\n(sensitive file not shown)\n")
            continue
        res = subprocess.run(["git", "diff", "--no-color", "--no-index", "/dev/null", f], cwd=repo,
                             capture_output=True, text=True)
        parts.append(res.stdout)
    out = "".join(parts)
    if len(out) > DIFF_LIMIT:
        out = out[:DIFF_LIMIT] + "\n… (diff truncated)\n"
    return out


# --------------------------------------------------------------------------- #
# Run
# --------------------------------------------------------------------------- #

@dataclass
class RunConfig:
    repo: str
    task: str
    mode: str = "balanced"      # solo | eco | balanced | pro   ("trio" accepted as balanced)
    profile: str = "default"
    auto_approve: bool = False
    network: bool = False       # network inside Codex's workspace-write sandbox (implement phase)
    label: str = ""
    codex_model: str = ""
    agents: list[str] = field(default_factory=lambda: ["claude", "gemini"])   # enabled reviewers
    focus_files: list[str] = field(default_factory=list)
    inject_memory: bool = True
    auto_memory: bool = True
    budget_tokens: int = 0      # warn when locally measured tokens exceed this (0 = off)
    plan_timeout: int = 900
    implement_timeout: int = 3600


@dataclass
class Run:
    cfg: RunConfig
    id: str = field(default_factory=lambda: time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:5])
    state: str = "queued"
    events: list[dict] = field(default_factory=list)
    plan: dict | None = None
    consult: dict | None = None
    report: dict | None = None
    error: str | None = None
    codex_usage: dict[str, dict[str, int]] = field(default_factory=dict)
    phase_seconds: dict[str, float] = field(default_factory=dict)
    started: float = field(default_factory=time.time)
    finished: float | None = None
    changed_files: list[str] = field(default_factory=list)
    preexisting_changes: list[str] = field(default_factory=list)
    checkpoint: dict | None = None
    diff: str = ""
    notes: list[str] = field(default_factory=list)
    memory_captured: list[dict] = field(default_factory=list)
    notifier: Callable[[str, str], None] | None = field(default=None, repr=False)
    _subs: set = field(default_factory=set, repr=False)
    _approval: asyncio.Future | None = field(default=None, repr=False)
    _procs: set = field(default_factory=set, repr=False)
    _task: asyncio.Task | None = field(default=None, repr=False)

    # ---- events ---------------------------------------------------------- #
    def emit(self, kind: str, **data: Any) -> None:
        ev = {"seq": len(self.events), "ts": round(time.time(), 3), "kind": kind, "state": self.state, **data}
        self.events.append(ev)
        for q in list(self._subs):
            q.put_nowait(ev)

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    def set_state(self, state: str, **data: Any) -> None:
        self.state = state
        self.emit("state", **data)

    def note(self, text: str) -> None:
        self.notes.append(text)
        self.emit("note", text=text)

    def tokens(self) -> dict[str, int]:
        codex: dict[str, int] = {}
        for u in self.codex_usage.values():
            add_usage(codex, u)
        out = {"codex": codex_total_tokens(codex)}
        for n, a in ((self.consult or {}).get("agents") or {}).items():
            out[n] = (a.get("usage") or {}).get("total", 0)
        return out

    def snapshot(self) -> dict:
        return {
            "id": self.id, "config": asdict(self.cfg), "state": self.state, "plan": self.plan,
            "consult": self.consult, "report": self.report, "error": self.error,
            "codex_usage": self.codex_usage, "phase_seconds": self.phase_seconds,
            "started": self.started, "finished": self.finished, "changed_files": self.changed_files,
            "preexisting_changes": self.preexisting_changes, "checkpoint": self.checkpoint,
            "notes": self.notes, "tokens": self.tokens(), "has_diff": bool(self.diff),
            "memory_captured": self.memory_captured,
        }

    def _notify(self, title: str, body: str) -> None:
        if self.notifier:
            try:
                self.notifier(title, body)
            except Exception:  # noqa: BLE001
                pass

    # ---- control --------------------------------------------------------- #
    def approve(self, note: str = "") -> bool:
        if self._approval and not self._approval.done():
            self._approval.set_result(("approve", note))
            return True
        return False

    def reject(self, note: str = "") -> bool:
        if self._approval and not self._approval.done():
            self._approval.set_result(("reject", note))
            return True
        return False

    def cancel(self) -> None:
        for p in list(self._procs):
            _kill(p)
        if self._task and not self._task.done():
            self._task.cancel()

    # ---- codex ----------------------------------------------------------- #
    async def _codex(self, phase: str, prompt: str, schema: dict, sandbox: str, timeout: int) -> dict:
        codex = resolve_bin(os.environ.get("TRIO_CODEX_BIN") or None, "codex")
        if not codex:
            raise RuntimeError("codex bulunamadı (npm install -g @openai/codex)")
        repo = Path(self.cfg.repo)
        with tempfile.TemporaryDirectory(prefix="trio-") as tmp:
            schema_path, out_path = Path(tmp, "schema.json"), Path(tmp, "out.json")
            schema_path.write_text(json.dumps(schema))
            cmd = [codex, "exec", "--json", "--sandbox", sandbox,
                   "--output-schema", str(schema_path), "-o", str(out_path)]
            if not is_git_repo(repo):
                cmd.append("--skip-git-repo-check")
            if self.cfg.network and sandbox == "workspace-write":
                cmd += ["-c", "sandbox_workspace_write.network_access=true"]
            if self.cfg.codex_model:
                cmd += ["-m", self.cfg.codex_model]
            cmd.append(prompt)
            usage: dict[str, int] = {}
            thread: dict[str, str] = {}
            last_msg: list[str] = []

            def on_line(line: str) -> None:
                line = line.strip()
                if not line:
                    return
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    self.emit("codex_raw", phase=phase, text=line[:500])
                    return
                t = ev.get("type", "")
                if t == "thread.started":
                    thread["id"] = ev.get("thread_id", "")
                    self.emit("codex_thread", phase=phase, thread_id=thread["id"])
                elif t == "turn.completed":
                    add_usage(usage, ev.get("usage"))
                    self.emit("codex_usage", phase=phase, usage=dict(usage))
                elif t in ("turn.failed", "error"):
                    msg = (ev.get("error") or {}).get("message") if isinstance(ev.get("error"), dict) else ev.get("message")
                    self.emit("codex_error", phase=phase, text=str(msg or ev)[:800])
                elif t == "item.completed":
                    item = ev.get("item", {})
                    it = item.get("type") or item.get("item_type")
                    if it == "agent_message":
                        last_msg.append(item.get("text", ""))
                        self.emit("codex_message", phase=phase, text=item.get("text", "")[:2000])
                    elif it == "command_execution":
                        self.emit("codex_command", phase=phase, command=str(item.get("command", ""))[:400],
                                  exit_code=item.get("exit_code"))
                    elif it == "file_change":
                        paths = [c.get("path") for c in item.get("changes", []) if isinstance(c, dict)]
                        self.emit("codex_files", phase=phase, paths=paths)
                    elif it == "reasoning":
                        # Only the short summary Codex emits as an item; no private chain-of-thought is requested.
                        self.emit("codex_reasoning", phase=phase, text=item.get("text", "")[:600])

            t0 = time.monotonic()
            rc, err, timed_out = await stream_process(cmd, repo, on_line, timeout, self._procs)
            self.phase_seconds[phase] = round(time.monotonic() - t0, 2)
            self.codex_usage[phase] = usage
            if timed_out:
                raise RuntimeError(f"Codex {phase} aşaması zaman aşımına uğradı ({timeout} sn)")
            raw = out_path.read_text() if out_path.exists() else (last_msg[-1] if last_msg else "")
            if rc != 0 and not raw:
                raise RuntimeError(f"Codex {phase} hata verdi (çıkış {rc}): {err.strip()[-800:]}")
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise RuntimeError(f"Codex {phase} yanıtı JSON değil: {raw[:300]}") from exc
            data["_thread_id"] = thread.get("id")
            return data

    def _check_budget(self) -> None:
        b = self.cfg.budget_tokens
        if b and sum(self.tokens().values()) > b and not any("budget" in n for n in self.notes):
            self.note(f"budget: yerel ölçülen token kullanımı bütçeyi aştı ({sum(self.tokens().values())} > {b})")

    # ---- pipeline -------------------------------------------------------- #
    async def execute(self) -> None:
        repo = Path(self.cfg.repo)
        mode = self.cfg.mode
        rules = MODES[mode]
        try:
            prof, perr = get_profile(self.cfg.profile)
            if prof is None:
                raise RuntimeError(perr or "profil bulunamadı")
            before = git_changed(repo)
            self.preexisting_changes = sorted(before)

            # Reviewers available for this run: enabled AND installed (automatic fallback).
            reviewers = []
            for a in self.cfg.agents:
                bin_env = "PEERS_CLAUDE_BIN" if a == "claude" else "PEERS_AGY_BIN"
                if resolve_bin(os.environ.get(bin_env) or None, "claude" if a == "claude" else "agy"):
                    reviewers.append(a)
                else:
                    self.note(f"fallback: {a} kurulu değil, bu görevde atlandı")
            if mode == "solo":
                reviewers = []

            memory_text = project_memory.render_for_prompt(str(repo)) if self.cfg.inject_memory else ""
            if memory_text:
                self.emit("memory_used", words=len(memory_text.split()))

            # 1. PLAN (read-only)
            self.set_state("planning")
            plan = await self._codex("plan", plan_prompt(self.cfg.task, mode, (prof.claude_role, prof.gemini_role),
                                                          prof.max_brief_words, reviewers, memory_text,
                                                          self.cfg.focus_files),
                                     PLAN_SCHEMA, "read-only", self.cfg.plan_timeout)
            chosen = [a for a in plan.get("consult_agents", []) if a in reviewers]
            if rules["consult"] == "never" or not reviewers:
                plan["consult"] = False
                chosen = []
            elif rules["consult"] == "always":
                plan["consult"] = True
                chosen = list(reviewers)
            elif plan.get("consult"):
                if not chosen:  # Codex said consult but named nobody: use briefs it wrote
                    chosen = [a for a in reviewers if plan.get(f"{a}_brief", "").strip()] or list(reviewers)
                chosen = chosen[: rules["max_reviewers"]]
            plan["consult_agents"] = chosen
            if not chosen:
                plan["consult"] = False
            plan["files"] = [f for f in plan.get("files", []) if (repo / f).exists()
                             and not project_memory.is_sensitive_path(f)][:12]
            self.plan = plan
            self.emit("plan", plan=plan, mode=mode)
            self._check_budget()

            # 2. CONSULT (parallel, read-only)
            if plan.get("consult"):
                self.set_state("consulting", agents=chosen)
                t0 = time.monotonic()
                max_words = prof.max_brief_words
                briefs = {a: _trim(plan.get(f"{a}_brief", "") or self.cfg.task, max_words) for a in chosen}
                req = PeerRequest(repo_path=str(repo), brief=next(iter(briefs.values())), briefs=briefs,
                                  files=plan["files"], agents=chosen, profile=prof.name,
                                  project_context=_trim(plan.get("project_context", ""), prof.max_context_words),
                                  max_items=rules["max_items"] or None,
                                  max_words_per_item=rules["max_words"] or None,
                                  label=self.cfg.label or f"trio-{self.id}")
                self.consult = await ask_peers(req)
                self.phase_seconds["consult"] = round(time.monotonic() - t0, 2)
                self.emit("consult", consult=self.consult)
                self._check_budget()

            # 3. APPROVAL
            note = ""
            if not self.cfg.auto_approve:
                self.set_state("awaiting_approval", preexisting_changes=self.preexisting_changes)
                self._notify("Trio", "Plan hazır, onayını bekliyor.")
                self._approval = asyncio.get_running_loop().create_future()
                t0 = time.monotonic()
                decision, note = await self._approval
                self.phase_seconds["approval_wait"] = round(time.monotonic() - t0, 2)
                if decision == "reject":
                    self.set_state("rejected", note=note)
                    return

            # 4. CHECKPOINT + IMPLEMENT (workspace-write)
            try:
                self.checkpoint = await asyncio.to_thread(create_checkpoint, repo, self.id)
                if self.checkpoint:
                    self.emit("checkpoint", checkpoint=self.checkpoint)
            except Exception as exc:  # noqa: BLE001
                self.note(f"checkpoint oluşturulamadı: {exc}")
            self.set_state("implementing")
            report = await self._codex("implement", implement_prompt(self.cfg.task, plan, self.consult, note, mode),
                                       REPORT_SCHEMA, "workspace-write", self.cfg.implement_timeout)
            self.report = report
            after = git_changed(repo)
            self.changed_files = sorted(after - before)
            new_files = [f for f in self.changed_files if f not in before and _is_untracked(repo, f)]
            self.diff = await asyncio.to_thread(capture_diff, repo, self.checkpoint, self.changed_files, new_files)
            self.emit("report", report=report, changed_files=self.changed_files, has_diff=bool(self.diff))
            self._check_budget()
            self.set_state("done")
            if self.cfg.auto_memory:
                self.memory_captured = project_memory.capture_from_run(str(repo), self.cfg.task, report, "done")
                if self.memory_captured:
                    self.emit("memory_captured", entries=self.memory_captured)
            self._notify("Trio", "Görev tamamlandı." if report.get("tests_passed") is not False
                         else "Görev bitti, testler başarısız.")
        except asyncio.CancelledError:
            self.set_state("cancelled")
        except Exception as exc:  # noqa: BLE001
            self.error = str(exc)
            self.set_state("failed", error=self.error)
            self._notify("Trio", "Görev hata ile durdu.")
        finally:
            self.finished = time.time()
            if self.state in TERMINAL_STATES:
                try:
                    record_run(self)
                except Exception as exc:  # noqa: BLE001
                    self.emit("warning", text=f"ölçüm kaydedilemedi: {exc}")
            self.emit("end")


def _is_untracked(repo: Path, f: str) -> bool:
    res = subprocess.run(["git", "ls-files", "--error-unmatch", "--", f], cwd=repo, capture_output=True)
    return res.returncode != 0


def _trim(text: str, words: int) -> str:
    parts = text.split()
    return " ".join(parts[:words])


# --------------------------------------------------------------------------- #
# Metrics (per project, outside the repo)
# --------------------------------------------------------------------------- #

def record_run(run: Run) -> dict:
    repo = Path(run.cfg.repo)
    codex_total: dict[str, int] = {}
    for u in run.codex_usage.values():
        add_usage(codex_total, u)
    peers_agents = (run.consult or {}).get("agents", {})
    plan = run.plan or {}
    rec = {
        "type": "trio", "ts": time.time(), "started": run.started, "run_id": run.id,
        "mode": normalize_mode(run.cfg.mode), "label": run.cfg.label,
        "profile": run.cfg.profile, "state": run.state, "task": run.cfg.task[:300],
        "complexity": plan.get("complexity"), "category": plan.get("category"),
        "wall_seconds": round((run.finished or time.time()) - run.started, 2),
        "work_seconds": round(sum(v for k, v in run.phase_seconds.items() if k != "approval_wait"), 2),
        "phase_seconds": run.phase_seconds,
        "consulted": bool(plan.get("consult")),
        "consult_agents": plan.get("consult_agents", []),
        "codex_usage": codex_total, "codex_tokens": codex_total_tokens(codex_total),
        "peers": {n: {"ok": a.get("ok"), "id": a.get("id"), "tokens": (a.get("usage") or {}).get("total", 0),
                      "usage": a.get("usage"), "seconds": a.get("duration_seconds"),
                      "cost_usd_estimate": a.get("cost_usd_estimate")}
                  for n, a in peers_agents.items()},
        "read_only_ok": (run.consult or {}).get("read_only_ok"),
        "ran_in_parallel": (run.consult or {}).get("ran_in_parallel"),
        "tests_passed": (run.report or {}).get("tests_passed"),
        "adopted": len((run.report or {}).get("adopted", [])),
        "rejected": len((run.report or {}).get("rejected", [])),
        "adopted_by": _count_by_source((run.report or {}).get("adopted", [])),
        "rejected_by": _count_by_source((run.report or {}).get("rejected", [])),
        "changed_files": run.changed_files,
        "checkpoint": run.checkpoint,
        "error": run.error,
    }
    d = project_state_dir(repo)
    with open(d / "trio-runs.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    (d / "runs").mkdir(exist_ok=True)
    (d / "runs" / f"trio-{run.id}.json").write_text(json.dumps(run.snapshot(), ensure_ascii=False, indent=1))
    if run.diff:
        (d / "runs" / f"trio-{run.id}.diff").write_text(run.diff)
    return rec


def _count_by_source(items: list[dict]) -> dict[str, int]:
    out: dict[str, int] = {}
    for it in items:
        s = it.get("source", "?")
        out[s] = out.get(s, 0) + 1
    return out


def load_runs(repo: str) -> list[dict]:
    p = project_state_dir(Path(repo)) / "trio-runs.jsonl"
    return _read_jsonl(p)


def _read_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
            r["mode"] = normalize_mode(r.get("mode", ""))
            out.append(r)
        except json.JSONDecodeError:
            pass
    return out


def load_run_detail(repo: str, run_id: str) -> dict | None:
    if not run_id.replace("-", "").isalnum():
        return None
    d = project_state_dir(Path(repo)) / "runs"
    snap = d / f"trio-{run_id}.json"
    if not snap.exists():
        return None
    data = json.loads(snap.read_text(encoding="utf-8"))
    diff = d / f"trio-{run_id}.diff"
    data["diff"] = diff.read_text(encoding="utf-8") if diff.exists() else ""
    return data


def all_project_runs() -> list[dict]:
    out = []
    root = state_root() / "projects"
    if not root.exists():
        return out
    for pdir in root.iterdir():
        meta = pdir / "project.json"
        path = None
        try:
            path = json.loads(meta.read_text()).get("path")
        except (OSError, json.JSONDecodeError):
            pass
        for r in _read_jsonl(pdir / "trio-runs.jsonl"):
            r["project"] = path
            out.append(r)
    return out


def _mode_stats(rs: list[dict]) -> dict:
    n = len(rs)
    peer_tokens = [sum(p.get("tokens", 0) for p in r.get("peers", {}).values()) for r in rs]
    tests = [r.get("tests_passed") for r in rs if r.get("tests_passed") is not None]
    return {
        "runs": n,
        "avg_work_seconds": round(sum(r.get("work_seconds", 0) for r in rs) / n, 1),
        "avg_codex_tokens": round(sum(r.get("codex_tokens", 0) for r in rs) / n),
        "avg_peer_tokens": round(sum(peer_tokens) / n),
        "avg_total_tokens": round(sum(r.get("codex_tokens", 0) + t for r, t in zip(rs, peer_tokens)) / n),
        "tests_pass_rate": round(sum(1 for t in tests if t) / len(tests), 2) if tests else None,
        "tests_n": len(tests),
        "avg_adopted": round(sum(r.get("adopted", 0) for r in rs) / n, 1),
        "consult_rate": round(sum(1 for r in rs if r.get("consulted")) / n, 2),
    }


def compare(repo: str, label: str | None = None) -> dict:
    """Per-mode averages over finished runs ('trio' records are counted as balanced)."""
    runs = [r for r in load_runs(repo) if r.get("state") == "done" and (label is None or r.get("label") == label)]
    out: dict[str, Any] = {"runs": len(runs), "modes": {}}
    for mode in MODES:
        rs = [r for r in runs if r.get("mode") == mode]
        if rs:
            out["modes"][mode] = _mode_stats(rs)
    if "balanced" in out["modes"]:
        out["modes"]["trio"] = out["modes"]["balanced"]   # v0.3 name, kept for compatibility
    return out


def analytics(repo: str | None = None, days: int | None = None, label: str | None = None) -> dict:
    """Aggregates for the analytics screen. All numbers are locally measured from Trio's own records."""
    runs = load_runs(repo) if repo else all_project_runs()
    if days:
        cutoff = time.time() - days * 86400
        runs = [r for r in runs if r.get("ts", 0) >= cutoff]
    if label:
        runs = [r for r in runs if r.get("label") == label]
    done = [r for r in runs if r.get("state") == "done"]
    states: dict[str, int] = {}
    for r in runs:
        states[r.get("state", "?")] = states.get(r.get("state", "?"), 0) + 1
    by_mode = {m: _mode_stats([r for r in done if r.get("mode") == m]) for m in MODES
               if any(r.get("mode") == m for r in done)}
    agents: dict[str, dict[str, Any]] = {"codex": {"runs": 0, "tokens": 0, "seconds": 0.0}}
    recs = {"claude": {"adopted": 0, "rejected": 0}, "gemini": {"adopted": 0, "rejected": 0}}
    for r in runs:
        if r.get("codex_tokens"):
            agents["codex"]["runs"] += 1
            agents["codex"]["tokens"] += r.get("codex_tokens", 0)
            agents["codex"]["seconds"] += sum(v for k, v in (r.get("phase_seconds") or {}).items()
                                              if k in ("plan", "implement"))
        for n, p in (r.get("peers") or {}).items():
            a = agents.setdefault(n, {"runs": 0, "ok": 0, "tokens": 0, "seconds": 0.0})
            a["runs"] += 1
            a["ok"] = a.get("ok", 0) + (1 if p.get("ok") else 0)
            a["tokens"] += p.get("tokens", 0)
            a["seconds"] += p.get("seconds") or 0
        for src, c in (r.get("adopted_by") or {}).items():
            recs.setdefault(src, {"adopted": 0, "rejected": 0})["adopted"] += c
        for src, c in (r.get("rejected_by") or {}).items():
            recs.setdefault(src, {"adopted": 0, "rejected": 0})["rejected"] += c
    for a in agents.values():
        a["avg_seconds"] = round(a["seconds"] / a["runs"], 1) if a["runs"] else None
        a["avg_tokens"] = round(a["tokens"] / a["runs"]) if a["runs"] else None
        a["seconds"] = round(a["seconds"], 1)
    daily: dict[str, dict[str, int]] = {}
    for r in runs:
        day = time.strftime("%Y-%m-%d", time.localtime(r.get("ts", 0)))
        d = daily.setdefault(day, {"codex": 0, "claude": 0, "gemini": 0, "runs": 0})
        d["runs"] += 1
        d["codex"] += r.get("codex_tokens", 0)
        for n, p in (r.get("peers") or {}).items():
            d[n] = d.get(n, 0) + p.get("tokens", 0)
    complexity: dict[str, int] = {}
    category: dict[str, int] = {}
    for r in runs:
        if r.get("complexity"):
            complexity[r["complexity"]] = complexity.get(r["complexity"], 0) + 1
        if r.get("category"):
            category[r["category"]] = category.get(r["category"], 0) + 1
    tests = [r.get("tests_passed") for r in done if r.get("tests_passed") is not None]
    return {
        "scope": "project" if repo else "all", "days": days, "sample": len(runs), "done": len(done),
        "states": states, "by_mode": by_mode, "agents": agents, "recommendations": recs,
        "daily": [{"day": k, **v} for k, v in sorted(daily.items())],
        "complexity": complexity, "category": category,
        "tests_pass_rate": round(sum(1 for t in tests if t) / len(tests), 2) if tests else None,
        "tests_n": len(tests),
        "source": "local",  # every figure here is measured locally by Trio
    }


def export_markdown(detail: dict) -> str:
    cfg = detail.get("config", {})
    plan = detail.get("plan") or {}
    rep = detail.get("report") or {}
    tok = detail.get("tokens") or {}
    lines = [f"# Trio görev raporu {detail.get('id')}", "",
             f"- Proje: `{cfg.get('repo')}`", f"- Mod: {normalize_mode(cfg.get('mode', ''))}",
             f"- Durum: {detail.get('state')}",
             f"- Süre (sn): {round((detail.get('finished') or 0) - (detail.get('started') or 0), 1)}",
             f"- Token (yerel ölçüm): " + ", ".join(f"{k} {v}" for k, v in tok.items()), "",
             "## Görev", "", cfg.get("task", ""), "", "## Plan", ""]
    lines += [f"{i + 1}. {s}" for i, s in enumerate(plan.get("scope", []))]
    lines += ["", f"Danışma: {'evet' if plan.get('consult') else 'hayır'} — {plan.get('consult_reason', '')}", ""]
    for n, a in ((detail.get("consult") or {}).get("agents") or {}).items():
        lines += [f"### {n}", ""]
        res = a.get("result") or {}
        if res.get("summary"):
            lines += [res["summary"], ""]
        lines += [f"- [{r.get('priority')}] {r.get('title')}: {r.get('detail')}" for r in res.get("recommendations", [])]
        lines.append("")
    if rep:
        lines += ["## Sonuç", "", rep.get("summary", ""), "",
                  f"Testler: {rep.get('tests_passed')} (`{rep.get('tests_command', '')}`)", ""]
        lines += [f"- Uygulandı ({a.get('source')}): {a.get('title')} — {a.get('how')}" for a in rep.get("adopted", [])]
        lines += [f"- Uygulanmadı ({a.get('source')}): {a.get('title')} — {a.get('why')}" for a in rep.get("rejected", [])]
        lines += ["", "Değişen dosyalar: " + ", ".join(detail.get("changed_files") or [])]
    if detail.get("checkpoint"):
        lines += ["", f"Kontrol noktası: `{detail['checkpoint']['ref']}` ({detail['checkpoint']['sha'][:10]})"]
    return "\n".join(lines) + "\n"


class RunManager:
    def __init__(self, notifier: Callable[[str, str], None] | None = None) -> None:
        self.runs: dict[str, Run] = {}
        self.notifier = notifier

    def active_for(self, repo: str) -> Run | None:
        for r in self.runs.values():
            if r.cfg.repo == repo and r.state not in TERMINAL_STATES:
                return r
        return None

    def active(self) -> list[Run]:
        return [r for r in self.runs.values() if r.state not in TERMINAL_STATES]

    def start(self, cfg: RunConfig) -> Run:
        repo = str(Path(cfg.repo).expanduser().resolve())
        cfg.repo = repo
        cfg.mode = normalize_mode(cfg.mode)
        if not Path(repo).is_dir():
            raise ValueError(f"klasör yok: {repo}")
        if not cfg.task.strip():
            raise ValueError("görev boş")
        if cfg.mode in PLANNED_MODES:
            raise ValueError(f"'{cfg.mode}' modu henüz uygulanmadı (planlanan)")
        if cfg.mode not in MODES:
            raise ValueError(f"mod şunlardan biri olmalı: {', '.join(MODES)}")
        cfg.agents = [a for a in cfg.agents if a in ("claude", "gemini")]
        cfg.focus_files = [f for f in cfg.focus_files if f and not project_memory.is_sensitive_path(f)][:20]
        if self.active_for(repo):
            raise ValueError("bu projede zaten çalışan bir görev var")
        run = Run(cfg=cfg, notifier=self.notifier)
        self.runs[run.id] = run
        run._task = asyncio.create_task(run.execute())
        return run
