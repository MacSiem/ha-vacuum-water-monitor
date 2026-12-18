"""5.16.0 (audit J5-1): a sequential plan ("vacuum then mop") is never a silent 0 ml.

5.16.1 (#26): without an explicit current-phase status the interval is a
labelled estimate (every m2 at the robot's rate, wider band) and the balance
stays known; a mopping status is positive evidence and is counted; a sweeping
status is dry.

5.17.0: such a run is held until its phase is known; one that ends without a
mop wash between the phases is charged at its end as the same labelled
estimate (see test_5161_sequential_estimate / test_517_phase_detection).
"""
import unittest

from test_beta_runtime_path import _Hass, _S, descriptor, discovery, effective, sc, tick

BASE = {"used_ml": 0, "initialized": True, "last_area": 45.5, "last_status": "charging",
        "last_tick_ts": 9_940_000, "last_reset_ts": 0, "cycle_full_confirmed": True}


def roborock_like(mode, statuses, areas=(0, 10, 20, 30), settle=True):
    """Status-sensor robot with a selected cleaning plan (Dreame/Roborock shape)."""
    dev = dict(effective({}, descriptor("a97")), cleaning_mode_entity="select.robot_cleaning_mode")
    state, ts = dict(BASE), 10_000_000
    def sample(status, area, vacuum="cleaning"):
        return _Hass({
            "sensor.robot_status": _S(status), "vacuum.robot": _S(vacuum, {"status": status}),
            "sensor.robot_area": _S(str(area), {"unit_of_measurement": "m²"}),
            "select.robot_mop_mode": _S("standard"), "select.robot_mop_intensity": _S("medium"),
            "sensor.robot_dock_error": _S("ok"), "binary_sensor.robot_mop_attached": _S("on"),
            "select.robot_cleaning_mode": _S(mode)})
    for status, area in zip(statuses, areas):
        ts += 60_000
        state, _ = tick.tick_device(sample(status, area), dev, state, now_ts=ts)
    if settle:
        # Back at the dock; ten minutes later a run without a boundary is settled.
        for _ in range(tick.PHASE_RESOLVE_IDLE_SECONDS // 60 + 1):
            ts += 60_000
            state, _ = tick.tick_device(sample("charging", areas[len(statuses) - 1], "docked"), dev, state, now_ts=ts)
    return dev, state


def matter_rv50():
    entities = [
        {"entity_id": "vacuum.robot", "platform": "matter", "device_id": "test", "unique_id": "vac"},
        {"entity_id": "sensor.status", "platform": "matter", "device_id": "test", "unique_id": "status", "translation_key": "operational_state"},
        {"entity_id": "select.mode", "platform": "matter", "device_id": "test", "unique_id": "mode", "translation_key": "clean_mode"},
    ]
    desc = discovery.discover_descriptors(entities, [
        {"id": "test", "manufacturer": "Tapo", "model": "RV50 Pro Omni (1797)", "model_id": "1797"}], {})[0]
    return sc.build_vacuum_devices({}, {}, [desc])[0], effective({}, desc)


class SequentialPhaseTests(unittest.TestCase):
    def test_sequential_plan_without_a_phase_signal_is_a_labelled_estimate(self):
        for mode in ("mopping_after_sweeping", "vacuum_then_mop"):
            with self.subTest(mode=mode):
                dev, state = roborock_like(mode, ["cleaning"] * 4)
                self.assertFalse(state.get("accounting_incomplete"))
                self.assertNotIn("last_accounting_interruption", state)
                # 30 m2 at the model's 6 ml/m2, as if every m2 was mopped.
                self.assertAlmostEqual(state["used_ml"], 180, places=1)
                self.assertTrue(state["cycle_sequential_estimate"])
                estimate = sc.estimate_water_state(dev, state, {})
                self.assertEqual(estimate["remaining_ml"], 3820)
                self.assertEqual(estimate["estimate_method"], "sequential_phase_estimate")
                self.assertGreaterEqual(estimate["uncertainty_percent"], 75)

    def test_explicit_mopping_status_is_counted_and_sweeping_is_dry(self):
        dev, state = roborock_like("mopping_after_sweeping", ["sweeping", "sweeping", "mopping", "mopping"])
        # Only the two mopping minutes count: 20 m2 at the model's 6 ml/m2.
        self.assertAlmostEqual(state["used_ml"], 120, places=1)
        self.assertFalse(state.get("accounting_incomplete"))
        self.assertFalse(state.get("cycle_sequential_estimate"))
        self.assertEqual(sc.estimate_water_state(dev, state, {})["remaining_ml"], 3880)

    def test_sweeping_phase_alone_stays_known_and_dry(self):
        dev, state = roborock_like("vacuum_then_mop", ["sweeping"] * 4)
        self.assertEqual(state["used_ml"], 0)
        self.assertFalse(state.get("accounting_incomplete"))
        self.assertEqual(sc.estimate_water_state(dev, state, {})["remaining_ml"], 4000)

    def test_simultaneous_mode_is_unchanged(self):
        _, state = roborock_like("sweeping_and_mopping", ["cleaning"] * 4)
        self.assertAlmostEqual(state["used_ml"], 180, places=1)
        self.assertFalse(state.get("accounting_incomplete"))

    def test_tapo_matter_vacuum_then_mop_is_a_time_estimate_not_full(self):
        device, eff = matter_rv50()
        state, _ = tick.tick_device(_Hass({
            "vacuum.robot": _S("cleaning"), "sensor.status": _S("running"), "select.mode": _S("Vacuum then Mop"),
        }), eff, {"initialized": True, "used_ml": 0, "last_tick_ts": 1000000,
                  "last_status": "running", "last_reset_ts": 900000}, now_ts=1060000)
        self.assertEqual(state["used_ml"], 0)  # held until the run is over
        docked = _Hass({"vacuum.robot": _S("docked"), "sensor.status": _S("docked"),
                        "select.mode": _S("Vacuum then Mop")})
        for ts in range(1_120_000, 1_120_000 + (tick.PHASE_RESOLVE_IDLE_SECONDS + 60) * 1000, 60_000):
            state, _ = tick.tick_device(docked, eff, state, now_ts=ts)
        # One active minute at the labelled time estimate (7 ml/m2 x 1.2 m2/min).
        self.assertAlmostEqual(state["used_ml"], 8.4, places=1)
        self.assertFalse(state.get("accounting_incomplete"))
        estimate = sc.estimate_water_state(device, state, {})
        self.assertIsNotNone(estimate["remaining_ml"])
        self.assertEqual(estimate["estimate_method"], "sequential_phase_estimate")
        self.assertGreaterEqual(estimate["uncertainty_percent"], 75)


if __name__ == "__main__":
    unittest.main()
