"""5.16.1 P-HOME round: card Diagnostics in the UI language with local numbers,
one time format from the HA profile, assigned signals grouped, and Repair
texts naming the button Home Assistant really shows."""
from pathlib import Path
import json
import os
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js"
TRANSLATIONS = ROOT / "custom_components/ha_vacuum_water_monitor/translations"
REPORTED = 1797426903810  # 2026-12-16 13:15:03.810 UTC

HARNESS = r"""
const {JSDOM}=require('jsdom'),fs=require('fs');
const opt=JSON.parse(process.env.OPT);
const dom=new JSDOM('<!doctype html><body></body>',{runScripts:'dangerously',url:'http://localhost/'}),w=dom.window;
w.eval(fs.readFileSync(process.env.CARD_JS,'utf8'));
const card=w.document.createElement('ha-vacuum-water-monitor');
card.setConfig({devices:[{vacuum_entity:'vacuum.x'}]});
card._hass={language:opt.lang,locale:{language:opt.lang,time_format:opt.clock,time_zone:'server'},config:{time_zone:'Europe/Rome'},states:{},user:{is_admin:true}};
card._lang=opt.lang;
const signals={};for(let i=0;i<13;i++)signals['role_'+i]='sensor.s'+i;
const ts=Number(process.env.REPORTED);
const data={lastAccountingInterruption:{ts,reasons:['area_reset'],source:'area',resolved_ts:ts+3600000,refill_source:'card'},
 signals,accountingSource:'area',stateReason:'idle',estimatedM2PerActiveMinute:1.25,uncertaintyPercent:50,
 calibrationHistory:[{error_percent:-11.8,accepted:true},{error_percent:3,accepted:false},{error_percent:2,accepted:false,reason:'calibration_sample_sequential_estimate'}],
 refillHistory:[{ts,source:'card'}],calibrationSamples:5,calibrationFactor:1.364,tankLevel:40,dockTankLevel:60,
 consumptionResolution:{source:'device_calibration',validation:{max_error_ml:12.5}}};
const d=new w.DOMParser().parseFromString(card._buildDiagnostics(data),'text/html');
const labels=[...d.querySelectorAll('.diagnostics-label')].map(e=>e.textContent),values=[...d.querySelectorAll('.diagnostics-value')].map(e=>e.textContent);
console.log(JSON.stringify({rows:labels.map((l,i)=>[l,values[i]]),short:card._haDateTime(ts,true),long:card._haDateTime(ts)}));
"""


def run(lang, clock="language"):
    env = {**os.environ, "CARD_JS": str(CARD), "OPT": json.dumps({"lang": lang, "clock": clock}),
           "REPORTED": str(REPORTED), "TZ": "America/Los_Angeles"}
    result = subprocess.run(["node", "-e", HARNESS], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stdout + result.stderr)
    return json.loads(result.stdout.strip().splitlines()[-1])


class DiagnosticsLanguageTests(unittest.TestCase):
    def test_polish_diagnostics_have_no_english_and_local_numbers(self):
        out = run("pl")
        rows = dict(out["rows"])
        self.assertEqual(rows["Kalibracja robota"], "5 zbiorników / korekta ×1,36")
        self.assertTrue(rows["Ostatnie puste zbiorniki"].startswith("-11,8% · +3% (nieużyty do kalibracji) · +2% (nienauczony"))
        self.assertIn("1,25 m²/min", rows["Przelicznik czasu pracy"])
        self.assertTrue(rows["Procenty zbiorników"].startswith("dostępne (40% / 60%)"))
        self.assertIn("12,5 ml (to nie gwarantowana granica)", " ".join(rows.values()))
        text = json.dumps(out["rows"], ensure_ascii=False)
        for english in ("tank", "correction", "available", "not used", "guaranteed", "Reason unavailable",
                        "Powód niedostępny", "ago", "-11.8"):
            self.assertNotIn(english, text)

    def test_english_unused_tank_has_a_reason(self):
        rows = dict(run("en")["rows"])
        self.assertIn("+3% (not used for calibration)", rows["Last empty tanks"])
        self.assertEqual(rows["Device calibration"], "5 tanks / correction ×1.36")

    def test_assigned_signals_are_one_row_with_a_count(self):
        for lang, label, value in (("pl", "Przypisane sygnały", "13 sygnałów"), ("en", "Assigned signals", "13 signals")):
            out = run(lang)
            labels = [row[0] for row in out["rows"]]
            self.assertEqual(labels.count(label), 1)
            self.assertNotIn("Przypisany sygnał", labels)
            self.assertTrue(dict(out["rows"])[label].startswith(value))


class OneTimeFormatTests(unittest.TestCase):
    def test_clock_follows_the_ha_profile_everywhere(self):
        twelve = run("en", "12")
        rows = dict(twelve["rows"])
        for text in (rows["Last accounting interruption"], rows["Recent refills"], twelve["short"], twelve["long"]):
            self.assertRegex(text, r"(?<!\d)2:15\s?PM")  # 12-hour, no leading zero, HA zone (Rome)
        twentyfour = run("en", "24")
        for text in (dict(twentyfour["rows"])["Last accounting interruption"], twentyfour["short"]):
            self.assertIn("14:15", text)
            self.assertNotIn("PM", text)
        polish = run("pl")
        self.assertIn("14:15", polish["short"])
        self.assertIn("14:15", dict(polish["rows"])["Ostatnie przerwanie bilansu"])

    def test_history_and_alerts_use_the_same_formatter(self):
        source = CARD.read_text(encoding="utf-8")
        self.assertFalse("new Intl.DateTimeFormat(pl?'pl-PL':'en-GB'" in source, "history has its own clock")
        self.assertFalse("date.toLocaleString(this._lang)" in source, "alerts have their own clock")
        self.assertTrue("const time=ts=>this._haDateTime(ts,true)" in source)


class RepairButtonLabelTests(unittest.TestCase):
    # ui.panel.config.integrations.config_flow.submit in the HA frontend
    # (2025.1 and 2026.2): the button a Repair step shows.
    BUTTON = {"en": "Submit", "pl": "Zatwierdź", "it": "Invia"}

    def test_repair_texts_name_the_real_button(self):
        for lang, button in self.BUTTON.items():
            issues = json.loads((TRANSLATIONS / f"{lang}.json").read_text(encoding="utf-8"))["issues"]
            named = 0
            for key, issue in issues.items():
                for step in (issue.get("fix_flow", {}).get("step") or {}).values():
                    text = step.get("description", "")
                    self.assertNotIn("Prześlij", text, key)
                    for other in set(self.BUTTON.values()) - {button}:
                        self.assertIsNone(re.search(rf"\b{other}\b", text), (lang, key, other))
                    named += text.count(button)
            self.assertGreaterEqual(named, 3, lang)


if __name__ == "__main__":
    unittest.main()
