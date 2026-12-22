"""5.18.0 card: dirty-water tank, Italian, phone names, model database width."""
import json
from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
WWW = ROOT / "custom_components/ha_vacuum_water_monitor/www"
CARD = WWW / "ha-vacuum-water-monitor.js"


def node(script, payload=None):
    result = subprocess.run(["node", "-e", script, json.dumps(payload or {})], cwd=ROOT,
                            capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise AssertionError(result.stdout[-2000:] + result.stderr[-4000:])
    return json.loads(result.stdout.strip().splitlines()[-1])


HARNESS = r"""
const {JSDOM}=require('jsdom'),fs=require('fs');
const pause=ms=>new Promise(r=>setTimeout(r,ms));
const P=JSON.parse(process.argv[1]);
(async()=>{
 const dom=new JSDOM('<!doctype html><body></body>',{runScripts:'dangerously',url:'http://localhost/',pretendToBeVisual:true}),w=dom.window;
 w.eval(fs.readFileSync('custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js','utf8'));
 require('./tests/catalog_preload.cjs')(w);
 const id='vacuum.t90',yes={visible:true,read:true,execute:true},lang=P.lang||'en',calls=[];
 const admin=P.admin!==false;
 const access={water:yes,settings:yes,measurements:yes,maintenance:yes,history:yes,diagnostics:yes};
 const notifications=P.notifications||{events:{},persistent:true,notify_services:[]};
 const report={vacuum_entity:id,initialized:true,tracks_water:true,tank_empty:false,manual_empty_button:true,checks:[],
  ...(P.tank===undefined?{}:{dirty_tank:P.tank}),...(P.setup===undefined?{}:{dirty_tank_setup:P.setup})};
 const hass={language:lang,locale:{language:lang},config:{time_zone:'Europe/Rome'},user:{id:'u',is_admin:admin,is_active:true},
  services:{notify:P.notify||{}},states:{[id]:{entity_id:id,state:'docked',attributes:{}}},connection:{subscribeMessage:async()=>()=>{}},callWS:async m=>{
   const type=m.type.split('/').pop();
   if(type==='get_state')return {settings:{sharing_intro_choice:'not_now',notifications},tank_states:{[id]:{initialized:true,used_ml:280,last_reset_ts:Date.now()-60000,cycle_full_confirmed:true}}};
   if(type==='list_vacuums')return {vacuums:[{entity_id:id,name:'T90',identity_group:id,tracked_capacity_ml:4000}],balance_links:{}};
   if(type==='get_feature_access')return {capabilities:access,resources:{[id]:access}};
   if(type==='health')return {robots:[report]};
   if(type==='mark_dirty_emptied'){calls.push(m);if(P.fail)throw Object.assign(new Error('server text'),{code:P.fail});return {state:{},vacuum_entity:id,undo:{token:'tok',kind:'dirty',seconds:30}};}
   if(['undo_action','set_device_options','update_settings','save_settings','set_settings','mark_refilled'].includes(type)){calls.push(m);return {settings:{},undone:true};}
   if(type==='send_test_notification'){calls.push(m);return {delivered:['persistent_notification'],phones_delivered:2};}
   return {};}};
 const card=w.document.createElement('ha-vacuum-water-monitor');
 card.setConfig({devices:[{vacuum_entity:id,name:P.name||'T90',...(P.device||{})}],show_support:false,...(P.variant?{variant:P.variant}:{})});
 card.hass=hass;w.document.body.append(card);await pause(120);await card._refreshHealth(true);
 const root=()=>card.shadowRoot;
 const draw=async tab=>{if(tab)card._activeTab=tab;card._lastHtml='';card._render({preserveDraft:true});await pause(20);};
 const out=await (async()=>{%s})();
 await new Promise(r=>process.stdout.write(JSON.stringify(out)+'\n',r));
 clearInterval(card._undoTimer);dom.window.close();process.exit(0);
})().catch(e=>{console.error(e.stack||e);process.exit(1)});
"""

READ = r"""
 await draw(P.tab);
 const b=root().querySelector('[data-dirty-tank]');
 for(const s of root().querySelectorAll('style'))s.remove();
 return {html:root().innerHTML,block:b&&{source:b.dataset.dirtyTank,status:b.dataset.dirtyStatus,text:b.textContent.replace(/\s+/g,' ').trim(),
  buttons:[...b.querySelectorAll('[data-vwm-act]')].map(x=>x.dataset.vwmAct),injected:b.querySelectorAll('img').length}};
"""


def tank(**values):
    return {"source": "estimate", "status": "ok", "percent": 40, "used_ml": 880, "capacity_ml": 2200,
            "capacity_source": "model", "emptied_ts": 1797000000000, "incomplete": False, "reason": None,
            "can_mark_emptied": True, "since_ts": None, **values}


def show(**payload):
    return node(HARNESS % READ, payload)


class DirtyTankCardTests(unittest.TestCase):
    def test_estimate_is_always_labelled_in_every_language(self):
        for lang, value, word, button in (("en", "About 40% full", "estimate", "Emptied"), ("pl", "40", "szacunek", "Opróżniony"),
                                          ("it", "40", "stima", "Svuotato")):
            with self.subTest(lang=lang):
                block = show(lang=lang, tank=tank())["block"]
                self.assertEqual((block["source"], block["status"]), ("estimate", "ok"))
                self.assertIn(value, block["text"])
                self.assertIn(f"({word})", block["text"])
                self.assertIn(button, block["text"])
                self.assertEqual(block["buttons"], ["dirty-emptied"])

    def test_robot_report_is_shown_without_an_estimate_or_a_button(self):
        block = show(tank=tank(source="robot", status="full", percent=None, used_ml=None, can_mark_emptied=False))["block"]
        self.assertIn("Full: empty it", block["text"])
        self.assertIn("Reported by the robot", block["text"])
        self.assertNotRegex(block["text"], r"estimate|%|\bml\b")
        self.assertEqual(block["buttons"], [])

    def test_before_the_first_emptying_there_is_no_number(self):
        block = show(tank=tank(status=None, percent=None, used_ml=None, emptied_ts=None, reason="awaiting_emptied"))["block"]
        self.assertIn("Empty the tank and press Emptied", block["text"])
        self.assertNotIn("%", block["text"])

    def test_incomplete_count_is_a_lower_bound(self):
        self.assertIn("At least 40% full", show(tank=tank(incomplete=True))["block"]["text"])

    def test_a_robot_without_such_a_tank_sees_nothing_new(self):
        for tab in (None, "settings"):
            out = show(tab=tab)
            self.assertIsNone(out["block"])
            self.assertNotRegex(out["html"], r'data-dirty|vwm-dirty|dirty-emptied|dirty_tank|Dirty-water tank(?: \(optional\)|<)|Dirty water:')

    def test_a_dirty_sensor_already_in_dock_status_is_not_repeated(self):
        robot = tank(source="robot", status="ok", percent=None, used_ml=None, can_mark_emptied=False)
        self.assertIsNone(show(tank=robot, device={"dock_dirty_water_sensor": "binary_sensor.dirty"})["block"])

    def test_values_are_escaped(self):
        evil = '"><img src=x onerror=alert(1)>'
        block = show(tank=tank(source=evil, status=evil, reason=evil))["block"]
        self.assertEqual(block["injected"], 0)

    def test_emptied_sends_one_request_and_offers_a_30_second_undo(self):
        out = node(HARNESS % r"""
 await draw();root().querySelector('[data-vwm-act="dirty-emptied"]').click();
 const second=root().querySelector('[data-vwm-act="dirty-emptied"]');second?.click();await pause(120);
 const b=root().querySelector('[data-dirty-tank]'),undo=b.querySelector('[data-vwm-act="undo"]');
 const all=root().querySelectorAll('[data-vwm-act="undo"]').length,label=undo?.textContent.trim(),text=b.textContent;
 undo?.click();await pause(80);
 return {calls,all,label,text};""", {"tank": tank()})
        self.assertEqual([c["type"].split("/")[-1] for c in out["calls"]][0], "mark_dirty_emptied")
        self.assertEqual(sum(c["type"].endswith("/mark_dirty_emptied") for c in out["calls"]), 1)
        self.assertEqual(out["all"], 1, "Undo only in the dirty-water block")
        self.assertRegex(out["label"], r"^Undo \((30|29) s\)$")
        self.assertIn("Saved; counting starts from an empty dirty-water tank.", out["text"])
        self.assertEqual(out["calls"][-1].get("token"), "tok")
        self.assertFalse(any("mark_refilled" in c["type"] for c in out["calls"]))

    def test_refusals_are_explained_in_the_cards_language(self):
        body = r"""
 await draw();root().querySelector('[data-vwm-act="dirty-emptied"]').click();await pause(120);
 return root().querySelector('[data-dirty-tank] .vwm-action-status').textContent;"""
        self.assertIn("size of the dirty-water tank is missing", node(HARNESS % body, {"tank": tank(), "fail": "dirty_capacity_unknown"}))
        text = node(HARNESS % body, {"tank": tank(), "fail": "dirty_reported_by_robot", "lang": "it"})
        self.assertNotIn("server text", text)
        self.assertNotIn("This robot", text)

    def test_settings_say_what_is_missing_and_save_the_size(self):
        out = node(HARNESS % r"""
 await draw('settings');const box=root().querySelector('[data-dirty-size]'),text=box.textContent;
 box.querySelector('#vwm-dirty-capacity').value='2500';box.querySelector('[data-setup="save-dirty-capacity"]').click();await pause(80);
 return {text,calls};""", {"setup": {"capacity_ml": None, "capacity_source": None, "model_capacity_ml": None}})
        self.assertIn("Missing: the size of this tank", out["text"])
        self.assertEqual(json.dumps(out["calls"]).count('"dirty_capacity_ml": 2500'), 1)

    def test_small_views_name_a_full_dirty_tank_only(self):
        self.assertIn("Dirty water: full", show(variant="tile", tank=tank(status="full", percent=100))["html"])
        self.assertNotIn("Dirty water:", show(variant="tile", tank=tank())["html"])


class PhoneNameTests(unittest.TestCase):
    NOTIFY = {"mobile_app_anna_secret": {}}

    def test_household_member_sees_a_count_and_never_a_phone_name(self):
        out = show(tab="settings", admin=False, notify=self.NOTIFY,
                   notifications={"events": {}, "persistent": True, "phone_count": 2})
        self.assertIn("Phones chosen by an administrator: 2", out["html"])
        self.assertNotIn("anna_secret", out["html"])

    def test_administrator_still_picks_phones(self):
        self.assertIn('data-notify-service="mobile_app_anna_secret"', show(tab="settings", notify=self.NOTIFY)["html"])


TABLES = r"""
const fs=require('fs');const src=fs.readFileSync('custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js','utf8');
const take=name=>{const at=src.indexOf('const '+name+' = {');if(at<0)throw new Error('missing '+name);const end=src.indexOf('\n};',at);return src.slice(at,end+3);};
const shape=(v,p='')=>v&&typeof v==='object'&&!Array.isArray(v)?Object.keys(v).flatMap(k=>shape(v[k],p+'.'+k)):[p+':'+typeof v];
"""


class ItalianTests(unittest.TestCase):
    def test_text_tables_have_the_same_keys_in_every_language(self):
        out = node(TABLES + r"""
const water=new Function(take('VWM_WATER_TEXT_PL')+take('VWM_WATER_TEXT_IT')+'return [VWM_WATER_TEXT_PL,VWM_WATER_TEXT_IT]')();
const setup=new Function(take('VWM_SETUP_TEXT')+'return VWM_SETUP_TEXT')();
const slots=s=>[...String(s).matchAll(/\{\w+\}/g)].map(m=>m[0]).sort().join();
console.log(JSON.stringify({pl:Object.keys(water[0]),it:Object.keys(water[1]),empty:Object.entries(water[1]).filter(([,v])=>!v).map(([k])=>k),
 slots:Object.keys(water[1]).filter(k=>slots(water[0][k])!==slots(water[1][k])),
 setup:Object.fromEntries(Object.entries(setup).map(([l,v])=>[l,shape(v)]))}));""")
        self.assertEqual(sorted(out["pl"]), sorted(out["it"]))
        self.assertGreater(len(out["it"]), 500)
        self.assertEqual(out["empty"], [])
        self.assertEqual(out["slots"], [])
        self.assertEqual(set(out["setup"]), {"en", "pl", "it"})
        self.assertEqual(sorted(out["setup"]["en"]), sorted(out["setup"]["pl"]))
        self.assertEqual(sorted(out["setup"]["en"]), sorted(out["setup"]["it"]))

    def test_every_literal_passed_to_the_text_lookup_is_translated(self):
        out = node(TABLES + r"""
const [pl,it]=new Function(take('VWM_WATER_TEXT_PL')+take('VWM_WATER_TEXT_IT')+'return [VWM_WATER_TEXT_PL,VWM_WATER_TEXT_IT]')();
const used=[...src.matchAll(/_waterText\((['"])((?:\\.|(?!\1).)+)\1\s*[,)]/g)].map(m=>new Function('return '+m[1]+m[2]+m[1])());
console.log(JSON.stringify({n:used.length,pl:used.filter(k=>!(k in pl)),it:used.filter(k=>!(k in it))}));""")
        self.assertGreater(out["n"], 200)
        self.assertEqual((out["pl"], out["it"]), ([], []))

    def test_no_text_is_chosen_between_polish_and_english_only(self):
        source = CARD.read_text(encoding="utf-8")
        # `pl ? 'polski' : 'English'`; the README anchors are the same in both.
        two = [m.group(0) for m in re.finditer(r"\bpl \? (?:'[^'\n]*'|`[^`\n]*`|\"[^\"\n]*\") : (?!it\b)(?:'[^'\n]*'|`[^`\n]*`|\"[^\"\n]*\")", source)]
        self.assertEqual([t for t in two if "move-to-the-integration" not in t], [])

    def test_italian_views_have_no_leftover_english_or_polish(self):
        english = re.compile(r"\b(the|water|tank|settings|save|with|your|from|and|when|enter|unknown|refill(?:ed)?|robot's|not)\b", re.I)
        polish = re.compile(r"[ąęłśźżćń]", re.I)
        for tab in ("water", "maintenance", "history", "settings"):
            with self.subTest(tab=tab):
                text = node(HARNESS % r"""
 await draw(P.tab);for(const x of root().querySelectorAll('style,script,option,code,pre,input,a'))x.remove();
 const walk=n=>n.nodeType===3?[n.textContent.trim()]:[...n.childNodes].flatMap(walk);
 return walk(root()).filter(Boolean);""", {"lang": "it", "tab": tab, "tank": tank(), "setup": {"capacity_ml": 2200, "capacity_source": "model", "model_capacity_ml": 2200}})
                self.assertGreater(len(text), 5)
                self.assertEqual([t for t in text if english.search(t.replace("Vacuum Water Monitor", "")) or polish.search(t)], [])

    def test_backup_list_shows_a_short_local_time(self):
        out = node(r"""
const fs=require('fs');const s=fs.readFileSync('custom_components/ha_vacuum_water_monitor/www/vwm-panel.js','utf8');
const f=new Function(s.slice(s.indexOf('const vwmBackupTime'),s.indexOf('class VwmStandalonePanel'))+'return vwmBackupTime')();
const hass=(language,time_format)=>({locale:{language,time_format},config:{time_zone:'Europe/Rome'}});
console.log(JSON.stringify([f(hass('it'),'2026-12-22T10:05:00+00:00'),f(hass('en','24'),'2026-12-22T10:05:00+00:00'),f({},'odd')]))""")
        self.assertRegex(out[0], r"^22 dic 2026,? .*11:05$")
        self.assertRegex(out[1], r"^Dec 22, 2026, 11:05$")
        self.assertEqual(out[2], "odd")

    def test_panel_texts_are_italian(self):
        source = (WWW / "vwm-panel.js").read_text(encoding="utf-8")
        table = source.split("const VWM_PANEL_TEXT_IT = {", 1)[1].split("\n};", 1)[0]
        keys = {json.loads(k) for k in re.findall(r'^  ("(?:\\.|[^"\\])*"):', table, re.M)}
        body = source.split("\n};", 1)[1]
        used = {a for a in re.findall(r"\b(?:text|t)\('([^'\n]+)',\s*'", body)}
        used |= {a for a in re.findall(r"^    \w+: \['([^'\n]+)', '", body, re.M)}
        self.assertGreater(len(used), 25)
        self.assertEqual(sorted(used - keys), [])
        self.assertNotIn("startsWith('pl') ?", body.split("};", 1)[1])


class ModelDatabaseWidthTests(unittest.TestCase):
    """The open model list must not widen the page (768 px: 807 px in Polish). Measured in
    Chromium outside the repo at 360/390/768/1280 px; here the rules that make it hold."""

    BODY = r"""
 card._settingsOpen=new Set(['model']);card._modelDbOpen=true;await draw('settings');
 const db=root().getElementById('vwm-model-db');db.open=true;db.dispatchEvent(new w.Event('toggle'));await pause(60);
 const table=root().querySelector('#vwm-model-db table');
 const chips=[...root().querySelectorAll('#vwm-model-db span')].filter(x=>x.style.display==='inline-block');
 const legend=[...root().querySelectorAll('#vwm-model-db .section-block')].pop();
 return {scroll:table.parentElement.style.overflowX,chips:chips.length,rigid:chips.filter(x=>x.style.whiteSpace==='nowrap'||x.style.flexShrink==='0').length,
  items:[...legend.querySelectorAll('div')].filter(x=>x.style.display==='flex').map(x=>[x.style.flexWrap,x.style.minWidth]),text:table.textContent};"""

    def test_labels_wrap_and_only_the_table_scrolls(self):
        for lang in ("pl", "en", "it"):
            with self.subTest(lang=lang):
                out = node(HARNESS % self.BODY, {"lang": lang})
                self.assertEqual(out["scroll"], "auto")
                self.assertGreater(out["chips"], 50)
                self.assertEqual(out["rigid"], 0)
                self.assertEqual([item[0] for item in out["items"]], ["wrap"] * 4)

    def test_sizes_use_the_languages_number_format(self):
        self.assertRegex(node(HARNESS % self.BODY, {"lang": "en"})["text"], r"\b4,000 ml")
        for lang in ("pl", "it"):
            text = node(HARNESS % self.BODY, {"lang": lang})["text"]
            self.assertNotRegex(text, r"\d,000 ml")
            # Modes and mop systems come from the catalog in English.
            self.assertNotRegex(text, r"\b(?:any mode|deep|Unknown model|rotating)\b")


class ReleaseFilesTests(unittest.TestCase):
    def test_screenshot_list_has_no_local_paths(self):
        text = (ROOT / "docs/screenshots/marketing/shots.json").read_text(encoding="utf-8")
        self.assertNotRegex(text, r"/(?:Volumes|Users|private|home|tmp)/")
        self.assertEqual(json.loads(text)["root"], "<root>")

    def test_runtime_workflow_pins_habluetooth(self):
        self.assertIn('"habluetooth<10"', (ROOT / ".github/workflows/ha-runtime.yml").read_text(encoding="utf-8"))

    def test_root_card_is_the_shipped_card(self):
        self.assertEqual((ROOT / "ha-vacuum-water-monitor.js").read_bytes(), CARD.read_bytes())


if __name__ == "__main__":
    unittest.main()
