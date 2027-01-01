"""Dreame shortcut runs use the shortcut's stored settings, not the selected ones.

Replays two runs recorded on a V50 Ultra Complete with dreame_vacuum v2.0.5: a
vacuum-only shortcut (30 December 2026) and a shortcut that vacuums everything
and then mops everything (28 December 2026). Rooms are shortened.
"""
import importlib
import unittest

from test_beta_runtime_path import _S, discovery, effective, tick
from test_dreame_v50_task_lock import LOCK_ORDER, MOP_CONTROLS, V50, VALUES

shortcut = importlib.import_module(tick.__package__ + ".dreame_shortcut")


def room(mode, wetness=12, **more):
    return {"cleaning_mode": mode, "wetness_level": wetness, "water_volume": 2, "cleaning_route": 2,
            "mop_temperature": 0, "task_type": 1, **more}


VACUUM = [[room(0), room(0, 16)]]
VACUUM_THEN_MOP = [[room(0), room(0, 16)], [room(1), room(1)]]
EPOCH = tick._DREAME_PROCESS_EPOCH


class Shortcut(V50):
    """Adds the vacuum attributes; controls lock in the recorded order."""

    def attributes(self, tasks, running, started, dt=50, **changes):
        self.values["vacuum.saubi"] = _S(self.values["vacuum.saubi"].state, {"started": started, "shortcuts": {
            "32": {"id": 32, "running": False, "tasks": VACUUM},
            "33": {"id": 33, "running": running, "tasks": tasks}}})
        return self.tick(dt, **changes)

    def at_dock(self, tasks):
        self.attributes(tasks, False, False)
        self.refilled()
        for _ in range(3):
            self.tick(60_000)
        return self

    def begin(self, tasks):
        # The attributes come first, then the counter and controls, then the state.
        self.attributes(tasks, True, True, 60_000)
        self.tick(20, sensor__saubi_cleaned_area="0").lock(entities=LOCK_ORDER[:3])
        self.status("shortcut", "cleaning", 1_700)
        return self.lock(entities=LOCK_ORDER[3:])

    def clean(self, *areas):
        for area in areas:
            self.tick(60_000, sensor__saubi_cleaned_area=area)
        return self

    def end_stage(self, tasks, running=True):
        self.status("returning", "returning", 30_000)
        self.attributes(tasks, running, False, 30_000)
        self.unlock()
        return self.status("waiting_for_task", "docked", 2_000)


class ShortcutRuns(unittest.TestCase):
    def assertCounting(self, robot):
        self.assertFalse(robot.state.get("accounting_incomplete", False), robot.reasons)
        self.assertTrue(robot.known, robot.reasons)

    def test_vacuum_only_shortcut_uses_no_floor_water(self):
        # The selected mode is "mopping after sweeping"; the shortcut only vacuums.
        robot = Shortcut().at_dock(VACUUM).begin(VACUUM)
        self.assertCounting(robot)
        robot.clean("5", "20", "35")
        self.assertCounting(robot)
        self.assertEqual(robot.state["last_consumption_context"]["settings"]["cleaning_mode"], "sweeping")
        robot.end_stage(VACUUM, running=False)
        for _ in range(12):
            robot.tick(60_000)
        self.assertCounting(robot)
        self.assertEqual(robot.state["used_ml"], 0)

    def test_vacuum_then_mop_shortcut_charges_only_the_mop_stage(self):
        robot = Shortcut().at_dock(VACUUM_THEN_MOP).begin(VACUUM_THEN_MOP).clean("1", "2", "3")
        self.assertCounting(robot)
        self.assertEqual(robot.state["used_ml"], 0)
        robot.end_stage(VACUUM_THEN_MOP).status("auto_emptying", dt=3_000)
        self.assertCounting(robot)
        robot.begin(VACUUM_THEN_MOP)
        robot.status("washing", dt=15_000, sensor__saubi_self_wash_base_status="washing")
        robot.status("clean_add_water", dt=8_000, sensor__saubi_self_wash_base_status="clean_add_water")
        robot.status("washing", dt=30_000, sensor__saubi_self_wash_base_status="washing")
        robot.status("shortcut", dt=110_000, sensor__saubi_self_wash_base_status="idle")
        self.assertCounting(robot)
        before = robot.state["used_ml"]
        robot.clean("1", "2", "3")
        self.assertCounting(robot)
        # 3 m² at the synthetic 10 ml/m² x 1.2 (5.17.0 intensive route prior on labeled_estimate).
        self.assertEqual(robot.state["used_ml"] - before, 36.0)
        context = robot.state["last_consumption_context"]
        self.assertEqual(context["settings"]["cleaning_mode"], "mopping")
        observed = {k: v["value"] for k, v in context["observed_settings"].items()}
        self.assertEqual((observed["cleaning_route"], observed["wetness_level"], observed["mop_temperature"]),
                         ("intensive", "12", "normal"))
        after = robot.state["used_ml"]
        robot.end_stage(VACUUM_THEN_MOP, running=False)
        self.assertCounting(robot)
        self.assertEqual(robot.state["used_ml"], after)
        self.assertEqual(robot.state["last_consumption_context"]["settings"]["cleaning_mode"],
                         "mopping_after_sweeping")
        self.assertNotIn("dreame_lock_failed_reset", robot.state)

    def test_controls_that_unlock_after_the_shortcut_flag(self):
        robot = Shortcut().at_dock(VACUUM).begin(VACUUM).clean("5", "20", "30", "35", "36")
        robot.status("returning", "returning", 30_000)
        robot.attributes(VACUUM, False, False, 2_000)
        self.assertCounting(robot)
        robot.unlock().status("waiting_for_task", "docked", 2_000)
        self.assertCounting(robot)

    def test_unproven_settings_still_pause(self):
        mixed = [[room(0), room(1)]]
        customized = [[{"order": 1, "task_type": 3}]]
        for tasks in (mixed, customized, [], [[]], [[room(9)]], [[room(1, None)]]):
            with self.subTest(tasks=tasks):
                robot = Shortcut().at_dock(tasks).begin(tasks).clean("2")
                self.assertTrue(robot.state["accounting_incomplete"])

    def test_restart_in_a_later_stage_does_not_guess(self):
        for tasks, lost in ((VACUUM_THEN_MOP, True), (VACUUM, False)):
            with self.subTest(stages=len(tasks)):
                robot = Shortcut().at_dock(tasks).begin(tasks).clean("1")
                try:
                    tick._DREAME_PROCESS_EPOCH = "restarted"
                    robot.tick(30_000)
                    self.assertEqual(robot.state["dreame_shortcut"]["stage"], None if lost else 0)
                finally:
                    tick._DREAME_PROCESS_EPOCH = EPOCH

    def test_explicit_state_wins_over_a_stale_flag(self):
        robot = Shortcut().at_dock(VACUUM).begin(VACUUM)
        robot.status("mopping", dt=10_000)
        self.assertEqual(robot.state["last_consumption_context"]["settings"]["cleaning_mode"],
                         "mopping_after_sweeping")


    def test_selected_vacuum_only_mode_hides_the_mop_controls(self):
        # Recorded between the stages: the selected mode is "sweeping", so wetness
        # and mop temperature stay unavailable after the other controls unlock.
        robot = Shortcut().at_dock(VACUUM_THEN_MOP).begin(VACUUM_THEN_MOP).clean("1", "2", "3")
        robot.status("returning", "returning", 30_000)
        robot.attributes(VACUUM_THEN_MOP, True, False, 30_000)
        for entity in LOCK_ORDER:
            if entity not in MOP_CONTROLS:
                robot.tick(50, **{entity.replace(".", "__"): "sweeping" if entity.endswith("cleaning_mode")
                                  else VALUES[entity][0]})
        robot.status("waiting_for_task", "docked", 2_000)
        self.assertCounting(robot)
        robot.begin(VACUUM_THEN_MOP).clean("1", "2")
        self.assertCounting(robot)
        # 2 m² at the synthetic 10 ml/m² x 1.2 (5.17.0 intensive route prior on labeled_estimate).
        self.assertEqual(robot.state["used_ml"], 24.0)


class MovaRegistry(unittest.TestCase):
    """The registry of a MOVA V50 Ultra Complete: per-room selects, maker "Dreametech"."""

    def describe(self, model="mova.vacuum.r2582h", manufacturer="Dreametech™"):
        entities = [dict(entity_id="vacuum.v50", platform="dreame_vacuum", device_id="d1", unique_id="AA_vacuum")]
        for key in ("cleaning_mode", "mop_pad_humidity"):
            entities += [dict(entity_id=f"select.v50_{prefix}{key}", platform="dreame_vacuum", device_id="d1",
                              translation_key=key, unique_id=f"AA_{prefix}{key}")
                         for prefix in ("", "room_1_", "room_2_")]
        states = {item["entity_id"]: {"state": "x", "attributes": {}} for item in entities}
        return effective({}, discovery.discover_descriptors(
            entities, [dict(id="d1", manufacturer=manufacturer, model=model)], states)[0])

    def test_robot_wide_controls_are_bound_next_to_room_controls(self):
        dev = self.describe()
        self.assertEqual(dev["cleaning_mode_entity"], "select.v50_cleaning_mode")
        self.assertEqual(dev["mop_intensity_entity"], "select.v50_mop_pad_humidity")

    def test_mova_model_is_resolved(self):
        dev = self.describe()
        self.assertEqual(dev["profile_key"], "mova_v50_ultra_complete")
        self.assertEqual((dev["tracked_capacity_ml"], dev["estimate_basis"]), (4000, "class_prior"))
        for model in ("mova.vacuum.r0000", "trouver.vacuum.r2582r", "r2582h"):
            self.assertNotEqual(self.describe(model).get("profile_key"), "mova_v50_ultra_complete")
        self.assertEqual(self.describe("dreame.vacuum.r2538z")["profile_key"], "dreame_x50_ultra")


class FollowStage(unittest.TestCase):
    def run_steps(self, steps, tasks=VACUUM_THEN_MOP):
        state, now = None, 0
        for item in steps:
            active, started, area = item[:3]
            now += item[3] if len(item) > 3 else 60_000
            state = shortcut.follow(state, ("33", tasks) if active else None, started=started, area=area,
                                    now_ts=now, max_gap_ms=180_000, epoch="e")
        return state["stage"]

    def test_stages(self):
        idle, first = (False, False, 59.0), [(True, True, 59.0), (True, True, 0.0), (True, True, 3.0)]
        ended = (True, False, 3.0)
        cases = {
            "first": ([idle, *first], 0),
            "between": ([idle, *first, ended], 0),
            "announced before the counter restarts": ([idle, *first, ended, (True, True, 3.0)], 0),
            "second": ([idle, *first, ended, (True, True, 3.0), (True, True, 0.0)], 1),
            "second at once": ([idle, *first, ended, (True, True, 0.0)], 1),
            "resumed after recharging": ([idle, *first, ended, (True, True, 3.0), (True, True, 4.0)], 0),
            "more runs than stages": ([idle, *first, ended, (True, True, 0.0), (True, True, 2.0),
                                       (True, False, 2.0), (True, True, 0.0)], None),
            "start not observed": (first, None),
            "observation gap": ([idle, *first, (True, True, 4.0, 600_000)], None),
            "stage without area": ([idle, (True, True, 0.0), (True, False, 0.0), (True, True, 0.0)], None),
            "no counter": ([idle, (True, True, None), (True, False, None)], None),
        }
        for name, (steps, stage) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.run_steps(steps), stage)

    def test_only_one_running_shortcut_is_accepted(self):
        one = {"running": True, "tasks": VACUUM}
        self.assertEqual(shortcut.running({"shortcuts": {"1": one, "2": {"running": False}}}), ("1", VACUUM))
        for attributes in (None, {}, {"shortcuts": None}, {"shortcuts": {"1": one, "2": one}},
                           {"shortcuts": {"1": {**one, "running": "true"}}}):
            self.assertIsNone(shortcut.running(attributes))

    def test_rooms_with_different_water_settings(self):
        value = shortcut.settings([[room(1, 12), room(1, 16, mop_temperature=1)]], 0)
        self.assertEqual(value["context_wetness_level_entity"], "12+16")
        self.assertEqual(value["context_mop_temperature_entity"], "normal+warm")
        self.assertNotIn("context_mop_pressure_entity", value)


if __name__ == "__main__":
    unittest.main()


def test_missing_started_and_small_area_drift_dont_prove_next_stage():
    idle, first = (False, False, 59.0), [(True, True, 59.0), (True, True, 0.0), (True, True, 3.0)]
    follow = FollowStage()
    assert follow.run_steps([idle, *first, (True, None, 3.0), (True, True, 0.0)]) is None
    assert follow.run_steps([idle, *first, (True, False, 3.0), (True, True, 2.9)]) is None


def test_invalid_shortcut_enum_is_unknown_not_coerced():
    for value in (1.5, float("nan"), float("inf")):
        assert shortcut.settings([[room(value)]], 0) is None


def test_model_brand_override_is_limited_to_dreametech_family():
    registry = MovaRegistry()
    assert registry.describe(manufacturer="Other").get("profile_key") != "mova_v50_ultra_complete"
    assert registry.describe(manufacturer="Roborock").get("profile_key") != "mova_v50_ultra_complete"
