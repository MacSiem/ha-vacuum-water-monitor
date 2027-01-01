"""Dreame V50 Ultra Complete: a docked robot or a normal run must not pause the count.

State sequences recorded with dreame_vacuum v2.0.5 on 29 and 30 December 2026
(entity names replaced, area values shortened). dreame_vacuum makes these
controls unavailable by design (PROPERTY_AVAILABILITY):

* ``self_clean_time`` unless the wash frequency is "by time", and
  ``self_clean_area`` when it is;
* customized cleaning, wetness level, mop temperature and mop pad humidity
  together with the route, CleanGenius and wash frequency while a task runs.
"""
import unittest

from test_issue32_task_start_sequence import IDLE, KEYS, Robot, U, _refill
from test_beta_runtime_path import _S, discovery, effective

VALUES = {
    **IDLE, "sensor.saubi_state": ("waiting_for_task", {}),
    "sensor.saubi_cleaned_area": ("0", {"unit_of_measurement": "m²"}),
    "select.saubi_cleaning_mode": ("mopping_after_sweeping", {}),
    "select.saubi_cleangenius": ("off", {}), "select.saubi_cleangenius_mode": (U, {}),
    "number.saubi_self_clean_time": (U, {"min": 10, "max": 50, "unit_of_measurement": "min"}),
    "number.saubi_wetness_level": ("12", {"min": 1, "max": 32}),
    "select.saubi_mop_temperature": ("normal", {}), "select.saubi_cleaning_route": ("intensive", {}),
}
TASK_KEYS = {**KEYS, "select.saubi_mop_temperature": "mop_temperature"}
# In the order in which they went away on 30 December 2026, 11:19.
LOCK_ORDER = ("switch.saubi_customized_cleaning", "number.saubi_wetness_level", "select.saubi_cleaning_mode",
              "select.saubi_mop_temperature", "select.saubi_mop_pad_humidity", "select.saubi_self_clean_frequency",
              "select.saubi_cleaning_route", "select.saubi_cleangenius")
MOP_CONTROLS = ("number.saubi_wetness_level", "select.saubi_mop_temperature", "select.saubi_mop_pad_humidity")


def v50_device():
    entities = [dict(entity_id="vacuum.saubi", platform="dreame_vacuum", device_id="d1", unique_id="saubi")]
    entities += [dict(entity_id=e, platform="dreame_vacuum", device_id="d1", translation_key=k,
                      unique_id="saubi_" + k) for e, k in TASK_KEYS.items()]
    states = {e: {"state": "on", "attributes": {}} for e in TASK_KEYS}
    dev = effective({}, discovery.discover_descriptors(
        entities, [dict(id="d1", manufacturer="Dreametech™", model="V50 Ultra Complete")], states)[0])
    dev["usage_ml_per_m2"] = {"default": 10}  # Synthetic; the test is about the count, not the rate.
    dev.update(tracked_reservoir="dock_clean", tracked_capacity_ml=4000)
    return dev


class V50(Robot):
    def __init__(self):
        super().__init__(v50_device())
        self.values = {e: _S(v, dict(a)) for e, (v, a) in VALUES.items()}

    def refilled(self):
        self.tick()
        _refill(self.state, self.now, "service", rebaseline=True)
        return self

    def status(self, status, vacuum=None, dt=5_000, **more):
        changes = {"sensor__saubi_state": status, **more}
        if vacuum:
            changes["vacuum__saubi"] = vacuum
        return self.tick(dt, **changes)

    def lock(self, dt=50, entities=LOCK_ORDER):
        for entity in entities:
            self.tick(dt, **{entity.replace(".", "__"): U})
        return self

    def unlock(self, dt=50):
        for entity in LOCK_ORDER:
            self.tick(dt, **{entity.replace(".", "__"): VALUES[entity][0]})
        return self


class V50TaskLock(unittest.TestCase):
    def assertCounting(self, robot):
        self.assertFalse(robot.state.get("accounting_incomplete", False), robot.reasons)
        self.assertTrue(robot.known, robot.reasons)

    def observed(self, robot):
        return {k: v["value"] for k, v in robot.state["last_consumption_context"]["observed_settings"].items()}

    def test_idle_at_the_station_keeps_the_count_after_a_refill(self):
        for status in ("waiting_for_task", "sanitizing", "charging", "drying", "auto_emptying"):
            with self.subTest(status=status):
                robot = V50().status(status).refilled()
                for _ in range(5):
                    robot.tick(60_000)
                self.assertCounting(robot)
                self.assertEqual(robot.state["used_ml"], 0)
                self.assertEqual(self.observed(robot)["wash_time_threshold"], "not_applicable")
                self.assertEqual(self.observed(robot)["wash_area_threshold"], "20")

    def test_only_the_threshold_of_another_frequency_type_is_not_applicable(self):
        cases = {
            "by_area": (U, "25", True), "by_time": ("20", U, True),
            "by_room": (U, U, False), "intelligent": (U, U, False), "something_new": (U, "25", True),
        }
        for frequency, (area, time, lost) in cases.items():
            with self.subTest(frequency=frequency):
                robot = V50()
                robot.values["select.saubi_self_clean_frequency"] = _S(frequency)
                robot.values["number.saubi_self_clean_area"] = _S(area)
                robot.values["number.saubi_self_clean_time"] = _S(time)
                robot.status("sanitizing").refilled()
                robot.tick(60_000)
                # On labeled_estimate, the selected type's own threshold (or an unknown type)
                # degrades the cycle with explicit diagnostic instead of pausing the balance.
                self.assertFalse(robot.state.get("accounting_incomplete", False))
                self.assertEqual(bool(robot.state.get("cycle_degraded_setting")), lost)
                if lost:
                    self.assertIn("observed_setting_unavailable", robot.state.get("cycle_degraded_reasons") or [])
                    self.assertFalse(robot.state.get("session_accounting_valid"))

    def test_missing_or_unknown_threshold_entity_is_still_lost(self):
        for value in ("unknown", None):
            with self.subTest(value=value):
                robot = V50()
                if value is None:
                    del robot.values["number.saubi_self_clean_time"]
                else:
                    robot.values["number.saubi_self_clean_time"] = _S(value)
                robot.status("sanitizing").refilled().tick(60_000)
                self.assertFalse(robot.state.get("accounting_incomplete", False))
                self.assertTrue(robot.state["cycle_degraded_setting"])
                self.assertIn("observed_setting_unavailable", robot.state["cycle_degraded_reasons"])
                self.assertFalse(robot.state["session_accounting_valid"])

    def test_recorded_vacuum_then_mop_run_is_counted(self):
        robot = V50().refilled().tick(60_000)
        robot.status("sweeping", "cleaning").lock()
        self.assertCounting(robot)
        for area in ("1", "3", "6"):
            robot.tick(60_000, sensor__saubi_cleaned_area=area)
        self.assertCounting(robot)
        self.assertEqual(robot.state["used_ml"], 0)  # Vacuuming only.
        self.assertEqual(self.observed(robot)["wetness_level"], "12")
        self.assertEqual(robot.state["last_consumption_context"]["settings"]["water_level"], "moist")
        # Back at the station between the phases: controls unlock and lock again.
        robot.status("returning", "returning")
        robot.status("waiting_for_task", "docked").unlock()
        robot.status("auto_emptying")
        robot.status("sweeping", "cleaning", 25_000).lock()
        robot.status("mopping", dt=2_000)
        robot.status("washing", dt=15_000, sensor__saubi_self_wash_base_status="washing")
        robot.status("clean_add_water", sensor__saubi_self_wash_base_status="clean_add_water")
        robot.status("washing", sensor__saubi_self_wash_base_status="washing")
        robot.status("mopping", dt=60_000, sensor__saubi_self_wash_base_status="idle")
        self.assertCounting(robot)
        before = robot.state["used_ml"]
        for area in ("7", "8", "10"):
            robot.tick(60_000, sensor__saubi_cleaned_area=area)
        self.assertCounting(robot)
        self.assertEqual(robot.state["used_ml"] - before, 40)  # 4 m² mopped at 10 ml/m².
        robot.status("returning", "returning", 30_000).unlock()
        robot.status("waiting_for_task", "docked")
        robot.tick(60_000)
        self.assertCounting(robot)
        self.assertNotIn("dreame_lock_failed_reset", robot.state)

    def test_task_announced_as_paused_and_paused_midway(self):
        robot = V50().status("charging").refilled()
        robot.tick(60_000)
        robot.status("idle", "idle", 30_000)
        robot.status("paused", "paused", 43_000).lock()
        robot.status("sweeping", "cleaning", 2_000)
        self.assertCounting(robot)
        robot.tick(60_000, sensor__saubi_cleaned_area="2")
        for status in ("heading_to_extra_cleaning", "extra_cleaning", "paused", "sweeping"):
            robot.status(status, "paused" if status == "paused" else "cleaning", 60_000)
            self.assertCounting(robot)

    def test_mop_control_lost_on_its_own_during_a_run_still_pauses(self):
        for entity in MOP_CONTROLS[:2]:
            with self.subTest(entity=entity):
                robot = V50().refilled().tick(60_000)
                robot.status("mopping", "cleaning")
                robot.lock(entities=(entity,))
                self.assertFalse(robot.state.get("accounting_incomplete", False))
                self.assertTrue(robot.state["cycle_degraded_setting"])
                self.assertIn("observed_setting_unavailable", robot.state["cycle_degraded_reasons"])
                self.assertFalse(robot.state["session_accounting_valid"])

    def test_changed_mop_control_after_the_run_is_detected(self):
        robot = V50().refilled().tick(60_000)
        robot.status("sweeping", "cleaning").lock()
        robot.status("returning", "returning")
        robot.tick(number__saubi_wetness_level="20")
        self.assertIn("dreame_lock_failed_reset", robot.state)

    def test_shortcut_does_not_borrow_the_selected_settings(self):
        # A shortcut runs its own stored settings, not the selected ones.
        robot = V50().refilled().tick(60_000)
        robot.status("shortcut", "cleaning").lock()
        self.assertTrue(robot.state["accounting_incomplete"])


if __name__ == "__main__":
    unittest.main()
