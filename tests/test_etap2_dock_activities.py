"""Stage 2 Package D: dock water transfer and tray cleaning activities."""

from __future__ import annotations

import json
import unittest

from test_beta_runtime_path import BASE, _Hass, _S, discovery, effective, sc, tick
from vwmruntimepkg.refill import apply_refill, revert_unconfirmed_refill


def _roborock_labeled(reservoir="dock_clean", capacity=4000):
    entities = [
        {"entity_id": "vacuum.r", "platform": "roborock", "unique_id": "v1", "device_id": "d1"},
        {"entity_id": "sensor.r_status", "platform": "roborock", "unique_id": "s1", "device_id": "d1", "translation_key": "status"},
        {"entity_id": "sensor.r_area", "platform": "roborock", "unique_id": "a1", "device_id": "d1", "translation_key": "cleaning_area"},
        {"entity_id": "select.r_mop_mode", "platform": "roborock", "unique_id": "m1", "device_id": "d1", "translation_key": "mop_mode"},
        {"entity_id": "select.r_intensity", "platform": "roborock", "unique_id": "i1", "device_id": "d1", "translation_key": "mop_intensity"},
        {"entity_id": "binary_sensor.r_mop", "platform": "roborock", "unique_id": "p1", "device_id": "d1", "translation_key": "mop_attached"},
        {"entity_id": "sensor.r_dock", "platform": "roborock", "unique_id": "dk1", "device_id": "d1", "translation_key": "dock_status"},
    ]
    devices = [{"id": "d1", "manufacturer": "Roborock", "model": "roborock.vacuum.a97", "model_id": "a97"}]
    states = {e["entity_id"]: {"state": "on", "attributes": {}} for e in entities}
    desc = discovery.discover_descriptors(entities, devices, states)[0]
    dev = effective({}, desc)
    dev["dock_status_sensor"] = "sensor.r_dock"
    dev["tracked_reservoir"] = reservoir
    dev["tracked_capacity_ml"] = capacity
    return dev


def _rhass(vac="docked", status="charging", dock="idle", area="0", extra=None):
    values = {
        "vacuum.r": _S(vac),
        "sensor.r_status": _S(status),
        "sensor.r_dock": _S(dock),
        "sensor.r_area": _S(area, {"unit_of_measurement": "m²"}),
        "select.r_mop_mode": _S("standard"),
        "select.r_intensity": _S("medium"),
        "binary_sensor.r_mop": _S("on"),
    }
    if extra:
        values.update(extra)
    return _Hass(values)


class DockActivitiesPackageDTests(unittest.TestCase):
    def test_transfer_to_robot_on_dock_clean_neither_voids_nor_double_counts(self):
        dev = _roborock_labeled(reservoir="dock_clean", capacity=4000)
        for dock_state in ("refilling_robot_tank", "robot_tank_refilling", "transferring_water_to_robot"):
            with self.subTest(dock_state=dock_state):
                state = {**BASE, "used_ml": 500.0, "last_area": 10.0, "cycle_full_confirmed": True,
                         "last_reset_ts": 1_000, "last_status": "charging"}
                state, _ = tick.tick_device(_rhass(dock=dock_state, area="10"), dev, state, now_ts=10_000_000)
                self.assertFalse(state.get("accounting_incomplete", False))
                self.assertEqual(state["used_ml"], 500.0)
                self.assertEqual(state["last_dock_transfer"]["action"], "tracked_via_floor")
                # Subsequent mopping continues normally and tank remains calibratable.
                state, _ = tick.tick_device(_rhass(vac="cleaning", status="cleaning", dock="idle", area="10"), dev, state, now_ts=10_060_000)
                state, _ = tick.tick_device(_rhass(vac="cleaning", status="cleaning", dock="idle", area="20"), dev, state, now_ts=10_120_000)
                self.assertFalse(state.get("accounting_incomplete", False))
                self.assertEqual(state["used_ml"], 560.0)
                self.assertNotIn("calibration_sample_incomplete_cycle", [r.get("reason") for r in state.get("calibration_history") or []])

    def test_transfer_to_robot_on_robot_clean_is_a_single_refill_not_consumption(self):
        dev = _roborock_labeled(reservoir="robot_clean", capacity=300)
        for dock_state in ("refilling_robot_tank", "robot_tank_refilling", "transferring_water_to_robot"):
            with self.subTest(dock_state=dock_state):
                state = {**BASE, "used_ml": 180.0, "last_area": 10.0, "cycle_full_confirmed": True,
                         "last_reset_ts": 1_000, "last_status": "charging", "refill_history": []}
                state, _ = tick.tick_device(_rhass(dock=dock_state, area="10"), dev, state, now_ts=10_000_000)
                self.assertFalse(state.get("accounting_incomplete", False))
                self.assertEqual(state["used_ml"], 0)
                self.assertEqual(len(state["refill_history"]), 1)
                self.assertEqual(state["last_dock_transfer"]["action"], "refill")
                # Repeated tick in the same transfer state does not duplicate the refill.
                state, _ = tick.tick_device(_rhass(dock=dock_state, area="10"), dev, state, now_ts=10_030_000)
                self.assertEqual(state["used_ml"], 0)
                self.assertEqual(len(state["refill_history"]), 1)
                est = sc.estimate_water_state(dev, state, {})
                self.assertEqual(est["source"], "unknown")
                self.assertIsNone(est["remaining_ml"])
                self.assertFalse(est["cycle_full_confirmed"])
                self.assertTrue(state["refill_full_unconfirmed"])

    def test_transfer_with_physical_volume_sensor_does_not_override_sensor(self):
        dev = {
            **_roborock_labeled(reservoir="robot_clean", capacity=300),
            "water_volume_sensor": "sensor.vol",
            "water_volume_reservoir": "robot_clean",
        }
        state = {**BASE, "used_ml": 120.0, "last_area": 0.0, "last_water_volume_ml": 180.0,
                 "last_reset_ts": 1_000, "refill_history": []}
        state, _ = tick.tick_device(
            _rhass(dock="refilling_robot_tank", extra={"sensor.vol": _S("180", {"unit_of_measurement": "ml"})}),
            dev, state, now_ts=10_000_000,
        )
        self.assertEqual(state["refill_history"], [])
        self.assertEqual(sc.estimate_water_state(dev, state, {})["source"], "real_sensor")
        self.assertEqual(sc.estimate_water_state(dev, state, {})["remaining_ml"], 180)

    def test_tray_cleaning_widens_band_without_guessing_volume_and_blocks_calibration(self):
        dev = _roborock_labeled(reservoir="dock_clean", capacity=4000)
        for dock_state in ("tray_cleaning", "cleaning_tray", "washing_tray", "cleaning_wash_tray"):
            with self.subTest(dock_state=dock_state):
                state = {
                    **BASE, "used_ml": 500.0, "last_area": 10.0, "cycle_full_confirmed": True,
                    "last_reset_ts": 1_000, "last_status": "charging",
                    "estimator_version": sc.estimation.ESTIMATOR_VERSION,
                    "estimator_residuals": {"simultaneous": [4.0, -3.0, 5.0]},
                    "estimator_residual_ts": {"simultaneous": 100},
                    "calibration_samples": 3, "calibration_factor": 1.0,
                    "calibration_log_factors": [0.0, 0.0, 0.0],
                }
                band_before = sc.estimate_water_state(dev, state, {})["uncertainty_percent"]
                state, _ = tick.tick_device(_rhass(dock=dock_state, area="10"), dev, state, now_ts=10_000_000)
                self.assertFalse(state.get("accounting_incomplete", False))
                self.assertEqual(state["used_ml"], 500.0)
                self.assertTrue(state.get("cycle_unmeasured_tray_cleaning"))
                self.assertEqual(state["last_unmeasured_dock_activity"]["reason"], "dock_activity_volume_unmeasured")
                band_after = sc.estimate_water_state(dev, state, {})["uncertainty_percent"]
                self.assertGreater(band_after, band_before)

                # Empty tank cannot calibrate from this cycle.
                state["used_ml"] = 3000.0
                state["user_empty_active"] = True
                state, _ = tick.tick_device(_rhass(dock="idle", area="10"), dev, state, now_ts=10_060_000)
                self.assertFalse(state["calibration_history"][0]["accepted"])
                self.assertEqual(state["calibration_history"][0]["reason"], "calibration_sample_incomplete_cycle")

                # Full refill clears the flag and restores the narrow band.
                apply_refill(state, 10_120_000, "card", rebaseline=False)
                self.assertFalse(state.get("cycle_unmeasured_tray_cleaning"))
                self.assertEqual(sc.estimate_water_state(dev, state, {})["uncertainty_percent"], band_before)

    def test_tray_cleaning_on_strict_path_remains_fail_closed(self):
        strict_dev = {
            "vacuum_entity": "vacuum.r",
            "dock_status_sensor": "sensor.r_dock",
            "tracked_reservoir": "dock_clean",
            "tracked_capacity_ml": 4000,
        }
        state = {**BASE, "used_ml": 100.0, "last_reset_ts": 1_000, "last_status": "charging"}
        state, _ = tick.tick_device(_rhass(dock="tray_cleaning"), strict_dev, state, now_ts=10_000_000)
        self.assertTrue(state["accounting_incomplete"])
        self.assertEqual(state["used_ml"], 100.0)
        self.assertEqual(state["last_unmeasured_dock_activity"]["reason"], "dock_activity_volume_unmeasured")

    def test_transfer_to_robot_clean_is_unconfirmed_without_declared_practice(self):
        dev = _roborock_labeled(reservoir="robot_clean", capacity=300)
        state = {**BASE, "used_ml": 180.0, "last_area": 10.0, "cycle_full_confirmed": True,
                 "last_reset_ts": 1_000, "last_status": "charging", "refill_history": [],
                 "calibration_samples": 0, "calibration_factor": 1.0}
        state, _ = tick.tick_device(_rhass(dock="refilling_robot_tank", area="10"), dev, state, now_ts=10_000_000)
        self.assertEqual(state["used_ml"], 0)
        self.assertFalse(state["cycle_full_confirmed"])
        self.assertTrue(state["refill_full_unconfirmed"])
        self.assertIsNone(state["cycle_full_confirmation_source"])
        self.assertEqual(state["refill_history"][0]["full_confirmed"], False)
        self.assertIsNone(state["refill_history"][0]["full_reason"])
        # Empty tank after unconfirmed automatic transfer must NOT teach calibration.
        state["used_ml"] = 250.0
        state["user_empty_active"] = True
        state, _ = tick.tick_device(_rhass(dock="idle", area="10"), dev, state, now_ts=10_060_000)
        self.assertEqual(state.get("calibration_samples", 0), 0)

    def test_transfer_to_robot_clean_confirmed_when_user_declared_full_practice(self):
        dev = _roborock_labeled(reservoir="robot_clean", capacity=300)
        dev["full_refill_practice_confirmed"] = True
        state = {**BASE, "used_ml": 180.0, "last_area": 10.0, "cycle_full_confirmed": True,
                 "last_reset_ts": 1_000, "last_status": "charging", "refill_history": []}
        state, _ = tick.tick_device(_rhass(dock="refilling_robot_tank", area="10"), dev, state, now_ts=10_000_000)
        self.assertEqual(state["used_ml"], 0)
        self.assertTrue(state["cycle_full_confirmed"])
        self.assertFalse(state["refill_full_unconfirmed"])
        self.assertEqual(state["cycle_full_confirmation_source"], "declared_full_refill_practice")
        est = sc.estimate_water_state(dev, state, {})
        self.assertEqual(est["source"], "stored_estimate")
        self.assertEqual(est["remaining_ml"], 300)

    def test_transfer_to_robot_clean_restart_flap_interrupt_and_revert(self):
        dev = _roborock_labeled(reservoir="robot_clean", capacity=300)
        state = {**BASE, "used_ml": 180.0, "last_area": 10.0, "cycle_full_confirmed": True,
                 "last_reset_ts": 1_000, "last_status": "charging", "refill_history": []}
        state, _ = tick.tick_device(_rhass(dock="refilling_robot_tank", area="10"), dev, state, now_ts=10_000_000)
        self.assertEqual(len(state["refill_history"]), 1)
        self.assertEqual(state["refill_revert"]["fields"]["used_ml"], 180.0)

        # HA restart mid-transfer (JSON roundtrip while still in refilling_robot_tank).
        state = json.loads(json.dumps(state))
        state, _ = tick.tick_device(_rhass(dock="refilling_robot_tank", area="10"), dev, state, now_ts=10_020_000)
        self.assertEqual(len(state["refill_history"]), 1)
        self.assertEqual(state["refill_revert"]["fields"]["used_ml"], 180.0)

        # Brief flap: charging -> refilling_robot_tank within dedupe window at used_ml == 0.
        state, _ = tick.tick_device(_rhass(dock="charging", area="10"), dev, state, now_ts=10_040_000)
        state, _ = tick.tick_device(_rhass(dock="refilling_robot_tank", area="10"), dev, state, now_ts=10_060_000)
        self.assertEqual(len(state["refill_history"]), 1)
        self.assertEqual(state["refill_revert"]["fields"]["used_ml"], 180.0)

        # Interrupted transfer (error) + some water used + user reverts the unconfirmed refill.
        state, _ = tick.tick_device(_rhass(dock="error", area="10"), dev, state, now_ts=10_080_000)
        state["used_ml"] = 25.0
        self.assertTrue(revert_unconfirmed_refill(state))
        self.assertAlmostEqual(state["used_ml"], 205.0, places=1)
        self.assertFalse(state.get("refill_full_unconfirmed"))
        self.assertEqual(state["refill_history"], [])

    def test_transfer_to_robot_clean_respects_refill_on_dock_clear_false_and_preserves_revert_after_600s(self):
        dev_off = _roborock_labeled(reservoir="robot_clean", capacity=300)
        dev_off["refill_on_dock_clear"] = False
        state_off = {**BASE, "used_ml": 180.0, "last_area": 10.0, "cycle_full_confirmed": True,
                     "last_reset_ts": 1_000, "last_status": "charging", "refill_history": []}
        state_off, _ = tick.tick_device(_rhass(dock="refilling_robot_tank", area="10"), dev_off, state_off, now_ts=10_000_000)
        self.assertEqual(state_off["used_ml"], 180.0)
        self.assertEqual(state_off["refill_history"], [])

        # Repeat transfer after >600 s while used_ml is still 0 must not overwrite refill_revert.
        dev = _roborock_labeled(reservoir="robot_clean", capacity=300)
        state = {**BASE, "used_ml": 180.0, "last_area": 10.0, "cycle_full_confirmed": True,
                 "last_reset_ts": 1_000, "last_status": "charging", "refill_history": []}
        state, _ = tick.tick_device(_rhass(dock="refilling_robot_tank", area="10"), dev, state, now_ts=10_000_000)
        state, _ = tick.tick_device(_rhass(dock="error", area="10"), dev, state, now_ts=10_060_000)
        state, _ = tick.tick_device(_rhass(dock="refilling_robot_tank", area="10"), dev, state, now_ts=10_900_000)
        self.assertEqual(len(state["refill_history"]), 1)
        self.assertEqual(state["refill_revert"]["fields"]["used_ml"], 180.0)


if __name__ == "__main__":
    unittest.main()
