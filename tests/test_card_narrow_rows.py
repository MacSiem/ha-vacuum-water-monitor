"""Label/value rows must stay readable when the card is narrow (5.14.2)."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js"


class NarrowRows(unittest.TestCase):
    def setUp(self):
        self.source = CARD.read_text()

    def test_last_tank_event_row_stacks_label_above_value(self):
        self.assertIn('<div class="row row-long"><span class="row-label">\\uD83D\\uDD04 ${refillLabel}</span>', self.source)
        self.assertIn(".card .row.row-long { flex-direction:column;", self.source)

    def test_value_keeps_a_minimum_width_and_wraps_by_word(self):
        override = self.source.rindex(".card .row-val { flex:1 1 9rem; overflow-wrap:break-word; }")
        # The override must come after the earlier rules that let values shrink to one character.
        self.assertGreater(override, self.source.rindex(".card :where(.row-label,.row-val,.device-name,.session-stat) { white-space:normal; overflow-wrap:anywhere; }"))
        self.assertGreater(self.source.rindex(".card :where(p,span,label,td,th,div,a) { overflow-wrap:break-word; }"),
                           self.source.rindex(".card :where(p,span,label,td,th,div,a) { min-width:0; overflow-wrap:anywhere; }"))

    def test_root_copy_matches_bundled_card(self):
        self.assertEqual((ROOT / "ha-vacuum-water-monitor.js").read_bytes(), CARD.read_bytes())


if __name__ == "__main__":
    unittest.main()
