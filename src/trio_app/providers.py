"""Provider status and sign-in, using only each vendor's official CLI commands.

Trio never sees passwords or tokens: sign-in opens the vendor's own login flow
(browser) in a Terminal window; status uses the CLI's own status command.
"""

from __future__ import annotations

import asyncio
import json
import platform
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from peers_mcp.core import child_env, resolve_bin, run_process


@dataclass(frozen=True)
class Provider:
    key: str            # "codex" | "claude" | "gemini"
    title: str
    binary: str         # executable name
    env_override: str   # env var with an explicit path
    login_args: tuple[str, ...]
    status_args: tuple[str, ...]
    plan_note: str
    install_hint: str


PROVIDERS: dict[str, Provider] = {
    "codex": Provider("codex", "OpenAI Codex", "codex", "TRIO_CODEX_BIN",
                      ("login",), ("login", "status"),
                      "ChatGPT Plus/Pro hesabı", "npm install -g @openai/codex"),
    "claude": Provider("claude", "Claude Code", "claude", "PEERS_CLAUDE_BIN",
                       ("auth", "login"), ("auth", "status"),
                       "Claude Pro/Max aboneliği", "curl -fsSL https://claude.ai/install.sh | bash"),
    "gemini": Provider("gemini", "Gemini (Antigravity CLI)", "agy", "PEERS_AGY_BIN",
                       ("login",), ("login", "--status"),
                       "Google hesabı (AI Pro önerilir)",
                       "curl -fsSL https://antigravity.google/cli/install.sh | bash"),
}


def binary_for(key: str) -> str | None:
    import os
    p = PROVIDERS[key]
    return resolve_bin(os.environ.get(p.env_override) or None, p.binary)


async def status(key: str) -> dict[str, Any]:
    p = PROVIDERS[key]
    b = binary_for(key)
    out: dict[str, Any] = {"key": key, "title": p.title, "plan": p.plan_note, "binary": b,
                           "installed": bool(b), "signed_in": False, "detail": "", "version": None,
                           "install_hint": p.install_hint}
    if not b:
        out["detail"] = "Kurulu değil"
        return out
    rc, vout, verr, _ = await run_process([b, "--version"], Path.home(), 20)
    out["version"] = ((vout or verr).strip().splitlines() or [""])[0][:120]
    rc, sout, serr, timed_out = await run_process([b, *p.status_args], Path.home(), 20)
    text = (sout or serr).strip()
    if timed_out:
        out["detail"] = "Durum komutu zaman aşımına uğradı"
        return out
    out["signed_in"] = rc == 0
    if key == "claude":
        try:
            info = json.loads(sout)
            method = info.get("authMethod")
            out["auth_method"] = method
            if method in ("api_key", "api_key_helper"):
                out["detail"] = "API anahtarıyla girişli (kullandıkça ödeme). Abonelik için yeniden giriş yap."
            elif method == "claude.ai":
                out["detail"] = "Claude aboneliğiyle girişli"
            elif rc == 0:
                out["detail"] = f"Girişli ({method})"
        except (json.JSONDecodeError, AttributeError):
            out["detail"] = text[:160]
    else:
        out["detail"] = text.splitlines()[0][:160] if text else ("Girişli" if rc == 0 else "Giriş yapılmamış")
    if not out["signed_in"] and not out["detail"]:
        out["detail"] = "Giriş yapılmamış"
    return out


async def all_status() -> list[dict[str, Any]]:
    return list(await asyncio.gather(*(status(k) for k in PROVIDERS)))


def login_command(key: str) -> list[str] | None:
    b = binary_for(key)
    if not b:
        return None
    return [b, *PROVIDERS[key].login_args]


def open_in_terminal(cmd: list[str]) -> dict[str, Any]:
    """Run an interactive command in a new Terminal.app window (macOS)."""
    line = " ".join(shlex.quote(c) for c in cmd)
    path = child_env()["PATH"]
    script_line = f"export PATH={shlex.quote(path)}; clear; {line}; echo; echo 'Bitti. Bu pencereyi kapatıp Trio'\"'\"'da Durumu yenile.'"
    if platform.system() != "Darwin":
        return {"ok": False, "error": "Terminal ile giriş yalnızca macOS'ta destekleniyor", "command": line}
    applescript = (
        'tell application "Terminal"\n'
        "  activate\n"
        f"  do script {json.dumps(script_line)}\n"
        "end tell"
    )
    res = subprocess.run(["osascript", "-e", applescript], capture_output=True, text=True)
    if res.returncode != 0:
        return {"ok": False, "error": res.stderr.strip() or "osascript başarısız", "command": line}
    return {"ok": True, "command": line}


def login(key: str) -> dict[str, Any]:
    if key not in PROVIDERS:
        return {"ok": False, "error": "bilinmeyen sağlayıcı"}
    cmd = login_command(key)
    if not cmd:
        return {"ok": False, "error": f"{PROVIDERS[key].title} kurulu değil. Kurulum: {PROVIDERS[key].install_hint}"}
    return open_in_terminal(cmd)


def pick_folder() -> dict[str, Any]:
    """Native macOS folder chooser."""
    if platform.system() != "Darwin":
        return {"ok": False, "error": "Klasör seçici yalnızca macOS'ta; yolu elle yaz."}
    res = subprocess.run(
        ["osascript", "-e", 'POSIX path of (choose folder with prompt "Trio: proje klasörünü seç")'],
        capture_output=True, text=True)
    if res.returncode != 0:
        return {"ok": False, "error": "iptal edildi"}
    return {"ok": True, "path": res.stdout.strip().rstrip("/")}


# --------------------------------------------------------------------------- #
# Provider-reported quota (only where the vendor CLI exposes it without a model call)
# --------------------------------------------------------------------------- #

QUOTA_SOURCES = {
    # agy documents `agy usage`: "shows model quota without starting the TUI".
    "gemini": ("usage",),
}


async def quota(key: str) -> dict[str, Any]:
    """Raw provider-reported quota text. Never estimated, never converted from tokens."""
    if key not in PROVIDERS:
        return {"ok": False, "error": "bilinmeyen sağlayıcı"}
    args = QUOTA_SOURCES.get(key)
    if not args:
        return {"ok": True, "available": False, "source": "unavailable",
                "detail": "Bu sağlayıcının CLI'ı kota bilgisini etkileşimsiz olarak vermiyor."}
    b = binary_for(key)
    if not b:
        return {"ok": False, "error": "kurulu değil"}
    rc, out, err, timed_out = await run_process([b, *args], Path.home(), 30)
    text = (out or err).strip()
    if timed_out or rc != 0:
        return {"ok": False, "source": "provider", "error": text[-400:] or "komut başarısız"}
    return {"ok": True, "available": True, "source": "provider", "command": " ".join([PROVIDERS[key].binary, *args]),
            "text": text[:4000], "fetched_at": __import__("time").time()}


# --------------------------------------------------------------------------- #
# macOS helpers: notifications and file chooser
# --------------------------------------------------------------------------- #

def notify(title: str, body: str) -> bool:
    if platform.system() != "Darwin":
        return False
    script = f"display notification {json.dumps(body)} with title {json.dumps(title)}"
    return subprocess.run(["osascript", "-e", script], capture_output=True).returncode == 0


def pick_files(base: str | None = None) -> dict[str, Any]:
    """Native chooser for files to point Codex at; returns paths relative to the project when possible."""
    if platform.system() != "Darwin":
        return {"ok": False, "error": "Dosya seçici yalnızca macOS'ta."}
    loc = f' default location (POSIX file {json.dumps(base)})' if base else ""
    script = ('set fs to choose file with prompt "Trio: Codex\'in önce bakacağı dosyaları seç"'
              f'{loc} with multiple selections allowed\n'
              'set out to ""\nrepeat with f in fs\nset out to out & POSIX path of f & linefeed\nend repeat\nreturn out')
    res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    if res.returncode != 0:
        return {"ok": False, "error": "iptal edildi"}
    paths = [p for p in res.stdout.splitlines() if p.strip()]
    if base:
        b = Path(base).resolve()
        rel = []
        for p in paths:
            try:
                rel.append(str(Path(p).resolve().relative_to(b)))
            except ValueError:
                rel.append(p)
        paths = rel
    return {"ok": True, "paths": paths}
