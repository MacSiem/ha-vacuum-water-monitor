"""5.16.1 P-HOME round 4: 12-hour times without a leading zero and no zone
offset in the recorded-cycle list (D1), tile actions that stay inside the
56 px tile (D2), the measurement-plan checkbox in Polish (D3), one source for
the estimate band (health report = card note = Diagnostics = support report),
an English support report and correct plural forms of the weekly count."""
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import re
import subprocess
import unittest

from test_5161_sequential_estimate import T90, health

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js"
# 2026-12-17 07:12 in Europe/Rome (the HA server zone of the harness).
MORNING = int(datetime(2026, 12, 17, 6, 12, tzinfo=timezone.utc).timestamp() * 1000)
# "Now" for the card: eight hours after MORNING. The weekly count looks seven
# days back from the clock, so the harness must not follow the real date.
NOW = MORNING + 8 * 3600000

HARNESS = r"""
const {JSDOM}=require('jsdom'),fs=require('fs');
const pause=ms=>new Promise(r=>setTimeout(r,ms));
const opt=JSON.parse(process.env.OPT);
(async()=>{
 const dom=new JSDOM('<!doctype html><body></body>',{runScripts:'dangerously',url:'http://localhost/',pretendToBeVisual:true}),w=dom.window;
 // The card reads the clock itself: start it at opt.now and let it keep running.
 const RealDate=w.Date,shift=opt.now-RealDate.now();
 w.Date=class extends RealDate{constructor(...a){if(a.length)super(...a);else super(RealDate.now()+shift);}static now(){return RealDate.now()+shift;}};
 w.eval(fs.readFileSync(process.env.CARD_JS,'utf8'));
 const id='vacuum.t90',yes={visible:true,read:true,execute:true},now=opt.now,morning=opt.morning;
 const sessions=[...Array(opt.sessions)].map((_,i)=>({ts:i?now-i*3600000:morning,type:'automatic',water:120,area:22,duration_s:1800,accounting_valid:true,exposure_complete:true,context:{m:1},segments:1,method:'area',evidence:'estimate'}));
 const tank={initialized:true,used_ml:280,last_reset_ts:now-86400000,cycle_full_confirmed:true,automatic_sessions:sessions,
  calibration_factor:1.364,calibration_samples:5,calibration_history:[{ts:now-86400000,error_percent:-11.8,accepted:true}],refill_history:[{ts:now-86400000,source:'card'}]};
 const report={vacuum_entity:id,initialized:true,tracks_water:true,tank_empty:false,manual_empty_button:true,checks:[],
  estimate_basis:'class_prior',estimate_method:opt.method,uncertainty_percent:opt.uncertainty,uncertainty_source:opt.source,uncertainty_refills:opt.refills,uncertainty_last_ts:opt.refills?now-86400000:null,uncertainty_mode:opt.mode,consumption_settings:opt.cs,remaining_percent:93,remaining_ml:3720,capacity_ml:4000,
  supply:{cleanings_left:12.5,days_left:6.5,basis_runs:5}};
 const hass={language:opt.lang,locale:{language:opt.lang,time_format:opt.clock,time_zone:'server',number_format:'language'},config:{time_zone:'Europe/Rome'},
  user:{id:'u',is_admin:true,is_active:true},states:{[id]:{entity_id:id,state:'docked',attributes:{friendly_name:'T90'}}},
  connection:{subscribeMessage:async()=>()=>{}},callWS:async m=>{
   if(m.type.endsWith('/get_state'))return {settings:{sharing_intro_choice:'not_now'},tank_states:{[id]:tank}};
   // The descriptor still carries the prior band (50); the health report is the source.
   if(m.type.endsWith('/list_vacuums'))return {vacuums:[{entity_id:id,name:'T90',identity_group:id,tracked_capacity_ml:4000,profile_key:'ecovacs_deebot_t90_pro_omni',estimate_basis:'class_prior',usage_ml_per_m2:{default:10.5},uncertainty_percent:50}],balance_links:{}};
   if(m.type.endsWith('/get_feature_access'))return {capabilities:{water:yes,settings:yes,measurements:yes},resources:{[id]:{water:yes,settings:yes,measurements:yes}}};
   if(m.type.endsWith('/health'))return {robots:[report]};
   return {};
  }};
 const make=async config=>{const card=w.document.createElement('ha-vacuum-water-monitor');card.setConfig({devices:[{vacuum_entity:id,name:'T90'}],show_support:false,...config});
  card.hass=hass;w.document.body.append(card);await pause(150);await card._refreshHealth(true);await pause(30);card._lastHtml='';card._render({preserveDraft:true});await pause(30);return card;};
 const text=root=>{const holder=w.document.createElement('div');holder.innerHTML=root.innerHTML;holder.querySelectorAll('style,script').forEach(e=>e.remove());return holder;};
 const card=await make({});
 const device=card._getDevices()[0],data=card._calcDeviceData(device);
 const diag=new w.DOMParser().parseFromString(card._buildDiagnostics(data),'text/html');
 const labels=[...diag.querySelectorAll('.diagnostics-label')].map(e=>e.textContent),values=[...diag.querySelectorAll('.diagnostics-value')].map(e=>e.textContent);
 const cycles=new w.DOMParser().parseFromString(card._buildPrivateMeasurements(device),'text/html');
 const plan=new w.DOMParser().parseFromString(card._buildMeasurementPlan(device),'text/html');
 card._activeTab='history';card._lastHtml='';card._render({preserveDraft:true});await pause(50);
 const statBoxes=[...text(card.shadowRoot).querySelectorAll('.stat-box')].map(b=>b.textContent.replace(/\s+/g,' ').trim());
 const compact=await make({variant:'compact',compact:true});
 const tile=await make({variant:'tile',compact:true});
 const f=card._formatUi();
 console.log(JSON.stringify({
  rows:labels.map((l,i)=>[l,values[i]]),report:(diag.querySelector('pre')||{}).textContent||'',
  cycleOptions:[...cycles.querySelectorAll('#cal-cycle option')].map(o=>o.textContent),
  noTransfer:plan.querySelector('#cal-plan-no-transfer').parentElement.textContent.trim(),
  statBoxes,compact:text(compact.shadowRoot).textContent.replace(/\s+/g,' '),
  tileButtons:[...tile.shadowRoot.querySelectorAll('.vwm-tile-action [data-vwm-act]')].map(b=>({title:b.getAttribute('title'),name:b.textContent.trim()})),
  clock:f.clock(morning),clockOffset:f.clock(morning,true),point:f.pointLabel(morning),pointOffset:f.pointLabel(morning,true),
  range:f.range(new Date(morning).toISOString(),new Date(morning+3600000).toISOString()),history:card._haDateTime(morning,true),sessionsWord:[1,2,5,22].map(n=>card._sessionsWord(n))}));
 dom.window.close();
})().catch(e=>{console.error(e.stack||e);process.exit(1)});
"""


def render(lang="en", clock="language", uncertainty=50, method="area", sessions=6,
           source="prior", refills=0, mode="simultaneous", cs=None):
    opt = {"lang": lang, "clock": clock, "uncertainty": uncertainty, "method": method,
           "sessions": sessions, "morning": MORNING, "source": source, "refills": refills, "mode": mode, "cs": cs,
           "now": NOW}
    env = {**os.environ, "CARD_JS": str(CARD), "OPT": json.dumps(opt), "TZ": "America/Los_Angeles"}
    result = subprocess.run(["node", "-e", HARNESS], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise AssertionError(result.stdout + result.stderr)
    return json.loads(result.stdout.strip().splitlines()[-1])


def range_text(value):
    """Intl.DateTimeFormat#formatRange may join with a thin or narrow space."""
    return value.replace("\u202f", " ").replace("\u2009", " ")


class TwelveHourClockTests(unittest.TestCase):
    def test_twelve_hour_clock_has_no_leading_zero(self):
        out = render("en", "12")
        self.assertEqual(range_text(out["clock"]), "7:12 AM")
        self.assertEqual(range_text(out["history"]), "Dec 17, 7:12 AM")
        self.assertEqual(range_text(out["point"]), "Dec 17, 2026, 7:12 AM")
        self.assertNotRegex(range_text(out["range"]), r"\b0\d:\d\d")
        self.assertIn("7:12", range_text(out["range"]))
        for value in (out["clock"], out["history"], out["point"], out["range"]):
            self.assertNotRegex(range_text(value), r"\b07:12")

    def test_twenty_four_hour_clock_keeps_two_digits(self):
        out = render("pl", "24")
        self.assertEqual(out["clock"], "07:12")
        self.assertEqual(out["history"], "17 gru, 07:12")
        self.assertIn("07:12", out["point"])

    def test_recorded_cycle_has_no_zone_offset(self):
        for lang, clock in (("en", "12"), ("pl", "24"), ("en", "24")):
            out = render(lang, clock)
            self.assertTrue(out["cycleOptions"])
            for option in out["cycleOptions"]:
                self.assertNotRegex(option, r"GMT|UTC")
            self.assertNotIn("GMT", out["point"])
            # The offset stays only where two equal labels need it (DST hour).
            self.assertRegex(out["pointOffset"], r"GMT")
            self.assertRegex(out["clockOffset"], r"GMT")
        self.assertIn("Dec 17, 2026, 7:12 AM", range_text(render("en", "12")["cycleOptions"][0]))

    def test_every_two_digit_hour_in_the_card_follows_the_clock(self):
        source = CARD.read_text(encoding="utf-8")
        user_facing = [line for line in source.splitlines() if re.search(r"hour:\s*'2-digit'", line)]
        # Only internal calendar maths and the compact 24-hour chart axis stay 2-digit.
        for line in user_facing:
            self.assertRegex(line, r"en-GB-u-nu-latn|en-CA|h23")


class TileLayoutTests(unittest.TestCase):
    def test_tile_actions_are_icon_buttons_with_names(self):
        for lang, refilled, empty in (("pl", "Dolano", "Zbiornik jest teraz pusty"),
                                      ("en", "Refilled", "The tank is empty now")):
            out = render(lang)
            self.assertEqual([b["title"] for b in out["tileButtons"]], [refilled, empty])
            self.assertEqual([b["name"] for b in out["tileButtons"]], [refilled, empty])

    def test_tile_css_keeps_actions_in_one_row_inside_the_tile(self):
        css = CARD.read_text(encoding="utf-8")
        self.assertIn(".card .vwm-tile-action .vwm-action-buttons{display:flex;flex-direction:row!important;flex-wrap:nowrap", css)
        self.assertIn(".card .vwm-tile-action .vwm-act{flex:0 0 44px!important;width:44px!important;height:44px", css)
        self.assertRegex(css, r"\.card \.vwm-tile-action \.vwm-act>span,\.card \.vwm-tile-action \.vwm-action-status\{position:absolute!important")
        self.assertIn('@container (max-width:299px){.card .vwm-tile-action [data-vwm-act="empty"]{display:none}}', css)
        # The tile stays one row of 56 px; the text column can shrink and ellipsize.
        self.assertIn("ha-card:has(.vwm-tile){height:56px", css)
        self.assertIn(".vwm-tile-copy{display:grid;min-width:0}", css)


class MeasurementPlanTextTests(unittest.TestCase):
    def test_no_transfer_checkbox_is_polish(self):
        self.assertEqual(render("pl")["noTransfer"],
                         "Potwierdzam, że w cyklu pomiarowym z tego zbiornika nie ma niemierzonych przelewów ani innego zużycia wody.")

    def test_every_water_text_literal_has_a_polish_entry(self):
        source = CARD.read_text(encoding="utf-8")
        start = source.index("const VWM_WATER_TEXT_PL = {")
        block = source[start:source.index("\n};", start)]
        keys = set(re.findall(r'^\s*"((?:[^"\\]|\\.)*)":', block, re.M))
        keys |= {json.loads(f'"{key}"') for key in keys}
        missing = []
        for quote, literal in re.findall(r"""_waterText\(\s*(['"])((?:\\.|(?!\1).)*)\1\s*\)""", source):
            text = json.loads('"' + literal.replace("\\'", "'").replace('"', '\\"') + '"') if quote == "'" else json.loads(f'"{literal}"')
            if text not in keys:
                missing.append(text)
        self.assertEqual(missing, [])


class UncertaintySourceTests(unittest.TestCase):
    """One band from one source (5.17.0): the health report, the Diagnostics
    row and the support report carry the percentage; the card shows only the
    range and what it rests on (refills, or "more accurate after the first
    refill to full" before the first one)."""

    @staticmethod
    def backend_band(mode):
        robot = T90(mode=mode)
        robot.step()
        for area in (5, 10):
            robot.step(vacuum="cleaning", area=area)
        estimate = robot.estimate()
        report = health.robot_health(robot.device, robot.device, robot.state, estimate)
        return report["uncertainty_percent"], report["uncertainty_source"], report["uncertainty_refills"]

    def test_four_places_agree_for_both_modes(self):
        # Cold start: no refill to full yet, so the band reflects the class_prior basis (50 %).
        for mode, method, uimode in (("mop_after_vacuum", "sequential_phase_estimate", "sequential"),
                                     ("vacuum_and_mop", "area", "simultaneous")):
            band, source, refills = self.backend_band(mode)
            self.assertEqual((band, source, refills), (50, "prior", 0))
            for lang, label, from_label, cold in (
                    ("pl", "Niepewność szacunku", "Źródło niepewności", "dokładniej po pierwszym dolaniu do pełna"),
                    ("en", "Estimate uncertainty", "Uncertainty from", "more accurate after the first refill to full")):
                with self.subTest(mode=mode, lang=lang):
                    out = render(lang, uncertainty=band, method=method, mode=uimode)
                    rows = dict(out["rows"])
                    self.assertEqual(rows[label], f"±{band}%")
                    self.assertIn("(", rows[from_label])
                    self.assertIn(f"Estimate uncertainty: ±{band}%", out["report"])
                    self.assertIn(cold, out["compact"])
                    self.assertNotIn(f"±{band}%", out["compact"])

    def test_learned_band_names_its_refills(self):
        for lang, line, row in (("pl", "z 3 dolań · ostatnie", "3 dolania do pełna (odkurzanie i mop razem)"),
                                ("en", "from 3 refills · last", "3 refills to full (vacuum and mop together)")):
            with self.subTest(lang=lang):
                out = render(lang, uncertainty=12, source="refills", refills=3)
                self.assertIn(line, out["compact"])
                self.assertNotIn("±12%", out["compact"])
                rows = dict(out["rows"])
                self.assertEqual(rows["Niepewność szacunku" if lang == "pl" else "Estimate uncertainty"], "±12%")
                self.assertTrue(rows["Źródło niepewności" if lang == "pl" else "Uncertainty from"].startswith(row))
        self.assertIn("z 1 dolania", render("pl", uncertainty=30, source="refills", refills=1)["compact"])

    def test_diagnostics_name_the_settings_read_and_not_reported(self):
        cs = {"read": ["water_level", "cleaning_mode"], "unavailable": ["passes", "carpet"]}
        rows = dict(render("en", cs=cs)["rows"])
        self.assertEqual(rows["Settings in the estimate"], "water level, cleaning mode")
        self.assertEqual(rows["Not reported by the integration"], "passes, carpets")
        rows = dict(render("pl", cs=cs)["rows"])
        self.assertEqual(rows["Ustawienia w szacunku"], "poziom wody, tryb sprzątania")
        self.assertEqual(rows["Integracja nie podaje"], "liczba przejazdów, dywany")

    def test_no_fixed_band_for_the_sequential_estimate_in_the_card(self):
        source = CARD.read_text(encoding="utf-8")
        start = source.index("uncertaintyPercent: Number.isFinite(Number(this._healthFor(device)?.uncertainty_percent))")
        self.assertLess(start, source.index("_vwmUncertainty(device.estimate_basis"))


class SupportReportLanguageTests(unittest.TestCase):
    def test_report_is_english_in_every_ui_language(self):
        # Every render shares NOW: the report names times ("8:13 PM"), so
        # renders a minute apart must not differ by the clock alone.
        english = render("en")["report"]
        for lang in ("pl", "it"):
            report = render(lang)["report"]
            self.assertEqual(report, english)
        for word in ("Nieznane", "Niepewność", "zbiornik", "nieużyty", "gru", ",3"):
            self.assertNotIn(word, render("pl")["report"])
        self.assertIn("Estimate uncertainty: ±50%", english)


class PluralTests(unittest.TestCase):
    def test_weekly_count_uses_plural_forms(self):
        self.assertEqual(render("pl", sessions=1)["sessionsWord"], ["sprzątanie", "sprzątania", "sprzątań", "sprzątania"])
        self.assertEqual(render("en", sessions=1)["sessionsWord"], ["session", "sessions", "sessions", "sessions"])
        for lang, sessions, expected in (("pl", 1, "1 sprzątanie"), ("pl", 3, "3 sprzątania"), ("pl", 6, "6 sprzątań"),
                                         ("en", 1, "1 session"), ("en", 6, "6 sessions"), ("it", 1, "1 sessione"), ("it", 6, "6 sessioni")):
            with self.subTest(lang=lang, sessions=sessions):
                self.assertEqual(render(lang, sessions=sessions)["statBoxes"][0], expected)


if __name__ == "__main__":
    unittest.main()
