"""PROD 12.12.2026, Roborock S8 MaxV Ultra (native roborock, VWM 5.14.4).

Refill at 14:44, a run from 15:16 with room settings (cleaning_mode=mop,
mop_intensity=intense, mop_mode=standard) and dock washes. At 15:21:11 the
robot entered the next room and changed cleaning_mode to vac_and_mop, at
15:21:20 mop_intensity to standard. The area counter reports every ~16 s
(0.6 at 15:20:53, 0.9 at 15:21:10, 1.6 at 15:21:36). 5.14.4 read the 0.6 -> 0.9
interval together with the new mode, discarded it and left the tank unknown
(accounting_context_changed) for the remaining 17.8 m² and the washes.

The states are synthetic, in the order and at the times of the PROD record.
"""
import unittest
from datetime import datetime, timezone

from test_beta_runtime_path import SIGNALS, _Hass, _S, descriptor, effective, sc, tick

S8_SIGNALS = {**SIGNALS, "select.robot_cleaning_mode": "cleaning_mode"}


def ts(clock):
    return int(datetime.fromisoformat(f"2026-12-12T{clock}+01:00").astimezone(timezone.utc).timestamp() * 1000)


def states(status, vac, area, mode, intensity):
    return _Hass({
        "vacuum.robot": _S(vac, {"status": status}), "sensor.robot_status": _S(status),
        "sensor.robot_area": _S(str(area), {"unit_of_measurement": "m²"}),
        "select.robot_mop_mode": _S("standard"), "select.robot_mop_intensity": _S(intensity),
        "select.robot_cleaning_mode": _S(mode), "sensor.robot_dock_error": _S("ok"),
        "binary_sensor.robot_mop_attached": _S("on")})


def prod_run(change_ticks):
    """Return [(clock, state, estimate)] for the run; ``change_ticks`` are the
    ticks at which the scheduler evaluated the room change."""
    device = effective({}, descriptor(signals=S8_SIGNALS))
    state = {"used_ml": 0, "initialized": True, "last_area": 25.3, "last_status": "charging",
             "last_tick_ts": ts("14:44:00"), "last_reset_ts": ts("14:44:00"), "cycle_full_confirmed": True}
    timeline = [("14:44:30", "charging", "docked", 25.3, "mop", "intense")]
    # The task starts; Roborock restarts its per-task area counter at zero.
    timeline += [("15:16:00", "cleaning", "cleaning", 0, "mop", "intense"),
                 ("15:18:30", "cleaning", "cleaning", 0, "mop", "intense")]
    for clock, area in (("15:19:51", 0.1), ("15:20:07", 0.2), ("15:20:23", 0.3), ("15:20:39", 0.5),
                        ("15:20:55", 0.6)):
        timeline.append((clock, "cleaning", "cleaning", area, "mop", "intense"))
    timeline += change_ticks
    # After the change: 17.8 m² more in vac_and_mop/standard, area every 16 s,
    # two washes on the way and the final wash at the dock.
    clock = 15 * 3600 + 21 * 60 + 36
    hms = lambda t: f"{t // 3600:02d}:{t % 3600 // 60:02d}:{t % 60:02d}"
    tenths = list(range(16, 187, 5)) + [187]
    for index, tenth in enumerate(tenths):
        area = tenth / 10
        timeline.append((hms(clock), "cleaning", "cleaning", area, "vac_and_mop", "standard"))
        clock += 16
        if index in (8, 22):
            timeline += [(hms(clock), "going_to_wash_the_mop", "cleaning", area, "vac_and_mop", "standard"),
                         (hms(clock + 30), "washing_the_mop", "cleaning", area, "vac_and_mop", "standard"),
                         (hms(clock + 100), "cleaning", "cleaning", area, "vac_and_mop", "standard")]
            clock += 116
    timeline += [(hms(clock), "returning_home", "returning", 18.7, "vac_and_mop", "standard"),
                 (hms(clock + 60), "washing_the_mop", "docked", 18.7, "vac_and_mop", "standard"),
                 (hms(clock + 150), "charging", "docked", 18.7, "vac_and_mop", "standard")]
    results = []
    for clock, status, vac, area, mode, intensity in timeline:
        state, _ = tick.tick_device(states(status, vac, area, mode, intensity), device, state, now_ts=ts(clock))
        results.append((clock, state, sc.estimate_water_state(device, state, {})))
    return device, results


# What the 5.14.4 scheduler evaluated: one tick 2 s after the 15:21:10 area
# update, already holding the new mode; the intensity change 9 s later.
DEBOUNCED = [("15:21:12", "cleaning", "cleaning", 0.9, "vac_and_mop", "intense"),
             ("15:21:22", "cleaning", "cleaning", 0.9, "vac_and_mop", "standard")]
# 5.15.0 evaluates an area update and a setting change at once.
IMMEDIATE = [("15:21:10", "cleaning", "cleaning", 0.9, "mop", "intense"),
             ("15:21:11", "cleaning", "cleaning", 0.9, "vac_and_mop", "intense"),
             ("15:21:20", "cleaning", "cleaning", 0.9, "vac_and_mop", "standard")]


class ProdS8RoomSettingsTests(unittest.TestCase):
    def assert_known_and_decreasing(self, results):
        previous = None
        for clock, state, estimate in results[1:]:
            self.assertFalse(state.get("accounting_incomplete", False), (clock, state.get("last_accounting_interruption")))
            self.assertIsNotNone(estimate["remaining_ml"], clock)
            if previous is not None:
                self.assertLessEqual(estimate["remaining_ml"], previous, clock)
            previous = estimate["remaining_ml"]

    def expected_used(self, crossing_m2=0.0):
        intense, standard, wash = 6 * 1.3, 6 * 1.0, 150
        return round(0.9 * intense + crossing_m2 * 0 + 17.8 * standard + 3 * wash, 1)

    def test_room_change_inside_one_area_interval_keeps_the_balance(self):
        device, results = prod_run(DEBOUNCED)
        self.assert_known_and_decreasing(results)
        by_clock = {clock: state for clock, state, _ in results}
        crossing = by_clock["15:21:12"]
        self.assertEqual(crossing["last_accounting_reason"], "setting_change_upper_bound")
        self.assertEqual(crossing["last_setting_crossing"]["unit"], "area_m2")
        self.assertAlmostEqual(crossing["last_setting_crossing"]["quantity"], 0.3)
        # mop and vac_and_mop share the route rate; intense (x1.3) applies to both sides.
        self.assertAlmostEqual(crossing["last_setting_crossing"]["rate_before"], 7.8)
        self.assertAlmostEqual(crossing["last_setting_crossing"]["amount_ml"], 2.34)
        self.assertEqual(by_clock["15:21:22"]["last_accounting_reason"], "accounting_context_changed")
        end = results[-1][1]
        self.assertNotIn("last_accounting_interruption", end)
        self.assertAlmostEqual(end["used_ml"], self.expected_used(), places=0)
        self.assertEqual(end["cycle_action_totals"]["mop_wash"], 450)
        self.assertAlmostEqual(end["cycle_action_totals"]["floor_mopping"], 0.9 * 7.8 + 17.8 * 6, places=0)
        self.assertEqual(len(end["automatic_sessions"]), 1)
        self.assertFalse(end["automatic_sessions"][0]["accounting_valid"])  # two contexts in one run

    def test_room_change_evaluated_at_once_needs_no_crossing(self):
        device, results = prod_run(IMMEDIATE)
        self.assert_known_and_decreasing(results)
        by_clock = {clock: state for clock, state, _ in results}
        self.assertNotIn("last_setting_crossing", by_clock["15:21:11"])
        self.assertEqual(by_clock["15:21:11"]["last_accounting_reason"], "accounting_context_changed")
        end = results[-1][1]
        self.assertAlmostEqual(end["used_ml"], self.expected_used(), places=0)
        self.assertNotIn("last_accounting_interruption", end)


if __name__ == "__main__":
    unittest.main()
