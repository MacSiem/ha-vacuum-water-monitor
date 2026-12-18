"""5.17.0: vacuum-then-mop phase detection, per-mode learning and the band
from real refill errors.

Detector rules (phase_detection): a mop wash after cleaned exposure is a
candidate boundary, confirmed when the robot returns to the floor; a pre-wash
before any growth is ignored; drying or 10 minutes idle end a run without a
boundary. Tanks of one mode teach that mode's calibration; the band comes from
the accepted tanks' prequential errors. The migration is idempotent, additive
and keeps the 5.16.1 keys readable for a rollback.
"""
from __future__ import annotations

import copy
import json
import math
import re
import unittest
from pathlib import Path

from test_5161_sequential_estimate import T90, _S, estimation, health, phase_detection, refill, tick

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "custom_components/ha_vacuum_water_monitor"


def detected_run(robot, start=0):
    """22 m2 vacuumed, a mop wash at the dock, 22 m2 mopped, final wash and drying."""
    robot.run([5, 10, 15, 20], start=start)
    robot.step(vacuum="returning", area=22)
    robot.step(vacuum="docked", station="washing_mop")
    robot.step(station="idle", vacuum="cleaning")
    robot.step(area=27, minutes=6)
    robot.step(area=32, minutes=7)
    robot.step(area=44, minutes=8)
    robot.finish()
    return robot.state


def sequential_tank(used=3000, **extra):
    return {"used_ml": used, "initialized": True, "last_reset_ts": 1, "cycle_full_confirmed": True,
            "cycle_full_confirmation_source": "card", "cycle_mode_ml": {"reset_ts": 1, "sequential": used},
            "cycle_phase_undetected_ml": 0, **extra}


class DetectorTests(unittest.TestCase):
    def test_matter_current_phase_words(self):
        for text, expected in (("Mopping", "wet"), ("wet_mop", "wet"), ("Vacuuming", "dry"), ("sweep", "dry"),
                               ("Vacuum and mop", None), ("Docked", None), (None, None), (3, None)):
            with self.subTest(text=text):
                self.assertEqual(phase_detection.classify_phase(text), expected)

    def test_prewash_before_any_growth_is_not_a_boundary(self):
        tracker = phase_detection.new_tracker(0, 0)
        tracker, bucket, _ = phase_detection.observe(tracker, exposure=0, washing=True, explicit=None, now_ts=60_000)
        self.assertEqual(tracker["prewash_ignored"], 1)
        self.assertFalse(tracker["candidate"])
        tracker, *_ = phase_detection.observe(tracker, exposure=0, washing=False, explicit=None, now_ts=120_000)
        for ts, area in ((180_000, 5), (240_000, 10)):
            tracker, bucket, _ = phase_detection.observe(tracker, exposure=area, washing=False, explicit=None, now_ts=ts)
        self.assertEqual(bucket, phase_detection.BUCKET_PENDING)
        self.assertEqual(tracker["phase"], phase_detection.PHASE_UNKNOWN)
        self.assertEqual(tracker["pending_exposure"], 10)

    def test_wash_after_growth_is_confirmed_by_floor_growth(self):
        tracker = phase_detection.new_tracker(0, 0)
        tracker, *_ = phase_detection.observe(tracker, exposure=10, washing=False, explicit=None, now_ts=60_000)
        tracker = phase_detection.hold(tracker, phase_detection.BUCKET_PENDING, 100)
        tracker, *_ = phase_detection.observe(tracker, exposure=10, washing=True, explicit=None, now_ts=120_000)
        self.assertTrue(tracker["candidate"])
        tracker, bucket, _ = phase_detection.observe(tracker, exposure=10, washing=False, explicit=None, now_ts=180_000)
        self.assertEqual(bucket, phase_detection.BUCKET_CANDIDATE)
        tracker, bucket, release = phase_detection.observe(tracker, exposure=20, washing=False, explicit=None,
                                                           now_ts=240_000)
        self.assertIsNone(bucket)
        self.assertEqual((tracker["phase"], tracker["source"]), ("wet", "wash_after_exposure"))
        self.assertEqual(tracker["pending_ml"], 0)  # the vacuum phase is dropped
        self.assertEqual(phase_detection.wet_share(tracker), 0.5)
        self.assertEqual(release, 0)

    def test_final_wash_times_out_and_folds_back(self):
        tracker = phase_detection.new_tracker(0, 0)
        tracker, *_ = phase_detection.observe(tracker, exposure=10, washing=False, explicit=None, now_ts=60_000)
        tracker = phase_detection.hold(tracker, phase_detection.BUCKET_PENDING, 100)
        tracker, *_ = phase_detection.observe(tracker, exposure=10, washing=True, explicit=None, now_ts=120_000)
        tracker, *_ = phase_detection.observe(tracker, exposure=10, washing=False, explicit=None, now_ts=180_000)
        later = 180_000 + phase_detection.CANDIDATE_TIMEOUT_SECONDS * 1000
        tracker, bucket, _ = phase_detection.observe(tracker, exposure=10, washing=False, explicit=None, now_ts=later)
        self.assertFalse(tracker["candidate"])
        self.assertEqual(bucket, phase_detection.BUCKET_PENDING)
        self.assertEqual(phase_detection.unresolved_ml(tracker), 100)
        self.assertIsNone(phase_detection.wet_share(tracker))

    def test_explicit_wet_phase_decides(self):
        tracker = phase_detection.new_tracker(0, 0)
        tracker, *_ = phase_detection.observe(tracker, exposure=10, washing=False, explicit=None, now_ts=60_000)
        tracker, bucket, _ = phase_detection.observe(tracker, exposure=15, washing=False, explicit="wet", now_ts=120_000)
        self.assertEqual((tracker["phase"], tracker["source"], bucket), ("wet", "explicit_phase", None))


class AdapterTests(unittest.TestCase):
    """The same rule for every integration's wash signal."""

    def _wash_between_phases(self, **wash):
        robot = T90()
        robot.step()
        robot.run([5, 10, 15, 20])
        robot.step(vacuum="returning", area=22)
        robot.step(vacuum="docked", **wash)
        robot.step(vacuum="cleaning", station="idle")
        robot.step(area=27, minutes=6)
        robot.step(area=44, minutes=8)
        return robot.state["sequential_phase"]

    def test_ecovacs_station_state(self):
        tracker = self._wash_between_phases(station="washing_mop")
        self.assertEqual((tracker["phase"], tracker["source"]), ("wet", "wash_after_exposure"))

    def test_roborock_and_dreame_status(self):
        for status in ("washing_the_mop", "washing", "segment_clean_mop_cleaning"):
            with self.subTest(status=status):
                robot = T90()
                robot.step()
                robot.run([5, 10, 15, 20])
                robot.step(vacuum=status)
                robot.step(vacuum="cleaning")
                robot.step(area=27, minutes=6)
                robot.step(area=44, minutes=8)
                self.assertEqual(robot.state["sequential_phase"]["source"], "wash_after_exposure")

    def test_matter_current_phase_sensor(self):
        robot = T90(device_patch={"current_phase_sensor": "sensor.t90_phase"})
        robot.step(raw={"sensor.t90_phase": _S("Vacuuming")})
        robot.run([5, 10])
        self.assertEqual(robot.state["used_ml"], 0)
        robot.step(area=15, minutes=3, raw={"sensor.t90_phase": _S("Mopping")})
        robot.step(area=20, minutes=4)
        tracker = robot.state["sequential_phase"]
        self.assertEqual((tracker["phase"], tracker["source"]), ("wet", "explicit_phase"))
        self.assertGreater(robot.state["used_ml"], 0)


class TickScenarioTests(unittest.TestCase):
    def test_prewash_inside_the_session_is_not_a_boundary(self):
        robot = T90()
        robot.step()
        robot.step(vacuum="cleaning", area=0)
        robot.step(vacuum="docked", station="washing_mop")  # pre-wash, nothing cleaned yet
        robot.step(vacuum="cleaning", station="idle")
        for minute, area in enumerate((5, 10, 15, 22), 1):
            robot.step(area=area, minutes=minute)
        tracker = robot.state["sequential_phase"]
        self.assertGreaterEqual(tracker["prewash_ignored"], 1)
        self.assertEqual(tracker["phase"], "unknown")
        self.assertFalse(tracker["candidate"])
        self.assertEqual(tracker["pending_ml"], 220)  # still held: no boundary was taken from the pre-wash

    def test_drying_ends_an_undetected_run_and_live_charging_resumes(self):
        robot = T90()
        robot.step()
        for run in range(1, phase_detection.MAX_UNDETECTED_RUNS + 1):
            robot.run([4, 8])
            self.assertEqual(robot.state["sequential_phase"]["pending_ml"], 80)
            robot.finish()
            self.assertEqual(robot.state["sequential_undetected_runs"], run)
        used = robot.state["used_ml"]
        robot.run([4])
        self.assertEqual(robot.state["used_ml"], used + 40)  # charged live, as an estimate

    def test_a_detected_run_resets_the_counter_and_learns_the_share(self):
        robot = T90(state={"used_ml": 0, "initialized": True, "last_reset_ts": 1, "cycle_full_confirmed": True,
                           "sequential_undetected_runs": 1})
        robot.step()
        detected_run(robot)
        self.assertEqual(robot.state["sequential_undetected_runs"], 0)
        self.assertEqual(robot.state["sequential_wet_share"], [0.5])

    def test_sequential_tank_teaches_its_own_calibration(self):
        robot = T90(state=sequential_tank())
        robot.step()
        detected_run(robot)
        robot.state["user_empty_active"] = True
        robot.step()
        record = robot.state["calibration_history"][0]
        self.assertTrue(record["accepted"])
        self.assertEqual(record["mode"], "sequential")
        self.assertFalse(record["calibrated"])  # the first tank scores the prior: no residual
        self.assertEqual(robot.state["calibration_sequential"]["samples"], 1)
        self.assertNotIn("calibration_factor", robot.state)  # the simultaneous calibration is untouched
        self.assertEqual(robot.state["estimator_residuals"]["sequential"], [])
        # Second tank: scored with the learned factor, so its error is a residual.
        refill.apply_refill(robot.state, robot.ts + 1000, "card", rebaseline=False)
        robot.state["used_ml"] = 3000
        robot.state["cycle_mode_ml"]["sequential"] = 3000
        robot.step(vacuum="docked")
        detected_run(robot)
        robot.state["user_empty_active"] = True
        robot.step()
        second = robot.state["calibration_history"][0]
        self.assertTrue(second["accepted"] and second["calibrated"])
        self.assertEqual(robot.state["estimator_residuals"]["sequential"], [second["error_percent"]])
        self.assertEqual(robot.state["calibration_sequential"]["samples"], 2)

    def test_mixed_mode_tank_teaches_nothing(self):
        state = sequential_tank()
        state["cycle_mode_ml"] = {"reset_ts": 1, "sequential": 1800, "simultaneous": 1200}
        robot = T90(state=state)
        robot.step()
        detected_run(robot)
        robot.state["user_empty_active"] = True
        robot.step()
        record = robot.state["calibration_history"][0]
        self.assertFalse(record["accepted"])
        self.assertEqual(record["reason"], "calibration_sample_mixed_modes")
        self.assertEqual(robot.state["calibration_sequential"]["samples"], 0)


class BandTests(unittest.TestCase):
    def test_band_rules_by_number_of_refills(self):
        self.assertEqual(estimation.residual_band_percent([], 50), 40)
        self.assertEqual(estimation.residual_band_percent([], 20), 20)
        self.assertEqual(estimation.residual_band_percent([3.0], 50), estimation.ONE_TANK_MIN_BAND_PERCENT)
        self.assertEqual(estimation.residual_band_percent([30.0], 50), estimation.MAX_BAND_PERCENT)
        self.assertEqual(estimation.residual_band_percent([1.0, -1.0, 0.5], 50), estimation.MIN_BAND_PERCENT)
        wide = estimation.residual_band_percent([10.0, -8.0, 6.0, 4.0, -12.0], 50)
        self.assertGreater(wide, 12)
        self.assertLessEqual(wide, estimation.MAX_BAND_PERCENT)

    def test_band_reports_its_source(self):
        state = {"used_ml": 1000, "calibration_history": [], "estimator_version": estimation.ESTIMATOR_VERSION,
                 "estimator_residuals": {"simultaneous": [4.0, -6.0, 5.0]},
                 "estimator_residual_ts": {"simultaneous": 123}, "cycle_mode_ml": {"reset_ts": 0, "simultaneous": 1000},
                 "last_reset_ts": 0}
        band = estimation.estimate_band(state, "class_prior")
        self.assertEqual((band["source"], band["n"], band["mode"], band["last_ts"]), ("refills", 3, "simultaneous", 123))
        cold = estimation.estimate_band({"used_ml": 0}, "class_prior")
        self.assertEqual((cold["source"], cold["n"], cold["percent"]), ("prior", 0, 40))


class MigrationTests(unittest.TestCase):
    STATE_5161 = {
        "used_ml": 1200, "initialized": True, "last_reset_ts": 5_000, "cycle_full_confirmed": True,
        "calibration_factor": 1.15, "calibration_samples": 3,
        "calibration_log_factors": [math.log(1.1), math.log(1.2), math.log(1.15)],
        "calibration_history": [
            {"ts": 3_000, "error_percent": 2.0, "accepted": True},
            {"ts": 2_000, "error_percent": -9.0, "accepted": True},
            {"ts": 1_000, "error_percent": 25.0, "accepted": True},
            {"ts": 1_500, "error_percent": 60.0, "accepted": False},
        ],
    }

    def test_idempotent_and_additive(self):
        state = copy.deepcopy(self.STATE_5161)
        self.assertTrue(estimation.migrate_estimator_state(state))
        once = copy.deepcopy(state)
        self.assertFalse(estimation.migrate_estimator_state(state))
        self.assertEqual(state, once)
        for key, value in self.STATE_5161.items():
            self.assertEqual(state[key], value, key)
        # Residuals from the history: the oldest accepted tank scored the prior and is skipped.
        self.assertEqual(state["estimator_residuals"], {"simultaneous": [-9.0, 2.0], "sequential": []})
        self.assertEqual(state["cycle_mode_ml"], {"reset_ts": 5_000, "simultaneous": 1200.0})
        self.assertEqual(state["estimator_version"], estimation.ESTIMATOR_VERSION)

    def test_5161_readers_see_the_same_values(self):
        state = copy.deepcopy(self.STATE_5161)
        before = (estimation.seed_log_factors(state), estimation.uncertainty_log_factors(state))
        estimation.migrate_estimator_state(state)
        self.assertEqual((estimation.seed_log_factors(state), estimation.uncertainty_log_factors(state)), before)
        json.loads(json.dumps(state))  # stays plain JSON for the store

    def test_rollback_then_upgrade_resyncs(self):
        state = copy.deepcopy(self.STATE_5161)
        estimation.migrate_estimator_state(state)
        # 5.16.1 runs again: it writes a mode-less history record and refills.
        state["calibration_history"].insert(0, {"ts": 9_000, "error_percent": -4.0, "accepted": True})
        state["last_reset_ts"] = 9_000
        state["used_ml"] = 300
        self.assertTrue(estimation.migrate_estimator_state(state))
        self.assertEqual(state["estimator_residuals"]["simultaneous"], [-9.0, 2.0, -4.0])
        self.assertEqual(state["cycle_mode_ml"], {"reset_ts": 9_000, "simultaneous": 300.0})
        self.assertFalse(estimation.migrate_estimator_state(state))

    def test_tick_migrates_once(self):
        robot = T90(state=copy.deepcopy(self.STATE_5161))
        robot.step()
        self.assertEqual(robot.state["estimator_version"], estimation.ESTIMATOR_VERSION)
        self.assertEqual(robot.state["calibration_factor"], 1.15)


class SettingsHierarchyTests(unittest.TestCase):
    def test_pooled_scale_of_the_robot(self):
        bank = [{"calibration_log_factors": [0.1, 0.2], "calibration_samples": 2},
                {"calibration_factor": 1.5, "calibration_samples": 3},
                {"calibration_factor": 1.0, "calibration_samples": 0}, "broken"]
        self.assertAlmostEqual(estimation.pooled_log_factor(bank), 0.2)
        self.assertIsNone(estimation.pooled_log_factor([]))

    def test_pooled_combination_widens_the_band(self):
        state = {"used_ml": 500, "calibration_basis": "robot_pooled", "calibration_samples": 0,
                 "estimator_version": estimation.ESTIMATOR_VERSION,
                 "estimator_residuals": {"simultaneous": [2.0, -3.0, 2.5, 1.0]},
                 "cycle_mode_ml": {"reset_ts": 0, "simultaneous": 500}, "last_reset_ts": 0}
        band = estimation.estimate_band(state, "class_prior")
        self.assertEqual(band["percent"], estimation.POOLED_COMBINATION_BAND_PERCENT)
        self.assertEqual(band["calibration"], "robot_pooled")
        state["calibration_samples"] = 1
        self.assertLess(estimation.estimate_band(state, "class_prior")["percent"], 25)

    def test_settings_inventory_names_what_the_integration_reports(self):
        robot = T90()
        settings = health.consumption_settings(robot.device)
        self.assertEqual(settings["read"][:2], ["water_level", "cleaning_mode"])
        for name in ("mop_route", "carpet", "wash_mode"):
            self.assertIn(name, settings["unavailable"])
        self.assertEqual(set(settings["read"]) | set(settings["unavailable"]),
                         {name for name, _ in health.CONSUMPTION_SETTING_ROLES})


class EventLoopTests(unittest.TestCase):
    """Requirement: no blocking I/O in the event loop and no polling."""

    def test_pure_modules_do_no_io(self):
        for name in ("phase_detection.py", "estimation.py"):
            source = (PACKAGE / name).read_text(encoding="utf-8")
            with self.subTest(module=name):
                for pattern in (r"\bopen\(", r"\btime\.sleep\b", r"^import (requests|urllib|socket|subprocess)",
                                r"^from (requests|urllib|socket|subprocess)", r"async_track_time_interval",
                                r"async_call_later"):
                    self.assertIsNone(re.search(pattern, source, re.M), pattern)

    def test_no_new_timers(self):
        sources = "".join(p.read_text(encoding="utf-8") for p in PACKAGE.glob("*.py"))
        # 5.16.1 had two interval timers (the one-minute heartbeat and the YAML
        # resource recheck); 5.17.0 adds none.
        self.assertEqual(len(re.findall(r"async_track_time_interval\(", sources)), 2)
        tick_source = (PACKAGE / "tick.py").read_text(encoding="utf-8")
        self.assertNotRegex(tick_source, r"\bopen\(|time\.sleep|async_call_later")


if __name__ == "__main__":
    unittest.main()
