"""Start Trio against fake CLIs with a seeded demo project (for screenshots / UI tests).

No real agent is called and no quota is used. Everything lives under a temp dir.
Usage: python scripts/demo_server.py <workdir> <port> <token> [--seed]
"""
import json
import os
import shutil
import stat
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

work, port, token = Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
seed = "--seed" in sys.argv
root = Path(__file__).resolve().parent.parent
fake = root / "tests" / "fakes" / "fake_cli.py"

bindir = work / "bin"
bindir.mkdir(parents=True, exist_ok=True)
for name in ("claude", "agy", "codex"):
    shutil.copy(fake, bindir / name)
    (bindir / name).chmod((bindir / name).stat().st_mode | stat.S_IEXEC)
os.environ.update({
    "PEERS_CLAUDE_BIN": str(bindir / "claude"), "PEERS_AGY_BIN": str(bindir / "agy"), "TRIO_CODEX_BIN": str(bindir / "codex"),
    "PEERS_SNAPSHOT_ROOT": str(work / "snaps"), "PEERS_STATE_DIR": str(work / "state"),
    "PEERS_PROFILES": str(work / "profiles.toml"), "TRIO_CONFIG_DIR": str(work / "config"),
    "TRIO_EXPORT_DIR": str(work / "exports"), "FAKE_SLEEP": os.environ.get("FAKE_SLEEP", "1.2"),
    "FAKE_CODEX_SLEEP": os.environ.get("FAKE_CODEX_SLEEP", "1.0"),
})

repo = work / "chromecast-launcher"
if not repo.exists():
    (repo / "app" / "src" / "main" / "java" / "dev" / "hakan" / "launcher").mkdir(parents=True)
    src = repo / "app" / "src" / "main" / "java" / "dev" / "hakan" / "launcher"
    (src / "MainActivity.kt").write_text("package dev.hakan.launcher\n\nclass MainActivity\n")
    (src / "HomeScreen.kt").write_text("package dev.hakan.launcher\n\n@Composable fun HomeScreen() {}\n")
    (repo / "AGENTS.md").write_text("# Agents\nKotlin + Compose for TV. Keep memory use low.\n")
    (repo / ".gitignore").write_text("build/\n")
    env = {**os.environ, "GIT_AUTHOR_NAME": "demo", "GIT_AUTHOR_EMAIL": "d@d", "GIT_COMMITTER_NAME": "demo", "GIT_COMMITTER_EMAIL": "d@d"}
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=repo, check=True, env=env)

sys.path.insert(0, str(root / "src"))
import uvicorn  # noqa: E402
from trio_app.web import create_app  # noqa: E402

app = create_app(token)
server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
threading.Thread(target=server.run, daemon=True).start()
base = f"http://127.0.0.1:{port}"
for _ in range(100):
    try:
        urllib.request.urlopen(base + "/", timeout=1)
        break
    except Exception:
        time.sleep(0.1)


def call(path, body=None, method=None):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                 method=method or ("POST" if body is not None else "GET"),
                                 headers={"x-trio-token": token, "content-type": "application/json", "host": f"127.0.0.1:{port}"})
    return json.loads(urllib.request.urlopen(req, timeout=30).read())


if seed:
    os.environ["FAKE_SLEEP"], os.environ["FAKE_CODEX_SLEEP"] = "0.3", "0.2"
    tasks = [
        ("solo", "README'deki kurulum adımlarını düzelt", "codex"),
        ("eco", "Uygulama simgesi yüklenirken bellek sızıntısını gider", "claude"),
        ("balanced", "Ana ekrana son açılan uygulamalar satırı ekle", "claude,gemini"),
        ("balanced", "D-pad odak sırasını ayarlar ekranında düzelt", "gemini"),
        ("pro", "Uygulama listesini Paging 3 ile tembel yükle", "claude,gemini"),
        ("eco", "HomeScreen için birim testleri ekle", "gemini"),
    ]
    for mode, task, agents in tasks:
        os.environ["FAKE_CODEX_AGENTS"] = "" if agents == "codex" else agents
        r = call("/api/runs", {"repo": str(repo), "task": task, "mode": mode, "auto_approve": True})
        while call(f"/api/runs/{r['id']}")["state"] not in ("done", "failed", "cancelled", "rejected"):
            time.sleep(0.2)
    os.environ.pop("FAKE_CODEX_AGENTS", None)
    q = "?repo=" + urllib.request.quote(str(repo))
    call("/api/memory" + q, {"kind": "decision", "text": "Leanback yerine Compose for TV kullanılıyor.", "pinned": True})
    call("/api/memory" + q, {"kind": "instruction", "text": "Bellek kullanımı 2 GB RAM'li Chromecast için düşük tutulmalı.", "pinned": True})
    call("/api/memory" + q, {"kind": "known_issue", "text": "Ayarlar ekranında D-pad odağı bazen kayboluyor."})
    os.environ["FAKE_SLEEP"], os.environ["FAKE_CODEX_SLEEP"] = "1.2", "1.0"

print(f"READY {base} {repo}", flush=True)
try:
    while True:
        time.sleep(1)
except KeyboardInterrupt:
    pass
