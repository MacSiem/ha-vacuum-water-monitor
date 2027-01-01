"""Tests for VWM 5.20.0 catalog additions: schema validity and positive/negative recognition."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from test_beta_runtime_path import sc
from vwmruntimepkg import profiles

REPO = Path(__file__).resolve().parents[1]
CAT_PATH = REPO / "custom_components/ha_vacuum_water_monitor/model_profiles.json"


class CatalogV520ProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = json.loads(CAT_PATH.read_text(encoding="utf-8"))
        cls.profiles = cls.catalog["profiles"]

    def test_catalog_loads_and_s8_maxv_ultra_unchanged(self):
        loaded = profiles.load_catalog(CAT_PATH)
        self.assertGreaterEqual(len(loaded), 148)
        s8 = loaded["roborock_s8_maxv_ultra"]
        self.assertEqual(s8["tracked_capacity_ml"], 4000)
        self.assertEqual(s8["reservoirs_ml"]["robot_clean"], 100)
        self.assertEqual(s8["estimate"]["basis"], "owner_device")
        self.assertEqual(s8["estimate"]["wash_volume_ml"], 150)
        self.assertEqual(s8["estimate"]["usage_ml_per_m2"], {"fast": 4, "standard": 6, "deep": 9, "deep_plus": 11, "default": 6})
        self.assertEqual(s8["model_ids"], [])

    def test_new_model_ids_resolve_accurately_and_never_hijack(self):
        positive = [
            ("roborock.vacuum.a70", "roborock_s8_pro_ultra"),
            ("roborock.vacuum.a73", "roborock_q8_max"),
            ("roborock.vacuum.a75", "roborock_q_revo"),
            ("roborock.vacuum.a101", "roborock_qrevo_pro"),
            ("roborock.vacuum.a104", "roborock_qrevo_s"),
            ("roborock.vacuum.a117", "roborock_qrevo_master"),
            ("roborock.vacuum.a135", "roborock_qrevo_curv"),
            ("roborock.vacuum.a147", "roborock_saros_10"),
            ("roborock.vacuum.a179", "roborock_saros_z70"),
            ("roborock.vacuum.a197", "roborock_qrevo_edge"),
            ("n0vyif", "ecovacs_deebot_x8_pro_omni"),
            ("ilt3k8", "ecovacs_deebot_x9_pro_omni"),
            ("rzwv5p", "ecovacs_deebot_t80s_omni"),
            ("n9f2g8", "ecovacs_deebot_t30_pro_plus"),
            ("xco2fc", "ecovacs_deebot_t30s_pro_omni"),
            ("p7l7iu", "ecovacs_deebot_x2_omni"),
            ("AX12", "narwal_flow"),
            ("QxMSPG6VSO", "narwal_flow_2"),
            ("CX4", "narwal_freo_z10_ultra"),
            ("AX26", "narwal_freo_z10_pro"),
            ("AX15", "narwal_freo_x10_pro"),
            ("fjhpiem4ba", "narwal_freo_20"),
            ("ulonq49mm1", "narwal_freo_20_edge"),
            ("CX7", "narwal_freo_z_ultra"),
        ]
        for model_id, expected_key in positive:
            with self.subTest(model_id=model_id):
                res = sc.resolve_profile({"model_id": model_id})
                self.assertEqual(res["profile_key"], expected_key)

        # Negative checks: adjacent/unmapped IDs must NOT hijack unrelated models.
        for model_id, wrong_key in (
            ("roborock.vacuum.a999", "roborock_saros_10"),
            ("roborock.vacuum.a144", "roborock_saros_10"),
            ("roborock.vacuum.a97", "roborock_s8_pro_ultra"),
            ("AX99", "narwal_flow"),
            ("zz99xx", "ecovacs_deebot_x8_pro_omni"),
        ):
            with self.subTest(negative=model_id):
                res = sc.resolve_profile({"model_id": model_id})
                self.assertNotEqual(res["profile_key"], wrong_key)

    def test_eufy_s2_verified_eu_capacity(self):
        s2 = self.profiles["eufy_omni_s2"]
        self.assertEqual(s2["reservoirs_ml"]["dock_clean"], 2500)
        self.assertEqual(s2["reservoirs_ml"]["dock_dirty"], 1800)
        self.assertEqual(s2["tracked_capacity_ml"], 2500)
        self.assertEqual(s2["verification_status"], "capacity_verified")

    def test_all_new_model_ids_are_globally_unique(self):
        seen: dict[str, str] = {}
        for key, rec in self.profiles.items():
            for mid in rec.get("model_ids") or []:
                norm = profiles.normalize_identifier(mid)
                self.assertNotIn(norm, seen, f"duplicate model_id {mid!r} in {key} and {seen.get(norm)}")
                seen[norm] = key


if __name__ == "__main__":
    unittest.main()
