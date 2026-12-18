"""5.17.0: "I refill the clean tank only when it is empty, and always to full".

A Roborock dock reports its clean tank with a binary "box" signal that is on
both when the tank is out and when it ran empty. With the lid open the tank was
taken out, which before 5.17.0 was never read as empty: a tank refilled only
when empty taught nothing and its last ~15 % were never shown as used. With the
practice declared, the clean tank taken out after at least half was used is the
empty tank (a calibration sample, like "Tank empty") and the refill after it is
full; lifting it earlier is not a refill. Default off.
"""
from __future__ import annotations

import asyncio
import importlib
import unittest

from test_beta_runtime_path import SIGNALS, _Hass, _S, descriptor, effective, sc, tick
from test_sprint_storage import storage

refill = importlib.import_module("vwmruntimepkg.refill")

LID = "binary_sensor.lid"
BOX = "binary_sensor.robot_clean_box"
VAC = "vacuum.robot"


def device(practice=True, lid=True, boxes=True):
    signals = {**SIGNALS, **({BOX: "clean_box_empty"} if boxes else {})}
    choices = {**({"lid_entity": LID} if lid else {}), **({"refill_only_when_empty": True} if practice else {})}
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


class RefillOnlyWhenEmptyTests(unittest.TestCase):
    def test_setting_declares_the_full_level_too(self):
        dev = device()
        self.assertTrue(dev["refill_only_when_empty"])
        self.assertTrue(dev["full_refill_practice_confirmed"])
        self.assertFalse(device(practice=False)["refill_only_when_empty"])

    def test_tank_taken_out_after_most_use_is_the_empty_tank(self):
        robot = Robot(device(), used=3000)
        robot.at(60)
        robot.at(10, lid="on")
        robot.at(5, lid="on", box="on")
        robot.at(30, lid="on", box="on")
        self.assertFalse(robot.state.get("water_empty_active"))  # a dock poll pulse is not an empty tank
        robot.at(60, lid="on", box="on")
        self.assertTrue(robot.state["water_empty_active"])
        record = robot.state["calibration_history"][0]
        self.assertAlmostEqual(record["predicted_ml"], 3000, delta=1)
        self.assertEqual(robot.estimate()["remaining_ml"], 0)
        self.assertEqual(robot.estimate()["state_reason"], "water_empty")
        # A mop run while the tank is out or empty uses no clean water.
        used = robot.state["used_ml"]
        robot.at(60, lid="on", box="on", vac="cleaning", status="cleaning", area="0")
        robot.at(60, lid="on", box="on", vac="cleaning", status="cleaning", area="8")
        robot.at(60, lid="on", box="on", vac="docked", status="charging", area="8")
        self.assertEqual(robot.state["used_ml"], used)
        # Back in, lid closed: a full tank, shown at once (no "confirm full").
        for _ in range(30):  # out for half an hour, with the integration's one-minute heartbeat
            robot.at(60, lid="on", box="on")
        robot.at(60, lid="on", box="off")
        robot.at(10, lid="off", box="off")
        for _ in range(4):
            robot.at(60)
        self.assertEqual(robot.state["used_ml"], 0)
        self.assertFalse(robot.state.get("water_empty_active"))
        estimate = robot.estimate()
        self.assertEqual(estimate["remaining_percent"], 100)
        self.assertIsNone(estimate["state_reason"])

    def test_short_lift_of_a_mostly_full_tank_is_not_a_refill(self):
        robot = Robot(device(), used=900)
        robot.at(60)
        robot.at(10, lid="on")
        robot.at(5, lid="on", box="on")
        robot.at(30, lid="on", box="off")
        robot.at(10, lid="off", box="off")
        for _ in range(4):
            robot.at(60)
        self.assertEqual(robot.state["used_ml"], 900)
        self.assertFalse(robot.state.get("water_empty_active"))
        self.assertEqual(robot.state.get("last_reset_ts"), 1_000)
        self.assertTrue(robot.state.get("last_tank_handled_ts"))

    def test_without_the_setting_a_lift_stays_a_refill(self):
        robot = Robot(device(practice=False), used=900)
        robot.at(60)
        robot.at(10, lid="on")
        robot.at(5, lid="on", box="on")
        robot.at(30, lid="on", box="off")
        robot.at(10, lid="off", box="off")
        for _ in range(4):
            robot.at(60)
        self.assertEqual(robot.state["used_ml"], 0)
        self.assertNotIn("calibration_history", robot.state)

    def test_lid_only_dock_scores_the_empty_tank_then_refills(self):
        robot = Robot(device(boxes=False), used=3200)
        robot.at(60)
        robot.at(10, lid="on")
        robot.at(120, lid="off")
        self.assertTrue(robot.state.get("pending_practice_refill"))
        record = robot.state["calibration_history"][0]
        self.assertAlmostEqual(record["predicted_ml"], 3200, delta=1)
        robot.at(60)
        self.assertEqual(robot.state["used_ml"], 0)
        self.assertNotIn("pending_practice_refill", robot.state)
        self.assertEqual(robot.estimate()["remaining_percent"], 100)

    def test_refill_resets_the_handled_tank_state(self):
        state = {"used_ml": 10, "user_empty_active": True}
        refill.apply_refill(state, 5_000, "card", rebaseline=False)
        self.assertFalse(state["user_empty_active"])


class SustainedEmptyWithClosedLidTests(unittest.TestCase):
    """PROD S8 11.12: the dock's clean-water alarm stayed on for 23 h with the lid
    closed. A Zigbee blip of the lid sensor (unavailable -> off) 42 min earlier is
    no lid event; without any setting the tank is empty (5.14.4 had no such
    anchor and recorded a lid refill instead)."""

    def run_day(self, *, blip_states, practice=False):
        robot = Robot(device(practice=practice), used=3377)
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


class RefillPracticeStorageTests(unittest.TestCase):
    def test_setting_is_stored_and_kept(self):
        async def scenario():
            st = storage.VacuumWaterStorage(None)
            await st.async_set_refill_settings(VAC, auto_refill=None, button_entity=None, lid_entity=LID,
                                               refill_only_when_empty=True)
            kept = await st.async_set_refill_settings(VAC, auto_refill=True, button_entity=None, lid_entity=LID)
            with self.assertRaises(ValueError):
                await st.async_set_refill_settings(VAC, auto_refill=None, button_entity=None, lid_entity=None,
                                                   refill_only_when_empty="yes")
            return kept
        settings = asyncio.run(scenario())
        self.assertTrue(settings["refill_settings"][VAC]["refill_only_when_empty"])


if __name__ == "__main__":
    unittest.main()
