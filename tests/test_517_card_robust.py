"""5.17.0 (scenario matrix D1, D3, D4, D5): the card survives wrong stored values and never shows nonsense."""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]

SCRIPT = r"""
const {JSDOM}=require('jsdom'),fs=require('fs'),assert=require('assert/strict');
(async()=>{for(const lang of ['en','pl']){
 const dom=new JSDOM('<!doctype html><body></body>',{runScripts:'dangerously',url:'http://localhost/'}),w=dom.window;
 w.eval(fs.readFileSync('custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js','utf8'));
 const id='vacuum.rb',now=Date.now(),DAY=86400000;
 const sessions=[
  {ts:now+80*365*DAY,area:8,water:30,duration:10,type:'manual'},
  {ts:now+3*60000,area:'1e30',water:1e30,duration:-3,type:'manual'},
  {ts:now-3*DAY,area:12,water:1e30,duration:1e9,type:'manual'},
  {ts:now-2*DAY,area:9e29,water:50,duration:20,type:'manual'},
  {ts:now-DAY/2,area:10,water:40,duration:15,type:'manual'}];
 const settings={sharing_intro_choice:'not_now',sessions:{[id]:sessions},
  maintenance_items:[{name:'Filter',intervalDays:103650+19000,lastDone:now-DAY,icon:'x'},{name:'Brush',intervalDays:30,lastDone:now+5*DAY,icon:'x'}]};
 const tanks={[id]:{initialized:true,used_ml:1000,calibration_history:[null,5,'x',{ts:'bad',accepted:true,error_percent:'q'},{ts:now,accepted:true,error_percent:-5,predicted_ml:3000,target_ml:3500}],
  refill_history:[null,7,{ts:now-DAY,source:'lid'}]}};
 const yes={visible:true,read:true,execute:true};
 const hass={language:lang,locale:{language:lang},user:{id:'u',is_admin:true},states:{[id]:{entity_id:id,state:'docked',attributes:{friendly_name:'Robot'}}},
 connection:{subscribeMessage:async()=>()=>{}},callWS:async m=>{if(m.type.endsWith('/get_state'))return {settings,tank_states:tanks};
 if(m.type.endsWith('/list_vacuums'))return {vacuums:[{entity_id:id,name:'Robot with a long name',identity_group:id}],balance_links:{}};
 if(m.type.endsWith('/get_feature_access'))return {capabilities:{water:yes,settings:yes,measurements:yes},resources:{[id]:{water:yes,settings:yes,measurements:yes}}};
 if(m.type.endsWith('/health'))return {robots:[]};return {}}};
 const c=w.document.createElement('ha-vacuum-water-monitor');c.setConfig({vacuum_entity:id,water_total_ml:4000,show_support:false});
 c._refreshHealth=()=>null;c.hass=hass;w.document.body.append(c);await c._ensureServerState(true);await new Promise(r=>setTimeout(r,20));
 const text=()=>c.shadowRoot.textContent.replace(/\s+/g,' ');
 for(const tab of ['water','history','maintenance','settings']){
  c._activeTab=tab;c._lastHtml='';c._render();
  const t=text();
  assert(c.shadowRoot.querySelectorAll('.tab-btn').length>=3,'tabs stay: '+tab);
  assert(!/Could not display|Nie udało się wyświetlić/.test(t),'card renders: '+tab);
  assert(!/-\d+\s*(d ago|dni temu|min)/.test(t),'no negative age or duration: '+tab+' '+t.match(/-\d+\s*\S+/));
  assert(!/\d{1,3}(,\d{3}){5,}|\d{12,}/.test(t),'no absurd numbers: '+tab);
 }
 c._activeTab='maintenance';c._lastHtml='';c._render();
 const rows=[...c.shadowRoot.querySelectorAll('.custom-maint-row .con-val')].map(e=>e.textContent);
 assert(rows.length===2&&rows.every(r=>!/\d{6}/.test(r)),'maintenance: '+rows);
 assert(c.shadowRoot.querySelector('.dtab,.tab-btn'));
 c.remove();dom.window.close();
}})().catch(e=>{console.error(e);process.exit(1)});
"""

OFFLINE = r"""
const {JSDOM}=require('jsdom'),fs=require('fs'),assert=require('assert/strict');
(async()=>{for(const lang of ['en','pl']) for(const variant of [null,'tile','compact']){
 const dom=new JSDOM('<!doctype html><body></body>',{runScripts:'dangerously',url:'http://localhost/'}),w=dom.window;
 w.eval(fs.readFileSync('custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js','utf8'));
 const id='vacuum.rb',tanks={[id]:{initialized:true,used_ml:300}},yes={visible:true,read:true,execute:true};
 const hass=(state)=>({language:lang,locale:{language:lang},user:{id:'u',is_admin:true},states:{[id]:{entity_id:id,state,attributes:{friendly_name:'Robot'}}},
 connection:{subscribeMessage:async()=>()=>{}},callWS:async m=>{if(m.type.endsWith('/get_state'))return {settings:{sharing_intro_choice:'not_now'},tank_states:tanks};
 if(m.type.endsWith('/list_vacuums'))return {vacuums:[{entity_id:id,name:'Robot',identity_group:id}],balance_links:{}};
 if(m.type.endsWith('/get_feature_access'))return {capabilities:{water:yes,settings:yes,measurements:yes},resources:{[id]:{water:yes,settings:yes,measurements:yes}}};
 if(m.type.endsWith('/health'))return {robots:[]};return {}}});
 const c=w.document.createElement('ha-vacuum-water-monitor');c.setConfig({vacuum_entity:id,water_total_ml:4000,show_support:false,...(variant?{variant}:{})});
 c._refreshHealth=()=>null;c.hass=hass('docked');w.document.body.append(c);await c._ensureServerState(true);await new Promise(r=>setTimeout(r,20));c._render();
 const text=()=>c.shadowRoot.textContent.replace(/\s+/g,' ');
 assert(!/Robot unavailable|Robot niedostępny/.test(text()),'docked robot is not flagged');
 c.hass=hass('unavailable');c._lastHtml='';c._render();
 assert(/Robot unavailable|Robot niedostępny/.test(text()),lang+' '+variant+' offline robot is named: '+text().slice(0,300));
 if(!variant){assert(!/Idle|Bezczynny/.test(text()),'no Idle chip for an offline robot');assert(c.shadowRoot.querySelector('.robot-unavailable-note'));}
 c.remove();dom.window.close();
}})().catch(e=>{console.error(e);process.exit(1)});
"""


class CardRobustTests(unittest.TestCase):
    def test_wrong_stored_values_do_not_break_or_distort_the_card(self):
        result = subprocess.run(["node", "-e", SCRIPT], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_unavailable_robot_is_named_not_idle(self):
        result = subprocess.run(["node", "-e", OFFLINE], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_tile_has_a_short_unknown_text_and_a_title(self):
        js = (ROOT / "ha-vacuum-water-monitor.js").read_text()
        self.assertIn("'Nieznany' : this._lang === 'it' ? 'Sconosciuto' : 'Unknown'", js)
        self.assertIn('class="vwm-tile-copy" title=', js)
        self.assertIn('data-didx="${i}" title=', js)


if __name__ == "__main__":
    unittest.main()
