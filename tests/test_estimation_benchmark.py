"""Accuracy benchmark for labelled estimates and the empty-tank calibrator.

The truth generator deliberately has a different structure from the estimator:
pump flow in ml/min over mopping minutes, route speed, carpet lift, adaptive
flow noise, per-wash volume noise, base self-clean, an unusable residual in the
tank, occasional untracked top-ups and duplicated/missed wash statuses. The
estimator sees only what Home Assistant exposes (area by route and water level,
wash status count) plus the catalogue prior. The metric is prequential: the
predicted consumption at the empty-tank signal is scored before the calibrator
learns from that tank.

Assumptions are illustrative; thresholds guard against regressions in method
quality, they are not accuracy promises for a particular robot.
"""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path
import random
import unittest

PKG = Path(__file__).resolve().parents[1] / "custom_components/ha_vacuum_water_monitor"
_spec = importlib.util.spec_from_file_location("vwm_bench_estimation", PKG / "estimation.py")
estimation = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(estimation)

ROUTES = ("fast", "standard", "deep")
LEVELS = ("low", "medium", "high")
SPEED = {"fast": 1.1, "standard": 0.85, "deep": 0.6}
FLOW = {"pad": {"low": 3.0, "medium": 5.0, "high": 7.5},
        "roller": {"low": 6.0, "medium": 9.0, "high": 12.0}}
CAPACITY = 4000.0
# Production closes an estimated dock tank at capacity minus the default 5% residual.
ASSUMED_RESIDUAL = CAPACITY * estimation.DEFAULT_EMPTY_RESIDUAL_PERCENT / 100


def _percentile(values, q):
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(q * len(ordered)) - 1))
    return ordered[index]


def _simulate(kind, prior_system, calibrate=True, devices=120, tanks=7, seed=20260915, topup=0.02, basis="class_prior",
              contamination=0.0, gate=True):
    rng = random.Random(seed)
    prior = estimation.CLASS_PRIORS[prior_system]
    errors = [[] for _ in range(tanks)]
    for _ in range(devices):
        flow_mult = rng.gauss(1, 0.10)
        speed_mult = {r: rng.gauss(1, 0.05) for r in ROUTES}
        wash_ml = 150 * rng.gauss(0.9, 0.10)
        final_ml = 150 * rng.gauss(0.9, 0.10) if kind == "pad" else 200 * rng.gauss(1, 0.1)
        base_ml = rng.uniform(20, 60)
        residual = rng.uniform(120, 320)
        carpet = rng.uniform(0, 0.25)
        log_factors: list[float] = []
        pending = None
        for tank in range(tanks):
            weights = ([rng.random() + 0.2 for _ in ROUTES], [rng.random() + 0.2 for _ in LEVELS])
            level = CAPACITY
            drawn = 0.0
            predicted_raw = 0.0
            while True:
                route = rng.choices(ROUTES, weights[0])[0]
                water = rng.choices(LEVELS, weights[1])[0]
                area = rng.uniform(20, 60)
                minutes = area / (SPEED[route] * speed_mult[route])
                lift = min(0.5, carpet * rng.uniform(0.5, 1.5))
                floor = FLOW[kind][water] * flow_mult * rng.gauss(1, 0.08) * minutes * (1 - lift)
                if kind == "pad":
                    mids = int(minutes // 15)
                    washes = mids + 1
                    wash = sum(wash_ml * rng.gauss(1, 0.08) for _ in range(mids)) + final_ml * rng.gauss(1, 0.08)
                else:
                    washes = 1
                    wash = final_ml * rng.gauss(1, 0.08)
                truth = floor + wash + base_ml
                observed_washes = max(0, washes + (rng.random() < 0.05) - (rng.random() < 0.03))
                estimate = (area * prior["usage_ml_per_m2"][route] * prior["intensity_factor"][water]
                            + observed_washes * prior["wash_volume_ml"])
                available = level - residual
                if truth <= available:
                    level -= truth
                    drawn += truth
                    predicted_raw += estimate
                    if rng.random() < topup:
                        level = CAPACITY
                else:
                    fraction = max(available, 0) / truth
                    drawn += max(available, 0)
                    predicted_raw += estimate * fraction
                    break
            factor = math.exp(estimation.median(log_factors)) if log_factors else 1.0
            errors[tank].append(abs(predicted_raw * factor - drawn) / drawn)
            if calibrate:
                anchored = predicted_raw
                roll = rng.random()
                if roll < contamination / 2:
                    anchored *= rng.uniform(0.35, 0.7)   # tank lifted mid-cycle: dock reports empty early
                elif roll < contamination:
                    anchored *= rng.uniform(1.3, 1.9)    # unreported full top-up before the real empty
                observed = (CAPACITY - ASSUMED_RESIDUAL) / anchored
                log_factors, _factor, _accepted, _reason, pending = estimation.update_calibration(
                    log_factors, observed, band_fraction=estimation.band_fraction(basis) if gate else None,
                    pending=pending if gate else None)
    return [(_percentile(e, 0.5) * 100, _percentile(e, 0.9) * 100) for e in errors]


class EstimationBenchmarkTests(unittest.TestCase):
    def test_owner_prior_on_pad_robot_converges_after_three_tanks(self):
        result = _simulate("pad", "pad", basis="owner_device")
        for median, p90 in result[3:]:
            self.assertLessEqual(median, 5.0, result)
            self.assertLessEqual(p90, 12.0, result)

    def test_wrong_structure_prior_on_roller_robot_is_corrected(self):
        result = _simulate("roller", "pad")
        self.assertGreater(result[0][0], 20.0, result)
        for median, p90 in result[4:]:
            self.assertLessEqual(median, 8.0, result)
            self.assertLessEqual(p90, 20.0, result)

    def test_confirmation_gate_contains_misplaced_empty_anchors(self):
        """15% of tanks anchored at the wrong point (lifted tank, unreported top-up)."""
        for kind, prior, basis in (("pad", "pad", "owner_device"), ("roller", "roller", "class_prior")):
            gated = _simulate(kind, prior, basis=basis, contamination=0.15, devices=200)
            ungated = _simulate(kind, prior, basis=basis, contamination=0.15, devices=200, gate=False)
            for tank in (1, 2):
                self.assertLessEqual(gated[tank][1], 20.0, (kind, gated))
                self.assertLess(gated[tank][1], ungated[tank][1] * 0.6, (kind, gated, ungated))

    def test_calibration_beats_prior_only(self):
        calibrated = _simulate("pad", "rotating_pads")
        prior_only = _simulate("pad", "rotating_pads", calibrate=False)
        self.assertLess(calibrated[-1][0], prior_only[-1][0])
        self.assertLess(calibrated[-1][1], prior_only[-1][1])

    def test_single_abnormal_tank_does_not_move_a_learned_factor(self):
        window: list[float] = []
        for value in (1.30, 1.33, 1.31, 1.32):
            window, factor, accepted, _, _ = estimation.update_calibration(window, value)
            self.assertTrue(accepted)
        window, after, accepted, reason, _ = estimation.update_calibration(window, 3.5)
        self.assertFalse(accepted)
        self.assertEqual(reason, "calibration_sample_outlier")
        self.assertAlmostEqual(after, factor, places=6)


# --- 5.17.0: per-mode scale, detected vacuum/mop phase and the refill band ---
#
# Truth (different structure from the estimator): per-robot pump rate and wash
# volume (log-normal 30 %), a sub-linear water-level curve (the estimator
# assumes a linear one), per-run area noise, pre-wet + mid-run + final washes,
# missed/duplicated wash statuses, an unusable tank residual of 5 +- 3 %. In
# vacuum-then-mop runs the wash between the phases is seen in 95 % of runs and
# the area counter either keeps counting through the mop pass or restarts for
# it. The estimator sees area, washes and the level setting only. Each tank is
# scored at its real empty moment, before the calibrator learns from it.

CAP_517 = 4000.0
RES_517 = estimation.DEFAULT_EMPTY_RESIDUAL_PERCENT / 100
LEVELS_SIM = {"low": 0.7, "medium": 1.0, "high": 1.3}


def _robot_517(rng, kind):
    return {"kind": kind,
            "rate": (10.0 if kind == "seq" else 6.0) * math.exp(rng.gauss(0, 0.30)),
            "wash": (200.0 if kind == "seq" else 150.0) * math.exp(rng.gauss(0, 0.30)),
            "level": rng.choice([15, 20, 23, 30, 40]) if kind == "seq" else rng.choice(list(LEVELS_SIM)),
            "residual": min(0.12, max(0.0, rng.gauss(RES_517, 0.03)))}


def _level_truth(robot):
    return (robot["level"] / 23) ** 0.8 if robot["kind"] == "seq" else LEVELS_SIM[robot["level"]] ** 1.1


def _level_estimate(robot):
    return robot["level"] / 23 if robot["kind"] == "seq" else LEVELS_SIM[robot["level"]]


def _run_517(rng, robot, counter):
    area = rng.uniform(15, 60)
    washes = 1 + max(0, math.ceil(area / 18) - 1) + 1
    wet = robot["rate"] * _level_truth(robot) * area * math.exp(rng.gauss(0, 0.12))
    wash = sum(robot["wash"] * math.exp(rng.gauss(0, 0.15)) for _ in range(washes))
    seen = sum(1 for _ in range(washes) if rng.random() < 0.97) + (1 if rng.random() < 0.03 else 0)
    if robot["kind"] == "seq":
        vac, mop = area * (1 + rng.gauss(0, 0.05)), area * (1 + rng.gauss(0, 0.05))
        detected = rng.random() < 0.95
        reported = vac + mop if counter == "continue" else mop
        return {"truth": wet + wash, "wet": mop, "all": vac + mop, "share": mop / (vac + mop),
                "washes": seen, "detected": detected, "reported": reported}
    reported = area * (1 + rng.gauss(0, 0.05))
    return {"truth": wet + wash, "wet": reported, "all": reported, "share": 1.0,
            "washes": seen, "detected": True, "reported": reported}


def _simulate_517(kind, counter="continue", robots=300, tanks=10, seed=7):
    """Per tank number: errors (%) and band coverage of 5.17 and of 5.16.1."""
    rng = random.Random(seed)
    prior_rate, prior_wash = (10.0, 200.0) if kind == "seq" else (6.0, 150.0)
    out = {"new": [[] for _ in range(tanks)], "covered": [[] for _ in range(tanks)],
           "band": [[] for _ in range(tanks)], "old": [[] for _ in range(tanks)]}
    for _ in range(robots):
        robot = _robot_517(rng, kind)
        state: dict = {"sequential_wet_share": []}
        window: list[float] = []
        pending = None
        residuals: list[float] = []
        old_window: list[float] = []
        for tank in range(tanks):
            target_true = CAP_517 * (1 - robot["residual"])
            used = raw = undetected = old_raw = 0.0
            share = estimation.learned_wet_share(state)
            while used < target_true:
                run = _run_517(rng, robot, counter)
                part = min(1.0, (target_true - used) / run["truth"])
                used += run["truth"] * part
                level = prior_rate * _level_estimate(robot)
                if run["detected"]:
                    floor = level * run["wet"]
                    if kind == "seq":
                        estimation.add_wet_share(state, run["share"])
                else:
                    floor = level * run["all"] * (share if share is not None else 1.0)
                    undetected += part * floor
                raw += part * (floor + prior_wash * run["washes"])
                old_raw += part * (level * run["all"] + prior_wash * run["washes"])
            k = math.exp(estimation.median(window)) if window else 1.0
            predicted, undetected = raw * k, undetected * k
            band = estimation.residual_band_percent(residuals, estimation.BASIS_UNCERTAINTY_PERCENT["class_prior"])
            phase = estimation.phase_band_percent(undetected, predicted, share is not None)
            band = min(estimation.MAX_TOTAL_BAND_PERCENT, band + phase)
            error = (predicted - used) / used
            out["new"][tank].append(abs(error) * 100)
            out["covered"][tank].append(abs(error) * 100 <= band)
            out["band"][tank].append(band)
            # 5.16.1: every sequential m2 charged as mopped, such tanks never learned.
            old_k = math.exp(estimation.median(old_window)) if old_window else 1.0
            out["old"][tank].append(abs(old_raw * old_k - used) / used * 100)
            target = CAP_517 * (1 - RES_517)
            if kind != "seq":
                old_window, *_ = estimation.update_calibration(old_window, target / old_raw, band_fraction=0.5)
            if undetected > estimation.MAX_UNDETECTED_LEARNING_SHARE * predicted:
                continue
            calibrated = bool(window)
            window, _factor, accepted, _reason, pending = estimation.update_calibration(
                window, k * target / predicted, band_fraction=estimation.band_fraction("class_prior"),
                pending=pending, prior_log=math.log(k))
            if accepted and calibrated:
                residuals = (residuals + [(predicted - target) / target * 100])[-estimation.RESIDUAL_WINDOW:]
    table = {}
    for tank in range(tanks):
        table[tank + 1] = {
            "median": round(estimation.percentile(out["new"][tank], 0.5), 1),
            "p90": round(estimation.percentile(out["new"][tank], 0.9), 1),
            "coverage": round(100 * sum(out["covered"][tank]) / len(out["covered"][tank])),
            "band_median": round(estimation.percentile(out["band"][tank], 0.5)),
            "old_median": round(estimation.percentile(out["old"][tank], 0.5), 1),
            "old_p90": round(estimation.percentile(out["old"][tank], 0.9), 1)}
    return table


class ModeBenchmark517Tests(unittest.TestCase):
    """Band coverage >= 80 % and error per tank number, both modes (5.17.0)."""

    SCENARIOS = (("seq", "continue"), ("sim", "-"))

    @classmethod
    def setUpClass(cls):
        cls.results = {f"{kind}/{counter}": _simulate_517(kind, counter) for kind, counter in cls.SCENARIOS}

    def test_band_covers_at_least_80_percent_of_tanks_at_every_tank_number(self):
        for name, table in self.results.items():
            for tank, row in table.items():
                self.assertGreaterEqual(row["coverage"], 80, (name, tank, row))

    def test_coverage_holds_for_other_seeds(self):
        for seed in (11, 23):
            for kind in ("seq", "sim"):
                table = _simulate_517(kind, seed=seed, robots=200)
                for tank, row in table.items():
                    self.assertGreaterEqual(row["coverage"], 80, (kind, seed, tank, row))

    def test_median_and_p90_per_tank_number(self):
        for name, table in self.results.items():
            self.assertLessEqual(table[1]["median"], 25, (name, table[1]))
            self.assertLessEqual(table[1]["p90"], 45, (name, table[1]))
            self.assertLessEqual(table[2]["median"], 10, (name, table[2]))
            self.assertLessEqual(table[2]["p90"], 30, (name, table[2]))
            for tank in range(3, 11):
                self.assertLessEqual(table[tank]["median"], 7, (name, tank, table[tank]))
                self.assertLessEqual(table[tank]["p90"], 15, (name, tank, table[tank]))

    def test_band_narrows_with_refills_and_never_exceeds_the_cold_band(self):
        for name, table in self.results.items():
            self.assertLessEqual(table[1]["band_median"], estimation.COLD_BAND_PERCENT, name)
            self.assertLess(table[10]["band_median"], table[3]["band_median"], name)
            self.assertLessEqual(table[10]["band_median"], 20, name)

    def test_sequential_is_far_better_than_5161(self):
        for name in ("seq/continue",):
            for tank in range(3, 11):
                row = self.results[name][tank]
                self.assertLess(row["p90"], row["old_p90"] / 3, (name, tank, row))

    def test_print_table(self):
        lines = []
        for name, table in self.results.items():
            for tank in (1, 2, 3, 5, 10):
                row = table[tank]
                lines.append(f"{name} tank {tank}: median {row['median']}% p90 {row['p90']}% "
                             f"band {row['band_median']}% coverage {row['coverage']}% "
                             f"(5.16.1 median {row['old_median']}% p90 {row['old_p90']}%)")
        print("\n" + "\n".join(lines))


if __name__ == "__main__":
    unittest.main()
