"""Stage 2 mandatory edge cases & cross-cutting invariants."""

from __future__ import annotations

import json
import math
import unittest
from unittest.mock import patch

from test_beta_runtime_path import BASE, _Hass, _S, discovery, effective, sc, tick
from vwmruntimepkg import refill


def _roborock_dev(model="roborock.vacuum.a97", model_id="a97", capacity=4000, extra=None):
    entities = [
        {"entity_id": "vacuum.r", "platform": "roborock", "unique_id": "v1", "device_id": "d1"},
        {"entity_id": "sensor.r_status", "platform": "roborock", "unique_id": "s1", "device_id": "d1", "translation_key": "status"},
        {"entity_id": "sensor.r_area", "platform": "roborock", "unique_id": "a1", "device_id": "d1", "translation_key": "cleaning_area"},
        {"entity_id": "select.r_mop_mode", "platform": "roborock", "unique_id": "m1", "device_id": "d1", "translation_key": "mop_mode"},
        {"entity_id": "select.r_intensity", "platform": "roborock", "unique_id": "i1", "device_id": "d1", "translation_key": "mop_intensity"},
        {"entity_id": "binary_sensor.r_mop", "platform": "roborock", "unique_id": "p1", "device_id": "d1", "translation_key": "mop_attached"},
    ]
    devices = [{"id": "d1", "manufacturer": "Roborock", "model": model, "model_id": model_id, "sw_version": "4.3.6"}]
    states = {e["entity_id"]: {"state": "on", "attributes": {}} for e in entities}
    desc = discovery.discover_descriptors(entities, devices, states)[0]
    dev = effective({}, desc)
    dev["tracked_reservoir"] = "dock_clean"
    dev["tracked_capacity_ml"] = capacity
    if extra:
        dev.update(extra)
    return dev


def _rhass(vac="docked", status="charging", area="0", mop_mode="standard", intensity="medium", mop="on"):
    return _Hass({
        "vacuum.r": _S(vac),
        "sensor.r_status": _S(status),
        "sensor.r_area": _S(area, {"unit_of_measurement": "m²"}),
        "select.r_mop_mode": _S(mop_mode),
        "select.r_intensity": _S(intensity),
        "binary_sensor.r_mop": _S(mop),
    })


def _dreame_l40_ae():
    entities = [
        {"entity_id": "vacuum.d", "platform": "dreame_vacuum", "unique_id": "v1", "device_id": "d1"},
        {"entity_id": "sensor.d_state", "platform": "dreame_vacuum", "unique_id": "s1", "device_id": "d1", "translation_key": "state"},
        {"entity_id": "sensor.d_area", "platform": "dreame_vacuum", "unique_id": "a1", "device_id": "d1", "translation_key": "cleaned_area"},
        {"entity_id": "select.d_mode", "platform": "dreame_vacuum", "unique_id": "m1", "device_id": "d1", "translation_key": "cleaning_mode"},
        {"entity_id": "select.d_wetness", "platform": "dreame_vacuum", "unique_id": "w1", "device_id": "d1", "translation_key": "wetness_level"},
        {"entity_id": "binary_sensor.d_mop", "platform": "dreame_vacuum", "unique_id": "p1", "device_id": "d1", "translation_key": "mop_pad"},
    ]
    devices = [{"id": "d1", "manufacturer": "Dreame", "model": "dreame.vacuum.r2579h", "sw_version": "4.3.9"}]
    states = {
        "vacuum.d": {"state": "docked", "attributes": {}},
        "sensor.d_state": {"state": "charging", "attributes": {}},
        "sensor.d_area": {"state": "0", "attributes": {"unit_of_measurement": "m²"}},
        "select.d_mode": {"state": "sweeping_and_mopping", "attributes": {"options": ["sweeping", "mopping", "sweeping_and_mopping"]}},
        "select.d_wetness": {"state": "16", "attributes": {"min": 1, "max": 32}},
        "binary_sensor.d_mop": {"state": "on", "attributes": {}},
    }
    desc = discovery.discover_descriptors(entities, devices, states)[0]
    dev = effective({}, desc)
    dev["tracked_reservoir"] = "dock_clean"
    return dev


def _dhass(vac="docked", state="charging", area="0", mode="sweeping_and_mopping", wetness="16", mop="on"):
    return _Hass({
        "vacuum.d": _S(vac),
        "sensor.d_state": _S(state),
        "sensor.d_area": _S(area, {"unit_of_measurement": "m²"}),
        "select.d_mode": _S(mode, {"options": ["sweeping", "mopping", "sweeping_and_mopping"]}),
        "select.d_wetness": _S(wetness, {"min": 1, "max": 32}),
        "binary_sensor.d_mop": _S(mop),
    })


class Stage2EdgeCasesTests(unittest.TestCase):
    def test_known_model_s8_maxv_ultra_monotonic_and_non_negative(self):
        dev = _roborock_dev("roborock.vacuum.a97", "a97")
        self.assertEqual(dev["profile_key"], "roborock_s8_maxv_ultra")
        state = {**BASE, "last_area": 0}
        steps = [
            (_rhass("docked", "charging", "0"), 10_000_000),
            (_rhass("cleaning", "cleaning", "0"), 10_060_000),
            (_rhass("cleaning", "washing_the_mop", "0"), 10_120_000),
            (_rhass("cleaning", "cleaning", "10"), 10_180_000),
            (_rhass("cleaning", "cleaning", "25"), 10_240_000),
            (_rhass("cleaning", "washing_the_mop", "25"), 10_300_000),
            (_rhass("docked", "charging", "25"), 10_360_000),
        ]
        prev_used = 0.0
        for hass, ts in steps:
            state, _ = tick.tick_device(hass, dev, state, now_ts=ts)
            used = state["used_ml"]
            self.assertGreaterEqual(used, 0.0)
            self.assertGreaterEqual(used, prev_used)
            prev_used = used
        self.assertGreater(prev_used, 0.0)
        est = sc.estimate_water_state(dev, state, {})
        self.assertGreater(est["used_ml"], 0.0)
        self.assertFalse(est.get("accounting_incomplete", False))

    def test_dreame_l40_ultra_ae_end_to_end_discovery_to_sensor(self):
        dev = _dreame_l40_ae()
        self.assertEqual(dev["profile_key"], "dreame_l40_ultra_ae")
        self.assertEqual(dev["tracked_capacity_ml"], 4500)
        state = {**BASE, "last_area": 0}
        state, _ = tick.tick_device(_dhass("docked", "charging", "0"), dev, state, now_ts=10_000_000)
        state, _ = tick.tick_device(_dhass("cleaning", "cleaning", "0"), dev, state, now_ts=10_060_000)
        state, _ = tick.tick_device(_dhass("cleaning", "cleaning", "20"), dev, state, now_ts=10_120_000)
        self.assertGreater(state["used_ml"], 0.0)
        est = sc.estimate_water_state(dev, state, {})
        self.assertEqual(est["used_ml"], state["used_ml"])
        self.assertFalse(est.get("accounting_incomplete", False))
        self.assertIsNotNone(est["uncertainty_percent"])

    def test_vacuum_only_uses_zero_water(self):
        dev = _roborock_dev()
        state = {**BASE, "last_area": 0}
        for ts, vac, status, area in (
            (10_000_000, "docked", "charging", "0"),
            (10_060_000, "cleaning", "cleaning", "0"),
            (10_120_000, "cleaning", "cleaning", "15"),
            (10_180_000, "cleaning", "cleaning", "35"),
            (10_240_000, "docked", "charging", "35"),
        ):
            state, _ = tick.tick_device(
                _rhass(vac, status, area, mop_mode="vacuum_only", mop="off"),
                dev, state, now_ts=ts,
            )
            self.assertEqual(state["used_ml"], 0.0)

    def test_ha_restart_mid_clean_keeps_continuity_without_double_charge(self):
        dev = _roborock_dev()
        state = {**BASE, "last_area": 0}
        state, _ = tick.tick_device(_rhass("cleaning", "cleaning", "0"), dev, state, now_ts=10_000_000)
        state, _ = tick.tick_device(_rhass("cleaning", "cleaning", "10"), dev, state, now_ts=10_060_000)
        before_restart = state["used_ml"]
        self.assertGreater(before_restart, 0.0)

        # Simulate HA restart: JSON roundtrip of persisted state + new process epoch.
        persisted = json.loads(json.dumps(state))
        with patch.object(tick, "_DREAME_PROCESS_EPOCH", "restarted-epoch"):
            after_same, _ = tick.tick_device(_rhass("cleaning", "cleaning", "10"), dev, persisted, now_ts=10_120_000)
            self.assertEqual(after_same["used_ml"], before_restart)
            after_more, _ = tick.tick_device(_rhass("cleaning", "cleaning", "20"), dev, after_same, now_ts=10_180_000)
        self.assertGreater(after_more["used_ml"], before_restart)
        self.assertAlmostEqual(after_more["used_ml"], before_restart * 2, delta=before_restart * 0.25)

    def test_area_counter_reset_mid_tank_never_decreases_or_double_charges(self):
        dev = _roborock_dev()
        state = {**BASE, "last_area": 0}
        state, _ = tick.tick_device(_rhass("cleaning", "cleaning", "0"), dev, state, now_ts=10_000_000)
        state, _ = tick.tick_device(_rhass("cleaning", "cleaning", "20"), dev, state, now_ts=10_060_000)
        used_at_20 = state["used_ml"]
        self.assertGreater(used_at_20, 0.0)

        # New run resets area counter to 0 then climbs to 10.
        state, _ = tick.tick_device(_rhass("cleaning", "cleaning", "0"), dev, state, now_ts=10_120_000)
        self.assertGreaterEqual(state["used_ml"], used_at_20)
        after_reset = state["used_ml"]
        state, _ = tick.tick_device(_rhass("cleaning", "cleaning", "10"), dev, state, now_ts=10_180_000)
        self.assertGreater(state["used_ml"], after_reset)
        # 20 m² + 10 m² = 30 m² total, never 20 + 20 + 10.
        self.assertLess(state["used_ml"], used_at_20 * 1.8)

    def test_double_wash_signal_counts_once(self):
        dev = _roborock_dev()
        state = {**BASE, "last_area": 0}
        state, _ = tick.tick_device(_rhass("docked", "charging", "0"), dev, state, now_ts=10_000_000)
        state, _ = tick.tick_device(_rhass("cleaning", "washing_the_mop", "0"), dev, state, now_ts=10_060_000)
        after_first = state["used_ml"]
        self.assertGreater(after_first, 0.0)
        first_wash_ml = state["cycle_action_totals"].get("mop_wash", 0.0)
        self.assertGreater(first_wash_ml, 0.0)
        # Repeated tick inside the same wash state must not charge a second wash.
        state, _ = tick.tick_device(_rhass("cleaning", "washing_the_mop", "0"), dev, state, now_ts=10_120_000)
        self.assertEqual(state["used_ml"], after_first)
        self.assertEqual(state["cycle_action_totals"].get("mop_wash", 0.0), first_wash_ml)

    def test_partial_refill_vs_full_refill(self):
        dev = _roborock_dev()
        state = {**BASE, "last_area": 0, "used_ml": 1800.0, "cycle_full_confirmed": True,
                 "calibration_factor": 1.0, "calibration_samples": 0}
        # Unconfirmed automatic refill (e.g. single lid opening) is not a confirmed full tank.
        partial = dict(state)
        refill.apply_refill(partial, 10_060_000, "lid", rebaseline=False)
        self.assertFalse(partial["cycle_full_confirmed"])
        self.assertTrue(partial["refill_full_unconfirmed"])
        # Empty signal after an unconfirmed refill must NOT calibrate from it.
        partial["used_ml"] = 2500.0
        partial["user_empty_active"] = True
        partial_after, _ = tick.tick_device(_rhass("docked", "charging", "0"), dev, partial, now_ts=10_120_000)
        self.assertEqual(partial_after.get("calibration_samples", 0), 0)

        # Explicit full refill resets balance to 0 and confirms full tank.
        full = dict(state)
        refill.apply_refill(full, 10_060_000, "service", rebaseline=False)
        self.assertEqual(full["used_ml"], 0.0)
        self.assertTrue(full["cycle_full_confirmed"])
        self.assertFalse(full["refill_full_unconfirmed"])

    def test_persisted_5180_state_with_paused_balance_survives_upgrade_and_resumes_on_refill(self):
        dev = _roborock_dev()
        persisted_5180 = {
            "initialized": True,
            "used_ml": 1450.0,
            "last_area": 22.0,
            "last_status": "charging",
            "last_tick_ts": 9_940_000,
            "last_reset_ts": 9_000_000,
            "cycle_full_confirmed": True,
            "accounting_incomplete": True,
            "missing_usage_rate_reason": "observed_setting_unavailable",
            "calibration_factor": 1.24,
            "calibration_samples": 3,
            "calibration_log_factors": [math.log(1.22), math.log(1.24), math.log(1.26)],
            "calibration_basis": "confirmed_full_nominal_empty",
            "calibration_history": [{"ts": 8_000_000, "accepted": True, "predicted_ml": 3800.0, "target_ml": 3800.0}],
            "automatic_sessions": [{"start_ts": 9_500_000, "end_ts": 9_600_000, "used_ml": 400.0}],
            "observed_settings": {"mop_mode": {"value": "standard"}, "mop_intensity": {"value": "medium"}},
        }
        # First tick after upgrade preserves calibration, history, sessions, and paused balance.
        upgraded, _ = tick.tick_device(_rhass("docked", "charging", "22"), dev, json.loads(json.dumps(persisted_5180)), now_ts=10_000_000)
        self.assertAlmostEqual(upgraded["calibration_factor"], 1.24, places=2)
        self.assertEqual(upgraded["calibration_samples"], 3)
        self.assertEqual(len(upgraded["calibration_history"]), 1)
        self.assertEqual(len(upgraded["automatic_sessions"]), 1)
        self.assertEqual(upgraded["used_ml"], 1450.0)
        self.assertTrue(upgraded["accounting_incomplete"])

        # Full refill clears the paused balance and resumes normal accounting.
        refilled = dict(upgraded)
        refill.apply_refill(refilled, 10_060_000, "card", rebaseline=False)
        self.assertEqual(refilled["used_ml"], 0.0)
        self.assertFalse(refilled["accounting_incomplete"])
        self.assertAlmostEqual(refilled["calibration_factor"], 1.24, places=2)
        resumed, _ = tick.tick_device(_rhass("cleaning", "cleaning", "22"), dev, refilled, now_ts=10_120_000)
        resumed, _ = tick.tick_device(_rhass("cleaning", "cleaning", "32"), dev, resumed, now_ts=10_180_000)
        self.assertGreater(resumed["used_ml"], 0.0)
        self.assertFalse(resumed["accounting_incomplete"])

    def test_physical_sensor_and_user_rate_take_precedence(self):
        # User custom rate overrides the catalogue rate.
        dev_user = effective({"custom_calibration": {"entity:vacuum.r": {"usage_ml_per_m2": {"default": 25.0}}}}, {
            "vacuum_entity": "vacuum.r", "profile_key": "roborock_s8" + "_maxv_ultra",
            "signals": {"area_sensor": "sensor.r_area", "mop_mode_entity": "select.r_mop_mode",
                        "mop_intensity_entity": "select.r_intensity", "mop_attached_sensor": "binary_sensor.r_mop",
                        "status_sensor": "sensor.r_status"},
        })
        dev_user["tracked_reservoir"] = "dock_clean"
        dev_user["tracked_capacity_ml"] = 4000
        self.assertEqual(dev_user["usage_ml_per_m2"]["default"], 25.0)
        state_u, _ = tick.tick_device(_rhass("cleaning", "cleaning", "0"), dev_user, {**BASE, "last_area": 0}, now_ts=10_000_000)
        state_u, _ = tick.tick_device(_rhass("cleaning", "cleaning", "10"), dev_user, state_u, now_ts=10_060_000)
        self.assertGreaterEqual(state_u["used_ml"], 200.0)

        # Physical volume sensor wins over estimated usage.
        dev_phys = _roborock_dev(extra={"water_volume_sensor": "sensor.r_water_ml", "water_volume_reservoir": "dock_clean"})
        state = {**BASE, "last_area": 0, "used_ml": 0.0, "last_water_volume_ml": 4000.0}
        hass_phys = _Hass({
            "vacuum.r": _S("cleaning"),
            "sensor.r_status": _S("cleaning"),
            "sensor.r_area": _S("10", {"unit_of_measurement": "m²"}),
            "sensor.r_water_ml": _S("3750", {"unit_of_measurement": "mL"}),
            "select.r_mop_mode": _S("standard"),
            "select.r_intensity": _S("medium"),
            "binary_sensor.r_mop": _S("on"),
        })
        after_phys, _ = tick.tick_device(hass_phys, dev_phys, state, now_ts=10_060_000)
        self.assertAlmostEqual(after_phys["used_ml"], 250.0, places=1)


if __name__ == "__main__":
    unittest.main()
