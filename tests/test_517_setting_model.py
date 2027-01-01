"""5.17.0: one effect per setting value, learned across combinations.

The scale of a run is exp(base + the effects of its setting values); every tank
emptied after a full refill is one equation over its water by setting group.
Covered: a single setting, a combination never measured as such, settings that
always change together, a value no tank has measured (structural prior), water
the scale does not touch, settings changed in the middle of a tank, a restart
in the middle of a tank, vacuum-then-mop, vacuum only, a partial refill, a run
interrupted by a signal gap and settings the integration does not report.
"""
from __future__ import annotations

import json
import math
import unittest

import importlib

from test_5161_sequential_estimate import T90, _S, estimation, health, refill, tick

profiles = importlib.import_module("vwmruntimepkg.profiles")


def tank(target, *groups, fixed=0.0):
    """A stored tank: groups of (features, uncalibrated ml)."""
    return {"target": target, "fixed": fixed, "groups": [[list(f), raw] for f, raw in groups]}


def truth_tank(scales, *groups, fixed=0.0, base=1.0):
    """A tank whose real water is each group's ml x base x the product of its setting scales."""
    target = fixed + sum(raw * base * math.prod(scales.get(f, 1.0) for f in feats) for feats, raw in groups)
    return tank(target, *groups, fixed=fixed)


def predicted_scale(model, features):
    value, _seen = estimation.setting_log_factor(model, features)
    return math.exp(value)


class SettingModelTests(unittest.TestCase):
    def test_single_setting(self):
        scales = {"water_level=low": 0.8, "water_level=high": 1.3}
        samples = [truth_tank(scales, (["water_level=low"], 3000.0)), truth_tank(scales, (["water_level=high"], 3000.0)),
                   truth_tank(scales, (["water_level=low"], 3500.0)), truth_tank(scales, (["water_level=high"], 2800.0))]
        model = estimation.fit_setting_model(samples)
        self.assertEqual(model["samples"], 4)
        # Two tanks per value: the effects are shrunk a little towards the robot's scale.
        self.assertAlmostEqual(predicted_scale(model, ["water_level=low"]), 0.8, delta=0.06)
        self.assertAlmostEqual(predicted_scale(model, ["water_level=high"]), 1.3, delta=0.08)

    def test_unseen_combination_of_known_values_is_predicted(self):
        scales = {"route=deep": 1.5, "water_level=high": 1.25}
        base = ["route=standard", "water_level=low"]
        samples = [truth_tank(scales, (base, 3000.0)),
                   truth_tank(scales, (["route=deep", "water_level=low"], 3000.0)),
                   truth_tank(scales, (["route=standard", "water_level=high"], 3000.0)),
                   truth_tank(scales, (base, 3200.0)),
                   truth_tank(scales, (["route=deep", "water_level=low"], 2600.0)),
                   truth_tank(scales, (["route=standard", "water_level=high"], 2900.0))]
        model = estimation.fit_setting_model(samples)
        scale = predicted_scale(model, ["route=deep", "water_level=high"])
        # Never measured together: 1.5 x 1.25 = 1.875. The 5.16.1 combination
        # bank started such a combination at 1.0, the pooled scale at ~1.25.
        self.assertGreater(scale, 1.6)
        self.assertLess(scale, 1.95)
        _value, seen = estimation.setting_log_factor(model, ["route=deep", "water_level=high"])
        self.assertTrue(seen)

    def test_settings_that_always_change_together_stay_finite(self):
        scales = {"wash_mode=deep": 1.2, "wash_temperature=hot": 1.2}
        together = ["wash_mode=deep", "wash_temperature=hot"]
        samples = [truth_tank(scales, (together, 3000.0)), truth_tank(scales, (["wash_mode=std", "wash_temperature=cold"], 3000.0))] * 3
        model = estimation.fit_setting_model(samples)
        for value in model["effects"].values():
            self.assertTrue(math.isfinite(value))
        # Their joint effect is learned; the split between them is shrunk evenly.
        self.assertAlmostEqual(predicted_scale(model, together), 1.44, delta=0.08)
        self.assertAlmostEqual(model["effects"]["wash_mode=deep"], model["effects"]["wash_temperature=hot"], places=3)

    def test_mid_tank_change_is_two_groups_of_one_equation(self):
        scales = {"water_level=low": 0.7, "water_level=high": 1.4}
        samples = [truth_tank(scales, (["water_level=low"], 1500.0), (["water_level=high"], 1500.0)),
                   truth_tank(scales, (["water_level=low"], 2500.0), (["water_level=high"], 800.0)),
                   truth_tank(scales, (["water_level=low"], 600.0), (["water_level=high"], 2400.0))]
        model = estimation.fit_setting_model(samples)
        # Only the different mixes tell the values apart: right direction, and
        # every tank's total reproduced closely.
        self.assertLess(predicted_scale(model, ["water_level=low"]), 0.95)
        self.assertGreater(predicted_scale(model, ["water_level=high"]), 1.1)
        for sample in samples:
            predicted = sum(raw * predicted_scale(model, feats) for feats, raw in sample["groups"])
            uncalibrated = sum(raw for _, raw in sample["groups"])
            self.assertLess(abs(predicted / sample["target"] - 1), abs(uncalibrated / sample["target"] - 1))

    def test_unseen_value_starts_from_the_robot_and_its_structural_prior(self):
        samples = [truth_tank({}, (["passes=1"], 3000.0), base=1.2)] * 2
        model = estimation.fit_setting_model(samples)
        value, seen = estimation.setting_log_factor(model, ["passes=2"])
        self.assertFalse(seen)
        self.assertAlmostEqual(math.exp(value), 1.2 * (1 + estimation.PASSES_EXTRA_PER_PASS), delta=0.05)
        self.assertEqual(estimation.effect_prior("cleaning_cycles=3"), round(math.log(1.6), 6))
        self.assertEqual(estimation.effect_prior("clean_count=2.0"), round(math.log(1.3), 6))
        self.assertLess(estimation.effect_prior("cleaning_route=quick"), 0)
        self.assertGreater(estimation.effect_prior("route=deep"), 0)
        # The mop route as the rate signal is already in the rate.
        self.assertEqual(estimation.effect_prior("mop_mode=deep"), 0)
        self.assertEqual(estimation.effect_prior("water_level=high"), 0)
        self.assertEqual(estimation.prior_log_factor(["passes=2", "route=deep"]),
                         estimation.effect_prior("passes=2") + estimation.effect_prior("route=deep"))
        self.assertEqual(estimation.setting_log_factor(None, ["passes=2"]), (None, False))

    def test_water_the_scale_does_not_touch_is_fixed(self):
        samples = [truth_tank({}, (["water_level=medium"], 2000.0), fixed=1000.0, base=1.5)] * 2
        model = estimation.fit_setting_model(samples)
        self.assertAlmostEqual(predicted_scale(model, ["water_level=medium"]), 1.5, delta=0.03)

    def test_samples_are_checked(self):
        cycle = {"reset_ts": 1, "groups": {"water_level=low|passes=1": 3000.0}, "fixed": 0}
        sample = estimation.setting_sample(3800, cycle, 5)
        self.assertEqual(sample["groups"], [[["water_level=low", "passes=1"], 3000.0]])
        self.assertIsNone(estimation.setting_sample(3800, {**cycle, "void": True}))
        # A tank needing more than 4x or less than 0.25x is not this robot's water.
        self.assertIsNone(estimation.setting_sample(13000, cycle))
        self.assertIsNone(estimation.setting_sample(500, cycle))
        self.assertIsNone(estimation.setting_sample(3800, {"reset_ts": 1, "groups": {}, "fixed": 900}))
        self.assertIsNone(estimation.fit_setting_model([{"target": "x"}, None, {"target": 3000, "groups": "bad"}]))
        many = {"reset_ts": 1, "fixed": 0, "groups": {f"route=r{i}": 300.0 - i for i in range(15)}}
        capped = estimation.setting_sample(4000, many)
        self.assertEqual(len(capped["groups"]), estimation.MAX_SETTING_GROUPS)
        self.assertAlmostEqual(capped["fixed"], sum(300.0 - i for i in range(12, 15)))
        window = [truth_tank({}, (["a=1"], 3000.0), base=2.0)] * 4 + [truth_tank({}, (["a=1"], 3000.0))] * 16
        self.assertAlmostEqual(predicted_scale(estimation.fit_setting_model(window), ["a=1"]), 1.0, delta=0.02)

    def test_settings_the_integration_does_not_report_are_not_guessed(self):
        self.assertEqual(estimation.setting_features(
            {"water_level": None, "route": "unknown", "passes": "unavailable", "wash_mode": {"x": 1},
             "cleaning_mode": "Vacuum_And_Mop", "carpet": True}),
            ["carpet=on", "cleaning_mode=vacuum_and_mop"])
        settings = health.consumption_settings(T90().device)
        self.assertIn("passes", settings["unavailable"])


def vacuum_and_mop_tank(robot, areas=(5, 10, 15, 20)):
    robot.run(list(areas))
    robot.finish()
    return robot.state


def empty_now(robot):
    robot.state["user_empty_active"] = True
    return robot.step()


def flow(robot, value):
    return {f"number.{robot.name}_flow": _S(str(value), {"min": 0, "max": 50})}


class TickSettingModelTests(unittest.TestCase):
    def test_change_mid_tank_teaches_both_values_and_scales_the_next_tank(self):
        robot = T90(mode="vacuum_and_mop")
        robot.step()
        for _ in range(5):
            vacuum_and_mop_tank(robot)
        robot.step(raw=flow(robot, 40))
        for _ in range(4):
            vacuum_and_mop_tank(robot)
        groups = robot.state["cycle_setting_ml"]["groups"]
        self.assertEqual(set(groups), {"cleaning_mode=vacuum_and_mop|water_level=23",
                                       "cleaning_mode=vacuum_and_mop|water_level=40"})
        used = robot.state["used_ml"]
        empty_now(robot)
        sample = robot.state["setting_samples"][-1]
        self.assertEqual(len(sample["groups"]), 2)
        self.assertAlmostEqual(sum(raw for _, raw in sample["groups"]), used, delta=1)
        model = robot.state["setting_model"]
        self.assertGreater(model["base"], 0)  # the robot used more than its prior
        # The next tank is charged at the learned scale, with all values seen.
        refill.apply_refill(robot.state, robot.ts + 1000, "card", rebaseline=False)
        robot.step(vacuum="docked")
        before = robot.state["used_ml"]
        vacuum_and_mop_tank(robot, areas=(10,))
        expected = math.exp(estimation.setting_log_factor(model, ["cleaning_mode=vacuum_and_mop", "water_level=40"])[0])
        self.assertFalse(robot.state["setting_model_unseen"])
        self.assertAlmostEqual(robot.state["used_ml"] - before, 330 * expected, delta=2)
        # A value no tank measured widens the band to the pooled one.
        robot.step(raw=flow(robot, 10))
        robot.run([3])
        self.assertTrue(robot.state["setting_model_unseen"])
        band = estimation.estimate_band(robot.state, "class_prior")
        self.assertGreaterEqual(band["percent"], estimation.POOLED_COMBINATION_BAND_PERCENT)

    def test_restart_in_the_middle_of_a_tank_keeps_the_groups(self):
        robot = T90(mode="vacuum_and_mop")
        robot.step()
        vacuum_and_mop_tank(robot)
        saved = json.loads(json.dumps(robot.state))  # what the store writes and reads back
        restarted = T90(mode="vacuum_and_mop", state=saved)
        restarted.ts = robot.ts
        restarted.step()
        vacuum_and_mop_tank(restarted)
        vacuum_and_mop_tank(robot)
        self.assertEqual(restarted.state["cycle_setting_ml"], robot.state["cycle_setting_ml"])
        self.assertNotIn("_pass_setting_features", restarted.state)
        self.assertNotIn("_pass_applied_factor", restarted.state)

    def test_vacuum_then_mop_water_is_fixed_and_teaches_only_its_own_mode(self):
        robot = T90(state={"used_ml": 0, "initialized": True, "last_reset_ts": 1, "cycle_full_confirmed": True})
        robot.step()
        robot.run([5, 10, 15, 20])
        robot.finish()
        cycle = robot.state["cycle_setting_ml"]
        self.assertEqual(cycle["groups"], {})
        self.assertEqual(cycle["fixed"], robot.state["used_ml"])
        robot.state["used_ml"] = 3000
        robot.state["cycle_mode_ml"] = {"reset_ts": 1, "sequential": 3000}
        empty_now(robot)
        self.assertNotIn("setting_samples", robot.state)
        self.assertNotIn("setting_model", robot.state)

    def test_mode_switch_in_the_tank_teaches_nothing(self):
        """#26: vacuum-and-mop runs, then mop-after-vacuum runs in the same tank."""
        robot = T90(mode="vacuum_and_mop", state={"used_ml": 0, "initialized": True, "last_reset_ts": 1,
                                                 "cycle_full_confirmed": True})
        robot.step()
        for _ in range(3):
            vacuum_and_mop_tank(robot)
        simultaneous = robot.state["used_ml"]
        robot.step(mode="mop_after_vacuum")
        for _ in range(4):
            robot.run([5, 10, 15, 20])
            robot.finish()
        cycle = robot.state["cycle_setting_ml"]
        self.assertAlmostEqual(sum(cycle["groups"].values()), simultaneous, delta=1)
        self.assertAlmostEqual(cycle["fixed"], robot.state["used_ml"] - simultaneous, delta=1)
        empty_now(robot)
        # Runs without a wash between the phases: the phase split was assumed.
        self.assertIn(robot.state["calibration_history"][0]["reason"],
                      {"calibration_sample_mixed_modes", "calibration_sample_sequential_estimate"})
        self.assertNotIn("setting_samples", robot.state)

    def test_mop_only_is_its_own_setting_value(self):
        robot = T90(mode="mop")
        robot.step()
        vacuum_and_mop_tank(robot)
        self.assertGreater(robot.state["used_ml"], 0)
        self.assertEqual(set(robot.state["cycle_setting_ml"]["groups"]), {"cleaning_mode=mop|water_level=23"})

    def test_vacuum_only_uses_no_water(self):
        robot = T90(mode="vacuum")
        robot.step()
        robot.run([5, 10, 15, 20])
        robot.step(vacuum="docked")
        robot.settle()
        self.assertEqual(robot.state["used_ml"], 0)
        self.assertFalse((robot.state.get("cycle_setting_ml") or {}).get("groups"))

    def _two_tanks_then_empty(self, **state):
        robot = T90(mode="vacuum_and_mop", state={"used_ml": 0, "initialized": True, "last_reset_ts": 1, **state})
        robot.step()
        for _ in range(8):
            vacuum_and_mop_tank(robot)
        return empty_now(robot)

    def test_partial_refill_does_not_teach(self):
        state = self._two_tanks_then_empty(cycle_full_confirmed=False)
        self.assertNotIn("setting_samples", state)
        self.assertEqual(state["calibration_history"][0]["reason"], "calibration_sample_full_unconfirmed")

    def test_interrupted_tank_does_not_teach(self):
        state = self._two_tanks_then_empty(cycle_full_confirmed=True, accounting_incomplete=True)
        self.assertNotIn("setting_samples", state)

    def test_full_tank_teaches(self):
        state = self._two_tanks_then_empty(cycle_full_confirmed=True)
        self.assertEqual(len(state["setting_samples"]), 1)
        self.assertEqual(state["setting_model"]["samples"], 1)

    def test_unscaled_doses_and_replaced_runs_are_kept_out_of_the_groups(self):
        state = {"last_reset_ts": 7, "_pass_setting_features": ["water_level=low"], "_pass_applied_factor": 2.0,
                 "_pass_run_mode": "simultaneous"}
        tick._record_setting_water(state, 100, None)
        tick._record_setting_water(state, 40, False)
        state["_pass_applied_factor"] = None  # a rate forced by a later rule
        tick._record_setting_water(state, 30, None)
        self.assertEqual(state["cycle_setting_ml"], {"reset_ts": 7, "groups": {"water_level=low": 50.0}, "fixed": 70.0})
        state.update(used_ml=170, session_start_ts=1, session_action_totals={"floor_mopping": 100})
        tick._replace_session_consumption(state, 120, 10, 20)
        self.assertTrue(state["cycle_setting_ml"]["void"])
        self.assertIsNone(estimation.setting_sample(3000, state["cycle_setting_ml"]))



class UpgradeFromLearnedScaleTests(unittest.TestCase):
    """A robot that learned its scale on 5.16.x keeps it until the model has tanks of its own."""

    def _upgraded(self, windows=5, factor=1.2):
        logs = [round(math.log(factor), 6)] * windows
        return {"used_ml": 0, "initialized": True, "last_reset_ts": 1, "cycle_full_confirmed": True,
                "calibration_factor": factor, "calibration_samples": windows, "calibration_log_factors": logs}

    def test_migration_counts_the_learned_tanks_once(self):
        state = self._upgraded(windows=5)
        self.assertTrue(estimation.migrate_estimator_state(state))
        self.assertEqual(state["setting_legacy_tanks"], estimation.SETTING_UPGRADE_TANKS)
        self.assertFalse(estimation.migrate_estimator_state(state))
        # Later tanks never change it, and a robot that starts on 5.17 has none.
        state["calibration_log_factors"] = []
        state["calibration_samples"] = 0
        self.assertFalse(estimation.migrate_estimator_state(state))
        self.assertEqual(state["setting_legacy_tanks"], estimation.SETTING_UPGRADE_TANKS)
        fresh = {"used_ml": 0}
        estimation.migrate_estimator_state(fresh)
        self.assertEqual(fresh["setting_legacy_tanks"], 0)
        one = self._upgraded(windows=1)
        estimation.migrate_estimator_state(one)
        self.assertEqual(one["setting_legacy_tanks"], 1)
        modelled = {**self._upgraded(), "setting_samples": [tank(3000, (["a=b"], 2000))]}
        estimation.migrate_estimator_state(modelled)
        self.assertEqual(modelled["setting_legacy_tanks"], 0)

    def test_model_waits_for_its_own_tanks(self):
        model = {"base": round(math.log(2.0), 6), "effects": {}, "samples": 1}
        state = {"setting_model": model, "setting_legacy_tanks": 3}
        self.assertIsNone(estimation.active_setting_model(state))
        state["setting_model"] = {**model, "samples": 3}
        self.assertIs(estimation.active_setting_model(state), state["setting_model"])
        self.assertIs(estimation.active_setting_model({"setting_model": model}), model)
        self.assertIsNone(estimation.active_setting_model({"setting_legacy_tanks": 3}))

    def test_charges_at_the_learned_scale_until_the_model_is_ready(self):
        robot = T90(mode="vacuum_and_mop", state=self._upgraded(factor=1.2))
        robot.step()
        self.assertEqual(robot.state["setting_legacy_tanks"], estimation.SETTING_UPGRADE_TANKS)
        robot.state["setting_model"] = {"base": round(math.log(2.0), 6), "effects": {}, "samples": 1}
        before = robot.state["used_ml"]
        vacuum_and_mop_tank(robot, areas=(10,))
        learned = robot.state["used_ml"] - before
        self.assertFalse(robot.state["setting_model_unseen"])  # no model in use, no pooled band
        # The groups are still recorded, uncalibrated, for the model's own tanks.
        self.assertAlmostEqual(sum(robot.state["cycle_setting_ml"]["groups"].values()), robot.state["used_ml"] / 1.2,
                               delta=1)
        robot.state["setting_model"] = {"base": round(math.log(2.0), 6), "effects": {}, "samples": 3}
        before = robot.state["used_ml"]
        vacuum_and_mop_tank(robot, areas=(10,))
        modelled = robot.state["used_ml"] - before
        self.assertAlmostEqual(modelled / learned, 2.0 / 1.2, delta=0.02)

class ColdStartFamilyTests(unittest.TestCase):
    """An unknown model starts from its series' mop system, not the flat generic prior."""

    SIGNALS = {"integration_adapter": "roborock", "mop_mode_entity": "select.mop_mode",
               "area_sensor": "sensor.area", "status_sensor": "sensor.status"}

    def test_series_of_the_catalogue(self):
        family = profiles.family_mop_system({"manufacturer": "Roborock", "model": "Qrevo Edge 5"})
        self.assertEqual(family["mop_system"], "rotating_pads")
        self.assertEqual(family["series"], "qrevo_edge")
        roller = profiles.family_mop_system({"manufacturer": "Roborock", "model": "Qrevo Curv 3 Flow"})
        self.assertEqual(roller["mop_system"], "roller")
        # A series whose records disagree (Saros: pads, rotating pads, roller) gives nothing.
        self.assertIsNone(profiles.family_mop_system({"manufacturer": "Roborock", "model": "Saros 30"}))
        self.assertIsNone(profiles.family_mop_system({"manufacturer": "Ecovacs", "model": "Deebot T80 Omni"}))
        self.assertIsNone(profiles.family_mop_system({"manufacturer": "Nobody", "model": "Qrevo Edge 5"}))
        self.assertIsNone(profiles.family_mop_system({"manufacturer": "Roborock", "model": None}))

    def test_unknown_model_uses_its_series_rates_and_keeps_the_generic_label(self):
        resolved = profiles.resolve_profile({**self.SIGNALS, "manufacturer": "Roborock", "model": "Qrevo Edge 5"})
        self.assertEqual(resolved["estimate_basis"], "generic_prior")
        self.assertEqual(resolved["mop_system"], "rotating_pads")
        self.assertEqual(resolved["usage_ml_per_m2"]["standard"],
                         estimation.CLASS_PRIORS["rotating_pads"]["usage_ml_per_m2"]["standard"])
        self.assertEqual(resolved["wash_volume_ml"], estimation.CLASS_PRIORS["rotating_pads"]["wash_volume_ml"])
        self.assertIn("qrevo_edge", " ".join(resolved["estimate_sources"]))
        generic = profiles.resolve_profile({**self.SIGNALS, "manufacturer": "Roborock", "model": "Saros 30"})
        self.assertEqual(generic["mop_system"], "unknown")
        self.assertNotIn("estimate_family", generic)
        # The n=0 band reflects the basis prior without capping at 40 %.
        self.assertEqual(estimation.residual_band_percent([], estimation.BASIS_UNCERTAINTY_PERCENT["generic_prior"]),
                         estimation.BASIS_UNCERTAINTY_PERCENT["generic_prior"])


if __name__ == "__main__":
    unittest.main()
