"""Readable diagnostics rows: every mop system has a name and no value repeats in a row."""
import pathlib
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class DiagnosticRowTests(unittest.TestCase):
    def test_roller_mop_is_named_and_unmapped_codes_are_not_repeated(self):
        script = r"""
const { JSDOM } = require('jsdom');
const fs = require('fs');
const assert = require('node:assert/strict');
for (const file of ['ha-vacuum-water-monitor.js', 'custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js']) {
  const dom = new JSDOM('<!doctype html>', {url:'http://localhost/', runScripts:'outside-only'});
  dom.window.matchMedia = () => ({matches:false, addEventListener(){}, removeEventListener(){}});
  dom.window.eval(fs.readFileSync(file,'utf8'));
  const card = dom.window.document.createElement('ha-vacuum-water-monitor');
  for (const [lang, roller, accounting] of [['en','Roller mop','Mopped area · Technical details in “For reporting”'],
                                            ['pl','Wałek mopujący','Powierzchnia mopowania · Szczegóły techniczne w bloku „Do zgłoszenia”']]) {
    card._lang = lang;
    // Qrevo seen in the 5.15.0 visual QA: a roller mop, and two codes without a label in one row.
    const data = {mopSystem:'roller', accountingSource:'area', stateReason:'area_delta_below_minimum', accountingEvidence:'generic_prior'};
    assert.equal(card._humanDiagnosticRow('Mop system', 'roller', data)[1], roller, `${file} ${lang}: mop system`);
    assert.equal(card._humanDiagnosticRow('Accounting', '', data)[1], accounting, `${file} ${lang}: accounting row`);
  }
  dom.window.close();
}
"""
        result = subprocess.run(['node', '-e', script], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_tank_type_missing_from_profile_is_not_shown_as_unknown_water(self):
        # #40: "Tracked reservoir: unknown" read as an unknown water level.
        script = r"""
const { JSDOM } = require('jsdom');
const fs = require('fs');
const assert = require('node:assert/strict');
for (const file of ['ha-vacuum-water-monitor.js', 'custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js']) {
  const dom = new JSDOM('<!doctype html>', {url:'http://localhost/', runScripts:'outside-only'});
  dom.window.matchMedia = () => ({matches:false, addEventListener(){}, removeEventListener(){}});
  dom.window.eval(fs.readFileSync(file,'utf8'));
  const card = dom.window.document.createElement('ha-vacuum-water-monitor');
  for (const [lang, expected] of [['en','Not specified · 4,000 ml'], ['pl','Nieokreślony · 4000 ml']]) {
    card._lang = lang;
    const value = card._humanDiagnosticRow('Tracked reservoir', '', {trackedReservoir:null, totalMl:4000})[1];
    assert.ok(!/unknown|nieznany/i.test(value), `${file} ${lang}: ${value}`);
    assert.ok(value.startsWith(expected.split(' · ')[0]), `${file} ${lang}: ${value}`);
  }
  dom.window.close();
}
"""
        result = subprocess.run(['node', '-e', script], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
