"""PROD 11.12.2026, Roborock S8 MaxV Ultra dock with a lid contact sensor.

15:27:50 the dock's clean-water box went "on" while the robot was charging,
with no dock error, and stayed on until the refill on 12.12 at 14:44 (lid open
14:43:08, closed 14:44:07, box off 14:44:38). 5.14.4/5.15.0 ignored the box,
showed 15.6 % for about 23 hours and recorded 3377 ml at the refill: the tank's
calibration sample was lost. On 05.12 the same box came with the dock error
water_empty and was taken as empty. A tank taken out for refilling (lid open)
must never be read as empty. The states are synthetic, in the PROD order.
"""
import unittest

from test_refill_evidence import BASE, device, run, step

S8_TANK = {**BASE, "used_ml": 3377.13, "cycle_full_confirmed": True,
           "cycle_full_confirmation_source": "lid_and_clean_tank_removed",
           "calibration_factor": 1.3625, "calibration_samples": 5,
           "calibration_log_factors": [0.251421, 0.309347, 0.388421, 0.230583, 0.405799]}
MINUTE = 60_000


class CleanBoxEmptyTests(unittest.TestCase):
    def empty_12_11(self, minutes=10):
        # Box on while charging; the lid last moved 41 minutes earlier.
        return run(device(), dict(S8_TANK), [step(), step(clean="on", gap=30_000)]
                   + [step(clean="on", gap=MINUTE) for _ in range(minutes)])

    def test_sustained_clean_box_with_lid_closed_is_an_empty_tank(self):
        state = self.empty_12_11()
        self.assertTrue(state["water_empty_active"])
        self.assertEqual(state["water_anchor_source"], "dock_clean_box")
        self.assertEqual(state["water_anchor_kind"], "empty")
        # Usable capacity: 4000 ml less the 5 % residual the pump cannot draw.
        self.assertEqual(state["used_ml"], 3800)
        sample = state["calibration_history"][0]
        self.assertEqual((sample["predicted_ml"], sample["target_ml"], sample["accepted"]), (3377.1, 3800, True))
        self.assertEqual(state["calibration_samples"], 6)

    def test_a_short_box_pulse_while_the_dock_draws_water_is_not_empty(self):
        wash = dict(status="washing_the_mop")
        state = run(device(), dict(S8_TANK), [step(**wash), step(clean="on", gap=30_000, **wash),
                                              step(clean="on", gap=MINUTE, **wash), step(gap=30_000, **wash)])
        self.assertFalse(state.get("water_empty_active"))
        self.assertNotIn("calibration_history", state)

    def test_refill_12_12_after_the_box_empty_records_the_full_usable_tank_once(self):
        state = self.empty_12_11()
        state = run(device(), state, [
            step(clean="on", gap=23 * 3_600_000),
            step(lid="on", clean="on", dirty="on", gap=MINUTE),
            step(lid="on", clean="on", gap=30_000),
            step(clean="on", gap=29_000),
            step(gap=31_000), step(gap=MINUTE), step(gap=3 * MINUTE)], ts=20_000_000)
        self.assertEqual(state["used_ml"], 0)
        self.assertEqual(len(state["refill_history"]), 1)
        record = state["refill_history"][0]
        self.assertEqual((record["source"], record["used_before_ml"], record["empty_acknowledged"]), ("lid", 3800, True))
        self.assertTrue(state["cycle_full_confirmed"])
        self.assertFalse(state.get("water_empty_active"))

    def test_tank_taken_out_for_refilling_is_never_empty(self):
        # Lid open, tank out at the tap for 40 minutes, back in, lid closed.
        state = run(device(), dict(S8_TANK), [
            step(), step(lid="on", gap=MINUTE), step(lid="on", clean="on", gap=20_000)]
            + [step(lid="on", clean="on", gap=MINUTE) for _ in range(5)]
            + [step(clean="on", gap=MINUTE) for _ in range(35)])
        self.assertFalse(state.get("water_empty_active"))
        self.assertNotIn("calibration_history", state)

    def test_dock_error_empty_05_12_is_still_taken_at_once(self):
        empty = dict(dock_err="water_empty")
        state = run(device(), {**S8_TANK, "used_ml": 3351.97, "calibration_factor": 1.3236, "calibration_samples": 4,
                               "calibration_log_factors": [0.251421, 0.309347, 0.388421, 0.230583]},
                    [step(), step(clean="on", gap=15_000), step(clean="on", gap=27_000, **empty)])
        self.assertTrue(state["water_empty_active"])
        self.assertEqual(state["water_anchor_source"], "dock_error")
        self.assertEqual(state["used_ml"], 3800)

    def test_without_a_lid_sensor_the_box_must_outlast_a_refill(self):
        dev = device(lid=False)
        state = run(dev, dict(S8_TANK), [step(), step(clean="on", gap=30_000)]
                    + [step(clean="on", gap=MINUTE) for _ in range(20)])
        self.assertFalse(state.get("water_empty_active"))
        state = run(dev, state, [step(clean="on", gap=MINUTE) for _ in range(12)], ts=12_000_000)
        self.assertTrue(state["water_empty_active"])

    def test_box_on_after_a_barely_used_refill_is_not_empty(self):
        state = run(device(), {**S8_TANK, "used_ml": 300}, [step(), step(clean="on", gap=30_000)]
                    + [step(clean="on", gap=MINUTE) for _ in range(40)])
        self.assertFalse(state.get("water_empty_active"))


if __name__ == "__main__":
    unittest.main()
