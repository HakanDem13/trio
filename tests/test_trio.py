import asyncio
import json
import subprocess
from pathlib import Path

import httpx
import pytest

from trio_app.engine import RunConfig, RunManager, compare, load_runs


async def wait_state(run, states, timeout=20):
    end = asyncio.get_running_loop().time() + timeout
    while run.state not in states:
        if asyncio.get_running_loop().time() > end:
            raise AssertionError(f"state stuck at {run.state}; events={[e['kind'] for e in run.events][-8:]}")
        await asyncio.sleep(0.05)


async def test_trio_flow_with_approval(fake_bins, repo, monkeypatch, tmp_path):
    monkeypatch.setenv("FAKE_NOTE_SEEN", "1")
    monkeypatch.setenv("FAKE_SLEEP", "0.8")   # v0.4: agents must overlap in time for ran_in_parallel to be meaningful
    m = RunManager()
    run = m.start(RunConfig(repo=str(repo), task="Uygulama ızgarası ekle", mode="trio", label="t1"))
    await wait_state(run, {"awaiting_approval", "failed"})
    assert run.state == "awaiting_approval", run.error
    assert run.plan["consult"] is True
    assert run.plan["files"] == ["app/src/Main.kt"]          # non-existing path filtered out
    c = run.consult
    assert c["ok"] and c["read_only_ok"] and c["ran_in_parallel"]
    assert not (repo / "GRID.kt").exists()                   # nothing written before approval
    assert m.active_for(str(repo)) is run
    with pytest.raises(ValueError):
        m.start(RunConfig(repo=str(repo), task="ikinci görev"))
    assert run.approve("KEEP-COMPOSE")
    await wait_state(run, {"done", "failed"})
    assert run.state == "done", run.error
    assert run.report["_note"] == "NOTE-OK"                  # approval note reached Codex
    assert run.report["adopted"][0]["source"] == "claude"
    assert (repo / "GRID.kt").exists()
    assert "GRID.kt" in run.changed_files
    assert run.codex_usage["plan"]["input_tokens"] == 5000
    kinds = [e["kind"] for e in run.events]
    for k in ("plan", "consult", "codex_command", "codex_files", "report", "end"):
        assert k in kinds
    rec = load_runs(str(repo))[-1]
    # v0.4: "trio" is recorded as "balanced"
    assert rec["mode"] == "balanced" and rec["codex_tokens"] == 12000 and rec["adopted"] == 1
    assert rec["peers"]["claude"]["tokens"] == 1550 and rec["ran_in_parallel"] is True
    assert "approval_wait" in rec["phase_seconds"]
    assert rec["work_seconds"] < rec["wall_seconds"] + 0.01
    # metrics never land in the repo
    status = subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True).stdout
    assert ".peers" not in status and "trio" not in status


async def test_codex_briefs_are_per_agent(fake_bins, repo, monkeypatch, tmp_path):
    log = tmp_path / "args.jsonl"
    monkeypatch.setenv("FAKE_ARGS_LOG", str(log))
    m = RunManager()
    run = m.start(RunConfig(repo=str(repo), task="x", auto_approve=True, network=True))
    await wait_state(run, {"done", "failed"})
    assert run.state == "done", run.error
    calls = [json.loads(l) for l in log.read_text().splitlines()]
    codex = [c for c in calls if c["cli"] == "codex"]
    plan_args, impl_args = codex[0]["argv"], codex[1]["argv"]
    assert plan_args[plan_args.index("--sandbox") + 1] == "read-only"
    assert impl_args[impl_args.index("--sandbox") + 1] == "workspace-write"
    assert "sandbox_workspace_write.network_access=true" in impl_args
    assert "sandbox_workspace_write.network_access=true" not in plan_args
    assert "--skip-git-repo-check" not in plan_args          # repo is a git repo
    prompts = {c["cli"]: c["argv"][c["argv"].index("-p") + 1] for c in calls if c["cli"] in ("claude", "agy")}
    assert "Compose for TV or Leanback?" in prompts["claude"]
    assert "Startup cost of the grid?" in prompts["agy"]
    assert "Kotlin TV launcher" in prompts["claude"]


async def test_solo_mode_and_compare(fake_bins, repo):
    m = RunManager()
    solo = m.start(RunConfig(repo=str(repo), task="x", mode="solo", auto_approve=True))
    await wait_state(solo, {"done", "failed"})
    assert solo.state == "done" and solo.consult is None and solo.plan["consult"] is False
    trio = m.start(RunConfig(repo=str(repo), task="x", mode="trio", auto_approve=True))
    await wait_state(trio, {"done", "failed"})
    cmp = compare(str(repo))
    assert cmp["modes"]["solo"]["avg_peer_tokens"] == 0
    assert cmp["modes"]["trio"]["avg_peer_tokens"] == 3100
    assert cmp["modes"]["trio"]["consult_rate"] == 1.0
    assert cmp["modes"]["solo"]["avg_adopted"] == 0


async def test_codex_decides_not_to_consult(fake_bins, repo, monkeypatch):
    monkeypatch.setenv("FAKE_CODEX_CONSULT", "0")
    run = RunManager().start(RunConfig(repo=str(repo), task="typo düzelt", auto_approve=True))
    await wait_state(run, {"done", "failed"})
    assert run.state == "done" and run.consult is None
    assert run.report["adopted"] == []


async def test_reject_leaves_tree_untouched(fake_bins, repo):
    run = RunManager().start(RunConfig(repo=str(repo), task="x"))
    await wait_state(run, {"awaiting_approval"})
    run.reject("hayır")
    await wait_state(run, {"rejected"})
    assert not (repo / "GRID.kt").exists()
    assert load_runs(str(repo))[-1]["state"] == "rejected"


async def test_codex_failure_is_reported(fake_bins, repo, monkeypatch):
    monkeypatch.setenv("FAKE_CODEX_FAIL", "plan")
    run = RunManager().start(RunConfig(repo=str(repo), task="x"))
    await wait_state(run, {"failed", "done"})
    assert run.state == "failed" and "plan" in run.error
    assert any(e["kind"] == "codex_error" and "usage limit" in e["text"] for e in run.events)


async def test_cancel_kills_codex(fake_bins, repo, monkeypatch):
    monkeypatch.setenv("FAKE_CODEX_SLEEP", "30")
    run = RunManager().start(RunConfig(repo=str(repo), task="x"))
    await wait_state(run, {"planning"})
    await asyncio.sleep(0.5)
    t0 = asyncio.get_running_loop().time()
    run.cancel()
    await wait_state(run, {"cancelled", "failed"}, timeout=10)
    assert asyncio.get_running_loop().time() - t0 < 5
    assert run.state in ("cancelled", "failed")
    assert not run._procs


async def test_non_git_folder(fake_bins, tmp_path, monkeypatch):
    d = tmp_path / "plain"
    d.mkdir()
    (d / "a.py").write_text("print(1)\n")
    log = tmp_path / "args.jsonl"
    monkeypatch.setenv("FAKE_ARGS_LOG", str(log))
    monkeypatch.setenv("FAKE_CODEX_CONSULT", "0")
    run = RunManager().start(RunConfig(repo=str(d), task="x", auto_approve=True))
    await wait_state(run, {"done", "failed"})
    assert run.state == "done", run.error
    codex = [json.loads(l) for l in log.read_text().splitlines() if json.loads(l)["cli"] == "codex"]
    assert "--skip-git-repo-check" in codex[0]["argv"]


# --------------------------- web API --------------------------- #

@pytest.fixture
def web(fake_bins):
    from trio_app.web import create_app
    app = create_app(token="T0K")
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:5555")


async def test_api_requires_token_and_local_host(web, fake_bins):
    async with web as c:
        assert (await c.get("/api/status")).status_code == 403
        assert (await c.get("/api/status", headers={"X-Trio-Token": "nope"})).status_code == 403
        r = await c.get("/api/status", headers={"X-Trio-Token": "T0K", "Host": "evil.example"})
        assert r.status_code == 403
        page = await c.get("/")
        assert page.status_code == 200 and "T0K" in page.text and "__TRIO_TOKEN__" not in page.text


async def test_api_status_and_login(web, fake_bins, monkeypatch):
    monkeypatch.setenv("FAKE_AGY_SIGNED_IN", "0")
    monkeypatch.setattr("platform.system", lambda: "Linux")   # never open a real Terminal, also on a Mac
    async with web as c:
        h = {"X-Trio-Token": "T0K"}
        st = {p["key"]: p for p in (await c.get("/api/status", headers=h)).json()["providers"]}
        assert st["codex"]["signed_in"] and st["claude"]["signed_in"] and not st["gemini"]["signed_in"]
        assert st["claude"]["auth_method"] == "claude.ai" and "9.9.9" in st["codex"]["version"]
        r = (await c.post("/api/login/gemini", headers=h)).json()
        assert r["ok"] is False and "macOS" in r["error"]
        assert (await c.post("/api/login/nope", headers=h)).json()["ok"] is False


async def test_api_run_with_sse(web, fake_bins, repo):
    async with web as c:
        h = {"X-Trio-Token": "T0K"}
        r = (await c.post("/api/runs", headers=h, json={"repo": str(repo), "task": "x", "mode": "trio",
                                                        "auto_approve": True})).json()
        assert r["ok"], r
        kinds = []
        async with c.stream("GET", f"/api/runs/{r['id']}/events", headers=h) as s:
            async for line in s.aiter_lines():
                if line.startswith("data: "):
                    ev = json.loads(line[6:])
                    kinds.append(ev["kind"])
                    if ev["kind"] == "end":
                        break
        assert "plan" in kinds and "consult" in kinds and "report" in kinds and kinds[-1] == "end"
        snap = (await c.get(f"/api/runs/{r['id']}", headers=h)).json()
        assert snap["state"] == "done"
        info = (await c.get(f"/api/project?repo={repo}", headers=h)).json()
        assert info["is_git"] and info["runs"][0]["state"] == "done"
        assert str(repo) in (await c.get("/api/projects", headers=h)).json()["recent"]
        bad = await c.post("/api/runs", headers=h, json={"repo": "/does/not/exist", "task": "x"})
        assert bad.status_code == 400
