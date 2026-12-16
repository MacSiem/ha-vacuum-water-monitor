"""5.16.1 (#26): a vacuum-then-mop run without a reported phase is a labelled
estimate, the balance stays known and the Repair does not come back after
every run. Scenario matrix: versions/5.16.1/qa/SCENARIUSZE.md (A*, B*, C4).

On 5.16.0 the T90 tests below fail: every such run made the balance unknown
("sequential_phase_unobserved") and raised the "water count paused" Repair.
"""
from __future__ import annotations

import json
import math
import unittest

from test_beta_runtime_path import _Hass, _S, descriptor, discovery, effective, sc, tick
import importlib

refill = importlib.import_module("vwmruntimepkg.refill")
health = importlib.import_module("vwmruntimepkg.health")
estimation = importlib.import_module("vwmruntimepkg.estimation")

AREA = {"unit_of_measurement": "m²"}
MINUTES = {"unit_of_measurement": "min"}


class T90:
    """Ecovacs Deebot T90 Pro Omni (k2iwaq) as Home Assistant Core exposes it."""

    ROLES = {"sensor.area": "stats_area", "sensor.time": "stats_time", "number.flow": "water_amount",
             "select.mode": "work_mode", "binary_sensor.mop": "water_mop_attached", "sensor.station": "station_state"}

    def __init__(self, mode="mop_after_vacuum", name="t90", device_patch=None, state=None):
        entities = [{"entity_id": f"vacuum.{name}", "platform": "ecovacs", "device_id": name, "unique_id": name}]
        entities += [{"entity_id": self._id(e, name), "platform": "ecovacs", "device_id": name,
                      "unique_id": self._id(e, name), "translation_key": key} for e, key in self.ROLES.items()]
        desc = discovery.discover_descriptors(entities, [{"id": name, "manufacturer": "Ecovacs", "model_id": "k2iwaq"}], {})[0]
        self.name = name
        self.device = {**effective({}, desc), **(device_patch or {})}
        self.values = {f"vacuum.{name}": _S("docked"), self._id("sensor.area", name): _S("0", AREA),
                       self._id("sensor.time", name): _S("0", MINUTES),
                       self._id("number.flow", name): _S("23", {"min": 0, "max": 50}),
                       self._id("select.mode", name): _S(mode), self._id("binary_sensor.mop", name): _S("on"),
                       self._id("sensor.station", name): _S("idle")}
        self.state = state if state is not None else {
            "used_ml": 0, "initialized": True, "last_reset_ts": 1, "cycle_full_confirmed": True}
        self.ts = 600_000

    @staticmethod
    def _id(entity, name):
        domain, rest = entity.split(".")
        return f"{domain}.{name}_{rest}"

    def step(self, vacuum=None, area=None, minutes=None, mode=None, station=None, mop=None, seconds=60, raw=None):
        self.ts += seconds * 1000
        n = self.name
        if vacuum is not None:
            self.values[f"vacuum.{n}"] = _S(vacuum)
        if area is not None:
            self.values[self._id("sensor.area", n)] = _S(str(area), AREA)
        if minutes is not None:
            self.values[self._id("sensor.time", n)] = _S(str(minutes), MINUTES)
        if mode is not None:
            self.values[self._id("select.mode", n)] = _S(mode)
        if station is not None:
            self.values[self._id("sensor.station", n)] = _S(station)
        if mop is not None:
            self.values[self._id("binary_sensor.mop", n)] = _S(mop)
        for key, value in (raw or {}).items():
            self.values[key] = value
        self.state, _ = tick.tick_device(_Hass(self.values), self.device, self.state, now_ts=self.ts)
        return self.state

    def run(self, areas, start=0):
        self.step(vacuum="cleaning", area=start)
        for minute, value in enumerate(areas, 1):
            self.step(area=value, minutes=minute)
        return self.state

    def estimate(self):
        return sc.estimate_water_state(self.device, self.state, {})

    def checks(self):
        return {c["id"] for c in health.robot_health(self.device, self.device, self.state, self.estimate())["checks"]}


class T90ReportedRunTests(unittest.TestCase):
    """A1: the reported run (#26) ends with a known balance and no Repair."""

    def test_t90_full_run_is_a_labelled_estimate_without_repair(self):
        robot = T90()
        robot.step()
        robot.run([5, 10, 15, 20])
        robot.step(vacuum="returning", area=22)  # the last interval is charged on the way home
        robot.step(vacuum="docked")
        robot.step(station="washing_mop")
        robot.step(station="drying_mop")
        robot.step(station="idle")
        state = robot.state
        # 22 m2 x 10 ml/m2 (labelled roller estimate) + one 200 ml mop wash.
        self.assertEqual(state["used_ml"], 420)
        self.assertFalse(state.get("accounting_incomplete"))
        self.assertNotIn("last_accounting_interruption", state)
        self.assertTrue(state["cycle_sequential_estimate"])
        estimate = robot.estimate()
        self.assertEqual(estimate["remaining_ml"], 3580)
        self.assertEqual(estimate["estimate_method"], "sequential_phase_estimate")
        self.assertEqual(estimate["uncertainty_percent"], estimation.SEQUENTIAL_PHASE_UNCERTAINTY_PERCENT)
        checks = robot.checks()
        self.assertNotIn("accounting_paused", checks)
        self.assertNotIn("missing_usage_rate", checks)
        report = health.robot_health(robot.device, robot.device, state, estimate)
        self.assertEqual(report["estimate_method"], "sequential_phase_estimate")

    def test_three_runs_in_a_row_never_raise_the_repair(self):
        robot = T90()
        robot.step()
        for _ in range(3):
            robot.run([4, 8])
            robot.step(vacuum="docked")
            robot.step(station="washing_mop")
            robot.step(station="idle")
            self.assertNotIn("accounting_paused", robot.checks())
        self.assertEqual(robot.state["used_ml"], 3 * (8 * 10 + 200))


class SequentialScenarioTests(unittest.TestCase):
    def test_interrupted_runs(self):
        # A2/A3: Ecovacs cannot tell the phases apart; any stop keeps what was counted.
        for stop in ("docked", "returning", "idle", "paused"):
            with self.subTest(stop=stop):
                robot = T90()
                robot.step()
                robot.run([4, 8])
                robot.step(vacuum=stop)
                self.assertEqual(robot.state["used_ml"], 80)
                self.assertFalse(robot.state.get("accounting_incomplete"))
                self.assertIsNotNone(robot.estimate()["remaining_ml"])

    def test_wash_mid_run_counted_once_and_resume_continues(self):
        # A4/A5: a mid-run return for a mop wash, then the run resumes on the same counter.
        robot = T90()
        robot.step()
        robot.run([5, 10])
        robot.step(vacuum="returning")
        robot.step(vacuum="docked", station="washing_mop")
        robot.step(station="washing_mop")
        robot.step(station="idle", vacuum="cleaning")
        robot.step(area=15, minutes=3)
        robot.step(area=20, minutes=4)
        robot.step(vacuum="docked")
        self.assertEqual(robot.state["used_ml"], 10 * 10 + 200 + 10 * 10)
        self.assertFalse(robot.state.get("accounting_incomplete"))

    def test_return_to_dock_and_resume_with_a_new_counter(self):
        # A5: the next task restarts the area counter at zero; nothing is lost or doubled.
        robot = T90()
        robot.step()
        robot.run([5, 10])
        robot.step(vacuum="docked")
        robot.step(vacuum="docked")
        robot.run([3, 6], start=0)
        self.assertEqual(robot.state["used_ml"], 160)
        self.assertFalse(robot.state.get("accounting_incomplete"))

    def test_vacuum_only_and_mop_removed_are_dry(self):
        # A6: no mopping, no estimate.
        for mode, mop in (("vacuum", "on"), ("mop_after_vacuum", "off")):
            with self.subTest(mode=mode, mop=mop):
                robot = T90(mode=mode)
                robot.step(mop=mop)
                robot.run([5, 10])
                self.assertEqual(robot.state["used_ml"], 0)
                self.assertFalse(robot.state.get("cycle_sequential_estimate"))
                self.assertFalse(robot.state.get("accounting_incomplete"))
                self.assertIsNone(robot.estimate()["estimate_method"])

    def test_simultaneous_and_mop_only_unchanged(self):
        # A7: as in 5.16.0, with the class band.
        for mode in ("vacuum_and_mop", "mop"):
            with self.subTest(mode=mode):
                robot = T90(mode=mode)
                robot.step()
                robot.run([5, 10])
                self.assertEqual(robot.state["used_ml"], 100)
                self.assertFalse(robot.state.get("cycle_sequential_estimate"))
                estimate = robot.estimate()
                self.assertEqual(estimate["uncertainty_percent"], 50)
                self.assertIsNone(estimate["estimate_method"])

    def test_mode_change_mid_run(self):
        # A8: rooms with their own mode: simultaneous first, then vacuum-then-mop.
        robot = T90(mode="vacuum_and_mop")
        robot.step()
        robot.run([5, 10])
        self.assertFalse(robot.state.get("cycle_sequential_estimate"))
        robot.step(mode="mop_after_vacuum", area=15, minutes=3)
        robot.step(area=20, minutes=4)
        robot.step(vacuum="docked")
        self.assertTrue(robot.state["cycle_sequential_estimate"])
        self.assertFalse(robot.state.get("accounting_incomplete"))
        self.assertEqual(robot.state["used_ml"], 200)

    def test_gaps_follow_the_same_rules_as_the_simultaneous_mode(self):
        # A10/A12: the estimate never hides a gap; outcomes match vacuum_and_mop.
        def scenario(mode, gap):
            robot = T90(mode=mode)
            robot.step()
            robot.run([5])
            for _ in range(12):
                robot.step(**gap)
            robot.step(vacuum="cleaning", area=40, minutes=20)
            robot.step(area=42, minutes=21)
            robot.step(vacuum="docked")
            return robot.state
        for name, gap in (("area unavailable", {"raw": {"sensor.t90_area": _S("unavailable")}}),
                          ("area unknown", {"raw": {"sensor.t90_area": _S("unknown")}}),
                          ("robot unavailable", {"vacuum": "unavailable"})):
            with self.subTest(gap=name):
                sequential, simultaneous = scenario("mop_after_vacuum", gap), scenario("vacuum_and_mop", gap)
                self.assertEqual(bool(sequential.get("accounting_incomplete")),
                                 bool(simultaneous.get("accounting_incomplete")))
                self.assertEqual(sequential["used_ml"], simultaneous["used_ml"])
                if sequential.get("accounting_incomplete"):
                    self.assertNotIn("sequential_phase_unobserved",
                                     sequential["last_accounting_interruption"]["reasons"])

    def test_short_area_gap_is_bridged(self):
        robot = T90()
        robot.step()
        robot.run([5])
        robot.step(raw={"sensor.t90_area": _S("unavailable")})
        robot.step(area=10, minutes=2)
        robot.step(vacuum="docked")
        self.assertFalse(robot.state.get("accounting_incomplete"))

    def test_state_roundtrip_mid_run(self):
        # A11: a restart or reload mid-run persists and reloads the Store as JSON.
        plain, restarted = T90(), T90()
        for robot in (plain, restarted):
            robot.step()
            robot.run([5, 10])
        restarted.state = json.loads(json.dumps(restarted.state))
        for robot in (plain, restarted):
            robot.step(area=15, minutes=3)
            robot.step(vacuum="returning", area=17)
            robot.step(vacuum="docked")
        self.assertEqual(restarted.state["used_ml"], plain.state["used_ml"])
        self.assertEqual(restarted.state["used_ml"], 170)
        self.assertTrue(restarted.state["cycle_sequential_estimate"])

    def test_two_robots_independent(self):
        # A13: one robot in vacuum-then-mop, another in the simultaneous mode.
        first, second = T90(name="one"), T90(mode="vacuum_and_mop", name="two")
        for robot in (first, second):
            robot.step()
        for area in (5, 10):
            for robot in (first, second):
                robot.step(vacuum="cleaning", area=area)
        self.assertTrue(first.state["cycle_sequential_estimate"])
        self.assertFalse(second.state.get("cycle_sequential_estimate"))
        self.assertEqual(first.estimate()["uncertainty_percent"], 75)
        self.assertEqual(second.estimate()["uncertainty_percent"], 50)

    def test_mode_between_runs_and_refill_resets_band(self):
        # A14 / B1: the band stays wide until the next full refill.
        robot = T90()
        robot.step()
        robot.run([5])
        robot.step(vacuum="docked")
        robot.step(mode="vacuum_and_mop")
        robot.run([5], start=0)
        robot.step(vacuum="docked")
        self.assertEqual(robot.estimate()["uncertainty_percent"], 75)
        refill.apply_refill(robot.state, robot.ts + 1000, "card", rebaseline=False)
        self.assertFalse(robot.state["cycle_sequential_estimate"])
        robot.run([5], start=0)
        self.assertEqual(robot.estimate()["uncertainty_percent"], 50)
        self.assertIsNone(robot.estimate()["estimate_method"])

    def test_refill_during_a_run(self):
        # B1: a refill mid-run starts a new tank; the next interval marks it again.
        robot = T90()
        robot.step()
        robot.run([5])
        refill.apply_refill(robot.state, robot.ts + 1000, "card", rebaseline=False)
        self.assertEqual(robot.state["used_ml"], 0)
        self.assertFalse(robot.state["cycle_sequential_estimate"])
        robot.step(area=10, minutes=2)
        self.assertEqual(robot.state["used_ml"], 50)
        self.assertTrue(robot.state["cycle_sequential_estimate"])
        self.assertIn("cycle_sequential_estimate", refill.REVERT_FIELDS)

    def test_no_rate_stays_unknown_with_the_rate_repair(self):
        # A17 / C2: without any rate the balance is unknown and the Repair asks for the rate.
        robot = T90()
        for key in ("usage_ml_per_m2", "estimate_basis", "estimate_sources", "intensity_factor",
                    "wash_volume_ml", "uncertainty_percent"):
            robot.device.pop(key, None)
        robot.step()
        robot.run([5, 10])
        self.assertTrue(robot.state["accounting_incomplete"])
        self.assertEqual(robot.state["missing_usage_rate_reason"], "missing_area_rate")
        self.assertIsNone(robot.estimate()["remaining_ml"])
        self.assertIn("missing_usage_rate", robot.checks())

    def test_water_off_sequential_is_dry(self):
        # A16: no water reaches the floor.
        dev = dict(effective({}, descriptor("a97")), cleaning_mode_entity="select.robot_cleaning_mode")
        state, ts = {"used_ml": 0, "initialized": True, "last_area": 0, "last_status": "charging",
                     "last_tick_ts": 9_940_000, "last_reset_ts": 0, "cycle_full_confirmed": True}, 10_000_000
        for area in (0, 10, 20):
            ts += 60_000
            state, _ = tick.tick_device(_Hass({
                "sensor.robot_status": _S("cleaning"), "vacuum.robot": _S("cleaning", {"status": "cleaning"}),
                "sensor.robot_area": _S(str(area), AREA), "select.robot_mop_mode": _S("standard"),
                "select.robot_mop_intensity": _S("off"), "sensor.robot_dock_error": _S("ok"),
                "binary_sensor.robot_mop_attached": _S("on"),
                "select.robot_cleaning_mode": _S("vacuum_then_mop")}), dev, state, now_ts=ts)
        self.assertEqual(state["used_ml"], 0)
        self.assertFalse(state.get("cycle_sequential_estimate"))
        self.assertFalse(state.get("accounting_incomplete"))

    def test_sequential_mode_names(self):
        # A18 / D1: the names integrations use for a vacuum-then-mop plan.
        for name in ("mop_after_vacuum", "vacuum_then_mop", "mopping_after_sweeping", "sweep_then_mop",
                     "vac_followed_by_mop", "mopaftervacuum", "vacuumthenmop"):
            self.assertTrue(tick._is_sequential_plan(name), name)
        for name in ("vacuum_and_mop", "vacuum_and_mop_together", "sweeping_and_mopping", "mop", "vacuum",
                     "aftercare", "", None):
            self.assertFalse(tick._is_sequential_plan(name), name)
        # SmartThings Jet Bot "vacuum and mop together" is simultaneous mopping.
        self.assertTrue(tick._is_mop_active("vacuum_and_mop_together", None, None, require_evidence=True))


class BalanceInteractionTests(unittest.TestCase):
    def _used_tank(self, **state):
        robot = T90(state={"used_ml": 3000, "initialized": True, "last_reset_ts": 1, "cycle_full_confirmed": True,
                           "cycle_full_confirmation_source": "card", **state})
        robot.step()
        robot.run([5, 10])
        robot.step(vacuum="docked")
        return robot

    def test_tank_empty_after_estimate_keeps_calibration(self):
        # B2 / B7: the learned factor is applied, but this tank never rescales it.
        robot = self._used_tank(calibration_factor=1.2, calibration_samples=3,
                                calibration_log_factors=[math.log(1.2)] * 3)
        self.assertAlmostEqual(robot.state["used_ml"], 3000 + 10 * 10 * 1.2, places=3)
        robot.state["user_empty_active"] = True
        robot.step()
        self.assertEqual(robot.state["calibration_factor"], 1.2)
        self.assertEqual(robot.state["calibration_samples"], 3)
        self.assertEqual(robot.state["calibration_history"][0]["reason"], "calibration_sample_sequential_estimate")
        self.assertFalse(robot.state["calibration_history"][0]["accepted"])
        self.assertEqual(robot.estimate()["remaining_ml"], 0)

    def test_same_tank_without_sequential_mode_still_calibrates(self):
        # Control: the gate is only the estimate, not the empty press.
        robot = T90(mode="vacuum_and_mop", state={"used_ml": 3000, "initialized": True, "last_reset_ts": 1,
                                                    "cycle_full_confirmed": True, "cycle_full_confirmation_source": "card"})
        robot.step()
        robot.run([5, 10])
        robot.step(vacuum="docked")
        robot.state["user_empty_active"] = True
        robot.step()
        self.assertNotEqual(robot.state["calibration_history"][0]["reason"], "calibration_sample_sequential_estimate")

    def test_dock_empty_alarm_after_estimate(self):
        # B3: Roborock-shaped dock error "water_empty" after a vacuum-then-mop estimate.
        dev = dict(effective({}, descriptor("a97")), cleaning_mode_entity="select.robot_cleaning_mode")
        state, ts = {"used_ml": 3000, "initialized": True, "last_area": 0, "last_status": "charging",
                     "last_tick_ts": 9_940_000, "last_reset_ts": 1, "cycle_full_confirmed": True,
                     "cycle_full_confirmation_source": "card", "calibration_factor": 1.0}, 10_000_000
        def sample(status, area, dock_error):
            return {"sensor.robot_status": _S(status), "vacuum.robot": _S(status, {"status": status}),
                    "sensor.robot_area": _S(str(area), AREA), "select.robot_mop_mode": _S("standard"),
                    "select.robot_mop_intensity": _S("medium"), "sensor.robot_dock_error": _S(dock_error),
                    "binary_sensor.robot_mop_attached": _S("on"), "select.robot_cleaning_mode": _S("vacuum_then_mop")}
        for status, area, error in (("cleaning", 0, "ok"), ("cleaning", 10, "ok"), ("cleaning", 20, "ok"),
                                    ("charging", 20, "water_empty"), ("charging", 20, "water_empty")):
            ts += 60_000
            state, _ = tick.tick_device(_Hass(sample(status, area, error)), dev, state, now_ts=ts)
        self.assertTrue(state["water_empty_active"])
        self.assertTrue(state["cycle_sequential_estimate"])
        self.assertEqual(state.get("calibration_factor"), 1.0)
        self.assertEqual(state["calibration_history"][0]["reason"], "calibration_sample_sequential_estimate")
        self.assertFalse(state["calibration_history"][0]["accepted"])
        self.assertEqual(sc.estimate_water_state(dev, state, {})["remaining_ml"], 0)

    def test_thresholds_use_the_wider_band(self):
        # B4: 1600 of 4000 ml used: 60 % left; cautious bound 30 % at ±75 %, 40 % at ±50 %.
        robot = T90(state={"used_ml": 1490, "initialized": True, "last_reset_ts": 1, "cycle_full_confirmed": True})
        robot.step()
        robot.run([5, 11])
        self.assertEqual(robot.state["used_ml"], 1600)
        estimate = robot.estimate()
        self.assertEqual(estimate["remaining_percent"], 60)
        self.assertEqual(estimate["remaining_percent_low"], 30)
        self.assertEqual(sc.water_level_alert(estimate, 35, 15), "warning")
        simultaneous = sc.estimate_water_state(robot.device, {**robot.state, "cycle_sequential_estimate": False}, {})
        self.assertEqual(sc.water_level_alert(simultaneous, 35, 15), "ok")

    def test_volume_sensor_wins(self):
        # B6: a physical reading is never replaced by the estimate.
        robot = T90(device_patch={"water_volume_sensor": "sensor.volume", "water_volume_reservoir": "dock_clean"})
        robot.values["sensor.volume"] = _S("3500", {"unit_of_measurement": "ml"})
        robot.step()
        robot.run([5, 10])
        self.assertFalse(robot.state.get("cycle_sequential_estimate"))
        estimate = robot.estimate()
        self.assertEqual(estimate["remaining_ml"], 3500)
        self.assertNotEqual(estimate.get("estimate_method"), "sequential_phase_estimate")

    def test_learned_factor_applied_and_session_not_a_learning_sample(self):
        # B7: no forecast, sharing or learned-profile sample is made from the estimate.
        robot = T90(state={"used_ml": 0, "initialized": True, "last_reset_ts": 1, "cycle_full_confirmed": True,
                           "calibration_factor": 0.5, "calibration_samples": 3,
                           "calibration_log_factors": [math.log(0.5)] * 3})
        robot.step()
        robot.run([5, 10])
        robot.step(vacuum="docked")
        self.assertEqual(robot.state["used_ml"], 50)
        self.assertEqual(robot.state["calibration_factor"], 0.5)
        session = robot.state["automatic_sessions"][0]
        self.assertFalse(session["accounting_valid"])
        self.assertEqual(session["water"], 50)  # the history still shows the estimated water

    def test_user_rate_precedence(self):
        # B8: your own rate is used; the phase split is still an estimate.
        robot = T90()
        robot.device.update(usage_ml_per_m2={"default": 2}, accounting_evidence="explicit_user_configuration")
        for key in ("estimate_basis", "estimate_sources", "uncertainty_percent"):
            robot.device.pop(key, None)
        robot.step()
        robot.run([5, 10])
        self.assertEqual(robot.state["used_ml"], 20)
        estimate = robot.estimate()
        self.assertEqual(estimate["uncertainty_percent"], 75)
        self.assertEqual(estimate["estimate_method"], "sequential_phase_estimate")

    def test_matter_rv50_vacuum_then_mop_time_estimate(self):
        # A9: no area counter: active minutes at the labelled time estimate.
        entities = [
            {"entity_id": "vacuum.robot", "platform": "matter", "device_id": "test", "unique_id": "vac"},
            {"entity_id": "sensor.status", "platform": "matter", "device_id": "test", "unique_id": "status",
             "translation_key": "operational_state"},
            {"entity_id": "select.mode", "platform": "matter", "device_id": "test", "unique_id": "mode",
             "translation_key": "clean_mode"},
        ]
        desc = discovery.discover_descriptors(entities, [
            {"id": "test", "manufacturer": "Tapo", "model": "RV50 Pro Omni (1797)", "model_id": "1797"}], {})[0]
        device = sc.build_vacuum_devices({}, {}, [desc])[0]
        eff = effective({}, desc)
        state = {"initialized": True, "used_ml": 0, "last_tick_ts": 1_000_000, "last_status": "running",
                 "last_reset_ts": 900_000, "cycle_full_confirmed": True}
        values = {"vacuum.robot": _S("cleaning"), "sensor.status": _S("running"), "select.mode": _S("Vacuum then Mop")}
        for minute in range(1, 11):
            state, _ = tick.tick_device(_Hass(values), eff, state, now_ts=1_000_000 + minute * 60_000)
        self.assertAlmostEqual(state["used_ml"], 84, places=0)
        self.assertFalse(state.get("accounting_incomplete"))
        estimate = sc.estimate_water_state(device, state, {})
        self.assertGreaterEqual(estimate["uncertainty_percent"], 75)
        self.assertEqual(estimate["estimate_method"], "sequential_phase_estimate")


class StoreCompatibilityTests(unittest.TestCase):
    def test_store_forward_and_rollback_compat(self):
        # C4: the new fields are additive JSON booleans; a 5.16.0 state works unchanged.
        old_state = {"used_ml": 500, "initialized": True, "last_reset_ts": 1, "cycle_full_confirmed": True,
                     "accounting_incomplete": True,
                     "last_accounting_interruption": {"ts": 1, "reasons": ["sequential_phase_unobserved"], "source": "unknown"}}
        robot = T90(state=json.loads(json.dumps(old_state)))
        robot.step()
        robot.run([5])
        # A 5.16.0 tank that was already incomplete stays incomplete until a full refill (C1).
        self.assertTrue(robot.state["accounting_incomplete"])
        self.assertIn("accounting_paused", robot.checks())
        refill.apply_refill(robot.state, robot.ts + 1000, "repair", rebaseline=False)
        robot.run([5, 10], start=0)
        self.assertFalse(robot.state.get("accounting_incomplete"))
        self.assertNotIn("accounting_paused", robot.checks())
        stored = json.loads(json.dumps(robot.state))
        self.assertIs(stored["cycle_sequential_estimate"], True)
        self.assertIn(stored["last_floor_sequential_estimate"], (True, False))


if __name__ == "__main__":
    unittest.main()
