"""5.17.0 (scenario matrix D1, D2): a Store file with wrong types is repaired once, when it is read."""
from __future__ import annotations

import asyncio
import copy
import importlib
import logging
import unittest

from test_beta_runtime_path import BASE, descriptor, effective, run

storage = importlib.import_module("vwmruntimepkg.storage")
VAC = "vacuum.robot"


def good_history():
    return [{"ts": 1_700_000_000_000, "predicted_ml": 3300.0, "target_ml": 3800.0, "error_percent": -13.2,
             "factor_before": 1.2, "accepted": True, "reason": "ok"}]


def load(stored):
    async def scenario():
        st = storage.VacuumWaterStorage(None)
        st._store._data = copy.deepcopy(stored)
        await st.async_load()
        return st, await st.async_get_state()
    return asyncio.run(scenario())


class StoreSanitizeTests(unittest.TestCase):
    def test_valid_data_is_returned_unchanged_without_a_warning(self):
        stored = {"settings": {"warning_threshold": 25},
                  "tank_states": {VAC: {**BASE, "used_ml": 1234.5, "last_reset_ts": 1_700_000_000_000,
                                        "calibration_history": good_history(), "calibration_log_factors": [0.25, 0.3],
                                        "automatic_sessions": [{"ts": 1_700_000_100_000, "water": 500.0}],
                                        "refill_history": [{"ts": 1_700_000_000_000, "source": "lid"}],
                                        "session_start_ts": None, "last_dock_status": None,
                                        "estimator_residual_ts": {"sequential": None, "simultaneous": None},
                                        "estimator_residuals": {"sequential": [], "simultaneous": []}}}}
        expected = copy.deepcopy(stored)
        with self.assertNoLogs(storage._LOGGER, logging.WARNING):
            self.assertEqual(storage._sanitize_loaded(stored), expected)

    def test_legacy_absent_calibration_window_survives_reload(self):
        # 5.18 restores None from an older context during rollback; it means no
        # individual window, so the scalar must remain available for seeding.
        tank = {"calibration_factor": 1.4175, "calibration_samples": 6,
                "calibration_log_factors": None}
        with self.assertNoLogs(storage._LOGGER, logging.WARNING):
            _, state = load({"tank_states": {VAC: tank}})
        restored = state["tank_states"][VAC]
        self.assertIsNone(restored["calibration_log_factors"])
        self.assertEqual(restored["calibration_factor"], 1.4175)
        self.assertEqual(restored["calibration_samples"], 6)
        self.assertEqual(len(importlib.import_module("vwmruntimepkg.estimation").seed_log_factors(restored)), 3)

    def test_calibration_history_keeps_only_valid_records(self):
        junk = [None, 5, "x", {"ts": "bad", "predicted_ml": 1}, {"ts": 1_700_000_000_001, "error_percent": "NaN",
                                                                    "predicted_ml": float("nan"), "accepted": True}]
        _, state = load({"tank_states": {VAC: {"calibration_history": good_history() + junk}}})
        history = state["tank_states"][VAC]["calibration_history"]
        self.assertEqual(len(history), 3)  # the dict with ts "bad" stays, repaired
        self.assertEqual(history[0], good_history()[0])
        self.assertIsNone(history[1]["ts"])
        self.assertIsNone(history[2]["error_percent"])
        self.assertIsNone(history[2]["predicted_ml"])

    def test_string_reset_timestamp_does_not_stop_the_tick(self):
        st, state = load({"tank_states": {VAC: {**BASE, "last_reset_ts": "yesterday", "last_tick_ts": "x",
                                                "used_ml": "NaN", "calibration_factor": [1]}}})
        tank = state["tank_states"][VAC]
        self.assertEqual((tank["last_reset_ts"], tank["last_tick_ts"], tank["used_ml"]), (0, 0, 0))
        self.assertEqual(tank["calibration_factor"], 1.0)
        merged = {**st.default_tank_state(), **tank}
        device = effective({}, descriptor())
        after = run(device, merged, [dict(status="cleaning", vac="cleaning", area="0")])
        self.assertIsInstance(after["last_reset_ts"], int)

    def test_tank_state_that_is_not_a_dict_is_dropped_once_with_one_warning(self):
        with self.assertLogs(storage._LOGGER, logging.WARNING) as logs:
            _, state = load({"tank_states": {VAC: [1, 2], "vacuum.other": {"used_ml": 10}}})
        self.assertEqual(list(state["tank_states"]), ["vacuum.other"])
        self.assertEqual(len(logs.records), 1)
        with self.assertLogs(storage._LOGGER, logging.WARNING):
            _, state = load({"tank_states": "x", "settings": []})
        self.assertEqual(state["tank_states"], {})
        self.assertIsInstance(state["settings"], dict)

    def test_other_record_lists_drop_non_dicts_and_wrong_containers(self):
        _, state = load({"tank_states": {VAC: {"automatic_sessions": "x", "refill_history": {"a": 1},
                                               "calibration_log_factors": [0.2, "x", None],
                                               "consumption_events": [1, {"ts": 5}, {"used_before_ml": 876}]}}})
        tank = state["tank_states"][VAC]
        self.assertEqual((tank["automatic_sessions"], tank["refill_history"]), ([], []))
        self.assertEqual(tank["calibration_log_factors"], [0.2])
        self.assertEqual(tank["consumption_events"], [{"ts": 5}, {"used_before_ml": 876}])


if __name__ == "__main__":
    unittest.main()
