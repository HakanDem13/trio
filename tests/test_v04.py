"""Tests for features added in Trio v0.4.0 (settings, memory, modes, checkpoints, history, analytics)."""
import asyncio
import json
import subprocess
from pathlib import Path

import httpx
import pytest

from trio_app import memory, settings
from trio_app.engine import RunConfig, RunManager, analytics, load_run_detail, load_runs


async def wait_state(run, states, timeout=20):
    end = asyncio.get_running_loop().time() + timeout
    while run.state not in states:
        if asyncio.get_running_loop().time() > end:
            raise AssertionError(f"stuck at {run.state}: {run.error}")
        await asyncio.sleep(0.05)


def codex_calls(log: Path) -> list[dict]:
    return [json.loads(l) for l in log.read_text().splitlines() if json.loads(l)["cli"] == "codex"]


def peer_calls(log: Path) -> list[str]:
    return [json.loads(l)["cli"] for l in log.read_text().splitlines() if json.loads(l)["cli"] in ("claude", "agy")]


# ------------------------------- settings ------------------------------- #

def test_settings_defaults_merge_and_validation(fake_bins, tmp_path):
    s = settings.load()
    assert s["execution"]["default_mode"] == "balanced" and s["appearance"]["theme"] == "system"
    s = settings.save({"appearance": {"theme": "dark"}, "language": "en", "unknown": 1,
                       "execution": {"default_mode": "council"}, "agents": {"gemini": {"enabled": False}}})
    assert s["appearance"]["theme"] == "dark" and s["language"] == "en"
    assert "unknown" not in s
    assert s["execution"]["default_mode"] == "balanced"        # planned mode refused
    assert settings.enabled_consultants() == ["claude"]
    # older/partial file stays compatible
    settings.settings_path().write_text(json.dumps({"language": "tr"}))
    assert settings.load()["agents"]["claude"]["enabled"] is True
    settings.settings_path().write_text("{broken")
    assert settings.load()["language"] == "tr"


# ------------------------------- memory ------------------------------- #

def test_memory_crud_secret_filter_and_prompt(fake_bins, repo):
    r = memory.add(str(repo), "architecture", "MVVM; UI in Compose for TV", pinned=True)
    assert r["ok"]
    assert memory.add(str(repo), "instruction", "api_key = sk-abcdefghijklmnopqrstuv")["error"] == "secret"
    assert memory.add(str(repo), "nope", "x")["ok"] is False
    eid = memory.add(str(repo), "decision", "Leanback dropped")["entry"]["id"]
    assert memory.update(str(repo), eid, {"text": "Leanback dropped in favour of Compose", "pinned": True})["ok"]
    assert memory.update(str(repo), eid, {"text": "password: hunter2hunter2"})["error"] == "secret"
    text = memory.render_for_prompt(str(repo))
    assert "[architecture] MVVM" in text and "Compose" in text
    assert memory.delete(str(repo), eid)["ok"] and not memory.delete(str(repo), eid)["ok"]
    assert memory.is_sensitive_path(".env") and memory.is_sensitive_path("config/secrets.yaml")
    assert not memory.is_sensitive_path("src/env.kt")
    # stored outside the repo
    status = subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True).stdout
    assert status == ""


async def test_memory_is_injected_and_captured(fake_bins, repo, monkeypatch, tmp_path):
    log = tmp_path / "args.jsonl"
    monkeypatch.setenv("FAKE_ARGS_LOG", str(log))
    memory.add(str(repo), "instruction", "Always use Kotlin coroutines", pinned=True)
    run = RunManager().start(RunConfig(repo=str(repo), task="ızgara", auto_approve=True))
    await wait_state(run, {"done", "failed"})
    assert run.state == "done", run.error
    plan_prompt = codex_calls(log)[0]["argv"][-1]
    assert "Always use Kotlin coroutines" in plan_prompt
    assert any(e["kind"] == "memory_used" for e in run.events)
    kinds = [e["kind"] for e in memory.load(str(repo))]
    assert "decision" in kinds and len(run.memory_captured) == 1


# ------------------------------- modes ------------------------------- #

async def test_eco_consults_at_most_one(fake_bins, repo, monkeypatch, tmp_path):
    log = tmp_path / "args.jsonl"
    monkeypatch.setenv("FAKE_ARGS_LOG", str(log))
    run = RunManager().start(RunConfig(repo=str(repo), task="x", mode="eco", auto_approve=True))
    await wait_state(run, {"done", "failed"})
    assert run.state == "done", run.error
    assert run.plan["consult_agents"] == ["claude"]
    assert peer_calls(log) == ["claude"]
    assert "ECO MODE" in codex_calls(log)[0]["argv"][-1]
    claude_prompt = [json.loads(l) for l in log.read_text().splitlines() if json.loads(l)["cli"] == "claude"][0]["argv"]
    p = claude_prompt[claude_prompt.index("-p") + 1]
    assert "at most 3 recommendations" in p and "at most 25 words" in p


async def test_pro_always_consults_everyone(fake_bins, repo, monkeypatch, tmp_path):
    log = tmp_path / "args.jsonl"
    monkeypatch.setenv("FAKE_ARGS_LOG", str(log))
    monkeypatch.setenv("FAKE_CODEX_CONSULT", "0")        # Codex says no, pro overrides
    run = RunManager().start(RunConfig(repo=str(repo), task="x", mode="pro", auto_approve=True))
    await wait_state(run, {"done", "failed"})
    assert run.state == "done", run.error
    assert run.plan["consult"] is True and sorted(run.plan["consult_agents"]) == ["claude", "gemini"]
    assert sorted(peer_calls(log)) == ["agy", "claude"]
    assert "PRO MODE" in codex_calls(log)[1]["argv"][-1]


async def test_disabled_agent_and_missing_binary_fallback(fake_bins, repo, monkeypatch, tmp_path):
    log = tmp_path / "args.jsonl"
    monkeypatch.setenv("FAKE_ARGS_LOG", str(log))
    run = RunManager().start(RunConfig(repo=str(repo), task="x", agents=["gemini"], auto_approve=True))
    await wait_state(run, {"done", "failed"})
    assert run.plan["consult_agents"] == ["gemini"] and peer_calls(log) == ["agy"]
    log.unlink()
    monkeypatch.setenv("PEERS_AGY_BIN", str(tmp_path / "missing-agy"))
    run = RunManager().start(RunConfig(repo=str(repo), task="x", auto_approve=True))
    await wait_state(run, {"done", "failed"})
    assert run.plan["consult_agents"] == ["claude"]
    assert any("fallback" in n for n in run.notes)


async def test_planned_modes_are_refused(fake_bins, repo):
    for mode in ("council", "overnight", "local", "turbo"):
        with pytest.raises(ValueError):
            RunManager().start(RunConfig(repo=str(repo), task="x", mode=mode))


# --------------------- checkpoint, diff, history, export --------------------- #

async def test_checkpoint_diff_and_history(fake_bins, repo):
    (repo / "app" / "src" / "Main.kt").write_text("fun main() { /* user wip */ }\n")   # user's uncommitted work
    run = RunManager().start(RunConfig(repo=str(repo), task="x", mode="solo"))
    await wait_state(run, {"awaiting_approval"})
    assert run.preexisting_changes == ["app/src/Main.kt"]
    run.approve()
    await wait_state(run, {"done", "failed"})
    assert run.state == "done", run.error
    cp = run.checkpoint
    assert cp and cp["ref"] == f"refs/trio/checkpoints/{run.id}"
    sha = subprocess.run(["git", "rev-parse", cp["ref"]], cwd=repo, capture_output=True, text=True).stdout.strip()
    assert sha == cp["sha"]
    # the checkpoint holds the user's work-in-progress, and the working tree still has it
    shown = subprocess.run(["git", "show", f"{cp['sha']}:app/src/Main.kt"], cwd=repo, capture_output=True, text=True).stdout
    assert "user wip" in shown and "user wip" in (repo / "app/src/Main.kt").read_text()
    assert subprocess.run(["git", "stash", "list"], cwd=repo, capture_output=True, text=True).stdout == ""
    assert "GRID.kt" in run.diff and "+// grid" in run.diff
    assert "user wip" not in run.diff              # pre-existing user change is not attributed to Codex
    d = load_run_detail(str(repo), run.id)
    assert d["state"] == "done" and "GRID.kt" in d["diff"]
    assert load_run_detail(str(repo), "../../etc") is None


async def test_budget_warning(fake_bins, repo):
    run = RunManager().start(RunConfig(repo=str(repo), task="x", auto_approve=True, budget_tokens=1000))
    await wait_state(run, {"done", "failed"})
    assert any(n.startswith("budget") for n in run.notes)


async def test_notifier_called(fake_bins, repo):
    calls = []
    m = RunManager(notifier=lambda t, b: calls.append(b))
    run = m.start(RunConfig(repo=str(repo), task="x"))
    await wait_state(run, {"awaiting_approval"})
    run.approve()
    await wait_state(run, {"done"})
    assert any("onay" in c for c in calls) and any("tamamlandı" in c for c in calls)


async def test_analytics_aggregates(fake_bins, repo):
    m = RunManager()
    for mode in ("solo", "balanced", "eco"):
        r = m.start(RunConfig(repo=str(repo), task="x", mode=mode, auto_approve=True))
        await wait_state(r, {"done", "failed"})
    a = analytics(str(repo))
    assert a["sample"] == 3 and a["done"] == 3 and a["source"] == "local"
    assert set(a["by_mode"]) == {"solo", "balanced", "eco"}
    assert a["by_mode"]["solo"]["avg_peer_tokens"] == 0
    assert a["agents"]["claude"]["runs"] == 2 and a["agents"]["gemini"]["runs"] == 1
    assert a["recommendations"]["claude"]["adopted"] == 2
    assert a["complexity"] == {"medium": 3} and a["category"] == {"feature": 3}
    assert a["daily"][0]["runs"] == 3
    assert analytics(None)["sample"] >= 3                      # all projects


# ------------------------------- web API ------------------------------- #

@pytest.fixture
def web(fake_bins):
    from trio_app.web import create_app
    app = create_app(token="T0K")
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:5555",
                             headers={"X-Trio-Token": "T0K"})


async def test_api_settings_modes_static_and_page(web):
    async with web as c:
        page = await c.get("/")
        assert 'data-theme-pref="system"' in page.text and "__TRIO_" not in page.text
        r = (await c.post("/api/settings", json={"appearance": {"theme": "light"}})).json()
        assert r["settings"]["appearance"]["theme"] == "light"
        page = await c.get("/")
        assert 'data-theme-pref="light"' in page.text                 # theme persisted server-side
        modes = (await c.get("/api/modes")).json()
        assert modes["implemented"] == ["solo", "eco", "balanced", "pro"] and "council" in modes["planned"]
        for asset in ("/static/css/app.css", "/static/js/app.js", "/static/js/icons.js",
                      "/static/i18n/tr.json", "/static/i18n/en.json"):
            assert (await c.get(asset)).status_code == 200, asset


async def test_api_projects_memory_history_export_quota(web, repo, tmp_path):
    async with web as c:
        bad = (await c.post("/api/runs", json={"repo": str(repo), "task": "x", "mode": "council"}))
        assert bad.status_code == 400 and "planlanan" in bad.json()["error"]
        r = (await c.post("/api/runs", json={"repo": str(repo), "task": "x", "auto_approve": True})).json()
        assert r["ok"]
        async with c.stream("GET", f"/api/runs/{r['id']}/events") as s:
            async for line in s.aiter_lines():
                if line.startswith("data: ") and json.loads(line[6:])["kind"] == "end":
                    break
        assert (await c.post("/api/projects/pin", json={"repo": str(repo), "pinned": True})).json()["ok"]
        projects = (await c.get("/api/projects")).json()["projects"]
        assert projects[0]["path"] == str(repo) and projects[0]["pinned"]
        info = (await c.get(f"/api/project?repo={repo}")).json()
        assert info["branch"] == "main" and info["memory"]["count"] >= 1
        hist = (await c.get(f"/api/history?repo={repo}")).json()["runs"]
        rid = hist[0]["run_id"]
        det = (await c.get(f"/api/history/{rid}?repo={repo}")).json()["run"]
        assert "GRID.kt" in det["diff"]
        exp = (await c.post(f"/api/history/{rid}/export?repo={repo}")).json()
        assert exp["ok"] and Path(exp["path"]).read_text().startswith("# Trio görev raporu")
        mem = (await c.post(f"/api/memory?repo={repo}", json={"kind": "preference", "text": "Kısa commit mesajları"})).json()
        assert mem["ok"]
        eid = mem["entry"]["id"]
        assert (await c.patch(f"/api/memory/{eid}?repo={repo}", json={"pinned": True})).json()["entry"]["pinned"]
        assert (await c.delete(f"/api/memory/{eid}?repo={repo}")).json()["ok"]
        assert (await c.post(f"/api/memory/export?repo={repo}")).json()["ok"]
        an = (await c.get(f"/api/analytics?repo={repo}&days=30")).json()
        assert an["ok"] and an["sample"] == 1
        assert (await c.get("/api/analytics?scope=all")).json()["scope"] == "all"
        q = (await c.get("/api/quota/gemini")).json()
        assert q["source"] == "provider" and "72%" in q["text"]
        q = (await c.get("/api/quota/claude")).json()
        assert q["available"] is False and q["source"] == "unavailable"
        assert (await c.get("/api/runs/active")).json()["runs"] == []


def test_i18n_keys_complete_and_identical():
    import subprocess, sys, pathlib
    root = pathlib.Path(__file__).resolve().parent.parent
    r = subprocess.run([sys.executable, str(root / "scripts" / "check_i18n.py")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_memory_capture_dedupes_same_task_and_caps(tmp_path, monkeypatch):
    monkeypatch.setenv("PEERS_STATE_DIR", str(tmp_path / "state"))
    from trio_app import memory
    repo = str(tmp_path / "r"); (tmp_path / "r").mkdir()
    rep = {"summary": "ok", "adopted": [], "tests_passed": True}
    memory.capture_from_run(repo, "same task", rep, "done")
    memory.capture_from_run(repo, "same task", {**rep, "summary": "newer"}, "done")
    runs = [e for e in memory.load(repo) if e["source"] == "run"]
    assert len(runs) == 1 and "newer" in runs[0]["text"]
    memory.add(repo, "decision", "user note kept")
    for i in range(memory.RUN_NOTES_MAX + 5):
        memory.capture_from_run(repo, f"task {i}", rep, "done")
    entries = memory.load(repo)
    assert sum(e["source"] == "run" for e in entries) == memory.RUN_NOTES_MAX
    assert any(e["text"] == "user note kept" for e in entries)
