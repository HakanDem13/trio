#!/usr/bin/env python3
"""Stand-in for `claude` and `agy` that emits their documented JSON shapes.

Behaviour is driven by env vars so tests can simulate cases:
  FAKE_SLEEP=<seconds>        delay before answering
  FAKE_MODE=ok|text|error|write|garbage
  FAKE_READ=<relative path>   echo that file's content into the summary (snapshot check)
  FAKE_ARGS_LOG=<path>        append argv as JSON (flag check)
"""
import json
import os
import sys
import time
from pathlib import Path

name = Path(sys.argv[0]).name
argv = sys.argv[1:]
if "--version" in argv:
    print(f"{name} 9.9.9 (fake)")
    sys.exit(0)

# ---- status commands for all three CLIs ----
signed_in = os.environ.get(f"FAKE_{name.upper()}_SIGNED_IN", "1") == "1"
if argv[:2] == ["login", "status"] or argv[:2] == ["login", "--status"]:
    print("Logged in using ChatGPT" if signed_in else "Not logged in")
    sys.exit(0 if signed_in else 1)
if argv[:2] == ["auth", "status"]:
    print(json.dumps({"loggedIn": signed_in, "authMethod": "claude.ai" if signed_in else "none"}))
    sys.exit(0 if signed_in else 1)

# ---- provider quota (agy usage) ----
if name == "agy" and argv[:1] == ["usage"]:
    print("Gemini 4 Neon: 72% of weekly quota remaining (resets Mon 09:00)")
    sys.exit(0)

# ---- fake `codex exec` ----
if name == "codex" and argv and argv[0] == "exec":
    def opt(flag):
        return argv[argv.index(flag) + 1] if flag in argv else None
    if os.environ.get("FAKE_ARGS_LOG"):
        with open(os.environ["FAKE_ARGS_LOG"], "a") as fh:
            fh.write(json.dumps({"cli": "codex", "argv": argv, "cwd": os.getcwd()}) + "\n")
    sandbox, out = opt("--sandbox"), opt("-o")
    schema = json.loads(Path(opt("--output-schema")).read_text())
    prompt = argv[-1]
    phase = "plan" if sandbox == "read-only" else "implement"
    if os.environ.get("FAKE_CODEX_FAIL") == phase:
        print(json.dumps({"type": "turn.failed", "error": {"message": "usage limit reached"}}))
        sys.exit(1)
    time.sleep(float(os.environ.get("FAKE_CODEX_SLEEP", "0")))
    print(json.dumps({"type": "thread.started", "thread_id": f"thr-{phase}"}), flush=True)
    print(json.dumps({"type": "turn.started"}), flush=True)
    if phase == "plan":
        consult = os.environ.get("FAKE_CODEX_CONSULT", "1") == "1" and "consult MUST be false" not in prompt
        agents_env = os.environ.get("FAKE_CODEX_AGENTS", "claude,gemini")
        result = {"scope": ["Read Main.kt", "Add grid screen", "Write tests"],
                  "complexity": "medium", "category": "feature", "consult": consult,
                  "consult_agents": [a for a in agents_env.split(",") if a] if consult else [],
                  "consult_reason": "Design decision" if consult else "Simple task",
                  "claude_brief": "Compose for TV or Leanback?" if consult else "",
                  "gemini_brief": "Startup cost of the grid?" if consult else "",
                  "files": ["app/src/Main.kt", "does/not/exist.kt"], "project_context": "Kotlin TV launcher",
                  "test_command": "./gradlew test"}
        assert set(result) == set(schema["properties"]), "plan keys must match schema"
    else:
        Path("GRID.kt").write_text("// grid\n")
        print(json.dumps({"type": "item.completed", "item": {"type": "command_execution", "command": "./gradlew test", "exit_code": 0}}), flush=True)
        print(json.dumps({"type": "item.completed", "item": {"type": "file_change", "changes": [{"path": "GRID.kt", "kind": "add"}]}}), flush=True)
        consulted = "Reviewer recommendations" in prompt
        result = {"summary": "Grid eklendi", "files_changed": ["GRID.kt"], "tests_command": "./gradlew test",
                  "tests_passed": True,
                  "adopted": [{"source": "claude", "title": "claude tip", "how": "used"}] if consulted else [],
                  "rejected": [{"source": "gemini", "title": "agy tip", "why": "later"}] if consulted else []}
        result["_note"] = os.environ.get("FAKE_NOTE_SEEN", "") and ("NOTE-OK" if "User note on approval: KEEP-COMPOSE" in prompt else "NOTE-MISSING")
        assert set(result) - {"_note"} == set(schema["properties"]), "report keys must match schema"
    print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps(result)}}), flush=True)
    print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 5000, "cached_input_tokens": 3000,
                                                          "output_tokens": 700, "reasoning_output_tokens": 300}}), flush=True)
    Path(out).write_text(json.dumps(result))
    sys.exit(0)

if os.environ.get("FAKE_ARGS_LOG"):
    with open(os.environ["FAKE_ARGS_LOG"], "a") as fh:
        fh.write(json.dumps({"cli": name, "argv": argv, "cwd": os.getcwd(),
                             "DISABLE_TELEMETRY": os.environ.get("DISABLE_TELEMETRY")}) + "\n")

time.sleep(float(os.environ.get("FAKE_SLEEP", "0")))
mode = os.environ.get("FAKE_MODE", "ok")

summary = f"{name} looked at the brief"
if os.environ.get("FAKE_READ"):
    summary += " | " + Path(os.environ["FAKE_READ"]).read_text().strip()

structured = {
    "summary": summary,
    "recommendations": [{"title": f"{name} tip", "detail": "Use a focus-aware grid.", "priority": "high",
                         "files": ["app/src/Main.kt"]}],
    "risks": ["none"],
}

if mode == "write":
    Path("INJECTED_BY_AGENT.txt").write_text("should never reach the real repo")
if mode == "garbage":
    print("this is not json")
    sys.exit(3)

text = "Done." if mode != "text" else "Here you go:\n```json\n" + json.dumps(structured) + "\n```"
if name == "claude":
    out = {"type": "result", "subtype": "error_during_execution" if mode == "error" else "success",
           "is_error": mode == "error", "result": text, "session_id": "sess-123",
           "total_cost_usd": 0.0123, "duration_ms": 1500, "num_turns": 2,
           "usage": {"input_tokens": 1000, "output_tokens": 200, "cache_read_input_tokens": 300,
                     "cache_creation_input_tokens": 50}}
    if mode in ("ok", "write"):
        out["structured_output"] = structured
else:
    out = {"conversation_id": "conv-456", "status": "ERROR" if mode == "error" else "SUCCESS",
           "response": text, "duration_seconds": 1.2, "num_turns": 1,
           "usage": {"input_tokens": 900, "output_tokens": 150, "thinking_tokens": 400,
                     "cache_read_tokens": 100, "total_tokens": 1550}}
    if mode == "error":
        out["error"] = "quota exhausted"
    if mode in ("ok", "write"):
        out["structured_output"] = structured
print("diagnostic noise", file=sys.stderr)
print(json.dumps(out))
