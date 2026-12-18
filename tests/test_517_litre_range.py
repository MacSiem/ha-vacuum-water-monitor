"""5.17.0: the litre range on the card and in the notification has one decimal.

Both ends are rounded outwards to 0.1 L (lower down, upper up), so the range
never claims more precision than it has and never collapses to "3,7–3,7"; a
range without spread is one value, and zero is "0". Polish uses a comma.
"""
from __future__ import annotations

import ast
import json
import math
import os
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "custom_components" / "ha_vacuum_water_monitor"
CARD = PKG / "www" / "ha-vacuum-water-monitor.js"

CASES = [  # (lower L, upper L, pl, en)
    (3.66, 3.78, "3,6–3,8", "3.6–3.8"),
    (3.71, 3.72, "3,7–3,8", "3.7–3.8"),
    (3.7, 3.7, "3,7", "3.7"),
    (3.7, 3.8, "3,7–3,8", "3.7–3.8"),
    (0, 2.2, "0–2,2", "0–2.2"),
    (0, 0, "0", "0"),
    (0.04, 0.31, "0–0,4", "0–0.4"),
    (3.4465, 3.8155, "3,4–3,9", "3.4–3.9"),
]


def _notification_functions():
    tree = ast.parse((PKG / "notifications.py").read_text(encoding="utf-8"))
    wanted = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in {"_litres", "water_range_text"}]
    namespace: dict = {"math": math, "Any": object}
    exec(compile(ast.Module(body=wanted, type_ignores=[]), "notifications", "exec"), namespace)
    return namespace["water_range_text"]


class CardLitreRangeTests(unittest.TestCase):
    def test_range_has_one_decimal_rounded_outwards(self):
        script = r"""
const {JSDOM}=require('jsdom'),fs=require('fs');
const out={};
for(const file of [process.env.CARD_JS, process.env.WWW_JS]){
 const dom=new JSDOM('<!doctype html><body></body>',{runScripts:'dangerously'});dom.window.eval(fs.readFileSync(file,'utf8'));
 const card=dom.window.document.createElement('ha-vacuum-water-monitor');card._healthFor=()=>null;
 // The card's range: capacity 4 L, used u x (1 +- band) for the wanted ends.
 const range=(lo,hi,lang)=>{card._lang=lang;const u=4-(lo+hi)/2,band=u>0?(hi-lo)/(2*u):0;
  const data={initialized:true,remainingL:4-u,totalMl:4000,profileKey:'roller',uncertaintyPercent:band*100};
  return card._supplyPresentation({},data).waterRange(4-u,4);};
 out[file===process.env.CARD_JS?'root':'www']=JSON.parse(process.env.CASES).map(([lo,hi])=>[range(lo,hi,'pl'),range(lo,hi,'en')]);
}
console.log(JSON.stringify(out));
"""
        env = {**os.environ, "CARD_JS": str(ROOT / "ha-vacuum-water-monitor.js"), "WWW_JS": str(CARD),
               "CASES": json.dumps([[lo, hi] for lo, hi, _, _ in CASES])}
        out = json.loads(subprocess.run(["node", "-e", script], cwd=ROOT, env=env, capture_output=True, text=True,
                                        timeout=30, check=True).stdout.strip().splitlines()[-1])
        self.assertEqual(out["root"], out["www"])
        for (lo, hi, pl, en), (got_pl, got_en) in zip(CASES, out["root"]):
            with self.subTest(lower=lo, upper=hi):
                self.assertEqual(got_pl, pl)
                self.assertEqual(got_en, en)


class CardNumberFormatTests(unittest.TestCase):
    """Litres follow Home Assistant's profile "Number format", not only the language."""

    def test_number_format_wins_over_language(self):
        script = r"""
const {JSDOM}=require('jsdom'),fs=require('fs'),assert=require('assert/strict');
for(const file of [process.env.CARD_JS, process.env.WWW_JS]){
 const dom=new JSDOM('<!doctype html>',{url:'http://localhost/',runScripts:'outside-only'});
 dom.window.matchMedia=()=>({matches:false,addEventListener(){},removeEventListener(){}});
 dom.window.eval(fs.readFileSync(file,'utf8'));
 const card=dom.window.document.createElement('ha-vacuum-water-monitor');card._config={};card._healthFor=()=>null;
 const device={vacuum_entity:'vacuum.demo',profile_key:'tapo_rv50_pro_omni'};
 for(const [language,format,range,used] of [
   ['pl','comma_decimal','3.6–3.8','0.3 L'],['en','decimal_comma','3,6–3,8','0,3 L'],
   ['pl','language','3,6–3,8','0,3 L'],['en',undefined,'3.6–3.8','0.3 L'],['en','space_comma','3,6–3,8','0,3 L']]){
  card._lang=language;card._hass={language,locale:{language,...(format?{number_format:format}:{})},states:{}};
  const data={initialized:true,remainingL:3.72,totalMl:4000,usedMl:280,percentRemaining:93,profileKey:'roller',uncertaintyPercent:21.43};
  assert.equal(card._supplyPresentation({},data).waterRange(3.72,4),range,`${file} ${language}/${format}: range`);
  const view=dom.window.document.createElement('div');view.innerHTML=card._buildWaterTab(device,{...data,uncertaintyPercent:null});
  assert.ok(view.textContent.includes(used),`${file} ${language}/${format}: used ${used}`);
 }
}
"""
        env = {**os.environ, "CARD_JS": str(ROOT / "ha-vacuum-water-monitor.js"), "WWW_JS": str(CARD)}
        result = subprocess.run(["node", "-e", script], cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])


class CardSharedSeparatorTests(unittest.TestCase):
    """pl + comma_decimal: litres, percentages and m² on one card use the same dot."""

    def test_every_number_on_the_card_uses_the_number_format(self):
        script = r"""
const {JSDOM}=require('jsdom'),fs=require('fs'),assert=require('assert/strict');
for(const file of [process.env.CARD_JS, process.env.WWW_JS]){
 const dom=new JSDOM('<!doctype html>',{url:'http://localhost/',runScripts:'outside-only'});
 dom.window.matchMedia=()=>({matches:false,addEventListener(){},removeEventListener(){}});
 dom.window.eval(fs.readFileSync(file,'utf8'));
 const card=dom.window.document.createElement('ha-vacuum-water-monitor');card._config={};card._healthFor=()=>null;
 for(const [format,sep] of [['comma_decimal','.'],['language',','],['decimal_comma',',']]){
  card._lang='pl';card._hass={language:'pl',locale:{language:'pl',number_format:format},states:{}};
  const f=card._formatUi();
  assert.equal(f.number(93.5,{maximumFractionDigits:1}),`93${sep}5`,`${file} ${format}: percentage`);
  assert.equal(f.number(12.25,{minimumFractionDigits:2,maximumFractionDigits:2}),`12${sep}25`,`${file} ${format}: m²`);
  const data={initialized:true,remainingL:3.72,totalMl:4000,usedMl:280,percentRemaining:93,profileKey:'roller',uncertaintyPercent:21.43};
  assert.equal(card._supplyPresentation({},data).waterRange(3.72,4),`3${sep}6–3${sep}8`,`${file} ${format}: litres`);
 }
 // The English Diagnostics view keeps the English format.
 card._hass={language:'pl',locale:{language:'pl',number_format:'decimal_comma'},states:{}};
 assert.equal(card._inEnglish(()=>card._formatUi().number(93.5,{maximumFractionDigits:1})),'93.5');
}
"""
        env = {**os.environ, "CARD_JS": str(ROOT / "ha-vacuum-water-monitor.js"), "WWW_JS": str(CARD)}
        result = subprocess.run(["node", "-e", script], cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])


class NotificationLitreRangeTests(unittest.TestCase):
    def test_notification_matches_the_card(self):
        water_range_text = _notification_functions()
        total = 4000
        for lo, hi, pl, en in CASES:
            estimate = {"total_ml": total, "remaining_ml": hi * 1000, "remaining_percent": hi * 100 / 4,
                        "remaining_percent_low": lo * 100 / 4}
            with self.subTest(lower=lo, upper=hi):
                self.assertEqual(water_range_text(estimate, "pl"), f"{pl} L ({round(hi * 25)}%)")
                self.assertEqual(water_range_text(estimate, "en"), f"{en} L ({round(hi * 25)}%)")


if __name__ == "__main__":
    unittest.main()
