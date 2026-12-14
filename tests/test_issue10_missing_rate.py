"""Real Tapo/Matter profile: no invented dose and no misleading refill fix."""
import importlib
import unittest

from test_beta_runtime_path import _Hass, _S, discovery, effective, sc, tick

health = importlib.import_module("vwmruntimepkg.health")


class MatterMissingRateTests(unittest.TestCase):
    def test_idle_does_not_erase_missing_rate_but_a_valid_dose_does(self):
        state = {}
        tick._record_accounting(state, "active_time", None, None, "missing_time_rate")
        tick._record_accounting(state, "active_time", None, None, "not_cleaning")
        self.assertEqual(state["missing_usage_rate_reason"], "missing_time_rate")
        tick._record_accounting(state, "wash", 100, "user_calibration", None)
        self.assertEqual(state["missing_usage_rate_reason"], "missing_time_rate")
        tick._record_accounting(state, "active_time", 5, "user_calibration", None)
        self.assertIsNone(state["missing_usage_rate_reason"])

    def _matter_rv50(self):
        entities = [
            {"entity_id": "vacuum.robot", "platform": "matter", "device_id": "test", "unique_id": "vac"},
            {"entity_id": "sensor.status", "platform": "matter", "device_id": "test", "unique_id": "status", "translation_key": "operational_state"},
            {"entity_id": "select.mode", "platform": "matter", "device_id": "test", "unique_id": "mode", "translation_key": "clean_mode"},
        ]
        desc = discovery.discover_descriptors(entities, [
            {"id": "test", "manufacturer": "Tapo", "model": "RV50 Pro Omni (1797)", "model_id": "1797"}
        ], {})[0]
        return desc, sc.build_vacuum_devices({}, {}, [desc])[0], effective({}, desc)

    def test_actual_profile_charges_active_time_at_the_labelled_estimate(self):
        """5.16.0 (#10): Matter reports no area; active mopping time is charged at
        the rotating-pad class prior times a typical pace, labelled with a wider band."""
        desc, device, eff = self._matter_rv50()
        self.assertEqual(desc["profile_key"], "tapo_rv50_pro_omni")
        self.assertEqual(eff.get("usage_ml_per_active_minute"), {})
        state, _ = tick.tick_device(_Hass({
            "vacuum.robot": _S("cleaning"), "sensor.status": _S("running"),
            "select.mode": _S("Vacuum and Mop;Deep Clean"),
        }), eff, {"initialized": True, "used_ml": 100, "last_tick_ts": 1000000,
                  "last_status": "running", "last_reset_ts": 900000}, now_ts=1060000)
        # Matter cleaning mode names no water level: default 7 ml/m2 x 1.2 m2/min, one minute
        self.assertAlmostEqual(state["used_ml"], 108.4, places=1)
        self.assertIsNone(state.get("last_accounting_reason"))
        self.assertEqual(state["last_accounting_evidence"], "labeled_estimate")
        self.assertTrue(state["time_prior_active"])
        estimate = sc.estimate_water_state(device, state, {})
        self.assertIsNotNone(estimate["remaining_ml"])
        self.assertEqual(estimate["uncertainty_percent"], 75)
        self.assertEqual(estimate["estimate_method"], "active_time_prior")
        report = health.robot_health(device, eff, state, estimate)
        self.assertNotIn("missing_usage_rate", [c["id"] for c in report["checks"]])

    def test_own_time_rate_replaces_the_labelled_estimate(self):
        _, _, eff = self._matter_rv50()
        eff = {**eff, "usage_ml_per_active_minute": {"default": 3}, "accounting_evidence": "user_calibration",
               "time_accounting_evidence": "user_calibration"}
        state, _ = tick.tick_device(_Hass({
            "vacuum.robot": _S("cleaning"), "sensor.status": _S("running"), "select.mode": _S("Vacuum and Mop"),
        }), eff, {"initialized": True, "used_ml": 0, "last_tick_ts": 1000000,
                  "last_status": "running", "last_reset_ts": 900000}, now_ts=1060000)
        self.assertAlmostEqual(state["used_ml"], 3, places=1)
        self.assertFalse(state.get("time_prior_active"))

    def test_robot_without_estimate_still_reports_missing_rate(self):
        """No labelled estimate (unknown model): still no invented dose."""
        _, device, eff = self._matter_rv50()
        eff = {k: v for k, v in eff.items() if k not in ("estimate_basis", "usage_ml_per_m2")}
        state, _ = tick.tick_device(_Hass({
            "vacuum.robot": _S("cleaning"), "sensor.status": _S("running"),
            "select.mode": _S("Vacuum and Mop;Deep Clean"),
        }), eff, {"initialized": True, "used_ml": 100, "last_tick_ts": 1000000,
                  "last_status": "running", "last_reset_ts": 900000}, now_ts=1060000)
        self.assertEqual(state["used_ml"], 100)
        self.assertEqual(state["last_accounting_reason"], "missing_time_rate")

    def test_missing_rate_is_distinct_from_an_incomplete_balance(self):
        for reason in ("missing_time_rate", "missing_area_rate", "missing_wash_rate", "missing_intensity_factor"):
            with self.subTest(reason=reason):
                result = health.robot_health({"vacuum_entity": "vacuum.robot"}, {},
                    {"last_accounting_reason": reason},
                    {"total_ml": 3000, "initialized": True, "state_reason": "accounting_incomplete"})
                self.assertEqual(result["checks"][0]["id"], "missing_usage_rate")
                self.assertEqual(result["status"], "action_needed")
                self.assertFalse(any(c["fix"] == "confirm_full" for c in result["checks"]))
