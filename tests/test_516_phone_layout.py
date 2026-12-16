"""5.16.0 owner review: Refilled on the first phone screen, Settings opens as headings,
a searchable collapsed model list, and read-only Settings for household members."""
from pathlib import Path
import json
import os
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js"

HARNESS = r"""
const {JSDOM}=require('jsdom'),fs=require('fs'),assert=require('assert/strict');
const pause=ms=>new Promise(r=>setTimeout(r,ms));
const opt=JSON.parse(process.env.OPT||'{}');
(async()=>{
 const dom=new JSDOM('<!doctype html><body></body>',{runScripts:'dangerously',url:'http://localhost/'}),w=dom.window;
 w.eval(fs.readFileSync(process.env.CARD_JS,'utf8'));require('./tests/catalog_preload.cjs')(w);
 const ids=Array.from({length:opt.robots||1},(_,i)=>i?`vacuum.r${i}`:'vacuum.t90');
 const yes={visible:true,read:true,execute:true},ro={visible:true,read:true,execute:false};
 const settingsAccess=opt.member?ro:yes;
 const settings=opt.ask?{}:{sharing_intro_choice:'not_now'};
 const hass={language:opt.lang||'en',locale:{language:opt.lang||'en'},user:{id:'u',is_admin:!opt.member,is_active:true},
  states:Object.fromEntries(ids.map(id=>[id,{entity_id:id,state:'docked',attributes:{friendly_name:id}}])),
  connection:{subscribeMessage:async()=>()=>{}},callWS:async m=>{const t=m.type.split('/').pop();
   if(t==='get_state')return {settings,tank_states:Object.fromEntries(ids.map(id=>[id,{initialized:true,used_ml:500,last_reset_ts:1}]))};
   if(t==='list_vacuums')return {vacuums:ids.map(id=>({entity_id:id,name:id==='vacuum.t90'?'T90':'Robot '+id.slice(-1),identity_group:id,balance_owner:id,tracked_capacity_ml:4000,profile_key:'ecovacs_deebot_t90_pro_omni'})),balance_links:{}};
   if(t==='get_feature_access')return {capabilities:{water:yes,settings:settingsAccess,measurements:settingsAccess},resources:Object.fromEntries(ids.map(id=>[id,{water:yes,settings:settingsAccess,measurements:settingsAccess}]))};
   if(t==='health')return {robots:ids.map(id=>({vacuum_entity:id,initialized:true,tracks_water:true,manual_empty_button:true,checks:[]}))};
   if(t==='profile_catalog')return {profiles:{},aliases:{},complete:!!m.keys===false};
   if(t==='set_settings')return {settings,bindings_refreshed:true};
   throw Error(t);
 }};
 const card=w.document.createElement('ha-vacuum-water-monitor');
 card.setConfig(opt.panel?{variant:'full',show_support:false}:{vacuum_entity:'vacuum.t90',show_support:false,variant:'full'});card.hass=hass;w.document.body.append(card);
 await pause(200);await card._refreshHealth(true);await pause(30);
 const sr=card.shadowRoot,q=s=>sr.querySelector(s),out={};
 const refill=q('[data-vwm-act="refill"]'),sharing=q('#vwm-sharing-intro'),help=q('#tip-banner'),tabs=q('.device-tabs');
 const after=(a,b)=>!!(a&&b&&(a.compareDocumentPosition(b)&w.Node.DOCUMENT_POSITION_FOLLOWING));
 out.refill=!!refill;out.sharing=!!sharing;out.sharingOpen=!!sharing?.open;out.sharingSummary=sharing?.querySelector('summary')?.textContent.trim()||'';
 out.sharingAfterRefill=after(refill,sharing);out.helpAfterRefill=after(refill,help);
 out.chipsMany=!!tabs?.classList.contains('many');
 card.setActiveTab('settings');await pause(50);
 const groups=[...sr.querySelectorAll('details.vwm-settings-group')];
 out.groups=groups.map(g=>[g.dataset.settingsGroup,g.open]);
 out.modelDbOpen=!!q('#vwm-model-db')?.open;out.modelRowsClosed=sr.querySelectorAll('tr[data-model-search]').length;
 out.readonlyNote=!!q('.vwm-readonly-note');out.manualAdd=!!q('#btn-add-manual-vacuum');out.discAdd=!!q('.disc-add-btn');
 const locked=[...sr.querySelectorAll('#vwm-settings-signals button, #vwm-settings-refill input, #vwm-settings-refill button')];
 out.lockedAllDisabledWithReason=locked.length>0&&locked.every(b=>b.disabled&&b.title);
 // Opening a heading link opens that section; the model list loads only when opened and can be searched.
 q('[data-settings-anchor="model"]').click();await pause(10);
 out.modelGroupOpenedByLink=q('#vwm-settings-model details.vwm-settings-group').open;
 const db=q('#vwm-model-db');db.open=true;db.dispatchEvent(new w.Event('toggle'));await pause(50);
 out.modelRows=sr.querySelectorAll('tr[data-model-search]').length;
 const search=q('#vwm-model-search');search.value='t90';search.dispatchEvent(new w.Event('input'));
 out.visibleAfterSearch=[...sr.querySelectorAll('tr[data-model-search]')].filter(r=>!r.hidden).length;
 out.countText=q('#vwm-model-count')?.textContent||'';
 console.log(JSON.stringify(out));card.remove();dom.window.close();
})().catch(e=>{console.error(e.stack||e);process.exit(1)});
"""


def run(**opt):
    env = {**os.environ, "CARD_JS": str(CARD), "OPT": json.dumps(opt)}
    result = subprocess.run(["node", "-e", HARNESS], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stdout + result.stderr)
    return json.loads(result.stdout.strip().splitlines()[-1])


class PhoneLayoutTests(unittest.TestCase):
    def test_refilled_comes_before_sharing_question_help_and_chips_stay_one_row(self):
        for lang, summary in (("en", "Optional measurement sharing"), ("pl", "Opcjonalne udostępnianie pomiarów")):
            with self.subTest(lang=lang):
                out = run(robots=7, ask=True, lang=lang, panel=True)
                self.assertTrue(out["refill"] and out["sharing"])
                self.assertFalse(out["sharingOpen"])
                self.assertEqual(out["sharingSummary"], summary)
                self.assertTrue(out["sharingAfterRefill"])
                self.assertTrue(out["helpAfterRefill"])
                self.assertTrue(out["chipsMany"])

    def test_settings_opens_as_headings_with_a_searchable_lazy_model_list(self):
        out = run(robots=2)
        self.assertEqual([g for g, _ in out["groups"]], ["robots", "refill", "thresholds", "notifications", "signals", "calibration", "model"])
        self.assertFalse(any(open_ for _, open_ in out["groups"]))
        self.assertFalse(out["modelDbOpen"])
        self.assertEqual(out["modelRowsClosed"], 0)
        self.assertTrue(out["modelGroupOpenedByLink"])
        self.assertGreater(out["modelRows"], 10)
        self.assertGreaterEqual(out["visibleAfterSearch"], 1)
        self.assertLess(out["visibleAfterSearch"], out["modelRows"])
        self.assertIn(str(out["visibleAfterSearch"]), out["countText"])
        self.assertTrue(out["manualAdd"])
        self.assertFalse(out["readonlyNote"])

    def test_household_settings_are_read_only_with_a_reason(self):
        out = run(robots=2, member=True)
        self.assertTrue(out["readonlyNote"])
        self.assertFalse(out["manualAdd"])
        self.assertFalse(out["discAdd"])
        self.assertTrue(out["lockedAllDisabledWithReason"])
