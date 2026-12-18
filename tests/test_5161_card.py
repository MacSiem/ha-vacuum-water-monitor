"""5.16.1 (#26): the water card labels the vacuum-then-mop estimate and shows
times in Home Assistant's time zone. Scenario matrix E1, E2, E4."""
from pathlib import Path
import json
import os
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js"
REPORTED = 1797426903810  # 2026-12-16 13:15:03.810 UTC

HARNESS = r"""
const {JSDOM}=require('jsdom'),fs=require('fs');
const pause=ms=>new Promise(r=>setTimeout(r,ms));
const opt=JSON.parse(process.env.OPT||'{}');
(async()=>{
 const dom=new JSDOM('<!doctype html><body></body>',{runScripts:'dangerously',url:'http://localhost/'}),w=dom.window;
 w.eval(fs.readFileSync(process.env.CARD_JS,'utf8'));
 const id='vacuum.t90',yes={visible:true,read:true,execute:true};
 const report={vacuum_entity:id,initialized:true,tracks_water:true,tank_empty:false,manual_empty_button:true,checks:[],
   estimate_basis:'class_prior',uncertainty_percent:opt.band??75,estimate_method:('method' in opt)?opt.method:'sequential_phase_estimate',remaining_percent:89.5};
 const tank=opt.tank||{initialized:true,used_ml:420,last_reset_ts:1,cycle_full_confirmed:true,cycle_sequential_estimate:true};
 const hass={language:opt.lang||'en',locale:{language:opt.lang||'en',time_zone:'server'},config:{time_zone:'Europe/Rome'},
  user:{id:'u',is_admin:true,is_active:true},
  states:{[id]:{entity_id:id,state:'docked',attributes:{friendly_name:'T90'}}},
  connection:{subscribeMessage:async()=>()=>{}},callWS:async m=>{
   if(m.type.endsWith('/get_state'))return {settings:{sharing_intro_choice:'not_now'},tank_states:{[id]:tank}};
   if(m.type.endsWith('/list_vacuums'))return {vacuums:[{entity_id:id,name:'T90',identity_group:id,tracked_capacity_ml:4000,profile_key:'ecovacs_deebot_t90_pro_omni',estimate_basis:'class_prior'}],balance_links:{}};
   if(m.type.endsWith('/get_feature_access'))return {capabilities:{water:yes,settings:yes,measurements:yes},resources:{[id]:{water:yes,settings:yes,measurements:yes}}};
   if(m.type.endsWith('/health'))return {robots:[report]};
   return {};
  }};
 const card=w.document.createElement('ha-vacuum-water-monitor');
 card.setConfig({devices:[{vacuum_entity:id,name:'T90'}],show_support:false});
 card.hass=hass;w.document.body.append(card);await pause(150);await card._refreshHealth(true);await pause(30);
 card._render&&card._render();await pause(20);
 const sr=card.shadowRoot;
 const note=sr.querySelector('[data-sequential-estimate]');
 const diag=card._buildDiagnostics?card._buildDiagnostics({lastAccountingInterruption:tank.last_accounting_interruption||null,cycleActionTotals:{}}):null;
 console.log(JSON.stringify({note:note?note.textContent:null,unknown:(sr.querySelector('.balance-unknown')||{}).textContent||null,
   diag:diag,haTime:card._haDateTime(Number(process.env.REPORTED)),reasons:card._interruptionWords(['sequential_phase_unobserved','new_code'])}));
 card.remove();dom.window.close();
})().catch(e=>{console.error(e.stack||e);process.exit(1)});
"""


def run(**opt):
    # The browser is in another zone than Home Assistant on purpose.
    env = {**os.environ, "CARD_JS": str(CARD), "OPT": json.dumps(opt), "TZ": "America/Los_Angeles",
           "REPORTED": str(REPORTED)}
    result = subprocess.run(["node", "-e", HARNESS], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stdout + result.stderr)
    return json.loads(result.stdout.strip().splitlines()[-1])


class SequentialEstimateCardTests(unittest.TestCase):
    def test_label_and_tolerance_in_english_and_polish(self):
        out = run()
        self.assertIn("Vacuum-then-mop mode", out["note"])
        # 5.17.0: no percentage on the card; the band in % is in Diagnostics.
        self.assertIn("the range is wider", out["note"])
        self.assertNotIn("%", out["note"])
        out = run(lang="pl")
        self.assertIn("najpierw odkurzanie, potem mop", out["note"])
        self.assertIn("zakres jest szerszy", out["note"])
        self.assertNotIn("%", out["note"])

    def test_no_label_for_other_estimates(self):
        out = run(method=None, band=50, tank={"initialized": True, "used_ml": 420, "last_reset_ts": 1})
        self.assertIsNone(out["note"])

    def test_times_follow_home_assistant_zone_not_the_browser(self):
        out = run()
        self.assertIn("2:15", out["haTime"])  # 14:15 in Rome; the browser (Los Angeles) would say 5:15 AM
        self.assertNotIn("5:15", out["haTime"])
        self.assertNotIn(":03", out["haTime"])
        out = run(lang="it")
        self.assertIn("14:15", out["haTime"])
        self.assertIn("dic", out["haTime"])

    def test_unknown_note_and_diagnostics_have_no_iso_or_codes(self):
        tank = {"initialized": True, "used_ml": 420, "last_reset_ts": 1, "accounting_incomplete": True,
                "last_accounting_interruption": {"ts": REPORTED, "reasons": ["sequential_phase_unobserved"],
                                                 "source": "unknown"}}
        out = run(method=None, tank=tank)
        self.assertIn("2:15", out["unknown"])
        self.assertNotIn("T13:15", out["unknown"])
        # The human rows; the "For reporting" block keeps the codes on purpose.
        diagnostics = out["diag"].split('class="diagnostics-report"')[0]
        self.assertIn("2:15", diagnostics)
        self.assertNotIn(" ago", diagnostics)
        self.assertIn("vacuum-then-mop mode the robot does not report", diagnostics)
        self.assertNotIn("sequential_phase_unobserved", diagnostics)
        self.assertEqual(out["reasons"], "in a vacuum-then-mop mode the robot does not report which phase is running; "
                                         "part of the water use could not be counted")
        self.assertNotIn("unknown", diagnostics.lower())


if __name__ == "__main__":
    unittest.main()
