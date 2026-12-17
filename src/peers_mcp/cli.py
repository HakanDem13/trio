"""Command-line fallback, for when the MCP tools are not exposed in a Codex thread.

    peers ask --repo . --brief-file brief.md --files src/a.kt src/b.kt --profile android-tv --label tri-1
    peers doctor            # offline: binaries, versions, profiles, telemetry env
    peers doctor --live     # one tiny real call to each agent
    peers metrics --repo . [--label tri-1]
    peers log --repo . --label base-1 --data '{"mode":"codex-only","wall_seconds":300}'
    peers profiles --example  # print an example profiles.toml (does not write anything)

All commands print JSON on stdout. Exit code 0 only when the result is ok.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from . import __version__
from .core import PeerRequest, ask_peers, doctor, log_experiment, summarize_metrics
from .profiles import EXAMPLE_TOML, load_profiles, profiles_path


def _print(obj: dict) -> int:
    json.dump(obj, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0 if obj.get("ok", True) else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="peers", description="Ask Claude and Gemini for read-only reviews.")
    ap.add_argument("--version", action="version", version=f"peers {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("ask", help="consult the agents")
    a.add_argument("--repo", default=".", help="repository path (default: current directory)")
    g = a.add_mutually_exclusive_group(required=True)
    g.add_argument("--brief", help="brief text")
    g.add_argument("--brief-file", help="file containing the brief")
    a.add_argument("--files", nargs="*", default=[], help="relevant files, relative to --repo")
    a.add_argument("--profile", default="default")
    a.add_argument("--context", default="", help="short project context")
    a.add_argument("--context-file", help="file containing the project context")
    a.add_argument("--agents", nargs="*", choices=["claude", "gemini"], default=["claude", "gemini"])
    a.add_argument("--label", default="")
    a.add_argument("--timeout", type=int, default=None, help="per-agent timeout in seconds")

    d = sub.add_parser("doctor", help="check setup")
    d.add_argument("--live", action="store_true", help="make one tiny real call to each agent")

    m = sub.add_parser("metrics", help="summarize recorded runs for a repo")
    m.add_argument("--repo", default=".")
    m.add_argument("--label", default=None)

    lg = sub.add_parser("log", help="record an experiment measurement")
    lg.add_argument("--repo", default=".")
    lg.add_argument("--label", required=True)
    lg.add_argument("--data", required=True, help="JSON object")

    p = sub.add_parser("profiles", help="list profiles")
    p.add_argument("--example", action="store_true", help="print an example profiles.toml")

    args = ap.parse_args(argv)

    if args.cmd == "ask":
        brief = args.brief if args.brief is not None else Path(args.brief_file).read_text(encoding="utf-8")
        context = Path(args.context_file).read_text(encoding="utf-8") if args.context_file else args.context
        req = PeerRequest(repo_path=str(Path(args.repo).expanduser().resolve()), brief=brief, files=args.files,
                          agents=args.agents, profile=args.profile, project_context=context,
                          timeout_seconds=args.timeout, label=args.label)
        return _print(asyncio.run(ask_peers(req)))
    if args.cmd == "doctor":
        return _print(asyncio.run(doctor(live=args.live)))
    if args.cmd == "metrics":
        return _print(summarize_metrics(str(Path(args.repo).expanduser().resolve()), args.label))
    if args.cmd == "log":
        try:
            data = json.loads(args.data)
        except json.JSONDecodeError as exc:
            return _print({"ok": False, "error": f"--data is not valid JSON: {exc}"})
        if not isinstance(data, dict):
            return _print({"ok": False, "error": "--data must be a JSON object"})
        return _print(log_experiment(str(Path(args.repo).expanduser().resolve()), args.label, data))
    if args.cmd == "profiles":
        if args.example:
            sys.stdout.write(EXAMPLE_TOML)
            return 0
        profiles, err = load_profiles()
        return _print({"ok": err is None, "file": str(profiles_path()), "error": err,
                       "profiles": {k: vars(v) for k, v in profiles.items()}})
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
