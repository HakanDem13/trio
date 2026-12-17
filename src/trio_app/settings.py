"""User settings for the Trio app, stored as JSON in ~/.config/trio/settings.json.

Unknown keys are ignored, missing keys fall back to defaults, so older files stay compatible.
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

DEFAULTS: dict[str, Any] = {
    "version": 1,
    "language": "tr",                       # "tr" | "en"
    "appearance": {"theme": "system",       # "system" | "light" | "dark"
                   "density": "comfortable"},  # "comfortable" | "compact"
    "execution": {
        "default_mode": "balanced",         # solo | eco | balanced | pro
        "require_approval": True,
        "network": False,
        "default_profile": "default",
    },
    "lead_agent": "codex",                  # only codex can lead in this version
    "agents": {"claude": {"enabled": True}, "gemini": {"enabled": True}},
    "memory": {"auto_capture": True, "inject": True},
    "notifications": {"enabled": True},
    "budgets": {"warn_tokens_per_run": 0},  # 0 = off; locally measured tokens
    "pinned_projects": [],
}

CHOICES = {
    ("language",): {"tr", "en"},
    ("appearance", "theme"): {"system", "light", "dark"},
    ("appearance", "density"): {"comfortable", "compact"},
    ("execution", "default_mode"): {"solo", "eco", "balanced", "pro"},
    ("lead_agent",): {"codex"},
}


def config_dir() -> Path:
    return Path(os.environ.get("TRIO_CONFIG_DIR", "~/.config/trio")).expanduser()


def settings_path() -> Path:
    return config_dir() / "settings.json"


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if k not in base:
            continue                      # drop unknown keys
        if isinstance(base[k], dict) and isinstance(v, dict):
            out[k] = _merge(base[k], v)
        elif isinstance(base[k], bool):
            out[k] = bool(v) if isinstance(v, (bool, int)) else base[k]
        elif isinstance(base[k], int) and not isinstance(base[k], bool):
            try:
                out[k] = max(0, int(v))
            except (TypeError, ValueError):
                pass
        elif isinstance(base[k], list):
            out[k] = [str(x) for x in v][:50] if isinstance(v, list) else base[k]
        else:
            out[k] = str(v)
    return out


def _validate(s: dict) -> dict:
    for path, allowed in CHOICES.items():
        node = s
        for key in path[:-1]:
            node = node[key]
        if node[path[-1]] not in allowed:
            d = DEFAULTS
            for key in path[:-1]:
                d = d[key]
            node[path[-1]] = d[path[-1]]
    return s


def load() -> dict:
    try:
        raw = json.loads(settings_path().read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raw = {}
    except (OSError, json.JSONDecodeError):
        raw = {}
    return _validate(_merge(DEFAULTS, raw))


def save(patch: dict) -> dict:
    """Deep-merge `patch` into the current settings and persist."""
    current = load()
    merged = _validate(_merge(current, patch if isinstance(patch, dict) else {}))
    p = settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)
    return merged


def enabled_consultants(s: dict | None = None) -> list[str]:
    s = s or load()
    return [a for a in ("claude", "gemini") if s["agents"].get(a, {}).get("enabled", True)]
