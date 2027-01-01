"""Stage 2 Package E: Dreame task lock unlocks allow calibration when verified."""

from __future__ import annotations

import unittest

from test_beta_runtime_path import _S, tick
from test_dreame_v50_task_lock import LOCK_ORDER, VALUES, V50


def _fill_usage_and_empty(robot, used_ml=3000.0):
    robot.state["used_ml"] = used_ml
    robot.state["user_empty_active"] = True
    robot.tick(60_000)


class DreameLockCalibrationPackageETests(unittest.TestCase):
    def test_clean_unlock_with_same_values_allows_calibration(self):
        robot = V50().refilled().tick(60_000)
        robot.status("mopping", "cleaning").lock()
        for area in ("2", "5", "10"):
            robot.tick(60_000, sensor__saubi_cleaned_area=area)
        robot.status("returning", "returning")
        robot.status("waiting_for_task", "docked").unlock()
        self.assertNotIn("dreame_lock_failed_reset", robot.state)
        self.assertNotIn("dreame_lock_unverified_reset", robot.state)
        _fill_usage_and_empty(robot, 3000.0)
        self.assertTrue(robot.state["calibration_history"][0]["accepted"])
        self.assertEqual(robot.state["calibration_history"][0]["mode"], "sequential")
        self.assertEqual(robot.state["calibration_sequential"]["samples"], 1)

    def test_changed_value_on_unlock_blocks_calibration(self):
        robot = V50().refilled().tick(60_000)
        robot.status("mopping", "cleaning").lock()
        for area in ("2", "5"):
            robot.tick(60_000, sensor__saubi_cleaned_area=area)
        robot.status("returning", "returning")
        robot.status("waiting_for_task", "docked")
        for entity in LOCK_ORDER:
            value = "20" if entity == "number.saubi_wetness_level" else VALUES[entity][0]
            robot.tick(50, **{entity.replace(".", "__"): value})
        self.assertIn("dreame_lock_failed_reset", robot.state)
        _fill_usage_and_empty(robot, 3000.0)
        self.assertEqual(robot.state.get("calibration_samples", 0), 0)
        self.assertFalse(robot.state["calibration_history"][0]["accepted"])
        self.assertEqual(robot.state["calibration_history"][0]["reason"], "calibration_sample_incomplete_cycle")

    def test_empty_while_controls_still_locked_blocks_calibration(self):
        robot = V50().refilled().tick(60_000)
        robot.status("mopping", "cleaning").lock()
        robot.tick(60_000, sensor__saubi_cleaned_area="5")
        self.assertTrue(robot.state["dreame_locked_settings"]["pending"])
        _fill_usage_and_empty(robot, 3000.0)
        self.assertEqual(robot.state.get("calibration_samples", 0), 0)
        self.assertFalse(robot.state["calibration_history"][0]["accepted"])
        self.assertEqual(robot.state["calibration_history"][0]["reason"], "calibration_sample_incomplete_cycle")

    def test_next_tank_after_failed_lock_can_calibrate_once_unlocked_cleanly(self):
        robot = V50().refilled().tick(60_000)
        robot.status("mopping", "cleaning").lock()
        robot.status("waiting_for_task", "docked")
        for entity in LOCK_ORDER:
            value = "20" if entity == "number.saubi_wetness_level" else VALUES[entity][0]
            robot.tick(50, **{entity.replace(".", "__"): value})
        _fill_usage_and_empty(robot, 3000.0)
        self.assertEqual(robot.state.get("calibration_samples", 0), 0)
        # Restore value, refill, run a clean cycle with matching unlock.
        robot.tick(60_000, number__saubi_wetness_level=VALUES["number.saubi_wetness_level"][0])
        robot.refilled().tick(60_000)
        robot.status("mopping", "cleaning").lock()
        for area in ("2", "5"):
            robot.tick(60_000, sensor__saubi_cleaned_area=area)
        robot.status("returning", "returning")
        robot.status("waiting_for_task", "docked").unlock()
        _fill_usage_and_empty(robot, 3000.0)
        self.assertTrue(robot.state["calibration_history"][0]["accepted"])
        self.assertEqual(robot.state["calibration_history"][0]["mode"], "sequential")
        self.assertEqual(robot.state["calibration_sequential"]["samples"], 1)

    def test_process_restart_while_pending_blocks_calibration(self):
        robot = V50().refilled().tick(60_000)
        robot.status("mopping", "cleaning").lock()
        self.assertTrue(robot.state["dreame_locked_settings"]["pending"])
        old_epoch = tick._DREAME_PROCESS_EPOCH
        try:
            tick._DREAME_PROCESS_EPOCH = "restarted-in-package-e"
            robot.status("waiting_for_task", "docked").unlock()
        finally:
            tick._DREAME_PROCESS_EPOCH = old_epoch
        _fill_usage_and_empty(robot, 3000.0)
        self.assertEqual(robot.state.get("calibration_samples", 0), 0)
        self.assertFalse(robot.state["calibration_history"][0]["accepted"])
        self.assertEqual(robot.state["calibration_history"][0]["reason"], "calibration_sample_incomplete_cycle")


if __name__ == "__main__":
    unittest.main()
