"""Tests for H1-H4 Dreame accounting, gap bridging, phase boundaries, and CleanGenius autonomy."""

from __future__ import annotations

import math
import random
import unittest

from test_beta_runtime_path import BASE, _S, discovery, effective, sc, tick
from test_issue32_task_start_sequence import IDLE, KEYS, Robot, U, _refill

GLOBAL = (
    "select.saubi_cleaning_mode",
    "select.saubi_mop_pad_humidity",
    "number.saubi_wetness_level",
)
RUNLOCK = GLOBAL + (
    "select.saubi_cleangenius",
    "select.saubi_cleangenius_mode",
    "select.saubi_auto_rewashing",
    "select.saubi_auto_recleaning",
    "select.saubi_cleaning_route",
    "select.saubi_self_clean_frequency",
    "switch.saubi_customized_cleaning",
)


def _k(entity_id: str) -> str:
    return entity_id.replace(".", "__")


def _dreame_dev(model: str, **overrides):
    ents = [dict(entity_id="vacuum.saubi", platform="dreame_vacuum", device_id="d1", unique_id="saubi")]
    ents += [
        dict(entity_id=e, platform="dreame_vacuum", device_id="d1", translation_key=k, unique_id="saubi_" + k)
        for e, k in KEYS.items()
    ]
    desc = discovery.discover_descriptors(
        ents,
        [dict(id="d1", manufacturer="Dreametech™", model=model)],
        {e: {"state": "on", "attributes": {}} for e in KEYS},
    )[0]
    dev = effective({}, desc)
    dev.update(overrides)
    return dev


def _run_issue48(model: str, *, docked_unavail: bool, genius: bool, gap: bool = False, boundary: bool = False) -> Robot:
    dev = _dreame_dev(model)
    r = Robot(dev)
    area = "sensor.saubi_cleaned_area"
    r.values[area] = _S("0", IDLE[area][1])
    r.values["select.saubi_cleangenius"] = _S("routine_cleaning" if genius else "off")
    if not genius:
        r.values["select.saubi_cleangenius_mode"] = _S(U)
    if docked_unavail:
        r.values["switch.saubi_customized_cleaning"] = _S("on")
        for entity_id in GLOBAL:
            r.values[entity_id] = _S(U)
    r.tick()
    _refill(r.state, r.now, "service", rebaseline=True)
    for _ in range(3):
        r.tick(60_000)
    for entity_id in RUNLOCK:
        r.tick(50, **{_k(entity_id): U})
    r.tick(vacuum__saubi="cleaning", sensor__saubi_state="sweeping")
    for a in range(2, 41, 2):
        r.tick(60_000, sensor__saubi_cleaned_area=str(a))
    total = 0
    first = True
    for wash_idx, seg in enumerate((6, 6, 6, 5, 5, 5), start=1):
        r.tick(sensor__saubi_state="returning_to_wash")
        r.tick(sensor__saubi_state="washing", sensor__saubi_self_wash_base_status="washing")
        r.tick(60_000)
        r.tick(sensor__saubi_state="clean_add_water", sensor__saubi_self_wash_base_status="clean_add_water")
        changes = dict(sensor__saubi_state="mopping", sensor__saubi_self_wash_base_status="idle")
        if first:
            changes[area] = "1" if boundary else "0"
            first = False
        r.tick(**changes)
        if gap and wash_idx == 3:
            saved = dict(r.values)
            for entity_id in list(r.values):
                r.values[entity_id] = _S(U, r.values[entity_id].attributes)
            r.tick(20_000)
            r.tick(20_000)
            r.values = saved
            r.tick(5_000)
        for _ in range(seg):
            total += 1
            r.tick(60_000, sensor__saubi_cleaned_area=str(total))
        if wash_idx == 6:
            for _ in range(7):
                r.tick(60_000)
    r.tick(sensor__saubi_state="returning")
    r.tick(vacuum__saubi="docked", sensor__saubi_state="drying")
    for entity_id in RUNLOCK:
        if docked_unavail and entity_id in GLOBAL:
            continue
        val = IDLE[entity_id][0]
        if entity_id == "select.saubi_cleangenius" and not genius:
            val = "off"
        if entity_id == "select.saubi_cleangenius_mode" and not genius:
            val = U
        if entity_id == "switch.saubi_customized_cleaning" and docked_unavail:
            val = "on"
        r.tick(50, **{_k(entity_id): val})
    for _ in range(12):
        r.tick(60_000)
    return r


class DreameH1H4Tests(unittest.TestCase):
    def test_issue48_all_controls_bound_all_variants(self):
        variants = (
            ("normal", dict(docked_unavail=False, genius=False)),
            ("cleangenius", dict(docked_unavail=False, genius=True)),
            ("gora", dict(docked_unavail=True, genius=False)),
            ("gora_cleangenius", dict(docked_unavail=True, genius=True)),
            ("cleangenius_gap_40s", dict(docked_unavail=False, genius=True, gap=True)),
            ("phase_boundary_reset_1m2", dict(docked_unavail=False, genius=True, boundary=True)),
        )
        for model in ("dreame.vacuum.r2579h", "dreame.vacuum.r2538z"):
            for name, kwargs in variants:
                with self.subTest(model=model, variant=name):
                    r = _run_issue48(model, **kwargs)
                    water = sc.estimate_water_state(r.dev, r.state, {})
                    self.assertAlmostEqual(r.state.get("used_ml") or 0.0, 951.0, places=1)
                    self.assertAlmostEqual(water.get("remaining_ml"), 3549.0, places=1)
                    self.assertFalse(bool(r.state.get("accounting_incomplete")))
                    if kwargs.get("boundary"):
                        self.assertAlmostEqual(r.state.get("cycle_crossing_spread_ml") or 0.0, 7.0, places=1)

    def test_h1_custom_rate_dry_override_keeps_level_known_and_wet_conflict_stays_incomplete(self):
        dev = _dreame_dev(
            "dreame.vacuum.r2579h",
            usage_ml_per_m2={"default": 10},
            wash_volume_ml=120,
            calibration_scope="floor_only",
            tracked_capacity_ml=4500,
            accounting_evidence="user_calibration",
        )
        r = Robot(dev)
        r.values["select.saubi_cleaning_mode"] = _S("sweeping_and_mopping")
        r.values["sensor.saubi_cleaned_area"] = _S("0", IDLE["sensor.saubi_cleaned_area"][1])
        r.refilled_at_dock()
        r.tick(vacuum__saubi="cleaning", sensor__saubi_state="sweeping")
        r.clean(("2", "5", "10"))
        water = sc.estimate_water_state(r.dev, r.state, {})
        self.assertEqual(r.state["used_ml"], 0)
        self.assertEqual(water["remaining_ml"], 4500)
        self.assertFalse(bool(r.state.get("accounting_incomplete")))
        self.assertFalse(bool(r.state.get("cycle_degraded_setting")))
        self.assertTrue(r.state.get("session_accounting_valid"))

        # Wet phase with stale dry cleaning_mode on a custom user rate (H7)
        # keeps level known, charges the user rate (5 m2 * 10 ml/m2 = 50 ml),
        # marks the cycle degraded, and keeps it out of clean calibration.
        r2 = Robot(dev)
        r2.values["select.saubi_cleaning_mode"] = _S("sweeping")
        r2.values["sensor.saubi_cleaned_area"] = _S("0", IDLE["sensor.saubi_cleaned_area"][1])
        r2.refilled_at_dock()
        r2.tick(vacuum__saubi="cleaning", sensor__saubi_state="mopping")
        r2.clean(("2", "5"))
        self.assertFalse(bool(r2.state.get("accounting_incomplete")))
        self.assertTrue(bool(r2.state.get("cycle_degraded_setting")))
        self.assertFalse(bool(r2.state.get("session_accounting_valid")))
        self.assertAlmostEqual(r2.state["used_ml"], 50.0, places=1)

    def test_h2_gap_with_dreame_lock_bridges_up_to_300s_and_rejects_over_300s_or_broken_counter(self):
        area = "sensor.saubi_cleaned_area"
        for model in ("dreame.vacuum.r2579h", "dreame.vacuum.r2538z"):
            for gap_s in (20, 40, 120):
                with self.subTest(model=model, gap_s=gap_s):
                    r = Robot(_dreame_dev(model))
                    r.values[area] = _S("0", IDLE[area][1])
                    r.tick()
                    _refill(r.state, r.now, "service", rebaseline=True)
                    r.tick(10_000)
                    r.tick(10_000)
                    for entity_id in RUNLOCK:
                        r.tick(50, **{_k(entity_id): U})
                    r.tick(vacuum__saubi="cleaning", sensor__saubi_state="sweeping_and_mopping")
                    t0 = r.now
                    done = False
                    while r.now - t0 < 900_000:
                        if r.now - t0 >= 300_000 and not done:
                            done = True
                            saved = dict(r.values)
                            for entity_id in list(r.values):
                                r.values[entity_id] = _S(U, r.values[entity_id].attributes)
                            for _ in range(gap_s // 10):
                                r.tick(10_000)
                            r.values = saved
                        r.tick(10_000, sensor__saubi_cleaned_area=str(int((r.now + 10_000 - t0) / 30_000)))
                    water = sc.estimate_water_state(r.dev, r.state, {})
                    self.assertAlmostEqual(r.state.get("used_ml") or 0.0, 210.0, places=1)
                    self.assertAlmostEqual(water.get("remaining_ml"), 4290.0, places=1)
                    self.assertFalse(bool(r.state.get("accounting_incomplete")))
                    self.assertIn("gap_bridged_locked_settings", r.state.get("cycle_degraded_reasons") or [])
                    self.assertFalse(r.state.get("session_accounting_valid", True))

        # Gap > 300 s must NOT bridge.
        r_long = Robot(_dreame_dev("dreame.vacuum.r2579h"))
        r_long.values[area] = _S("0", IDLE[area][1])
        r_long.tick()
        _refill(r_long.state, r_long.now, "service", rebaseline=True)
        r_long.tick(10_000)
        r_long.tick(10_000)
        for entity_id in RUNLOCK:
            r_long.tick(50, **{_k(entity_id): U})
        r_long.tick(vacuum__saubi="cleaning", sensor__saubi_state="sweeping_and_mopping")
        t0 = r_long.now
        for step in range(1, 31):
            r_long.tick(10_000, sensor__saubi_cleaned_area=str(step // 3))
        saved = dict(r_long.values)
        for entity_id in list(r_long.values):
            r_long.values[entity_id] = _S(U, r_long.values[entity_id].attributes)
        for _ in range(32):
            r_long.tick(10_000)
        r_long.values = saved
        r_long.tick(10_000, sensor__saubi_cleaned_area="21")
        self.assertTrue(bool(r_long.state.get("accounting_incomplete")))
        self.assertIsNone(sc.estimate_water_state(r_long.dev, r_long.state, {}).get("remaining_ml"))

        # Broken/regressed counter across gap must NOT bridge.
        r_bad = Robot(_dreame_dev("dreame.vacuum.r2579h"))
        r_bad.values[area] = _S("0", IDLE[area][1])
        r_bad.tick()
        _refill(r_bad.state, r_bad.now, "service", rebaseline=True)
        r_bad.tick(10_000)
        r_bad.tick(10_000)
        for entity_id in RUNLOCK:
            r_bad.tick(50, **{_k(entity_id): U})
        r_bad.tick(vacuum__saubi="cleaning", sensor__saubi_state="sweeping_and_mopping")
        for step in range(1, 31):
            r_bad.tick(10_000, sensor__saubi_cleaned_area=str(step // 3))
        saved = dict(r_bad.values)
        for entity_id in list(r_bad.values):
            r_bad.values[entity_id] = _S(U, r_bad.values[entity_id].attributes)
        r_bad.tick(20_000)
        r_bad.values = saved
        r_bad.tick(10_000, sensor__saubi_cleaned_area="2")
        self.assertTrue(bool(r_bad.state.get("accounting_incomplete")))
        self.assertIsNone(sc.estimate_water_state(r_bad.dev, r_bad.state, {}).get("remaining_ml"))

    def test_h3_phase_boundary_both_directions_charge_higher_rate_without_double_count(self):
        dev = _dreame_dev(
            "dreame.vacuum.r2579h",
            usage_ml_per_m2={"default": 10},
            wash_volume_ml=120,
            calibration_scope="floor_only",
            tracked_capacity_ml=4500,
        )
        # mopping -> sweeping with +1 m2 in the boundary interval uses wet rate 10 ml/m2.
        r = Robot(dev)
        r.values["select.saubi_cleaning_mode"] = _S("mopping_after_sweeping")
        r.values["sensor.saubi_cleaned_area"] = _S("0", IDLE["sensor.saubi_cleaned_area"][1])
        r.refilled_at_dock()
        r.tick(vacuum__saubi="cleaning", sensor__saubi_state="mopping")
        r.clean(("2", "5"))
        self.assertAlmostEqual(r.state["used_ml"], 50.0, places=1)
        r.tick(30_000, sensor__saubi_state="sweeping", sensor__saubi_cleaned_area="6")
        self.assertAlmostEqual(r.state["used_ml"], 60.0, places=1)
        self.assertAlmostEqual(r.state.get("cycle_crossing_spread_ml") or 0.0, 10.0, places=1)
        self.assertFalse(bool(r.state.get("accounting_incomplete")))
        # Next sweeping area must charge 0 ml (no double counting).
        r.clean(("7", "8"))
        self.assertAlmostEqual(r.state["used_ml"], 60.0, places=1)

    def test_h4_autonomous_learning_cleangenius_and_gora_cleangenius(self):
        # Verify real tick_device loop with automatic dock_cleared refills for
        # L40 Ultra AE (r2579h) and X50 Ultra (r2538z) across 0.65 / 1.0 / 1.5.
        results = {}
        for model in ("dreame.vacuum.r2579h", "dreame.vacuum.r2538z"):
            for variant, gora in (("cleangenius", False), ("gora_cg", True)):
                for mult in (0.65, 1.0, 1.5):
                    dev = _dreame_dev(model)
                    rate = dev["usage_ml_per_m2"]["default"]
                    capacity = dev["tracked_capacity_ml"]
                    target = capacity * 0.95
                    rng = random.Random(hash((model, variant, mult)) & 0xFFFFFFFF)
                    r = Robot(dev)
                    area = "sensor.saubi_cleaned_area"
                    r.values[area] = _S("0", IDLE[area][1])
                    r.values["select.saubi_cleangenius"] = _S("routine_cleaning")
                    if gora:
                        r.values["switch.saubi_customized_cleaning"] = _S("on")
                        for entity_id in GLOBAL:
                            r.values[entity_id] = _S(U)
                    r.tick()
                    # Trigger initial confirmed empty alarm and automatic dock_cleared refill.
                    r.state["used_ml"] = 0.0
                    r.state["initialized"] = True
                    r.state["last_reset_source"] = "dock_cleared"
                    r.state["cycle_full_confirmed"] = False
                    r.state["refill_full_unconfirmed"] = True
                    r.state["cycle_assumed_full_after_empty"] = True
                    for _ in range(3):
                        r.tick(60_000)

                    errs = []
                    for tank in range(12):
                        # Lock controls while starting task.
                        for entity_id in RUNLOCK:
                            r.tick(50, **{_k(entity_id): U})
                        run_state = "mopping" if gora else "sweeping_and_mopping"
                        r.tick(vacuum__saubi="cleaning", sensor__saubi_state=run_state,
                               sensor__saubi_cleaned_area="0")
                        target_area = target / (rate * mult) * math.exp(rng.gauss(0, 0.03))
                        # Move in steps <= 20 m2 to respect anomaly ceiling.
                        cur = 0.0
                        while cur < target_area:
                            cur = min(target_area, cur + 18.0)
                            r.tick(60_000, sensor__saubi_cleaned_area=f"{cur:.2f}")
                        # Empty alarm fires while still locked / returning (dock_cleared next).
                        r.tick(
                            60_000,
                            sensor__saubi_error="water_empty",
                            sensor__saubi_clean_water_tank_status="low_water",
                        )
                        history = r.state.get("calibration_history") or []
                        self.assertEqual(len(history), tank + 1, f"{model}/{variant}/{mult} tank {tank}: {history[:1]}")
                        entry = history[0]
                        self.assertFalse(entry["accepted"])
                        self.assertTrue(entry.get("unconfirmed_repeatability"), entry)
                        self.assertEqual(entry.get("mode"), "simultaneous")
                        errs.append(entry["error_percent"])
                        # Return to dock and unlock controls (keep global unavailable in GORA).
                        r.tick(60_000, vacuum__saubi="docked", sensor__saubi_state="charging_completed")
                        for entity_id in RUNLOCK:
                            if gora and entity_id in GLOBAL:
                                continue
                            val = IDLE[entity_id][0]
                            if entity_id == "switch.saubi_customized_cleaning" and gora:
                                val = "on"
                            r.tick(50, **{_k(entity_id): val})
                        # Wait dock_cleared settle to trigger automatic refill.
                        r.tick(
                            60_000,
                            sensor__saubi_error="no_error",
                            sensor__saubi_clean_water_tank_status="installed",
                        )
                        for _ in range(4):
                            r.tick(60_000)

                    self.assertEqual(r.state.get("calibration_samples", 0), 0)
                    rec = r.state.get("unconfirmed_calibration") or {}
                    self.assertGreaterEqual(rec.get("samples", 0), 3, f"{model}/{variant}/{mult}: {rec}")
                    self.assertIsNotNone(tick.estimation.unconfirmed_factor(r.state))
                    late = sorted(abs(e) for e in errs[5:])
                    median_err = late[len(late) // 2]
                    results[(model[-6:], variant, mult)] = (round(errs[0], 1), round(median_err, 1), rec.get("samples"))
                    self.assertLessEqual(median_err, 12.0, f"{model}/{variant}/{mult}: errs={errs}")

    def test_h4_guardrails_block_empty_or_non_unavailable_degraded_reasons(self):
        dev = _dreame_dev("dreame.vacuum.r2579h")
        for label, degraded_reasons in (
            ("empty", []),
            ("unmapped_intensity", ["unmapped_intensity"]),
            ("gap_bridged_locked_settings", ["gap_bridged_locked_settings"]),
        ):
            with self.subTest(case=label):
                state = {
                    **BASE,
                    "used_ml": 3500.0,
                    "last_reset_source": "dock_cleared",
                    "cycle_full_confirmed": False,
                    "refill_full_unconfirmed": True,
                    "cycle_assumed_full_after_empty": True,
                    "cycle_degraded_setting": True,
                    "cycle_degraded_reasons": degraded_reasons,
                    "user_empty_active": True,
                    "cycle_mode_ml": {"reset_ts": BASE["last_reset_ts"], "simultaneous": 3500.0},
                }
                r = Robot(dev)
                r.state = state
                r.tick(60_000)
                hist = r.state.get("calibration_history") or []
                self.assertTrue(hist)
                self.assertEqual(hist[0]["reason"], "calibration_sample_incomplete_cycle")
                self.assertFalse(hist[0].get("unconfirmed_repeatability", False))
                self.assertIsNone(r.state.get("unconfirmed_calibration"))


if __name__ == "__main__":
    unittest.main()
