"""5.16.0 (audit J3 P1-4): "That was not a refill" for an unconfirmed automatic refill."""
from __future__ import annotations

import asyncio
import importlib
import unittest

from test_beta_runtime_path import BASE, _S, descriptor, effective, run, sc

refill = importlib.import_module("vwmruntimepkg.refill")
storage = importlib.import_module("vwmruntimepkg.storage")
LID = "binary_sensor.dock_tank_lid"


def lid_peek():
    dev = effective({"refill_settings": {"vacuum.robot": {"lid_entity": LID}}}, descriptor())
    state = run(dev, {**BASE, "used_ml": 2000, "cycle_full_confirmed": True, "calibration_factor": 1.2,
                      "calibration_samples": 2},
                [dict(extra={LID: _S("off")}), dict(extra={LID: _S("on")}), dict(extra={LID: _S("off")})])
    return dev, state


class NotARefillTests(unittest.TestCase):
    def test_lid_peek_can_be_taken_back_with_the_water_used_since(self):
        dev, state = lid_peek()
        self.assertEqual(state["used_ml"], 0)
        self.assertTrue(refill.refill_revertable(state))
        state["used_ml"] = 150  # mopping after the peek
        self.assertTrue(refill.revert_unconfirmed_refill(state))
        self.assertEqual(state["used_ml"], 2150)
        self.assertTrue(state["cycle_full_confirmed"])
        self.assertFalse(state["refill_full_unconfirmed"])
        self.assertEqual(state["last_reset_ts"], 0)
        self.assertEqual((state["calibration_factor"], state["calibration_samples"]), (1.2, 2))
        self.assertEqual(sc.estimate_water_state(dev, state, {})["remaining_ml"], 4000 - 2150)
        self.assertFalse(refill.refill_revertable(state))

    def test_a_confirmed_refill_cannot_be_taken_back(self):
        _, state = lid_peek()
        self.assertTrue(refill.confirm_same_refill(state, "card"))
        self.assertFalse(refill.revert_unconfirmed_refill(state))
        state = {**BASE, "used_ml": 900}
        refill.apply_refill(state, 1_000_000, "card", rebaseline=True)
        self.assertFalse(refill.refill_revertable(state))

    def test_storage_offers_undo(self):
        _, peeked = lid_peek()

        async def scenario():
            st = storage.VacuumWaterStorage(None)
            await st.async_load()
            await st.async_set_tank_state("vacuum.robot", peeked)
            after = await st.async_not_a_refill("vacuum.robot")
            offer = st.undo_offer("vacuum.robot")
            with self.assertRaises(ValueError):
                await st.async_not_a_refill("vacuum.robot")
            return after, offer

        after, offer = asyncio.run(scenario())
        self.assertEqual(after["used_ml"], 2000)
        self.assertIsNotNone(offer)


if __name__ == "__main__":
    unittest.main()
