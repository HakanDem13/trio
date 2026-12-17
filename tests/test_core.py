import json
import subprocess
from pathlib import Path

from peers_mcp.core import PeerRequest, ask_peers, log_experiment, summarize_metrics, extract_structured


def req(repo, **kw):
    return PeerRequest(repo_path=str(repo), brief="Plan the app grid screen.", files=["app/src/Main.kt"], **kw)


async def test_both_agents_structured_and_usage(fake_bins, repo):
    r = await ask_peers(req(repo))
    assert r["ok"], r
    c, g = r["agents"]["claude"], r["agents"]["gemini"]
    assert c["id"] == "sess-123" and g["id"] == "conv-456"
    assert c["result"]["recommendations"][0]["title"] == "claude tip"
    assert g["result"]["recommendations"][0]["title"] == "agy tip"
    assert c["usage"]["total"] == 1550 and g["usage"]["total"] == 1550
    assert g["usage"]["thinking"] == 400
    assert c["cost_usd_estimate"] == 0.0123
    assert r["totals"]["tokens"] == 3100
    assert r["read_only_ok"] is True


async def test_runs_in_parallel(fake_bins, repo, monkeypatch):
    monkeypatch.setenv("FAKE_SLEEP", "2")
    r = await ask_peers(req(repo))
    assert r["ok"]
    assert r["ran_in_parallel"] is True
    assert r["wall_seconds"] < 3.8, r["wall_seconds"]  # sequential would be >= 4


async def test_cli_flags_are_read_only(fake_bins, repo, monkeypatch, tmp_path):
    log = tmp_path / "args.jsonl"
    monkeypatch.setenv("FAKE_ARGS_LOG", str(log))
    await ask_peers(req(repo))
    calls = {json.loads(l)["cli"]: json.loads(l) for l in log.read_text().splitlines()}
    ca, ga = calls["claude"]["argv"], calls["agy"]["argv"]
    assert ca[ca.index("--permission-mode") + 1] == "plan"
    assert "--permission-prompts" in ca and "--model" in ca
    assert ga[ga.index("--mode") + 1] == "plan" and "--sandbox" in ga
    assert "--json-schema" in ca and "--json-schema" in ga
    # agents run in snapshots, never in the real repo
    assert Path(calls["claude"]["cwd"]).resolve() != repo.resolve()
    assert "app/src/Main.kt" in ca[ca.index("-p") + 1]


async def test_write_is_detected_and_repo_untouched(fake_bins, repo, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "write")
    r = await ask_peers(req(repo))
    assert r["read_only_ok"] is False
    assert "added: INJECTED_BY_AGENT.txt" in r["agents"]["claude"]["files_written"]
    assert not (repo / "INJECTED_BY_AGENT.txt").exists()
    status = subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True).stdout
    assert "INJECTED" not in status


async def test_snapshot_contains_uncommitted_and_untracked(fake_bins, repo, monkeypatch):
    (repo / "app" / "src" / "Main.kt").write_text("fun main() { println(\"dirty\") }\n")
    (repo / "NOTES.md").write_text("untracked-note\n")
    monkeypatch.setenv("FAKE_READ", "NOTES.md")
    r = await ask_peers(req(repo))
    assert "untracked-note" in r["agents"]["claude"]["result"]["summary"]
    monkeypatch.setenv("FAKE_READ", "app/src/Main.kt")
    r = await ask_peers(req(repo))
    assert "dirty" in r["agents"]["gemini"]["result"]["summary"]
    # stash list untouched, worktrees cleaned up
    assert subprocess.run(["git", "stash", "list"], cwd=repo, capture_output=True, text=True).stdout == ""
    wt = subprocess.run(["git", "worktree", "list"], cwd=repo, capture_output=True, text=True).stdout
    assert len(wt.strip().splitlines()) == 1


async def test_timeout(fake_bins, repo, monkeypatch):
    monkeypatch.setenv("FAKE_SLEEP", "30")
    r = await ask_peers(req(repo, timeout_seconds=1, agents=["gemini"]))
    g = r["agents"]["gemini"]
    assert not g["ok"] and g["error"] == "timeout"
    assert g["duration_seconds"] < 10


async def test_text_fallback_and_errors(fake_bins, repo, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "text")
    r = await ask_peers(req(repo))
    assert r["agents"]["claude"]["parsed_from_text"] is True
    assert r["agents"]["gemini"]["result"]["recommendations"]
    monkeypatch.setenv("FAKE_MODE", "error")
    r = await ask_peers(req(repo))
    assert not r["ok"]
    assert r["agents"]["gemini"]["error"] == "quota exhausted"
    monkeypatch.setenv("FAKE_MODE", "garbage")
    r = await ask_peers(req(repo, agents=["claude"]))
    assert "no JSON" in r["agents"]["claude"]["error"]


async def test_validation(fake_bins, repo):
    r = await ask_peers(PeerRequest(repo_path=str(repo), brief="word " * 700))
    assert "limit" in r["error"]
    r = await ask_peers(PeerRequest(repo_path="relative/path", brief="x"))
    assert "absolute" in r["error"]
    r = await ask_peers(PeerRequest(repo_path=str(repo), brief="x", files=["nope.kt"]))
    assert "not found" in r["error"]
    r = await ask_peers(PeerRequest(repo_path=str(repo), brief="x", agents=["gpt"]))
    assert "subset" in r["error"]


async def test_missing_binary(repo, monkeypatch, tmp_path):
    monkeypatch.setenv("PEERS_CLAUDE_BIN", str(tmp_path / "nope"))
    monkeypatch.setenv("PEERS_AGY_BIN", str(tmp_path / "nope"))
    r = await ask_peers(req(repo))
    assert "binary not found" in r["agents"]["claude"]["error"]


async def test_non_git_directory(fake_bins, tmp_path, monkeypatch):
    d = tmp_path / "plain"
    (d / "build").mkdir(parents=True)
    (d / "build" / "big.bin").write_text("x")
    (d / "a.txt").write_text("hello-plain")
    monkeypatch.setenv("FAKE_READ", "a.txt")
    r = await ask_peers(PeerRequest(repo_path=str(d), brief="look", files=["a.txt"]))
    assert r["ok"] and "hello-plain" in r["agents"]["claude"]["result"]["summary"]
    assert r["agents"]["claude"]["snapshot"]["kind"] == "copy"


async def test_metrics_and_raw_outputs(fake_bins, repo, tmp_path):
    await ask_peers(req(repo, label="tri"))
    await ask_peers(req(repo, label="tri", agents=["claude"]))
    log_experiment(str(repo), "baseline", {"mode": "codex-only", "wall_seconds": 300})
    m = summarize_metrics(str(repo), "tri")
    assert m["peer_runs"] == 2
    assert m["per_agent"]["claude"]["calls"] == 2 and m["per_agent"]["gemini"]["calls"] == 1
    assert m["per_agent"]["claude"]["tokens"] == 3100
    allm = summarize_metrics(str(repo))
    assert allm["experiments"][0]["mode"] == "codex-only"
    # nothing inside the repo, metrics live under PEERS_STATE_DIR
    assert not (repo / ".peers").exists()
    status = subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True).stdout
    assert status == ""
    assert str(tmp_path / "state") in m["metrics_file"]
    runs = list(Path(m["metrics_file"]).parent.joinpath("runs").iterdir())
    assert any((r / "claude.stdout.json").exists() for r in runs)


def test_extract_structured():
    assert extract_structured('blah {"summary":"s","recommendations":[]} end')["summary"] == "s"
    assert extract_structured("no json") is None


async def test_repo_path_subdirectory(fake_bins, repo, monkeypatch):
    monkeypatch.setenv("FAKE_READ", "Main.kt")
    r = await ask_peers(PeerRequest(repo_path=str(repo / "app" / "src"), brief="look", files=["Main.kt"]))
    assert r["ok"] and "fun main" in r["agents"]["gemini"]["result"]["summary"]


async def test_doctor_live(fake_bins):
    from peers_mcp.core import doctor
    rep = await doctor(live=True)
    assert rep["git"] and "9.9.9" in rep["gemini"]["version"]
    assert rep["live"]["ok"] is True


async def test_git_repo_without_commits(fake_bins, tmp_path, monkeypatch):
    d = tmp_path / "fresh"
    d.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=d, check=True)
    (d / "SCOPE.md").write_text("fresh-scope")
    monkeypatch.setenv("FAKE_READ", "SCOPE.md")
    r = await ask_peers(PeerRequest(repo_path=str(d), brief="look", files=["SCOPE.md"]))
    assert r["ok"] and "fresh-scope" in r["agents"]["claude"]["result"]["summary"]


def test_concurrent_snapshots_all_see_uncommitted(repo, tmp_path):
    """Regression: parallel `git stash create` used to lose the index.lock race and silently
    fall back to HEAD, so one agent reviewed stale code."""
    import threading as th
    from peers_mcp.core import make_snapshot
    (repo / "app" / "src" / "Main.kt").write_text("DIRTY-CONTENT\n")
    snaps, errors = [], []

    def worker():
        try:
            snaps.append(make_snapshot(repo, str(tmp_path / "s")))
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [th.Thread(target=worker) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    try:
        assert not errors, errors
        for s in snaps:
            assert (s.path / "app" / "src" / "Main.kt").read_text() == "DIRTY-CONTENT\n"
    finally:
        threads = [th.Thread(target=s.cleanup) for s in snaps]
        [t.start() for t in threads]
        [t.join() for t in threads]
    wt = subprocess.run(["git", "worktree", "list"], cwd=repo, capture_output=True, text=True).stdout
    assert len(wt.strip().splitlines()) == 1, wt


def test_waits_for_external_index_lock(repo, tmp_path):
    import threading as th
    from peers_mcp.core import make_snapshot
    (repo / "app" / "src" / "Main.kt").write_text("DIRTY-2\n")
    lock = repo / ".git" / "index.lock"
    lock.write_text("")
    th.Timer(0.6, lock.unlink).start()  # someone else's git finishes after 0.6s
    s = make_snapshot(repo, str(tmp_path / "s"))
    try:
        assert (s.path / "app" / "src" / "Main.kt").read_text() == "DIRTY-2\n"
    finally:
        s.cleanup()


async def test_projects_are_isolated(fake_bins, repo, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=other, check=True)
    (other / "x.py").write_text("print(1)\n")
    await ask_peers(req(repo, label="a"))
    await ask_peers(PeerRequest(repo_path=str(other), brief="look", files=["x.py"], label="b"))
    m1, m2 = summarize_metrics(str(repo)), summarize_metrics(str(other))
    assert m1["metrics_file"] != m2["metrics_file"]
    assert m1["peer_runs"] == 1 and m2["peer_runs"] == 1
    # a subdirectory of the same repo maps to the same project
    assert summarize_metrics(str(repo / "app"))["metrics_file"] == m1["metrics_file"]


async def test_profiles_and_overrides(fake_bins, repo, tmp_path, monkeypatch):
    (tmp_path / "profiles.toml").write_text(
        '[profiles.default]\nmax_items = 3\nlanguage = "en"\n'
        '[profiles.tv]\nclaude_role = "TV-UX-ROLE"\nmax_brief_words = 5\n')
    log = tmp_path / "args.jsonl"
    monkeypatch.setenv("FAKE_ARGS_LOG", str(log))
    r = await ask_peers(req(repo, profile="tv", project_context="Kotlin Android TV launcher."))
    assert r["ok"] and r["profile"] == "tv"
    calls = {json.loads(l)["cli"]: json.loads(l) for l in log.read_text().splitlines()}
    cp = calls["claude"]["argv"][calls["claude"]["argv"].index("-p") + 1]
    gp = calls["agy"]["argv"][calls["agy"]["argv"].index("-p") + 1]
    assert "TV-UX-ROLE" in cp and "Kotlin Android TV launcher." in cp
    assert "Performance, testing" in gp           # gemini role inherited from built-in default
    assert "at most 3 recommendations" in cp       # inherited from customised default
    assert "in English" in cp
    schema = json.loads(calls["claude"]["argv"][calls["claude"]["argv"].index("--json-schema") + 1])
    assert schema["properties"]["recommendations"]["maxItems"] == 3
    r = await ask_peers(PeerRequest(repo_path=str(repo), brief="one two three four five six", profile="tv"))
    assert "limit is 5" in r["error"]
    r = await ask_peers(req(repo, profile="nope"))
    assert "unknown profile" in r["error"]
    r = await ask_peers(req(repo, project_context="word " * 200))
    assert "project_context" in r["error"]


async def test_telemetry_env_reaches_claude(fake_bins, repo, monkeypatch, tmp_path):
    log = tmp_path / "args.jsonl"
    monkeypatch.setenv("FAKE_ARGS_LOG", str(log))
    monkeypatch.setenv("DISABLE_TELEMETRY", "1")
    await ask_peers(req(repo, agents=["claude"]))
    rec = json.loads(log.read_text().splitlines()[0])
    assert rec["DISABLE_TELEMETRY"] == "1"


def test_cli_fallback(fake_bins, repo, tmp_path, capsys):
    from peers_mcp.cli import main
    (tmp_path / "brief.md").write_text("Plan the grid.")
    rc = main(["ask", "--repo", str(repo), "--brief-file", str(tmp_path / "brief.md"),
               "--files", "app/src/Main.kt", "--label", "cli"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["ok"] and out["ran_in_parallel"] in (True, False)
    rc = main(["log", "--repo", str(repo), "--label", "base", "--data", '{"mode":"codex-only"}'])
    assert rc == 0
    capsys.readouterr()
    rc = main(["metrics", "--repo", str(repo)])
    m = json.loads(capsys.readouterr().out)
    assert m["peer_runs"] == 1 and m["experiments"][0]["label"] == "base"
    rc = main(["ask", "--repo", str(repo), "--brief", "x", "--files", "missing.kt"])
    assert rc == 1
    capsys.readouterr()
    assert main(["doctor"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert "default" in d["profiles"] and "live" not in d
