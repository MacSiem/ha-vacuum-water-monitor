"""5.17.0: a per-task area counter that still shows the previous task's area
when the robot already reports cleaning, and whose first update of the new
task is a small nonzero value (30 m2 -> 5 m2 without a 0 in between), starts a
new task. 5.16.1 took that drop for a counter glitch: the first m2 of the run
were not charged and the tank was marked interrupted, so it could not teach
the calibration. A drop after the session has counted area stays a glitch.
"""
from __future__ import annotations

import unittest

from test_5161_sequential_estimate import T90


def first_run(robot):
    robot.step()
    robot.run([5, 10, 15, 20, 25, 30])
    robot.finish()
    return robot.state["used_ml"]


class StaleAreaCounterTests(unittest.TestCase):
    def _second_run(self, areas, reset_first=False):
        robot = T90(mode="vacuum_and_mop")
        before = first_run(robot)
        if reset_first:
            robot.step(area=0)
        robot.step(vacuum="cleaning")  # the counter still shows 30 m2
        for minute, area in enumerate(areas, 1):
            robot.step(area=area, minutes=minute)
        robot.finish()
        return robot, robot.state["used_ml"] - before

    def test_drop_from_the_previous_task_to_a_small_value_is_a_new_task(self):
        robot, used = self._second_run((5, 10, 15, 20, 25, 30))
        _reference, expected = self._second_run((5, 10, 15, 20, 25, 30), reset_first=True)
        self.assertEqual(used, expected)  # 30 m2 x 10 ml/m2 + one 200 ml wash
        self.assertEqual(used, 500)
        self.assertFalse(robot.state.get("accounting_incomplete"))
        self.assertNotIn("last_accounting_interruption", robot.state)

    def test_drop_after_area_was_counted_stays_an_interruption(self):
        robot, used = self._second_run((32, 36, 8, 12))
        self.assertTrue(robot.state.get("accounting_incomplete"))
        self.assertEqual(robot.state["last_accounting_interruption"]["reasons"], ["area_reset"])
        self.assertEqual(used, 300)  # 6 m2 before the drop + 4 m2 after it, and the wash

    def test_tank_with_such_runs_still_teaches(self):
        robot = T90(mode="vacuum_and_mop", state={"used_ml": 0, "initialized": True, "last_reset_ts": 1,
                                                 "cycle_full_confirmed": True})
        first_run(robot)
        for _ in range(7):
            robot.step(vacuum="cleaning")
            for minute, area in enumerate((5, 10, 15, 20, 25, 30), 1):
                robot.step(area=area, minutes=minute)
            robot.finish()
        self.assertEqual(robot.state["used_ml"], 4000)
        robot.state["user_empty_active"] = True
        robot.step()
        self.assertTrue(robot.state["calibration_history"][0]["accepted"])


if __name__ == "__main__":
    unittest.main()
