"""Issue 32: a Dreame X50 Ultra task start must not make a verified balance unknown.

The signal mapping mirrors the reporting output from the issue (dreame_vacuum,
X50 Ultra profile). Values are synthetic. dreame_vacuum makes the CleanGenius,
CleanGenius mode, auto re-washing and auto re-cleaning selects unavailable while
a task runs; the order of those updates relative to the vacuum state varies.
"""
import unittest

from test_beta_runtime_path import _Hass, _S, discovery, effective, sc, tick

_refill = __import__(tick.__package__ + ".refill", fromlist=["apply_refill"]).apply_refill

KEYS = {
    "sensor.saubi_state": "state", "sensor.saubi_cleaned_area": "cleaned_area",
    "sensor.saubi_cleaning_time": "cleaning_time", "sensor.saubi_mop_pad": "mop_pad",
    "sensor.saubi_error": "error", "sensor.saubi_self_wash_base_status": "self_wash_base_status",
    "select.saubi_washing_mode": "washing_mode", "select.saubi_self_clean_frequency": "self_clean_frequency",
    "number.saubi_self_clean_area": "self_clean_area", "number.saubi_self_clean_time": "self_clean_time",
    "select.saubi_water_temperature": "water_temperature", "number.saubi_wetness_level": "wetness_level",
    "select.saubi_cleaning_route": "cleaning_route", "select.saubi_auto_rewashing": "auto_rewashing",
    "select.saubi_auto_recleaning": "auto_recleaning", "select.saubi_cleangenius": "cleangenius",
    "select.saubi_cleangenius_mode": "cleangenius_mode", "switch.saubi_smart_mop_washing": "smart_mop_washing",
    "switch.saubi_auto_water_refilling": "auto_water_refilling",
    "switch.saubi_customized_cleaning": "customized_cleaning",
    "switch.saubi_mop_washing_with_detergent": "mop_washing_with_detergent",
    "switch.saubi_mopping_with_detergent": "mopping_with_detergent",
    "switch.saubi_auto_mount_mop": "auto_mount_mop",
    "sensor.saubi_clean_water_tank_status": "clean_water_tank_status",
    "sensor.saubi_dirty_water_tank_status": "dirty_water_tank_status",
    "sensor.saubi_low_water_warning": "low_water_warning", "sensor.saubi_drainage_status": "drainage_status",
    "sensor.saubi_station_drainage_status": "station_drainage_status",
    "select.saubi_cleaning_mode": "cleaning_mode", "select.saubi_mop_pad_humidity": "mop_pad_humidity",
}
IDLE = {
    "vacuum.saubi": ("docked", {}), "sensor.saubi_state": ("charging_completed", {}),
    "sensor.saubi_cleaned_area": ("45", {"unit_of_measurement": "m²"}),
    "sensor.saubi_cleaning_time": ("50", {"unit_of_measurement": "min"}),
    "sensor.saubi_mop_pad": ("installed", {}), "sensor.saubi_error": ("no_error", {}),
    "sensor.saubi_self_wash_base_status": ("idle", {}), "select.saubi_washing_mode": ("standard", {}),
    "select.saubi_self_clean_frequency": ("by_area", {}),
    "number.saubi_self_clean_area": ("20", {"min": 10, "max": 35, "unit_of_measurement": "m²"}),
    "number.saubi_self_clean_time": ("25", {"min": 10, "max": 50, "unit_of_measurement": "min"}),
    "select.saubi_water_temperature": ("normal", {}), "number.saubi_wetness_level": ("16", {"min": 1, "max": 32}),
    "select.saubi_cleaning_route": ("standard", {}), "select.saubi_auto_rewashing": ("in_deep_mode", {}),
    "select.saubi_auto_recleaning": ("in_deep_mode", {}), "select.saubi_cleangenius": ("routine_cleaning", {}),
    "select.saubi_cleangenius_mode": ("vacuum_and_mop", {}), "switch.saubi_smart_mop_washing": ("on", {}),
    "switch.saubi_auto_water_refilling": ("off", {}), "switch.saubi_customized_cleaning": ("off", {}),
    "switch.saubi_mop_washing_with_detergent": ("off", {}), "switch.saubi_mopping_with_detergent": ("off", {}),
    "switch.saubi_auto_mount_mop": ("on", {}), "sensor.saubi_clean_water_tank_status": ("installed", {}),
    "sensor.saubi_dirty_water_tank_status": ("installed", {}), "sensor.saubi_low_water_warning": ("no_warning", {}),
    "sensor.saubi_drainage_status": ("idle", {}), "sensor.saubi_station_drainage_status": ("idle", {}),
    "select.saubi_cleaning_mode": ("sweeping_and_mopping", {}), "select.saubi_mop_pad_humidity": ("moist", {}),
}
LOCKED = ("select.saubi_cleangenius", "select.saubi_cleangenius_mode",
          "select.saubi_auto_rewashing", "select.saubi_auto_recleaning")
U = "unavailable"


def x50_device(rate=True):
    entities = [dict(entity_id="vacuum.saubi", platform="dreame_vacuum", device_id="d1", unique_id="saubi")]
    entities += [dict(entity_id=e, platform="dreame_vacuum", device_id="d1", translation_key=k,
                      unique_id="saubi_" + k) for e, k in KEYS.items()]
    states = {e: {"state": "on", "attributes": {}} for e in KEYS}
    desc = discovery.discover_descriptors(
        entities, [dict(id="d1", manufacturer="Dreametech™", model="dreame.vacuum.r2538z")], states)[0]
    dev = effective({}, desc)
    # The reporter also mapped the station tank status sensors by hand.
    dev.update(dock_clean_water_sensor="sensor.saubi_clean_water_tank_status",
               dock_dirty_water_sensor="sensor.saubi_dirty_water_tank_status")
    if rate:
        # Synthetic whole-cycle rate: the X50 profile publishes none.
        dev["usage_ml_per_m2"] = {"default": 10}
    return dev


class Robot:
    """Applies one Home Assistant state change per tick, like the event ticker."""

    def __init__(self, dev):
        self.dev = dev
        self.values = {e: _S(v, dict(a)) for e, (v, a) in IDLE.items()}
        self.state = {}
        self.now = 10_000_000

    def tick(self, dt=5_000, **changes):
        for entity, value in changes.items():
            entity = entity.replace("__", ".")
            self.values[entity] = _S(value, self.values[entity].attributes)
        self.now += dt
        self.state, _ = tick.tick_device(_Hass(self.values), self.dev, self.state, now_ts=self.now)
        return self

    def lock(self, dt=5_000, mode_too=True):
        changes = {e.replace(".", "__"): U for e in LOCKED}
        if mode_too:
            changes["select__saubi_cleaning_mode"] = U
        return self.tick(dt, **changes)

    def refilled_at_dock(self):
        self.tick()
        _refill(self.state, self.now, "service", rebaseline=True)
        for _ in range(3):
            self.tick(60_000)
        assert self.known, self.state
        return self

    def clean(self, areas=("0", "1", "2", "3", "5")):
        for area in areas:
            self.tick(30_000, sensor__saubi_cleaned_area=area)
        return self

    @property
    def known(self):
        return sc.estimate_water_state(self.dev, self.state, {}).get("remaining_ml") is not None

    @property
    def reasons(self):
        return (self.state.get("last_accounting_interruption") or {}).get("reasons") or []


def start(robot, order, mode_too=True):
    if order == "vacuum_then_selects":
        robot.tick(vacuum__saubi="cleaning", sensor__saubi_state="sweeping_and_mopping")
        for entity in LOCKED + (("select.saubi_cleaning_mode",) if mode_too else ()):
            robot.tick(1_000, **{entity.replace(".", "__"): U})
    elif order == "selects_then_vacuum":
        robot.lock(mode_too=mode_too)
        robot.tick(1_000, vacuum__saubi="cleaning", sensor__saubi_state="sweeping_and_mopping")
    elif order == "same_update":
        robot.values.update({e: _S(U) for e in LOCKED + (("select.saubi_cleaning_mode",) if mode_too else ())})
        robot.tick(vacuum__saubi="cleaning", sensor__saubi_state="sweeping_and_mopping")
    elif order == "prewash_vacuum_docked":
        # Pre-wash at the station: the robot state says washing while the
        # vacuum entity still reports docked.
        robot.lock(mode_too=mode_too)
        robot.tick(sensor__saubi_state="washing", sensor__saubi_self_wash_base_status="washing")
        robot.tick(30_000)
        robot.tick(sensor__saubi_state="clean_add_water", sensor__saubi_self_wash_base_status="idle")
        robot.tick(vacuum__saubi="cleaning", sensor__saubi_state="sweeping_and_mopping")
    elif order == "dock_wash_reported_first":
        # The station status can update a moment before the robot state.
        robot.lock(mode_too=mode_too)
        robot.tick(sensor__saubi_self_wash_base_status="washing")
        robot.tick(sensor__saubi_state="washing")
        robot.tick(30_000, sensor__saubi_self_wash_base_status="idle")
        robot.tick(vacuum__saubi="cleaning", sensor__saubi_state="sweeping_and_mopping")
    elif order == "prewash_then_selects":
        robot.tick(sensor__saubi_state="washing", sensor__saubi_self_wash_base_status="washing")
        robot.lock(mode_too=mode_too)
        robot.tick(30_000, vacuum__saubi="cleaning", sensor__saubi_state="sweeping_and_mopping",
                   sensor__saubi_self_wash_base_status="idle")
    elif order == "prewash_vacuum_cleaning":
        robot.values.update({e: _S(U) for e in LOCKED + (("select.saubi_cleaning_mode",) if mode_too else ())})
        robot.tick(vacuum__saubi="cleaning", sensor__saubi_state="washing",
                   sensor__saubi_self_wash_base_status="washing")
        robot.tick(30_000, sensor__saubi_state="sweeping_and_mopping", sensor__saubi_self_wash_base_status="idle")
    else:
        raise AssertionError(order)
    return robot


PREWASH_ORDERS = ("prewash_vacuum_docked", "dock_wash_reported_first", "prewash_then_selects",
                  "prewash_vacuum_cleaning")
ORDERS = ("vacuum_then_selects", "selects_then_vacuum", "same_update", "prewash_vacuum_docked",
          "dock_wash_reported_first", "prewash_then_selects", "prewash_vacuum_cleaning")


class Issue32TaskStartSequence(unittest.TestCase):
    def test_x50_mapping_matches_the_reported_bindings(self):
        dev = x50_device()
        self.assertEqual(dev["profile_key"], "dreame_x50_ultra")
        self.assertEqual(dev["integration_adapter"], "dreame_vacuum")
        for role, entity in (("status_sensor", "sensor.saubi_state"), ("area_sensor", "sensor.saubi_cleaned_area"),
                             ("cleaning_mode_entity", "select.saubi_cleaning_mode"),
                             ("context_cleangenius_entity", "select.saubi_cleangenius"),
                             ("context_cleangenius_mode_entity", "select.saubi_cleangenius_mode"),
                             ("context_auto_rewashing_entity", "select.saubi_auto_rewashing"),
                             ("context_auto_recleaning_entity", "select.saubi_auto_recleaning"),
                             ("dock_status_sensor", "sensor.saubi_self_wash_base_status")):
            self.assertEqual(dev[role], entity)

    def test_task_start_keeps_verified_balance_in_every_order(self):
        for order in ORDERS:
            for mode_too in (True, False):
                with self.subTest(order=order, cleaning_mode_locked=mode_too):
                    robot = start(Robot(x50_device()).refilled_at_dock(), order, mode_too)
                    self.assertTrue(robot.known, robot.reasons)
                    self.assertNotIn("observed_setting_unavailable", robot.reasons)
                    robot.clean()
                    self.assertTrue(robot.known, robot.reasons)
                    self.assertFalse(robot.state.get("accounting_incomplete", False))
                    # 5 m² at the synthetic 10 ml/m² from the pre-run settings,
                    # plus the labelled rotating-pad wash dose (120 ml) for a
                    # station pre-wash.
                    prewash = order in PREWASH_ORDERS
                    self.assertEqual(robot.state["used_ml"], 50 + (120 if prewash else 0))
                    context = robot.state["last_consumption_context"]
                    self.assertEqual(context["settings"]["cleaning_mode"], "sweeping_and_mopping")
                    self.assertEqual(context["observed_settings"]["cleangenius"]["value"], "routine_cleaning")
                    self.assertEqual(context["observed_settings"]["auto_rewashing"]["value"], "in_deep_mode")

    def test_controls_unlocked_after_run_are_verified(self):
        robot = start(Robot(x50_device()).refilled_at_dock(), "prewash_vacuum_docked").clean()
        robot.tick(vacuum__saubi="returning", sensor__saubi_state="returning")
        robot.tick(vacuum__saubi="docked", sensor__saubi_state="charging")
        robot.tick(**{e.replace(".", "__"): IDLE[e][0] for e in LOCKED + ("select.saubi_cleaning_mode",)})
        self.assertTrue(robot.known, robot.reasons)
        self.assertNotIn("dreame_lock_failed_reset", robot.state)

    def test_settings_lost_without_a_fresh_pre_run_reading_still_withhold(self):
        # Controls unavailable at the dock for longer than one observation window.
        robot = Robot(x50_device()).refilled_at_dock().lock()
        for _ in range(4):
            robot.tick(60_000)
        robot.tick(sensor__saubi_state="washing", sensor__saubi_self_wash_base_status="washing")
        self.assertTrue(robot.known)
        self.assertTrue(robot.state["cycle_degraded_setting"])
        self.assertIn("observed_setting_unavailable", robot.state["cycle_degraded_reasons"])
        self.assertFalse(robot.state["session_accounting_valid"])

    def test_prewash_after_an_observation_gap_does_not_start_a_lock(self):
        robot = Robot(x50_device()).refilled_at_dock()
        robot.lock(dt=240_000)  # No settled-dock observation for four minutes.
        robot.tick(sensor__saubi_state="washing", sensor__saubi_self_wash_base_status="washing")
        self.assertTrue(robot.state["cycle_degraded_setting"])
        self.assertIn("observed_setting_unavailable", robot.state["cycle_degraded_reasons"])
        self.assertFalse(robot.state["session_accounting_valid"])

    def test_process_restart_during_prewash_discards_the_cached_settings(self):
        robot = Robot(x50_device()).refilled_at_dock().lock()
        robot.tick(sensor__saubi_state="washing", sensor__saubi_self_wash_base_status="washing")
        self.assertTrue(robot.known)
        epoch = tick._DREAME_PROCESS_EPOCH
        try:
            tick._DREAME_PROCESS_EPOCH = "restarted"
            robot.tick(30_000)
            self.assertTrue(robot.state["cycle_degraded_setting"])
            self.assertIn("observed_setting_unavailable", robot.state["cycle_degraded_reasons"])
            self.assertFalse(robot.state["session_accounting_valid"])
        finally:
            tick._DREAME_PROCESS_EPOCH = epoch

    def test_area_gap_during_locked_run_is_not_bridged(self):
        # H2: on a labelled estimate, a brief 10 s gap during a locked Dreame
        # run bridges using the continuous area counter and marks the cycle
        # degraded. Strict/user-calibrated profiles keep refusing the bridge.
        robot = start(Robot(x50_device()).refilled_at_dock(), "prewash_vacuum_docked").clean(("0", "2"))
        self.assertTrue(robot.known)
        robot.tick(10_000, sensor__saubi_cleaned_area=U)
        robot.tick(10_000, sensor__saubi_cleaned_area="4")
        self.assertTrue(robot.known)
        self.assertEqual(robot.state.get("bridged_gaps", 0), 1)
        self.assertTrue(robot.state.get("cycle_degraded_setting"))
        self.assertIn("gap_bridged_locked_settings", robot.state.get("cycle_degraded_reasons") or [])
        self.assertFalse(robot.state.get("session_accounting_valid"))

        strict_dev = {**x50_device(), "accounting_evidence": "explicit_user_configuration",
                      "consumption_calibration": {"source": "explicit_user_configuration"}}
        strict_robot = start(Robot(strict_dev).refilled_at_dock(), "prewash_vacuum_docked").clean(("0", "2"))
        self.assertTrue(strict_robot.known)
        strict_robot.tick(10_000, sensor__saubi_cleaned_area=U)
        strict_robot.tick(10_000, sensor__saubi_cleaned_area="4")
        self.assertFalse(strict_robot.known)
        self.assertEqual(strict_robot.state.get("bridged_gaps", 0), 0)

    def test_unlocked_setting_change_after_run_is_detected(self):
        robot = start(Robot(x50_device()).refilled_at_dock(), "prewash_vacuum_docked").clean()
        robot.tick(vacuum__saubi="docked", sensor__saubi_state="charging")
        robot.tick(select__saubi_cleangenius="deep_cleaning")
        self.assertIn("dreame_lock_failed_reset", robot.state)

    def test_out_of_the_box_x50_keeps_a_labelled_estimate(self):
        # No user rate: the X50 uses the labelled rotating-pad class prior
        # (7 ml/m², 50 % uncertainty) through the CleanGenius lock.
        dev = x50_device(rate=False)
        self.assertEqual(dev["estimate_basis"], "class_prior")
        self.assertEqual(dev["uncertainty_percent"], 50)
        self.assertEqual(dev["mop_system"], "rotating_pads")
        robot = start(Robot(dev).refilled_at_dock(), "vacuum_then_selects")
        self.assertTrue(robot.known)
        robot.clean()
        self.assertTrue(robot.known, robot.reasons)
        self.assertNotIn("observed_setting_unavailable", robot.reasons)
        self.assertNotIn("missing_area_rate", robot.reasons)
        self.assertEqual(robot.state["used_ml"], 35)
        water = sc.estimate_water_state(dev, robot.state, {})
        self.assertEqual(water["remaining_ml"], 4500 - 35)

    def test_dreame_mop_pad_humidity_maps_to_intensity_bands(self):
        # dreame_vacuum mop_pad_humidity: slightly_dry < moist < wet.
        for humidity, expected in (("slightly_dry", 24.5), ("moist", 35), ("wet", 45.5)):
            with self.subTest(humidity=humidity):
                robot = Robot(x50_device(rate=False))
                robot.values["select.saubi_mop_pad_humidity"] = _S(humidity)
                robot = start(robot.refilled_at_dock(), "vacuum_then_selects").clean()
                self.assertTrue(robot.known, robot.reasons)
                self.assertIsNone(robot.state.get("intensity_unmapped"))
                self.assertAlmostEqual(robot.state["used_ml"], expected)

if __name__ == "__main__":
    unittest.main()
