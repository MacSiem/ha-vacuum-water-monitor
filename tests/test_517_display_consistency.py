"""5.17.0 P-HOME: the tank size has one decimal on every card size ("/ 4,0 L"),
and alert and Diagnostics times omit the year in the current year, like History."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "custom_components" / "ha_vacuum_water_monitor" / "www" / "ha-vacuum-water-monitor.js"

SCRIPT = r"""
const {JSDOM}=require('jsdom'),fs=require('fs'),assert=require('assert/strict');
for(const file of [process.env.CARD_JS, process.env.WWW_JS]){
 const dom=new JSDOM('<!doctype html>',{url:'http://localhost/',runScripts:'outside-only'});
 dom.window.matchMedia=()=>({matches:false,addEventListener(){},removeEventListener(){}});
 dom.window.eval(fs.readFileSync(file,'utf8'));
 const card=dom.window.document.createElement('ha-vacuum-water-monitor');card._healthFor=()=>null;
 const device={vacuum_entity:'vacuum.demo'};
 const year=new Date().getUTCFullYear();
 const thisYear=Date.UTC(year,0,2,11,5),lastYear=Date.UTC(year-1,5,18,11,5);
 const html=markup=>{const d=dom.window.document.createElement('div');d.innerHTML=markup;return d;};
 for(const [lang,format,cap,month,oldMonth] of [['pl','language','4,0','sty','cze'],['en','language','4.0','Jan','Jun'],['pl','comma_decimal','4.0','sty','cze']]){
  card._lang=lang;card._hass={language:lang,locale:{language:lang,number_format:format,time_zone:'server'},config:{time_zone:'UTC'},states:{}};
  const data={initialized:true,remainingL:3.7,totalMl:4000,usedMl:300,percentRemaining:92.5,profileKey:'roller'};
  // 1) The tank size has one decimal on the compact card and in the full card.
  card._config={compact:true};card._compactExpanded=false;
  const unit=html(card._buildWaterTab(device,data)).querySelector('.vwm-main-unit');
  assert.ok(unit,`${file} ${lang}: compact unit`);
  assert.equal(unit.textContent.replace(/\s+/g,' ').trim(),`/ ${cap} L`,`${file} ${lang}/${format}: compact capacity`);
  card._config={};
  assert.match(html(card._buildWaterTab(device,data)).textContent,new RegExp('/ '+cap.replace('.','\\.')+' L'),`${file} ${lang}/${format}: full capacity`);
  // 2) Alert and Diagnostics times: no year in the current year, the year otherwise.
  for(const [ts,withYear,mon] of [[thisYear,false,month],[lastYear,true,oldMonth]]){
   card._serverState={settings:{},tank_states:{'vacuum.demo':{water_anchor_source:'user_empty',last_empty_anchor_ts:ts}}};
   const alert=html(card._buildWaterAlert(device,{...data,waterEmpty:true})).querySelector('[data-alert-reason="empty"] time');
   const refills=card._diagnosticRows({...data,refillHistory:[{ts,source:'card'}]}).find(r=>r[0]==='Recent refills')[1];
   for(const [where,text] of [['alert',alert&&alert.textContent],['recent refills',refills]]){
    assert.ok(text&&text.includes(mon),`${file} ${lang} ${where}: ${text}`);
    assert.equal(/\b\d{4}\b/.test(text),withYear,`${file} ${lang} ${where} year ${withYear}: ${text}`);
   }
  }
 }
}
"""


class DisplayConsistencyTests(unittest.TestCase):
    def test_capacity_and_dates(self):
        env = {**os.environ, "CARD_JS": str(ROOT / "ha-vacuum-water-monitor.js"), "WWW_JS": str(CARD), "TZ": "UTC"}
        result = subprocess.run(["node", "-e", SCRIPT], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
