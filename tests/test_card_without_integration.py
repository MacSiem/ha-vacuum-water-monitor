"""5.14.3: the card on its own (Dashboard download without the integration) is quiet.

Before, every Home Assistant state update sent two failing WebSocket requests
and redrew an error. Now the card says once, neutrally, that its data comes from
the integration, sends nothing, and loads normally once the integration is there.
"""
from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
# The note stays closed per minor version of the card ("5.15" for 5.15.0-beta.6).
MINOR = ".".join(re.search(r'VERSION = "(\d+)\.(\d+)', (ROOT / "custom_components/ha_vacuum_water_monitor/const.py").read_text()).groups())


class CardWithoutIntegrationTests(unittest.TestCase):
    def test_card_without_integration_sends_nothing_and_recovers_when_it_appears(self):
        script = r"""
const {JSDOM}=require('jsdom'),fs=require('fs'),assert=require('assert/strict');
const delay=ms=>new Promise(r=>setTimeout(r,ms));
(async()=>{
 const dom=new JSDOM('<!doctype html><body></body>',{runScripts:'dangerously',url:'http://localhost/lovelace/home'}),w=dom.window;
 w.eval(fs.readFileSync('custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js','utf8'));
 const calls=[],a='vacuum.a',yes={visible:true,read:true,execute:true};
 const base={language:'en',user:{id:'u',is_admin:true},states:{[a]:{entity_id:a,state:'docked',attributes:{friendly_name:'Alpha'}}},
  connection:{subscribeMessage:async()=>()=>{}},config:{components:['lovelace','vacuum']},callService:async()=>{},
  callWS:async m=>{calls.push(m.type);if(m.type==='persistent_notification/get')return [];
   if(!base.config.components.includes('ha_vacuum_water_monitor'))throw Object.assign(new Error('Unknown command.'),{code:'unknown_command'});
   if(m.type.endsWith('/get_state'))return {settings:{sharing_intro_choice:'not_now'},tank_states:{}};
   if(m.type.endsWith('/list_vacuums'))return {vacuums:[{entity_id:a,name:'Alpha',identity_group:a,tracked_capacity_ml:4000}],balance_links:{}};
   if(m.type.endsWith('/get_feature_access'))return {capabilities:{water:yes,settings:yes,measurements:yes},resources:{[a]:{water:yes,settings:yes}}};
   if(m.type.endsWith('/health'))return {robots:[]};if(m.type.endsWith('/set_settings'))return {settings:{}};return {};}};
 const card=w.document.createElement('ha-vacuum-water-monitor');card.setConfig({});w.document.body.append(card);
 for(let i=0;i<5;i++){card.hass={...base,states:{...base.states}};await delay(5);}
 await delay(30);
 assert.deepEqual(calls.filter(t=>t.startsWith('ha_vacuum_water_monitor/')),[],'no integration request without the integration');
 const text=card.shadowRoot.textContent;
 assert.match(text,/comes from the Vacuum Water Monitor integration/);
 assert.doesNotMatch(text,/Could not load data|Loading data/);
 assert.equal(card.shadowRoot.querySelectorAll('[role=alert]').length,0,'no error alert');
 base.config={components:['lovelace','vacuum','ha_vacuum_water_monitor']};
 card.hass={...base};await delay(60);
 assert(calls.includes('ha_vacuum_water_monitor/get_state'),'loads once the integration is there');
 assert.doesNotMatch(card.shadowRoot.textContent,/comes from the Vacuum Water Monitor integration/);
 const pl=w.document.createElement('ha-vacuum-water-monitor');pl.setConfig({});w.document.body.append(pl);
 pl.hass={...base,language:'pl',config:{components:[]}};await delay(20);
 assert.match(pl.shadowRoot.textContent,/pochodzą z integracji Vacuum Water Monitor/);
 dom.window.close();
})().catch(e=>{console.error(e);process.exit(1)});
"""
        result = subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_admin_note_about_the_integration_only_where_it_belongs(self):
        script = r"""
const {JSDOM}=require('jsdom'),fs=require('fs'),assert=require('assert/strict');
const delay=ms=>new Promise(r=>setTimeout(r,ms));
(async()=>{
 const dom=new JSDOM('<!doctype html><body></body>',{runScripts:'dangerously',url:'http://localhost/lovelace/home'}),w=dom.window;
 w.eval(fs.readFileSync('custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js','utf8'));
 const calls=[],a='vacuum.a';
 const hass=(admin,components=['lovelace'],language='en')=>({language,user:{id:admin?'admin':'member',is_admin:admin},
  states:{[a]:{entity_id:a,state:'docked',attributes:{friendly_name:'Alpha',battery_level:87}}},
  connection:{subscribeMessage:async()=>()=>{}},config:{components},callService:async()=>{},callWS:async m=>{calls.push(m.type);if(m.type==='persistent_notification/get')return [];throw Object.assign(new Error('x'),{code:'unknown_command'});}});
 const make=async(config,h)=>{const c=w.document.createElement('ha-vacuum-water-monitor');c.setConfig(config);w.document.body.append(c);c.hass=h;await delay(20);return c;};
 const note=c=>c.shadowRoot.querySelector('[data-vwm-integration-info]');
 // Full card, admin, no integration: the note with concrete features and the README link.
 let c=await make({},hass(true));
 assert(note(c),'admin sees the note');
 assert.match(note(c).textContent,/Only the integration provides/);
 assert.match(note(c).textContent,/Further development and support continue in the integration/);
 assert.match(note(c).querySelector('a').href,/#move-to-the-integration$/);
 assert.equal(note(c).getAttribute('role'),'note');
 assert.doesNotMatch(note(c).getAttribute('style'),/red|#ef4444|#dc2626/i,'neutral colours');
 assert.equal(c.shadowRoot.querySelectorAll('[data-vwm-card-only-robot]').length,1,'robots read from Home Assistant');
 assert.match(c.shadowRoot.textContent,/Alpha/);assert.match(c.shadowRoot.textContent,/87%/);
 // Closed: stays closed for this minor version, also in a new card.
 note(c).querySelector('[data-vwm-integration-info-close]').click();await delay(5);
 assert.equal(note(c),null);
 assert.equal(w.localStorage.getItem('ha-vacuum-water-monitor-integration-info-closed'),'__MINOR__');
 let c2=await make({},hass(true));assert.equal(note(c2),null,'closed for this minor version');
 // A note closed in an earlier minor version comes back.
 w.localStorage.setItem('ha-vacuum-water-monitor-integration-info-closed','5.13');
 let c3=await make({},hass(true));assert(note(c3),'back after a minor update');
 // Polish link and wording.
 let p=await make({},hass(true,['lovelace'],'pl'));
 assert.match(note(p).querySelector('a').href,/#przej%C5%9Bcie-na-integracj%C4%99$/);assert.match(note(p).textContent,/Tylko integracja daje/);
 // Never for household members, never in small sizes, never with the integration.
 assert.equal(note(await make({},hass(false))),null,'household member');
 for(const variant of ['compact','tile'])assert.equal(note(await make({variant},hass(true))),null,variant);
 calls.length=0;
 const withIntegration=await make({},hass(true,['lovelace','ha_vacuum_water_monitor']));
 assert.equal(note(withIntegration),null,'integration present');
 assert(calls.length>0,'with the integration the card asks it for data');
 dom.window.close();
})().catch(e=>{console.error(e);process.exit(1)});
""".replace("__MINOR__", MINOR)
        result = subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])

    def run_notice(self, flag, admin, components, opens=2):
        script = r"""
const {JSDOM}=require('jsdom'),fs=require('fs'),assert=require('assert/strict');
const delay=ms=>new Promise(r=>setTimeout(r,ms));
(async()=>{
 const [flag,admin,components,opens]=JSON.parse(process.argv[1]);
 let source=fs.readFileSync('custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js','utf8');
 assert(source.includes('const INTEGRATION_AVAILABLE = true;'));
 if(!flag)source=source.replace('const INTEGRATION_AVAILABLE = true;','const INTEGRATION_AVAILABLE = false;');
 const notifications=[],services=[],ws=[];
 for(let open=0;open<opens;open++){
  // Each open is a new page load; localStorage and Home Assistant's notifications persist.
  const dom=new JSDOM('<!doctype html><body></body>',{runScripts:'dangerously',url:'http://localhost/lovelace/home'}),w=dom.window;
  if(open>0&&process.env.CLEAR_STORAGE!=='0')w.localStorage.clear();
  w.eval(source);
  const hass={language:'en',user:{id:'u',is_admin:admin},states:{},connection:{subscribeMessage:async()=>()=>{}},config:{components},
   callService:async(domain,service,data)=>{services.push([domain,service,data]);if(domain==='persistent_notification'&&service==='create')notifications.push(data);},
   callWS:async m=>{ws.push(m.type);if(m.type==='persistent_notification/get')return notifications.map(n=>({notification_id:n.notification_id}));throw Object.assign(new Error('x'),{code:'unknown_command'});}};
  for(let i=0;i<2;i++){const c=w.document.createElement('ha-vacuum-water-monitor');c.setConfig({});w.document.body.append(c);c.hass=hass;}
  await delay(40);
  const shown=[...w.document.querySelectorAll('ha-vacuum-water-monitor')].some(c=>c.shadowRoot.querySelector('[data-vwm-integration-info]'));
  console.log(JSON.stringify({open,shown}));
  dom.window.close();
 }
 console.log(JSON.stringify({notifications,services:services.length,ws:ws.filter(t=>t.startsWith('persistent_notification')).length}));
})().catch(e=>{console.error(e);process.exit(1)});
"""
        import json
        result = subprocess.run(["node", "-e", script, json.dumps([flag, admin, components, opens])], cwd=ROOT,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        lines = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
        return [line["shown"] for line in lines if "shown" in line], lines[-1]

    def test_flag_on_admin_without_integration_one_note_and_exactly_one_notification(self):
        shown, summary = self.run_notice(True, True, ["lovelace"])
        self.assertEqual(shown, [True, True])
        self.assertEqual(len(summary["notifications"]), 1, "a second open (even with fresh storage) adds none")
        note = summary["notifications"][0]
        self.assertEqual(note["notification_id"], "ha_vacuum_water_monitor_integration_available")
        self.assertIn("#move-to-the-integration", note["message"])
        self.assertIn("available in HACS", note["message"])

    def test_flag_off_shows_nothing_and_notifies_nobody(self):
        shown, summary = self.run_notice(False, True, ["lovelace"])
        self.assertEqual(shown, [False, False])
        self.assertEqual((summary["services"], summary["ws"]), (0, 0))

    def test_with_the_integration_nothing(self):
        shown, summary = self.run_notice(True, True, ["lovelace", "ha_vacuum_water_monitor"])
        self.assertEqual(shown, [False, False])
        self.assertEqual((summary["services"], summary["ws"]), (0, 0))

    def test_household_member_nothing_and_no_service_calls(self):
        shown, summary = self.run_notice(True, False, ["lovelace"])
        self.assertEqual(shown, [False, False])
        self.assertEqual((summary["services"], summary["ws"]), (0, 0))

    def test_panel_loads_the_card_from_the_url_the_integration_passes(self):
        source = (ROOT / "custom_components/ha_vacuum_water_monitor/www/vwm-panel.js").read_text(encoding="utf-8")
        self.assertNotIn("import './ha-vacuum-water-monitor.js';", source)
        for path in ("/ha_vacuum_water_monitor/ha-vacuum-water-monitor.js",
                     "/hacsfiles/ha-vacuum-water-monitor/ha-vacuum-water-monitor.js",
                     "/local/community/ha-vacuum-water-monitor/ha-vacuum-water-monitor.js"):
            self.assertIn(f"'{path}'", source)
        self.assertIn("this._panelConfig?.card_url", source)

    def test_no_migration_repair_or_notice(self):
        import json
        for language in ("en", "pl"):
            data = json.loads((ROOT / f"custom_components/ha_vacuum_water_monitor/translations/{language}.json").read_text(encoding="utf-8"))
            self.assertFalse([key for key in data.get("issues", {}) if "resource" in key or "migrat" in key])
        card = (ROOT / "custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js").read_text(encoding="utf-8")
        for phrase in ("hacsfiles", "/local/community"):
            self.assertNotIn(phrase, card, phrase)


if __name__ == "__main__":
    unittest.main()
