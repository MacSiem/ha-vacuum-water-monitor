"""Stage 2 Package A: unknown models through discovery -> profile -> tick -> sensor."""

from __future__ import annotations

import unittest

from test_beta_runtime_path import _Hass, _S, discovery, effective, tick, sc
from test_user_device_removal import storage
import asyncio


def _discover(platform: str, manufacturer: str, model: str, model_id: str,
              signal_specs: dict[str, tuple[str, str]], states_override=None):
    entities = [{"entity_id": "vacuum.robot", "platform": platform, "unique_id": "v1", "device_id": "d1"}]
    for entity_id, (tkey, uid_suffix) in signal_specs.items():
        entities.append({
            "entity_id": entity_id,
            "platform": platform,
            "unique_id": uid_suffix,
            "device_id": "d1",
            "translation_key": tkey,
        })
    devices = [{"id": "d1", "manufacturer": manufacturer, "model": model, "model_id": model_id}]
    states = {e["entity_id"]: {"state": "on", "attributes": {}} for e in entities}
    if states_override:
        states.update(states_override)
    return discovery.discover_descriptors(entities, devices, states)[0]


def _roborock_unknown(with_mop=True, with_area=True):
    specs = {"sensor.r_status": ("status", "r_status"), "sensor.r_dock_err": ("dock_error", "r_dock_err")}
    if with_area:
        specs["sensor.r_area"] = ("cleaning_area", "r_area")
    if with_mop:
        specs["select.r_mop_mode"] = ("mop_mode", "r_mop_mode")
        specs["select.r_intensity"] = ("mop_intensity", "r_intensity")
        specs["binary_sensor.r_mop"] = ("mop_attached", "r_mop")
    return _discover("roborock", "Roborock", "roborock.vacuum.future99", "future99", specs)


def _ecovacs_unknown():
    specs = {
        "sensor.e_area": ("stats_area", "e_area"),
        "select.e_work_mode": ("work_mode", "e_work_mode"),
        "select.e_water": ("water_amount", "e_water"),
    }
    return _discover("ecovacs", "Ecovacs", "Deebot Future X99", "future_x99", specs)


def _dreame_unknown(with_duration=True):
    specs = {
        "sensor.d_state": ("state", "d_state"),
        "sensor.d_area": ("cleaned_area", "d_area"),
        "select.d_mode": ("cleaning_mode", "d_mode"),
        "binary_sensor.d_mop": ("mop_pad", "d_mop"),
        "sensor.d_dock_err": ("error", "d_dock_err"),
    }
    if with_duration:
        specs["sensor.d_time"] = ("cleaning_time", "d_time")
    return _discover("dreame_vacuum", "Dreametech", "dreame.vacuum.unknown99", "unknown99", specs)


class UnknownModelPackageATests(unittest.TestCase):
    def test_unknown_roborock_and_ecovacs_resolve_automatic_estimate_at_discovery(self):
        for name, desc in (("roborock", _roborock_unknown()), ("ecovacs", _ecovacs_unknown())):
            with self.subTest(name=name):
                self.assertEqual(desc["capability"], "automatic_estimate")
                self.assertEqual(desc["estimate_basis"], "generic_prior")
                self.assertEqual(desc["accounting_evidence"], "labeled_estimate")
                dev = effective({"custom_calibration": {"entity:vacuum.robot": {"tracked_capacity_ml": 4000}}}, desc)
                self.assertEqual(dev["capability"], "automatic_estimate")
                self.assertEqual(dev["estimate_basis"], "generic_prior")
                if name == "roborock":
                    hass = _Hass({
                        "vacuum.robot": _S("cleaning"),
                        "sensor.r_status": _S("cleaning"),
                        "sensor.r_area": _S("0", {"unit_of_measurement": "m²"}),
                        "select.r_mop_mode": _S("standard"),
                        "select.r_intensity": _S("medium"),
                        "binary_sensor.r_mop": _S("on"),
                        "sensor.r_dock_err": _S("ok"),
                    })
                    state = {"used_ml": 0, "initialized": True, "last_reset_ts": 1, "last_area": 0,
                             "last_status": "cleaning", "last_tick_ts": 1_000_000, "cycle_full_confirmed": True}
                    hass2 = _Hass({
                        "vacuum.robot": _S("cleaning"),
                        "sensor.r_status": _S("cleaning"),
                        "sensor.r_area": _S("10", {"unit_of_measurement": "m²"}),
                        "select.r_mop_mode": _S("standard"),
                        "select.r_intensity": _S("medium"),
                        "binary_sensor.r_mop": _S("on"),
                        "sensor.r_dock_err": _S("ok"),
                    })
                    state, _ = tick.tick_device(hass2, dev, state, now_ts=1_060_000)
                else:
                    hass2 = _Hass({
                        "vacuum.robot": _S("cleaning"),
                        "sensor.e_area": _S("10", {"unit_of_measurement": "m²"}),
                        "select.e_work_mode": _S("mop"),
                        "select.e_water": _S("medium"),
                    })
                    state = {"used_ml": 0, "initialized": True, "last_reset_ts": 1, "last_area": 0,
                             "last_status": "cleaning", "last_tick_ts": 1_000_000, "cycle_full_confirmed": True}
                    state, _ = tick.tick_device(hass2, dev, state, now_ts=1_060_000)
                self.assertGreater(state["used_ml"], 0)
                est = sc.estimate_water_state(dev, state, {"custom_calibration": {"entity:vacuum.robot": {"tracked_capacity_ml": 4000}}})
                self.assertEqual(est["capability"], "automatic_estimate")
                self.assertEqual(est["estimate_basis"], "generic_prior")
                self.assertEqual(est["source"], "stored_estimate")
                self.assertIsNotNone(est["remaining_ml"])
                self.assertLess(est["remaining_ml"], 4000)

    def test_unknown_dreame_gets_generic_estimate_and_empty_tank_calibration(self):
        desc = _dreame_unknown(with_duration=True)
        self.assertEqual(desc["capability"], "automatic_estimate")
        self.assertEqual(desc["estimate_basis"], "generic_prior")
        self.assertEqual(desc["accounting_evidence"], "labeled_estimate")
        settings = {"custom_calibration": {"entity:vacuum.robot": {"tracked_capacity_ml": 4000}}}
        dev = {**effective(settings, desc), "tracked_reservoir": "dock_clean", "tracked_capacity_ml": 4000}
        self.assertEqual(dev["capability"], "automatic_estimate")
        def dhass(status="mopping", vac="cleaning", area="0", time_min="0", mode="mopping", mop="on", err="ok"):
            return _Hass({
                "vacuum.robot": _S(vac),
                "sensor.d_state": _S(status),
                "sensor.d_area": _S(area, {"unit_of_measurement": "m²"}),
                "sensor.d_time": _S(time_min, {"unit_of_measurement": "min"}),
                "select.d_mode": _S(mode),
                "binary_sensor.d_mop": _S(mop),
                "sensor.d_dock_err": _S(err),
            })
        state = {"used_ml": 0, "initialized": True, "last_reset_ts": 1000, "last_area": 0,
                 "last_status": "charging", "last_tick_ts": 940_000, "cycle_full_confirmed": True,
                 "cycle_full_confirmation_source": "card"}
        state, _ = tick.tick_device(dhass("mopping", "cleaning", "0", "0"), dev, state, now_ts=1_000_000)
        state, _ = tick.tick_device(dhass("mopping", "cleaning", "20", "15"), dev, state, now_ts=1_060_000)
        self.assertGreater(state["used_ml"], 0)
        est = sc.estimate_water_state(dev, state, settings)
        self.assertEqual(est["capability"], "automatic_estimate")
        self.assertEqual(est["estimate_basis"], "generic_prior")
        self.assertEqual(est["source"], "stored_estimate")
        # Empty tank calibrates and takes precedence on next tank.
        state["used_ml"] = 3000.0
        state["user_empty_active"] = True
        state, _ = tick.tick_device(dhass("charging", "docked", "20", "15"), dev, state, now_ts=1_120_000)
        self.assertEqual(state["calibration_samples"], 1)
        self.assertTrue(state["calibration_history"][0]["accepted"])
        self.assertGreater(state["calibration_factor"], 1.0)

    def test_unknown_dreame_without_duration_sensor_still_learns_nominal_time_and_no_double_count(self):
        desc = _dreame_unknown(with_duration=False)
        settings = {"custom_calibration": {"entity:vacuum.robot": {"tracked_capacity_ml": 4000, "tracked_reservoir": "dock_clean"}}}
        dev = effective(settings, desc)
        dev["tracked_reservoir"] = "dock_clean"
        dev["tracked_capacity_ml"] = 4000
        store = storage.VacuumWaterStorage(None)
        asyncio.run(store.async_set_tank_state("vacuum.robot", {"initialized": True, "last_status": "charging"}))
        state = asyncio.run(store.async_reset_tank("vacuum.robot", "2026-12-01T10:00:00Z", 1_000_000, source="card"))
        def dhass(status="charging", vac="docked", area="0", mode="mopping", mop="on"):
            return _Hass({
                "vacuum.robot": _S(vac),
                "sensor.d_state": _S(status),
                "sensor.d_area": _S(area, {"unit_of_measurement": "m²"}),
                "select.d_mode": _S(mode),
                "binary_sensor.d_mop": _S(mop),
                "sensor.d_dock_err": _S("ok"),
            })
        ts = 1_000_000
        for cycle in range(3):
            asyncio.run(store.async_set_tank_state("vacuum.robot", state))
            state = asyncio.run(store.async_reset_tank("vacuum.robot", f"2026-12-0{cycle + 1}T10:00:00Z", ts, source="card"))
            state, _ = tick.tick_device(dhass("charging", "docked", "0"), dev, state, now_ts=ts)
            self.assertIsNotNone((state.get("nominal_time_learning") or {}).get("cycle"))
            state, _ = tick.tick_device(dhass("mopping", "cleaning", "0"), dev, state, now_ts=ts + 60_000)
            state, _ = tick.tick_device(dhass("mopping", "cleaning", "10"), dev, state, now_ts=ts + 120_000)
            if cycle == 0:
                # First tank before nominal learning is active uses generic prior.
                self.assertAlmostEqual(state["used_ml"], 70.0, places=1)
            ts += 120_000
            for i in range(1, 31):
                ts += 60_000
                state, _ = tick.tick_device(dhass("mopping", "cleaning", str(10 + i)), dev, state, now_ts=ts)
            state["user_empty_active"] = True
            state, _ = tick.tick_device(dhass("charging", "docked", "40"), dev, state, now_ts=ts + 60_000)
            ts += 120_000
        self.assertEqual(state["nominal_time_resolution"]["status"], "active")
        # Next full tank uses nominal_full_to_empty_time WITHOUT double-counting area.
        asyncio.run(store.async_set_tank_state("vacuum.robot", state))
        state = asyncio.run(store.async_reset_tank("vacuum.robot", "2026-12-04T12:00:00Z", ts, source="card"))
        t0 = ts
        state, _ = tick.tick_device(dhass("charging", "docked", "0"), dev, state, now_ts=t0)
        rate = state["nominal_time_cycle_rate"]
        self.assertGreater(rate, 0)
        state, _ = tick.tick_device(dhass("mopping", "cleaning", "0"), dev, state, now_ts=t0 + 60_000)
        state, _ = tick.tick_device(dhass("mopping", "cleaning", "20"), dev, state, now_ts=t0 + 120_000)
        self.assertEqual(state["last_accounting_evidence"], "nominal_full_to_empty_time")
        self.assertAlmostEqual(state["used_ml"], rate, delta=0.5)

    def test_unknown_model_user_rate_and_physical_sensor_always_win(self):
        desc = _dreame_unknown(with_duration=True)
        user_settings = {"custom_calibration": {"entity:vacuum.robot": {"tracked_capacity_ml": 4000, "usage_ml_per_m2": {"default": 12}}}}
        dev_user = effective(user_settings, desc)
        self.assertEqual(dev_user["usage_ml_per_m2"]["default"], 12)
        self.assertNotEqual(dev_user.get("accounting_evidence"), "labeled_estimate")
        dev_sensor = {
            **effective({}, desc),
            "water_volume_sensor": "sensor.real_vol",
            "water_volume_reservoir": "dock_clean",
            "tracked_reservoir": "dock_clean",
            "tracked_capacity_ml": 4000,
        }
        hass = _Hass({
            "vacuum.robot": _S("cleaning"),
            "sensor.d_state": _S("mopping"),
            "sensor.d_area": _S("10", {"unit_of_measurement": "m²"}),
            "sensor.d_time": _S("5", {"unit_of_measurement": "min"}),
            "select.d_mode": _S("mopping"),
            "binary_sensor.d_mop": _S("on"),
            "sensor.d_dock_err": _S("ok"),
            "sensor.real_vol": _S("3210", {"unit_of_measurement": "ml"}),
        })
        state, _ = tick.tick_device(hass, dev_sensor, {"used_ml": 0}, now_ts=1_000_000)
        est = sc.estimate_water_state(dev_sensor, state, {})
        self.assertEqual(est["source"], "real_sensor")
        self.assertEqual(est["remaining_ml"], 3210)

    def test_robot_without_mop_evidence_stays_unknown(self):
        desc = _roborock_unknown(with_mop=False, with_area=True)
        self.assertEqual(desc["capability"], "unknown")
        self.assertIsNone(desc.get("estimate_basis"))
        dev = effective({}, desc)
        self.assertEqual(dev["capability"], "unknown")
        self.assertEqual(dev.get("usage_ml_per_m2") or {}, {})

    def test_unknown_robot_without_area_uses_time_prior(self):
        desc = _roborock_unknown(with_mop=True, with_area=False)
        self.assertEqual(desc["capability"], "automatic_estimate")
        self.assertEqual(desc["estimate_basis"], "generic_prior")
        dev = effective({"custom_calibration": {"entity:vacuum.robot": {"tracked_capacity_ml": 4000}}}, desc)
        def mhass(vac="cleaning", status="cleaning"):
            return _Hass({
                "vacuum.robot": _S(vac),
                "sensor.r_status": _S(status),
                "select.r_mop_mode": _S("standard"),
                "select.r_intensity": _S("medium"),
                "binary_sensor.r_mop": _S("on"),
                "sensor.r_dock_err": _S("ok"),
            })
        state = {"used_ml": 0, "initialized": True, "last_reset_ts": 1, "last_status": "cleaning",
                 "last_tick_ts": 1_000_000, "cycle_full_confirmed": True}
        state, _ = tick.tick_device(mhass(), dev, state, now_ts=1_060_000)
        self.assertTrue(state.get("time_prior_active"))
        self.assertGreater(state["used_ml"], 0)

    def _run_non_dreame_four_tanks(self, platform, manufacturer, model, model_id, specs, state_fn, wash_status):
        desc = _discover(platform, manufacturer, model, model_id, specs)
        settings = {"custom_calibration": {"entity:vacuum.robot": {"tracked_capacity_ml": 4000, "tracked_reservoir": "dock_clean"}}}
        dev = {**effective(settings, desc), "tracked_reservoir": "dock_clean", "tracked_capacity_ml": 4000}
        store = storage.VacuumWaterStorage(None)
        state = {}
        ts = 1_000_000
        factors = []
        for tank in range(5):
            asyncio.run(store.async_set_tank_state("vacuum.robot", state))
            state = asyncio.run(store.async_reset_tank("vacuum.robot", f"2026-12-0{tank + 1}T10:00:00Z", ts, source="card"))
            state, _ = tick.tick_device(state_fn("docked", "docked", "0"), dev, state, now_ts=ts)
            ts += 60_000
            state, _ = tick.tick_device(state_fn("cleaning", "cleaning", "0"), dev, state, now_ts=ts)
            for i in range(1, 31):
                ts += 60_000
                state, _ = tick.tick_device(state_fn("cleaning", "cleaning", str(i * 10)), dev, state, now_ts=ts)
            # Trigger a separate mop wash on each tank.
            ts += 60_000
            state, _ = tick.tick_device(state_fn("docked", wash_status, "300"), dev, state, now_ts=ts)
            wash_ml = state.get("last_wash_charged_ml")
            if tank >= 3:
                self.assertNotEqual((state.get("nominal_time_resolution") or {}).get("status"), "active",
                                    f"tank {tank + 1} switched to nominal_time_learning")
                self.assertIsNotNone(wash_ml)
                self.assertGreater(wash_ml, 0)
                self.assertGreater(state["calibration_factor"], 1.2)
                self.assertEqual(state["last_accounting_evidence"], "device_calibrated")
                # Also verify the last floor event used area (not active_time).
                floor_events = [e for e in state.get("consumption_events") or [] if e.get("action") == "floor_mopping"]
                self.assertTrue(floor_events)
                self.assertEqual(floor_events[-1]["source"], "area")
            # Close tank as empty: predicted ~2220 ml vs 3800 ml target -> factor ~1.71.
            ts += 60_000
            state["user_empty_active"] = True
            state, _ = tick.tick_device(state_fn("docked", "charging", "300"), dev, state, now_ts=ts)
            factors.append(state["calibration_factor"])
            ts += 120_000
        self.assertGreater(state["calibration_samples"], 3)
        self.assertAlmostEqual(factors[4], factors[3], delta=0.15)
        self.assertNotEqual((state.get("nominal_time_resolution") or {}).get("status"), "active")

    def test_unknown_roborock_with_area_stays_on_area_calibration_over_four_tanks(self):
        specs = {
            "sensor.r_status": ("status", "r_status"),
            "sensor.r_area": ("cleaning_area", "r_area"),
            "select.r_mop_mode": ("mop_mode", "r_mop_mode"),
            "select.r_clean_mode": ("cleaning_mode", "r_clean_mode"),
            "select.r_intensity": ("mop_intensity", "r_intensity"),
            "binary_sensor.r_mop": ("mop_attached", "r_mop"),
            "sensor.r_dock_err": ("dock_error", "r_dock_err"),
        }
        def state_fn(vac, status, area):
            return _Hass({
                "vacuum.robot": _S(vac),
                "sensor.r_status": _S(status),
                "sensor.r_area": _S(area, {"unit_of_measurement": "m²"}),
                "select.r_mop_mode": _S("standard"),
                "select.r_clean_mode": _S("mopping"),
                "select.r_intensity": _S("medium"),
                "binary_sensor.r_mop": _S("on"),
                "sensor.r_dock_err": _S("ok"),
            })
        self._run_non_dreame_four_tanks("roborock", "Roborock", "roborock.vacuum.future99", "future99",
                                        specs, state_fn, "washing_the_mop")

    def test_unknown_ecovacs_with_area_stays_on_area_calibration_over_four_tanks(self):
        specs = {
            "sensor.e_area": ("stats_area", "e_area"),
            "select.e_work_mode": ("work_mode", "e_work_mode"),
            "select.e_water": ("water_amount", "e_water"),
            "sensor.e_station": ("station_state", "e_station"),
        }
        def state_fn(vac, status, area):
            return _Hass({
                "vacuum.robot": _S(vac),
                "sensor.e_area": _S(area, {"unit_of_measurement": "m²"}),
                "select.e_work_mode": _S("mop"),
                "select.e_water": _S("medium"),
                "sensor.e_station": _S("washing_mop" if status == "washing_mop" else "idle"),
            })
        self._run_non_dreame_four_tanks("ecovacs", "Ecovacs", "Deebot Future X99", "future_x99",
                                        specs, state_fn, "washing_mop")

    def test_unknown_dreame_never_switches_method_mid_tank(self):
        desc = _dreame_unknown(with_duration=False)
        settings = {"custom_calibration": {"entity:vacuum.robot": {"tracked_capacity_ml": 4000, "tracked_reservoir": "dock_clean"}}}
        dev = {**effective(settings, desc), "tracked_reservoir": "dock_clean", "tracked_capacity_ml": 4000}
        store = storage.VacuumWaterStorage(None)

        def dhass(status="charging", vac="docked", area="0", mode="mopping", mop="on"):
            return _Hass({
                "vacuum.robot": _S(vac),
                "sensor.d_state": _S(status),
                "sensor.d_area": _S(area, {"unit_of_measurement": "m²"}),
                "select.d_mode": _S(mode),
                "binary_sensor.d_mop": _S(mop),
                "sensor.d_dock_err": _S("ok"),
            })

        # Part A: tank started on area (generic_prior) must NOT switch to nominal_full_to_empty_time mid-tank.
        state = asyncio.run(store.async_reset_tank("vacuum.robot", "2026-12-01T10:00:00Z", 1_000_000, source="card"))
        state, _ = tick.tick_device(dhass("charging", "docked", "0"), dev, state, now_ts=1_000_000)
        state, _ = tick.tick_device(dhass("mopping", "cleaning", "0"), dev, state, now_ts=1_060_000)
        state, _ = tick.tick_device(dhass("mopping", "cleaning", "10"), dev, state, now_ts=1_120_000)
        self.assertAlmostEqual(state["used_ml"], 70.0, places=1)
        self.assertEqual(state["last_accounting_source"], "area")
        # Even if 3 agreeing nominal samples appear mid-tank with a rate, this tank stays on area.
        ctx = state["nominal_time_learning"]["cycle"]["context"]
        state["nominal_time_learning"]["contexts"] = [{
            "context": ctx, "samples": [{"rate": 120.0, "ts": i} for i in (1, 2, 3)],
            "candidates": [], "status": "active", "last_ts": 3,
        }]
        state["nominal_time_cycle_rate"] = 120.0
        state["nominal_time_rate_context"] = tick._digest(ctx)
        # Re-open from a non-zero tank where nominal_time_start_pending was set mid-tank.
        state["nominal_time_start_pending"] = True
        state, _ = tick.tick_device(dhass("mopping", "cleaning", "20"), dev, state, now_ts=1_180_000)
        self.assertEqual(state["last_accounting_source"], "area")
        self.assertAlmostEqual(state["used_ml"], 140.0, places=1)

        # Part B: tank started on nominal_full_to_empty_time switches cleanly to area
        # estimate when mode changes mid-tank (mopping -> sweeping_and_mopping -> mopping),
        # keeping prior usage, charging only new area, widening uncertainty, and
        # refusing to teach calibration from the mixed tank.
        ts = 2_000_000
        for cycle in range(3):
            asyncio.run(store.async_set_tank_state("vacuum.robot", state if cycle else {}))
            state = asyncio.run(store.async_reset_tank("vacuum.robot", f"2026-12-0{cycle + 2}T10:00:00Z", ts, source="card"))
            state, _ = tick.tick_device(dhass("charging", "docked", "0"), dev, state, now_ts=ts)
            state, _ = tick.tick_device(dhass("mopping", "cleaning", "0"), dev, state, now_ts=ts + 60_000)
            ts += 60_000
            for i in range(1, 31):
                ts += 60_000
                state, _ = tick.tick_device(dhass("mopping", "cleaning", str(i)), dev, state, now_ts=ts)
            state["user_empty_active"] = True
            state, _ = tick.tick_device(dhass("charging", "docked", "30"), dev, state, now_ts=ts + 60_000)
            ts += 120_000
        self.assertEqual(state["nominal_time_resolution"]["status"], "active")
        samples_before = sum(len(c.get("samples") or []) for c in state["nominal_time_learning"]["contexts"])
        asyncio.run(store.async_set_tank_state("vacuum.robot", state))
        state = asyncio.run(store.async_reset_tank("vacuum.robot", "2026-12-06T10:00:00Z", ts, source="card"))
        state, _ = tick.tick_device(dhass("charging", "docked", "0"), dev, state, now_ts=ts)
        rate = state["nominal_time_cycle_rate"]
        state, _ = tick.tick_device(dhass("mopping", "cleaning", "0"), dev, state, now_ts=ts + 60_000)
        state, _ = tick.tick_device(dhass("mopping", "cleaning", "5"), dev, state, now_ts=ts + 120_000)
        used_nominal = state["used_ml"]
        self.assertAlmostEqual(used_nominal, rate, delta=0.5)
        self.assertEqual(state["last_accounting_evidence"], "nominal_full_to_empty_time")
        band_before = sc.estimate_water_state(dev, state, {})["uncertainty_percent"]

        # Context changes mid-tank (mopping -> sweeping_and_mopping) for 40 m²:
        # prior usage is kept, new 40 m² is charged at generic_prior (7 ml/m² = 280 ml).
        state, _ = tick.tick_device(dhass("mopping", "cleaning", "25", mode="sweeping_and_mopping"), dev, state, now_ts=ts + 180_000)
        state, _ = tick.tick_device(dhass("mopping", "cleaning", "45", mode="sweeping_and_mopping"), dev, state, now_ts=ts + 240_000)
        self.assertFalse(state.get("accounting_incomplete", False))
        self.assertAlmostEqual(state["used_ml"], used_nominal + 280.0, delta=0.5)
        self.assertTrue(state.get("cycle_degraded_setting"))
        self.assertIn("nominal_time_context_changed", state.get("cycle_degraded_reasons") or [])
        self.assertEqual(state["last_accounting_source"], "area")
        band_after = sc.estimate_water_state(dev, state, {})["uncertainty_percent"]
        self.assertIsNotNone(band_after)
        self.assertGreaterEqual(band_after, band_before if band_before is not None else 65)

        # Returning to the first mode (mopping) for 10 more m² charges ONLY those 10 m² (70 ml).
        state, _ = tick.tick_device(dhass("mopping", "cleaning", "55", mode="mopping"), dev, state, now_ts=ts + 300_000)
        self.assertFalse(state.get("accounting_incomplete", False))
        self.assertAlmostEqual(state["used_ml"], used_nominal + 350.0, delta=0.5)

        # Empty tank must teach neither area calibration nor nominal_time_learning.
        state["used_ml"] = 3000.0
        state["user_empty_active"] = True
        state, _ = tick.tick_device(dhass("charging", "docked", "55", mode="mopping"), dev, state, now_ts=ts + 360_000)
        self.assertEqual(state.get("calibration_samples", 0), 0)
        self.assertFalse(state["calibration_history"][0]["accepted"])
        self.assertEqual(state["calibration_history"][0]["reason"], "calibration_sample_incomplete_cycle")
        samples_after = sum(len(c.get("samples") or []) for c in state["nominal_time_learning"]["contexts"])
        self.assertEqual(samples_after, samples_before)

        # After full refill, the next tank starting in mopping still uses nominal_full_to_empty_time.
        asyncio.run(store.async_set_tank_state("vacuum.robot", state))
        state = asyncio.run(store.async_reset_tank("vacuum.robot", "2026-12-07T10:00:00Z", ts + 420_000, source="card"))
        state, _ = tick.tick_device(dhass("charging", "docked", "0", mode="mopping"), dev, state, now_ts=ts + 420_000)
        state, _ = tick.tick_device(dhass("mopping", "cleaning", "0", mode="mopping"), dev, state, now_ts=ts + 480_000)
        state, _ = tick.tick_device(dhass("mopping", "cleaning", "10", mode="mopping"), dev, state, now_ts=ts + 540_000)
        self.assertEqual(state["last_accounting_evidence"], "nominal_full_to_empty_time")
        self.assertAlmostEqual(state["used_ml"], state["nominal_time_cycle_rate"], delta=0.5)

    def test_unknown_dreame_5180_active_nominal_time_survives_upgrade(self):
        desc = _dreame_unknown(with_duration=False)
        settings = {"custom_calibration": {"entity:vacuum.robot": {"tracked_capacity_ml": 4000, "tracked_reservoir": "dock_clean"}}}
        dev = {**effective(settings, desc), "tracked_reservoir": "dock_clean", "tracked_capacity_ml": 4000}
        store = storage.VacuumWaterStorage(None)

        def dhass(status="charging", vac="docked", area="0", mode="mopping", mop="on"):
            return _Hass({
                "vacuum.robot": _S(vac),
                "sensor.d_state": _S(status),
                "sensor.d_area": _S(area, {"unit_of_measurement": "m²"}),
                "select.d_mode": _S(mode),
                "binary_sensor.d_mop": _S(mop),
                "sensor.d_dock_err": _S("ok"),
            })

        # Simulate a 5.18.0 persisted state where nominal_time_learning reached active status.
        state = {}
        ts = 5_000_000
        for cycle in range(3):
            asyncio.run(store.async_set_tank_state("vacuum.robot", state))
            state = asyncio.run(store.async_reset_tank("vacuum.robot", f"2026-12-1{cycle}T10:00:00Z", ts, source="card"))
            state, _ = tick.tick_device(dhass("charging", "docked", "0"), dev, state, now_ts=ts)
            state, _ = tick.tick_device(dhass("mopping", "cleaning", "0"), dev, state, now_ts=ts + 60_000)
            ts += 60_000
            for i in range(1, 31):
                ts += 60_000
                state, _ = tick.tick_device(dhass("mopping", "cleaning", str(i)), dev, state, now_ts=ts)
            state["user_empty_active"] = True
            state, _ = tick.tick_device(dhass("charging", "docked", "30"), dev, state, now_ts=ts + 60_000)
            ts += 120_000
        self.assertEqual(state["nominal_time_resolution"]["status"], "active")
        # After upgrade + full refill, active nominal learning is preserved and does not double-count area.
        asyncio.run(store.async_set_tank_state("vacuum.robot", state))
        state = asyncio.run(store.async_reset_tank("vacuum.robot", "2026-12-15T10:00:00Z", ts, source="card"))
        state, _ = tick.tick_device(dhass("charging", "docked", "0"), dev, state, now_ts=ts)
        self.assertEqual(state["nominal_time_resolution"]["status"], "active")
        self.assertNotEqual(state["nominal_time_learning"].get("last_reason"), "time_method_replaced")
        rate = state["nominal_time_cycle_rate"]
        state, _ = tick.tick_device(dhass("mopping", "cleaning", "0"), dev, state, now_ts=ts + 60_000)
        state, _ = tick.tick_device(dhass("mopping", "cleaning", "30"), dev, state, now_ts=ts + 120_000)
        self.assertEqual(state["last_accounting_evidence"], "nominal_full_to_empty_time")
        self.assertAlmostEqual(state["used_ml"], rate, delta=0.5)
        # Also simulate upgrading mid-tank from 5.18.0 (no nominal_time_tank_mode key yet).
        state.pop("nominal_time_tank_mode", None)
        used_before = state["used_ml"]
        state, _ = tick.tick_device(dhass("mopping", "cleaning", "60"), dev, state, now_ts=ts + 180_000)
        self.assertEqual(state["last_accounting_evidence"], "nominal_full_to_empty_time")
        self.assertAlmostEqual(state["used_ml"] - used_before, rate, delta=0.5)
        self.assertEqual(state["nominal_time_tank_mode"]["mode"], "nominal")

    def test_unknown_dreame_nominal_time_does_not_switch_on_settled_dock_or_sweeping(self):
        desc = _dreame_unknown(with_duration=False)
        settings = {"custom_calibration": {"entity:vacuum.robot": {"tracked_capacity_ml": 4000, "tracked_reservoir": "dock_clean"}}}
        dev = {**effective(settings, desc), "tracked_reservoir": "dock_clean", "tracked_capacity_ml": 4000}
        store = storage.VacuumWaterStorage(None)

        def dhass(status="charging", vac="docked", area="0", mode="mopping", mop="on"):
            return _Hass({
                "vacuum.robot": _S(vac),
                "sensor.d_state": _S(status),
                "sensor.d_area": _S(area, {"unit_of_measurement": "m²"}),
                "select.d_mode": _S(mode),
                "binary_sensor.d_mop": _S(mop),
                "sensor.d_dock_err": _S("ok"),
            })

        state = {}
        ts = 8_000_000
        for cycle in range(3):
            asyncio.run(store.async_set_tank_state("vacuum.robot", state))
            state = asyncio.run(store.async_reset_tank("vacuum.robot", f"2026-12-2{cycle}T10:00:00Z", ts, source="card"))
            state, _ = tick.tick_device(dhass("charging", "docked", "0"), dev, state, now_ts=ts)
            state, _ = tick.tick_device(dhass("mopping", "cleaning", "0"), dev, state, now_ts=ts + 60_000)
            ts += 60_000
            for i in range(1, 31):
                ts += 60_000
                state, _ = tick.tick_device(dhass("mopping", "cleaning", str(i)), dev, state, now_ts=ts)
            state["user_empty_active"] = True
            state, _ = tick.tick_device(dhass("charging", "docked", "30"), dev, state, now_ts=ts + 60_000)
            ts += 120_000
        asyncio.run(store.async_set_tank_state("vacuum.robot", state))
        state = asyncio.run(store.async_reset_tank("vacuum.robot", "2026-12-25T10:00:00Z", ts, source="card"))
        state, _ = tick.tick_device(dhass("charging", "docked", "0"), dev, state, now_ts=ts)
        rate = state["nominal_time_cycle_rate"]
        state, _ = tick.tick_device(dhass("mopping", "cleaning", "0"), dev, state, now_ts=ts + 60_000)
        state, _ = tick.tick_device(dhass("mopping", "cleaning", "5"), dev, state, now_ts=ts + 120_000)
        self.assertEqual(state["nominal_time_tank_mode"]["mode"], "nominal")
        # Brief vacuum-only or docked state with unavailable mode must NOT degrade or switch away.
        state, _ = tick.tick_device(dhass("charging", "docked", "5", mode="unavailable"), dev, state, now_ts=ts + 180_000)
        self.assertEqual(state["nominal_time_tank_mode"]["mode"], "nominal")
        self.assertFalse(state.get("cycle_degraded_setting", False))
        # Returning to mopping still uses nominal_full_to_empty_time.
        state, _ = tick.tick_device(dhass("mopping", "cleaning", "5", mode="mopping"), dev, state, now_ts=ts + 240_000)
        state, _ = tick.tick_device(dhass("mopping", "cleaning", "10", mode="mopping"), dev, state, now_ts=ts + 300_000)
        self.assertEqual(state["nominal_time_tank_mode"]["mode"], "nominal")
        self.assertEqual(state["last_accounting_evidence"], "nominal_full_to_empty_time")
        self.assertGreaterEqual(state["used_ml"], rate)


if __name__ == "__main__":
    unittest.main()
