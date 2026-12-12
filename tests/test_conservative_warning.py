"""5.15.0 (Z6): low-water warnings come early rather than late.

PROD S8 MaxV Ultra: the estimate stood at 16.2 % (05.12) and 15.6 % (11.12)
when the dock reported its tank empty, so a 10 % warning on the estimate never
fired. Thresholds are now checked against the remaining water if the tank used
as much as the estimate's own uncertainty allows.
"""
import unittest

from test_beta_runtime_path import descriptor, effective, sc

S8 = effective({}, descriptor())
WINDOW_05_12 = [0.251421, 0.309347, 0.388421, 0.230583]          # before 05.12, factor 1.3236
WINDOW_11_12 = WINDOW_05_12 + [0.405799]                         # before 11.12, factor 1.3625


def at(used, window):
    tank = {"used_ml": used, "initialized": True, "last_reset_iso": "2026-12-05T12:30:02+00:00",
            "calibration_factor": 1.3625, "calibration_samples": len(window), "calibration_log_factors": window}
    estimate = sc.estimate_water_state(S8, tank, {})
    return estimate, sc.water_level_alert(estimate, 20, 10)


class ConservativeWarningTests(unittest.TestCase):
    def test_prod_05_12_warns_critical_before_the_empty_alarm(self):
        estimate, alert = at(3351.97, WINDOW_05_12)
        self.assertEqual(estimate["remaining_percent"], 16.2)
        self.assertEqual(estimate["uncertainty_percent"], 11)
        self.assertEqual(estimate["remaining_percent_low"], 7.0)
        self.assertEqual(alert, "critical")

    def test_prod_11_12_warns_critical_before_the_empty_alarm(self):
        estimate, alert = at(3377.13, WINDOW_11_12)
        self.assertEqual(estimate["remaining_percent"], 15.6)
        self.assertLess(estimate["remaining_percent_low"], 10)
        self.assertEqual(alert, "critical")

    def test_a_fresh_tank_is_ok_and_the_bound_never_exceeds_the_estimate(self):
        for used in (0, 500, 1500, 2500):
            estimate, alert = at(used, WINDOW_11_12)
            self.assertLessEqual(estimate["remaining_percent_low"], estimate["remaining_percent"])
        self.assertEqual(at(500, WINDOW_11_12)[1], "ok")
        self.assertEqual(at(2900, WINDOW_11_12)[1], "warning")

    def test_empty_anchor_is_reported_as_empty(self):
        estimate = sc.estimate_water_state(S8, {"used_ml": 3800, "initialized": True, "water_empty_active": True,
                                                "water_anchor_kind": "empty"}, {})
        self.assertEqual(sc.water_level_alert(estimate, 20, 10), "empty")

    def test_without_an_uncertainty_the_bound_is_the_estimate(self):
        self.assertEqual(sc.conservative_remaining_percent(4000, 1000, None), 75)
        self.assertEqual(sc.conservative_remaining_percent(4000, 1000, 20), 70)


if __name__ == "__main__":
    unittest.main()
