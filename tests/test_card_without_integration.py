"""5.14.3: the card on its own (Dashboard download without the integration) is quiet.

Before, every Home Assistant state update sent two failing WebSocket requests
and redrew an error. Now the card says once, neutrally, that its data comes from
the integration, sends nothing, and loads normally once the integration is there.
"""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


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
  connection:{subscribeMessage:async()=>()=>{}},config:{components:['lovelace','vacuum']},
  callWS:async m=>{calls.push(m.type);
   if(!base.config.components.includes('ha_vacuum_water_monitor'))throw Object.assign(new Error('Unknown command.'),{code:'unknown_command'});
   if(m.type.endsWith('/get_state'))return {settings:{sharing_intro_choice:'not_now'},tank_states:{}};
   if(m.type.endsWith('/list_vacuums'))return {vacuums:[{entity_id:a,name:'Alpha',identity_group:a,tracked_capacity_ml:4000}],balance_links:{}};
   if(m.type.endsWith('/get_feature_access'))return {capabilities:{water:yes,settings:yes,measurements:yes},resources:{[a]:{water:yes,settings:yes}}};
   if(m.type.endsWith('/health'))return {robots:[]};if(m.type.endsWith('/set_settings'))return {settings:{}};return {};}};
 const card=w.document.createElement('ha-vacuum-water-monitor');card.setConfig({});w.document.body.append(card);
 for(let i=0;i<5;i++){card.hass={...base,states:{...base.states}};await delay(5);}
 await delay(30);
 assert.deepEqual(calls,[],'no request without the integration');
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
