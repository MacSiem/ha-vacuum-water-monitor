"""The refill reminder blueprint is valid YAML and targets this integration's sensor."""

from __future__ import annotations

from pathlib import Path
import unittest

try:
    import yaml
except ImportError:  # the "validate" workflow runs without PyYAML; "tests" has it
    yaml = None

ROOT = Path(__file__).resolve().parents[1]
BLUEPRINT = ROOT / "blueprints/automation/ha_vacuum_water_monitor/refill_reminder.yaml"


class _Input(str):
    pass


if yaml is not None:
    class _Loader(yaml.SafeLoader):
        pass

    _Loader.add_constructor("!input", lambda loader, node: _Input(loader.construct_scalar(node)))


@unittest.skipIf(yaml is None, "PyYAML not installed")
class BlueprintTests(unittest.TestCase):
    def setUp(self):
        self.data = yaml.load(BLUEPRINT.read_text(encoding="utf-8"), Loader=_Loader)

    def test_metadata_and_inputs(self):
        meta = self.data["blueprint"]
        self.assertEqual(meta["domain"], "automation")
        self.assertTrue(meta["source_url"].endswith("refill_reminder.yaml"))
        self.assertEqual(meta["homeassistant"]["min_version"], "2025.1.0")
        entity_filter = meta["input"]["water_remaining"]["selector"]["entity"]["filter"][0]
        self.assertEqual(entity_filter, {"integration": "ha_vacuum_water_monitor", "domain": "sensor"})
        self.assertEqual(meta["input"]["threshold"]["default"], 20)

    def test_every_input_is_used(self):
        used = set()

        def walk(value):
            if isinstance(value, _Input):
                used.add(str(value))
            elif isinstance(value, dict):
                for item in value.values():
                    walk(item)
            elif isinstance(value, list):
                for item in value:
                    walk(item)

        walk({k: v for k, v in self.data.items() if k != "blueprint"})
        self.assertEqual(used, set(self.data["blueprint"]["input"]))

    def test_trigger_waits_a_minute_below_the_threshold(self):
        for trigger in self.data["triggers"]:
            self.assertEqual(trigger["trigger"], "numeric_state")
            self.assertEqual(trigger["for"], "00:01:00")

    def test_reminder_uses_the_cautious_level_first(self):
        cautious, shown, empty = self.data["triggers"]
        self.assertEqual((cautious["id"], cautious["attribute"]), ("cautious", "remaining_percent_low"))
        self.assertEqual(shown["id"], "shown")
        self.assertNotIn("attribute", shown)
        self.assertEqual((empty["id"], empty["below"]), ("empty", 1))
        restored = self.data["conditions"][0]["value_template"]
        self.assertIn("unavailable", restored)
        self.assertIn("unknown", restored)
        guard = self.data["conditions"][2]["value_template"]
        self.assertIn("remaining_percent_low", guard)
        self.assertIn("is none", guard)


if __name__ == "__main__":
    unittest.main()
