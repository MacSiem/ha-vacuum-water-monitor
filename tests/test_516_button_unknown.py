"""5.16.0 (audit J3 P2-2): a button's "unknown" after a restart does not make the same press a refill."""
from __future__ import annotations

import unittest

from test_beta_runtime_path import BASE, _S, descriptor, effective, run

BUTTON = "input_button.dock_refilled"
PRESS = "2026-12-10T08:00:00+00:00"


class ButtonUnknownTests(unittest.TestCase):
    def device(self):
        return effective({"refill_settings": {"vacuum.robot": {"button_entity": BUTTON}}}, descriptor())

    def test_restart_unknown_then_same_press_is_not_a_refill(self):
        state = run(self.device(), {**BASE, "used_ml": 1500, "cycle_full_confirmed": True},
                    [dict(extra={BUTTON: _S(PRESS)}), dict(extra={BUTTON: _S("unknown")}),
                     dict(extra={BUTTON: _S(PRESS)})])
        self.assertEqual(state["used_ml"], 1500)
        self.assertEqual(state["last_refill_button_state"], PRESS)

    def test_first_press_of_a_never_pressed_button_still_counts(self):
        state = run(self.device(), {**BASE, "used_ml": 1500, "cycle_full_confirmed": True},
                    [dict(extra={BUTTON: _S("unknown")}), dict(extra={BUTTON: _S(PRESS)})])
        self.assertEqual(state["used_ml"], 0)
        self.assertEqual(state["last_reset_source"], "button")

    def test_a_new_press_after_unknown_counts(self):
        state = run(self.device(), {**BASE, "used_ml": 1500, "cycle_full_confirmed": True},
                    [dict(extra={BUTTON: _S(PRESS)}), dict(extra={BUTTON: _S("unknown")}),
                     dict(extra={BUTTON: _S("2026-12-10T09:00:00+00:00")})])
        self.assertEqual(state["used_ml"], 0)


if __name__ == "__main__":
    unittest.main()
