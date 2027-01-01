"""Stage 2 Package C: missing observed setting or unmapped water level.

On the labeled_estimate path, the balance keeps running with the last known
value of the same task (or 1.0 when none), a wider uncertainty band, explicit
diagnostics, and calibration disabled for that tank. Verified profiles,
personal physical calibrations, and user rates remain fail-closed.
"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from test_beta_runtime_path import BASE, _Hass, _S, discovery, effective, sc, tick
from test_profile_selection import context, profile


def _roborock_labeled(model_id="a97"):
    entities = [
        {"entity_id": "vacuum.r", "platform": "roborock", "unique_id": "v1", "device_id": "d1"},
        {"entity_id": "sensor.r_status", "platform": "roborock", "unique_id": "s1", "device_id": "d1", "translation_key": "status"},
        {"entity_id": "sensor.r_area", "platform": "roborock", "unique_id": "a1", "device_id": "d1", "translation_key": "cleaning_area"},
        {"entity_id": "select.r_mop_mode", "platform": "roborock", "unique_id": "m1", "device_id": "d1", "translation_key": "mop_mode"},
        {"entity_id": "select.r_intensity", "platform": "roborock", "unique_id": "i1", "device_id": "d1", "translation_key": "mop_intensity"},
        {"entity_id": "binary_sensor.r_mop", "platform": "roborock", "unique_id": "p1", "device_id": "d1", "translation_key": "mop_attached"},
        {"entity_id": "select.r_route", "platform": "roborock", "unique_id": "rt1", "device_id": "d1", "translation_key": "cleaning_route"},
    ]
    devices = [{"id": "d1", "manufacturer": "Roborock", "model": "roborock.vacuum." + model_id, "model_id": model_id}]
    states = {e["entity_id"]: {"state": "on", "attributes": {}} for e in entities}
    desc = discovery.discover_descriptors(entities, devices, states)[0]
    dev = effective({}, desc)
    dev["context_cleaning_route_entity"] = "select.r_route"
    dev["tracked_reservoir"] = "dock_clean"
    dev["tracked_capacity_ml"] = 4000
    return dev


def _rhass(status="cleaning", vac="cleaning", area="0", intensity="medium", mode="standard", route="standard"):
    return _Hass({
        "vacuum.r": _S(vac),
        "sensor.r_status": _S(status),
        "sensor.r_area": _S(area, {"unit_of_measurement": "m²"}),
        "select.r_mop_mode": _S(mode),
        "select.r_intensity": _S(intensity),
        "binary_sensor.r_mop": _S("on"),
        "select.r_route": _S(route),
    })


class DegradedSettingsPackageCTests(unittest.TestCase):
    def test_labeled_estimate_missing_observed_setting_continues_with_last_value_wider_band_and_no_calibration(self):
        dev = _roborock_labeled()
        # Use calibrated tank residuals so the extra degraded band is clearly visible below 75%.
        state = {
            **BASE, "last_area": 0, "cycle_full_confirmed": True,
            "observed_setting_contract": 1,
            "estimator_version": sc.estimation.ESTIMATOR_VERSION,
            "estimator_residuals": {"simultaneous": [4.0, -3.0, 5.0]},
            "estimator_residual_ts": {"simultaneous": 100},
            "calibration_samples": 3, "calibration_factor": 1.0,
            "calibration_log_factors": [0.0, 0.0, 0.0],
        }
        state, _ = tick.tick_device(_rhass(area="0", route="deep"), dev, state, now_ts=10_000_000)
        state, _ = tick.tick_device(_rhass(area="5", route="deep"), dev, state, now_ts=10_060_000)
        before_ml = state["used_ml"]
        before_band = sc.estimate_water_state(dev, state, {})["uncertainty_percent"]
        samples_before = state["calibration_samples"]
        self.assertGreater(before_ml, 0)

        # Observed control disappears mid-mop -> raw snapshot stays honest (None),
        # balance continues using the same task's last known value ("deep").
        state, _ = tick.tick_device(_rhass(area="10", route="unavailable"), dev, state, now_ts=10_120_000)
        self.assertFalse(state.get("accounting_incomplete", False))
        self.assertGreater(state["used_ml"], before_ml)
        self.assertTrue(state.get("cycle_degraded_setting"))
        self.assertIn("observed_setting_unavailable", state.get("cycle_degraded_reasons") or [])
        obs_route = state["last_consumption_context"]["observed_settings"]["cleaning_route"]["value"]
        self.assertIsNone(obs_route)
        self.assertEqual(state["task_last_observed_settings"]["cleaning_route"]["value"], "deep")
        est = sc.estimate_water_state(dev, state, {})
        self.assertEqual(est["source"], "stored_estimate")
        self.assertIsNotNone(est["remaining_ml"])
        self.assertGreater(est["uncertainty_percent"], before_band)

        # Returns with the same value mid-task: balance stays continuous, no crash.
        mid_ml = state["used_ml"]
        state, _ = tick.tick_device(_rhass(area="15", route="deep"), dev, state, now_ts=10_180_000)
        self.assertFalse(state.get("accounting_incomplete", False))
        self.assertGreater(state["used_ml"], mid_ml)

        # Disappears again and returns with a DIFFERENT value mid-task: balance stays continuous.
        state, _ = tick.tick_device(_rhass(area="18", route="unavailable"), dev, state, now_ts=10_240_000)
        self.assertFalse(state.get("accounting_incomplete", False))
        mid_ml2 = state["used_ml"]
        state, _ = tick.tick_device(_rhass(area="22", route="standard"), dev, state, now_ts=10_300_000)
        self.assertFalse(state.get("accounting_incomplete", False))
        self.assertGreater(state["used_ml"], mid_ml2)
        self.assertEqual(state["last_consumption_context"]["observed_settings"]["cleaning_route"]["value"], "standard")

        # Empty tank cannot teach calibration from this degraded cycle.
        state["used_ml"] = 3000.0
        state["user_empty_active"] = True
        state, _ = tick.tick_device(_rhass(status="charging", vac="docked", area="22", route="standard"), dev, state, now_ts=10_360_000)
        self.assertEqual(state["calibration_samples"], 0)
        self.assertTrue(any(e.get("calibration_samples") == samples_before
                            for e in (state.get("nominal_calibration_contexts") or {}).values()))
        self.assertFalse(state["calibration_history"][0]["accepted"])
        self.assertEqual(state["calibration_history"][0]["reason"], "calibration_sample_incomplete_cycle")
        # Task-local fallback cache is cleared once the task ends.
        self.assertFalse(state.get("task_last_observed_settings"))
        self.assertIsNone(state.get("task_last_intensity_factor"))

    def test_labeled_estimate_unmapped_intensity_reuses_same_task_value_or_1_0(self):
        dev = _roborock_labeled()
        # Case 1: previously known "high" (1.3x) in the same task -> reused when unmapped token arrives.
        state = {
            **BASE, "last_area": 0, "cycle_full_confirmed": True,
            "estimator_version": sc.estimation.ESTIMATOR_VERSION,
            "estimator_residuals": {"simultaneous": [4.0, -3.0, 5.0]},
            "estimator_residual_ts": {"simultaneous": 100},
            "calibration_samples": 3, "calibration_factor": 1.0,
            "calibration_log_factors": [0.0, 0.0, 0.0],
        }
        state, _ = tick.tick_device(_rhass(area="0", intensity="high"), dev, state, now_ts=10_000_000)
        state, _ = tick.tick_device(_rhass(area="10", intensity="high"), dev, state, now_ts=10_060_000)
        step_high = state["used_ml"]
        # 10 m2 x 6 ml/m2 x 1.3 = 78 ml
        self.assertAlmostEqual(step_high, 78.0, places=1)
        band_before = sc.estimate_water_state(dev, state, {})["uncertainty_percent"]

        state, _ = tick.tick_device(_rhass(area="20", intensity="mystery_level_23"), dev, state, now_ts=10_120_000)
        self.assertFalse(state.get("accounting_incomplete", False))
        self.assertEqual(state.get("intensity_unmapped"), "mystery_level_23")
        self.assertAlmostEqual(state["used_ml"] - step_high, 78.0, places=1)
        self.assertTrue(state.get("cycle_degraded_setting"))
        self.assertIn("unmapped_intensity", state.get("cycle_degraded_reasons") or [])
        est = sc.estimate_water_state(dev, state, {})
        self.assertGreater(est["uncertainty_percent"], band_before)

        # Case 2: no previous known intensity in this task -> fallback multiplier 1.0.
        state2 = {**BASE, "last_area": 0, "cycle_full_confirmed": True}
        state2, _ = tick.tick_device(_rhass(area="0", intensity="mystery_level_23"), dev, state2, now_ts=10_000_000)
        state2, _ = tick.tick_device(_rhass(area="10", intensity="mystery_level_23"), dev, state2, now_ts=10_060_000)
        self.assertFalse(state2.get("accounting_incomplete", False))
        self.assertAlmostEqual(state2["used_ml"], 60.0, places=1)
        self.assertEqual(state2.get("intensity_unmapped"), "mystery_level_23")

    def test_labeled_estimate_ecovacs_unmapped_numeric_flow_keeps_counting(self):
        entities = [
            {"entity_id": "vacuum.t", "platform": "ecovacs", "device_id": "d", "unique_id": "vac"},
            {"entity_id": "sensor.area", "platform": "ecovacs", "device_id": "d", "unique_id": "a", "translation_key": "stats_area"},
            {"entity_id": "number.flow", "platform": "ecovacs", "device_id": "d", "unique_id": "f", "translation_key": "water_amount"},
            {"entity_id": "select.mode", "platform": "ecovacs", "device_id": "d", "unique_id": "m", "translation_key": "work_mode"},
        ]
        dev = effective({}, discovery.discover_descriptors(entities, [{"id": "d", "manufacturer": "Ecovacs", "model_id": "k2iwaq"}], {})[0])
        values = {
            "vacuum.t": _S("cleaning"),
            "sensor.area": _S("0", {"unit_of_measurement": "m²"}),
            "number.flow": _S("23"),
            "select.mode": _S("mop"),
        }
        state, _ = tick.tick_device(_Hass(values), dev, {"used_ml": 0, "initialized": True}, now_ts=60_000)
        values["sensor.area"] = _S("3", {"unit_of_measurement": "m²"})
        state, _ = tick.tick_device(_Hass(values), dev, state, now_ts=120_000)
        self.assertFalse(state.get("accounting_incomplete", False))
        self.assertGreater(state["used_ml"], 0)
        self.assertEqual(state.get("intensity_unmapped"), "23")
        self.assertTrue(state.get("cycle_degraded_setting"))

    def test_strict_user_rate_and_verified_profile_remain_fail_closed(self):
        # User-authored rate with intensity_factor mapping stays strict (fail-closed).
        user_dev = {
            **_roborock_labeled(),
            "usage_ml_per_m2": {"standard": 8, "default": 8},
            "intensity_factor": {"low": 0.7, "medium": 1.0, "high": 1.3},
            "accounting_evidence": "user_calibration",
        }
        state = {**BASE, "last_area": 0, "cycle_full_confirmed": True}
        state, _ = tick.tick_device(_rhass(area="0", intensity="mystery_level_23"), user_dev, state, now_ts=10_000_000)
        state, _ = tick.tick_device(_rhass(area="10", intensity="mystery_level_23"), user_dev, state, now_ts=10_060_000)
        self.assertTrue(state.get("accounting_incomplete"))
        self.assertEqual(state["used_ml"], 0)
        self.assertEqual(state.get("missing_usage_rate_reason"), "missing_intensity_factor")

        # Missing observed setting on user_calibration stays fail-closed.
        state2 = {**BASE, "last_area": 0, "cycle_full_confirmed": True}
        state2, _ = tick.tick_device(_rhass(area="0", route="deep"), user_dev, state2, now_ts=10_000_000)
        state2, _ = tick.tick_device(_rhass(area="5", route="unavailable"), user_dev, state2, now_ts=10_060_000)
        self.assertTrue(state2.get("accounting_incomplete"))

        # Verified profile in CONSUMPTION_SNAPSHOT stays strict (fail-closed).
        ctx = context()
        ctx["firmware"] = "1"
        ver_dev = {
            "vacuum_entity": "vacuum.r", "area_sensor": "sensor.r_area",
            "consumption_context": ctx, "tracked_reservoir": "dock_clean",
            "mop_mode_entity": "select.r_mop_mode", "context_cleaning_route_entity": "select.r_route",
        }
        with patch("vwmruntimepkg.profiles.CONSUMPTION_SNAPSHOT", {"schema_version": 2, "profiles": [profile()]}):
            s = tick.tick_device(_rhass(area="0", mode="confirmed", route="deep"), ver_dev, {"used_ml": 0, "initialized": True}, now_ts=10_000_000)[0]
            s = tick.tick_device(_rhass(area="5", mode="confirmed", route="unavailable"), ver_dev, s, now_ts=10_060_000)[0]
        self.assertTrue(s.get("accounting_incomplete"))

    def test_unknown_roborock_intensity_unavailable_keeps_last_task_value_and_degrades(self):
        dev = _roborock_labeled("future99")
        # Calibrated residuals so the degraded extra band is clearly visible below 75%.
        state = {
            **BASE, "last_area": 0, "cycle_full_confirmed": True,
            "estimator_version": sc.estimation.ESTIMATOR_VERSION,
            "estimator_residuals": {"simultaneous": [4.0, -3.0, 5.0]},
            "estimator_residual_ts": {"simultaneous": 100},
            "calibration_samples": 3, "calibration_factor": 1.0,
            "calibration_log_factors": [0.0, 0.0, 0.0],
        }
        state, _ = tick.tick_device(_rhass(area="0", intensity="high"), dev, state, now_ts=10_000_000)
        state, _ = tick.tick_device(_rhass(area="10", intensity="high"), dev, state, now_ts=10_060_000)
        first_step = state["used_ml"]
        rate_std = dev["usage_ml_per_m2"].get("standard", dev["usage_ml_per_m2"]["default"])
        self.assertAlmostEqual(first_step, rate_std * 1.3 * 10, places=1)
        band_before = sc.estimate_water_state(dev, state, {})["uncertainty_percent"]

        # Intensity entity becomes unavailable mid-mopping for two consecutive segments.
        state, _ = tick.tick_device(_rhass(area="20", intensity="unavailable"), dev, state, now_ts=10_120_000)
        self.assertFalse(state.get("accounting_incomplete", False))
        self.assertAlmostEqual(state["used_ml"] - first_step, first_step, places=1)
        self.assertTrue(state.get("cycle_degraded_setting"))
        self.assertIn("observed_setting_unavailable", state.get("cycle_degraded_reasons") or [])
        band_after = sc.estimate_water_state(dev, state, {})["uncertainty_percent"]
        self.assertGreater(band_after, band_before)

        after_seg2 = state["used_ml"]
        state, _ = tick.tick_device(_rhass(area="30", intensity="unavailable"), dev, state, now_ts=10_180_000)
        self.assertAlmostEqual(state["used_ml"] - after_seg2, first_step, places=1)

        # Degraded tank must not teach calibration.
        state["used_ml"] = 3000.0
        state["user_empty_active"] = True
        state, _ = tick.tick_device(_rhass(status="charging", vac="docked", area="30", intensity="unavailable"), dev, state, now_ts=10_240_000)
        self.assertFalse(state["calibration_history"][0]["accepted"])
        self.assertEqual(state["calibration_history"][0]["reason"], "calibration_sample_incomplete_cycle")

    def test_unknown_roborock_intensity_unknown_at_task_start_uses_1_0_and_degrades(self):
        dev = _roborock_labeled("future99")
        rate_std = dev["usage_ml_per_m2"].get("standard", dev["usage_ml_per_m2"]["default"])
        state = {
            **BASE, "last_area": 0, "cycle_full_confirmed": True,
            "estimator_version": sc.estimation.ESTIMATOR_VERSION,
            "estimator_residuals": {"simultaneous": [4.0, -3.0, 5.0]},
            "estimator_residual_ts": {"simultaneous": 100},
            "calibration_samples": 3, "calibration_factor": 1.0,
            "calibration_log_factors": [0.0, 0.0, 0.0],
        }
        state, _ = tick.tick_device(_rhass(area="0", intensity="unknown"), dev, state, now_ts=10_000_000)
        state, _ = tick.tick_device(_rhass(area="10", intensity="unknown"), dev, state, now_ts=10_060_000)
        self.assertFalse(state.get("accounting_incomplete", False))
        self.assertAlmostEqual(state["used_ml"], rate_std * 10, places=1)
        self.assertTrue(state.get("cycle_degraded_setting"))
        self.assertIn("observed_setting_unavailable", state.get("cycle_degraded_reasons") or [])
        state["used_ml"] = 3000.0
        state["user_empty_active"] = True
        state, _ = tick.tick_device(_rhass(status="charging", vac="docked", area="10", intensity="unknown"), dev, state, now_ts=10_120_000)
        self.assertFalse(state["calibration_history"][0]["accepted"])
        self.assertEqual(state["calibration_history"][0]["reason"], "calibration_sample_incomplete_cycle")

    def test_robot_without_intensity_entity_and_intensity_off_unchanged(self):
        dev_no_int = _roborock_labeled("future99")
        dev_no_int.pop("mop_intensity_entity", None)
        dev_no_int.pop("mop_intensity_attribute", None)
        hass_no_int = _Hass({
            "vacuum.r": _S("cleaning"),
            "sensor.r_status": _S("cleaning"),
            "sensor.r_area": _S("0", {"unit_of_measurement": "m²"}),
            "select.r_mop_mode": _S("standard"),
            "binary_sensor.r_mop": _S("on"),
            "select.r_route": _S("standard"),
        })
        state = {**BASE, "last_area": 0, "cycle_full_confirmed": True}
        state, _ = tick.tick_device(hass_no_int, dev_no_int, state, now_ts=10_000_000)
        hass_no_int_10 = _Hass({
            "vacuum.r": _S("cleaning"),
            "sensor.r_status": _S("cleaning"),
            "sensor.r_area": _S("10", {"unit_of_measurement": "m²"}),
            "select.r_mop_mode": _S("standard"),
            "binary_sensor.r_mop": _S("on"),
            "select.r_route": _S("standard"),
        })
        state, _ = tick.tick_device(hass_no_int_10, dev_no_int, state, now_ts=10_060_000)
        self.assertFalse(state.get("cycle_degraded_setting", False))
        self.assertGreater(state["used_ml"], 0)

        dev = _roborock_labeled("future99")
        state_off = {**BASE, "last_area": 0, "cycle_full_confirmed": True}
        state_off, _ = tick.tick_device(_rhass(area="0", intensity="off"), dev, state_off, now_ts=10_000_000)
        state_off, _ = tick.tick_device(_rhass(area="10", intensity="off"), dev, state_off, now_ts=10_060_000)
        self.assertFalse(state_off.get("cycle_degraded_setting", False))
        self.assertEqual(state_off["used_ml"], 0)

    def test_labeled_estimate_rate_signal_unavailable_keeps_last_task_rate_and_degrades(self):
        dev = _roborock_labeled("future99")
        dev["rate_signal"] = "mop_mode"
        dev["usage_ml_per_m2"] = {"standard": 6.0, "deep": 9.0, "default": 6.0}
        state = {
            **BASE, "last_area": 0, "cycle_full_confirmed": True,
            "estimator_version": sc.estimation.ESTIMATOR_VERSION,
            "estimator_residuals": {"simultaneous": [4.0, -3.0, 5.0]},
            "estimator_residual_ts": {"simultaneous": 100},
            "calibration_samples": 3, "calibration_factor": 1.0,
            "calibration_log_factors": [0.0, 0.0, 0.0],
        }
        state, _ = tick.tick_device(_rhass(area="0", mode="deep"), dev, state, now_ts=10_000_000)
        state, _ = tick.tick_device(_rhass(area="10", mode="deep"), dev, state, now_ts=10_060_000)
        self.assertAlmostEqual(state["used_ml"], 90.0, places=1)
        state, _ = tick.tick_device(_rhass(area="20", mode="unavailable"), dev, state, now_ts=10_120_000)
        self.assertFalse(state.get("accounting_incomplete", False))
        self.assertAlmostEqual(state["used_ml"] - 90.0, 90.0, places=1)
        self.assertTrue(state.get("cycle_degraded_setting"))
        self.assertIn("observed_setting_unavailable", state.get("cycle_degraded_reasons") or [])
        state["used_ml"] = 3000.0
        state["user_empty_active"] = True
        state, _ = tick.tick_device(_rhass(status="charging", vac="docked", area="20", mode="unavailable"), dev, state, now_ts=10_180_000)
        self.assertFalse(state["calibration_history"][0]["accepted"])
        self.assertEqual(state["calibration_history"][0]["reason"], "calibration_sample_incomplete_cycle")

    def test_observation_gap_during_pending_dreame_lock_marks_reset_failed(self):
        state = {
            "last_reset_ts": 12345,
            "dreame_lock_unverified_reset": 12345,
            "dreame_locked_settings": {"pending": {"wetness_level": {"value": "16"}}},
        }
        tick._open_observation_gap(state, 50_000)
        self.assertEqual(state.get("dreame_lock_failed_reset"), 12345)
        self.assertNotIn("dreame_locked_settings", state)

    def test_unavailable_observed_route_reuses_last_task_value_in_run_features(self):
        dev = _roborock_labeled()
        state = {**BASE, "last_area": 0, "cycle_full_confirmed": True}
        state, _ = tick.tick_device(_rhass(area="0", route="deep"), dev, state, now_ts=10_000_000)
        state, _ = tick.tick_device(_rhass(area="5", route="deep"), dev, state, now_ts=10_060_000)
        self.assertEqual(state["task_last_observed_settings"]["cleaning_route"]["value"], "deep")
        state, _ = tick.tick_device(_rhass(area="10", route="unavailable"), dev, state, now_ts=10_120_000)
        # Verify the degraded tick kept using the deep route feature prior (~1.2x).
        self.assertGreater(state["used_ml"], 60.0)


if __name__ == "__main__":
    unittest.main()
