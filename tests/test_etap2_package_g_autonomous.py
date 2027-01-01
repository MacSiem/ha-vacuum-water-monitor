"""Stage 2 Package G: autonomous accuracy without user clicks.

Covers:
- G1: continuing after dock_cleared following a confirmed empty alarm with
      an explicit assumed-full marker and wider uncertainty band; keeping
      lid-only / transfer / shortage-clear unconfirmed refills unknown.
- G2: repeatability learning from 3 consecutive agreeing unconfirmed
      empty-to-empty cycles within the starting basis plausibility range,
      single partial-refill protection, precedence of confirmed calibration,
      and never recording unconfirmed cycles as user-confirmed.
- G3: dimensionless percentage for unknown-capacity robots after 3 agreeing
      empty-to-empty cycles without guessing ml.
- G5: S8/confirmed parity, 5.18.0 upgrade, HA restart during refill,
      "That was not a refill" undo, and manual user settings.
"""

from __future__ import annotations

import asyncio
import importlib
import math
import random
import sys
import types
import unittest
from unittest.mock import patch

from test_beta_runtime_path import BASE, _S, descriptor, effective, hass, run, sc, tick

estimation = importlib.import_module("vwmruntimepkg.estimation")
health = importlib.import_module("vwmruntimepkg.health")
refill = importlib.import_module("vwmruntimepkg.refill")
storage = importlib.import_module("vwmruntimepkg.storage")


def _load_notifications():
    core = types.ModuleType("homeassistant.core")
    core.HomeAssistant = object
    core.callback = lambda fn: fn
    disp = types.ModuleType("homeassistant.helpers.dispatcher")
    disp.async_dispatcher_connect = lambda hass_, signal, target: (lambda: None)
    ev = types.ModuleType("homeassistant.helpers.event")
    ev.async_call_later = lambda hass_, delay, action: (lambda: None)
    entity_stub = types.ModuleType("vwmruntimepkg.entity")
    entity_stub.vacuum_display_name = lambda hass_, entity_id: entity_id
    with patch.dict(sys.modules, {
        "homeassistant.core": core,
        "homeassistant.helpers.dispatcher": disp,
        "homeassistant.helpers.event": ev,
        "vwmruntimepkg.entity": entity_stub,
    }):
        spec = importlib.util.spec_from_file_location(
            "vwm_pkg_g_notifications",
            sc.__file__.replace("sensor_calculations.py", "notifications.py"),
        )
        mod = importlib.util.module_from_spec(spec)
        mod.__package__ = "vwmruntimepkg"
        spec.loader.exec_module(mod)
        return mod


notifications = _load_notifications()
LID = "binary_sensor.dock_tank_lid"
DOCK_EMPTY_AND_CLEAR = [
    dict(dock_err="water_empty"),
    dict(dock_err="water_empty"),
    dict(dock_err="ok", _gap=120_000),
]


def _run_cleaning_cycle(dev, state, target_area, ts_start):
    """Run cleaning polls until the robot uses target_area m2, then dock empty and clear."""
    area = 0.0
    step_m2 = 10.0
    t = ts_start
    state, _ = tick.tick_device(
        hass(vac="cleaning", status="cleaning", area=0, dock_err="ok"),
        dev, state, now_ts=t,
    )
    while area < target_area:
        chunk = min(step_m2, target_area - area)
        area += chunk
        t += 60_000
        state, _ = tick.tick_device(
            hass(vac="cleaning", status="cleaning", area=area, dock_err="ok"),
            dev, state, now_ts=t,
        )
    # Empty alarm fires while docked
    for _ in range(2):
        t += 60_000
        state, _ = tick.tick_device(
            hass(vac="docked", status="charging", area=area, dock_err="water_empty"),
            dev, state, now_ts=t,
        )
    # Alarm clears (automatic dock refill, user clicked nothing)
    t += 120_000
    state, _ = tick.tick_device(
        hass(vac="docked", status="charging", area=area, dock_err="ok"),
        dev, state, now_ts=t,
    )
    return state, t + 60_000


class PackageGG1AssumedFullTests(unittest.TestCase):
    def test_dock_cleared_after_empty_keeps_counting_as_assumption_with_wider_band(self):
        dev = effective({}, descriptor())
        state = run(dev, {**BASE, "used_ml": 3700, "cycle_full_confirmed": True}, DOCK_EMPTY_AND_CLEAR)
        self.assertEqual(state["last_reset_source"], "dock_cleared")
        self.assertFalse(state["cycle_full_confirmed"])
        self.assertTrue(state["refill_full_unconfirmed"])
        self.assertTrue(state["cycle_assumed_full_after_empty"])
        self.assertTrue(state["refill_history"][0].get("assumed_full_after_empty"))

        est = sc.estimate_water_state(dev, state, {})
        self.assertEqual(est["source"], "stored_estimate")
        self.assertEqual(est["remaining_percent"], 100)
        self.assertEqual(est["remaining_ml"], 4000)
        self.assertTrue(est["refill_assumed_full"])
        self.assertEqual(est["state_reason"], "assumed_full_after_empty")
        # Wider band than the plain prior: the confirmed empty anchor produced
        # 1 accepted sample (owner_device 20% + 15% assumed-full = 35%).
        self.assertEqual(est["uncertainty_percent"], 35)
        # An uncalibrated robot on an assumed-full refill gets at least 50%.
        uncal_state = {**state, "calibration_samples": 0, "calibration_log_factors": [],
                       "calibration_factor": 1.0, "estimator_residuals": {"simultaneous": [], "sequential": []}}
        self.assertGreaterEqual(
            sc.estimate_water_state(dev, uncal_state, {})["uncertainty_percent"],
            estimation.ASSUMED_FULL_COLD_FLOOR_PERCENT,
        )

        rep = health.robot_health(dev, dev, state, est)
        ids = [c["id"] for c in rep["checks"]]
        self.assertNotIn("refill_unconfirmed", ids)
        self.assertNotIn("accounting_paused", ids)
        self.assertTrue(rep["refill_assumed_full"])

    def test_notifications_rearm_without_unknown_on_assumed_full_cycle(self):
        sent = []
        dismissed = []

        class _FakeHass:
            config = types.SimpleNamespace(language="en")
            states = types.SimpleNamespace(get=lambda _e: types.SimpleNamespace(state="ok", attributes={"friendly_name": "Robot"}))

        store = storage.VacuumWaterStorage(None)
        notifier = notifications.WaterNotifier(_FakeHass(), store)

        async def _send(vacuum, event, estimate, config):
            sent.append((vacuum, event))

        notifier._send = _send
        notifier._dismiss = lambda vacuum: dismissed.append(vacuum)

        dev = effective({}, descriptor())
        state = run(dev, {**BASE, "used_ml": 3700, "cycle_full_confirmed": True}, DOCK_EMPTY_AND_CLEAR)
        settings = {"warning_threshold": 25, "critical_threshold": 10}
        config = {"events": {"warning": True, "critical": True, "empty": True, "unknown": True}}

        async def _scenario():
            est_full = sc.estimate_water_state(dev, state, settings)
            await notifier._evaluate_robot(dev, state, est_full, settings, config, await store.async_get_notification_state())
            self.assertEqual(sent, [])
            # Drain to warning level (4000 - 2400 * 1.35 = 760 ml -> 19% conservative, warning)
            low_state = {**state, "used_ml": 2400}
            est_low = sc.estimate_water_state(dev, low_state, settings)
            await notifier._evaluate_robot(dev, low_state, est_low, settings, config, await store.async_get_notification_state())
            self.assertEqual(sent, [("vacuum.robot", "warning")])
            # Optional user confirmation of the SAME refill must NOT duplicate warning
            confirmed = dict(low_state)
            self.assertTrue(refill.confirm_same_refill(confirmed, "card"))
            self.assertFalse(confirmed["cycle_assumed_full_after_empty"])
            est_conf = sc.estimate_water_state(dev, confirmed, settings)
            await notifier._evaluate_robot(dev, confirmed, est_conf, settings, config, await store.async_get_notification_state())
            self.assertEqual(sent, [("vacuum.robot", "warning")])

        asyncio.run(_scenario())

    def test_lid_only_and_shortage_clear_and_robot_transfer_stay_unknown(self):
        # Lid only without empty alarm
        dev_lid = effective({"refill_settings": {"vacuum.robot": {"lid_entity": LID}}}, descriptor())
        lid_state = run(dev_lid, {**BASE, "used_ml": 1500, "cycle_full_confirmed": True},
                        [dict(extra={LID: _S("off")}), dict(extra={LID: _S("on")}), dict(extra={LID: _S("off")})])
        self.assertFalse(lid_state.get("cycle_assumed_full_after_empty"))
        est_lid = sc.estimate_water_state(dev_lid, lid_state, {})
        self.assertIsNone(est_lid["remaining_percent"])
        self.assertIn("refill_unconfirmed", [c["id"] for c in health.robot_health(dev_lid, dev_lid, lid_state, est_lid)["checks"]])

        # Shortage (threshold) anchor cleared — NOT exact empty
        shortage_state = {**BASE, "used_ml": 2000, "water_empty_active": True,
                          "water_anchor_kind": "shortage", "water_anchor_source": "dock_error",
                          "cycle_full_confirmed": True}
        refill.apply_refill(shortage_state, 20_000_000, "dock_cleared", rebaseline=False)
        self.assertFalse(shortage_state["cycle_assumed_full_after_empty"])
        self.assertIsNone(sc.estimate_water_state(effective({}, descriptor()), shortage_state, {})["remaining_percent"])

        # robot_clean dock transfer without empty alarm
        transfer_state = {**BASE, "used_ml": 120, "water_empty_active": False, "cycle_full_confirmed": True}
        refill.apply_refill(transfer_state, 20_000_000, "dock_cleared", rebaseline=False)
        self.assertFalse(transfer_state["cycle_assumed_full_after_empty"])

        # robot_clean dock transfer even AFTER an active exact empty alarm stays unconfirmed/unknown
        transfer_after_empty = {**BASE, "used_ml": 120, "water_empty_active": True,
                                "water_anchor_kind": "empty", "cycle_full_confirmed": True}
        refill.apply_refill(transfer_after_empty, 20_000_000, "dock_cleared",
                            rebaseline=False, allow_assumed_full=False)
        self.assertFalse(transfer_after_empty["cycle_assumed_full_after_empty"])

        # Real tick path: robot_clean transfer status after empty alarm never sets assumed_full
        dev_robot = {**effective({}, descriptor()), "tracked_reservoir": "robot_clean"}
        rt_state = run(
            dev_robot,
            {**BASE, "used_ml": 120, "water_empty_active": True, "water_anchor_kind": "empty",
             "water_anchor_source": "dock_error", "cycle_full_confirmed": True},
            [dict(status="refilling_robot_tank", vac="docked")],
        )
        self.assertFalse(rt_state.get("cycle_assumed_full_after_empty"))
        self.assertIsNone(sc.estimate_water_state(dev_robot, rt_state, {})["remaining_percent"])

        # Legacy record with water_empty_active=True but missing water_anchor_kind must not assume full
        missing_kind = {**BASE, "used_ml": 2000, "water_empty_active": True, "cycle_full_confirmed": True}
        missing_kind.pop("water_anchor_kind", None)
        refill.apply_refill(missing_kind, 20_000_000, "dock_cleared", rebaseline=False)
        self.assertFalse(missing_kind["cycle_assumed_full_after_empty"])


class PackageGG2RepeatabilityLearningTests(unittest.TestCase):
    def test_three_agreeing_unconfirmed_cycles_learn_without_marking_user_confirmed(self):
        dev = effective({}, {**descriptor(), "profile_key": "roborock_qrevo_curv_2_flow",
                             "estimate_basis": "class_prior", "water_total_ml": 4000,
                             "tracked_capacity_ml": 4000})
        state = {**BASE, "used_ml": 0, "cycle_full_confirmed": False, "refill_full_unconfirmed": True,
                 "last_reset_source": "dock_cleared", "cycle_assumed_full_after_empty": True}
        ts = 20_000_000
        # 2 agreeing cycles: NOT yet active
        for _ in range(2):
            state, ts = _run_cleaning_cycle(dev, state, 500.0, ts)
            self.assertIsNone(estimation.unconfirmed_factor(state))
            self.assertEqual(state.get("calibration_samples", 0), 0)
            self.assertFalse(state.get("cycle_full_confirmed"))
        # 3rd agreeing cycle: activates unconfirmed repeatability scale
        state, ts = _run_cleaning_cycle(dev, state, 500.0, ts)
        learned = estimation.unconfirmed_factor(state)
        self.assertIsNotNone(learned)
        # Never marked as user-confirmed or polluting confirmed calibration keys
        self.assertEqual(state.get("calibration_samples", 0), 0)
        self.assertEqual(state.get("calibration_factor", 1), 1)
        self.assertFalse(state.get("cycle_full_confirmed"))
        self.assertTrue(all(not r.get("accepted") for r in state.get("calibration_history", [])))
        self.assertTrue(any(r.get("unconfirmed_repeatability") for r in state.get("calibration_history", [])))

        est = sc.estimate_water_state(dev, state, {})
        self.assertEqual(est["uncertainty_source"], "unconfirmed_repeatability")
        self.assertGreaterEqual(est["uncertainty_percent"], estimation.UNCONFIRMED_LEARNED_MIN_BAND_PERCENT)

    def test_single_partial_refill_does_not_corrupt_learned_scale(self):
        rec = {}
        # 3 consistent cycles at observed factor ~1.20
        for i, obs in enumerate((1.18, 1.20, 1.22)):
            rec, accepted, reason = estimation.update_unconfirmed_calibration(
                rec, obs, predicted_ml=3000.0, target_ml=3000.0 * obs, basis="class_prior", ts=i + 1)
        self.assertTrue(accepted)
        self.assertEqual(reason, "unconfirmed_repeatability_learned")
        before = math.exp(estimation.median(rec["log_factors"]))
        # Single partial refill (55% fill -> much higher observed factor ~1.75)
        rec, accepted, reason = estimation.update_unconfirmed_calibration(
            rec, 1.75, predicted_ml=2170.0, target_ml=3800.0, basis="class_prior", ts=4)
        self.assertFalse(accepted)
        self.assertEqual(reason, "unconfirmed_repeatability_held_partial")
        after = math.exp(estimation.median(rec["log_factors"]))
        self.assertAlmostEqual(after, before, places=6)
        # Prequential residual was still recorded so the band widens honestly
        self.assertGreaterEqual(len(rec["residuals"]), 1)

    def test_implausible_factor_outside_basis_range_requires_five_agreeing_cycles(self):
        # 4 agreeing cycles outside the starting plausible range (class_prior hi=1.875)
        # do not teach yet; the 5th agreeing cycle within MIN_FACTOR..MAX_FACTOR does.
        rec = {}
        for i in range(4):
            rec, accepted, reason = estimation.update_unconfirmed_calibration(
                rec, 2.5, predicted_ml=1520.0, target_ml=3800.0, basis="class_prior", ts=i + 1)
            self.assertFalse(accepted)
            self.assertEqual(reason, "unconfirmed_repeatability_out_of_band")
            self.assertEqual(rec.get("log_factors"), [])
        rec, accepted, reason = estimation.update_unconfirmed_calibration(
            rec, 2.52, predicted_ml=1508.0, target_ml=3800.0, basis="class_prior", ts=5)
        self.assertTrue(accepted)
        self.assertEqual(reason, "unconfirmed_repeatability_learned")
        self.assertEqual(rec["samples"], 5)

        # Factors outside supported MIN_FACTOR..MAX_FACTOR never learn even when agreeing.
        for bad in (0.1, 6.0):
            rec_bad = {}
            for i in range(6):
                rec_bad, accepted, reason = estimation.update_unconfirmed_calibration(
                    rec_bad, bad, predicted_ml=3800.0 / bad, target_ml=3800.0, basis="class_prior", ts=i + 1)
                self.assertFalse(accepted)
                self.assertEqual(reason, "unconfirmed_repeatability_out_of_band")
            self.assertEqual(rec_bad.get("log_factors"), [])

        # Random, non-agreeing cycles outside the plausible range never learn.
        rec_rand = {}
        for i, obs in enumerate((2.5, 0.35, 3.1, 0.4, 2.0, 0.48, 3.5)):
            rec_rand, accepted, reason = estimation.update_unconfirmed_calibration(
                rec_rand, obs, predicted_ml=3800.0 / obs, target_ml=3800.0, basis="class_prior", ts=i + 1)
            self.assertFalse(accepted)
            self.assertEqual(reason, "unconfirmed_repeatability_out_of_band")
        self.assertEqual(rec_rand.get("log_factors"), [])

    def test_mixed_boundary_series_and_post_learning_out_of_band_shift(self):
        # Mixed series around class_prior boundary (lo=0.533, hi=1.875) must not
        # trigger the 3-cycle fast path nor drop agreeing cycles, learning at #5.
        for series in ((0.55, 0.51, 0.55, 0.52, 0.54), (1.85, 1.92, 1.84, 1.95, 1.86)):
            with self.subTest(series=series):
                rec = {}
                for i, obs in enumerate(series[:4]):
                    rec, accepted, _ = estimation.update_unconfirmed_calibration(
                        rec, obs, predicted_ml=3800.0 / obs, target_ml=3800.0, basis="class_prior", ts=i + 1)
                    self.assertFalse(accepted)
                    self.assertEqual(rec["samples"], 0)
                rec, accepted, reason = estimation.update_unconfirmed_calibration(
                    rec, series[4], predicted_ml=3800.0 / series[4], target_ml=3800.0, basis="class_prior", ts=5)
                self.assertTrue(accepted)
                self.assertEqual(reason, "unconfirmed_repeatability_learned")
                self.assertEqual(rec["samples"], 5)

        # Post-learning large shift (out of band / >= OUTLIER_LOG_RATIO): 4 agreeing
        # shifted cycles leave the learned scale untouched; the 5th confirms the shift.
        for shifted in (2.5, 0.4):
            with self.subTest(shifted=shifted):
                rec = {}
                for i, obs in enumerate((1.0, 1.01, 0.99)):
                    rec, _, _ = estimation.update_unconfirmed_calibration(
                        rec, obs, predicted_ml=3800.0, target_ml=3800.0, basis="class_prior", ts=i + 1)
                before = math.exp(estimation.median(rec["log_factors"]))
                for i in range(4):
                    rec, accepted, _ = estimation.update_unconfirmed_calibration(
                        rec, shifted, predicted_ml=3800.0 / shifted, target_ml=3800.0, basis="class_prior", ts=4 + i)
                    self.assertFalse(accepted)
                    self.assertAlmostEqual(math.exp(estimation.median(rec["log_factors"])), before, places=6)
                rec, accepted, reason = estimation.update_unconfirmed_calibration(
                    rec, shifted, predicted_ml=3800.0 / shifted, target_ml=3800.0, basis="class_prior", ts=8)
                self.assertTrue(accepted)
                self.assertEqual(reason, "unconfirmed_repeatability_confirmed_shift")
                self.assertAlmostEqual(math.exp(estimation.median(rec["log_factors"])), shifted, delta=0.05)

        # Mixed post-learning shifts crossing the boundary (including consecutive in-band
        # observations while oob_candidates is active, held_low symmetry, held_high -> oob ->
        # outlier -> in_band, and in-band >= 2x jumps).
        cases = (
            ((1.38, 1.40, 1.42), (1.84, 1.92, 1.85, 1.94, 1.86), 1.86),
            ((1.40, 1.40, 1.40), (1.85, 1.92, 2.00, 1.86, 1.86), 1.86),
            ((1.40, 1.40, 1.40), (1.85, 1.92, 1.86, 1.86, 1.94), 1.86),
            ((0.70, 0.70, 0.70), (0.55, 0.50, 0.55, 0.51, 0.54), 0.54),
            ((0.70, 0.70, 0.70), (0.55, 0.49, 0.48, 0.55, 0.55), 0.55),
            ((1.00, 1.00, 1.00), (1.85, 1.92, 2.05, 1.85, 1.85), 1.85),
            ((0.80, 0.80, 0.80), (1.65, 1.65, 1.65, 1.65, 1.65), 1.65),
        )
        for seed_seq, shift_seq, expected in cases:
            with self.subTest(seed=seed_seq[0], shift=shift_seq):
                rec = {}
                for i, obs in enumerate(seed_seq):
                    rec, _, _ = estimation.update_unconfirmed_calibration(
                        rec, obs, predicted_ml=3800.0 / obs, target_ml=3800.0, basis="class_prior", ts=i + 1)
                before = math.exp(estimation.median(rec["log_factors"]))
                for i, obs in enumerate(shift_seq[:4]):
                    rec, accepted, _ = estimation.update_unconfirmed_calibration(
                        rec, obs, predicted_ml=3800.0 / obs, target_ml=3800.0, basis="class_prior", ts=4 + i)
                    self.assertFalse(accepted)
                    self.assertAlmostEqual(math.exp(estimation.median(rec["log_factors"])), before, places=6)
                rec, accepted, reason = estimation.update_unconfirmed_calibration(
                    rec, shift_seq[4], predicted_ml=3800.0 / shift_seq[4], target_ml=3800.0, basis="class_prior", ts=8)
                self.assertTrue(accepted)
                self.assertEqual(reason, "unconfirmed_repeatability_confirmed_shift")
                self.assertAlmostEqual(math.exp(estimation.median(rec["log_factors"])), expected, delta=0.06)

        # Interrupting 4 agreeing out-of-band cycles resets the streak and trims suffixes accurately.
        rec_int = {}
        for i, obs in enumerate((2.5, 2.5, 2.5, 2.5, 1.0, 2.5)):
            rec_int, accepted, _ = estimation.update_unconfirmed_calibration(
                rec_int, obs, predicted_ml=3800.0 / obs, target_ml=3800.0, basis="class_prior", ts=i + 1)
            self.assertFalse(accepted)
            self.assertEqual(rec_int["samples"], 0)
        self.assertEqual(len(rec_int["out_of_band_candidates"]), 1)
        self.assertAlmostEqual(math.exp(rec_int["out_of_band_candidates"][0]), 2.5, places=4)

        # Non-agreeing post-learning outliers never corrupt the learned scale.
        rec = {}
        for i, obs in enumerate((1.0, 1.02, 0.98)):
            rec, _, _ = estimation.update_unconfirmed_calibration(
                rec, obs, predicted_ml=3800.0, target_ml=3800.0, basis="class_prior", ts=i + 1)
        before = math.exp(estimation.median(rec["log_factors"]))
        for i, obs in enumerate((2.5, 0.35, 3.0, 0.4, 2.2, 0.45)):
            rec, accepted, _ = estimation.update_unconfirmed_calibration(
                rec, obs, predicted_ml=3800.0 / obs, target_ml=3800.0, basis="class_prior", ts=4 + i)
            self.assertFalse(accepted)
            self.assertAlmostEqual(math.exp(estimation.median(rec["log_factors"])), before, places=6)

    def test_far_off_priors_learn_through_real_tick_device(self):
        # Full wide_e2e.py multiplier sweep through real tick_device (14 tanks, 5% noise).
        dev = effective({}, {**descriptor(), "profile_key": "roborock_qrevo_curv_2_flow",
                             "estimate_basis": "class_prior", "water_total_ml": 4000,
                             "tracked_capacity_ml": 4000})
        for m in (0.35, 0.45, 0.5, 0.55, 0.6, 1.7, 1.9, 2.1, 2.5):
            with self.subTest(m=m):
                rng = random.Random(int(m * 100))
                state = {**BASE, "used_ml": 0, "cycle_full_confirmed": False, "refill_full_unconfirmed": True,
                         "last_reset_source": "dock_cleared", "cycle_assumed_full_after_empty": True}
                ts = 20_000_000
                errs = []
                for _ in range(14):
                    area = 3800.0 / (6.0 * m) * math.exp(rng.gauss(0, 0.05))
                    state, ts = _run_cleaning_cycle(dev, state, area, ts)
                    errs.append(state["calibration_history"][0]["error_percent"])
                self.assertIsNotNone(estimation.unconfirmed_factor(state))
                self.assertEqual(state.get("calibration_samples", 0), 0)
                self.assertFalse(state.get("cycle_full_confirmed"))
                late = sorted(abs(e) for e in errs[7:])
                self.assertLessEqual(late[len(late) // 2], 8.0, (m, errs))

    def test_single_downward_topup_shift_is_held_symmetrically_and_confirmed_by_two(self):
        # Replaces the former over_capacity-rejection test: an empty-to-empty
        # tank above nominal capacity can be either an overestimated rate or an
        # unreported mid-cycle top-up, so a single downward shift is held until
        # a second consecutive cycle agrees (recording the residual either way).
        rec = {}
        for i, obs in enumerate((1.0, 1.02, 0.99)):
            rec, _, _ = estimation.update_unconfirmed_calibration(
                rec, obs, predicted_ml=3800.0, target_ml=3800.0, basis="class_prior", ts=i + 1)
        before = math.exp(estimation.median(rec["log_factors"]))
        # Single unreported top-up (predicted 4750 > capacity 4000 -> obs 0.80)
        rec, accepted, reason = estimation.update_unconfirmed_calibration(
            rec, 0.8, predicted_ml=4750.0, target_ml=3800.0, basis="class_prior", ts=4)
        self.assertFalse(accepted)
        self.assertEqual(reason, "unconfirmed_repeatability_held_topup")
        self.assertAlmostEqual(math.exp(estimation.median(rec["log_factors"])), before, places=6)
        self.assertEqual(len(rec["residuals"]), 1)
        # Second consecutive agreeing downward cycle confirms the shift.
        rec, accepted, reason = estimation.update_unconfirmed_calibration(
            rec, 0.82, predicted_ml=4634.0, target_ml=3800.0, basis="class_prior", ts=5)
        self.assertTrue(accepted)
        self.assertEqual(reason, "unconfirmed_repeatability_confirmed_shift")
        self.assertLess(math.exp(estimation.median(rec["log_factors"])), before)

    def test_overestimated_prior_learns_through_real_tick_device(self):
        dev = effective({}, {**descriptor(), "profile_key": "roborock_qrevo_curv_2_flow",
                             "estimate_basis": "class_prior", "water_total_ml": 4000,
                             "tracked_capacity_ml": 4000})
        for m in (0.65, 0.75, 0.85):
            with self.subTest(m=m):
                state = {**BASE, "used_ml": 0, "cycle_full_confirmed": False, "refill_full_unconfirmed": True,
                         "last_reset_source": "dock_cleared", "cycle_assumed_full_after_empty": True}
                ts = 20_000_000
                area = 3800.0 / (6.0 * m)
                for _ in range(3):
                    state, ts = _run_cleaning_cycle(dev, state, area, ts)
                learned = estimation.unconfirmed_factor(state)
                self.assertIsNotNone(learned, f"m={m} must learn after 3 agreeing cycles")
                self.assertAlmostEqual(learned, m, delta=0.05)
                self.assertEqual(state.get("calibration_samples", 0), 0)
                self.assertFalse(state.get("cycle_full_confirmed"))
                # Tank 4 uses the learned scale and lands well within 8% error.
                state, ts = _run_cleaning_cycle(dev, state, area, ts)
                self.assertLessEqual(abs(state["calibration_history"][0]["error_percent"]), 8.0)

    def test_confirmed_over_capacity_without_accepted_samples_feeds_unconfirmed_learning(self):
        # Point 2: confirmed tanks rejected solely by calibration_sample_over_capacity
        # on a robot with zero accepted confirmed samples feed unconfirmed_calibration.
        dev = effective({}, {**descriptor(), "profile_key": "roborock_qrevo_curv_2_flow",
                             "estimate_basis": "class_prior", "water_total_ml": 4000,
                             "tracked_capacity_ml": 4000, "full_refill_practice_confirmed": True})
        dev["full_refill_practice_confirmed"] = True
        state = {**BASE, "used_ml": 0, "cycle_full_confirmed": True}
        ts = 20_000_000
        area = 3800.0 / (6.0 * 0.65)
        for tank in range(3):
            state, ts = _run_cleaning_cycle(dev, state, area, ts)
            h = state["calibration_history"][0]
            self.assertEqual(h["reason"], "calibration_sample_over_capacity")
            self.assertFalse(h["accepted"])
            self.assertTrue(h.get("unconfirmed_repeatability"))
            self.assertEqual(state.get("calibration_samples", 0), 0)
            # Temporary unconf / prior factors must NOT leak into confirmed calibration_factor.
            self.assertEqual(state.get("calibration_factor", 1), 1)
        self.assertIsNotNone(estimation.unconfirmed_factor(state))
        # Tank 4 runs with the learned repeatability scale so prediction drops below capacity
        # and confirmed calibration can now accept it cleanly.
        state, ts = _run_cleaning_cycle(dev, state, area, ts)
        self.assertEqual(state.get("calibration_samples", 0), 1)
        self.assertTrue(state["calibration_history"][0]["accepted"])

        # robot_pooled basis must be preserved and must NOT feed unconfirmed_calibration.
        pooled_state = {
            **BASE, "used_ml": 0, "cycle_full_confirmed": True,
            "calibration_basis": "robot_pooled", "calibration_factor": 1.0, "calibration_samples": 0,
        }
        pooled_state, _ = _run_cleaning_cycle(dev, pooled_state, area, ts)
        self.assertEqual(pooled_state["calibration_basis"], "robot_pooled")
        self.assertNotIn("unconfirmed_calibration", pooled_state)
        self.assertEqual(pooled_state["calibration_factor"], 1.0)

        # Out-of-band first shift must NOT be stored in held_high and later admitted by a 2nd in-band cycle.
        rec = {}
        for i, obs in enumerate((1.48, 1.50, 1.52)):
            rec, _, _ = estimation.update_unconfirmed_calibration(
                rec, obs, predicted_ml=2533.0, target_ml=3800.0, basis="class_prior", ts=i + 1)
        rec, acc1, rsn1 = estimation.update_unconfirmed_calibration(
            rec, 2.1, predicted_ml=1810.0, target_ml=3800.0, basis="class_prior", ts=4)
        self.assertFalse(acc1)
        self.assertEqual(rsn1, "unconfirmed_repeatability_out_of_band")
        self.assertIsNone(rec["held_high"])
        rec, acc2, rsn2 = estimation.update_unconfirmed_calibration(
            rec, 1.85, predicted_ml=2054.0, target_ml=3800.0, basis="class_prior", ts=5)
        self.assertFalse(acc2)
        self.assertEqual(rsn2, "unconfirmed_repeatability_held_partial")
        self.assertAlmostEqual(math.exp(estimation.median(rec["log_factors"])), 1.50, delta=0.03)

        # Contrast: a robot that ALREADY has confirmed samples (like S8) must NOT be touched.
        s8_state = {
            **BASE, "used_ml": 0, "cycle_full_confirmed": True,
            "calibration_factor": 1.4175, "calibration_samples": 6,
            "calibration_log_factors": [math.log(1.4175)] * 6,
        }
        s8_state, _ = _run_cleaning_cycle(dev, s8_state, area, ts)
        self.assertNotIn("unconfirmed_calibration", s8_state)
        self.assertEqual(s8_state["calibration_samples"], 6)

    def test_candidate_window_keeps_agreeing_trailing_suffix(self):
        rec = {}
        rec, _, _ = estimation.update_unconfirmed_calibration(
            rec, 1.0, predicted_ml=3800.0, target_ml=3800.0, basis="class_prior", ts=1)
        rec, _, _ = estimation.update_unconfirmed_calibration(
            rec, 1.2, predicted_ml=3167.0, target_ml=3800.0, basis="class_prior", ts=2)
        # 1.30 / 1.0 > 1.25, but 1.30 / 1.2 = 1.083 <= 1.25 -> keeps [1.2, 1.30]
        rec, accepted, reason = estimation.update_unconfirmed_calibration(
            rec, 1.30, predicted_ml=2923.0, target_ml=3800.0, basis="class_prior", ts=3)
        self.assertFalse(accepted)
        self.assertEqual(reason, "unconfirmed_repeatability_pending")
        self.assertEqual(len(rec["candidates"]), 2)
        # One more agreeing cycle at 1.25 completes 3!
        rec, accepted, reason = estimation.update_unconfirmed_calibration(
            rec, 1.25, predicted_ml=3040.0, target_ml=3800.0, basis="class_prior", ts=4)
        self.assertTrue(accepted)
        self.assertEqual(reason, "unconfirmed_repeatability_learned")

    def test_confirmed_calibration_takes_precedence_over_unconfirmed(self):
        dev = effective({}, descriptor())
        state = {
            **BASE, "used_ml": 0, "cycle_full_confirmed": True,
            "calibration_factor": 1.35, "calibration_samples": 4,
            "calibration_log_factors": [math.log(1.35)] * 4,
            "unconfirmed_calibration": {
                "log_factors": [math.log(0.8)] * 3, "factor": 0.8, "samples": 3,
                "candidates": [], "residuals": [5.0], "held_high": None, "last_ts": 1,
            },
        }
        est = sc.estimate_water_state(dev, state, {})
        self.assertEqual(est["calibration_factor"], 1.35)
        self.assertNotEqual(est["uncertainty_source"], "unconfirmed_repeatability")


class PackageGG3UnknownCapacityTests(unittest.TestCase):
    def test_unknown_capacity_shows_percentage_after_three_agreeing_cycles_without_guessing_ml(self):
        desc = {**descriptor(), "model_id": "unknown_g3", "model": "UnknownG3", "profile_key": "generic_mop",
                "water_total_ml": None, "tracked_capacity_ml": None,
                "estimate_basis": "generic_prior"}
        dev = effective({}, desc)
        dev["model_id"] = "unknown_g3"
        dev["model"] = "UnknownG3"
        dev["profile_key"] = "generic_mop"
        dev["water_total_ml"] = None
        dev["tracked_capacity_ml"] = None
        dev["tank_ml"] = None
        state = {**BASE, "used_ml": 0, "cycle_full_confirmed": False, "refill_full_unconfirmed": True,
                 "last_reset_source": "dock_cleared", "cycle_assumed_full_after_empty": True}
        ts = 20_000_000
        # Before 3 cycles: still unknown_capacity
        state, ts = _run_cleaning_cycle(dev, state, 300.0, ts)
        state, ts = _run_cleaning_cycle(dev, state, 300.0, ts)
        est_before = sc.estimate_water_state(dev, state, {})
        self.assertIsNone(est_before["total_ml"])
        self.assertIsNone(est_before["remaining_ml"])
        self.assertIsNone(est_before["remaining_percent"])
        self.assertEqual(est_before["state_reason"], "unknown_capacity")
        # 3rd agreeing cycle unlocks dimensionless percentage without guessing ml
        state, ts = _run_cleaning_cycle(dev, state, 300.0, ts)
        self.assertIsNotNone(estimation.relative_empty_target(state), state)
        state["used_ml"] = estimation.relative_empty_target(state) * 0.4
        est_after = sc.estimate_water_state(dev, state, {})
        self.assertIsNone(est_after["total_ml"])
        self.assertIsNone(est_after["remaining_ml"])
        self.assertEqual(est_after["source"], "relative_empty_estimate")
        self.assertAlmostEqual(est_after["remaining_percent"], 60.0, delta=0.5)
        rep = health.robot_health(dev, dev, state, est_after)
        self.assertEqual(rep["status"], "ok")
        self.assertFalse(any(c["id"] == "unknown_capacity" for c in rep["checks"]))
        self.assertTrue(any(c["id"] == "unknown_capacity_relative" and c["severity"] == "info" for c in rep["checks"]))


class PackageGG5CompatibilityTests(unittest.TestCase):
    def test_confirmed_s8_state_is_unchanged(self):
        dev = effective({}, descriptor())
        s8 = {
            **BASE, "used_ml": 2147.07, "initialized": True,
            "last_reset_ts": 1798389842628, "cycle_full_confirmed": True,
            "calibration_factor": 1.4175, "calibration_samples": 6,
            "calibration_log_factors": [math.log(1.4175)] * 6,
            "estimator_version": estimation.ESTIMATOR_VERSION,
            "estimator_residuals": {"simultaneous": [-0.2, 7.7, -10.2, 8.2, -11.8, 5.9, -14.9, 10.9], "sequential": []},
        }
        est = sc.estimate_water_state(dev, s8, {})
        self.assertEqual(est["source"], "stored_estimate")
        self.assertEqual(est["calibration_factor"], 1.4175)
        self.assertEqual(est["calibration_samples"], 6)
        self.assertEqual(est["used_ml"], 2147.1)
        self.assertFalse(est.get("refill_assumed_full"))

    def test_upgrade_from_518_unconfirmed_dock_cleared_stays_unknown(self):
        dev = effective({}, descriptor())
        old = {**BASE, "used_ml": 0, "last_reset_source": "dock_cleared",
               "cycle_full_confirmed": False, "refill_full_unconfirmed": True}
        est = sc.estimate_water_state(dev, old, {})
        self.assertIsNone(est["remaining_percent"])
        self.assertEqual(est["state_reason"], "accounting_incomplete")

    def test_ha_restart_during_refill_preserves_assumed_full(self):
        dev = effective({}, descriptor())
        # Before restart: empty alarm persisted in Store
        persisted = run(dev, {**BASE, "used_ml": 3700, "cycle_full_confirmed": True},
                        [dict(dock_err="water_empty"), dict(dock_err="water_empty")])
        self.assertTrue(persisted["water_empty_active"])
        self.assertEqual(persisted["water_anchor_kind"], "empty")
        # After restart: alarm cleared
        after = run(dev, persisted, [dict(dock_err="ok", _gap=120_000)], ts=10_300_000)
        self.assertTrue(after["cycle_assumed_full_after_empty"])
        self.assertEqual(sc.estimate_water_state(dev, after, {})["remaining_percent"], 100)

    def test_not_a_refill_undoes_assumed_full(self):
        dev = effective({}, descriptor())
        state = run(dev, {**BASE, "used_ml": 3700, "cycle_full_confirmed": True}, DOCK_EMPTY_AND_CLEAR)
        self.assertTrue(state["cycle_assumed_full_after_empty"])
        state["used_ml"] = 200
        self.assertTrue(refill.revert_unconfirmed_refill(state))
        self.assertFalse(state.get("cycle_assumed_full_after_empty"))
        self.assertTrue(state["cycle_full_confirmed"])
        # Empty anchor sat at 3800 ml (4000 - 5% residual), plus 200 ml used since = 4000.0
        self.assertEqual(state["used_ml"], 4000.0)

    def test_manual_settings_override_automatic_behavior(self):
        # auto_refill disabled
        dev_off = effective({"refill_settings": {"vacuum.robot": {"auto_refill": False}}}, descriptor())
        state = run(dev_off, {**BASE, "used_ml": 3700, "cycle_full_confirmed": True}, DOCK_EMPTY_AND_CLEAR)
        # With auto_refill disabled, the empty anchor stays at 3800 ml (4000 - 5% residual) and does not reset.
        self.assertEqual(state["used_ml"], 3800.0)
        self.assertFalse(state.get("cycle_assumed_full_after_empty"))
        # full_refill_practice_confirmed enabled -> confirmed, not assumed
        dev_full = effective({"refill_settings": {"vacuum.robot": {"full_refill_practice_confirmed": True}}}, descriptor())
        state_full = run(dev_full, {**BASE, "used_ml": 3700, "cycle_full_confirmed": True}, DOCK_EMPTY_AND_CLEAR)
        self.assertTrue(state_full["cycle_full_confirmed"])
        self.assertFalse(state_full.get("cycle_assumed_full_after_empty"))


class PackageGCardUiTests(unittest.TestCase):
    def test_card_assumed_full_repeatability_and_relative_empty_en_pl_it(self):
        import pathlib
        import subprocess
        root = pathlib.Path(__file__).resolve().parents[1]
        script = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert'), classes = {};
global.HTMLElement = class {
  constructor() { this.tagName = 'HA-VACUUM-WATER-MONITOR'; }
  attachShadow() { this.shadowRoot = { querySelector() { return null; }, querySelectorAll() { return []; }, getElementById() { return null; } }; }
};
global.customElements = { get(n) { return classes[n]; }, define(n, c) { classes[n] = c; } };
global.localStorage = { getItem() { return null; }, setItem() {}, removeItem() {} };
global.window = global;
global.history = { replaceState() {} };
global.location = { pathname: '/' };
global.CustomEvent = class {};
vm.runInThisContext(fs.readFileSync('ha-vacuum-water-monitor.js', 'utf8'));
require('./tests/catalog_preload.cjs')(classes['ha-vacuum-water-monitor']);
const card = new (classes['ha-vacuum-water-monitor'])();
const id = 'vacuum.robot';
card._hass = { states: {} };
card._config = { vacuum_entity: id, variant: 'full' };

// 1. Assumed-full refill after empty alarm in EN/PL/IT
const dFull = { vacuum_entity: id, water_total_ml: 4000, profile_key: 'roborock_qrevo_curv_2_flow' };
const assumedState = {
  initialized: true, used_ml: 1000, last_reset_ts: 1000, last_reset_iso: '2026-12-31T12:00:00+00:00',
  last_reset_source: 'dock_cleared', cycle_full_confirmed: false, refill_full_unconfirmed: true,
  cycle_assumed_full_after_empty: true,
  refill_revert: { ts: 1000, fields: { used_ml: 3800 } },
};
for (const [lang, expectedQ, expectedTag, expectedDiag] of [
  ['en', /assumed full/i, /assumed full/i, /unconfirmed empty-to-empty cycles/i],
  ['pl', /przyjęto pełny/i, /założono pełny/i, /niepotwierdzone cykle od pustego do pustego/i],
  ['it', /presunto pieno/i, /presunto pieno/i, /cicli ripetuti non confermati da vuoto a vuoto/i],
]) {
  card._lang = lang;
  card._healthFor = () => ({
    initialized: true, tracks_water: true, uncertainty_percent: 40,
    uncertainty_source: 'unconfirmed_repeatability', uncertainty_refills: 3,
    refill_assumed_full: true,
  });
  card._serverState = { settings: { configured_devices: [dFull] }, tank_states: { [id]: assumedState } };
  const data = card._calcDeviceData(dFull);
  assert.equal(data.remainingL, 3);
  assert.equal(data.refillAssumedFull, true);
  assert.equal(data.stateReason, 'assumed_full_after_empty');
  const html = card._buildWaterTab(dFull, data);
  assert.match(html, /data-assumed-full/);
  assert.match(html, expectedQ);
  const bs = card._bandSource(dFull, data);
  assert.match(bs.line, expectedTag);
  const diag = card._bandSourceDiagnostic(data);
  assert.match(diag, expectedDiag);
  assert.doesNotMatch(diag, /confirmed by user|potwierdzon.*przez użytkownika|confermat.*dall'utente/i);
}

// 2. Lid-only refill without empty alarm stays unknown with blocking refillQ
card._lang = 'en';
card._healthFor = () => ({ initialized: true, tracks_water: true, uncertainty_percent: 50, uncertainty_source: 'prior', uncertainty_refills: 0 });
const lidState = {
  initialized: true, used_ml: 0, last_reset_ts: 2000, last_reset_source: 'lid',
  cycle_full_confirmed: false, refill_full_unconfirmed: true, cycle_assumed_full_after_empty: false,
};
card._serverState = { settings: { configured_devices: [dFull] }, tank_states: { [id]: lidState } };
const lidData = card._calcDeviceData(dFull);
assert.equal(lidData.remainingL, null);
assert.equal(lidData.refillAssumedFull, false);
assert.match(card._buildRefillConfirm(dFull, lidData), /Refill detected — is the tank full\?/);

// 3. G3 unknown capacity with relative_empty_calibration renders % without guessing ml/L
const dUnk = { vacuum_entity: id, water_total_ml: null, profile_key: 'generic_mop' };
const relState = {
  initialized: true, used_ml: 800, last_reset_ts: 3000, last_reset_source: 'dock_cleared',
  cycle_full_confirmed: false, refill_full_unconfirmed: true, cycle_assumed_full_after_empty: true,
  relative_empty_calibration: { target_units: 2000, samples: 3 },
};
for (const [lang, expectedNote] of [
  ['en', /ml size unknown/i],
  ['pl', /pojemność w ml nieznana/i],
  ['it', /capacità in ml sconosciuta/i],
]) {
  card._lang = lang;
  card._healthFor = () => ({
    initialized: true, tracks_water: true, uncertainty_percent: 40,
    uncertainty_source: 'relative_empty', uncertainty_refills: 3, capacity_ml: null,
  });
  card._serverState = { settings: { configured_devices: [dUnk] }, tank_states: { [id]: relState } };
  const relData = card._calcDeviceData(dUnk);
  assert.ok(!relData.totalMl, 'totalMl must stay unset/0');
  assert.equal(relData.remainingL, null);
  assert.equal(Math.round(relData.percentRemaining), 60);
  const html = card._buildWaterTab(dUnk, relData);
  assert.match(html, /60%/);
  assert.match(card._bandSource(dUnk, relData).line, expectedNote);
  // Compact and tile views show % instead of Unknown/Nieznany
  card._config = { vacuum_entity: id, variant: 'compact' };
  const compactHtml = card._buildWaterTab(dUnk, relData);
  assert.match(compactHtml, /60/);
  assert.doesNotMatch(compactHtml, /Tank state unknown|Stan zbiornika nieznany|Stato del serbatoio sconosciuto/i);
  card._config = { vacuum_entity: id, variant: 'tile' };
  const tileHtml = card._buildWaterTab(dUnk, relData);
  assert.match(tileHtml, /60%/);
  assert.doesNotMatch(tileHtml, /Unknown|Nieznany|Sconosciuto/i);
  card._config = { vacuum_entity: id, variant: 'full' };
  // Info check & unconfirmed_repeatability labels exist in all 3 languages
  assert.ok(card._setupText().info.unknown_capacity_relative);
  assert.ok(card._tankReasonText({ accepted: false, reason: 'unconfirmed_repeatability_learned' }));
  assert.notEqual(card._tankReasonText({ accepted: false, reason: 'unconfirmed_repeatability_held_partial' }),
    lang === 'pl' ? 'nieużyty do kalibracji' : lang === 'it' ? 'non usato per la calibrazione' : 'not used for calibration');
  assert.notEqual(card._tankReasonText({ accepted: false, reason: 'unconfirmed_repeatability_held_topup' }),
    lang === 'pl' ? 'nieużyty do kalibracji' : lang === 'it' ? 'non usato per la calibrazione' : 'not used for calibration');
}

// 4. G3 status, conservative warning, and lid-only guard
card._lang = 'en';
card._healthFor = () => ({ initialized: true, tracks_water: true, uncertainty_percent: 40, uncertainty_source: 'relative_empty', uncertainty_refills: 3, capacity_ml: null });
card._serverState = { settings: { configured_devices: [dUnk] }, tank_states: { [id]: { ...relState, used_ml: 1900 } } };
const critRel = card._calcDeviceData(dUnk);
assert.equal(card._getStatus(critRel, { critical_threshold: 10, warning_threshold: 20 }).label, 'Critical');
assert.ok(critRel.percentWarn < critRel.percentRemaining, 'conservative bound must be stricter than point %');

// G3 lid-only unconfirmed refill stays unknown on card (matching backend)
card._serverState = { settings: { configured_devices: [dUnk] }, tank_states: { [id]: { ...relState, last_reset_source: 'lid', cycle_assumed_full_after_empty: false } } };
const lidRel = card._calcDeviceData(dUnk);
assert.equal(lidRel.percentRemaining, null);

// Singular/plural for n=1 unconfirmed cycle
card._healthFor = () => ({ initialized: true, tracks_water: true, uncertainty_percent: 35, uncertainty_source: 'unconfirmed_repeatability', uncertainty_refills: 1, refill_assumed_full: true });
card._serverState = { settings: { configured_devices: [dFull] }, tank_states: { [id]: assumedState } };
const oneData = card._calcDeviceData(dFull);
assert.match(card._bandSource(dFull, oneData).line, /1 unconfirmed cycle(?!s)/);
assert.doesNotMatch(card._bandSource(dFull, oneData).note, /assumed full.*assumed full/i);
"""
        result = subprocess.run(["node", "-e", script], cwd=root, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
