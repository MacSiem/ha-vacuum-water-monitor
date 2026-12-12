"""5.15.0: a household member without measurement access is told since when
and why the level is unknown, without measurements or source details."""
import ast
from pathlib import Path
import unittest

PATH = Path(__file__).parents[1] / "custom_components/ha_vacuum_water_monitor/websocket_api.py"


def shared_tank():
    tree = ast.parse(PATH.read_text())
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_shared_tank")
    ns = {"Any": object}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(PATH), "exec"), ns)
    return ns["_shared_tank"]


class SharedUnknownBalanceTests(unittest.TestCase):
    def test_incomplete_balance_shares_only_time_and_reason_codes(self):
        view = shared_tank()({"initialized": True, "used_ml": 962.05, "accounting_incomplete": True,
                              "last_accounting_interruption": {"ts": 1797085272181, "reasons": ["accounting_context_changed"],
                                                               "source": "unknown", "area_observation": {"raw_value": 0.9}}})
        self.assertEqual(view["last_accounting_interruption"],
                         {"ts": 1797085272181, "reasons": ["accounting_context_changed"]})

    def test_known_balance_shares_no_interruption(self):
        view = shared_tank()({"initialized": True, "used_ml": 10, "accounting_incomplete": False,
                              "last_accounting_interruption": {"ts": 1, "reasons": ["area_gap"], "resolved_ts": 2}})
        self.assertNotIn("last_accounting_interruption", view)


if __name__ == "__main__":
    unittest.main()
