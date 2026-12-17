import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

FAKE = Path(__file__).parent / "fakes" / "fake_cli.py"


@pytest.fixture
def fake_bins(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name in ("claude", "agy", "codex"):
        dst = bindir / name
        shutil.copy(FAKE, dst)
        dst.chmod(dst.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PEERS_CLAUDE_BIN", str(bindir / "claude"))
    monkeypatch.setenv("PEERS_AGY_BIN", str(bindir / "agy"))
    monkeypatch.setenv("TRIO_CODEX_BIN", str(bindir / "codex"))
    monkeypatch.setenv("PEERS_SNAPSHOT_ROOT", str(tmp_path / "snaps"))
    monkeypatch.setenv("PEERS_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("PEERS_PROFILES", str(tmp_path / "profiles.toml"))
    monkeypatch.setenv("TRIO_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("TRIO_EXPORT_DIR", str(tmp_path / "exports"))
    for k in ("FAKE_SLEEP", "FAKE_MODE", "FAKE_READ", "FAKE_ARGS_LOG", "DISABLE_TELEMETRY",
              "FAKE_CODEX_CONSULT", "FAKE_CODEX_FAIL", "FAKE_CODEX_SLEEP", "FAKE_NOTE_SEEN",
              "FAKE_CODEX_SIGNED_IN", "FAKE_CLAUDE_SIGNED_IN", "FAKE_AGY_SIGNED_IN", "FAKE_CODEX_AGENTS"):
        monkeypatch.delenv(k, raising=False)
    return bindir


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    (r / "app" / "src").mkdir(parents=True)
    (r / "app" / "src" / "Main.kt").write_text("fun main() {}\n")
    (r / ".gitignore").write_text("build/\n")
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=r, check=True)
    subprocess.run(["git", "add", "."], cwd=r, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=r, check=True, env=env)
    return r
