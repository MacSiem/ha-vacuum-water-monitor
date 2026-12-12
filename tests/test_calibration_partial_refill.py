"""5.15.0: calibration after a full tank that was only inferred (lid + tank out).

PROD S8 MaxV Ultra, per-tank factors implied at the dock's empty alarm
(ln of factor x usable / predicted): 24.11 0.388, 27.11 0.231 (a tank that
used 8 % less than predicted, 2.4 days after a refill), 05.12 0.406, 11.12
0.427. The low 27.11 tank pulled the median down, and the estimate ran ~11 %
low at the next two empties. A tank that used less than predicted after an
inferred full start is as well explained by a top-up as by a too-high factor,
so one such tank waits for a second to confirm it.
"""
import math
import unittest

from test_refill_evidence import BASE, device, run, step

MINUTE = 60_000
WINDOW = [0.251421, 0.309347, 0.388421]  # factor 1.3625


def empty_at(used, *, source="lid_and_clean_tank_removed", window=WINDOW, extra=None):
    factor = round(math.exp(sorted(window)[len(window) // 2] if len(window) % 2 else
                            sum(sorted(window)[len(window) // 2 - 1:len(window) // 2 + 1]) / 2), 4)
    state = {**BASE, "used_ml": used, "cycle_full_confirmed": True, "cycle_full_confirmation_source": source,
             "calibration_factor": factor, "calibration_samples": len(window),
             "calibration_log_factors": list(window), **(extra or {})}
    return run(device(), state, [step(), step(clean="on", gap=30_000), step(clean="on", gap=30_000, dock_err="water_empty")])


def refill(state):
    return run(device(), state, [step(clean="on", dock_err="water_empty"),
                                 step(lid="on", clean="on", gap=30_000, dock_err="water_empty"),
                                 step(clean="on", gap=30_000, dock_err="water_empty"), step(gap=30_000), step(gap=3 * MINUTE)],
               ts=20_000_000)


class PartialRefillCensoringTests(unittest.TestCase):
    def test_lower_use_after_an_inferred_full_waits_for_confirmation(self):
        state = empty_at(4111.3)  # PROD 27.11: predicted above the usable 3800 ml
        sample = state["calibration_history"][0]
        self.assertFalse(sample["accepted"])
        self.assertEqual(sample["reason"], "calibration_sample_partial_refill_possible")
        self.assertEqual(state["calibration_factor"], 1.3625)
        self.assertEqual(state["calibration_log_factors"], WINDOW)
        self.assertAlmostEqual(state["calibration_partial_refill_log_factor"], math.log(1.3625 * 3800 / 4111.3), 5)

    def test_a_second_lower_tank_confirms_both(self):
        state = empty_at(4111.3)
        held = state["calibration_partial_refill_log_factor"]
        state = empty_at(4050.0, extra={"calibration_partial_refill_log_factor": held,
                                        "calibration_partial_refill_context": state.get("calibration_partial_refill_context")})
        self.assertTrue(state["calibration_history"][0]["accepted"])
        self.assertEqual(len(state["calibration_log_factors"]), 5)
        self.assertLess(state["calibration_factor"], 1.3625)
        self.assertIsNone(state["calibration_partial_refill_log_factor"])

    def test_higher_use_than_predicted_is_learned_at_once(self):
        state = empty_at(3351.97)  # PROD 05.12
        self.assertTrue(state["calibration_history"][0]["accepted"])
        self.assertGreater(state["calibration_factor"], 1.3625)

    def test_a_full_tank_the_user_confirmed_is_learned_both_ways(self):
        state = empty_at(4111.3, source="card")
        self.assertTrue(state["calibration_history"][0]["accepted"])
        self.assertLess(state["calibration_factor"], 1.3625)

    def test_a_higher_tank_drops_a_held_lower_one(self):
        state = empty_at(4111.3)
        state = empty_at(3351.97, extra={"calibration_partial_refill_log_factor": state["calibration_partial_refill_log_factor"],
                                         "calibration_partial_refill_context": state.get("calibration_partial_refill_context")})
        self.assertIsNone(state["calibration_partial_refill_log_factor"])
        self.assertEqual(len(state["calibration_log_factors"]), 4)

    def test_prod_sequence_converges_instead_of_swinging(self):
        """Prequential error at each PROD empty (implied factors from the store)."""
        from vwmruntimepkg import estimation
        implied = [0.388421, 0.230583, 0.405799, 0.426878]  # 24.11, 27.11, 05.12, 11.12
        inferred_full = True

        def replay(censor):
            window, held, errors = [0.251421, 0.309347], None, []
            for value in implied:
                factor = math.exp(estimation.median(window))
                errors.append(round((factor / math.exp(value) - 1) * 100, 1))  # predicted vs usable
                lower = value < math.log(factor)
                if censor and inferred_full and lower and len(window) >= 3 and (
                        held is None or abs(value - held) > estimation.CONFIRMATION_LOG_RATIO):
                    held = value
                    continue
                if censor and lower and held is not None:
                    window = (window + [held])[-estimation.CALIBRATION_WINDOW:]
                held = None
                window, *_ = estimation.update_calibration(window, math.exp(value), band_fraction=0.5)
            return errors, math.exp(estimation.median(window))

        before, _ = replay(False)
        after, factor = replay(True)
        self.assertEqual(before, [-10.2, 8.2, -11.8, -11.1])
        self.assertEqual(after, [-10.2, 8.2, -9.2, -7.5])
        # The next tank starts from 1.47, within 4 % of the last two tanks.
        self.assertAlmostEqual(factor, 1.4747, 3)


if __name__ == "__main__":
    unittest.main()
