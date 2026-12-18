"""Issue 26: reported identity, catalog capacities and the labelled roller prior."""
import unittest
from test_beta_runtime_path import _Hass, _S, discovery, effective, sc, tick, descriptor


class Issue26Tests(unittest.TestCase):
    def test_discovery_to_balance_uses_labelled_roller_prior(self):
        entities = [
            {"entity_id": "vacuum.eco", "platform": "ecovacs", "device_id": "one"},
            {"entity_id": "sensor.area", "platform": "ecovacs", "device_id": "one", "translation_key": "stats_area"},
            {"entity_id": "select.mode", "platform": "ecovacs", "device_id": "one", "translation_key": "work_mode"},
        ]
        device = {"id": "one", "manufacturer": "Ecovacs", "model_id": "k2iwaq", "sw_version": "1.103.0"}
        desc = discovery.discover_descriptors(entities, [device], {})[0]
        self.assertEqual(desc["profile_key"], "ecovacs_deebot_t90_pro_omni")
        eff = effective({}, desc)
        self.assertEqual(eff["tracked_capacity_ml"], 4000)
        self.assertEqual(eff["reservoirs_ml"]["dock_dirty"], 2200)
        # Out of the box: the labelled roller class prior (as the Qrevo Curv 2 Flow).
        self.assertEqual(eff["estimate_basis"], "class_prior")
        self.assertEqual(eff["uncertainty_percent"], 50)
        self.assertEqual(eff["usage_ml_per_m2"]["default"], 10)
        self.assertEqual(eff["wash_volume_ml"], 200)
        # The station's empty state is still not treated as a refill anchor.
        self.assertFalse(eff.get("refill_on_clear"))
        self.assertIsNone(eff.get("water_anchor_reservoir"))
        state, _ = tick.tick_device(_Hass({"vacuum.eco": _S("cleaning"),
            "sensor.area": _S("12", {"unit_of_measurement": "m²"}),
            "select.mode": _S("vacuum_and_mop")}), eff,
            {"initialized": True, "used_ml": 100, "last_area": 10,
             "last_status": "cleaning", "last_tick_ts": 1000000, "last_reset_ts": 900000}, now_ts=1060000)
        self.assertEqual(state["used_ml"], 120)
        self.assertEqual(sc.estimate_water_state(eff, state, {})["remaining_ml"], 3880)

    def test_mop_after_vacuum_is_a_labelled_estimate_with_the_prior(self):
        desc = discovery.discover_descriptors([
            {"entity_id": "vacuum.eco", "platform": "ecovacs", "device_id": "one"},
            {"entity_id": "sensor.area", "platform": "ecovacs", "device_id": "one", "translation_key": "stats_area"},
            {"entity_id": "select.mode", "platform": "ecovacs", "device_id": "one", "translation_key": "work_mode"},
        ], [{"id": "one", "manufacturer": "Ecovacs", "model_id": "k2iwaq"}], {})[0]
        eff = effective({}, desc)
        values = {"vacuum.eco": _S("docked"), "sensor.area": _S("0", {"unit_of_measurement": "m²"}),
                  "select.mode": _S("mop_after_vacuum")}
        state = {"used_ml": 0, "initialized": True, "last_reset_ts": 1}
        state, _ = tick.tick_device(_Hass(values), eff, state, now_ts=400000)
        self.assertEqual(sc.estimate_water_state(eff, state, {})["remaining_ml"], 4000)
        for ts, area in ((460000, "5"), (520000, "9")):
            values.update({"vacuum.eco": _S("cleaning"), "sensor.area": _S(area, {"unit_of_measurement": "m²"})})
            state, _ = tick.tick_device(_Hass(values), eff, state, now_ts=ts)
        # Home Assistant does not say which phase runs (#26). 5.17.0 holds the
        # floor water until the phase is known; a run that ends without a mop
        # wash between the phases is charged at every m2 of the labelled roller
        # estimate (10 ml/m2), and the balance stays known.
        self.assertEqual(state["used_ml"], 0)
        values["vacuum.eco"] = _S("docked")
        for minute in range(1, tick.PHASE_RESOLVE_IDLE_SECONDS // 60 + 2):
            state, _ = tick.tick_device(_Hass(values), eff, state, now_ts=520000 + minute * 60000)
        self.assertEqual(state["used_ml"], 90)
        self.assertFalse(state.get("accounting_incomplete"))
        estimate = sc.estimate_water_state(eff, state, {})
        self.assertEqual(estimate["remaining_ml"], 3910)
        self.assertEqual(estimate["estimate_method"], "sequential_phase_estimate")
        self.assertEqual(estimate["uncertainty_percent"], 75)
        self.assertEqual(estimate["uncertainty_source"], "prior")

    def test_explicit_user_rate_survives(self):
        desc = discovery.discover_descriptors(
            [{"entity_id": "vacuum.eco", "platform": "ecovacs", "device_id": "one"}],
            [{"id": "one", "manufacturer": "Ecovacs", "model_id": "k2iwaq"}], {})[0]
        cfg = {"vacuum_entity": "vacuum.eco", "usage_ml_per_m2": {"default": 2},
               "config_provenance": {"authored_fields": ["vacuum_entity", "usage_ml_per_m2"]}}
        self.assertEqual(effective({"configured_devices": [cfg]}, desc)["usage_ml_per_m2"]["default"], 2)

    def test_foreign_manufacturer_does_not_claim_id(self):
        d = discovery.discover_descriptors(
            [{"entity_id": "vacuum.other", "platform": "ecovacs", "device_id": "other"}],
            [{"id": "other", "manufacturer": "Unrelated vendor", "model_id": "k2iwaq"}], {})[0]
        self.assertIsNone(d["profile_key"])

    def test_regional_claims_do_not_become_unscoped_robot_capacities(self):
        import importlib
        profiles = importlib.import_module("vwmruntimepkg.profiles")
        catalog = profiles.CATALOG
        for key in ('ecovacs_deebot_t90_pro_omni', 'roborock_qrevo_curv_2_flow'):
            record = catalog[key]
            self.assertIsNone(record['reservoirs_ml']['robot_clean'])
            self.assertIsNone(record['reservoirs_ml']['robot_dirty'])
            self.assertTrue(any('ca/' in item['url'] for item in record['provenance']))
        qrevo = profiles.resolve_profile({'manufacturer': 'Roborock', 'model_id': 'roborock.vacuum.a245'})
        self.assertEqual(qrevo['tracked_reservoir'], 'dock_clean')
        self.assertEqual(qrevo['tracked_capacity_ml'], 4000)
