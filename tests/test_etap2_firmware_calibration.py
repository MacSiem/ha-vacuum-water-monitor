"""Stage 2 Package F: firmware update preserves learned scale with wider band."""

from __future__ import annotations

import math
import unittest
from unittest.mock import patch

from test_beta_runtime_path import BASE, _Hass, _S, discovery, effective, sc, tick
from test_profile_selection import context, profile


def _roborock_device(firmware="4.3.6_1518"):
    entities = [
        {"entity_id": "vacuum.r", "platform": "roborock", "unique_id": "v1", "device_id": "d1"},
        {"entity_id": "sensor.r_status", "platform": "roborock", "unique_id": "s1", "device_id": "d1", "translation_key": "status"},
        {"entity_id": "sensor.r_area", "platform": "roborock", "unique_id": "a1", "device_id": "d1", "translation_key": "cleaning_area"},
        {"entity_id": "select.r_mop_mode", "platform": "roborock", "unique_id": "m1", "device_id": "d1", "translation_key": "mop_mode"},
        {"entity_id": "select.r_intensity", "platform": "roborock", "unique_id": "i1", "device_id": "d1", "translation_key": "mop_intensity"},
        {"entity_id": "binary_sensor.r_mop", "platform": "roborock", "unique_id": "p1", "device_id": "d1", "translation_key": "mop_attached"},
    ]
    devices = [{"id": "d1", "manufacturer": "Roborock", "model": "roborock.vacuum.a97",
                "model_id": "a97", "sw_version": firmware}]
    states = {e["entity_id"]: {"state": "on", "attributes": {}} for e in entities}
    desc = discovery.discover_descriptors(entities, devices, states)[0]
    dev = effective({}, desc)
    dev["tracked_reservoir"] = "dock_clean"
    dev["tracked_capacity_ml"] = 4000
    return dev


def _rhass(vac="docked", status="charging", area="0"):
    return _Hass({
        "vacuum.r": _S(vac),
        "sensor.r_status": _S(status),
        "sensor.r_area": _S(area, {"unit_of_measurement": "m²"}),
        "select.r_mop_mode": _S("standard"),
        "select.r_intensity": _S("medium"),
        "binary_sensor.r_mop": _S("on"),
    })


class FirmwareCalibrationPackageFTests(unittest.TestCase):
    def test_firmware_update_preserves_learned_scale_with_wider_band_until_next_tank(self):
        dev_old = _roborock_device("4.3.6_1518")
        dev_new = _roborock_device("4.3.6_1600")
        learned = 1.35
        state = {
            **BASE, "last_area": 0, "cycle_full_confirmed": True,
            "calibration_factor": learned, "calibration_samples": 3,
            "calibration_log_factors": [math.log(1.33), math.log(1.35), math.log(1.37)],
            "calibration_basis": "confirmed_full_nominal_empty",
            "estimator_version": sc.estimation.ESTIMATOR_VERSION,
            "estimator_residuals": {"simultaneous": [4.0, -3.0, 5.0]},
            "estimator_residual_ts": {"simultaneous": 100},
        }
        state, _ = tick.tick_device(_rhass(area="0"), dev_old, state, now_ts=10_000_000)
        band_before = sc.estimate_water_state(dev_old, state, {})["uncertainty_percent"]
        self.assertAlmostEqual(state["calibration_factor"], learned, places=2)

        # Routine firmware update arrives while docked.
        state, _ = tick.tick_device(_rhass(area="0"), dev_new, state, now_ts=10_060_000)
        self.assertAlmostEqual(state["calibration_factor"], learned, places=2)
        self.assertEqual(state["calibration_basis"], "firmware_carried")
        self.assertEqual(state["calibration_samples"], 0)
        band_after_fw = sc.estimate_water_state(dev_new, state, {})["uncertainty_percent"]
        self.assertGreater(band_after_fw, band_before)

        # First calibrated tank on the new firmware clears firmware_carried basis.
        state["used_ml"] = 3700.0
        state["user_empty_active"] = True
        state, _ = tick.tick_device(_rhass(area="0"), dev_new, state, now_ts=10_120_000)
        self.assertTrue(state["calibration_history"][0]["accepted"])
        self.assertEqual(state["calibration_samples"], 1)
        self.assertEqual(state["calibration_basis"], "confirmed_full_nominal_empty")
        band_after_tank = sc.estimate_water_state(dev_new, state, {})["uncertainty_percent"]
        self.assertLess(band_after_tank, band_after_fw)

    def test_unconfirmed_tank_after_firmware_update_keeps_firmware_carried_basis(self):
        dev_old = _roborock_device("4.3.6_1518")
        dev_new = _roborock_device("4.3.6_1600")
        state = {
            **BASE, "last_area": 0, "cycle_full_confirmed": True,
            "calibration_factor": 1.35, "calibration_samples": 3,
            "calibration_log_factors": [math.log(1.33), math.log(1.35), math.log(1.37)],
            "calibration_basis": "confirmed_full_nominal_empty",
        }
        state, _ = tick.tick_device(_rhass(area="0"), dev_old, state, now_ts=10_000_000)
        state, _ = tick.tick_device(_rhass(area="0"), dev_new, state, now_ts=10_060_000)
        state["used_ml"] = 2800.0
        state["user_empty_active"] = True
        state, _ = tick.tick_device(_rhass(area="0"), dev_new, state, now_ts=10_120_000)
        self.assertFalse(state["calibration_history"][0]["accepted"])
        self.assertEqual(state["calibration_basis"], "firmware_carried")
        self.assertEqual(state["calibration_samples"], 0)

    def test_persisted_5180_state_without_hardware_identity_keeps_scale_on_firmware_update(self):
        dev_old = _roborock_device("4.3.6_1518")
        dev_new = _roborock_device("4.3.6_1600")
        state = {
            **BASE, "last_area": 0, "cycle_full_confirmed": True,
            "calibration_factor": 1.35, "calibration_samples": 3,
            "calibration_log_factors": [math.log(1.33), math.log(1.35), math.log(1.37)],
            "calibration_basis": "confirmed_full_nominal_empty",
        }
        state, _ = tick.tick_device(_rhass(area="0"), dev_old, state, now_ts=10_000_000)
        # Strip the new key to simulate a state persisted by 5.18.0.
        state.pop("accounting_calibration_hardware_identity", None)
        state, _ = tick.tick_device(_rhass(area="0"), dev_new, state, now_ts=10_060_000)
        self.assertAlmostEqual(state["calibration_factor"], 1.35, places=2)
        self.assertEqual(state["calibration_basis"], "firmware_carried")

    def test_persisted_5180_state_does_not_carry_across_non_firmware_change(self):
        dev_old = _roborock_device("4.3.6_1518")
        dev_new = _roborock_device("4.3.6_1600")
        dev_new["tracked_capacity_ml"] = 3500
        state = {
            **BASE, "last_area": 0, "cycle_full_confirmed": True,
            "calibration_factor": 1.35, "calibration_samples": 3,
            "calibration_log_factors": [math.log(1.33), math.log(1.35), math.log(1.37)],
            "calibration_basis": "confirmed_full_nominal_empty",
        }
        state, _ = tick.tick_device(_rhass(area="0"), dev_old, state, now_ts=10_000_000)
        state.pop("accounting_calibration_hardware_identity", None)
        state, _ = tick.tick_device(_rhass(area="0"), dev_new, state, now_ts=10_060_000)
        self.assertEqual(state["calibration_factor"], 1)
        self.assertNotEqual(state.get("calibration_basis"), "firmware_carried")

    def test_strict_verified_profile_still_separates_firmware_context(self):
        ctx = context()
        ctx["firmware"] = "1"
        dev1 = {
            "vacuum_entity": "vacuum.r", "area_sensor": "sensor.r_area",
            "consumption_context": ctx, "tracked_reservoir": "dock_clean",
            "mop_mode_entity": "select.r_mop_mode",
        }
        dev2 = {**dev1, "consumption_context": {**ctx, "firmware": "2"}}
        with patch("vwmruntimepkg.profiles.CONSUMPTION_SNAPSHOT", {"schema_version": 2, "profiles": [profile()]}):
            s = tick.tick_device(_Hass({
                "vacuum.r": _S("cleaning"),
                "sensor.r_area": _S("10", {"unit_of_measurement": "m²"}),
                "select.r_mop_mode": _S("confirmed"),
            }), dev1, {"used_ml": 0, "last_area": 9, "last_tick_ts": 60_000}, now_ts=120_000)[0]
            changed = tick.tick_device(_Hass({
                "vacuum.r": _S("cleaning"),
                "sensor.r_area": _S("12", {"unit_of_measurement": "m²"}),
                "select.r_mop_mode": _S("confirmed"),
            }), dev2, s, now_ts=180_000)[0]
        self.assertEqual(changed["used_ml"], 10)
        self.assertEqual(changed["last_accounting_reason"], "accounting_context_changed")
        self.assertNotEqual(changed.get("calibration_basis"), "firmware_carried")

    def test_firmware_carried_adds_extra_band_without_shrinking_cold_start_prior(self):
        # n=0 with class_prior (50%) must widen by +10% to 60%, never shrink to 40%.
        band = sc.estimation.estimate_band(
            {"calibration_basis": "firmware_carried", "calibration_samples": 0, "used_ml": 100.0},
            "class_prior",
        )
        self.assertEqual(band["percent"], 60)
        # n=0 with generic_prior (65%) caps at MAX_TOTAL_BAND_PERCENT (75%).
        band_gen = sc.estimation.estimate_band(
            {"calibration_basis": "firmware_carried", "calibration_samples": 0, "used_ml": 100.0},
            "generic_prior",
        )
        self.assertEqual(band_gen["percent"], 75)


if __name__ == "__main__":
    unittest.main()
