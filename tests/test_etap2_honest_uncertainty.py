"""Stage 2 Package B: honest cold-start uncertainty bands and water alert safety."""

from __future__ import annotations

import asyncio
import importlib
import sys
import types
import unittest
from unittest.mock import patch

from test_beta_runtime_path import sc
from test_user_device_removal import storage

estimation = sc.estimation


def _load_notifications():
    core = types.ModuleType("homeassistant.core")
    core.HomeAssistant = object
    core.callback = lambda fn: fn
    disp = types.ModuleType("homeassistant.helpers.dispatcher")
    disp.async_dispatcher_connect = lambda hass, signal, target: (lambda: None)
    ev = types.ModuleType("homeassistant.helpers.event")
    ev.async_call_later = lambda hass, delay, action: (lambda: None)
    entity_stub = types.ModuleType("vwmruntimepkg.entity")
    entity_stub.vacuum_display_name = lambda hass, entity_id: entity_id
    with patch.dict(sys.modules, {
        "homeassistant.core": core,
        "homeassistant.helpers.dispatcher": disp,
        "homeassistant.helpers.event": ev,
        "vwmruntimepkg.entity": entity_stub,
    }):
        spec = importlib.util.spec_from_file_location(
            "vwm_etap2_notifications",
            sc.__file__.replace("sensor_calculations.py", "notifications.py"),
        )
        mod = importlib.util.module_from_spec(spec)
        mod.__package__ = "vwmruntimepkg"
        spec.loader.exec_module(mod)
        return mod


notifications = _load_notifications()


class HonestUncertaintyPackageBTests(unittest.TestCase):
    def test_residual_band_does_not_cap_cold_start_at_40_percent(self):
        self.assertEqual(estimation.residual_band_percent([], 20), 20)
        self.assertEqual(estimation.residual_band_percent([], 50), 50)
        self.assertEqual(estimation.residual_band_percent([], 65), 65)
        self.assertEqual(estimation.residual_band_percent([], 75), 75)
        self.assertEqual(estimation.residual_band_percent([], 95), estimation.MAX_TOTAL_BAND_PERCENT)

    def test_estimate_water_state_reports_basis_band_before_first_calibration(self):
        cases = (
            ("roborock_s8_maxv_ultra", "owner_device", 20, False),
            ("roborock_qrevo_curv_2_flow", "class_prior", 50, False),
            ("dreame_x40_ultra", "generic_prior", 65, False),
            ("roborock_qrevo_curv_2_flow", "class_prior", 75, True),
        )
        for profile_key, basis, expected, time_prior in cases:
            with self.subTest(profile_key=profile_key, time_prior=time_prior):
                device = {"vacuum_entity": "vacuum.r", "profile_key": profile_key,
                          "tracked_capacity_ml": 4000, "mop_attached_sensor": "binary_sensor.mop"}
                state = {"initialized": True, "used_ml": 200, "last_reset_ts": 1000,
                         "cycle_full_confirmed": True, "time_prior_active": time_prior}
                est = sc.estimate_water_state(device, state, {})
                self.assertEqual(est["estimate_basis"], basis)
                self.assertEqual(est["uncertainty_percent"], expected)
                self.assertEqual(est["uncertainty_source"], "prior")
                self.assertEqual(est["uncertainty_refills"], 0)

    def test_calibrated_users_are_unchanged(self):
        self.assertEqual(estimation.residual_band_percent([3.0], 50), estimation.ONE_TANK_MIN_BAND_PERCENT)
        self.assertEqual(estimation.residual_band_percent([30.0], 50), estimation.MAX_BAND_PERCENT)
        self.assertEqual(estimation.residual_band_percent([1.0, -1.0, 0.5], 65), estimation.MIN_BAND_PERCENT)
        self.assertEqual(estimation.residual_band_percent([12.0, -10.0, 9.0, 8.0, -11.0], 65),
                         estimation.residual_band_percent([12.0, -10.0, 9.0, 8.0, -11.0], 40))

    def test_water_alerts_no_alarm_after_refill_no_duplicates_and_clean_escalation(self):
        for band in (50, 65, 75):
            with self.subTest(band=band):
                low_after_refill = sc.conservative_remaining_percent(4000, 0, band)
                self.assertEqual(low_after_refill, 100.0)
                est_full = {"source": "stored_estimate", "state_reason": None, "total_ml": 4000,
                            "used_ml": 0, "remaining_ml": 4000, "remaining_percent": 100.0,
                            "remaining_percent_low": low_after_refill, "uncertainty_percent": band}
                self.assertEqual(sc.water_level_alert(est_full, 25, 10), "ok")
                tank = {"initialized": True, "last_reset_ts": 1000, "cycle_full_confirmed": True}
                settings = {"warning_threshold": 25, "critical_threshold": 10}
                self.assertIsNone(notifications.current_event(est_full, settings, tank))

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

        device = {"vacuum_entity": "vacuum.r"}
        settings = {"warning_threshold": 25, "critical_threshold": 10}
        config = {"events": {"warning": True, "critical": True, "empty": True, "unknown": False}}

        async def _scenario():
            # Right after refill with 65 % cold band: no alert.
            tank1 = {"initialized": True, "last_reset_ts": 1000, "cycle_full_confirmed": True}
            est1 = {"source": "stored_estimate", "total_ml": 4000, "remaining_percent": 100.0,
                    "remaining_percent_low": sc.conservative_remaining_percent(4000, 0, 65),
                    "uncertainty_percent": 65}
            await notifier._evaluate_robot(device, tank1, est1, settings, config, await store.async_get_notification_state())
            self.assertEqual(sent, [])

            # Conservative remaining drops to 17.5 % (warning): sent once across repeated ticks.
            est_warn = {"source": "stored_estimate", "total_ml": 4000, "remaining_percent": 50.0,
                        "remaining_percent_low": sc.conservative_remaining_percent(4000, 2000, 65),
                        "uncertainty_percent": 65}
            for _ in range(3):
                await notifier._evaluate_robot(device, tank1, est_warn, settings, config, await store.async_get_notification_state())
            self.assertEqual(sent, [("vacuum.r", "warning")])

            # Escalation to critical: sent once.
            est_crit = {"source": "stored_estimate", "total_ml": 4000, "remaining_percent": 42.5,
                        "remaining_percent_low": sc.conservative_remaining_percent(4000, 2300, 65),
                        "uncertainty_percent": 65}
            for _ in range(2):
                await notifier._evaluate_robot(device, tank1, est_crit, settings, config, await store.async_get_notification_state())
            self.assertEqual(sent, [("vacuum.r", "warning"), ("vacuum.r", "critical")])

            # After confirmed full refill: dismissed and no immediate alarm.
            tank2 = {"initialized": True, "last_reset_ts": 2000, "cycle_full_confirmed": True}
            await notifier._evaluate_robot(device, tank2, est1, settings, config, await store.async_get_notification_state())
            self.assertIn("vacuum.r", dismissed)
            self.assertEqual(sent, [("vacuum.r", "warning"), ("vacuum.r", "critical")])

        asyncio.run(_scenario())

    def test_pre_517_calibrated_without_residuals_caps_cold_band_at_40_percent(self):
        cases = (
            ("owner_device", 20, 20),
            ("class_prior", 50, 40),
            ("generic_prior", 65, 40),
        )
        for basis, uncal_expected, cal_expected in cases:
            for samples in (0, 1, 2, 6):
                expected = uncal_expected if samples == 0 else cal_expected
                with self.subTest(mode="simultaneous", basis=basis, samples=samples):
                    state = {
                        "initialized": True,
                        "used_ml": 200,
                        "last_reset_ts": 1000,
                        "cycle_full_confirmed": True,
                        "calibration_samples": samples,
                        "calibration_factor": 1.2 if samples else 1.0,
                        "estimator_version": estimation.ESTIMATOR_VERSION,
                        "estimator_residuals": {"simultaneous": [], "sequential": []},
                    }
                    band = estimation.estimate_band(state, basis)
                    self.assertEqual(band["percent"], expected)
                    self.assertEqual(band["n"], 0)
                    self.assertEqual(band["source"], "prior")
                with self.subTest(mode="sequential", basis=basis, samples=samples):
                    state = {
                        "initialized": True,
                        "used_ml": 200,
                        "last_reset_ts": 1000,
                        "cycle_full_confirmed": True,
                        "last_run_mode": "sequential",
                        "calibration_sequential": {
                            "log_factors": [0.1] * samples,
                            "factor": 1.1 if samples else 1.0,
                            "samples": samples,
                        },
                        "estimator_version": estimation.ESTIMATOR_VERSION,
                        "estimator_residuals": {"simultaneous": [], "sequential": []},
                    }
                    band = estimation.estimate_band(state, basis)
                    self.assertEqual(band["percent"], expected)
                    self.assertEqual(band["mode"], "sequential")
                    self.assertEqual(band["n"], 0)

        # Modifiers continue to work unchanged alongside the cap.
        base_cal = {
            "initialized": True, "used_ml": 200, "last_reset_ts": 1000,
            "calibration_samples": 2, "calibration_factor": 1.2,
            "estimator_version": estimation.ESTIMATOR_VERSION,
            "estimator_residuals": {"simultaneous": [], "sequential": []},
        }
        self.assertEqual(estimation.estimate_band(base_cal, "generic_prior", time_prior=True)["percent"], 75)
        self.assertEqual(
            estimation.estimate_band({**base_cal, "cycle_degraded_setting": True}, "class_prior")["percent"],
            40 + estimation.DEGRADED_SETTING_BAND_PERCENT,
        )
        self.assertEqual(
            estimation.estimate_band({**base_cal, "cycle_unmeasured_tray_cleaning": True}, "class_prior")["percent"],
            40 + estimation.TRAY_CLEANING_BAND_PERCENT,
        )
        pooled_state = {
            "initialized": True, "used_ml": 200, "last_reset_ts": 1000,
            "calibration_samples": 0, "calibration_basis": "robot_pooled",
            "estimator_version": estimation.ESTIMATOR_VERSION,
            "estimator_residuals": {"simultaneous": [], "sequential": []},
        }
        self.assertEqual(estimation.estimate_band(pooled_state, "class_prior")["percent"], 50)
        fw_state = {
            "initialized": True, "used_ml": 200, "last_reset_ts": 1000,
            "calibration_samples": 0, "calibration_basis": "firmware_carried",
            "estimator_version": estimation.ESTIMATOR_VERSION,
            "estimator_residuals": {"simultaneous": [], "sequential": []},
        }
        self.assertEqual(
            estimation.estimate_band(fw_state, "class_prior")["percent"],
            50 + estimation.FIRMWARE_CARRY_EXTRA_BAND_PERCENT,
        )


if __name__ == "__main__":
    unittest.main()
