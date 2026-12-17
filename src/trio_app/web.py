"""Local web backend for the Trio app (127.0.0.1 only, per-launch secret token).

The frontend (static/) is served from this process; all assets are local, no CDN.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import time
from pathlib import Path

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from peers_mcp.core import project_state_dir, state_root
from peers_mcp.profiles import load_profiles

from . import __version__, memory as project_memory, providers, settings as user_settings
from .engine import (MODES, PLANNED_MODES, RunConfig, RunManager, all_project_runs, analytics,
                     compare, export_markdown, git_branch, load_run_detail, load_runs)

STATIC = Path(__file__).parent / "static"
RECENT_FILE_NAME = "recent-projects.json"


def _recent_path() -> Path:
    p = state_root()
    p.mkdir(parents=True, exist_ok=True)
    return p / RECENT_FILE_NAME


def _recent() -> list[str]:
    try:
        return [p for p in json.loads(_recent_path().read_text()) if Path(p).is_dir()][:20]
    except (OSError, json.JSONDecodeError):
        return []


def _remember(repo: str) -> None:
    items = [repo] + [p for p in _recent() if p != repo]
    _recent_path().write_text(json.dumps(items[:20], ensure_ascii=False))


def _export_dir() -> Path:
    d = Path(os.environ.get("TRIO_EXPORT_DIR", "~/Downloads")).expanduser()
    d.mkdir(parents=True, exist_ok=True)
    return d


class TokenGuard(BaseHTTPMiddleware):
    """Blocks other websites from driving the local API (CSRF / DNS rebinding)."""

    def __init__(self, app, token: str):
        super().__init__(app)
        self.token = token

    async def dispatch(self, request: Request, call_next):
        host = request.headers.get("host", "")
        if host.split(":")[0] not in ("127.0.0.1", "localhost"):
            return JSONResponse({"error": "forbidden host"}, status_code=403)
        if request.url.path.startswith("/api/"):
            supplied = request.headers.get("x-trio-token") or request.query_params.get("token")
            if not supplied or not secrets.compare_digest(supplied, self.token):
                return JSONResponse({"error": "forbidden"}, status_code=403)
        return await call_next(request)


def _repo_param(request: Request) -> Path | None:
    repo = request.query_params.get("repo", "")
    p = Path(repo).expanduser()
    return p.resolve() if repo and p.is_dir() else None


def _bad(msg: str, code: int = 400) -> JSONResponse:
    return JSONResponse({"ok": False, "error": msg}, status_code=code)


async def _json(request: Request) -> dict:
    try:
        body = await request.json()
        return body if isinstance(body, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def create_app(token: str | None = None) -> Starlette:
    token = token or secrets.token_urlsafe(24)

    def notifier(title: str, body: str) -> None:
        if user_settings.load()["notifications"]["enabled"]:
            providers.notify(title, body)

    manager = RunManager(notifier=notifier)

    # ---------------- page ---------------- #
    async def index(request: Request) -> Response:
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        s = user_settings.load()
        html = (html.replace("__TRIO_TOKEN__", token).replace("__TRIO_VERSION__", __version__)
                    .replace("__TRIO_THEME__", s["appearance"]["theme"])
                    .replace("__TRIO_LANG__", s["language"]))
        return HTMLResponse(html, headers={"Cache-Control": "no-store"})

    # ---------------- providers ---------------- #
    async def api_status(request: Request) -> Response:
        return JSONResponse({"providers": await providers.all_status(), "version": __version__})

    async def api_quota(request: Request) -> Response:
        return JSONResponse(await providers.quota(request.path_params["key"]))

    async def api_login(request: Request) -> Response:
        return JSONResponse(await asyncio.to_thread(providers.login, request.path_params["key"]))

    async def api_pick_folder(request: Request) -> Response:
        return JSONResponse(await asyncio.to_thread(providers.pick_folder))

    async def api_pick_files(request: Request) -> Response:
        repo = _repo_param(request)
        return JSONResponse(await asyncio.to_thread(providers.pick_files, str(repo) if repo else None))

    # ---------------- settings ---------------- #
    async def api_settings(request: Request) -> Response:
        if request.method == "POST":
            return JSONResponse({"ok": True, "settings": user_settings.save(await _json(request))})
        return JSONResponse({"ok": True, "settings": user_settings.load(),
                             "path": str(user_settings.settings_path())})

    async def api_modes(request: Request) -> Response:
        return JSONResponse({"implemented": list(MODES), "planned": list(PLANNED_MODES),
                             "rules": MODES})

    async def api_profiles(request: Request) -> Response:
        profiles, err = load_profiles()
        return JSONResponse({"profiles": {k: vars(v) for k, v in profiles.items()}, "error": err})

    # ---------------- projects ---------------- #
    async def api_projects(request: Request) -> Response:
        s = user_settings.load()
        pinned = [p for p in s["pinned_projects"] if Path(p).is_dir()]
        recent = _recent()
        items = []
        for p in dict.fromkeys(pinned + recent):
            items.append({"path": p, "name": Path(p).name, "pinned": p in pinned})
        return JSONResponse({"projects": items, "recent": recent})

    async def api_pin(request: Request) -> Response:
        body = await _json(request)
        repo = str(body.get("repo", ""))
        if not Path(repo).is_dir():
            return _bad("klasör yok")
        s = user_settings.load()
        pins = [p for p in s["pinned_projects"] if p != repo]
        if body.get("pinned"):
            pins.insert(0, repo)
        s = user_settings.save({"pinned_projects": pins})
        return JSONResponse({"ok": True, "pinned_projects": s["pinned_projects"]})

    async def api_project_info(request: Request) -> Response:
        p = _repo_param(request)
        if not p:
            return _bad("klasör yok")
        agents_md = p / "AGENTS.md"
        active = manager.active_for(str(p))
        return JSONResponse({
            "ok": True, "repo": str(p), "name": p.name,
            "is_git": (p / ".git").exists(), "branch": git_branch(p),
            "agents_md": agents_md.read_text(encoding="utf-8")[:4000] if agents_md.exists() else None,
            "metrics_dir": str(project_state_dir(p)),
            "runs": load_runs(str(p))[-30:][::-1],
            "compare": compare(str(p)),
            "memory": project_memory.stats(str(p)),
            "active_run": active.id if active else None,
        })

    # ---------------- runs ---------------- #
    async def api_start(request: Request) -> Response:
        body = await _json(request)
        s = user_settings.load()
        ex = s["execution"]
        try:
            cfg = RunConfig(
                repo=str(body.get("repo", "")), task=str(body.get("task", "")),
                mode=str(body.get("mode") or ex["default_mode"]),
                profile=str(body.get("profile") or ex["default_profile"]),
                auto_approve=bool(body.get("auto_approve", not ex["require_approval"])),
                network=bool(body.get("network", ex["network"])),
                label=str(body.get("label", "")), codex_model=str(body.get("codex_model", "")),
                agents=[str(a) for a in body.get("agents", user_settings.enabled_consultants(s))],
                focus_files=[str(f) for f in body.get("focus_files", [])],
                inject_memory=bool(body.get("inject_memory", s["memory"]["inject"])),
                auto_memory=bool(body.get("auto_memory", s["memory"]["auto_capture"])),
                budget_tokens=int(body.get("budget_tokens", s["budgets"]["warn_tokens_per_run"]) or 0),
            )
            run = manager.start(cfg)
        except (ValueError, TypeError) as exc:
            return _bad(str(exc))
        _remember(run.cfg.repo)
        return JSONResponse({"ok": True, "id": run.id})

    async def api_active(request: Request) -> Response:
        return JSONResponse({"runs": [{"id": r.id, "repo": r.cfg.repo, "state": r.state, "mode": r.cfg.mode,
                                       "started": r.started, "tokens": r.tokens()} for r in manager.active()]})

    def _run(request: Request):
        return manager.runs.get(request.path_params["rid"])

    async def api_run(request: Request) -> Response:
        run = _run(request)
        if not run:
            return _bad("yok", 404)
        return JSONResponse(run.snapshot())

    async def api_run_diff(request: Request) -> Response:
        run = _run(request)
        if not run:
            return _bad("yok", 404)
        return JSONResponse({"ok": True, "diff": run.diff})

    async def api_events(request: Request) -> Response:
        run = _run(request)
        if not run:
            return _bad("yok", 404)

        async def gen():
            q = run.subscribe()
            try:
                for ev in list(run.events):
                    yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                    if ev["kind"] == "end":
                        return
                while True:
                    try:
                        ev = await asyncio.wait_for(q.get(), timeout=15)
                    except asyncio.TimeoutError:
                        yield ": ping\n\n"
                        continue
                    yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                    if ev["kind"] == "end":
                        return
            finally:
                run.unsubscribe(q)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    async def api_approve(request: Request) -> Response:
        run = _run(request)
        body = await _json(request)
        return JSONResponse({"ok": bool(run and run.approve(str(body.get("note", ""))))})

    async def api_reject(request: Request) -> Response:
        run = _run(request)
        body = await _json(request)
        return JSONResponse({"ok": bool(run and run.reject(str(body.get("note", ""))))})

    async def api_cancel(request: Request) -> Response:
        run = _run(request)
        if run:
            run.cancel()
        return JSONResponse({"ok": bool(run)})

    # ---------------- history / export ---------------- #
    async def api_history(request: Request) -> Response:
        p = _repo_param(request)
        runs = load_runs(str(p)) if p else all_project_runs()
        return JSONResponse({"ok": True, "runs": sorted(runs, key=lambda r: -r.get("ts", 0))[:300]})

    async def api_history_detail(request: Request) -> Response:
        p = _repo_param(request)
        if not p:
            return _bad("klasör yok")
        d = load_run_detail(str(p), request.path_params["rid"])
        return JSONResponse({"ok": True, "run": d}) if d else _bad("kayıt yok", 404)

    async def api_history_export(request: Request) -> Response:
        p = _repo_param(request)
        if not p:
            return _bad("klasör yok")
        rid = request.path_params["rid"]
        d = load_run_detail(str(p), rid)
        if not d:
            return _bad("kayıt yok", 404)
        out = _export_dir() / f"trio-rapor-{rid}.md"
        out.write_text(export_markdown(d), encoding="utf-8")
        return JSONResponse({"ok": True, "path": str(out)})

    # ---------------- analytics ---------------- #
    async def api_analytics(request: Request) -> Response:
        p = _repo_param(request) if request.query_params.get("scope", "project") == "project" else None
        if request.query_params.get("scope", "project") == "project" and not p:
            return _bad("klasör yok")
        days = request.query_params.get("days")
        label = request.query_params.get("label") or None
        return JSONResponse({"ok": True, **analytics(str(p) if p else None, int(days) if days else None, label)})

    # ---------------- memory ---------------- #
    async def api_memory(request: Request) -> Response:
        p = _repo_param(request)
        if not p:
            return _bad("klasör yok")
        if request.method == "POST":
            body = await _json(request)
            return JSONResponse(project_memory.add(str(p), str(body.get("kind", "instruction")),
                                                   str(body.get("text", "")), "user", bool(body.get("pinned"))))
        return JSONResponse({"ok": True, "entries": project_memory.load(str(p)), "kinds": list(project_memory.KINDS),
                             "stats": project_memory.stats(str(p)),
                             "preview": project_memory.render_for_prompt(str(p))})

    async def api_memory_item(request: Request) -> Response:
        p = _repo_param(request)
        if not p:
            return _bad("klasör yok")
        eid = request.path_params["eid"]
        if request.method == "DELETE":
            return JSONResponse(project_memory.delete(str(p), eid))
        return JSONResponse(project_memory.update(str(p), eid, await _json(request)))

    async def api_memory_export(request: Request) -> Response:
        p = _repo_param(request)
        if not p:
            return _bad("klasör yok")
        out = _export_dir() / f"trio-hafiza-{p.name}-{time.strftime('%Y%m%d-%H%M')}.md"
        out.write_text(project_memory.export_markdown(str(p)), encoding="utf-8")
        return JSONResponse({"ok": True, "path": str(out)})

    routes = [
        Route("/", index),
        Route("/api/status", api_status),
        Route("/api/quota/{key}", api_quota),
        Route("/api/login/{key}", api_login, methods=["POST"]),
        Route("/api/pick-folder", api_pick_folder, methods=["POST"]),
        Route("/api/pick-files", api_pick_files, methods=["POST"]),
        Route("/api/settings", api_settings, methods=["GET", "POST"]),
        Route("/api/modes", api_modes),
        Route("/api/profiles", api_profiles),
        Route("/api/projects", api_projects),
        Route("/api/projects/pin", api_pin, methods=["POST"]),
        Route("/api/project", api_project_info),
        Route("/api/runs", api_start, methods=["POST"]),
        Route("/api/runs/active", api_active),
        Route("/api/runs/{rid}", api_run),
        Route("/api/runs/{rid}/diff", api_run_diff),
        Route("/api/runs/{rid}/events", api_events),
        Route("/api/runs/{rid}/approve", api_approve, methods=["POST"]),
        Route("/api/runs/{rid}/reject", api_reject, methods=["POST"]),
        Route("/api/runs/{rid}/cancel", api_cancel, methods=["POST"]),
        Route("/api/history", api_history),
        Route("/api/history/{rid}", api_history_detail),
        Route("/api/history/{rid}/export", api_history_export, methods=["POST"]),
        Route("/api/analytics", api_analytics),
        Route("/api/memory", api_memory, methods=["GET", "POST"]),
        Route("/api/memory/export", api_memory_export, methods=["POST"]),
        Route("/api/memory/{eid}", api_memory_item, methods=["PATCH", "DELETE"]),
        Mount("/static", app=StaticFiles(directory=str(STATIC)), name="static"),
    ]
    app = Starlette(routes=routes, middleware=[Middleware(TokenGuard, token=token)])
    app.state.token = token
    app.state.manager = manager
    return app
