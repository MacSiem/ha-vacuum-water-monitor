"""Opening a dashboard reads the integration; the card YAML never writes settings (5.16.0)."""
from pathlib import Path
import os
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


class AuthoredHelperFirstLoadTests(unittest.TestCase):
    def test_yaml_device_fields_only_filter_the_view(self):
        script = r"""
const {JSDOM}=require('jsdom'),fs=require('fs'),assert=require('assert/strict');
(async()=>{
 const dom=new JSDOM('<html></html>',{runScripts:'dangerously',url:'http://localhost/'}),w=dom.window;w.eval(fs.readFileSync(process.env.CARD_JS,'utf8'));
 const id='vacuum.qa',yes={visible:true,read:true,execute:true};let saves=0,reads=0;
 const settings={configured_devices:[]};
 const h={language:'en',user:{id:'admin',is_admin:true,is_active:true},states:{[id]:{entity_id:id,state:'docked',attributes:{}},
  'input_number.used':{entity_id:'input_number.used',state:'500',attributes:{unit_of_measurement:'mL'}}},
  connection:{subscribeMessage:async()=>()=>{}},callWS:async m=>{
  if(m.type.endsWith('/get_state')){reads++;return {settings,tank_states:{[id]:{initialized:true,used_ml:100,last_reset_ts:1}}};}
  if(m.type.endsWith('/list_vacuums'))return {vacuums:[{entity_id:id,name:'QA',identity_group:id,tracked_capacity_ml:4000}],balance_links:{}};
  if(m.type.endsWith('/get_feature_access'))return {capabilities:{water:yes,settings:yes,measurements:yes},resources:{[id]:{water:yes,settings:yes,measurements:yes}}};
  if(m.type.endsWith('/set_settings')){saves++;return {settings,bindings_refreshed:true};}
  if(m.type.endsWith('/health'))return {robots:[]};throw Error(m.type);
 }};
 const device={vacuum_entity:id,water_total_ml:4000,water_used_input:'input_number.used'};
 const config=process.env.SCENARIO==='flat'?{...device,show_support:false}:{devices:[device],show_support:false};
 const c=w.document.createElement('ha-vacuum-water-monitor');
 c.setConfig(process.env.SCENARIO==='connected'?{devices:[{vacuum_entity:id}],show_support:false}:config);c.hass=h;w.document.body.append(c);
 await new Promise(r=>setTimeout(r,200));
 if(process.env.SCENARIO==='connected'){c.setConfig(config);await new Promise(r=>setTimeout(r,200));}
 assert.equal(saves,0,'opening or editing the card YAML never writes settings');
 assert(reads>=1);assert.equal(c._serverState.tank_states[id].used_ml,100);
 assert.match(c.shadowRoot.textContent,/QA/);
 dom.window.close();
})().catch(e=>{console.error(e.stack);process.exit(1)});
"""
        for card in ("ha-vacuum-water-monitor.js",
                     "custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js"):
            for scenario in ("first", "connected", "flat"):
                with self.subTest(card=card, scenario=scenario):
                    env = {**os.environ, "CARD_JS": str(ROOT / card), "SCENARIO": scenario}
                    result = subprocess.run(["node", "-e", script], cwd=ROOT, env=env,
                                            capture_output=True, text=True, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
