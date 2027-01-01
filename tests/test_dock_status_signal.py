"""Regression tests for VWM-34 / H5: dock station signal unavailable, OK, problem, summary, and Mop detached tone."""
import json
from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]

PROBE = r"""
const {JSDOM} = require('jsdom');
const fs = require('fs');
const pause = ms => new Promise(r => setTimeout(r, ms));
const P = JSON.parse(process.argv[1]);

(async () => {
  const dom = new JSDOM('<!doctype html><body></body>', {
    runScripts: 'dangerously',
    url: 'http://localhost/',
    pretendToBeVisual: true,
  });
  const w = dom.window;
  w.eval(fs.readFileSync('custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js', 'utf8'));

  const id = 'vacuum.t90';
  const yes = {visible: true, read: true, execute: true};
  const access = {water: yes, settings: yes, measurements: yes, maintenance: yes, history: yes, diagnostics: yes};
  const lang = P.lang || 'en';
  const states = {
    [id]: {entity_id: id, state: 'docked', attributes: {friendly_name: 'T90'}},
  };
  for (const [entityId, stateVal] of Object.entries(P.states || {})) {
    if (stateVal !== null) {
      states[entityId] = {entity_id: entityId, state: stateVal, attributes: {}};
    }
  }

  const hass = {
    language: lang,
    locale: {language: lang},
    themes: {darkMode: Boolean(P.dark)},
    config: {time_zone: 'Europe/Warsaw'},
    user: {id: 'u', is_admin: true, is_active: true},
    states,
    connection: {subscribeMessage: async () => () => {}},
    callWS: async m => {
      const type = m.type.split('/').pop();
      if (type === 'get_state') {
        return {
          settings: {sharing_intro_choice: 'not_now'},
          tank_states: {[id]: {initialized: true, used_ml: 200, last_reset_ts: Date.now() - 60000, cycle_full_confirmed: true}},
        };
      }
      if (type === 'list_vacuums') {
        return {vacuums: [{entity_id: id, name: 'T90', identity_group: id, tracked_capacity_ml: 4000}], balance_links: {}};
      }
      if (type === 'get_feature_access') return {capabilities: access, resources: {[id]: access}};
      if (type === 'health') return {robots: [{vacuum_entity: id, initialized: true, tracks_water: true, checks: []}]};
      return {};
    },
  };

  const defaultDevice = {
    vacuum_entity: id,
    name: 'T90',
    dock_clean_water_sensor: 'binary_sensor.dock_clean',
    dock_dirty_water_sensor: 'binary_sensor.dock_dirty',
    water_shortage_sensor: 'binary_sensor.water_shortage',
  };

  const card = w.document.createElement('ha-vacuum-water-monitor');
  card.setConfig({
    devices: [{...defaultDevice, ...(P.device || {})}],
    show_support: false,
  });
  card.hass = hass;
  w.document.body.append(card);
  await pause(80);
  card._activeTab = 'water';
  card._lastHtml = '';
  card._render({preserveDraft: true});
  await pause(20);

  const root = card.shadowRoot;
  const dock = root.querySelector('.dock-status');
  const rows = [...root.querySelectorAll('.dock-row')].map(row => {
    const label = row.querySelector('.row-label')?.textContent.replace(/\s+/g, ' ').trim() || '';
    const valEl = row.querySelector('.dock-val');
    const iconSpan = valEl?.querySelector('.dock-status-icon');
    const haIcon = iconSpan?.querySelector('ha-icon');
    return {
      label,
      text: valEl?.textContent.replace(/\s+/g, ' ').trim() || '',
      style: iconSpan?.getAttribute('style') || '',
      classes: iconSpan ? [...iconSpan.classList] : [],
      icon: haIcon?.getAttribute('icon') || '',
    };
  });
  const css = [...root.querySelectorAll('style')].map(s => s.textContent).join('\n');
  const out = {
    darkClass: card.classList.contains('bento-dark'),
    open: dock ? dock.hasAttribute('open') : null,
    summary: dock?.querySelector('summary')?.textContent.replace(/\s+/g, ' ').trim() || '',
    rows,
    css,
  };
  await new Promise(r => process.stdout.write(JSON.stringify(out) + '\n', r));
  clearInterval(card._undoTimer);
  dom.window.close();
  process.exit(0);
})().catch(e => {
  console.error(e.stack || e);
  process.exit(1);
});
"""


def run_card(states, lang="en", dark=False, device=None):
    result = subprocess.run(
        ["node", "-e", PROBE, json.dumps({"states": states, "lang": lang, "dark": dark, "device": device})],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode:
        raise AssertionError(result.stdout[-2000:] + result.stderr[-4000:])
    return json.loads(result.stdout.strip().splitlines()[-1])


def luminance(hex_color):
    channels = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return sum(c * w for c, w in zip(linear, (0.2126, 0.7152, 0.0722)))


def contrast_ratio(fg_hex, bg_hex):
    high, low = sorted((luminance(fg_hex), luminance(bg_hex)), reverse=True)
    return (high + 0.05) / (low + 0.05)


class DockStatusSignalTests(unittest.TestCase):
    def test_unavailable_signal_uses_neutral_icon_and_unavailable_summary_for_all_three_sensors(self):
        for raw_state in ("unavailable", "unknown", None):
            with self.subTest(raw_state=raw_state):
                out = run_card({
                    "binary_sensor.dock_clean": raw_state,
                    "binary_sensor.dock_dirty": raw_state,
                    "binary_sensor.water_shortage": raw_state,
                })
                self.assertFalse(out["open"])
                self.assertIn("Station signal unavailable", out["summary"])
                self.assertNotIn("No station alert", out["summary"])
                self.assertEqual(len(out["rows"]), 3)
                for row in out["rows"]:
                    self.assertIn("Station signal unavailable", row["text"], row)
                    self.assertEqual(row["icon"], "mdi:help-circle-outline", row)
                    self.assertEqual(row["style"], "color:#6b7280", row)
                    self.assertIn("unknown", row["classes"], row)
                    self.assertNotIn("ok", row["classes"], row)
                    self.assertNotIn("warn", row["classes"], row)

    def test_unavailable_signal_localized_polish_and_italian_summary(self):
        for lang, expected_summary, forbidden_summary, expected_row in (
            ("pl", "Sygnał stacji niedostępny", "Brak alarmu stacji", "Sygnał stacji niedostępny"),
            ("it", "Segnale della base non disponibile", "Nessun avviso dalla base", "Segnale della base non disponibile"),
        ):
            with self.subTest(lang=lang):
                out = run_card({
                    "binary_sensor.dock_clean": "unavailable",
                    "binary_sensor.dock_dirty": "unknown",
                    "binary_sensor.water_shortage": "unavailable",
                }, lang=lang)
                self.assertIn(expected_summary, out["summary"])
                self.assertNotIn(forbidden_summary, out["summary"])
                for row in out["rows"]:
                    self.assertIn(expected_row, row["text"], row)
                    self.assertEqual(row["icon"], "mdi:help-circle-outline", row)
                    self.assertEqual(row["style"], "color:#6b7280", row)
                    self.assertIn("unknown", row["classes"], row)

    def test_mixed_reporting_and_unavailable_keeps_no_station_alert_summary(self):
        out = run_card({
            "binary_sensor.dock_clean": "off",
            "binary_sensor.dock_dirty": "unavailable",
            "binary_sensor.water_shortage": "unknown",
        })
        self.assertFalse(out["open"])
        self.assertIn("No station alert", out["summary"])
        self.assertNotIn("Station signal unavailable", out["summary"])
        self.assertEqual(out["rows"][0]["icon"], "mdi:check-circle-outline")
        self.assertIn("ok", out["rows"][0]["classes"])
        for row in out["rows"][1:]:
            self.assertEqual(row["icon"], "mdi:help-circle-outline")
            self.assertIn("unknown", row["classes"])

    def test_mop_detached_keeps_existing_shade_without_unknown_class(self):
        out = run_card(
            {
                "binary_sensor.dock_clean": "off",
                "binary_sensor.dock_dirty": "off",
                "binary_sensor.water_shortage": "off",
                "binary_sensor.mop_attached": "off",
            },
            device={"mop_attached_sensor": "binary_sensor.mop_attached"},
        )
        self.assertIn("No station alert", out["summary"])
        mop_row = out["rows"][-1]
        self.assertIn("Detached", mop_row["text"])
        self.assertEqual(mop_row["icon"], "mdi:close-circle-outline")
        self.assertEqual(mop_row["style"], "color:#6b7280")
        self.assertNotIn("unknown", mop_row["classes"])
        self.assertNotIn("ok", mop_row["classes"])
        self.assertNotIn("warn", mop_row["classes"])

    def test_only_mop_sensor_unavailable_reports_signal_unavailable_summary(self):
        out = run_card(
            {"binary_sensor.mop_attached": "unavailable"},
            device={
                "dock_clean_water_sensor": None,
                "dock_dirty_water_sensor": None,
                "water_shortage_sensor": None,
                "mop_attached_sensor": "binary_sensor.mop_attached",
            },
        )
        self.assertIn("Station signal unavailable", out["summary"])
        self.assertNotIn("No station alert", out["summary"])
        mop_row = out["rows"][0]
        self.assertNotIn("unknown", mop_row["classes"])

    def test_ok_states_keep_green_check_icon_for_all_three_sensors(self):
        cases = [
            ("off", "off", "off"),
            ("ok", "ok", "ok"),
            ("normal", "normal", "normal"),
            ("installed", "installed", "false"),
            ("installed", "installed", "no_warning"),
        ]
        for clean, dirty, shortage in cases:
            with self.subTest(clean=clean, dirty=dirty, shortage=shortage):
                out = run_card({
                    "binary_sensor.dock_clean": clean,
                    "binary_sensor.dock_dirty": dirty,
                    "binary_sensor.water_shortage": shortage,
                })
                self.assertFalse(out["open"])
                self.assertIn("No station alert", out["summary"])
                self.assertEqual(len(out["rows"]), 3)
                for row in out["rows"]:
                    self.assertIn("No alert from this sensor", row["text"], row)
                    self.assertEqual(row["icon"], "mdi:check-circle-outline", row)
                    self.assertEqual(row["style"], "color:#22c55e", row)
                    self.assertIn("ok", row["classes"], row)
                    self.assertNotIn("unknown", row["classes"], row)

    def test_problem_states_keep_alert_icons_and_red_color_for_all_three_sensors(self):
        clean_cases = [("empty", "Empty"), ("missing", "Not installed"), ("on", "Out / not installed")]
        dirty_cases = [("full", "Full — empty it"), ("missing", "Not installed"), ("on", "Full — empty it")]
        shortage_cases = [
            ("on", "Station reports water shortage"),
            ("true", "Station reports water shortage"),
            ("shortage", "Station reports water shortage"),
            ("low", "Station reports water shortage"),
        ]
        for (c_state, c_text), (d_state, d_text), (s_state, s_text) in zip(clean_cases, dirty_cases, shortage_cases):
            with self.subTest(c_state=c_state, d_state=d_state, s_state=s_state):
                out = run_card({
                    "binary_sensor.dock_clean": c_state,
                    "binary_sensor.dock_dirty": d_state,
                    "binary_sensor.water_shortage": s_state,
                })
                self.assertTrue(out["open"])
                self.assertIn("Station needs attention", out["summary"])
                clean_row, dirty_row, shortage_row = out["rows"]
                self.assertIn(c_text, clean_row["text"])
                self.assertEqual(clean_row["icon"], "mdi:alert-outline")
                self.assertEqual(clean_row["style"], "color:#ef4444")
                self.assertNotIn("ok", clean_row["classes"])
                self.assertNotIn("unknown", clean_row["classes"])

                self.assertIn(d_text, dirty_row["text"])
                self.assertEqual(dirty_row["icon"], "mdi:alarm-light-outline")
                self.assertEqual(dirty_row["style"], "color:#ef4444")
                self.assertNotIn("ok", dirty_row["classes"])
                self.assertNotIn("unknown", dirty_row["classes"])

                self.assertIn(s_text, shortage_row["text"])
                self.assertEqual(shortage_row["icon"], "mdi:alert-outline")
                self.assertEqual(shortage_row["style"], "color:#ef4444")
                self.assertNotIn("ok", shortage_row["classes"])
                self.assertNotIn("unknown", shortage_row["classes"])

        # Verify remaining shortage problem alias ('low') individually too.
        out_low = run_card({
            "binary_sensor.dock_clean": "off",
            "binary_sensor.dock_dirty": "off",
            "binary_sensor.water_shortage": "low",
        })
        self.assertTrue(out_low["open"])
        self.assertEqual(out_low["rows"][2]["icon"], "mdi:alert-outline")
        self.assertEqual(out_low["rows"][2]["style"], "color:#ef4444")

    def test_unknown_icon_contrast_is_readable_in_light_and_dark_themes(self):
        light_out = run_card({
            "binary_sensor.dock_clean": "unavailable",
            "binary_sensor.dock_dirty": "unavailable",
            "binary_sensor.water_shortage": "unavailable",
        }, dark=False)
        dark_out = run_card({
            "binary_sensor.dock_clean": "unavailable",
            "binary_sensor.dock_dirty": "unavailable",
            "binary_sensor.water_shortage": "unavailable",
        }, dark=True)
        self.assertFalse(light_out["darkClass"])
        self.assertTrue(dark_out["darkClass"])

        light_match = re.search(r"\.card \.dock-status-icon\.unknown\{color:(#[0-9a-fA-F]{6})", light_out["css"])
        dark_match = re.search(r":host\(\.bento-dark\) \.card \.dock-status-icon\.unknown\{color:(#[0-9a-fA-F]{6})", dark_out["css"])
        self.assertIsNotNone(light_match, "light theme CSS rule for .dock-status-icon.unknown missing")
        self.assertIsNotNone(dark_match, "dark theme CSS rule for .dock-status-icon.unknown missing")

        light_fg = light_match.group(1)
        dark_fg = dark_match.group(1)
        for bg in ("#ffffff", "#f8fafc"):
            self.assertGreaterEqual(contrast_ratio(light_fg, bg), 4.5, f"light icon {light_fg} on {bg}")
        for bg in ("#1c1c1c", "#16213e"):
            self.assertGreaterEqual(contrast_ratio(dark_fg, bg), 4.5, f"dark icon {dark_fg} on {bg}")


if __name__ == "__main__":
    unittest.main()
