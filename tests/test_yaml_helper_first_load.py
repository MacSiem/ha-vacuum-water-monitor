"""Opening a dashboard never overwrites settings; a robot without saved settings imports the YAML once (5.16.0)."""
from pathlib import Path
import os
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


class AuthoredHelperFirstLoadTests(unittest.TestCase):
    def test_yaml_hooks_import_once_and_never_overwrite(self):
        script = r"""
const {JSDOM}=require('jsdom'),fs=require('fs'),assert=require('assert/strict');
(async()=>{
 const dom=new JSDOM('<html></html>',{runScripts:'dangerously',url:'http://localhost/'}),w=dom.window;w.eval(fs.readFileSync(process.env.CARD_JS,'utf8'));
 const id='vacuum.qa',yes={visible:true,read:true,execute:true};let saves=0,reads=0;
 const settings={configured_devices:process.env.SCENARIO==='saved'?[{vacuum_entity:id,water_used_input:'input_number.other'}]:[]};const sent=[];
 const h={language:'en',user:{id:'admin',is_admin:true,is_active:true},states:{[id]:{entity_id:id,state:'docked',attributes:{}},
  'input_number.used':{entity_id:'input_number.used',state:'500',attributes:{unit_of_measurement:'mL'}}},
  connection:{subscribeMessage:async()=>()=>{}},callWS:async m=>{
  if(m.type.endsWith('/get_state')){reads++;return {settings,tank_states:{[id]:{initialized:true,used_ml:100,last_reset_ts:1}}};}
  if(m.type.endsWith('/list_vacuums'))return {vacuums:[{entity_id:id,name:'QA',identity_group:id,tracked_capacity_ml:4000}],balance_links:{}};
  if(m.type.endsWith('/get_feature_access'))return {capabilities:{water:yes,settings:yes,measurements:yes},resources:{[id]:{water:yes,settings:yes,measurements:yes}}};
  if(m.type.endsWith('/set_settings')){saves++;sent.push(structuredClone(m));for(const item of m.patch.configured_devices||[])if(!settings.configured_devices.some(d=>d.vacuum_entity===item.vacuum_entity))settings.configured_devices.push({...item,config_provenance:{...item.config_provenance,yaml_imported:true}});return {settings:structuredClone(settings),bindings_refreshed:true};}
  if(m.type.endsWith('/health'))return {robots:[]};throw Error(m.type);
 }};
 const device={vacuum_entity:id,water_total_ml:4000,water_used_input:'input_number.used'};
 const config=process.env.SCENARIO==='flat'?{...device,show_support:false}:{devices:[device],show_support:false};
 const c=w.document.createElement('ha-vacuum-water-monitor');
 c.setConfig(process.env.SCENARIO==='connected'?{devices:[{vacuum_entity:id}],show_support:false}:config);c.hass=h;w.document.body.append(c);
 await new Promise(r=>setTimeout(r,200));
 if(process.env.SCENARIO==='connected'){c.setConfig(config);await new Promise(r=>setTimeout(r,200));}
 if(process.env.SCENARIO==='saved'){assert.equal(saves,0,'saved settings are never overwritten');assert.equal(settings.configured_devices[0].water_used_input,'input_number.other');}
 else{
  assert.equal(saves,1,'a robot without saved settings imports the card YAML once');
  assert.equal(sent[0].import_missing,true);assert.equal(sent[0].partial,true);assert.deepEqual(Object.keys(sent[0].patch),['configured_devices']);
  assert.equal(settings.configured_devices[0].water_used_input,'input_number.used');
  c._serverReady=false;await c._ensureServerState(true);await new Promise(r=>setTimeout(r,50));
  const again=w.document.createElement('ha-vacuum-water-monitor');again.setConfig({...device,water_used_input:'input_number.second'});again.hass=h;w.document.body.append(again);
  await new Promise(r=>setTimeout(r,200));
  assert.equal(saves,1,'reopening or a second card never writes again');assert.equal(settings.configured_devices[0].water_used_input,'input_number.used');
 }
 assert(reads>=1);assert.equal(c._serverState.tank_states[id].used_ml,100);
 assert.match(c.shadowRoot.textContent,/QA/);
 dom.window.close();
})().catch(e=>{console.error(e.stack);process.exit(1)});
"""
        for card in ("ha-vacuum-water-monitor.js",
                     "custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js"):
            for scenario in ("first", "connected", "flat", "saved"):
                with self.subTest(card=card, scenario=scenario):
                    env = {**os.environ, "CARD_JS": str(ROOT / card), "SCENARIO": scenario}
                    result = subprocess.run(["node", "-e", script], cwd=ROOT, env=env,
                                            capture_output=True, text=True, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
