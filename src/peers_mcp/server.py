"""MCP server exposing ask_peers, peer_metrics, log_experiment and peer_doctor."""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from . import __version__
from .core import PeerRequest, ask_peers as _ask_peers, doctor, log_experiment as _log, summarize_metrics

INSTRUCTIONS = """\
peers lets you (the lead agent) get read-only second opinions from Claude Code (claude) and
Google Antigravity CLI (gemini/agy). They run in parallel in temporary snapshots of the repo and
never touch the working tree; you own every file change.

Use ask_peers only for design decisions or changes touching 3+ files. Simple edits: do them yourself.
Pass repo_path = your current working directory (absolute), a short brief (goal, constraints, the
decision question), relevant file paths in `files` (not contents), the profile named in the repo's
AGENTS.md, and project_context = the few project facts reviewers need (from AGENTS.md).
After a call: merge both answers yourself, decide, explain why, then implement and test.
"""

mcp = MCPServer(name="peers", version=__version__, instructions=INSTRUCTIONS)

_READONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=False,
                            openWorldHint=True)


@mcp.tool(annotations=_READONLY)
async def ask_peers(
    repo_path: str,
    brief: str,
    files: list[str] | None = None,
    profile: str = "default",
    project_context: str = "",
    agents: list[str] | None = None,
    claude_role: str | None = None,
    gemini_role: str | None = None,
    max_items: int | None = None,
    language: str | None = None,
    timeout_seconds: int | None = None,
    label: str = "",
) -> dict[str, Any]:
    """Ask Claude and/or Gemini (Antigravity CLI) for read-only recommendations, in parallel.

    Args:
        repo_path: Absolute path of the repository (your current working directory).
        brief: Short task brief: goal, constraints, the question to answer (profile word limit applies).
        files: Relevant file paths relative to repo_path. Agents read these; contents are not pasted.
        profile: Review profile from ~/.config/peers-mcp/profiles.toml (roles, budgets). Default "default".
        project_context: A few sentences of project facts from the repo's AGENTS.md.
        agents: Subset of ["claude", "gemini"]. Default: both.
        claude_role: Override the profile's Claude role for this call.
        gemini_role: Override the profile's Gemini role for this call.
        max_items: Override max recommendations per agent (1-10).
        language: Override answer language, e.g. "tr" or "en".
        timeout_seconds: Per-agent timeout. Keep it below Codex's tool_timeout_sec.
        label: Experiment label stored with the metrics, e.g. "tri-run1".

    Returns per-agent structured recommendations, session ids, token usage, durations,
    files_written (must be empty), read_only_ok and ran_in_parallel.
    """
    req = PeerRequest(repo_path=repo_path, brief=brief, files=files or [],
                      agents=agents or ["claude", "gemini"], profile=profile,
                      project_context=project_context, claude_role=claude_role,
                      gemini_role=gemini_role, max_items=max_items, language=language,
                      timeout_seconds=timeout_seconds, label=label)
    return await _ask_peers(req)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False))
def peer_metrics(repo_path: str, label: str | None = None) -> dict[str, Any]:
    """Summarize recorded ask_peers runs and experiment notes for a repo (optionally one label)."""
    return summarize_metrics(repo_path, label)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False))
def log_experiment(repo_path: str, label: str, data: dict[str, Any]) -> dict[str, Any]:
    """Append a measurement record to this project's metrics file (outside the repo).

    Use it for the Codex-only baseline and for final results, e.g.
    data={"mode": "codex-only", "wall_seconds": 412, "codex_usage_before": "...",
          "codex_usage_after": "...", "tests_passed": true, "notes": "..."}.
    """
    return _log(repo_path, label, data)


@mcp.tool(annotations=_READONLY)
async def peer_doctor(live: bool = False) -> dict[str, Any]:
    """Offline check: binaries, versions, profiles, metrics dir, Claude telemetry env vars.

    live=True also makes one tiny real call to each agent (uses a little quota, sends network traffic).
    """
    return await doctor(live=live)


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()
