"""5.16.0 (audit J5): own rate x empty-tank correction, and the outlier boundary.

P1-3 (owner decision, variant b): an empty-tank correction still scales the user's
own rate; the card names both. P2-2: a factor of exactly 2.0 (a "tank empty" press
at half a tank) is an outlier and does not enter the calibration window.
"""
from __future__ import annotations

import math
import unittest

from test_beta_runtime_path import _Hass, _S, descriptor, effective, sc, tick

BASE = {"used_ml": 0, "initialized": True, "last_area": 45.5, "last_status": "charging",
        "last_tick_ts": 9_940_000, "last_reset_ts": 0, "cycle_full_confirmed": True}


def hass(status="charging", vac="docked", area="45.5", dock_err="ok"):
    return _Hass({"sensor.robot_status": _S(status),
                  "sensor.robot_area": _S(str(area), {"unit_of_measurement": "m²"}),
                  "select.robot_mop_mode": _S("standard"), "select.robot_mop_intensity": _S("medium"),
                  "sensor.robot_dock_error": _S(dock_err), "binary_sensor.robot_mop_attached": _S("on"),
                  "vacuum.robot": _S(vac, {"status": status})})


def run(device, state, steps, ts=10_000_000, step=60_000):
    for kwargs in steps:
        ts += step
        state, _ = tick.tick_device(hass(**kwargs), device, state, now_ts=ts)
    return state


def clean(areas):
    return [dict(status="cleaning", vac="cleaning", area=str(a)) for a in areas]


def empty_tank(device, state, predicted, ts):
    state = {**state, "used_ml": predicted, "water_empty_active": False, "last_dock_err": "ok",
             "initialized": True, "cycle_full_confirmed": True, "last_status": "charging", "last_area": 10.0,
             "last_reset_ts": ts - 5_000_000}
    return run(device, state, [dict(area="10", dock_err="water_empty"), dict(area="10", dock_err="ok")], ts=ts)


class UserRateCorrectionTests(unittest.TestCase):
    def test_empty_tank_correction_scales_the_own_rate(self):
        dev = effective({"custom_calibration": {"entity:vacuum.robot": {"usage_ml_per_m2": {"default": 8}}}},
                        descriptor("a97"))
        state = run(dev, dict(BASE), [dict(area="10")])
        state = empty_tank(dev, state, 3000, 50_000_000)
        self.assertEqual(state["calibration_samples"], 1)
        self.assertAlmostEqual(state["calibration_factor"], 4000 / 3000, places=3)
        state = run(dev, dict(state, used_ml=0, last_area=45.5, last_status="charging", last_tick_ts=99_940_000),
                    clean([0, 10]), ts=100_000_000)
        # 10 m2 x 8 ml/m2 x 1.333: the correction from a real empty tank stays (documented, shown on the card).
        self.assertAlmostEqual(state["used_ml"], 80 * state["calibration_factor"], places=1)
        self.assertEqual(state["last_accounting_evidence"], "device_calibrated")


class OutlierBoundaryTests(unittest.TestCase):
    def test_false_empty_at_half_tank_is_an_outlier(self):
        dev = effective({}, descriptor("a97"))
        state = dict(BASE, calibration_factor=1.0, calibration_samples=3, calibration_log_factors=[0.0, 0.0, 0.0])
        state = empty_tank(dev, state, 1900, 90_000_000)  # 3800 / 1900 = 2.0
        self.assertEqual(state["calibration_samples"], 3)
        self.assertEqual(state["calibration_factor"], 1.0)
        self.assertEqual(state["calibration_history"][0]["reason"], "calibration_sample_outlier")

    def test_just_inside_the_gate_still_counts(self):
        dev = effective({}, descriptor("a97"))
        state = dict(BASE, calibration_factor=1.0, calibration_samples=3, calibration_log_factors=[0.0, 0.0, 0.0])
        state = empty_tank(dev, state, 1950, 90_000_000)  # 3800 / 1950 = 1.95
        self.assertEqual(state["calibration_samples"], 4)
        self.assertNotEqual(state["calibration_history"][0]["reason"], "calibration_sample_outlier")
        self.assertLess(abs(math.log(3800 / 1950)), math.log(2.0))


if __name__ == "__main__":
    unittest.main()
