"""Tests for H7: Dreame custom user calibration during phase conflicts, gaps, and phase boundaries."""

from __future__ import annotations

import unittest

from test_beta_runtime_path import _S, discovery, sc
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


def _dreame_custom_dev(model: str, *, usage_default: float = 8.0, wash_ml: float = 100.0, **overrides):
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
    settings = {
        "custom_calibration": {
            "entity:vacuum.saubi": {
                "usage_ml_per_m2": {"default": usage_default},
                "wash_volume_ml": wash_ml,
                "calibration_scope": "floor_only",
            }
        }
    }
    built = sc.build_vacuum_devices(settings, {}, [desc])[0]
    dev = sc.apply_custom_calibration(built, settings)
    dev.update(overrides)
    return dev, settings


def _run_custom_issue48(model: str, *, docked_unavail: bool, genius: bool, gap: bool = False, boundary: bool = False):
    dev, settings = _dreame_custom_dev(model)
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
    return r, dev, settings


class DreameH7UserCalibrationTests(unittest.TestCase):
    def test_custom_calibration_uses_real_path(self):
        dev, _ = _dreame_custom_dev("dreame.vacuum.r2538z")
        self.assertEqual(dev["accounting_evidence"], "user_calibration")
        self.assertEqual(dev["usage_ml_per_m2"], {"default": 8.0})
        self.assertEqual(dev["wash_volume_ml"], 100.0)

    def test_h7_custom_rate_keeps_level_across_phase_conflict_variants(self):
        variants = (
            ("normal", dict(docked_unavail=False, genius=False)),
            ("cleangenius", dict(docked_unavail=False, genius=True)),
            ("gora_cleangenius", dict(docked_unavail=True, genius=True)),
        )
        for model in ("dreame.vacuum.r2538z", "dreame.vacuum.r2579h"):
            for name, kwargs in variants:
                with self.subTest(model=model, variant=name):
                    r, dev, settings = _run_custom_issue48(model, **kwargs)
                    est = sc.estimate_water_state(dev, r.state, settings)
                    self.assertAlmostEqual(r.state["used_ml"], 864.0, places=1)
                    self.assertEqual(est["remaining_ml"], 3636)
                    self.assertFalse(bool(r.state.get("accounting_incomplete")))
                    self.assertTrue(bool(r.state.get("cycle_degraded_setting")))
                    self.assertFalse(bool(r.state.get("session_accounting_valid")))
                    self.assertIsNotNone(est["uncertainty_percent"])
                    self.assertGreater(est["uncertainty_percent"], 0)

    def test_h7_gap_40s_with_locked_controls_and_custom_rate(self):
        r, dev, settings = _run_custom_issue48(
            "dreame.vacuum.r2538z", docked_unavail=False, genius=True, gap=True
        )
        est = sc.estimate_water_state(dev, r.state, settings)
        self.assertAlmostEqual(r.state["used_ml"], 864.0, places=1)
        self.assertEqual(est["remaining_ml"], 3636)
        self.assertFalse(bool(r.state.get("accounting_incomplete")))
        self.assertTrue(bool(r.state.get("cycle_degraded_setting")))
        self.assertIn("gap_bridged_locked_settings", r.state.get("cycle_degraded_reasons") or [])
        self.assertGreater(est["uncertainty_percent"] or 0, 0)

    def test_h7_phase_boundary_area_growth_with_custom_rate(self):
        r, dev, settings = _run_custom_issue48(
            "dreame.vacuum.r2538z", docked_unavail=False, genius=True, boundary=True
        )
        est = sc.estimate_water_state(dev, r.state, settings)
        # 33 m2 * 8 ml/m2 + 6 * 100 ml = 864 ml; no double counting.
        self.assertAlmostEqual(r.state["used_ml"], 864.0, places=1)
        self.assertEqual(est["remaining_ml"], 3636)
        self.assertFalse(bool(r.state.get("accounting_incomplete")))
        self.assertGreater(r.state.get("cycle_crossing_spread_ml") or 0.0, 0.0)
        self.assertGreater(est["uncertainty_percent"] or 0, 0)

    def test_h7_mopping_to_sweeping_boundary_with_custom_rate(self):
        dev, settings = _dreame_custom_dev("dreame.vacuum.r2538z")
        r = Robot(dev)
        r.values["select.saubi_cleaning_mode"] = _S("mopping_after_sweeping")
        r.values["sensor.saubi_cleaned_area"] = _S("0", IDLE["sensor.saubi_cleaned_area"][1])
        r.refilled_at_dock()
        r.tick(vacuum__saubi="cleaning", sensor__saubi_state="mopping")
        r.clean(("2", "5"))
        self.assertAlmostEqual(r.state["used_ml"], 40.0, places=1)
        r.tick(30_000, sensor__saubi_state="sweeping", sensor__saubi_cleaned_area="6")
        self.assertAlmostEqual(r.state["used_ml"], 48.0, places=1)
        self.assertAlmostEqual(r.state.get("cycle_crossing_spread_ml") or 0.0, 8.0, places=1)
        self.assertFalse(bool(r.state.get("accounting_incomplete")))
        est = sc.estimate_water_state(dev, r.state, settings)
        self.assertGreater(est["uncertainty_percent"] or 0, 0)
        # Next sweeping area charges 0 ml (no double counting).
        r.clean(("7", "8"))
        self.assertAlmostEqual(r.state["used_ml"], 48.0, places=1)

    def test_h7_clean_custom_rate_and_physical_sensor_stay_strict(self):
        dev, settings = _dreame_custom_dev("dreame.vacuum.r2538z")
        r = Robot(dev)
        r.values["select.saubi_cleaning_mode"] = _S("sweeping_and_mopping")
        r.values["sensor.saubi_cleaned_area"] = _S("0", IDLE["sensor.saubi_cleaned_area"][1])
        r.refilled_at_dock()
        r.tick(vacuum__saubi="cleaning", sensor__saubi_state="mopping")
        r.clean(("2", "5"))
        est = sc.estimate_water_state(dev, r.state, settings)
        self.assertAlmostEqual(r.state["used_ml"], 40.0, places=1)
        self.assertIsNone(est["uncertainty_percent"])
        self.assertFalse(bool(r.state.get("cycle_degraded_setting")))

        phys_dev, phys_settings = _dreame_custom_dev(
            "dreame.vacuum.r2538z", water_volume_sensor="sensor.saubi_water_volume_ml"
        )
        pr = Robot(phys_dev)
        pr.values["select.saubi_cleaning_mode"] = _S("sweeping")
        pr.values["sensor.saubi_water_volume_ml"] = _S("4500", {"unit_of_measurement": "ml"})
        pr.tick()
        _refill(pr.state, pr.now, "service", rebaseline=True)
        pr.tick(vacuum__saubi="cleaning", sensor__saubi_state="mopping")
        self.assertEqual(pr.state.get("last_accounting_source"), "real_sensor")
        self.assertFalse(bool(pr.state.get("cycle_degraded_setting")))
        self.assertEqual(pr.state.get("used_ml"), 0)
        pest = sc.estimate_water_state(phys_dev, pr.state, phys_settings)
        self.assertIsNone(pest["uncertainty_percent"])

    def test_h7_custom_rate_with_unavailable_intensity_entity(self):
        dev, settings = _dreame_custom_dev(
            "dreame.vacuum.r2538z",
            intensity_factor={"low": 0.75, "medium": 1.0, "high": 1.35},
        )
        r = Robot(dev)
        area = "sensor.saubi_cleaned_area"
        r.values[area] = _S("0", IDLE[area][1])
        r.values["select.saubi_mop_pad_humidity"] = _S(U)
        r.tick()
        _refill(r.state, r.now, "service", rebaseline=True)
        for _ in range(3):
            r.tick(60_000)
        r.tick(vacuum__saubi="cleaning", sensor__saubi_state="sweeping")
        for a in range(2, 41, 2):
            r.tick(60_000, sensor__saubi_cleaned_area=str(a))
        total = 0
        for wash_idx, seg in enumerate((6, 6, 6, 5, 5, 5), start=1):
            r.tick(sensor__saubi_state="returning_to_wash")
            r.tick(sensor__saubi_state="washing", sensor__saubi_self_wash_base_status="washing")
            r.tick(60_000)
            r.tick(sensor__saubi_state="clean_add_water", sensor__saubi_self_wash_base_status="clean_add_water")
            r.tick(sensor__saubi_state="mopping", sensor__saubi_self_wash_base_status="idle",
                   **{area.replace(".", "__"): "0"} if wash_idx == 1 else {})
            for _ in range(seg):
                total += 1
                r.tick(60_000, sensor__saubi_cleaned_area=str(total))
        est = sc.estimate_water_state(dev, r.state, settings)
        self.assertAlmostEqual(r.state["used_ml"], 864.0, places=1)
        self.assertEqual(est["remaining_ml"], 3636)
        self.assertFalse(bool(r.state.get("accounting_incomplete")))
        self.assertTrue(bool(r.state.get("cycle_degraded_setting")))


if __name__ == "__main__":
    unittest.main()
