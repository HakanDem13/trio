"""Reusable review profiles (roles + budgets), shared by every project.

Global file: ~/.config/peers-mcp/profiles.toml (override path with PEERS_PROFILES).
Project-specific context is NOT stored here; the lead agent passes it per call
(`project_context`), usually taken from the repo's AGENTS.md.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, fields, replace
from pathlib import Path


@dataclass(frozen=True)
class Profile:
    name: str = "default"
    claude_role: str = ("Software architecture, API/design and user-experience reviewer. "
                        "Look for structural problems, unclear responsibilities and UX friction.")
    gemini_role: str = ("Performance, testing and edge-case reviewer. Look for slow paths, "
                        "resource use, missing tests and scenarios nobody considered.")
    max_items: int = 5
    max_words_per_item: int = 40
    max_brief_words: int = 300
    max_context_words: int = 120
    language: str = "tr"


BUILTIN = {"default": Profile()}

EXAMPLE_TOML = """\
# ~/.config/peers-mcp/profiles.toml
# Shared by all projects. Per-project context belongs in each repo's AGENTS.md.

[profiles.default]
claude_role = "Software architecture, API/design and user-experience reviewer."
gemini_role = "Performance, testing and edge-case reviewer."
max_items = 5
max_words_per_item = 40
max_brief_words = 300     # brief = goal + constraints + decision question
max_context_words = 120   # short project context passed by the lead agent
language = "tr"

[profiles.android-tv]
claude_role = "Android TV architecture and UX reviewer: D-pad focus, navigation, Leanback/Compose for TV."
gemini_role = "Android performance and test reviewer: cold start, memory, list rendering, instrumentation tests."

[profiles.data]
claude_role = "Data pipeline design and API reviewer."
gemini_role = "Data quality, performance and test-case reviewer (nulls, skew, large inputs)."
"""


def profiles_path() -> Path:
    return Path(os.environ.get("PEERS_PROFILES", "~/.config/peers-mcp/profiles.toml")).expanduser()


def load_profiles() -> tuple[dict[str, Profile], str | None]:
    """Built-in default merged with the user's file. Returns (profiles, error_or_None)."""
    out = dict(BUILTIN)
    path = profiles_path()
    if not path.exists():
        return out, None
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8")).get("profiles", {})
    except (tomllib.TOMLDecodeError, OSError) as exc:
        return out, f"could not read {path}: {exc}"
    allowed = {f.name for f in fields(Profile)} - {"name"}
    for name, values in data.items():
        if not isinstance(values, dict):
            continue
        clean = {k: v for k, v in values.items() if k in allowed}
        # Every profile inherits from the (possibly customised) default.
        base = out["default"] if name != "default" else Profile()
        out[name] = replace(base, name=name, **clean)
    return out, None


def get_profile(name: str | None) -> tuple[Profile | None, str | None]:
    profiles, err = load_profiles()
    key = name or "default"
    if key not in profiles:
        return None, f"unknown profile '{key}'. Available: {sorted(profiles)}" + (f" ({err})" if err else "")
    return profiles[key], err
