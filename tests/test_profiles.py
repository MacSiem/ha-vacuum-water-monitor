"""Regression tests for the evidence-gated model catalogue."""
from __future__ import annotations
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

PATH = Path(__file__).parents[1] / "custom_components/ha_vacuum_water_monitor/profiles.py"
SPEC = importlib.util.spec_from_file_location("vwm_profiles", PATH)
assert SPEC and SPEC.loader
profiles = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(profiles)


class ModelProfileTests(unittest.TestCase):
    def test_every_record_has_provenance_and_no_shipped_rate(self):
        for record in profiles.CATALOG.values():
            self.assertTrue(record["provenance"])
            self.assertEqual(record["accounting"]["usage_ml_per_m2"], {})
            self.assertEqual(record["accounting"]["usage_ml_per_active_minute"], {})
            self.assertIsNone(record["accounting"]["wash_volume_ml"])

    def test_capacity_model_gets_a_labelled_estimate(self):
        """Decision 2026-09-15: a recognised model always gets a labelled estimate."""
        resolved = profiles.resolve_profile({"model_id": "a97"})
        self.assertEqual(resolved["tracked_capacity_ml"], 4000)
        self.assertEqual(resolved["capability"], "automatic_estimate")
        self.assertEqual(resolved["accounting_evidence"], "labeled_estimate")
        self.assertIn(resolved["estimate_basis"], profiles.estimation.ESTIMATE_BASES)
        self.assertTrue(resolved["usage_ml_per_m2"])

    def test_unknown_model_fails_closed(self):
        resolved = profiles.resolve_profile({"model": "unlisted model"})
        self.assertEqual(resolved["capability"], "unknown")
        self.assertIsNone(resolved["tracked_capacity_ml"])

    def test_s7_maxv_registry_identity_survives_entity_rename(self):
        # Issue #13: the registry's a27 identity must not depend on the
        # user-editable vacuum.roborock_s7_maxv entity alias.
        for field, value in [
            ("model", "roborock.vacuum.a27"),
            ("model_id", "a27"),
            ("model", "S7 MaxV"),
            ("model", "Roborock S7 MaxV Ultra"),
            ("model", "S7 MaxV Ultra"),
        ]:
            with self.subTest(field=field, value=value):
                resolved = profiles.resolve_profile({
                    "manufacturer": "Beijing Roborock Technology Co., Ltd.",
                    field: value, "entity_id": "vacuum.qa_renamed",
                })
                self.assertEqual(resolved["profile_key"], "roborock_s7_maxv")
                # Robot identity alone does not prove dock variant/capacity.
                self.assertIsNone(resolved["tracked_capacity_ml"])
                self.assertTrue(all(v is None for v in resolved["reservoirs_ml"].values()))

    def test_s7_identity_does_not_guess_dock_or_cross_manufacturers(self):
        for metadata in [
            {"manufacturer": "Unrelated vendor", "model_id": "a27"},
            {"manufacturer": "Roborock", "model": "S7 MaxV Ultra 2"},
        ]:
            with self.subTest(metadata=metadata):
                self.assertIsNone(profiles.resolve_profile(metadata)["profile_key"])

    def test_locked_profile_precedes_conflicting_registry_manufacturer(self):
        for manufacturer in ("QA synthetic", "Roborock"):
            with self.subTest(manufacturer=manufacturer):
                resolved = profiles.resolve_profile({
                    "manufacturer": manufacturer, "model_id": "a97",
                    "brand_profile": "tapo_rv50_pro_omni", "profile_locked": True,
                })
                self.assertEqual(resolved["profile_key"], "tapo_rv50_pro_omni")
                self.assertEqual(resolved["profile_source"], "locked_override")
                self.assertEqual(resolved["estimate_basis"], "class_prior")
                self.assertEqual(resolved["mop_system"], "rotating_pads")

    def test_invalid_lock_does_not_widen_automatic_manufacturer_search(self):
        resolved = profiles.resolve_profile({
            "manufacturer": "QA synthetic", "model_id": "1797",
            "brand_profile": "missing_profile", "profile_locked": True,
        })
        self.assertIsNone(resolved["profile_key"])
        self.assertEqual(resolved["capability"], "unknown")

    def test_malformed_rate_is_rejected(self):
        payload = json.loads(PATH.with_name("model_profiles.json").read_text())
        payload["profiles"]["roborock_s8_maxv_ultra"]["accounting"]["usage_ml_per_m2"] = {"default": 1}
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json") as handle:
            json.dump(payload, handle); handle.flush()
            with self.assertRaises(profiles.CatalogValidationError):
                profiles.load_catalog(handle.name)

    def test_required_metadata_and_invalid_dates_are_rejected(self):
        for field,value in [('last_verified','2026-99-55'),('regional_skus',None),('sample_count',-1),('model_ids',None),('unsupported_unknowns',None)]:
            with self.subTest(field=field):
                payload=json.loads(PATH.with_name('model_profiles.json').read_text())
                payload['profiles']['roborock_s8_maxv_ultra'][field]=value
                with tempfile.NamedTemporaryFile(mode='w') as h:
                    json.dump(payload,h);h.flush()
                    with self.assertRaises(profiles.CatalogValidationError):profiles.load_catalog(h.name)

    def test_matter_product_id_is_not_global_across_manufacturers(self):
        r=profiles.resolve_profile({'manufacturer':'Unrelated manufacturer','model_id':'1797'})
        self.assertEqual(r['capability'],'unknown')

    def test_registry_manufacturer_forms_still_scope_to_the_known_vendor(self):
        """5.5.0 compared the registry manufacturer for whole-string equality.

        Home Assistant reports vendor-formatted values, so "Beijing Roborock
        Technology Co., Ltd." and "TP-Link Corporation Limited" scoped the
        catalogue to nothing and discarded an exact model_id match. Reported for
        the Qrevo Curv 2 Flow X (roborock.vacuum.a245) and the Tapo RV50 Pro
        Omni (Matter 1797).
        """
        cases = [
            ("Roborock", "roborock.vacuum.a245", "roborock_qrevo_curv_2_flow"),
            ("Roborock Technology Co., Ltd", "roborock.vacuum.a245", "roborock_qrevo_curv_2_flow"),
            ("Beijing Roborock Technology Co., Ltd.", "roborock.vacuum.a245", "roborock_qrevo_curv_2_flow"),
            ("Roborock", "roborock.vacuum.a170", "roborock_qrevo_5ae"),
            ("TP-Link", "1797", "tapo_rv50_pro_omni"),
            ("TP-Link Corporation Limited", "1797", "tapo_rv50_pro_omni"),
            ("Tapo", "1797", "tapo_rv50_pro_omni"),
        ]
        for manufacturer, model_id, expected in cases:
            with self.subTest(manufacturer=manufacturer, model_id=model_id):
                resolved = profiles.resolve_profile(
                    {"manufacturer": manufacturer, "model_id": model_id})
                self.assertEqual(resolved["profile_key"], expected)
                self.assertEqual(resolved["profile_source"], "model_id")

    def test_native_roborock_identifiers_from_issue_40(self):
        for model_id, profile_key in (
            ("roborock.vacuum.a144", "roborock_saros_10r"),
            ("roborock.vacuum.s5e", "roborock_s5_max"),
        ):
            for registry_field in ("model_id", "model"):
                with self.subTest(model_id=model_id, registry_field=registry_field):
                    resolved = profiles.resolve_profile({
                        "manufacturer": "Beijing Roborock Technology Co., Ltd.",
                        registry_field: model_id,
                    })
                    self.assertEqual(resolved["profile_key"], profile_key)
                    self.assertEqual(resolved["profile_source"], registry_field)
                    existing = profiles.resolve_profile({"profile_key": profile_key})
                    for field in ("tracked_capacity_ml", "wash_volume_ml", "estimate_basis"):
                        self.assertEqual(resolved[field], existing[field])
            other_vendor = profiles.resolve_profile({
                "manufacturer": "Dreame", "model_id": model_id,
            })
            self.assertIsNone(other_vendor["profile_key"])

    def test_unrecognised_manufacturer_never_widens_back_to_the_full_catalogue(self):
        """A stated vendor scopes the search even when it is unknown."""
        for manufacturer in ("Unrelated manufacturer", "ACME Robotics GmbH", "Generic"):
            with self.subTest(manufacturer=manufacturer):
                resolved = profiles.resolve_profile(
                    {"manufacturer": manufacturer, "model_id": "1797"})
                self.assertIsNone(resolved["profile_key"])
                self.assertEqual(resolved["capability"], "unknown")

    def test_manufacturer_token_match_does_not_cross_brands(self):
        """Token matching must not turn one vendor's string into another's."""
        self.assertEqual(profiles._canonical_manufacturer("dreame", {"dreame", "roborock"}), "dreame")
        self.assertEqual(profiles._canonical_manufacturer("shenzhen_dreame_innovation", {"dreame"}), "dreame")
        self.assertEqual(profiles._canonical_manufacturer("dreamer_labs", {"dreame"}), "")
        self.assertEqual(profiles._canonical_manufacturer("predreame", {"dreame"}), "")
        self.assertEqual(profiles._canonical_manufacturer("", {"dreame"}), "")


class ResearchedCapacityTests(unittest.TestCase):
    def test_dock_supply_is_selected_instead_of_small_robot_buffer(self):
        cases = [("Dreame L20 Ultra",4500,80), ("Ecovacs Deebot X8 Pro Omni",4000,110),
                 ("Roborock Qrevo Master",4000,80), ("Xiaomi Robot Vacuum 5 Pro",4000,80),
                 ("Ecovacs Deebot T30 Pro Omni",4000,55), ("eufy X10 Pro Omni",3000,80)]
        for model, dock, robot in cases:
            with self.subTest(model=model):
                resolved=profiles.resolve_profile({"model":model})
                self.assertEqual(resolved["tracked_reservoir"],"dock_clean")
                self.assertEqual(resolved["tracked_capacity_ml"],dock)
                self.assertEqual(resolved["reservoirs_ml"]["robot_clean"],robot)
                self.assertEqual(resolved["accounting_evidence"],"labeled_estimate")

    def test_verified_mop_system_uses_the_corresponding_class_prior(self):
        for model, system in [("Tapo RV50 Pro Omni","rotating_pads"),
                              ("Ecovacs Deebot X8 Pro Omni","roller"),
                              ("Tapo RV30 Plus","pad")]:
            with self.subTest(model=model):
                resolved=profiles.resolve_profile({"model":model})
                self.assertEqual(resolved["mop_system"],system)
                self.assertEqual(resolved["estimate_basis"],"class_prior")
                self.assertTrue(resolved["estimate_sources"])

    def test_source_scoped_capacity_does_not_invent_consumption_measurements(self):
        record=profiles.CATALOG["dreame_l20_ultra"]
        sources=[s for s in record["provenance"] if s["last_verified"]=="2026-10-05"]
        self.assertTrue(sources)
        self.assertIn("dock_clean=4500",sources[-1]["claim"])
        self.assertTrue(any("US" in r["region"] for r in record["regional_skus"]))
        self.assertTrue(all(not r["equivalence_verified"] for r in record["regional_skus"]))
        self.assertEqual(record["sample_count"],0)
        self.assertEqual(record["accounting"]["usage_ml_per_m2"],{})
        self.assertIsNone(record["accounting"]["wash_volume_ml"])

    def test_additional_primary_sources_select_the_correct_supply(self):
        for key, reservoir, capacity in (
            ("eufy_omni_c20", "dock_clean", 2500),
            ("mova_s20_ultra", "dock_clean", 4500),
            ("xiaomi_1c", "robot_clean", 200),
            ("xiaomi_vacuum_mop_p", "robot_clean", 200),
            ("dreame_d9", "robot_clean", 270),
            ("dreame_f9", "robot_clean", 200),
            ("roborock_s5_max", "robot_clean", 297),
            ("roborock_s6_pure", "robot_clean", 180),
        ):
            with self.subTest(key=key):
                resolved = profiles.resolve_profile({"profile_key": key})
                self.assertEqual(resolved["tracked_reservoir"], reservoir)
                self.assertEqual(resolved["tracked_capacity_ml"], capacity)
                other = "robot_clean" if reservoir == "dock_clean" else "dock_clean"
                self.assertIsNone(resolved["reservoirs_ml"][other])

    def test_tapo_robot_tanks_and_distinct_mop_structures_are_not_transferred(self):
        for key in ("tapo_rv20_max", "tapo_rv20_max_plus", "tapo_rv20_mop_plus",
                    "tapo_rv30_max", "tapo_rv30_max_plus", "tapo_rv30_max_plus_gen_2"):
            with self.subTest(key=key):
                resolved = profiles.resolve_profile({"profile_key": key})
                self.assertEqual(resolved["tracked_capacity_ml"], 300)
                self.assertEqual(resolved["tracked_reservoir"], "robot_clean")
                self.assertEqual(resolved["mop_system"], "pad")
                self.assertNotIn("water_anchor_reservoir", resolved)
        for key, system in (("eufy_omni_c20", "rotating_pads"),
                            ("eufy_x10_pro_omni", "rotating_pads"),
                            ("eufy_omni_e25", "roller"), ("mova_s20_ultra", "pad")):
            with self.subTest(key=key):
                resolved = profiles.resolve_profile({"profile_key": key})
                self.assertEqual(resolved["mop_system"], system)
                self.assertEqual(resolved["estimate_basis"], "class_prior")
                self.assertEqual(resolved["usage_ml_per_m2"]["default"],
                                 profiles.estimation.CLASS_PRIORS[system]["usage_ml_per_m2"]["default"])

    def test_new_capacity_evidence_keeps_rates_samples_and_sku_equivalence_unknown(self):
        for key in ("dreame_f9", "eufy_omni_c20", "mova_s20_ultra", "tapo_rv30_max_plus_gen_2"):
            with self.subTest(key=key):
                record = profiles.CATALOG[key]
                self.assertEqual(record["sample_count"], 0)
                self.assertEqual(record["accounting"]["usage_ml_per_m2"], {})
                self.assertEqual(record["accounting"]["usage_ml_per_active_minute"], {})
                self.assertIsNone(record["accounting"]["wash_volume_ml"])
                self.assertTrue(all(not sku["equivalence_verified"] for sku in record["regional_skus"]))
                self.assertTrue(any(item["last_verified"] == "2026-10-05"
                                    and item["retrieval_status"] == "read" for item in record["provenance"]))



class SarosTankTests(unittest.TestCase):
    def test_saros_10r_tracks_the_4l_dock_clean_tank(self):
        data = json.loads((Path(__file__).resolve().parents[1] / "custom_components/ha_vacuum_water_monitor/model_profiles.json").read_text())
        record = data["profiles"]["roborock_saros_10r"]
        self.assertEqual(record["tracked_reservoir"], "dock_clean")
        self.assertEqual(record["tracked_capacity_ml"], 4000)
        self.assertEqual(record["reservoirs_ml"]["dock_dirty"], 3000)


class QrevoCurv2FlowTankTests(unittest.TestCase):
    def test_a245_declares_the_4l_dock_clean_tank(self):
        data = json.loads((Path(__file__).resolve().parents[1] / "custom_components/ha_vacuum_water_monitor/model_profiles.json").read_text())
        record = data["profiles"]["roborock_qrevo_curv_2_flow"]
        self.assertEqual(record["tracked_reservoir"], "dock_clean")
        self.assertEqual(record["tracked_capacity_ml"], 4000)
        self.assertEqual(record["verification_status"], "capacity_verified")
        self.assertTrue(any("qrevo-curv-2-flow-faq" in item["url"] and item.get("retrieval_status") == "read"
                            and item["last_verified"] == "2026-12-11" for item in record["provenance"]))

    def test_no_roborock_profile_leaves_a_known_dock_tank_untracked(self):
        data = json.loads((Path(__file__).resolve().parents[1] / "custom_components/ha_vacuum_water_monitor/model_profiles.json").read_text())
        for key, record in data["profiles"].items():
            if record["manufacturer"] == "Roborock" and record["reservoirs_ml"]["dock_clean"]:
                with self.subTest(key=key):
                    self.assertEqual(record["tracked_reservoir"], "dock_clean")
                    self.assertEqual(record["tracked_capacity_ml"], record["reservoirs_ml"]["dock_clean"])


class RequestedModelTankTests(unittest.TestCase):
    """Issues #5 (Qrevo 5AE a170, unknown_capacity), #6/#11 (Xiaomi H50 / H50 Pro) and
    #10 (Tapo RV50 Pro Omni): each requested model tracks a known clean-water tank."""

    def test_requested_models_track_their_published_clean_tank(self):
        data = json.loads((Path(__file__).resolve().parents[1] / "custom_components/ha_vacuum_water_monitor/model_profiles.json").read_text())
        expected = {"roborock_qrevo_5ae": (4000, 3500), "xiaomi_h50": (4000, 4000),
                    "xiaomi_h50_pro": (4000, 4000), "tapo_rv50_pro_omni": (5000, 4000)}
        for key, (clean, dirty) in expected.items():
            with self.subTest(key=key):
                record = data["profiles"][key]
                self.assertEqual(record["tracked_reservoir"], "dock_clean")
                self.assertEqual(record["tracked_capacity_ml"], clean)
                self.assertEqual(record["reservoirs_ml"]["dock_clean"], clean)
                self.assertEqual(record["reservoirs_ml"]["dock_dirty"], dirty)
