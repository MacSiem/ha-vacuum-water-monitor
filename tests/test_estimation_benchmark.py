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
    """Band coverage >= 85 % and error per tank number, both modes (5.17.0)."""

    SCENARIOS = (("seq", "continue"), ("sim", "-"))

    @classmethod
    def setUpClass(cls):
        cls.results = {f"{kind}/{counter}": _simulate_517(kind, counter) for kind, counter in cls.SCENARIOS}

    def test_band_covers_at_least_85_percent_of_tanks_at_every_tank_number(self):
        for name, table in self.results.items():
            for tank, row in table.items():
                self.assertGreaterEqual(row["coverage"], 85, (name, tank, row))

    def test_coverage_holds_for_other_seeds(self):
        for seed in (11, 23):
            for kind in ("seq", "sim"):
                table = _simulate_517(kind, seed=seed, robots=200)
                for tank, row in table.items():
                    self.assertGreaterEqual(row["coverage"], 85, (kind, seed, tank, row))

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
            self.assertLessEqual(table[1]["band_median"], estimation.BASIS_UNCERTAINTY_PERCENT["class_prior"], name)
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


# --- 5.17.0: robot and dock settings that change between and within tanks ---
#
# Truth per robot: its own non-linear water-level curve (the estimator assumes
# the linear level factor), unknown true effects of the mop route (deep/fast),
# of two passes, carpets the mop avoids, and mop washes by an area threshold
# (washes are observed events, so the wash frequency enters through them). The
# settings change between tanks (35 %) and between runs within a tank (15 %).
# The estimator charges each run at the scale of the setting combination active
# then (route, passes, wash threshold; the level stays a known factor shared by
# the combinations): its own tanks, or else the robot's pooled scale (5.17.0)
# or the uncalibrated prior (5.16.1 "reset"). The combination active at the
# empty moment learns from the tank, as the integration does.

SET_CLASSES = {"pad": (6.0, 150.0), "roller": (10.0, 200.0)}
SET_LEVELS = {"low": 0.7, "medium": 1.0, "high": 1.3}


def _settings_robot(rng, cls):
    rate, wash = SET_CLASSES[cls]
    return {"rate": rate * math.exp(rng.gauss(0, .3)), "wash": wash * math.exp(rng.gauss(0, .3)),
            "curve": rng.uniform(0.7, 1.4),
            "route": {"standard": 1.0, "deep": rng.uniform(1.25, 1.8), "fast": rng.uniform(0.6, 0.85)},
            "passes": {1: 1.0, 2: rng.uniform(1.4, 2.0)}, "carpet": rng.uniform(0, .25),
            "residual": min(.12, max(0, rng.gauss(.05, .03))),
            "settings": {"level": rng.choice(list(SET_LEVELS)), "route": "standard", "passes": 1,
                         "wash_area": rng.choice((10, 15, 20))}}


def _settings_change(rng, settings, p):
    settings = dict(settings)
    if rng.random() < p:
        settings["level"] = rng.choice(list(SET_LEVELS))
    if rng.random() < p:
        settings["route"] = rng.choice(("standard", "deep", "fast"))
    if rng.random() < p / 2:
        settings["passes"] = rng.choice((1, 2))
    if rng.random() < p / 2:
        settings["wash_area"] = rng.choice((10, 15, 20))
    return settings


def _settings_run(rng, robot, settings, cls):
    area = rng.uniform(15, 60)
    level = SET_LEVELS[settings["level"]]
    floor = (robot["rate"] * level ** robot["curve"] * robot["route"][settings["route"]]
             * robot["passes"][settings["passes"]] * (1 - robot["carpet"]) * area * math.exp(rng.gauss(0, .12)))
    washes = 1 + math.ceil(area / settings["wash_area"])
    truth = floor + sum(robot["wash"] * math.exp(rng.gauss(0, .15)) for _ in range(washes))
    seen = sum(1 for _ in range(washes) if rng.random() < .97)
    return truth, SET_CLASSES[cls][0] * level * area + SET_CLASSES[cls][1] * seen


def _simulate_settings(cls, variant, robots=300, tanks=10, seed=7, p_tank=.35, p_run=.15):
    rng = random.Random(seed)
    errors = [[] for _ in range(tanks)]
    covered = [[] for _ in range(tanks)]
    bands = [[] for _ in range(tanks)]
    for _ in range(robots):
        robot = _settings_robot(rng, cls)
        bank: dict = {}
        residuals: list[float] = []
        settings = robot["settings"]

        def factor(combo):
            if bank.get(combo):
                return math.exp(estimation.median(bank[combo]))
            if variant == "reset":
                return 1.0
            pooled = estimation.pooled_log_factor({"calibration_log_factors": v} for v in bank.values())
            return math.exp(pooled) if pooled is not None else 1.0

        for tank in range(tanks):
            settings = _settings_change(rng, settings, p_tank) if tank else settings
            target_true = CAP_517 * (1 - robot["residual"])
            used = predicted = 0.0
            current = settings
            while used < target_true:
                current = _settings_change(rng, current, p_run)
                truth, prior = _settings_run(rng, robot, current, cls)
                part = min(1.0, (target_true - used) / truth)
                used += truth * part
                predicted += part * prior * factor((current["route"], current["passes"], current["wash_area"]))
            combo = (current["route"], current["passes"], current["wash_area"])
            band = estimation.residual_band_percent(residuals, estimation.BASIS_UNCERTAINTY_PERCENT["class_prior"])
            if variant != "reset" and bank and not bank.get(combo):
                band = max(band, estimation.POOLED_COMBINATION_BAND_PERCENT)
            error = abs(predicted - used) / used * 100
            errors[tank].append(error)
            covered[tank].append(error <= band)
            bands[tank].append(band)
            applied = factor(combo)
            target = CAP_517 * (1 - RES_517)
            calibrated = bool(bank.get(combo))
            window, _f, accepted, _r, _p = estimation.update_calibration(
                bank.get(combo, []), applied * target / predicted, band_fraction=0.5, prior_log=math.log(applied))
            if accepted:
                bank[combo] = window
                if calibrated:
                    residuals = (residuals + [(predicted - target) / target * 100])[-estimation.RESIDUAL_WINDOW:]
    return {tank + 1: {"median": round(estimation.percentile(errors[tank], 0.5), 1),
                       "p90": round(estimation.percentile(errors[tank], 0.9), 1),
                       "coverage": round(100 * sum(covered[tank]) / len(covered[tank])),
                       "band_median": round(estimation.percentile(bands[tank], 0.5))} for tank in range(tanks)}


class SettingsBenchmark517Tests(unittest.TestCase):
    """Setting changes (level, route, passes, wash frequency) per robot class."""

    @classmethod
    def setUpClass(cls):
        cls.results = {(kind, variant): _simulate_settings(kind, variant)
                       for kind in SET_CLASSES for variant in ("pooled", "reset")}

    def test_band_covers_at_least_80_percent_at_every_tank_number(self):
        for seed in (7, 11, 23):
            for kind in SET_CLASSES:
                table = self.results[(kind, "pooled")] if seed == 7 else _simulate_settings(kind, "pooled", seed=seed, robots=200)
                for tank, row in table.items():
                    self.assertGreaterEqual(row["coverage"], 80, (kind, seed, tank, row))

    def test_pooled_scale_beats_the_reset_to_the_prior(self):
        for kind in SET_CLASSES:
            new, old = self.results[(kind, "pooled")], self.results[(kind, "reset")]
            for tank in range(2, 11):
                self.assertLessEqual(new[tank]["median"], old[tank]["median"], (kind, tank))
            for tank in range(3, 11):
                self.assertLess(new[tank]["p90"], old[tank]["p90"], (kind, tank))

    def test_error_per_tank_number(self):
        for kind in SET_CLASSES:
            table = self.results[(kind, "pooled")]
            for tank in range(3, 11):
                self.assertLessEqual(table[tank]["median"], 10, (kind, tank, table[tank]))
                # Unknown route/pass effects of a new combination keep the tail wide.
                self.assertLessEqual(table[tank]["p90"], 35, (kind, tank, table[tank]))

    def test_print_table(self):
        lines = []
        for (kind, variant), table in self.results.items():
            for tank in (1, 2, 3, 5, 10):
                row = table[tank]
                lines.append(f"settings {kind}/{variant} tank {tank}: median {row['median']}% p90 {row['p90']}% "
                             f"band {row['band_median']}% coverage {row['coverage']}%")
        print("\n" + "\n".join(lines))


# --- 5.17.0: the setting model (one effect per setting value) ---
#
# Same robots, truth and setting changes as above. The estimator charges each
# run at exp(base + effects of its setting values) (estimation.setting_log_factor;
# before the first tank the structural prior of the settings), keeps the tank's
# uncalibrated water per setting group and fits the model on every tank emptied
# after a full refill (estimation.setting_sample / fit_setting_model), exactly
# as tick.py does. Two catalogue situations: the mop route is the rate signal
# (the catalogue rate per route, Roborock mop_mode) or a separate route setting
# (Dreame cleaning_route), which only the structural prior and the data know.

SET_ROUTE_RATE = {"fast": 4 / 6, "standard": 1.0, "deep": 9 / 6}


def _factor_run(rng, robot, settings, cls, route_in_rate):
    area = rng.uniform(15, 60)
    level = SET_LEVELS[settings["level"]]
    floor = (robot["rate"] * level ** robot["curve"] * robot["route"][settings["route"]]
             * robot["passes"][settings["passes"]] * (1 - robot["carpet"]) * area * math.exp(rng.gauss(0, .12)))
    washes = 1 + math.ceil(area / settings["wash_area"])
    truth = floor + sum(robot["wash"] * math.exp(rng.gauss(0, .15)) for _ in range(washes))
    seen = sum(1 for _ in range(washes) if rng.random() < .97)
    rate = SET_CLASSES[cls][0] * (SET_ROUTE_RATE[settings["route"]] if route_in_rate else 1.0)
    return truth, rate * level * area + SET_CLASSES[cls][1] * seen


def _simulate_setting_model(cls, route_in_rate=True, robots=300, tanks=10, seed=7, p_tank=.35, p_run=.15):
    rng = random.Random(seed)
    errors = [[] for _ in range(tanks)]
    covered = [[] for _ in range(tanks)]
    bands = [[] for _ in range(tanks)]
    route_name = "mop_mode" if route_in_rate else "route"
    for _ in range(robots):
        robot = _settings_robot(rng, cls)
        samples: list = []
        model = None
        residuals: list[float] = []
        settings = robot["settings"]
        for tank in range(tanks):
            settings = _settings_change(rng, settings, p_tank) if tank else settings
            target_true = CAP_517 * (1 - robot["residual"])
            used = predicted = 0.0
            groups: dict = {}
            unseen = False
            current = settings
            while used < target_true:
                current = _settings_change(rng, current, p_run)
                truth, prior = _factor_run(rng, robot, current, cls, route_in_rate)
                features = estimation.setting_features({
                    "water_level": current["level"], route_name: current["route"], "passes": current["passes"],
                    "wash_area_threshold": current["wash_area"]})
                log_scale, seen = estimation.setting_log_factor(model, features)
                if log_scale is None:
                    log_scale = estimation.prior_log_factor(features)
                unseen |= model is not None and not seen
                part = min(1.0, (target_true - used) / truth)
                used += truth * part
                predicted += part * prior * math.exp(log_scale)
                key = "|".join(features)
                groups[key] = groups.get(key, 0.0) + part * prior
            band = estimation.residual_band_percent(residuals, estimation.BASIS_UNCERTAINTY_PERCENT["class_prior"])
            if unseen:
                band = max(band, estimation.POOLED_COMBINATION_BAND_PERCENT)
            error = abs(predicted - used) / used * 100
            errors[tank].append(error)
            covered[tank].append(error <= band)
            bands[tank].append(band)
            target = CAP_517 * (1 - RES_517)
            if model is not None:
                residuals = (residuals + [(predicted - target) / target * 100])[-estimation.RESIDUAL_WINDOW:]
            sample = estimation.setting_sample(target, {"groups": groups, "fixed": 0})
            if sample is not None:
                samples = (samples + [sample])[-estimation.SETTING_SAMPLE_WINDOW:]
            model = estimation.fit_setting_model(samples)
    return {tank + 1: {"median": round(estimation.percentile(errors[tank], 0.5), 1),
                       "p90": round(estimation.percentile(errors[tank], 0.9), 1),
                       "coverage": round(100 * sum(covered[tank]) / len(covered[tank])),
                       "band_median": round(estimation.percentile(bands[tank], 0.5))} for tank in range(tanks)}


class SettingModelBenchmark517Tests(unittest.TestCase):
    """The setting model against the 5.17 pooled combinations and 5.16.1."""

    SEEDS = (7, 11, 23)

    @classmethod
    def setUpClass(cls):
        cls.results = {}
        for seed in cls.SEEDS:
            robots = 300 if seed == 7 else 200
            for kind in SET_CLASSES:
                for route_in_rate in (True, False):
                    cls.results[(kind, route_in_rate, seed)] = _simulate_setting_model(
                        kind, route_in_rate, robots=robots, seed=seed)

    def test_p90_from_the_third_tank(self):
        for key, table in self.results.items():
            for tank in range(3, 11):
                self.assertLessEqual(table[tank]["p90"], 17, (key, tank, table[tank]))
                self.assertLessEqual(table[tank]["median"], 7, (key, tank, table[tank]))

    def test_band_covers_at_least_85_percent_at_every_tank_number(self):
        for key, table in self.results.items():
            for tank, row in table.items():
                self.assertGreaterEqual(row["coverage"], 85, (key, tank, row))

    def test_beats_the_pooled_combinations_and_the_reset(self):
        for kind in SET_CLASSES:
            pooled = _simulate_settings(kind, "pooled")
            reset = _simulate_settings(kind, "reset")
            model = self.results[(kind, False, 7)]  # same truth: the route is not in the rate
            for tank in range(3, 11):
                self.assertLess(model[tank]["p90"], pooled[tank]["p90"], (kind, tank))
                self.assertLess(model[tank]["p90"], reset[tank]["p90"], (kind, tank))

    def test_print_table(self):
        lines = []
        for (kind, route_in_rate, seed), table in self.results.items():
            for tank in (1, 3, 5, 10):
                row = table[tank]
                lines.append(f"setting model {kind} route {'in rate' if route_in_rate else 'setting'} seed {seed} "
                             f"tank {tank}: median {row['median']}% p90 {row['p90']}% band {row['band_median']}% "
                             f"coverage {row['coverage']}%")
        print("\n" + "\n".join(lines))


# --- Package G (5.19.0): real tick_device benchmark without user clicks ---

def _load_tick_runtime():
    import sys
    tests_dir = str(Path(__file__).resolve().parent)
    if tests_dir not in sys.path:
        sys.path.insert(0, tests_dir)
    import test_beta_runtime_path as rt
    return rt


def _run_real_tick_cycle_g(rt, dev, state, total_area, ts):
    """Run one complete cleaning tank through real tick_device (step <= 20 m2)."""
    t = ts
    state, _ = rt.tick.tick_device(
        rt.hass(vac="cleaning", status="cleaning", area=0, dock_err="ok"), dev, state, now_ts=t)
    step = min(20.0, rt.tick.DEFAULT_AREA_ANOMALY_CEILING_M2 * 0.8)
    done = 0.0
    while done < total_area - 1e-6:
        done = min(total_area, done + step)
        t += 60_000
        state, _ = rt.tick.tick_device(
            rt.hass(vac="cleaning", status="cleaning", area=done, dock_err="ok"), dev, state, now_ts=t)
    for _ in range(2):
        t += 60_000
        state, _ = rt.tick.tick_device(
            rt.hass(vac="docked", status="charging", area=done, dock_err="water_empty"), dev, state, now_ts=t)
    t += 120_000
    state, _ = rt.tick.tick_device(
        rt.hass(vac="docked", status="charging", area=done, dock_err="ok"), dev, state, now_ts=t)
    return state, t + 60_000


def _make_device_g(rt, basis):
    model_id = {"owner_device": "a97", "class_prior": "a144", "generic_prior": "unknown_g"}[basis]
    dev = rt.effective({}, rt.descriptor(model_id=model_id))
    dev["water_total_ml"] = CAP_517
    dev["tracked_capacity_ml"] = CAP_517
    dev["estimate_basis"] = basis
    return dev


def _fresh_state_g(rt):
    return {**rt.BASE, "used_ml": 0, "cycle_full_confirmed": False, "refill_full_unconfirmed": True,
            "last_reset_source": "dock_cleared", "cycle_assumed_full_after_empty": True}


def _simulate_package_g(regime, *, basis="class_prior", seeds=(7, 11, 23), robots=25, tanks=10):
    """Run every tank through real tick_device across 6 regimes, split over/under."""
    rt = _load_tick_runtime()
    est = rt.sc.estimation
    dev = _make_device_g(rt, basis)
    probe, _ = _run_real_tick_cycle_g(rt, dev, _fresh_state_g(rt), 300.0, 20_000_000)
    base_rate = probe["calibration_history"][0]["predicted_ml"] / 300.0
    sigma = {"owner_device": 0.15, "class_prior": 0.30, "generic_prior": 0.35}[basis]
    out = {g: {t: {"err": [], "cov": [], "learned": 0, "band": []} for t in (1, 3, 5, 10)}
           for g in ("all", "over", "under")}
    for seed in seeds:
        rng = random.Random(seed)
        for _ in range(robots):
            m = math.exp(rng.gauss(0, sigma))
            grp = "over" if m < 1.0 else "under"
            residual = min(0.12, max(0.0, rng.gauss(RES_517, 0.03)))
            state = _fresh_state_g(rt)
            ts = 20_000_000
            for tank in range(1, tanks + 1):
                ff = 1.0
                topup_extra = 0.0
                if regime == "partial_10" and rng.random() < 0.10:
                    ff = rng.uniform(0.50, 0.85)
                elif regime == "partial_30" and rng.random() < 0.30:
                    ff = rng.uniform(0.50, 0.85)
                elif regime == "topup_10" and rng.random() < 0.10:
                    topup_extra = rng.uniform(0.25, 0.70)
                elif regime == "topup_30" and rng.random() < 0.30:
                    topup_extra = rng.uniform(0.25, 0.70)
                elif regime == "const_70":
                    ff = min(0.80, max(0.60, rng.gauss(0.70, 0.03)))
                elif regime not in ("always_full", "partial_10", "partial_30", "topup_10", "topup_30", "const_70"):
                    raise ValueError(regime)
                true_drawn = max(200.0, CAP_517 * (ff + topup_extra) - CAP_517 * residual)
                area = (true_drawn / (base_rate * m)) * math.exp(rng.gauss(0, 0.08))
                band_before = est.estimate_band(state, basis)["percent"]
                learned_before = est.unconfirmed_factor(state) is not None
                prev_hist_len = len(state.get("calibration_history") or [])
                state, ts = _run_real_tick_cycle_g(rt, dev, state, area, ts)
                hist = state.get("calibration_history") or []
                if len(hist) <= prev_hist_len:
                    # Cycle fell below MIN_CALIBRATION_CYCLE_FRACTION (1200 ml);
                    # do not score a stale history record.
                    continue
                h = hist[0]
                err = abs(h.get("error_percent") or 0.0)
                if tank in (1, 3, 5, 10):
                    for g in ("all", grp):
                        out[g][tank]["err"].append(err)
                        out[g][tank]["cov"].append(err <= band_before)
                        out[g][tank]["learned"] += 1 if learned_before else 0
                        out[g][tank]["band"].append(band_before)
    table = {}
    for g, tanks_data in out.items():
        table[g] = {}
        for tank, d in tanks_data.items():
            n = len(d["err"])
            table[g][tank] = {
                "n": n,
                "median": round(est.percentile(d["err"], 0.5), 1),
                "p90": round(est.percentile(d["err"], 0.9), 1),
                "coverage": round(100 * sum(d["cov"]) / n, 1),
                "learned_pct": round(100 * d["learned"] / n, 1),
                "band_median": round(est.percentile(d["band"], 0.5), 1),
            }
    return table


def _simulate_package_g_multipliers(*, basis="class_prior", multipliers=(0.65, 0.75, 0.85, 0.92, 0.96, 1.0, 1.1, 1.2, 1.35, 1.5)):
    """Claude autonomy_e2e.py sweep through real tick_device (12 tanks, 5% noise)."""
    rt = _load_tick_runtime()
    est = rt.sc.estimation
    dev = _make_device_g(rt, basis)
    probe, _ = _run_real_tick_cycle_g(rt, dev, _fresh_state_g(rt), 300.0, 20_000_000)
    base_rate = probe["calibration_history"][0]["predicted_ml"] / 300.0
    rows = {}
    for m in multipliers:
        rng = random.Random(int(m * 100))
        state = _fresh_state_g(rt)
        ts = 20_000_000
        errs = []
        learned_after_3 = False
        for tank in range(12):
            area = 3800.0 / (base_rate * m) * math.exp(rng.gauss(0, 0.05))
            state, ts = _run_real_tick_cycle_g(rt, dev, state, area, ts)
            errs.append(state["calibration_history"][0]["error_percent"])
            if tank == 2:
                learned_after_3 = est.unconfirmed_factor(state) is not None
        late = sorted(abs(e) for e in errs[5:])
        rows[m] = {
            "err_1": round(errs[0], 1),
            "err_10": round(errs[9], 1),
            "median_6_12": round(late[len(late) // 2], 1),
            "samples": (state.get("unconfirmed_calibration") or {}).get("samples", 0),
            "learned_after_3": learned_after_3,
        }
    return rows


def _simulate_package_g_unknown_capacity(*, seeds=(7, 11, 23), robots=200, tanks=10):
    """Dimensionless percentage-only mode (G3) with unknown true tank sizes."""
    out = {t: {"err": [], "cov": [], "active": 0} for t in (1, 3, 5, 10)}
    for seed in seeds:
        rng = random.Random(seed)
        for _ in range(robots):
            cap = rng.uniform(300.0, 5000.0)
            robot = {"rate": 6.0 * math.exp(rng.gauss(0, 0.30)),
                     "wash": 150.0 * math.exp(rng.gauss(0, 0.30)),
                     "level": rng.choice(list(LEVELS_SIM)),
                     "residual": min(0.12, max(0.0, rng.gauss(RES_517, 0.03)))}
            state = {"cycle_assumed_full_after_empty": True, "cycle_full_confirmed": False,
                     "last_reset_source": "dock_cleared"}
            for tank in range(1, tanks + 1):
                target_true = max(100.0, cap * (1 - robot["residual"]))
                drawn = raw = 0.0
                while drawn < target_true:
                    area = rng.uniform(10, 40)
                    washes = 1 + max(0, math.ceil(area / 18) - 1) + 1
                    wet = robot["rate"] * (LEVELS_SIM[robot["level"]] ** 1.1) * area * math.exp(rng.gauss(0, 0.12))
                    wash = sum(robot["wash"] * math.exp(rng.gauss(0, 0.15)) for _ in range(washes))
                    seen = sum(1 for _ in range(washes) if rng.random() < 0.97) + (1 if rng.random() < 0.03 else 0)
                    reported = area * (1 + rng.gauss(0, 0.05))
                    truth = wet + wash
                    part = min(1.0, (target_true - drawn) / truth)
                    drawn += truth * part
                    raw += part * (6.0 * LEVELS_SIM[robot["level"]] * reported + 150.0 * seen)
                target_units = estimation.relative_empty_target(state)
                if target_units is not None and tank in out:
                    band = estimation.relative_empty_band_percent(state, assumed_full=True)
                    err = abs(target_units - raw) / raw * 100.0
                    out[tank]["err"].append(err)
                    out[tank]["cov"].append(err <= band)
                    out[tank]["active"] += 1
                rec, _, _ = estimation.update_relative_empty_calibration(
                    state.get("relative_empty_calibration"), raw, ts=tank)
                state["relative_empty_calibration"] = rec
    return {
        t: ({"active": d["active"],
             "median": round(estimation.percentile(d["err"], 0.5), 1),
             "p90": round(estimation.percentile(d["err"], 0.9), 1),
             "coverage": round(100 * sum(d["cov"]) / len(d["cov"]), 1)}
            if d["err"] else {"active": 0})
        for t, d in out.items()
    }


class PackageGBenchmarkTests(unittest.TestCase):
    REGIMES = ("always_full", "partial_10", "partial_30", "topup_10", "topup_30", "const_70")

    def test_multiplier_sweep_through_real_tick_device(self):
        rows = _simulate_package_g_multipliers(basis="class_prior")
        for m, row in rows.items():
            with self.subTest(m=m):
                self.assertTrue(row["learned_after_3"], (m, row))
                self.assertGreaterEqual(row["samples"], 6, (m, row))
                self.assertLessEqual(row["median_6_12"], 8.5, (m, row))

    def test_far_off_multiplier_sweep_through_real_tick_device(self):
        rt = _load_tick_runtime()
        est = rt.sc.estimation
        dev = _make_device_g(rt, "class_prior")
        probe, _ = _run_real_tick_cycle_g(rt, dev, _fresh_state_g(rt), 300.0, 20_000_000)
        base_rate = probe["calibration_history"][0]["predicted_ml"] / 300.0
        for m in (0.35, 0.45, 0.5, 0.55, 1.9, 2.1, 2.5):
            with self.subTest(m=m):
                rng = random.Random(int(m * 100))
                state = _fresh_state_g(rt)
                ts = 20_000_000
                errs = []
                learned_at = None
                for tank in range(1, 15):
                    area = 3800.0 / (base_rate * m) * math.exp(rng.gauss(0, 0.05))
                    state, ts = _run_real_tick_cycle_g(rt, dev, state, area, ts)
                    errs.append(state["calibration_history"][0]["error_percent"])
                    if learned_at is None and est.unconfirmed_factor(state) is not None:
                        learned_at = tank
                self.assertIsNotNone(learned_at, (m, errs))
                self.assertLessEqual(learned_at, 6, (m, learned_at, errs))
                late = sorted(abs(e) for e in errs[7:])
                self.assertLessEqual(late[len(late) // 2], 8.5, (m, learned_at, errs))

    def test_real_tick_device_regimes_over_and_under_split(self):
        for regime in self.REGIMES:
            res = _simulate_package_g(regime, basis="class_prior", seeds=(7, 11, 23), robots=25)
            for grp in ("all", "over", "under"):
                for tank in (1, 3, 5, 10):
                    row = res[grp][tank]
                    # Secret mid-cycle top-ups (+25..70% water) on overestimated robots
                    # can exceed the band cap (75% cold before learning; 55% = 40%
                    # residual cap + 15% assumed-full after learning). Report exact
                    # coverage honestly without tuning thresholds to seeds.
                    if regime == "topup_30" and grp == "over":
                        floor = 65.0 if tank in (1, 3) else 75.0
                    elif regime == "topup_10" and grp == "over" and tank in (1, 3):
                        floor = 80.0
                    else:
                        floor = 85.0
                    with self.subTest(regime=regime, grp=grp, tank=tank, floor=floor):
                        self.assertGreaterEqual(row["coverage"], floor, (regime, grp, tank, row))
            # Tank 10 median improves strongly compared to Tank 1 across every regime.
            self.assertLess(res["all"][10]["median"], res["all"][1]["median"], (regime, res["all"]))
            self.assertGreaterEqual(res["all"][10]["learned_pct"], 70.0, (regime, res["all"][10]))

    def test_unknown_capacity_relative_empty_meets_85_percent_coverage(self):
        res = _simulate_package_g_unknown_capacity()
        for tank in (5, 10):
            self.assertGreater(res[tank]["active"], 400, res[tank])
            self.assertGreaterEqual(res[tank]["coverage"], 85.0, res[tank])
            self.assertLessEqual(res[tank]["median"], 10.0, res[tank])


if __name__ == "__main__":
    unittest.main()
