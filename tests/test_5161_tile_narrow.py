"""5.16.1 round 5: in half a phone grid (tile container 160-239 px, e.g. the
Small view at 360/390 px) the level and percentage are never cut.

Layout is measured in headless Chromium outside the repo (QA kit
qa/round5-tile/measure.py: containers 140-1250 px, windows 360/390/768/1280,
PL/EN/IT, one or two actions). Here the CSS contract that makes it hold is
checked without a browser, so CI catches a regression such as e6e4c06, where
`.card .vwm-tile-action{display:flex}` overrode the narrow-container rule."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js"

NARROW = "@container (max-width:239px){"
HIDE_ACTION = "@container (max-width:159px){.card .vwm-tile-action{display:none}}"
BASE_ACTION = ".card .vwm-tile-action{flex:0 0 auto;display:flex;"


def px(rule, prop):
    match = re.search(prop + r":(\d+)px", rule)
    return int(match.group(1)) if match else None


class NarrowTileTests(unittest.TestCase):
    def setUp(self):
        self.css = CARD.read_text(encoding="utf-8")
        start = self.css.index(NARROW)
        self.narrow = self.css[start:self.css.index("}}", start) + 2]

    def test_narrow_rules_come_after_the_base_rule(self):
        # Same specificity: the container rule must be later to win.
        self.assertLess(self.css.index(BASE_ACTION), self.css.index(NARROW))
        self.assertLess(self.css.index(BASE_ACTION), self.css.index(HIDE_ACTION))
        self.assertNotIn("@container (max-width:219px){.vwm-tile-action{display:none}}", self.css)

    def test_action_never_below_40_px(self):
        act = re.search(r"\.card \.vwm-tile-action \.vwm-act\{[^}]*\}", self.narrow).group(0)
        for prop in ("width", "min-width", "height", "min-height"):
            self.assertEqual(px(act, prop), 40, prop)

    def test_text_budget_fits_the_value_from_160_px(self):
        padding = re.search(r"\.card:has\(\.vwm-tile\)\{padding:5px (\d+)px 5px (\d+)px\}", self.narrow)
        icon = re.search(r"\.vwm-tile \.vwm-icon\{width:(\d+)px", self.narrow)
        gap = re.search(r"\.vwm-tile \.vwm-tile-surface\{gap:(\d+)px\}", self.narrow)
        tile_gap = int(re.search(r"\.vwm-tile\{display:flex;[^}]*gap:(\d+)px", self.css).group(1))
        self.assertTrue(padding and icon and gap)
        used = int(padding.group(1)) + int(padding.group(2)) + int(icon.group(1)) + int(gap.group(1)) + tile_gap + 40
        # "3,72 L · 93%" at 12 px is 66-68 px in Chromium; keep a margin.
        self.assertGreaterEqual(160 - used, 70)
        self.assertEqual(int(icon.group(1)), 24)  # icon stays visible, only smaller

    def test_one_action_in_a_narrow_tile_and_none_below_160_px(self):
        self.assertIn('@container (max-width:299px){.card .vwm-tile-action [data-vwm-act="empty"]{display:none}}', self.css)
        self.assertIn(HIDE_ACTION, self.css)

    def test_value_is_the_short_line_in_a_narrow_tile(self):
        self.assertIn("@container (max-width:279px){.vwm-tile-long{display:none}.vwm-tile-short{display:block}}", self.css)


if __name__ == "__main__":
    unittest.main()
