"""Machine operation signatures — one table drives parser, checker and docs.

Each arg spec is (keyword, dimension, required). `keyword=None` means the
argument is positional (`grind 18g at 12`); everything else is written as
`keyword value` (`extract at 9bar to 36g timeout 40s`).

dimension is one of:
    scalar | mass | volume | time | temp | pressure | force | string
"""

from __future__ import annotations

from typing import NamedTuple


class ArgSpec(NamedTuple):
    key: str | None
    dim: str
    required: bool


class OpSpec(NamedTuple):
    args: tuple[ArgSpec, ...]
    record: str
    summary: str


def _a(key: str | None, dim: str, required: bool = True) -> ArgSpec:
    return ArgSpec(key, dim, required)


OP_SPECS: dict[str, OpSpec] = {
    "ready": OpSpec(
        (_a("within", "temp", False), _a("timeout", "time", False)),
        "ready",
        "wait until the boiler is within `within` of its target (default 1°C)",
    ),
    "grind": OpSpec(
        (_a(None, "mass"), _a("at", "scalar")),
        "grind",
        "grind a dose at a stepless setting (1 = finest, 40 = coarsest)",
    ),
    "tamp": OpSpec(
        (_a(None, "force"),),
        "tamp",
        "tamp the puck at a force",
    ),
    "preinfuse": OpSpec(
        (_a(None, "time"), _a("at", "pressure")),
        "preinfuse",
        "wet the puck at low pressure for a duration",
    ),
    "extract": OpSpec(
        (_a("at", "pressure"), _a("to", "mass"), _a("timeout", "time")),
        "extract",
        "extract at pressure until the cup reaches a weight",
    ),
    "steam": OpSpec(
        (_a(None, "volume"), _a("to", "temp"), _a("froth", "scalar", False)),
        "steam",
        "steam a volume of milk to a temperature with optional aeration",
    ),
    "pour": OpSpec(
        (_a(None, "volume"), _a("of", "string", False)),
        "pour",
        "pour milk (default) or water into the cup",
    ),
    "purge": OpSpec((), "purge", "flush the group head"),
    "serve": OpSpec(
        (_a(None, "string", False),),
        "serve",
        "present the drink; optionally label it",
    ),
}

RECORD_FIELDS: dict[str, dict[str, str]] = {
    "ready": {"ok": "bool", "time": "time", "temp": "temp"},
    "grind": {"dose": "mass", "step": "scalar", "time": "time", "fines": "scalar"},
    "tamp": {"force": "force", "time": "time"},
    "preinfuse": {"time": "time", "pressure": "pressure", "yield": "mass"},
    "extract": {
        "yield": "mass",
        "time": "time",
        "temp": "temp",
        "pressure": "pressure",
        "ok": "bool",
        "quality": "scalar",
        "ratio": "scalar",
    },
    "steam": {"volume": "volume", "temp": "temp", "time": "time", "foam": "scalar"},
    "pour": {"volume": "volume", "time": "time"},
    "purge": {"time": "time"},
    "serve": {"time": "time"},
}

RECIPE_RECORD = {"ok": "bool", "time": "time"}

MACHINE_KEYS: dict[str, str] = {
    "boiler": "temp",
    "ambient": "temp",
    "max_pressure": "pressure",
    "grinder": "string",
}

DEFAULTS: dict[str, object] = {
    "boiler": 93.0,
    "ambient": 21.0,
    "max_pressure": 12.0,
    "grinder": "generic",
}

# Hard safety envelope of the simulator; declarations may tighten it, never
# loosen it.
SAFE_BOILER_MAX_C = 98.0
SAFE_BOILER_TARGET_MAX_C = 96.0
SAFE_PRESSURE_MAX_BAR = 13.0
SAFE_MILK_MAX_C = 75.0
