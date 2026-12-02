"""Where the shipped assets live, both from a checkout and from a wheel."""

from __future__ import annotations

import os
from pathlib import Path


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def web_dir() -> Path:
    override = os.environ.get("CREMA_WEB")
    if override:
        return Path(override)
    return project_root() / "web"


def recipes_dir() -> Path:
    override = os.environ.get("CREMA_RECIPES")
    if override:
        return Path(override)
    return project_root() / "recipes"
