"""scripts/replay_estimate.py replays a history export through the estimator."""
from __future__ import annotations

import datetime as dt
import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("vwm_replay_script", ROOT / "scripts" / "replay_estimate.py")
replay = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(replay)

T0 = dt.datetime(2026, 12, 1, 8, 0, tzinfo=dt.timezone.utc)
MAP = ["sensor.t90_area=stats_area", "sensor.t90_time=stats_time", "number.t90_water=water_amount",
       "select.t90_mode=work_mode", "binary_sensor.t90_mop=water_mop_attached", "sensor.t90_station=station_state"]


def history(runs=9):
    rows: dict[str, list] = {}

    def add(entity, state, minute, attributes=None):
        rows.setdefault(entity, []).append({"entity_id": entity, "state": str(state), "attributes": attributes or {},
                                            "last_changed": (T0 + dt.timedelta(minutes=minute)).isoformat()})
    add("vacuum.t90", "docked", 0)
    add("sensor.t90_area", 0, 0, {"unit_of_measurement": "m²"})
    add("sensor.t90_time", 0, 0, {"unit_of_measurement": "min"})
    add("number.t90_water", 23, 0, {"min": 0, "max": 50})
    add("select.t90_mode", "vacuum_and_mop", 0)
    add("binary_sensor.t90_mop", "on", 0)
    add("sensor.t90_station", "idle", 0)
    minute = 5
    for _ in range(runs):
        add("vacuum.t90", "cleaning", minute)
        for i, area in enumerate((5, 10, 15, 20, 25, 30), 1):
            add("sensor.t90_area", area, minute + i)
            add("sensor.t90_time", i, minute + i)
        add("vacuum.t90", "docked", minute + 8)
        add("sensor.t90_station", "washing_mop", minute + 9)
        add("sensor.t90_station", "drying_mop", minute + 11)
        add("sensor.t90_station", "idle", minute + 13)
        add("sensor.t90_area", 0, minute + 14)  # the run counters start again at 0
        add("sensor.t90_time", 0, minute + 14)
        minute += 24 * 60
    return list(rows.values()), (T0 + dt.timedelta(minutes=minute - 24 * 60 + 60)).isoformat()


class ReplayScriptTests(unittest.TestCase):
    def test_replay_reports_the_tank_for_both_versions(self):
        rows, empty = history()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.json"
            path.write_text(json.dumps(rows), encoding="utf-8")
            out = io.StringIO()
            with redirect_stdout(out):
                code = replay.main([str(path), "--platform", "ecovacs", "--manufacturer", "Ecovacs",
                                    "--model-id", "k2iwaq", "--vacuum", "vacuum.t90", *[f"--map={m}" for m in MAP],
                                    "--refill", (T0 - dt.timedelta(minutes=1)).isoformat(), "--empty", empty,
                                    "--baseline", str(replay.PACKAGE), "--json"])
        self.assertEqual(code, 0)
        result = json.loads(out.getvalue())
        self.assertEqual(len(result["current"]), 1)
        tank = result["current"][0]
        # 9 runs x (30 m2 x 10 ml/m2 + one 200 ml wash), the T90's labelled roller estimate.
        self.assertEqual(tank["predicted_ml"], 4500)
        self.assertEqual(tank["target_ml"], 4000)
        self.assertEqual(result["baseline"], result["current"])

    def test_csv_export_is_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.csv"
            path.write_text("entity_id,state,last_changed\nvacuum.t90,cleaning,2026-12-01T08:00:00.000Z\n"
                            "sensor.t90_area,5,2026-12-01T08:01:00Z\n", encoding="utf-8")
            events = replay.read_history(path)
        self.assertEqual([entity for _, entity, _ in events], ["vacuum.t90", "sensor.t90_area"])
        self.assertEqual(events[1][2].state, "5")


if __name__ == "__main__":
    unittest.main()
