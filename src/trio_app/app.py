"""Entry point: start the local server and show it in a native macOS window (pywebview),
falling back to the default browser."""

from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from . import __version__
from .web import create_app


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_ready(url: str, timeout: float = 15) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            with urllib.request.urlopen(url, timeout=1):
                return True
        except Exception:  # noqa: BLE001
            time.sleep(0.1)
    return False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="trio-app", description="Trio: Codex + Claude + Gemini")
    ap.add_argument("--version", action="version", version=f"trio {__version__}")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--browser", action="store_true", help="open in the default browser instead of a window")
    ap.add_argument("--no-open", action="store_true", help="only serve (for testing)")
    args = ap.parse_args(argv)

    port = args.port or _free_port()
    app = create_app()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}/"
    if not _wait_ready(url):
        print("Trio sunucusu başlatılamadı", file=sys.stderr)
        return 1
    print(f"Trio {__version__} çalışıyor: {url}", flush=True)

    if args.no_open:
        try:
            while thread.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        server.should_exit = True
        return 0

    use_window = not args.browser and os.environ.get("TRIO_BROWSER") != "1"
    if use_window:
        try:
            import webview  # pywebview (optional, macOS: WKWebView)
        except ImportError:
            use_window = False
    if use_window:
        webview.create_window("Trio", url, width=1320, height=880, min_size=(1000, 680))
        webview.start()            # blocks until the window is closed
        server.should_exit = True
        thread.join(timeout=5)
        return 0

    webbrowser.open(url)
    print("Tarayıcıda açıldı. Kapatmak için bu pencerede Ctrl+C.", flush=True)
    try:
        while thread.is_alive():
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    server.should_exit = True
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
