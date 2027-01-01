"""Tests for learned-rate protection across catalog updates and 2x-off learning simulation."""

from __future__ import annotations

import math
import random
import unittest

from test_beta_runtime_path import BASE, _S, discovery, effective, sc, tick
from test_issue32_task_start_sequence import IDLE, KEYS, Robot, U


def _roborock_dev(model: str = "roborock.vacuum.a144", **overrides):
    ents = [dict(entity_id="vacuum.r", platform="roborock", device_id="d1", unique_id="r")]
    ents += [
        dict(entity_id="sensor.r_area", platform="roborock", device_id="d1", translation_key="cleaning_area", unique_id="r_area"),
        dict(entity_id="sensor.r_dock_error", platform="roborock", device_id="d1", translation_key="dock_error", unique_id="r_de"),
        dict(entity_id="select.r_mop_mode", platform="roborock", device_id="d1", translation_key="mop_mode", unique_id="r_mm"),
        dict(entity_id="select.r_mop_intensity", platform="roborock", device_id="d1", translation_key="mop_intensity", unique_id="r_mi"),
    ]
    desc = discovery.discover_descriptors(
        ents,
        [dict(id="d1", manufacturer="Roborock", model=model)],
        {
            "sensor.r_area": {"state": "0", "attributes": {"unit_of_measurement": "m²"}},
            "sensor.r_dock_error": {"state": "ok", "attributes": {}},
            "select.r_mop_mode": {"state": "standard", "attributes": {}},
            "select.r_mop_intensity": {"state": "medium", "attributes": {}},
        },
    )[0]
    dev = effective({}, desc)
    dev.update(overrides)
    return dev


class CatalogLearnedGuardTests(unittest.TestCase):
    def test_estimate_schema_accepts_uncertainty_percent_and_rejects_invalid(self):
        est_ok = {
            "basis": "review_measured",
            "usage_ml_per_m2": {"default": 8.0},
            "wash_volume_ml": 120.0,
            "uncertainty_percent": 50,
            "sources": ["https://example.com/review"],
        }
        self.assertIsNone(tick.estimation.validate_estimate("test_model", est_ok))
        resolved = tick.estimation.estimate_for_record({"mop_system": "rotating_pads", "estimate": est_ok})
        self.assertEqual(resolved["uncertainty_percent"], 50)

        for bad in (10, 105, True, "50"):
            err = tick.estimation.validate_estimate("test_model", {**est_ok, "uncertainty_percent": bad})
            self.assertIsNotNone(err, f"expected rejection for {bad!r}")

    def test_unlearned_robot_adopts_new_catalog_rate(self):
        dev_new = _roborock_dev(
            estimate_basis="review_measured",
            usage_ml_per_m2={"default": 12.0, "standard": 12.0},
            wash_volume_ml=180.0,
            uncertainty_percent=50,
        )
        state = {"used_ml": 0.0, "calibration_samples": 0, "calibration_factor": 1.0}
        guarded, created = tick.estimation.apply_learned_base_rate_guard(dev_new, state)
        self.assertFalse(created)
        self.assertEqual(guarded["usage_ml_per_m2"]["default"], 12.0)
        self.assertEqual(guarded["wash_volume_ml"], 180.0)
        self.assertEqual(guarded["uncertainty_percent"], 50)

    def test_518_confirmed_learned_robot_and_s8_keep_exact_ml_factor_and_band(self):
        # S8 MaxV Ultra: explicit owner_device rates, factor 1.4175, 6 confirmed samples.
        # Guard must preserve owner_device rates (NEVER downgrade to class_prior).
        owner_rates = {"fast": 4, "standard": 6, "deep": 9, "deep_plus": 11, "default": 6}
        s8_catalog = {
            "vacuum_entity": "vacuum.s8",
            "profile_key": "roborock_s8" + "_maxv_ultra",
            "mop_system": "pad",
            "accounting_evidence": tick.estimation.LABELED_ESTIMATE,
            "estimate_basis": "owner_device",
            "usage_ml_per_m2": dict(owner_rates),
            "wash_volume_ml": 150,
            "intensity_factor": {"low": 0.7, "medium": 1.0, "high": 1.3, "extreme": 1.5, "default": 1.0},
            "rate_signal": "mop_mode",
            "uncertainty_percent": 20,
            "tracked_reservoir": "dock_clean",
            "tracked_capacity_ml": 4000.0,
        }
        state = {
            "used_ml": 420.0,
            "calibration_factor": 1.4175,
            "calibration_samples": 6,
            "calibration_log_factors": [math.log(1.4175)] * 6,
            "estimator_residuals": {"simultaneous": [5.0, -4.0, 3.0], "sequential": []},
        }
        guarded, created = tick.estimation.apply_learned_base_rate_guard(s8_catalog, state)
        self.assertTrue(created)
        self.assertEqual(guarded["usage_ml_per_m2"], owner_rates)
        self.assertEqual(guarded["wash_volume_ml"], 150)
        self.assertEqual(guarded["estimate_basis"], "owner_device")
        self.assertEqual(guarded["uncertainty_percent"], 20)
        self.assertEqual(state["calibration_factor"], 1.4175)
        self.assertEqual(state["calibration_samples"], 6)
        self.assertEqual(state["used_ml"], 420.0)

        # Persist snapshot and simulate a future catalog update with completely different rates.
        state["learned_base_rates"] = {
            "usage_ml_per_m2": dict(guarded["usage_ml_per_m2"]),
            "wash_volume_ml": guarded["wash_volume_ml"],
            "intensity_factor": dict(guarded["intensity_factor"]),
            "rate_signal": guarded["rate_signal"],
            "estimate_basis": guarded["estimate_basis"],
            "uncertainty_percent": guarded["uncertainty_percent"],
            "profile_key": guarded["profile_key"],
        }
        s8_v3 = {**s8_catalog, "usage_ml_per_m2": {"default": 20.0}, "wash_volume_ml": 400.0}
        guarded2, created2 = tick.estimation.apply_learned_base_rate_guard(s8_v3, state)
        self.assertFalse(created2)
        self.assertEqual(guarded2["usage_ml_per_m2"], owner_rates)
        self.assertEqual(guarded2["wash_volume_ml"], 150)

    def test_automatic_unconfirmed_learned_robot_is_protected(self):
        dev = _roborock_dev(
            estimate_basis="review_measured",
            usage_ml_per_m2={"default": 14.0, "standard": 14.0},
            wash_volume_ml=240.0,
            uncertainty_percent=50,
        )
        state = {
            "calibration_samples": 0,
            "calibration_factor": 1.0,
            "unconfirmed_calibration": {"samples": 4, "factor": 0.85, "log_factors": [math.log(0.85)] * 4},
        }
        guarded, created = tick.estimation.apply_learned_base_rate_guard(dev, state)
        self.assertTrue(created)
        self.assertEqual(guarded["usage_ml_per_m2"], {"default": 14.0, "standard": 14.0})
        self.assertEqual(guarded["wash_volume_ml"], 240.0)

    def test_user_rate_overrides_guard(self):
        dev = _roborock_dev(
            accounting_evidence="user_calibration",
            usage_ml_per_m2={"default": 9.5},
            wash_volume_ml=110.0,
        )
        state = {
            "calibration_samples": 6,
            "calibration_factor": 1.4,
            "learned_base_rates": {"usage_ml_per_m2": {"default": 6.0}, "wash_volume_ml": 150.0},
        }
        guarded, created = tick.estimation.apply_learned_base_rate_guard(dev, state)
        self.assertFalse(created)
        self.assertEqual(guarded["usage_ml_per_m2"], {"default": 9.5})
        self.assertEqual(guarded["wash_volume_ml"], 110.0)

    def test_network_rate_2x_wrong_up_and_down_still_learns_via_tick_device(self):
        for mult in (0.5, 2.0):
            with self.subTest(mult=mult):
                dev = _roborock_dev(
                    estimate_basis="review_measured",
                    usage_ml_per_m2={"fast": 5.0, "standard": 7.0, "deep": 10.0, "deep_plus": 12.0, "default": 7.0},
                    wash_volume_ml=120.0,
                    uncertainty_percent=50,
                )
                cap = dev["tracked_capacity_ml"]
                target = cap * 0.95
                rate = dev["usage_ml_per_m2"]["standard"]
                rng = random.Random(42 if mult < 1 else 43)
                # Drive through real tick_device using a minimal state helper.
                state = {"initialized": True, "used_ml": 0.0, "last_reset_ts": 10_000_000,
                         "last_reset_source": "dock_cleared", "cycle_full_confirmed": False,
                         "refill_full_unconfirmed": True, "cycle_assumed_full_after_empty": True}
                now = 10_000_000

                class _SObj:
                    def __init__(self, st, attrs=None):
                        self.state = str(st)
                        self.attributes = dict(attrs or {})

                class _H:
                    def __init__(self):
                        self.states = _St({})

                class _St(dict):
                    def get(self, k, d=None):
                        return super().get(k, d)

                hass = _H()
                errs = []
                for tank in range(14):
                    target_area = target / (rate * mult) * math.exp(rng.gauss(0, 0.03))
                    area = 0.0
                    hass.states = _St({
                        "vacuum.r": _SObj("cleaning", {"status": "mopping"}),
                        "sensor.r_area": _SObj("0", {"unit_of_measurement": "m²"}),
                        "sensor.r_dock_error": _SObj("ok"),
                        "select.r_mop_mode": _SObj("standard"),
                        "select.r_mop_intensity": _SObj("medium"),
                    })
                    now += 60_000
                    state, _ = tick.tick_device(hass, dev, state, now_ts=now)
                    while area < target_area:
                        area = min(target_area, area + 18.0)
                        now += 60_000
                        hass.states["sensor.r_area"] = _SObj(f"{area:.2f}", {"unit_of_measurement": "m²"})
                        state, _ = tick.tick_device(hass, dev, state, now_ts=now)
                    now += 60_000
                    hass.states["sensor.r_dock_error"] = _SObj("water_empty")
                    state, _ = tick.tick_device(hass, dev, state, now_ts=now)
                    hist = state.get("calibration_history") or []
                    self.assertEqual(len(hist), min(tank + 1, 12), f"mult={mult} tank={tank}")
                    errs.append(abs(hist[0]["error_percent"]))
                    now += 60_000
                    hass.states["vacuum.r"] = _SObj("docked", {"status": "charging_completed"})
                    hass.states["sensor.r_dock_error"] = _SObj("ok")
                    state, _ = tick.tick_device(hass, dev, state, now_ts=now)
                    for _ in range(4):
                        now += 60_000
                        state, _ = tick.tick_device(hass, dev, state, now_ts=now)

                self.assertIsNotNone(tick.estimation.unconfirmed_factor(state))
                self.assertIsInstance(state.get("learned_base_rates"), dict)
                late = sorted(errs[8:])
                med_late = late[len(late) // 2]
                self.assertLess(med_late, errs[0] * 0.3, f"mult={mult}: errs={errs}")
                self.assertLessEqual(med_late, 10.0, f"mult={mult}: errs={errs}")

    def test_j1_every_profile_and_model_id_preserves_learned_ml_and_band_from_518(self):
        import json
        from pathlib import Path

        # Load exact v5.18.0 catalog from bundled fixture (no git history required).
        fixture_518 = Path(__file__).resolve().parent / "fixtures" / "v518_model_profiles.json"
        cat_518 = json.loads(fixture_518.read_text(encoding="utf-8"))["profiles"]
        from vwmruntimepkg import profiles as vwm_profiles
        cat_cur = vwm_profiles.CATALOG

        checked = 0
        for pkey, rec in sorted(cat_cur.items()):
            maker = rec["manufacturer"]
            mids = list(rec.get("model_ids") or [])
            candidates = mids if mids else [rec.get("model") or pkey]
            for mid in candidates:
                raw_dev = {
                    "vacuum_entity": "vacuum.j1",
                    "manufacturer": maker,
                    "model_id": mid,
                    "model": mid if mids else (rec.get("model") or mid),
                    "area_sensor": "sensor.j1_area",
                    "mop_mode_entity": "select.j1_mode",
                    "mop_intensity_entity": "select.j1_int",
                    "dock_error_sensor": "sensor.j1_de",
                }
                # Resolve on v5.18.0 catalog vs current catalog.
                saved_catalog = vp_mod = vwm_profiles.CATALOG
                vwm_profiles.CATALOG = cat_518
                try:
                    dev_old = effective({}, dict(raw_dev))
                finally:
                    vwm_profiles.CATALOG = saved_catalog
                dev_new = effective({}, dict(raw_dev))

                state_old = {
                    **BASE,
                    "used_ml": 0.0,
                    "last_area": 0,
                    "last_reset_ts": 1000,
                    "cycle_full_confirmed": True,
                    "calibration_factor": 1.4175,
                    "calibration_samples": 6,
                }
                state_new = dict(state_old)
                steps = [
                    dict(status="cleaning", vac="cleaning", area="0", intensity="medium"),
                    dict(status="cleaning", vac="cleaning", area="10", intensity="high"),
                    dict(status="cleaning", vac="cleaning", area="22", intensity="low"),
                    dict(area="22"),
                ]
                out_old = tick.tick_device  # keep reference warm
                del out_old
                from test_beta_runtime_path import run

                st_old = run(dev_old, state_old, steps)
                st_new = run(dev_new, state_new, steps)
                est_old = sc.estimate_water_state(dev_old, st_old, {})
                est_new = sc.estimate_water_state(dev_new, st_new, {})
                self.assertAlmostEqual(
                    st_new["used_ml"], st_old["used_ml"], places=2,
                    msg=f"used_ml mismatch for {pkey} model_id={mid!r}: {st_new['used_ml']} != {st_old['used_ml']}",
                )
                self.assertEqual(
                    est_new["remaining_ml"], est_old["remaining_ml"],
                    msg=f"remaining_ml mismatch for {pkey} model_id={mid!r}",
                )
                self.assertEqual(
                    est_new["uncertainty_percent"], est_old["uncertainty_percent"],
                    msg=f"uncertainty mismatch for {pkey} model_id={mid!r}",
                )
                checked += 1
        self.assertGreaterEqual(checked, 180)

    def test_j1_profile_key_change_keeps_learned_base_rates(self):
        state = {
            "calibration_factor": 1.35,
            "calibration_samples": 5,
            "learned_base_rates": {
                "usage_ml_per_m2": {"default": 7.0},
                "wash_volume_ml": 120.0,
                "intensity_factor": {"low": 0.7, "medium": 1.0, "high": 1.3, "extreme": 1.5, "default": 1.0},
                "rate_signal": "mop_mode",
                "estimate_basis": "generic_prior",
                "uncertainty_percent": 65,
                "mop_system": "unknown",
                "profile_key": "old_profile_key",
            },
        }
        new_dev = _roborock_dev(
            model="roborock.vacuum.a70",
            estimate_basis="family_transfer",
            usage_ml_per_m2={"fast": 4.0, "standard": 6.0, "deep": 9.0, "deep_plus": 11.0, "default": 6.0},
            wash_volume_ml=150.0,
            uncertainty_percent=35,
        )
        guarded, created = tick.estimation.apply_learned_base_rate_guard(new_dev, state)
        self.assertFalse(created)
        self.assertEqual(guarded["usage_ml_per_m2"], {"default": 7.0})
        self.assertEqual(guarded["wash_volume_ml"], 120.0)
        self.assertEqual(guarded["estimate_basis"], "generic_prior")
        self.assertEqual(guarded["uncertainty_percent"], 65)

    def test_j1_unlearned_a70_still_gets_new_profile(self):
        dev = _roborock_dev(model="roborock.vacuum.a70")
        self.assertEqual(dev["profile_key"], "roborock_s8_pro_ultra")
        self.assertEqual(dev["usage_ml_per_m2"]["standard"], 6.0)
        self.assertEqual(dev["wash_volume_ml"], 150.0)
        guarded, created = tick.estimation.apply_learned_base_rate_guard(
            dev, {"calibration_samples": 0, "calibration_factor": 1.0}
        )
        self.assertFalse(created)
        self.assertEqual(guarded["usage_ml_per_m2"]["standard"], 6.0)

    def test_k1_real_v518_learned_fixtures_preserve_learning_across_all_brands_and_two_upgrades(self):
        import copy
        import gzip
        import json
        from pathlib import Path
        from test_beta_runtime_path import SIGNALS, hass

        fixture_path = Path(__file__).resolve().parent / "fixtures" / "v518_learned_states.json.gz"
        with gzip.open(fixture_path, "rt", encoding="utf-8") as fh:
            records = json.load(fh)
        self.assertGreaterEqual(len(records), 30)

        def mk_dev(plat, man, mid, model, cap, user):
            ents = [{"entity_id": "vacuum.robot", "platform": plat, "unique_id": "v1", "device_id": "d1"}]
            ents += [{"entity_id": e, "platform": plat, "unique_id": e, "device_id": "d1", "translation_key": k} for e, k in SIGNALS.items()]
            devs = [{"id": "d1", "manufacturer": man, "model_id": mid, "model": model}]
            desc = discovery.discover_descriptors(ents, devs, {e["entity_id"]: {"state": "1", "attributes": {}} for e in ents})[0]
            s = {}
            authored = ["vacuum_entity", "tracked_reservoir", "water_anchor_reservoir", "refill_on_clear", "full_refill_practice_confirmed"]
            cfg = {"vacuum_entity": "vacuum.robot", "tracked_reservoir": "dock_clean", "water_anchor_reservoir": "dock_clean", "refill_on_clear": True, "full_refill_practice_confirmed": True}
            if plat != "roborock":
                sig_by_k = {v: k for k, v in SIGNALS.items()}
                for cfg_key, tk in (("area_sensor", "cleaning_area"), ("dock_error_sensor", "dock_error"), ("mop_mode_entity", "mop_mode"), ("mop_intensity_entity", "mop_intensity")):
                    if tk in sig_by_k:
                        cfg[cfg_key] = sig_by_k[tk]
                        authored.append(cfg_key)
            if cap is not None:
                cfg["tracked_capacity_ml"] = cap
                authored.append("tracked_capacity_ml")
            cfg["config_provenance"] = {"authored_fields": authored}
            s["configured_devices"] = [cfg]
            if user:
                s["custom_calibration"] = {"entity:vacuum.robot": {"usage_ml_per_m2": {"default": 8.0}, "calibration_scope": "floor_only"}}
            d = effective(s, desc)
            d["full_refill_practice_confirmed"] = True
            return d, s

        learned_checked = 0
        for r in records:
            if not (r["state"].get("calibration_samples") or 0):
                continue
            d, s = mk_dev(r["plat"], r["man"], r["mid"], r["model"], r["cap"], r["user"])
            st = copy.deepcopy(r["state"])
            ts = r["ts"]
            got = []
            for lv in ("high", "low", "medium"):
                ts += 60_000
                st, _ = tick.tick_device(hass(area="0", intensity=lv), d, st, now_ts=ts)
                for a in (10, 20, 30):
                    ts += 60_000
                    st, _ = tick.tick_device(hass(area=str(a), intensity=lv, status="cleaning", vac="cleaning"), d, st, now_ts=ts)
                ts += 60_000
                st, _ = tick.tick_device(hass(area="30", intensity=lv, status="washing_the_mop", vac="docked"), d, st, now_ts=ts)
                ts += 60_000
                st, _ = tick.tick_device(hass(area="30", intensity=lv), d, st, now_ts=ts)
                est = sc.estimate_water_state(d, st, s)
                got.append([lv, st.get("used_ml"), est.get("remaining_ml"), est.get("uncertainty_percent"), st.get("calibration_factor"), st.get("calibration_samples"), st.get("calibration_basis")])
            self.assertEqual(got, r["expected_v518"], f"Mismatch for {r['man']} {r['mid']} user={r['user']}")
            # Run 2 more tanks to verify learning continues cleanly post-upgrade.
            cap = r["cap"] or 4000
            for _ in range(2):
                a = 0
                while (st.get("used_ml") or 0) < cap * 0.8 and a < 500:
                    ts += 60_000
                    st, _ = tick.tick_device(hass(area="0", intensity="medium"), d, st, now_ts=ts)
                    for step in (10, 20, 30):
                        a += step
                        ts += 60_000
                        st, _ = tick.tick_device(hass(area=str(step), intensity="medium", status="cleaning", vac="cleaning"), d, st, now_ts=ts)
                ts += 60_000
                st, _ = tick.tick_device(hass(area="30", intensity="medium", status="cleaning", vac="cleaning", dock_err="water_empty"), d, st, now_ts=ts)
                ts += 60_000
                st, _ = tick.tick_device(hass(area="30", intensity="medium", dock_err="ok"), d, st, now_ts=ts)
                ts += 60_000
                st, _ = tick.tick_device(hass(area="30", intensity="medium", dock_err="ok"), d, st, now_ts=ts)
            self.assertGreaterEqual(st["calibration_samples"], r["state"]["calibration_samples"])
            # Simulate a second catalog upgrade changing profile_key and rates.
            d2 = {**d, "profile_key": "future_catalog_v99", "matched_via_post_518_catalog": True}
            if r["user"] == 0:
                d2["usage_ml_per_m2"] = {"default": 25.0, "standard": 25.0}
                d2["wash_volume_ml"] = 400.0
            factor_before = st["calibration_factor"]
            samples_before = st["calibration_samples"]
            ts += 60_000
            st2, _ = tick.tick_device(hass(area="0", intensity="medium"), d2, st, now_ts=ts)
            ts += 60_000
            st2, _ = tick.tick_device(hass(area="20", intensity="medium", status="cleaning", vac="cleaning"), d2, st2, now_ts=ts)
            self.assertEqual(st2["calibration_factor"], factor_before)
            self.assertEqual(st2["calibration_samples"], samples_before)
            learned_checked += 1
        self.assertEqual(learned_checked, 34)

    def test_k1_user_locked_profile_change_is_not_blocked_by_snapshot(self):
        from test_beta_runtime_path import descriptor, hass

        c_auto = {
            "vacuum_entity": "vacuum.robot",
            "tracked_capacity_ml": 4000,
            "config_provenance": {"authored_fields": ["vacuum_entity", "tracked_capacity_ml"]},
        }
        d_auto = effective({"configured_devices": [c_auto]}, descriptor("a144"))
        st = {**dict(BASE), "last_area": 0.0, "last_reset_ts": 9_000_000, "calibration_factor": 1.5, "calibration_samples": 3, "calibration_basis": "confirmed_full_nominal_empty"}
        ts = 10_000_000
        for a in range(0, 41, 10):
            ts += 60_000
            st, _ = tick.tick_device(hass(area=str(a), status="cleaning", vac="cleaning"), d_auto, st, now_ts=ts)
        # Switch deliberately via user profile lock to ecovacs_deebot_x8_pro_omni (10 ml/m2).
        c_lock = {
            **c_auto,
            "brand_profile": "ecovacs_deebot_x8_pro_omni",
            "profile_locked": True,
            "config_provenance": {"authored_fields": ["vacuum_entity", "tracked_capacity_ml", "brand_profile", "profile_locked"]},
        }
        d_lock = effective({"configured_devices": [c_lock]}, descriptor("a144"))
        self.assertEqual(d_lock["profile_key"], "ecovacs_deebot_x8_pro_omni")
        u_start = None
        for a in range(0, 41, 10):
            ts += 60_000
            st, _ = tick.tick_device(hass(area=str(a), status="cleaning", vac="cleaning"), d_lock, st, now_ts=ts)
            if a == 10:
                u_start = st["used_ml"]
        ts += 60_000
        st, _ = tick.tick_device(hass(area="40"), d_lock, st, now_ts=ts)
        self.assertAlmostEqual((st["used_ml"] - u_start) / 30.0, 10.0, places=2)
        self.assertEqual(st["calibration_samples"], 0)
        self.assertIsNone(st.get("learned_base_rates"))

    def test_k5_robot_pooled_and_firmware_carried_preserve_v518_base_rates(self):
        from test_beta_runtime_path import descriptor

        dev = effective({}, descriptor("a70"))
        for basis in ("robot_pooled", "firmware_carried"):
            with self.subTest(basis=basis):
                st = {
                    "calibration_samples": 0,
                    "calibration_factor": 1.4175,
                    "calibration_basis": basis,
                    "calibration_log_factors": [],
                }
                self.assertTrue(tick.estimation.has_learned_calibration(st))
                guarded, created = tick.estimation.apply_learned_base_rate_guard(dev, st)
                self.assertTrue(created)
                self.assertEqual(guarded["usage_ml_per_m2"], {"default": 7.0})
                self.assertEqual(guarded["wash_volume_ml"], 120.0)

    def test_k1b_every_no_capacity_profile_infers_dock_tracking_and_resets_on_refill(self):
        from vwmruntimepkg import profiles as vwm_profiles
        from test_beta_runtime_path import run

        checked = 0
        for pkey, rec in sorted(vwm_profiles.CATALOG.items()):
            if rec.get("tracked_reservoir") or rec.get("reservoirs_ml", {}).get("dock_clean") or rec.get("reservoirs_ml", {}).get("robot_clean"):
                continue
            if not rec.get("allow_inferred_dock_anchor", True):
                continue
            raw_dev = {
                "vacuum_entity": "vacuum.robot",
                "manufacturer": rec["manufacturer"],
                "model": rec.get("model") or pkey,
                "model_id": (rec.get("model_ids") or [None])[0],
                "area_sensor": "sensor.robot_area",
                "dock_error_sensor": "sensor.robot_dock_error",
                "mop_mode_entity": "select.robot_mop_mode",
                "mop_intensity_entity": "select.robot_mop_intensity",
                "status_sensor": "sensor.robot_status",
            }
            dev = effective({}, dict(raw_dev))
            self.assertEqual(dev.get("tracked_reservoir"), "dock_clean", f"{pkey} lost tracked_reservoir")
            self.assertEqual(dev.get("water_anchor_reservoir"), "dock_clean", f"{pkey} lost water_anchor_reservoir")
            self.assertTrue(dev.get("refill_on_clear"), f"{pkey} lost refill_on_clear")
            if dev.get("accounting_evidence") == tick.estimation.LABELED_ESTIMATE:
                st = {**dict(BASE), "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True}
                st = run(dev, st, [dict(status="cleaning", vac="cleaning", area="0")] + [dict(status="cleaning", vac="cleaning", area=str(a)) for a in range(2, 32, 2)] + [dict(area="30")] * 2)
                if (st.get("used_ml") or 0) > 0:
                    st = run(dev, st, [dict(area="30", dock_err="water_empty")] * 3 + [dict(area="30", dock_err="ok")] * 4, ts=20_000_000)
                    self.assertEqual(st.get("used_ml"), 0, f"{pkey} did not reset on alarm->refill")
                    self.assertGreater(st.get("last_reset_ts"), 1000, f"{pkey} did not advance last_reset_ts")
            checked += 1
        self.assertGreaterEqual(checked, 40)

    def test_k1b_unauthored_reservoir_upgrade_preserves_learning_with_and_without_user_capacity(self):
        import copy
        import json
        from pathlib import Path
        from test_beta_runtime_path import descriptor, run
        from vwmruntimepkg import profiles as vwm_profiles

        cat_518 = json.loads((Path(__file__).resolve().parent / "fixtures" / "v518_model_profiles.json").read_text(encoding="utf-8"))["profiles"]
        cap_settings = {
            "configured_devices": [{
                "vacuum_entity": "vacuum.robot",
                "tracked_capacity_ml": 3500,
                "dock_clean_tank_ml": 3500,
                "config_provenance": {"authored_fields": ["vacuum_entity", "tracked_capacity_ml", "dock_clean_tank_ml"]},
            }]
        }
        steps = [dict(area="20"), dict(status="cleaning", vac="cleaning", area="0")] + [dict(status="cleaning", vac="cleaning", area=str(a)) for a in range(2, 32, 2)] + [dict(area="30")]
        # Also include an already-recognized v5.18.0 no-capacity profile (e.g. roborock_qrevo_slim or similar if present).
        for m in ("a97", "a70", "a75", "a104", "a73", "a135", "a197", "a147", "a179"):
            for label, settings in (("no_cap", {}), ("user_cap", cap_settings)):
                saved = vwm_profiles.CATALOG
                vwm_profiles.CATALOG = cat_518
                try:
                    d_old = effective(settings, descriptor(m))
                finally:
                    vwm_profiles.CATALOG = saved
                st_old = {**dict(BASE), "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True, "calibration_factor": 1.4175, "calibration_samples": 6}
                st_old = run(d_old, st_old, steps, ts=10_000_000)

                d_new = effective(settings, descriptor(m))
                st_new = copy.deepcopy(st_old)
                st_new["used_ml"] = 0
                st_new = run(d_new, st_new, steps, ts=30_000_000)
                self.assertAlmostEqual(st_new["used_ml"], st_old["used_ml"], places=2, msg=f"{m}|{label}")
                self.assertEqual(st_new["calibration_factor"], 1.4175, msg=f"{m}|{label}")
                self.assertEqual(st_new["calibration_samples"], 6, msg=f"{m}|{label}")

    def test_m12_non_wash_dock_profiles_do_not_infer_dock_clean_from_bare_dock_error(self):
        import copy
        import json
        from pathlib import Path
        from test_beta_runtime_path import SIGNALS, descriptor, run
        from vwmruntimepkg import health as vwm_health, profiles as vwm_profiles

        # a27 (S7 MaxV) and a73 (Q8 Max) with bare dock_error (ok / dust_bin_full) must NOT infer dock_clean;
        # once an actual clean-water-empty alarm is reported (N2), dock_clean is observed and refill resets used_ml.
        for mid, expected_pk in (("a27", "roborock_s7_maxv"), ("a73", "roborock_q8_max")):
            dev = effective({}, descriptor(mid))
            self.assertEqual(dev.get("profile_key"), expected_pk)
            self.assertIsNone(dev.get("tracked_reservoir"))
            self.assertIsNone(dev.get("refill_on_clear"))
            self.assertFalse(vwm_health.has_empty_signal(dev))
            st = {**dict(BASE), "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True}
            st = run(dev, st, [dict(status="cleaning", vac="cleaning", area="0")] + [dict(status="cleaning", vac="cleaning", area=str(a)) for a in range(2, 32, 2)] + [dict(area="30")] * 2)
            used_before = st["used_ml"]
            self.assertGreater(used_before, 0)
            # Non-water dock error (dust_bin_full -> ok) must NOT infer dock_clean or reset used_ml.
            st = run(dev, st, [dict(area="30", dock_err="dust_bin_full")] * 3 + [dict(area="30", dock_err="ok")] * 3, ts=15_000_000)
            self.assertIsNone(st.get("dock_clean_tank_observed"))
            self.assertEqual(st["used_ml"], used_before)
            # Actual clean-water-empty alarm DOES prove the dock has a clean tank (N2).
            st = run(dev, st, [dict(area="30", dock_err="water_empty")] * 3 + [dict(area="30", dock_err="ok")] * 4, ts=20_000_000)
            self.assertTrue(st.get("dock_clean_tank_observed"))
            self.assertEqual(st["used_ml"], 0)
            dev_obs = sc.build_vacuum_devices({}, {"vacuum.robot": st}, [descriptor(mid)])[0]
            dev_obs = sc.apply_custom_calibration(dev_obs, {})
            self.assertEqual(dev_obs.get("tracked_reservoir"), "dock_clean")
            self.assertTrue(dev_obs.get("refill_on_clear"))
            self.assertTrue(vwm_health.has_empty_signal(dev_obs))

        # ECOVACS T30 Pro Plus (n9f2g8): bare dock_error stays untracked, clean_water_tank_empty enables dock_clean (N2).
        t30_desc = {
            "vacuum_entity": "vacuum.robot",
            "entity_id": "vacuum.robot",
            "manufacturer": "ECOVACS",
            "model": "DEEBOT T30 Pro Plus",
            "model_id": "n9f2g8",
            "integration_adapter": "ecovacs",
            "signals": {
                "status_sensor": "sensor.robot_status",
                "area_sensor": "sensor.robot_area",
                "mop_mode_entity": "select.robot_mop_mode",
                "mop_intensity_entity": "select.robot_mop_intensity",
                "dock_error_sensor": "sensor.robot_dock_error",
                "mop_attached_sensor": "binary_sensor.robot_mop_attached",
            },
        }
        dev_t30 = effective({}, t30_desc)
        self.assertEqual(dev_t30.get("profile_key"), "ecovacs_deebot_t30_pro_plus")
        self.assertIsNone(dev_t30.get("tracked_reservoir"))
        st_t30 = {**dict(BASE), "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True}
        st_t30 = run(dev_t30, st_t30, [dict(status="cleaning", vac="cleaning", area="0")] + [dict(status="cleaning", vac="cleaning", area=str(a)) for a in range(2, 22, 2)])
        self.assertGreater(st_t30["used_ml"], 0)
        st_t30 = run(dev_t30, st_t30, [dict(area="20", dock_err="clean_water_tank_empty")] * 2 + [dict(area="20", dock_err="no_error")] * 3, ts=20_000_000)
        self.assertTrue(st_t30.get("dock_clean_tank_observed"))
        self.assertEqual(st_t30["used_ml"], 0)

        # Authored small capacity (350 ml) and plumbed still never infer dock_clean even after water_empty.
        cap350_d = effective(
            {"configured_devices": [{"vacuum_entity": "vacuum.robot", "tracked_capacity_ml": 350, "config_provenance": {"authored_fields": ["vacuum_entity", "tracked_capacity_ml"]}}]},
            descriptor("a27"),
        )
        st_350 = {**dict(BASE), "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True}
        st_350 = run(cap350_d, st_350, [dict(status="cleaning", vac="cleaning", area="0"), dict(status="cleaning", vac="cleaning", area="10")])
        u350 = st_350["used_ml"]
        st_350 = run(cap350_d, st_350, [dict(area="10", dock_err="water_empty")] * 2 + [dict(area="10", dock_err="ok")] * 2, ts=20_000_000)
        self.assertIsNone(st_350.get("dock_clean_tank_observed"))
        self.assertEqual(st_350["used_ml"], u350)

        # a27 WITH an explicit dock clean-water tank sensor DOES infer dock_clean and resets on water_empty -> ok.
        wash_signals = dict(SIGNALS)
        wash_signals["binary_sensor.robot_dock_clean_water"] = "clean_box_empty"
        dev_ultra = effective({}, descriptor("a27", signals=wash_signals))
        self.assertEqual(dev_ultra.get("tracked_reservoir"), "dock_clean")
        self.assertTrue(dev_ultra.get("refill_on_clear"))
        st_u = {**dict(BASE), "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True}
        st_u = run(dev_ultra, st_u, [dict(status="cleaning", vac="cleaning", area="0")] + [dict(status="cleaning", vac="cleaning", area=str(a)) for a in range(2, 32, 2)] + [dict(area="30")] * 2)
        self.assertGreater(st_u["used_ml"], 0)
        st_u = run(dev_ultra, st_u, [dict(area="30", dock_err="water_empty")] * 3 + [dict(area="30", dock_err="ok")] * 4, ts=20_000_000)
        self.assertEqual(st_u["used_ml"], 0)

        # Confirmed wash-dock-only profiles keep K1b dock_clean inference and refill reset.
        for mid in ("a135", "a197", "a147", "a179"):
            dev_w = effective({}, descriptor(mid))
            self.assertEqual(dev_w.get("tracked_reservoir"), "dock_clean", mid)
            self.assertTrue(dev_w.get("refill_on_clear"), mid)
            st_w = {**dict(BASE), "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True}
            st_w = run(dev_w, st_w, [dict(status="cleaning", vac="cleaning", area="0")] + [dict(status="cleaning", vac="cleaning", area=str(a)) for a in range(2, 32, 2)] + [dict(area="30")] * 2)
            st_w = run(dev_w, st_w, [dict(area="30", dock_err="water_empty")] * 3 + [dict(area="30", dock_err="ok")] * 4, ts=20_000_000)
            self.assertEqual(st_w["used_ml"], 0, mid)

        # Small authored capacity (350 ml) clears inferred tracked_reservoir + refill_on_clear;
        # plumbed clears inferred refill_on_clear and has_empty_signal.
        cap350 = {"configured_devices": [{"vacuum_entity": "vacuum.robot", "tracked_capacity_ml": 350, "config_provenance": {"authored_fields": ["vacuum_entity", "tracked_capacity_ml"]}}]}
        plumbed = {"configured_devices": [{"vacuum_entity": "vacuum.robot", "dock_variant": "plumbed", "config_provenance": {"authored_fields": ["vacuum_entity", "dock_variant"]}}]}
        for mid in ("a27", "a73", "a08", "a51"):
            d_cap = effective(cap350, descriptor(mid))
            self.assertIsNone(d_cap.get("tracked_reservoir"), mid)
            self.assertIsNone(d_cap.get("refill_on_clear"), mid)
            self.assertFalse(vwm_health.has_empty_signal(d_cap), mid)
            d_pl = effective(plumbed, descriptor(mid))
            self.assertIsNone(d_pl.get("refill_on_clear"), mid)
            self.assertFalse(vwm_health.has_empty_signal(d_pl), mid)

        # v5.18.0 upgrade preservation for a73 and a27 (no-cap and user-cap).
        cat_518 = json.loads((Path(__file__).resolve().parent / "fixtures" / "v518_model_profiles.json").read_text(encoding="utf-8"))["profiles"]
        cap3500 = {"configured_devices": [{"vacuum_entity": "vacuum.robot", "tracked_capacity_ml": 3500, "dock_clean_tank_ml": 3500, "config_provenance": {"authored_fields": ["vacuum_entity", "tracked_capacity_ml", "dock_clean_tank_ml"]}}]}
        steps = [dict(area="20"), dict(status="cleaning", vac="cleaning", area="0")] + [dict(status="cleaning", vac="cleaning", area=str(a)) for a in range(2, 32, 2)] + [dict(area="30")]
        for mid in ("a73", "a27"):
            for label, settings in (("no_cap", {}), ("user_cap", cap3500)):
                saved = vwm_profiles.CATALOG
                vwm_profiles.CATALOG = cat_518
                try:
                    d_old = effective(settings, descriptor(mid))
                finally:
                    vwm_profiles.CATALOG = saved
                st_old = {**dict(BASE), "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True, "calibration_factor": 1.4175, "calibration_samples": 6}
                st_old = run(d_old, st_old, steps, ts=10_000_000)

                d_new = effective(settings, descriptor(mid))
                st_new = copy.deepcopy(st_old)
                st_new["used_ml"] = 0
                st_new = run(d_new, st_new, steps, ts=30_000_000)
                self.assertAlmostEqual(st_new["used_ml"], st_old["used_ml"], places=2, msg=f"{mid}|{label}")
                self.assertEqual(st_new["calibration_factor"], 1.4175, msg=f"{mid}|{label}")
                self.assertEqual(st_new["calibration_samples"], 6, msg=f"{mid}|{label}")


if __name__ == "__main__":
    unittest.main()
