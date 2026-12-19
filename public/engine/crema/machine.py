"""A deterministic virtual espresso machine.

Everything is simulated on a virtual clock in fixed 10 ms steps, so a 90 s
recipe runs in milliseconds and always produces the same trace for a given
seed. The model is deliberately small but physically motivated:

  * boiler: first-order heater with thermal loss and load from brewing/steam
  * puck: flow = k * pressure / resistance(grind), plus channeling noise
  * milk: linear heating with a hard scald limit
  * safety envelope: boiler, group pressure and milk temperature trip faults

The runtime only talks to this class through the methods at the bottom, so a
real machine driver can replace it without touching the language.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any

from .builtins_spec import SAFE_BOILER_MAX_C, SAFE_MILK_MAX_C
from .errors import MachineFault
from .values import Quantity

DT = 0.01
SAMPLE_DT = 0.1


@dataclass
class MachineConfig:
    name: str = "Crema Sim"
    boiler: float = 93.0
    ambient: float = 21.0
    max_pressure: float = 12.0
    grinder: str = "generic"

    @classmethod
    def from_decl(cls, decl: Any) -> "MachineConfig":
        if decl is None:
            return cls()
        values: dict[str, Any] = {}
        for key, expr in decl.entries.items():
            # Literals were already validated by the checker; tolerate the
            # direct path for tests that skip sema.
            from .sema import const_eval

            value = const_eval(expr, {})
            if isinstance(value, Quantity):
                values[key] = value.mag
            else:
                values[key] = value
        cfg = cls(name=decl.name)
        for key in ("boiler", "ambient", "max_pressure"):
            if key in values:
                setattr(cfg, key, float(values[key]))
        if "grinder" in values:
            cfg.grinder = str(values["grinder"])
        return cfg


@dataclass
class Shot:
    cup_g: float = 0.0
    extract_s: float = 0.0
    brew_c: float = 0.0
    pressure_avg: float = 0.0
    pressure_std: float = 0.0
    dose_g: float = 0.0
    quality: float = 0.0
    ratio: float = 0.0
    ok: bool = True
    grind_step: float = 0.0
    target_c: float = 93.0

    def to_record(self) -> dict[str, Any]:
        return {
            "yield": Quantity(self.cup_g, "mass"),
            "time": Quantity(self.extract_s, "time"),
            "temp": Quantity(self.brew_c, "temp"),
            "pressure": Quantity(self.pressure_avg, "pressure"),
            "ok": self.ok,
            "quality": Quantity(self.quality),
            "ratio": Quantity(self.ratio),
        }


@dataclass
class SteamResult:
    volume_ml: float
    temp_c: float
    time_s: float
    foam: float


def gauss(x: float, mu: float, sigma: float) -> float:
    return math.exp(-0.5 * ((x - mu) / sigma) ** 2)


def score_shot(shot: Shot) -> float:
    ratio_s = gauss(shot.ratio, 2.0, 0.45)
    time_s = gauss(shot.extract_s, 27.0, 7.5)
    temp_s = gauss(shot.brew_c, shot.target_c, 1.2)
    stable_s = gauss(shot.pressure_std, 0.0, 0.8)
    score = 100 * (0.35 * ratio_s + 0.40 * time_s + 0.15 * temp_s + 0.10 * stable_s)
    # A shot that runs far outside the 20–35 s window is structurally wrong even
    # if it hit the target weight: it is either choked or gushing.
    if shot.extract_s < 15.0:
        score *= 0.72
    elif shot.extract_s > 45.0:
        score *= 0.8
    if not shot.ok:
        score *= 0.55
    return round(score, 1)


class SimMachine:
    def __init__(self, cfg: MachineConfig | None = None, seed: int = 7):
        self.cfg = cfg or MachineConfig()
        self.rng = random.Random(seed)
        self.t = 0.0
        self.boiler_target = self.cfg.boiler
        self.boiler = self.cfg.ambient
        self.ambient = self.cfg.ambient
        self.pressure = 0.0
        self.pump = 0.0
        self.mode = "idle"  # idle | preinfuse | extract
        self.flow_gps = 0.0

        self.basket_g = 0.0
        self.grind_step: float | None = None
        self.dose_g = 0.0
        self.tamped = False
        self.resistance = 1.0
        self.channel = 0.0

        self.cup_g = 0.0
        self.cup_ml = 0.0

        self.milk_ml = 0.0
        self.milk_c = 4.0
        self.milk_ready = False
        self.steam_active = False
        self.steam_target = 60.0
        self.froth_level = 0.0

        self.last_shot: Shot | None = None
        self.last_steam: SteamResult | None = None

        self.shot_origin = 0.0
        self._shot_start_g = 0.0
        self._shot_start_t = 0.0
        self._shot_temps: list[float] = []
        self._shot_pressures: list[float] = []
        self._shot_ok = True

        self.samples: list[dict[str, float]] = []
        self._last_sample = -1.0

    # -- physics ---------------------------------------------------------
    def advance_to(self, target_t: float) -> None:
        if target_t < self.t:
            return
        # Guard against absurd waits; the runtime has its own budget too.
        if target_t - self.t > 3600:
            raise MachineFault("simulated time budget exceeded")
        while self.t < target_t - 1e-12:
            h = min(DT, target_t - self.t)
            self._step(h)

    def _step(self, h: float) -> None:
        self.t += h

        # boiler: thermostat with a small proportional band, plus thermal load
        if self.boiler < self.boiler_target - 0.4:
            heater = 1.9
        elif self.boiler > self.boiler_target + 0.4:
            heater = 0.0
        else:
            heater = 0.95
        load = 0.0
        if self.mode == "extract":
            load += 0.34 * (self.flow_gps / 1.3)
        if self.steam_active:
            load += 0.44
        loss = 0.006 * (self.boiler - self.ambient)
        self.boiler += (heater - load - loss) * h
        self.boiler = max(self.ambient, self.boiler)
        if self.boiler > SAFE_BOILER_MAX_C:
            self._record_sample()
            raise MachineFault(
                f"boiler overheat: {self.boiler:.1f} °C "
                f"(limit {SAFE_BOILER_MAX_C:.0f} °C)"
            )

        # group pressure follows the pump with a short lag
        if self.pump > 0:
            self.pressure += (self.pump - self.pressure) * (h / 0.35)
        else:
            self.pressure += (0.0 - self.pressure) * (h / 0.9)
        self.pressure = max(0.0, self.pressure)
        if self.pressure > self.cfg.max_pressure + 0.25:
            self._record_sample()
            raise MachineFault(
                f"group overpressure: {self.pressure:.1f} bar "
                f"(limit {self.cfg.max_pressure:.1f} bar)"
            )

        # puck flow
        self.flow_gps = 0.0
        if self.mode in ("extract", "preinfuse") and self.basket_g > 0:
            base = 0.145 * self.pressure / self.resistance
            jitter = 1.0 + self.rng.uniform(-0.015, 0.015)
            self.flow_gps = max(0.0, base * (1.0 + self.channel) * jitter)
            self.cup_g += self.flow_gps * h
            self.cup_ml += self.flow_gps * h
            if self.mode == "extract":
                self._shot_temps.append(self.boiler)
                self._shot_pressures.append(self.pressure)

        # milk
        if self.steam_active:
            self.milk_c += 2.4 * h
            if self.milk_c > SAFE_MILK_MAX_C:
                self._record_sample()
                raise MachineFault(
                    f"milk scald: {self.milk_c:.1f} °C "
                    f"(limit {SAFE_MILK_MAX_C:.0f} °C)"
                )

        if self.t - self._last_sample >= SAMPLE_DT - 1e-9:
            self._record_sample()

    def _record_sample(self) -> None:
        """Append one telemetry point. Faults record the tripping instant."""
        self.samples.append(
            {
                "t": round(self.t, 2),
                "boiler": round(self.boiler, 2),
                "pressure": round(self.pressure, 2),
                "weight": round(self.cup_g, 2),
                "milk": round(self.milk_c, 2),
                "flow": round(self.flow_gps, 2),
            }
        )
        self._last_sample = self.t

    # -- group head ------------------------------------------------------
    def load_basket(self, dose_g: float, step: float) -> dict[str, Any]:
        if self.basket_g > 0:
            raise MachineFault("basket is already loaded — extract or dump first")
        if self.mode != "idle":
            raise MachineFault("cannot grind while the group is running")
        self.dose_g = dose_g
        self.basket_g = dose_g
        self.grind_step = step
        self.tamped = False
        self.shot_origin = self.cup_g
        # finer setting -> higher resistance; clamp to keep the model sane
        self.resistance = math.exp((12.0 - step) / 7.0)
        self.resistance = min(8.0, max(0.18, self.resistance))
        fines = max(0.05, min(0.95, (20.0 - step) / 20.0))
        return {"dose": Quantity(dose_g, "mass"), "step": Quantity(step), "fines": Quantity(fines)}

    def tamp(self, force_n: float) -> None:
        if self.basket_g <= 0:
            raise MachineFault("nothing to tamp — grind first")
        if self.mode != "idle":
            raise MachineFault("cannot tamp while the group is running")
        self.tamped = True

    def begin_preinfuse(self, pressure: float) -> float:
        if self.mode != "idle":
            raise MachineFault("group is busy")
        if self.basket_g <= 0:
            raise MachineFault("basket is empty — grind first")
        if not self.tamped:
            raise MachineFault("puck is not tamped")
        self.mode = "preinfuse"
        self.pump = pressure
        self.shot_origin = self.cup_g
        return self.cup_g

    def end_preinfuse(self) -> None:
        self.mode = "idle"
        self.pump = 0.0

    def begin_extract(self, pressure: float) -> float:
        if self.mode != "idle":
            raise MachineFault("group is busy — another extraction is running")
        if self.basket_g <= 0:
            raise MachineFault("basket is empty — grind first")
        if not self.tamped:
            raise MachineFault("puck is not tamped")
        self.mode = "extract"
        self.pump = pressure
        self._shot_start_g = self.shot_origin
        self._shot_start_t = self.t
        self._shot_temps = []
        self._shot_pressures = []
        self._shot_ok = True
        step = self.grind_step or 12.0
        self.channel = self.rng.uniform(-0.01, 0.04) + max(0.0, (9.0 - step)) * 0.012
        return self.shot_origin

    def end_extract(self, ok: bool = True) -> Shot:
        self._shot_ok = ok
        self.mode = "idle"
        self.pump = 0.0
        temps = self._shot_temps or [self.boiler]
        pressures = self._shot_pressures or [0.0]
        mean_p = sum(pressures) / len(pressures)
        var_p = sum((p - mean_p) ** 2 for p in pressures) / len(pressures)
        shot_yield = max(0.0, self.cup_g - self._shot_start_g)
        shot = Shot(
            cup_g=shot_yield,
            extract_s=max(0.0, self.t - self._shot_start_t),
            brew_c=sum(temps) / len(temps),
            pressure_avg=mean_p,
            pressure_std=math.sqrt(var_p),
            dose_g=self.dose_g,
            ratio=(shot_yield / self.dose_g) if self.dose_g else 0.0,
            ok=ok,
            grind_step=self.grind_step or 0.0,
            target_c=self.boiler_target,
        )
        shot.quality = score_shot(shot)
        self.last_shot = shot
        # knock the puck out automatically so repeat loops are safe
        self.basket_g = 0.0
        self.dose_g = 0.0
        self.tamped = False
        self.grind_step = None
        self.resistance = 1.0
        return shot

    # -- steam / pour ----------------------------------------------------
    def begin_steam(self, volume_ml: float, target_c: float, froth: float) -> None:
        if self.steam_active:
            raise MachineFault("steam wand is busy")
        if target_c > SAFE_MILK_MAX_C:
            raise MachineFault(
                f"steam target {target_c:.0f} °C exceeds the scald limit "
                f"{SAFE_MILK_MAX_C:.0f} °C"
            )
        self.steam_active = True
        self.milk_ml = volume_ml
        self.milk_c = 4.0
        self.milk_ready = False
        self.steam_target = target_c
        self.froth_level = max(0.0, min(1.0, froth))
        self._steam_start = self.t

    def end_steam(self) -> SteamResult:
        self.steam_active = False
        self.milk_ready = True
        foam = max(0.0, min(1.0, 0.18 + 0.75 * self.froth_level - 0.01 * max(0.0, self.milk_c - 66)))
        result = SteamResult(
            volume_ml=self.milk_ml,
            temp_c=self.milk_c,
            time_s=self.t - self._steam_start,
            foam=foam,
        )
        self.last_steam = result
        return result

    def pour(self, volume_ml: float, source: str) -> None:
        if volume_ml <= 0:
            raise MachineFault("pour volume must be positive")
        if source == "milk":
            if not self.milk_ready or self.milk_ml < volume_ml - 1e-6:
                raise MachineFault("not enough steamed milk in the pitcher")
            self.milk_ml -= volume_ml
            self.milk_ready = self.milk_ml > 1e-6
        elif source != "water":
            raise MachineFault(f"unknown pour source '{source}'")
        self.cup_ml += volume_ml
        self.cup_g += volume_ml * (1.03 if source == "milk" else 1.0)

    def purge(self) -> None:
        if self.mode != "idle":
            raise MachineFault("cannot purge while the group is running")

    def serve(self) -> dict[str, float]:
        return {"cup_ml": self.cup_ml, "cup_g": self.cup_g, "milk_ml": self.milk_ml}

    def metrics(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "duration_s": round(self.t, 2),
            "boiler_target_c": self.boiler_target,
            "boiler_final_c": round(self.boiler, 2),
            "cup_ml": round(self.cup_ml, 1),
            "cup_g": round(self.cup_g, 1),
        }
        if self.last_shot is not None:
            s = self.last_shot
            out["shot"] = {
                "yield_g": round(s.cup_g, 1),
                "time_s": round(s.extract_s, 1),
                "ratio": round(s.ratio, 2),
                "brew_temp_c": round(s.brew_c, 1),
                "pressure_bar": round(s.pressure_avg, 2),
                "quality": s.quality,
                "grind_step": s.grind_step,
            }
        if self.last_steam is not None:
            st = self.last_steam
            out["milk"] = {
                "volume_ml": round(st.volume_ml, 0),
                "temp_c": round(st.temp_c, 1),
                "foam": round(st.foam, 2),
            }
        return out
