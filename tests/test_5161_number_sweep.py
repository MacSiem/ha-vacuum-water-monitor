"""5.16.1 P-HOME round 3: every number in the card uses the UI language's
format (no "68.2%" in Polish) and every date has a month name (no "12/6/26").
The sweep renders all tabs with decimal data and reads the visible text."""
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js"
# "Now" for the card: the date checks below name the month, so the sample data
# must not follow the real date.
NOW = int(datetime(2026, 12, 17, 14, 12, tzinfo=timezone.utc).timestamp() * 1000)

HARNESS = r"""
const {JSDOM}=require('jsdom'),fs=require('fs');
const pause=ms=>new Promise(r=>setTimeout(r,ms));
const lang=process.env.LANG_UI;
(async()=>{
 const dom=new JSDOM('<!doctype html><body></body>',{runScripts:'dangerously',url:'http://localhost/',pretendToBeVisual:true}),w=dom.window;
 // The card reads the clock itself: start it at NOW and let it keep running.
 const RealDate=w.Date,shift=Number(process.env.NOW_MS)-RealDate.now();
 w.Date=class extends RealDate{constructor(...a){if(a.length)super(...a);else super(RealDate.now()+shift);}static now(){return RealDate.now()+shift;}};
 w.eval(fs.readFileSync(process.env.CARD_JS,'utf8'));
 const id='vacuum.t90',yes={visible:true,read:true,execute:true},now=Number(process.env.NOW_MS);
 const sessions=[...Array(6)].map((_,i)=>({ts:now-i*86400000-3600000,type:'automatic',water:123.45+i*0.5,area:22.5+i*0.1,duration_s:1830,accounting_valid:true,exposure_complete:true,context:{m:1},segments:1,method:'area',evidence:'estimate',mopped_m2:21.7}));
 const tank={initialized:true,used_ml:1234.5,last_reset_ts:now-5*86400000,cycle_full_confirmed:true,automatic_sessions:sessions,
  calibration_factor:1.364,calibration_samples:5,calibration_history:[{ts:now-86400000,error_percent:-11.8,accepted:true,predicted_ml:3456.7,target_ml:3800}],
  refill_history:[{ts:now-5*86400000,source:'card'}],last_accounting_interruption:{ts:now-7200000,reasons:['area_reset'],source:'area',resolved_ts:now-3600000,area_observation:{raw_value:12.5,previous_m2:10.5,current_m2:2.25,delta_m2:-8.25,ceiling_m2:25,interval_seconds:60.5,version:'5.16.1'}}};
 const report={vacuum_entity:id,initialized:true,tracks_water:true,tank_empty:false,manual_empty_button:true,checks:[],estimate_basis:'class_prior',uncertainty_percent:50,remaining_percent:69.1,remaining_ml:2765.5,capacity_ml:4000,
  supply:{cleanings_left:12.5,days_left:6.5,basis_runs:5},typical_error_percent:7.5};
 const states={[id]:{entity_id:id,state:'docked',attributes:{friendly_name:'T90'}},
  'sensor.t90_water':{entity_id:'sensor.t90_water',state:'69.1',attributes:{vacuum_entity:id,unit_of_measurement:'%',remaining_ml:2765.5}}};
 const hass={language:lang,locale:{language:lang,time_format:process.env.CLOCK||'language',time_zone:'server',number_format:'language'},config:{time_zone:'Europe/Rome'},user:{id:'u',is_admin:true,is_active:true},states,
  connection:{subscribeMessage:async()=>()=>{}},callWS:async m=>{
   if(m.type==='history/history_during_period')return {'sensor.t90_water':[...Array(20)].map((_,i)=>({s:String(68.2-i*1.35),lc:(now-i*3600000)/1000}))};
   if(m.type.endsWith('/get_state'))return {settings:{sharing_intro_choice:'not_now'},tank_states:{[id]:tank}};
   if(m.type.endsWith('/list_vacuums'))return {vacuums:[{entity_id:id,name:'T90',identity_group:id,tracked_capacity_ml:4000,profile_key:'ecovacs_deebot_t90_pro_omni',estimate_basis:'class_prior',usage_ml_per_m2:{default:10.5},wash_volume_ml:200,estimated_m2_per_active_minute:1.25,uncertainty_percent:50}],balance_links:{}};
   if(m.type.endsWith('/get_feature_access'))return {capabilities:{water:yes,settings:yes,measurements:yes},resources:{[id]:{water:yes,settings:yes,measurements:yes}}};
   if(m.type.endsWith('/health'))return {robots:[report]};
   return {};
  }};
 const card=w.document.createElement('ha-vacuum-water-monitor');
 card.setConfig({devices:[{vacuum_entity:id,name:'T90'}],show_support:false});
 card.hass=hass;w.document.body.append(card);await pause(150);await card._refreshHealth(true);await pause(30);
 const out={};
 for(const tab of ['water','history','maintenance','settings']){
  card._settingsOpen=new Set(['robots','refilling','thresholds','notifications','signals','calibration','model','access']);
  card._activeTab=tab;card._lastHtml='';card._render({preserveDraft:true});await pause(80);card._lastHtml='';card._render({preserveDraft:true});await pause(30);
  const holder=w.document.createElement('div');holder.innerHTML=card.shadowRoot.innerHTML;holder.querySelectorAll('style,script').forEach(e=>e.remove());
  // The support report stays English for GitHub issues (test_5161_round4).
  holder.querySelectorAll('#vwm-diagnostic-report').forEach(e=>e.remove());
  out[tab]=holder.textContent.replace(/\s+/g,' ');
 }
 console.log(JSON.stringify(out));
 card.remove();dom.window.close();
})().catch(e=>{console.error(e.stack||e);process.exit(1)});
"""

# Version numbers, web addresses and the licence name are not quantities.
NOT_QUANTITIES = re.compile(r"https?://\S+|v?\d+\.\d+\.\d+|CC BY \d\.\d")
NUMERIC_DATE = re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b|\b\d{1,2}\.\d{1,2}\.\d{2,4}\b")


def render(lang, clock="language"):
    env = {**os.environ, "CARD_JS": str(CARD), "LANG_UI": lang, "CLOCK": clock, "NOW_MS": str(NOW)}
    result = subprocess.run(["node", "-e", HARNESS], cwd=ROOT, env=env, capture_output=True, text=True, timeout=90)
    if result.returncode:
        raise AssertionError(result.stdout + result.stderr)
    return json.loads(result.stdout.strip().splitlines()[-1])


class NumberSweepTests(unittest.TestCase):
    def test_polish_card_has_no_decimal_point_on_any_tab(self):
        tabs = render("pl")
        self.assertEqual(set(tabs), {"water", "history", "maintenance", "settings"})
        for tab, text in tabs.items():
            with self.subTest(tab=tab):
                self.assertGreater(len(text), 300)
                clean = NOT_QUANTITIES.sub("", text)
                hits = [clean[max(0, m.start() - 30):m.end() + 10] for m in re.finditer(r"\d\.\d", clean)]
                self.assertEqual(hits, [])
        self.assertIn("42,6%", tabs["history"])
        self.assertIn("ok. 12,5 sprzątania", tabs["water"])

    def test_dates_have_a_month_name_everywhere(self):
        for lang, clock in (("en", "12"), ("en", "24"), ("pl", "language")):
            tabs = render(lang, clock)
            for tab, text in tabs.items():
                with self.subTest(lang=lang, clock=clock, tab=tab):
                    self.assertIsNone(NUMERIC_DATE.search(NOT_QUANTITIES.sub("", text)))
            history = tabs["history"]
            if lang == "pl":
                self.assertRegex(history, r"\d{1,2} gru, \d{2}:\d{2}")
            elif clock == "12":
                self.assertRegex(history, r"Dec \d{1,2}, \d{1,2}:\d{2}\s?[AP]M")
            else:
                self.assertRegex(history, r"Dec \d{1,2}, \d{2}:\d{2}")


if __name__ == "__main__":
    unittest.main()
