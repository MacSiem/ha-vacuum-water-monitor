"""5.17.0: a Roborock dock's sustained clean-water alarm with the lid closed.

PROD S8 MaxV Ultra 11.12.2026: the alarm stayed on for 23 h with the lid closed
after its Zigbee lid sensor had dropped out and come back 42 min earlier. An
availability transition is never a lid event, so the tank is empty (0 L, no
draw, a calibration sample); lifting the tank with the lid open stays a refill
to full, top-ups included (the owner tops up a non-empty tank too).
"""
from __future__ import annotations

import unittest

from test_beta_runtime_path import SIGNALS, _Hass, _S, descriptor, effective, sc, tick


LID = "binary_sensor.lid"
BOX = "binary_sensor.robot_clean_box"
VAC = "vacuum.robot"


def device(lid=True, boxes=True):
    signals = {**SIGNALS, **({BOX: "clean_box_empty"} if boxes else {})}
    choices = {"lid_entity": LID} if lid else {}
    return effective({"refill_settings": {VAC: choices}}, descriptor(signals=signals))


def values(*, box="off", lid="off", vac="docked", status="charging", area="10", intensity="standard"):
    return _Hass({"sensor.robot_status": _S(status), "sensor.robot_area": _S(area, {"unit_of_measurement": "m²"}),
                  "select.robot_mop_mode": _S("standard"), "select.robot_mop_intensity": _S(intensity),
                  "sensor.robot_dock_error": _S("ok"), "binary_sensor.robot_mop_attached": _S("on"),
                  VAC: _S(vac, {"status": status}), BOX: _S(box), LID: _S(lid)})


class Robot:
    def __init__(self, dev, used):
        self.device = dev
        self.ts = 10_000_000
        self.state = {"used_ml": used, "initialized": True, "last_reset_ts": 1_000, "cycle_full_confirmed": True,
                      "last_area": 10.0, "last_status": "charging", "last_tick_ts": self.ts - 60_000}

    def at(self, seconds, **kwargs):
        self.ts += seconds * 1000
        self.state, _ = tick.tick_device(values(**kwargs), self.device, self.state, now_ts=self.ts)
        return self.state

    def estimate(self):
        return sc.estimate_water_state(self.device, self.state, {})


class SustainedEmptyWithClosedLidTests(unittest.TestCase):
    """PROD S8 11.12: the dock's clean-water alarm stayed on for 23 h with the lid
    closed. A Zigbee blip of the lid sensor (unavailable -> off) 42 min earlier is
    no lid event; without any setting the tank is empty (5.14.4 had no such
    anchor and recorded a lid refill instead)."""

    def run_day(self, *, blip_states):
        robot = Robot(device(), used=3377)
        robot.at(60)
        for value in blip_states:
            robot.at(20, lid=value)
        robot.at(42 * 60, lid="off")
        robot.at(1, box="on")
        for _ in range(10):
            robot.at(60, box="on")
        return robot

    def test_availability_blip_is_no_lid_event(self):
        for blip in (("unavailable", "off"), ("unknown", "off"), ("unavailable", "unknown", "off")):
            with self.subTest(blip=blip):
                robot = self.run_day(blip_states=blip)
                self.assertTrue(robot.state.get("water_empty_active"))
                self.assertEqual(robot.state.get("water_anchor_source"), "dock_clean_box")
                self.assertAlmostEqual(robot.state["calibration_history"][0]["predicted_ml"], 3377, delta=1)
                self.assertEqual(robot.estimate()["remaining_ml"], 0)

    def test_run_while_empty_draws_nothing_and_refill_is_full(self):
        robot = self.run_day(blip_states=("unavailable", "off"))
        used = robot.state["used_ml"]
        robot.at(60, box="on", vac="cleaning", status="cleaning", area="0")
        robot.at(60, box="on", vac="cleaning", status="cleaning", area="12")
        robot.at(60, box="on", vac="docked", status="charging", area="12")
        self.assertEqual(robot.state["used_ml"], used)
        robot.at(60, box="on", lid="on")
        robot.at(60, box="on", lid="off")
        robot.at(30, box="off", lid="off")
        for _ in range(3):
            robot.at(60)
        self.assertEqual(robot.state["used_ml"], 0)
        self.assertEqual(robot.estimate()["remaining_percent"], 100)
        self.assertEqual(len(robot.state["calibration_history"]), 1)

    def test_box_and_lid_outages_do_not_cycle_the_tank(self):
        robot = Robot(device(), used=900)
        robot.at(60)
        for box, lid in (("unavailable", "unavailable"), ("off", "off"), ("unknown", "unknown"), ("off", "off")):
            robot.at(30, box=box, lid=lid)
        for _ in range(3):
            robot.at(60)
        self.assertEqual(robot.state["used_ml"], 900)
        self.assertEqual(robot.state.get("last_reset_ts"), 1_000)
        self.assertFalse(robot.state.get("water_empty_active"))

    def test_lifted_tank_is_a_refill_to_full_even_when_little_was_used(self):
        robot = Robot(device(), used=900)
        robot.at(60)
        robot.at(10, lid="on")
        robot.at(5, lid="on", box="on")
        robot.at(30, lid="on", box="off")
        robot.at(10, lid="off", box="off")
        for _ in range(4):
            robot.at(60)
        self.assertEqual(robot.state["used_ml"], 0)
        self.assertNotIn("calibration_history", robot.state)


if __name__ == "__main__":
    unittest.main()
