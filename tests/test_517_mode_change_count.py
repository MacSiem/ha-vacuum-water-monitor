"""5.17.0: a setting change during a run keeps the water level on the card.

Before 5.17.0 a setting change whose counter interval could not be bounded by
the strict check (both rates stored under the previous context, a tick at most
three minutes earlier, no open gap flag) left the tank "incomplete": the level
was unknown until the next refill, often for a day. Now the interval is charged
at the higher of both known rates and only widens the range; a change that
cannot be estimated (a side without a rate) stops the count only until the run
has ended. Covered for the mode signals of Roborock (cleaning mode), Ecovacs
(work mode), Matter (clean mode) and Dreame (cleaning mode).
"""
from __future__ import annotations

import importlib
import unittest

from test_beta_runtime_path import BASE, _Hass, _S, descriptor, discovery, effective, run, sc, tick
from test_5161_sequential_estimate import T90

estimation = importlib.import_module("vwmruntimepkg.estimation")
health = importlib.import_module("vwmruntimepkg.health")


def stale(state):
    """The strict bound no longer matches: the stored rates belong to another context hash
    (two changes seen in one coalesced tick, a mode from a linked program that arrives late)."""
    return {**state, "last_floor_crossing_rates": {**state["last_floor_crossing_rates"], "context": "stale"}}


class RoborockModeChangeTests(unittest.TestCase):
    def setUp(self):
        self.device = effective({}, descriptor())
        self.first = run(self.device, {**BASE, "last_reset_ts": 1, "cycle_full_confirmed": True}, [
            dict(status="cleaning", vac="cleaning", area="0", intensity="standard"),
            dict(status="cleaning", vac="cleaning", area="5", intensity="standard")])

    def test_unbounded_change_keeps_counting_at_the_higher_rate(self):
        standard = self.first["last_floor_crossing_rates"]["area"]
        changed = run(self.device, stale(self.first),
                      [dict(status="cleaning", vac="cleaning", area="7", intensity="mild")], ts=10_120_000)
        self.assertFalse(changed.get("accounting_incomplete"))
        self.assertEqual(changed["last_accounting_reason"], "setting_change_estimated")
        self.assertAlmostEqual(changed["used_ml"], self.first["used_ml"] + 2 * standard, places=1)
        crossing = changed["last_setting_crossing"]
        self.assertEqual((crossing["quantity"], crossing["unit"]), (2, "area_m2"))
        self.assertGreater(crossing["spread_ml"], 0)
        self.assertFalse(changed["session_accounting_valid"])
        estimate = sc.estimate_water_state(self.device, changed, {})
        self.assertIsNotNone(estimate["remaining_ml"])
        self.assertIsNone(estimate["state_reason"])
        # The uncertain share of the tank widens the range.
        plain = sc.estimate_water_state(self.device, {**changed, "cycle_crossing_spread_ml": 0}, {})
        self.assertGreater(estimate["uncertainty_percent"], plain["uncertainty_percent"])
        later = run(self.device, changed, [dict(status="cleaning", vac="cleaning", area="9", intensity="mild")],
                    ts=10_180_000)
        self.assertGreater(later["used_ml"], changed["used_ml"])

    def test_change_with_an_unknown_rate_stops_the_count_only_until_the_run_ends(self):
        lost = {**self.first, "last_floor_crossing_rates": {**self.first["last_floor_crossing_rates"], "area": None}}
        changed = run(self.device, lost, [dict(status="cleaning", vac="cleaning", area="7", intensity="mild")],
                      ts=10_120_000)
        self.assertTrue(changed["accounting_incomplete"])
        self.assertEqual(sc.estimate_water_state(self.device, changed, {})["state_reason"], "accounting_incomplete")
        # The run goes on and ends; the session closes after the idle time.
        state = run(self.device, changed, [dict(status="cleaning", vac="cleaning", area="9", intensity="mild"),
                                           dict(status="charging", vac="docked", area="9", intensity="mild")],
                    ts=10_120_000)
        for _ in range(tick.PHASE_RESOLVE_IDLE_SECONDS // 60 + 2):
            state = run(self.device, state, [dict(status="charging", vac="docked", area="9", intensity="mild")],
                        ts=state["last_tick_ts"])
        self.assertFalse(state.get("session_start_ts"))
        self.assertFalse(state["accounting_incomplete"])
        self.assertTrue(state["cycle_uncounted_interval"])
        interruption = state["last_accounting_interruption"]
        self.assertEqual(interruption["reasons"], ["accounting_context_changed"])
        self.assertEqual(interruption["resolution"], "resumed_after_run")
        estimate = sc.estimate_water_state(self.device, state, {})
        self.assertIsNotNone(estimate["remaining_ml"])
        widened = estimation.estimate_band({**state, "cycle_uncounted_interval": False}, estimate["estimate_basis"])
        self.assertEqual(estimate["uncertainty_percent"],
                         widened["percent"] + estimation.UNCOUNTED_INTERVAL_BAND_PERCENT)
        checks = {c["id"] for c in health.robot_health(self.device, self.device, state, estimate)["checks"]}
        self.assertNotIn("accounting_paused", checks)
        # The tank cannot teach: an interval of it was never counted.
        ended = run(self.device, {**state, "used_ml": 3500},
                    [dict(status="charging", vac="docked", area="9", intensity="mild", dock_err="water_empty")],
                    ts=state["last_tick_ts"] + 60_000)
        self.assertEqual(ended["calibration_history"][0]["reason"], "calibration_sample_incomplete_cycle")

    def test_signal_loss_is_not_a_setting_change(self):
        changed = run(self.device, stale(self.first),
                      [dict(status="cleaning", vac="cleaning", area="7", intensity="unavailable")], ts=10_120_000)
        # Package C + Review Fix 1 contract for labeled_estimate: keep counting with
        # task's last known intensity, mark cycle degraded with observed_setting_unavailable,
        # and block calibration (no accounting_incomplete pause).
        self.assertFalse(changed.get("accounting_incomplete", False))
        self.assertTrue(changed.get("cycle_degraded_setting"))
        self.assertIn("observed_setting_unavailable", changed.get("cycle_degraded_reasons") or [])
        self.assertFalse(changed.get("session_accounting_valid"))

    def test_refill_clears_the_uncounted_interval(self):
        refill = importlib.import_module("vwmruntimepkg.refill")
        state = {**self.first, "cycle_uncounted_interval": True}
        refill.apply_refill(state, 20_000_000, "card", rebaseline=False)
        self.assertFalse(state["cycle_uncounted_interval"])


class EcovacsWorkModeTests(unittest.TestCase):
    def test_work_mode_change_mid_run_keeps_the_level(self):
        robot = T90(mode="vacuum_and_mop")
        robot.step()
        robot.run([2, 4])
        before = robot.state["used_ml"]
        robot.state = stale(robot.state)
        robot.step(mode="mop", area=6, minutes=3)
        self.assertFalse(robot.state.get("accounting_incomplete"))
        self.assertEqual(robot.state["last_accounting_reason"], "setting_change_estimated")
        self.assertGreater(robot.state["used_ml"], before)
        self.assertIsNotNone(robot.estimate()["remaining_ml"])


class MatterCleanModeTests(unittest.TestCase):
    def test_clean_mode_change_mid_run_keeps_the_level(self):
        entities = [
            {"entity_id": "vacuum.robot", "platform": "matter", "device_id": "m", "unique_id": "vac"},
            {"entity_id": "sensor.status", "platform": "matter", "device_id": "m", "unique_id": "status",
             "translation_key": "operational_state"},
            {"entity_id": "select.mode", "platform": "matter", "device_id": "m", "unique_id": "mode",
             "translation_key": "clean_mode"},
        ]
        desc = discovery.discover_descriptors(entities, [
            {"id": "m", "manufacturer": "Tapo", "model": "RV50 Pro Omni (1797)", "model_id": "1797"}], {})[0]
        device = effective({}, desc)
        state = {"initialized": True, "used_ml": 0, "last_tick_ts": 1_000_000, "last_status": "running",
                 "last_reset_ts": 900_000, "cycle_full_confirmed": True}
        values = {"vacuum.robot": _S("cleaning"), "sensor.status": _S("running"), "select.mode": _S("Vacuum and Mop")}
        for minute in range(1, 4):
            state, _ = tick.tick_device(_Hass(values), device, state, now_ts=1_000_000 + minute * 60_000)
        before = state["used_ml"]
        self.assertGreater(before, 0)
        state = stale(state)
        values["select.mode"] = _S("Mop")
        state, _ = tick.tick_device(_Hass(values), device, state, now_ts=1_240_000)
        self.assertFalse(state.get("accounting_incomplete"))
        self.assertEqual(state["last_accounting_reason"], "setting_change_estimated")
        self.assertEqual(state["last_setting_crossing"]["unit"], "active_minutes")
        self.assertGreater(state["used_ml"], before)
        self.assertIsNotNone(sc.estimate_water_state(device, state, {})["remaining_ml"])


class DreameCleaningModeTests(unittest.TestCase):
    def test_cleaning_mode_change_mid_run_keeps_the_level(self):
        signals = {"sensor.robot_status": "status", "sensor.robot_area": "cleaned_area",
                   "select.robot_cleaning_mode": "cleaning_mode", "select.robot_mop_intensity": "mop_pad_humidity"}
        entities = [{"entity_id": "vacuum.robot", "platform": "dreame_vacuum", "unique_id": "v", "device_id": "d"}]
        entities += [{"entity_id": e, "platform": "dreame_vacuum", "unique_id": e, "device_id": "d",
                      "translation_key": k} for e, k in signals.items()]
        desc = discovery.discover_descriptors(entities, [
            {"id": "d", "manufacturer": "Dreametech™", "model": "dreame.vacuum.r2538z"}], {})[0]
        device = effective({}, desc)
        self.assertTrue(device.get("cleaning_mode_entity"))

        def values(area, mode):
            return {"vacuum.robot": _S("cleaning", {"status": "cleaning"}), "sensor.robot_status": _S("cleaning"),
                    "sensor.robot_area": _S(str(area), {"unit_of_measurement": "m²"}),
                    "select.robot_cleaning_mode": _S(mode), "select.robot_mop_intensity": _S("moist")}
        state = {"initialized": True, "used_ml": 0, "last_reset_ts": 1, "cycle_full_confirmed": True}
        for i, area in enumerate((0, 3, 6)):
            state, _ = tick.tick_device(_Hass(values(area, "sweeping_and_mopping")), device, state,
                                        now_ts=1_000_000 + i * 60_000)
        before = state["used_ml"]
        state = stale(state)
        state, _ = tick.tick_device(_Hass(values(8, "mopping")), device, state, now_ts=1_180_000)
        self.assertFalse(state.get("accounting_incomplete"), state.get("last_accounting_reason"))
        self.assertIn(state["last_accounting_reason"], {"setting_change_estimated", "setting_change_upper_bound"})
        self.assertGreater(state["used_ml"], before)


if __name__ == "__main__":
    unittest.main()
