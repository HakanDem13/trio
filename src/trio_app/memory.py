"""Shared project memory: short, user-controlled notes that the lead agent receives at plan time
instead of re-analysing the repository every run.

Stored locally per project (outside the repo) in <state>/projects/<name>-<hash>/memory.json.
Entries that look like secrets are refused.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path
from typing import Any

from peers_mcp.core import project_state_dir

KINDS = ("architecture", "decision", "instruction", "known_issue", "solution",
         "failed_approach", "preference", "pending", "file_summary", "dependency", "change")

MAX_TEXT = 1200
MAX_ENTRIES = 300

_SECRET_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"),            # OpenAI-style keys
    re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{16,}"),        # Anthropic keys
    re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"),           # Google API keys
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),                # AWS access key id
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),        # GitHub tokens
    re.compile(r"\bxox[abpr]-[A-Za-z0-9-]{10,}"),       # Slack tokens
    re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key|token)\s*[:=]\s*\S{6,}"),
]

_SENSITIVE_PATHS = re.compile(r"(?i)(^|/)(\.env(\..*)?|id_rsa|id_ed25519|.*\.pem|.*\.p12|credentials(\.json)?|secrets?\.(json|ya?ml|toml))$")


def looks_secret(text: str) -> bool:
    return any(p.search(text) for p in _SECRET_PATTERNS)


def is_sensitive_path(path: str) -> bool:
    return bool(_SENSITIVE_PATHS.search(path.strip()))


def _path(repo: str) -> Path:
    return project_state_dir(Path(repo)) / "memory.json"


def load(repo: str) -> list[dict]:
    try:
        data = json.loads(_path(repo).read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _save(repo: str, entries: list[dict]) -> None:
    p = _path(repo)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(entries[-MAX_ENTRIES:], ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def add(repo: str, kind: str, text: str, source: str = "user", pinned: bool = False) -> dict:
    text = (text or "").strip()
    if not text:
        return {"ok": False, "error": "empty"}
    if kind not in KINDS:
        return {"ok": False, "error": f"kind must be one of {list(KINDS)}"}
    if looks_secret(text):
        return {"ok": False, "error": "secret"}
    entry = {"id": uuid.uuid4().hex[:10], "kind": kind, "text": text[:MAX_TEXT], "source": source,
             "pinned": bool(pinned), "created": time.time(), "updated": time.time()}
    entries = load(repo)
    entries.append(entry)
    _save(repo, entries)
    return {"ok": True, "entry": entry}


def update(repo: str, entry_id: str, patch: dict) -> dict:
    entries = load(repo)
    for e in entries:
        if e["id"] == entry_id:
            if "text" in patch:
                t = str(patch["text"]).strip()
                if not t:
                    return {"ok": False, "error": "empty"}
                if looks_secret(t):
                    return {"ok": False, "error": "secret"}
                e["text"] = t[:MAX_TEXT]
            if "kind" in patch and patch["kind"] in KINDS:
                e["kind"] = patch["kind"]
            if "pinned" in patch:
                e["pinned"] = bool(patch["pinned"])
            e["updated"] = time.time()
            _save(repo, entries)
            return {"ok": True, "entry": e}
    return {"ok": False, "error": "not found"}


def delete(repo: str, entry_id: str) -> dict:
    entries = load(repo)
    kept = [e for e in entries if e["id"] != entry_id]
    if len(kept) == len(entries):
        return {"ok": False, "error": "not found"}
    _save(repo, kept)
    return {"ok": True}


def render_for_prompt(repo: str, max_words: int = 250) -> str:
    """Pinned entries first, then the most recent ones, until the word budget is used."""
    entries = load(repo)
    if not entries:
        return ""
    ordered = sorted(entries, key=lambda e: (not e.get("pinned"), -e.get("updated", 0)))
    lines, used = [], 0
    for e in ordered:
        words = len(e["text"].split())
        if used + words > max_words:
            if e.get("pinned") and used == 0:
                lines.append(f"- [{e['kind']}] " + " ".join(e["text"].split()[:max_words]))
            break
        lines.append(f"- [{e['kind']}] {e['text']}")
        used += words
    return "\n".join(lines)


RUN_NOTES_MAX = 30


def capture_from_run(repo: str, task: str, report: dict | None, state: str) -> list[dict]:
    """Automatic, conservative capture after a run: one decision line, one failure line if tests failed."""
    added = []
    if state != "done" or not report:
        return added
    date = time.strftime("%Y-%m-%d")
    adopted = ", ".join(a.get("title", "") for a in report.get("adopted", [])[:4])
    summary = (report.get("summary") or "").strip()
    text = f"{date}: {task.strip()[:120]} -> {summary[:300]}"
    if adopted:
        text += f" (uygulanan öneriler: {adopted[:200]})"
    # Re-running the same task refreshes its note instead of piling up duplicates.
    key = f": {task.strip()[:120]} -> "
    same = [e for e in load(repo) if e.get("source") == "run" and e["kind"] == "decision" and key in e["text"]]
    r = update(repo, same[0]["id"], {"text": text}) if same else add(repo, "decision", text, source="run")
    if r.get("ok"):
        added.append(r["entry"])
    # Keep at most RUN_NOTES_MAX automatic notes; the oldest unpinned ones go first.
    auto = sorted((e for e in load(repo) if e.get("source") == "run" and not e.get("pinned")), key=lambda e: e.get("updated", 0))
    for e in auto[:max(0, len(auto) - RUN_NOTES_MAX)]:
        delete(repo, e["id"])
    if report.get("tests_passed") is False:
        r = add(repo, "known_issue", f"{date}: testler başarısız kaldı: {task.strip()[:120]}", source="run")
        if r.get("ok"):
            added.append(r["entry"])
    return added


def export_markdown(repo: str) -> str:
    out = ["# Trio project memory", ""]
    for e in sorted(load(repo), key=lambda e: (e["kind"], -e.get("updated", 0))):
        pin = " (pinned)" if e.get("pinned") else ""
        out.append(f"- **{e['kind']}**{pin}: {e['text']}")
    return "\n".join(out) + "\n"


def stats(repo: str) -> dict[str, Any]:
    entries = load(repo)
    return {"count": len(entries), "pinned": sum(1 for e in entries if e.get("pinned")),
            "words_in_prompt": len(render_for_prompt(repo).split())}
