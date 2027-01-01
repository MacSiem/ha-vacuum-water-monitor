"""5.16.0 (audit J3-1): a dock refill nobody confirmed as full asks exactly that.

The balance stays unknown by default (a refill can be partial). Repairs raise
"refill_unconfirmed" instead of a vague "accounting paused"; "I always refill to
full" confirms the current refill and makes later dock refills count as full.
"""
from __future__ import annotations

import asyncio
import importlib
import unittest

from test_beta_runtime_path import BASE, descriptor, effective, run, sc

health = importlib.import_module("vwmruntimepkg.health")
storage = importlib.import_module("vwmruntimepkg.storage")
LID = "binary_sensor.dock_tank_lid"
DOCK_REFILL = [dict(dock_err="water_empty"), dict(dock_err="water_empty"), dict(dock_err="ok", _gap=120_000)]


def report(dev, state):
    est = sc.estimate_water_state(dev, state, {})
    return est, [c["id"] for c in health.robot_health(dev, dev, state, est)["checks"]]


class RefillUnconfirmedTests(unittest.TestCase):
    def test_dock_refill_after_empty_assumes_full_and_lid_only_raises_refill_unconfirmed(self):
        dev = effective({"refill_settings": {"vacuum.robot": {"lid_entity": LID}}}, descriptor())
        state = run(dev, {**BASE, "used_ml": 3700, "cycle_full_confirmed": True}, DOCK_REFILL)
        est, ids = report(dev, state)
        self.assertEqual(state["last_reset_source"], "dock_cleared")
        # Package G (5.19.0): dock_cleared after a confirmed exact empty alarm
        # keeps estimating assuming a full tank with an explicit assumption flag
        # and wider band; card confirmation stays optional, not blocking.
        self.assertFalse(state["cycle_full_confirmed"])
        self.assertTrue(state["cycle_assumed_full_after_empty"])
        self.assertEqual(est["remaining_percent"], 100)
        self.assertTrue(est["refill_assumed_full"])
        self.assertNotIn("refill_unconfirmed", ids)
        self.assertNotIn("accounting_paused", ids)
        # Lid-only without a prior empty alarm stays unknown and raises refill_unconfirmed Repair.
        from test_beta_runtime_path import _S
        lid_state = run(dev, {**BASE, "used_ml": 1500, "cycle_full_confirmed": True},
                        [dict(extra={LID: _S("off")}), dict(extra={LID: _S("on")}), dict(extra={LID: _S("off")})])
        lid_est, lid_ids = report(dev, lid_state)
        self.assertIsNone(lid_est["remaining_percent"])
        self.assertIn("refill_unconfirmed", lid_ids)
        self.assertNotIn("accounting_paused", lid_ids)
        self.assertIn("refill_unconfirmed", health.REPAIR_CHECKS)

    def test_resolved_interruption_does_not_turn_it_into_accounting_paused(self):
        dev = effective({"refill_settings": {"vacuum.robot": {"lid_entity": LID}}}, descriptor())
        from test_beta_runtime_path import _S
        state = run(dev, {**BASE, "used_ml": 1500, "cycle_full_confirmed": True,
                          "last_accounting_interruption": {"ts": 1, "reasons": ["gap_not_bridged"]}},
                    [dict(extra={LID: _S("off")}), dict(extra={LID: _S("on")}), dict(extra={LID: _S("off")})])
        self.assertGreater(state["last_accounting_interruption"]["resolved_ts"], 0)
        _, ids = report(dev, state)
        self.assertIn("refill_unconfirmed", ids)
        self.assertNotIn("accounting_paused", ids)

    def test_declared_full_practice_counts_the_next_dock_refill_as_full(self):
        dev = effective({"refill_settings": {"vacuum.robot": {"full_refill_practice_confirmed": True}}}, descriptor())
        state = run(dev, {**BASE, "used_ml": 3700, "cycle_full_confirmed": True}, DOCK_REFILL)
        est, ids = report(dev, state)
        self.assertEqual(est["remaining_percent"], 100)
        self.assertNotIn("refill_unconfirmed", ids)

    def test_always_full_confirms_this_refill_and_keeps_the_other_choices(self):
        async def scenario():
            st = storage.VacuumWaterStorage(None)
            await st.async_load()
            await st.async_set_refill_settings("vacuum.robot", auto_refill=True, button_entity=None, lid_entity=LID)
            await st.async_set_tank_state("vacuum.robot", {
                "used_ml": 120, "initialized": True, "last_reset_ts": 1, "last_reset_source": "dock_cleared",
                "refill_full_unconfirmed": True, "cycle_full_confirmed": False,
                "refill_history": [{"ts": 1, "source": "dock_cleared", "full_confirmed": False}]})
            return await st.async_confirm_full_refill_practice("vacuum.robot")

        result = asyncio.run(scenario())
        self.assertTrue(result["refill_confirmed"])
        self.assertEqual(result["settings"]["refill_settings"]["vacuum.robot"],
                         {"auto_refill": True, "lid_entity": LID, "full_refill_practice_confirmed": True})
        state = result["state"]
        # The water counted since the dock refill is kept; only "full" changes.
        self.assertEqual(state["used_ml"], 120)
        self.assertTrue(state["cycle_full_confirmed"])
        self.assertFalse(state["refill_full_unconfirmed"])
        self.assertEqual(state["refill_history"][0]["full_reason"], "declared_full_refill_practice")
        dev = effective({}, descriptor())
        self.assertEqual(sc.estimate_water_state(dev, state, {})["remaining_ml"], 3880)

    def test_repairs_text_no_longer_promises_counting_on_its_own(self):
        import json, pathlib
        root = pathlib.Path(__file__).resolve().parents[1] / "custom_components/ha_vacuum_water_monitor/translations"
        for lang, phrase in (("en", "I always refill to full"), ("pl", "Zawsze dolewam do pełna")):
            issues = json.loads((root / f"{lang}.json").read_text())["issues"]
            text = issues["awaiting_refill"]["fix_flow"]["step"]["confirm"]["description"]
            self.assertIn(phrase, text)
            self.assertNotIn("on their own", text)
            self.assertNotIn("zaczną liczyć same", text)
            self.assertIn("refill_unconfirmed", issues)


if __name__ == "__main__":
    unittest.main()
