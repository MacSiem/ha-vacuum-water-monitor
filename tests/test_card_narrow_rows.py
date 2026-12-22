"""Label/value rows must stay readable when the card is narrow (5.14.2)."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js"


class NarrowRows(unittest.TestCase):
    def setUp(self):
        self.source = CARD.read_text()

    def test_last_tank_event_row_stacks_label_above_value(self):
        self.assertIn('<div class="row row-long"><span class="row-label">${_vwmIcon(\'refresh\')} ${refillLabel}</span>', self.source)
        self.assertIn(".card .row.row-long { flex-direction:column;", self.source)

    def test_value_keeps_a_minimum_width_and_wraps_by_word(self):
        self.assertIn(".card .row-val { flex:1 1 9rem; overflow-wrap:break-word; }", self.source)
        self.assertIn(".card :where(p,span,label,td,th,div,a) { min-width:0; overflow-wrap:break-word; }", self.source)
        self.assertIn(".card :where(.row-label,.row-val,.device-name,.session-stat) { white-space:normal; overflow-wrap:break-word; }", self.source)

    def test_prose_never_breaks_inside_words(self):
        # overflow-wrap:anywhere lowers the min-content width, so flex/grid/table cells
        # could collapse to one character per line on phones. Only code-like text keeps it.
        allowed = (".card :where(code,pre,.entity-id,.diagnostics-value) { overflow-wrap:anywhere; }",
                   ".diagnostics-value { min-width:0; overflow-wrap:anywhere;",
                   "white-space:pre-wrap;overflow-wrap:anywhere;user-select:all")
        # Without the bundled shared layout module (its own notice style, not used by this card).
        head, _, tail = self.source.partition("// HA_CARD_LAYOUT_START")
        rest = head + tail.partition("// HA_CARD_LAYOUT_END")[2]
        for rule in allowed:
            self.assertIn(rule, rest)
            rest = rest.replace(rule, "")
        self.assertNotRegex(rest, r"overflow-wrap:\s*anywhere")

    def test_add_forms_give_each_field_room_on_phones(self):
        # 5.15.0 visual QA at 360 px: the maintenance and manual-session forms squeezed
        # three fields into one row, cutting the placeholders and the icon names.
        narrow = self.source.split("@container (max-width:520px) {", 1)[1].split("\n", 1)[0]
        self.assertIn(".add-maint-form > .maint-input:first-child { flex:1 1 100%; max-width:none; }", narrow)
        self.assertIn(".add-maint-form > .maint-days, .add-maint-form > .maint-icon { flex:1 1 8.5rem; max-width:none; }", narrow)

    def test_session_chips_keep_number_and_unit_together(self):
        # 5.15.0 visual QA at 360 px: "5 m²", "50 ml" and "0.2 min" split across two lines.
        self.assertIn(".session-stats { display: flex; gap: 8px; flex-wrap: wrap; }", self.source)
        self.assertIn("{maximumFractionDigits:0}) : '--'}\\u00A0m\\u00B2</span>", self.source)
        self.assertIn("${this._formatUi().number(area)}\\u00A0m\\u00B2</span>", self.source)
        self.assertIn("this._formatUi().number(Number(s.duration))+'\\u00A0min'", self.source)
        self.assertIn("_esc(this._formatMl(water).replace(/ (?=ml$)/, '\\u00A0'))", self.source)

    def test_badges_stay_on_one_line(self):
        self.assertIn(".card :where(.badge,.status-badge,.tag,.chip) { white-space:nowrap; flex:0 0 auto; max-width:100%; }", self.source)

    def test_root_copy_matches_bundled_card(self):
        self.assertEqual((ROOT / "ha-vacuum-water-monitor.js").read_bytes(), CARD.read_bytes())


if __name__ == "__main__":
    unittest.main()
