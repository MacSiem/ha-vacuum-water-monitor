"""5.14.2: theme colours are read on connect and when HA themes change, not on every state update."""
import json, subprocess, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = r'''
const fs = require('fs'); const vm = require('vm'); const classes = {};
let reads = 0;
global.getComputedStyle = () => { reads++; return { getPropertyValue: () => '#111111' }; };
global.HTMLElement = class { constructor() { this.tagName = 'HA-VACUUM-WATER-MONITOR'; this.isConnected = true; const set = new Set(); this.classList = { toggle: (c, on) => on ? set.add(c) : set.delete(c), contains: c => set.has(c) }; } attachShadow() { this.shadowRoot = { querySelector() { return null; }, querySelectorAll() { return []; }, getElementById() { return null; } }; } };
global.customElements = { get(n) { return classes[n]; }, define(n, c) { classes[n] = c; } };
global.localStorage = { getItem() { return null; }, setItem() {}, removeItem() {} };
global.history = { replaceState() {} }; global.location = { pathname: '/' }; global.window = global; global.CustomEvent = class {};
vm.runInThisContext(fs.readFileSync('custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js', 'utf8'));
const card = new classes['ha-vacuum-water-monitor']();
Object.assign(card, { _syncPreviewMode() {}, _ensureServerState() {}, _hassSignature: () => 'same', _firstRender: false, _lastHassSig: 'same' });
const themes = { darkMode: true, themes: {} };
const base = { language: 'en', user: { id: 'u', is_admin: true }, themes, selectedTheme: null, states: {} };
card.hass = base; const first = reads;
for (let i = 0; i < 20; i++) card.hass = { ...base, states: { ['sensor.x' + i]: { state: String(i) } } };
const steady = reads - first;
card.hass = { ...base, themes: { darkMode: false, themes: {} } };
console.log(JSON.stringify({ first, steady, afterThemeChange: reads - first - steady, dark: card.classList.contains('bento-dark') }));
'''


class ThemeSync(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        out = subprocess.run(["node", "-e", SCRIPT], cwd=ROOT, check=True, capture_output=True, text=True).stdout
        cls.result = json.loads(out.strip().splitlines()[-1])

    def test_theme_is_read_on_first_hass(self):
        self.assertGreater(self.result["first"], 0)
        self.assertTrue(self.result["dark"])

    def test_state_updates_do_not_read_computed_style(self):
        self.assertEqual(self.result["steady"], 0)

    def test_theme_change_reads_again(self):
        self.assertGreater(self.result["afterThemeChange"], 0)


if __name__ == "__main__":
    unittest.main()
