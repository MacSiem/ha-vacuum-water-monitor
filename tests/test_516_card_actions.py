"""5.16.0 water card: Refilled / The tank is empty now / Undo up front (#26),
readable on phones, and a card that does no work for robots it does not show."""
from pathlib import Path
import json
import os
import re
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
 w.eval(fs.readFileSync(process.env.CARD_JS,'utf8'));
 const id='vacuum.t90',calls=[];const yes={visible:true,read:true,execute:true};
 const water=opt.member?{visible:true,read:true,execute:false}:yes;
 let used=1000,offer=0;
 const report={vacuum_entity:id,initialized:true,tracks_water:true,tank_empty:false,manual_empty_button:opt.empty!==false,checks:[]};
 const hass={language:opt.lang||'en',locale:{language:opt.lang||'en'},user:{id:'u',is_admin:!opt.member,is_active:true},
  states:{[id]:{entity_id:id,state:'docked',attributes:{friendly_name:'T90'}}},
  connection:{subscribeMessage:async()=>()=>{}},callWS:async m=>{calls.push(structuredClone(m));
   if(m.type.endsWith('/get_state'))return {settings:{sharing_intro_choice:'not_now'},tank_states:{[id]:{initialized:true,used_ml:used,last_reset_ts:1}}};
   if(m.type.endsWith('/list_vacuums'))return {vacuums:[{entity_id:id,name:'T90',identity_group:id,tracked_capacity_ml:4000}],balance_links:{}};
   if(m.type.endsWith('/get_feature_access'))return {capabilities:{water,settings:yes,measurements:yes},resources:{[id]:{water,settings:yes,measurements:yes}}};
   if(m.type.endsWith('/health'))return {robots:[report]};
   if(m.type.endsWith('/reset_tank')||m.type.endsWith('/mark_empty')){await pause(40);used=0;offer++;
     return {state:{initialized:true,used_ml:0,last_reset_ts:2},vacuum_entity:id,undo:{token:'tok'+offer,kind:'refill',seconds:30}};}
   if(m.type.endsWith('/undo_action')){if(opt.undoError){const e=new Error('x');e.code=opt.undoError;throw e;}used=1000;
     return {state:{initialized:true,used_ml:1000,last_reset_ts:1},vacuum_entity:id,undone:'refill'};}
   if(m.type.endsWith('/set_settings'))return {settings:{},bindings_refreshed:true};
   throw Error(m.type);
  }};
 const card=w.document.createElement('ha-vacuum-water-monitor');
 card.setConfig({devices:[{vacuum_entity:id,name:'T90'}],show_support:false,...(opt.variant?{variant:opt.variant}:{})});
 card.hass=hass;w.document.body.append(card);await pause(150);await card._refreshHealth(true);await pause(30);
 const sr=card.shadowRoot,q=s=>sr.querySelector(s),out={calls:()=>calls.map(c=>c.type.split('/').pop())};
 const result={};
 result.refill=!!q('[data-vwm-act="refill"]');result.empty=!!q('[data-vwm-act="empty"]');
 result.inDetails=[...sr.querySelectorAll('[data-vwm-act]')].some(b=>b.closest('details'));
 result.disabled=[...sr.querySelectorAll('[data-vwm-act]')].map(b=>b.disabled);
 result.labels=[...sr.querySelectorAll('[data-vwm-act]')].map(b=>b.textContent.trim());
 const top=q('.vwm-top'),supply=q('.vwm-supply-answer, .supply-answer');
 result.topFirst=!!top&&(!supply||!!(top.compareDocumentPosition(supply)&w.Node.DOCUMENT_POSITION_FOLLOWING));
 result.status=(q('.vwm-action-status')||{}).textContent||'';
 result.html=sr.innerHTML;
 if(opt.click&&!opt.member){
  const b=q(`[data-vwm-act="${opt.click}"]`);b.click();b.click();q(`[data-vwm-act="${opt.click}"]`)?.click();
  await pause(10);result.busy=(q('.vwm-action-status')||{}).textContent;await pause(120);
  result.after=(q('.vwm-action-status')||{}).textContent;
  result.undoLabel=(q('[data-vwm-act="undo"]')||{}).textContent?.trim()||'';
  if(opt.undo){q('[data-vwm-act="undo"]').click();await pause(80);result.afterUndo=(q('.vwm-action-status')||{}).textContent;}
 }
 result.calls=calls.map(c=>c.type.split('/').pop());result.undoCalls=calls.filter(c=>c.type.endsWith('/undo_action'));
 console.log(JSON.stringify(result));card.remove();dom.window.close();
})().catch(e=>{console.error(e.stack||e);process.exit(1)});
"""


def run(**opt):
    env = {**os.environ, "CARD_JS": str(CARD), "OPT": json.dumps(opt)}
    result = subprocess.run(["node", "-e", HARNESS], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stdout + result.stderr)
    return json.loads(result.stdout.strip().splitlines()[-1])


class WaterActionTests(unittest.TestCase):
    def test_both_actions_are_visible_at_the_top_without_expanding(self):
        out = run()
        self.assertTrue(out["refill"])
        self.assertTrue(out["empty"])
        self.assertFalse(out["inDetails"])
        self.assertTrue(out["topFirst"])
        self.assertEqual(out["labels"][:2], ["Refilled", "The tank is empty now"])
        self.assertNotIn('data-setup="mark-empty"', out["html"])

    def test_compact_and_tile_cards_carry_the_same_actions(self):
        for variant in ("compact", "tile"):
            with self.subTest(variant=variant):
                out = run(variant=variant)
                self.assertTrue(out["refill"])

    def test_empty_action_only_for_robots_without_their_own_signal(self):
        out = run(empty=False)
        self.assertTrue(out["refill"])
        self.assertFalse(out["empty"])

    def test_polish_labels_match_the_button_entities(self):
        out = run(lang="pl")
        self.assertEqual(out["labels"][:2], ["Dolano", "Zbiornik jest teraz pusty"])
        translations = json.loads((ROOT / "custom_components/ha_vacuum_water_monitor/translations/pl.json").read_text())
        buttons = translations["entity"]["button"]
        self.assertEqual(buttons["tank_empty"]["name"], "Zbiornik jest teraz pusty")
        self.assertEqual(buttons["refilled"]["name"] if "refilled" in buttons else buttons["refill"]["name"], "Dolano")

    def test_double_press_sends_one_request_then_offers_undo(self):
        out = run(click="refill", undo=True)
        self.assertEqual(out["calls"].count("reset_tank"), 1)
        self.assertEqual(out["busy"], "Saving…")
        self.assertIn("Refill saved", out["after"])
        self.assertRegex(out["undoLabel"], r"^Undo \((29|30) s\)$")
        self.assertEqual(out["undoCalls"][0]["token"], "tok1")
        self.assertIn("previous state is back", out["afterUndo"])

    def test_tank_empty_is_one_press_with_undo(self):
        out = run(click="empty")
        self.assertEqual(out["calls"].count("mark_empty"), 1)
        self.assertIn("Marked empty", out["after"])
        self.assertTrue(out["undoLabel"].startswith("Undo"))

    def test_refused_undo_is_explained_in_polish(self):
        out = run(click="refill", undo=True, lang="pl", undoError="undo_changed")
        self.assertIn("Nie można cofnąć", out["afterUndo"])
        out = run(click="refill", undo=True, lang="pl", undoError="undo_expired")
        self.assertIn("Cofnięcie nie jest już dostępne", out["afterUndo"])

    def test_household_member_sees_actions_disabled_with_a_reason(self):
        out = run(member=True)
        self.assertTrue(out["refill"])
        self.assertTrue(all(out["disabled"]))
        self.assertIn("administrator", out["status"])

    def test_rendered_card_has_no_emoji(self):
        html = run()["html"]
        self.assertIsNone(re.search(r"[\U0001F300-\U0001FAFF☀-➿]", html))


class CardSourceTests(unittest.TestCase):
    source = CARD.read_text(encoding="utf-8")

    def test_no_done_or_error_placeholder_messages(self):
        self.assertNotIn("'Done!'", self.source)
        self.assertNotIn("'Error!'", self.source)

    def test_no_text_smaller_than_12px(self):
        body = re.sub(r"const CALIBRATION_DATA = \{.*?\n\};", "", self.source, flags=re.S)
        small = [m.group(0) for m in re.finditer(r"font-size\s*(?::\s*([0-9.]+)px|=\"([0-9.]+)\")", body)
                 if float(m.group(1) or m.group(2)) < 12]
        small += [m.group(0) for m in re.finditer(r"font-size\s*:\s*(0?\.[0-9]+)(?:r?em)", body)]
        self.assertEqual(small, [])

    def test_buttons_have_44px_targets(self):
        self.assertIn("min-height:44px", self.source)
        self.assertRegex(self.source, r"\.card button \{ min-width:44px; \}")

    def test_prose_wraps_only_between_words(self):
        self.assertNotIn("word-break: break-word", self.source)
        self.assertNotIn("word-break: break-all", self.source)

    def test_forecast_learning_text_says_what_is_counted(self):
        self.assertIn("The forecast appears after 3 mopping runs (recorded: {n} of 3)", self.source)
        self.assertIn("Prognoza pojawi się po 3 sprzątaniach z mopem (zapisane: {n} z 3)", self.source)

    def test_water_range_carries_the_uncertainty_of_the_water_used(self):
        script = r"""
const {JSDOM}=require('jsdom'),fs=require('fs');
const out={};
for(const file of [process.env.CARD_JS, process.env.WWW_JS]){
 const dom=new JSDOM('<!doctype html><body></body>',{runScripts:'dangerously'});dom.window.eval(fs.readFileSync(file,'utf8'));
 const card=dom.window.document.createElement('ha-vacuum-water-monitor');card._lang='pl';card._healthFor=()=>null;
 const rows=[];
 for(const used of [369,3600,0]){
  const data={initialized:true,remainingL:(4000-used)/1000,totalMl:4000,profileKey:'roller',uncertaintyPercent:50,percentRemaining:(4000-used)/40};
  const root=dom.window.document.createElement('div');root.innerHTML=card._buildSupplyAnswer({vacuum_entity:'vacuum.r'},data);
  rows.push({used,range:card._supplyPresentation({},data).waterRange(data.remainingL,4),answer:root.querySelector('[data-water-range]')?.textContent||null,gauge:card._gaugePercent({},data)});
 }
 out[file===process.env.CARD_JS?'root':'www']=rows;
}
console.log(JSON.stringify(out));
"""
        env = {**os.environ, "CARD_JS": str(ROOT / "ha-vacuum-water-monitor.js"), "WWW_JS": str(CARD)}
        out = json.loads(subprocess.run(["node", "-e", script], cwd=ROOT, env=env, capture_output=True, text=True, timeout=30, check=True).stdout.strip().splitlines()[-1])
        self.assertEqual(out["root"], out["www"])
        low, high, empty = out["root"]
        # Roller +-50 %, 369 ml used of 4 L: 4 - 0.369 x 1.5 .. 4 - 0.369 x 0.5; the ring is the point estimate.
        # 3.4465..3.8155 L, rounded outwards to one decimal (5.17.0).
        self.assertEqual(low["range"], "3,4–3,9")
        self.assertIn("3,4–3,9 L", low["answer"])
        self.assertAlmostEqual(low["gauge"], 90.775)
        # Near empty the range reaches zero: the risk is not understated.
        self.assertEqual(high["range"], "0–2,2")
        self.assertAlmostEqual(high["gauge"], 10.0)
        # Nothing used: no spread.
        self.assertEqual(empty["range"], "4,0")
        self.assertEqual(empty["gauge"], 100.0)

class CardPerformanceTests(unittest.TestCase):
    def test_signature_reads_only_the_robots_this_card_shows(self):
        script = r"""
const {JSDOM}=require('jsdom'),fs=require('fs'),assert=require('assert/strict');
const dom=new JSDOM('<!doctype html><body></body>',{runScripts:'dangerously'});dom.window.eval(fs.readFileSync(process.env.CARD_JS,'utf8'));
const card=dom.window.document.createElement('ha-vacuum-water-monitor');
card.setConfig({devices:[{vacuum_entity:'vacuum.a',charge_sensor:'sensor.a_battery'}]});
const base={'vacuum.a':{state:'docked',attributes:{}},'sensor.a_battery':{state:'80',attributes:{}}};
for(let i=0;i<2000;i++)base['sensor.x'+i]={state:String(i),attributes:{}};
base['vacuum.other']={state:'cleaning',attributes:{}};
let enumerated=0;
const states=new Proxy(base,{ownKeys(t){enumerated++;return Reflect.ownKeys(t)}});
const one=card._hassSignature({states});
base['vacuum.other']={state:'docked',attributes:{}};base['sensor.x5']={state:'changed',attributes:{}};
const two=card._hassSignature({states});
base['sensor.a_battery']={state:'79',attributes:{}};
const three=card._hassSignature({states});
console.log(JSON.stringify({enumerated,same:one===two,charge:two!==three}));
"""
        env = {**os.environ, "CARD_JS": str(CARD)}
        out = json.loads(subprocess.run(["node", "-e", script], cwd=ROOT, env=env, capture_output=True, text=True, timeout=30, check=True).stdout.strip().splitlines()[-1])
        self.assertEqual(out["enumerated"], 0)
        self.assertTrue(out["same"])
        self.assertTrue(out["charge"])

    def test_panel_and_card_load_from_versioned_urls(self):
        init = (ROOT / "custom_components/ha_vacuum_water_monitor/__init__.py").read_text()
        self.assertIn('module_url=f"/{DOMAIN}/vwm-panel.js?v={VERSION}"', init)
        self.assertIn('config={"card_url": current_card_url(hass)}', init)


class CardCatalogTests(unittest.TestCase):
    def test_model_entries_arrive_before_the_first_ready_render_and_the_list_on_demand(self):
        script = r"""
const {JSDOM}=require('jsdom'),fs=require('fs'),assert=require('assert/strict');
const full=require('./tests/catalog_preload.cjs').catalog();
const pause=ms=>new Promise(r=>setTimeout(r,ms));
(async()=>{
 const dom=new JSDOM('<!doctype html><body></body>',{runScripts:'dangerously',url:'http://localhost/'}),w=dom.window;
 w.eval(fs.readFileSync(process.env.CARD_JS,'utf8'));
 const source=fs.readFileSync(process.env.CARD_JS,'utf8');
 assert(!source.includes('roborock_qrevo_5ae'),'no model list ships in the card');
 const id='vacuum.qrevo',yes={visible:true,read:true,execute:true},calls=[];
 const hass={language:'en',user:{id:'u',is_admin:true,is_active:true},states:{[id]:{entity_id:id,state:'docked',attributes:{}}},
  connection:{subscribeMessage:async()=>()=>{}},callWS:async m=>{calls.push(structuredClone(m));
   if(m.type.endsWith('/get_state'))return {settings:{sharing_intro_choice:'not_now'},tank_states:{[id]:{initialized:true,used_ml:0,last_reset_ts:1}}};
   if(m.type.endsWith('/list_vacuums'))return {vacuums:[{entity_id:id,name:'Qrevo',identity_group:id,profile_key:'roborock_qrevo_5ae',tracked_capacity_ml:4000}],balance_links:{}};
   if(m.type.endsWith('/get_feature_access'))return {capabilities:{water:yes,settings:yes,measurements:yes},resources:{[id]:{water:yes,settings:yes,measurements:yes}}};
   if(m.type.endsWith('/health'))return {robots:[]};
   if(m.type.endsWith('/profile_catalog')){
     if(!m.keys)return {profiles:Object.fromEntries(Object.entries(full.profiles).map(([k,v])=>[k,{...v,profile_descriptor:undefined}])),aliases:{},complete:true};
     const profiles={generic:full.profiles.generic},aliases={};
     for(const k of m.keys){const c=full.aliases[k];if(c){profiles[c]=full.profiles[c];aliases[k]=c;}}
     return {profiles,aliases,complete:false};
   }
   throw Error(m.type);
  }};
 const card=w.document.createElement('ha-vacuum-water-monitor');
 card.setConfig({devices:[{vacuum_entity:id}],show_support:false});
 let firstReadyHtml=null;const render=card._render.bind(card);
 card._render=(...a)=>{const r=render(...a);if(card._serverReady&&firstReadyHtml===null)firstReadyHtml=card.shadowRoot.innerHTML;return r;};
 card.hass=hass;w.document.body.append(card);await pause(150);
 const named=calls.filter(c=>c.type.endsWith('/profile_catalog'));
 assert.equal(named.length,1);assert.deepEqual(named[0].keys,['roborock_qrevo_5ae']);
 assert.match(firstReadyHtml,/Roborock Qrevo 5AE/i,'the model name is there on the first ready render');
 card.setActiveTab('database');
 assert.match(card.shadowRoot.textContent,/Loading the model list/);
 await pause(80);
 const all=calls.filter(c=>c.type.endsWith('/profile_catalog')&&!c.keys);
 assert.equal(all.length,1);
 assert(card.shadowRoot.querySelectorAll('tr').length>100);
 assert.doesNotMatch(card.shadowRoot.textContent,/Loading the model list/);
 console.log('ok');dom.window.close();
})().catch(e=>{console.error(e.stack||e);process.exit(1)});
"""
        env = {**os.environ, "CARD_JS": str(CARD)}
        result = subprocess.run(["node", "-e", script], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_card_does_not_guess_models_from_entity_ids(self):
        source = CARD.read_text(encoding="utf-8")
        self.assertNotIn("const MODEL_ALIASES", source)
        resolver = source.split("  _resolveProfileKey(device) {", 1)[1].split("\n  }\n", 1)[0]
        self.assertNotIn("vacuum_entity", resolver)
        # The catalog stays out of the card (5.16.0: 954 KB -> 518 KB); 5.17.0 adds
        # the band-source line and its Diagnostics row, and the scenario-matrix fixes
        # (robust card, offline robot) another 2 KB. 5.18.0 adds the Italian
        # texts (about 100 KB) and the dirty-water tank; 5.19.0 adds Package G
        # assumed-full, repeatability, and relative-% texts (~5 KB); 5.20.0 adds
        # the opt-in community sharing consent UI in EN/PL/IT (~12 KB).
        self.assertLess(CARD.stat().st_size, 715_000)
