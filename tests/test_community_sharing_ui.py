"""Tests for VWM 5.20.0 community sharing consent UI across EN/PL/IT and access gates."""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CARD_JS = REPO / "ha-vacuum-water-monitor.js"
WWW_JS = REPO / "custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js"


class CommunitySharingUiTests(unittest.TestCase):
    def test_root_and_www_cards_are_identical(self):
        self.assertEqual(CARD_JS.read_bytes(), WWW_JS.read_bytes())

    def test_consent_prompt_en_pl_it_equal_buttons_and_gates(self):
        script = f"""
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const src = fs.readFileSync({json.dumps(str(CARD_JS))}, 'utf8');
class HTMLElement {{
  constructor() {{ this.tagName = 'HA-VACUUM-WATER-MONITOR'; this.shadowRoot = {{ innerHTML: '', firstElementChild: null, getElementById: () => null, querySelectorAll: () => [] }}; this.classList = {{ toggle() {{}} }}; }}
  attachShadow() {{ return this.shadowRoot; }}
}}
let Card = null;
const ctx = {{
  HTMLElement, customElements: {{ define(tag, cls) {{ if (tag === 'ha-vacuum-water-monitor') Card = cls; }}, get() {{ return undefined; }} }},
  window: {{ customCards: [], location: {{ pathname: '/' }}, addEventListener() {{}}, removeEventListener() {{}} }},
  document: {{ createElement: () => ({{}}), createRange: () => ({{ createContextualFragment: () => ({{ querySelector: () => null }}) }}) }},
  localStorage: {{ getItem: () => null, setItem() {{}}, removeItem() {{}} }},
  navigator: {{ language: 'en' }},
  console, setTimeout, clearTimeout, URL, CustomEvent: class {{ constructor(t, o) {{ this.type = t; this.detail = o?.detail; }} }},
  matchMedia: () => ({{ matches: false, addEventListener() {{}} }}),
}};
vm.createContext(ctx);
vm.runInContext(src, ctx);
assert.ok(Card, 'card class not registered');

function make(lang, {{ admin = true, prompt_due = true, opens = 1, variant = 'full', dashboard_card = false, standalone = true }} = {{}}) {{
  const c = new Card();
  c._lang = lang;
  c._serverReady = true;
  c._isStandalonePanel = standalone;
  c._config = {{ variant, dashboard_card }};
  c._hass = {{ user: {{ is_admin: admin }} }};
  c._serverState = {{ community_sharing: {{
    consent_granted: false, prompt_due, full_panel_opens: opens,
    current_consent_version: '2027-01-01.v3', privacy_policy_url: 'https://macsiem.dev/privacy/vacuum-water-monitor/',
  }} }};
  c._communityPreviewJson = JSON.stringify({{ schema_version: 1, licence: 'CC-BY-4.0' }}, null, 2);
  return c;
}}

for (const [lang, yesText, noText, badAnon, robotsText, freqText] of [
  ['en', 'Yes, share', 'No', 'fully anonymous', 'at least 5 distinct robot pseudonyms', 'at most once a week'],
  ['pl', 'Tak, udostępniaj', 'Nie', 'w pełni anonimowe', 'co najmniej 5 różnych pseudonimów robotów', 'najwyżej raz w tygodniu'],
  ['it', 'Sì, condividi', 'No', 'completamente anonimo', 'almeno 5 pseudonimi distinti di robot', 'al massimo una volta a settimana'],
]) {{
  const html = make(lang)._buildCommunityConsentPrompt({{ variant: 'full' }}, false);
  assert.ok(html.includes('id="vwm-community-consent"'), lang + ' missing dialog');
  assert.ok(html.includes('data-community-decision="granted"'), lang + ' missing yes');
  assert.ok(html.includes('data-community-decision="declined"'), lang + ' missing no');
  assert.ok(html.includes(yesText), lang + ' yes text');
  assert.ok(html.includes(noText), lang + ' no text');
  assert.ok(html.includes(robotsText), lang + ' robots text');
  assert.ok(html.includes(freqText), lang + ' frequency text');
  assert.ok(html.includes('CC BY 4.0'), lang + ' missing CC BY 4.0');
  assert.ok(html.includes('GitHub Action') && html.includes('Cloudflare'), lang + ' missing temporary processing disclosure');
  assert.ok(html.includes('52'), lang + ' missing retention');
  assert.ok(!html.toLowerCase().includes(badAnon), lang + ' must not claim fully anonymous');
}}

// Multi-robot last_sent_payloads shows ALL robots (J9).
const multi = make('pl');
multi._serverState.community_sharing.last_sent_payloads = [
  {{ robot: {{ model_id: 'dreame_x50_ultra' }} }},
  {{ robot: {{ model_id: 'roborock_s5_max' }} }},
];
const multiHtml = multi._buildCommunitySettingsSection();
assert.ok(multiHtml.includes('dreame_x50_ultra') && multiHtml.includes('roborock_s5_max'), 'missing second robot in last sent');

// Non-admin sees nothing.
assert.equal(make('en', {{ admin: false }})._buildCommunityConsentPrompt({{ variant: 'full' }}, false), '');
// Tile / compact / dashboard card see nothing.
assert.equal(make('en', {{ variant: 'tile' }})._buildCommunityConsentPrompt({{ variant: 'tile' }}, true), '');
assert.equal(make('en', {{ dashboard_card: true }})._buildCommunityConsentPrompt({{ variant: 'full', dashboard_card: true }}, false), '');
// A regular full YAML dashboard card (not inside standalone panel) sees nothing.
assert.equal(make('en', {{ standalone: false }})._buildCommunityConsentPrompt({{ variant: 'full' }}, false), '');
// prompt_due = false sees nothing.
assert.equal(make('en', {{ prompt_due: false }})._buildCommunityConsentPrompt({{ variant: 'full' }}, false), '');
// Open #10 hides skip button.
const open10 = make('en', {{ opens: 10 }})._buildCommunityConsentPrompt({{ variant: 'full' }}, false);
assert.ok(!open10.includes('skipped_first'));
// Settings section exposes disable & delete.
const settingsHtml = make('pl')._buildCommunitySettingsSection();
assert.ok(settingsHtml.includes('id="vwm-community-delete"'));
console.log('UI_OK');
"""
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("UI_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
