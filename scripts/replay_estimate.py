#!/usr/bin/env python3
"""Replay a Home Assistant history export through the water estimator, offline.

Runs the robot's recorded entity states through this checkout's estimator and,
optionally, through another version's (for example 5.16.1), and prints every
tank that ended in an empty-tank signal: the water each version predicted
against the tank's usable capacity, the error and whether the tank taught the
calibration. Nothing is sent anywhere; Home Assistant is not needed.

Inputs
  history   JSON from /api/history/period (a list of lists of state objects, or
            one flat list) or a CSV export of the History panel with the columns
            entity_id,state,last_changed (attributes cannot be carried by CSV; the
            area/time units default to m2 and minutes).
  device    the robot's effective device as JSON (the "effective" block of the
            integration's diagnostics download), or build one with
            --platform/--map from the robot's entities and translation keys.

Refills and empties that only exist as button presses in the card are not in
the entity history: pass them with --refill/--empty (ISO time, repeatable).
Docks that report the clean tank empty are replayed from their sensor.

Examples
  python3 scripts/replay_estimate.py history.json --device device.json \\
      --refill 2026-12-01T08:00 --empty 2026-12-09T10:31 --baseline-ref v5.16.1
  python3 scripts/replay_estimate.py history.csv --platform ecovacs \\
      --manufacturer Ecovacs --model-id k2iwaq --vacuum vacuum.t90 \\
      --map sensor.t90_area=stats_area --map number.t90_water=water_amount ...
"""
from __future__ import annotations

import argparse
import csv
import importlib
import json
import subprocess
import sys
import tempfile
import types
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "custom_components" / "ha_vacuum_water_monitor"
HEARTBEAT_MS = 60_000
# The integration ticks every minute; after this long without a change nothing
# new can happen (a run is settled after 10 idle minutes), so the replay skips ahead.
HEARTBEAT_SPAN_MS = 30 * 60_000
DEFAULT_UNITS = {"area": "m²", "time": "min"}


class _State:
    def __init__(self, state: str, attributes: dict[str, Any] | None = None):
        self.state, self.attributes = state, attributes or {}


class _Hass:
    def __init__(self, values: dict[str, _State]):
        self.states = types.SimpleNamespace(get=values.get)
        self.config = types.SimpleNamespace(units=types.SimpleNamespace(length_unit="km"))


def _stub_homeassistant() -> None:
    ha = sys.modules.setdefault("homeassistant", types.ModuleType("homeassistant"))
    core = sys.modules.setdefault("homeassistant.core", types.ModuleType("homeassistant.core"))
    core.HomeAssistant = getattr(core, "HomeAssistant", object)
    helpers = sys.modules.setdefault("homeassistant.helpers", types.ModuleType("homeassistant.helpers"))
    storage = sys.modules.setdefault("homeassistant.helpers.storage", types.ModuleType("homeassistant.helpers.storage"))
    if not hasattr(storage, "Store"):
        class _Store:
            def __init__(self, *args, **kwargs):
                self._data = None

            async def async_load(self):
                return self._data

            async def async_save(self, data):
                self._data = data
        storage.Store = _Store
    ha.core, ha.helpers, helpers.storage = core, helpers, storage


def load_estimator(package_dir: Path, name: str) -> types.SimpleNamespace:
    """Import one version of the integration's pure modules under its own name."""
    _stub_homeassistant()
    pkg = types.ModuleType(name)
    pkg.__path__ = [str(package_dir)]
    sys.modules[name] = pkg
    module = lambda leaf: importlib.import_module(f"{name}.{leaf}")  # noqa: E731
    return types.SimpleNamespace(tick=module("tick"), refill=module("refill"), discovery=module("discovery"),
                                 sc=module("sensor_calculations"), estimation=module("estimation"))


def baseline_from_ref(ref: str, workdir: Path) -> Path:
    """Extract custom_components of a git ref (tag) of this repository."""
    archive = subprocess.run(["git", "-C", str(ROOT), "archive", ref, "custom_components/ha_vacuum_water_monitor"],
                             check=True, capture_output=True).stdout
    subprocess.run(["tar", "-x", "-C", str(workdir)], input=archive, check=True)
    return workdir / "custom_components" / "ha_vacuum_water_monitor"


def _ts(value: Any) -> int:
    if isinstance(value, (int, float)):
        return int(value if value > 10**11 else value * 1000)
    text = str(value).strip().replace("Z", "+00:00")
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.timestamp() * 1000)


def read_history(path: Path) -> list[tuple[int, str, _State]]:
    """(ts, entity_id, state) for every recorded change, oldest first."""
    events = []
    if path.suffix.lower() == ".csv":
        with path.open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                attributes = {}
                if row.get("attributes"):
                    try:
                        attributes = json.loads(row["attributes"])
                    except json.JSONDecodeError:
                        attributes = {}
                events.append((_ts(row["last_changed"]), row["entity_id"], _State(row["state"], attributes)))
    else:
        payload = json.loads(path.read_text(encoding="utf-8"))
        rows = [item for group in payload for item in (group if isinstance(group, list) else [group])]
        current = None
        for item in rows:
            entity = item.get("entity_id") or current
            current = entity
            stamp = item.get("last_changed") or item.get("last_updated") or item.get("lu") or item.get("lc")
            if entity and stamp is not None:
                events.append((_ts(stamp), entity, _State(str(item.get("state", item.get("s"))),
                                                          item.get("attributes") or item.get("a") or {})))
    return sorted(events, key=lambda event: event[0])


def build_device(args: argparse.Namespace, estimator: types.SimpleNamespace) -> dict[str, Any]:
    if args.device:
        device = json.loads(Path(args.device).read_text(encoding="utf-8"))
        return device.get("effective", device) if isinstance(device, dict) else device
    if not (args.platform and args.vacuum and args.map):
        raise SystemExit("give --device, or --platform, --vacuum and --map entity=translation_key")
    entities = [{"entity_id": args.vacuum, "platform": args.platform, "device_id": "d1", "unique_id": args.vacuum}]
    for item in args.map:
        entity, _, key = item.partition("=")
        entities.append({"entity_id": entity, "platform": args.platform, "device_id": "d1", "unique_id": entity,
                         "translation_key": key})
    devices = [{"id": "d1", "manufacturer": args.manufacturer, "model": args.model, "model_id": args.model_id}]
    descriptor = estimator.discovery.discover_descriptors(entities, devices, {})[0]
    settings = {"capacity_ml": args.capacity} if args.capacity else {}
    built = estimator.sc.build_vacuum_devices(settings, {}, [descriptor])
    return estimator.sc.apply_custom_calibration(built[0], settings)


def _with_units(entity: str, state: _State, device: dict[str, Any]) -> _State:
    if state.attributes.get("unit_of_measurement"):
        return state
    if entity == device.get("area_sensor"):
        return _State(state.state, {**state.attributes, "unit_of_measurement": DEFAULT_UNITS["area"]})
    if entity == device.get("duration_sensor"):
        return _State(state.state, {**state.attributes, "unit_of_measurement": DEFAULT_UNITS["time"]})
    return state


def replay(estimator: types.SimpleNamespace, device: dict[str, Any], events: list[tuple[int, str, _State]],
           refills: list[int], empties: list[int]) -> list[dict[str, Any]]:
    """Every tank that ended in an empty-tank signal, as the estimator scored it."""
    if not events:
        return []
    values: dict[str, _State] = {}
    state: dict[str, Any] = {"used_ml": 0, "initialized": True, "last_reset_ts": events[0][0],
                             "cycle_full_confirmed": bool(refills and refills[0] <= events[0][0])}
    marks = sorted([(ts, "refill") for ts in refills] + [(ts, "empty") for ts in empties])
    times = sorted({ts for ts, _, _ in events} | {ts for ts, _ in marks})
    schedule = []
    for index, ts in enumerate(times):
        schedule.append(ts)
        following = times[index + 1] if index + 1 < len(times) else ts
        beat = ts + HEARTBEAT_MS
        while beat < following and beat - ts <= HEARTBEAT_SPAN_MS:
            schedule.append(beat)
            beat += HEARTBEAT_MS
    tanks: list[dict[str, Any]] = []
    seen_history = 0
    pending = 0
    for ts in schedule:
        while pending < len(events) and events[pending][0] <= ts:
            _, entity, value = events[pending]
            values[entity] = _with_units(entity, value, device)
            pending += 1
        for mark_ts, kind in marks:
            if mark_ts == ts and kind == "refill":
                estimator.refill.apply_refill(state, ts, "card", rebaseline=False)
                state["cycle_full_confirmed"] = True
            elif mark_ts == ts and kind == "empty":
                state["user_empty_active"] = True
        band = None
        if hasattr(estimator.estimation, "estimate_band"):
            band = estimator.estimation.estimate_band(state, device.get("estimate_basis"))["percent"]
        else:
            band = device.get("uncertainty_percent")
        state, _ = estimator.tick.tick_device(_Hass(values), device, state, now_ts=ts)
        history = state.get("calibration_history") or []
        if len(history) > seen_history:
            record = history[0]
            tanks.append({"ts": record.get("ts"), "predicted_ml": record.get("predicted_ml"),
                          "target_ml": record.get("target_ml"), "error_percent": record.get("error_percent"),
                          "accepted": record.get("accepted"), "reason": record.get("reason"),
                          "mode": record.get("mode"), "band_percent": band})
            seen_history = len(history)
    return tanks


def _fmt(value: Any, digits: int = 1) -> str:
    return "-" if value is None else (f"{value:.{digits}f}" if isinstance(value, float) else str(value))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("history", type=Path)
    parser.add_argument("--device", help="effective device JSON (diagnostics download)")
    parser.add_argument("--platform"), parser.add_argument("--vacuum")
    parser.add_argument("--manufacturer"), parser.add_argument("--model"), parser.add_argument("--model-id")
    parser.add_argument("--map", action="append", default=[], help="entity_id=translation_key (repeatable)")
    parser.add_argument("--capacity", type=float, help="tank size in ml when the model has none")
    parser.add_argument("--refill", action="append", default=[], help="ISO time of a refill to full (repeatable)")
    parser.add_argument("--empty", action="append", default=[], help="ISO time of 'The tank is empty now'")
    parser.add_argument("--baseline", type=Path, help="another version's ha_vacuum_water_monitor directory")
    parser.add_argument("--baseline-ref", help="git ref of this repository to compare with, e.g. v5.16.1")
    parser.add_argument("--json", action="store_true", help="print JSON instead of a table")
    args = parser.parse_args(argv)

    events = read_history(args.history)
    refills = sorted(_ts(value) for value in args.refill)
    empties = sorted(_ts(value) for value in args.empty)
    current = load_estimator(PACKAGE, "vwm_replay_current")
    device = build_device(args, current)
    results = {"current": replay(current, device, events, refills, empties)}
    with tempfile.TemporaryDirectory() as workdir:
        baseline_dir = args.baseline or (baseline_from_ref(args.baseline_ref, Path(workdir)) if args.baseline_ref
                                         else None)
        if baseline_dir:
            baseline = load_estimator(Path(baseline_dir), "vwm_replay_baseline")
            results["baseline"] = replay(baseline, device, events, refills, empties)
    if args.json:
        print(json.dumps(results, indent=2))
        return 0
    base = results.get("baseline") or []
    print(f"{len(events)} state changes, {len(results['current'])} tanks ended by an empty-tank signal")
    print("tank  ended (UTC)        target ml  current: predicted  error %  band %  taught  |  baseline: predicted  error %")
    for index, tank in enumerate(results["current"]):
        other = base[index] if index < len(base) else {}
        ended = datetime.fromtimestamp((tank["ts"] or 0) / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
        print(f"{index + 1:>4}  {ended}  {_fmt(tank['target_ml']):>9}  {_fmt(tank['predicted_ml']):>18}  "
              f"{_fmt(tank['error_percent']):>7}  {_fmt(tank['band_percent']):>6}  "
              f"{'yes' if tank['accepted'] else (tank['reason'] or 'no')}  |  "
              f"{_fmt(other.get('predicted_ml')):>18}  {_fmt(other.get('error_percent')):>7}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
