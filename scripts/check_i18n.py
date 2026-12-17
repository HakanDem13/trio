"""Check that every UI string key used in the frontend exists in tr.json and en.json.

Static keys: t("x.y"). Dynamic keys (template literals) are expanded from known
value sets. Exits non-zero on any missing key or tr/en mismatch.
"""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent / "src" / "trio_app" / "static"
tr = json.loads((ROOT / "i18n" / "tr.json").read_text("utf-8"))
en = json.loads((ROOT / "i18n" / "en.json").read_text("utf-8"))

used = set()
for f in (ROOT / "js").rglob("*.js"):
    used |= set(re.findall(r'\bt\("([^"]+)"', f.read_text("utf-8")))
    used |= set(re.findall(r"\bt\(\w+ \? \"([^\"]+)\"", f.read_text("utf-8")))
    for a, b in re.findall(r'\bt\([^)]*\? "([^"]+)" : "([^"]+)"', f.read_text("utf-8")):
        used |= {a, b}

MODES = ["solo", "eco", "balanced", "pro", "council", "overnight", "local"]
dynamic = (
    [f"mode.{m}" for m in MODES] + [f"mode.{m}.d" for m in MODES]
    + [f"category.{c}" for c in ["feature", "bugfix", "refactor", "test", "docs", "config", "other"]]
    + [f"complexity.{c}" for c in ["low", "medium", "high"]]
    + [f"prio.{p}" for p in ["high", "medium", "low"]]
    + [f"range.{r}" for r in ["7d", "30d", "90d", "all"]] + ["scope.project", "scope.all"]
    + [f"state.{s}" for s in ["planning", "consulting", "awaiting_approval", "implementing", "done", "failed", "cancelled", "rejected"]]
    + [f"ws.{s}Help" for s in ["rejected", "cancelled", "failed", "done"]]
    + [f"nav.{v}" for v in ["workspace", "history", "analytics", "memory", "agents", "settings"]]
    + [f"set.s.{s}" for s in ["general", "appearance", "execution", "resources", "memory", "shortcuts", "advanced"]]
    + [f"set.theme{t}" for t in ["System", "Light", "Dark"]]
    + [f"memk.{k}" for k in ["architecture", "decision", "instruction", "known_issue", "solution", "failed_approach",
                              "preference", "pending", "file_summary", "dependency", "change"]]
    + [f"src.{s}" for s in ["local", "provider", "unavailable"]]
)
used |= set(dynamic)

problems = []
if set(tr) != set(en):
    problems.append(f"tr/en key mismatch: {sorted(set(tr) ^ set(en))}")
for k in sorted(used):
    if k not in tr:
        problems.append(f"missing in tr: {k}")
    if k not in en:
        problems.append(f"missing in en: {k}")
for k in tr:
    for var in re.findall(r"\{(\w+)\}", en.get(k, "")):
        if "{" + var + "}" not in tr[k]:
            problems.append(f"placeholder {{{var}}} missing in tr: {k}")

if problems:
    print("\n".join(problems))
    sys.exit(1)
print(f"i18n OK: {len(used)} used keys, {len(tr)} defined, tr/en identical")
