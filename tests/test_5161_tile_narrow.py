"""5.16.1 round 5: in half a phone grid (tile container 160-239 px, e.g. the
Small view at 360/390 px) the level and percentage are never cut.

Layout is measured in headless Chromium outside the repo (QA kit
qa/round5-tile/measure.py: containers 140-1250 px, windows 360/390/768/1280,
PL/EN/IT, one or two actions). Here the CSS contract that makes it hold is
checked without a browser, so CI catches a regression such as e6e4c06, where
`.card .vwm-tile-action{display:flex}` overrode the narrow-container rule."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js"

NARROW = "@container (max-width:239px){"
# The container is ha-card's content box: a 160 px card with HA's 1 px border is 158 px.
HIDE_ACTION = "@container (max-width:157px){.card .vwm-tile-action{display:none}}"
BASE_ACTION = ".card .vwm-tile-action{flex:0 0 auto;display:flex;"


def px(rule, prop):
    match = re.search(prop + r":(\d+)px", rule)
    return int(match.group(1)) if match else None


class NarrowTileTests(unittest.TestCase):
    def setUp(self):
        self.css = CARD.read_text(encoding="utf-8")
        start = self.css.index(NARROW)
        self.narrow = self.css[start:self.css.index("}}", start) + 2]

    def test_narrow_rules_come_after_the_base_rule(self):
        # Same specificity: the container rule must be later to win.
        self.assertLess(self.css.index(BASE_ACTION), self.css.index(NARROW))
        self.assertLess(self.css.index(BASE_ACTION), self.css.index(HIDE_ACTION))
        self.assertNotIn("@container (max-width:219px){.vwm-tile-action{display:none}}", self.css)

    def test_compact_details_wraps_after_the_default_nowrap_rule(self):
        default = ".card .vwm-compact-actions > [data-r6-details] { flex:0 0 auto; white-space:nowrap; }"
        narrow = "@container (max-width:180px){.card .vwm-compact-actions > [data-r6-details]{white-space:normal;overflow-wrap:normal;word-break:normal}}"
        self.assertLess(self.css.index(default), self.css.index(narrow))

    def test_action_never_below_40_px(self):
        act = re.search(r"\.card \.vwm-tile-action \.vwm-act\{[^}]*\}", self.narrow).group(0)
        for prop in ("width", "min-width", "height", "min-height"):
            self.assertEqual(px(act, prop), 40, prop)

    def test_text_budget_fits_the_value_from_a_160_px_card(self):
        padding = re.search(r"\.card:has\(\.vwm-tile\)\{padding:5px (\d+)px 5px (\d+)px\}", self.narrow)
        icon = re.search(r"\.vwm-tile \.vwm-icon\{width:(\d+)px", self.narrow)
        gap = re.search(r"\.vwm-tile \.vwm-tile-surface\{gap:(\d+)px\}", self.narrow)
        tile_gap = int(re.search(r"\.vwm-tile\{display:flex;[^}]*gap:(\d+)px", self.css).group(1))
        self.assertTrue(padding and icon and gap)
        used = int(padding.group(1)) + int(padding.group(2)) + int(icon.group(1)) + int(gap.group(1)) + tile_gap + 40
        # "3,72 L · 93%" at 12 px is 66-68 px in Chromium; keep a margin.
        self.assertGreaterEqual(158 - used, 70)
        self.assertEqual(int(icon.group(1)), 24)  # icon stays visible, only smaller

    def test_one_action_in_a_narrow_tile_and_none_below_160_px(self):
        self.assertIn('@container (max-width:299px){.card .vwm-tile-action [data-vwm-act="empty"]{display:none}}', self.css)
        self.assertIn(HIDE_ACTION, self.css)

    def test_value_is_the_short_line_in_a_narrow_tile(self):
        self.assertIn("@container (max-width:279px){.vwm-tile-long{display:none}.vwm-tile-short{display:block}}", self.css)


UNDO_HARNESS = r"""
const {JSDOM}=require('jsdom'),fs=require('fs');
const pause=ms=>new Promise(r=>setTimeout(r,ms));
(async()=>{
 const dom=new JSDOM('<!doctype html><body></body>',{runScripts:'dangerously',url:'http://localhost/',pretendToBeVisual:true}),w=dom.window;
 w.eval(fs.readFileSync(process.env.CARD_JS,'utf8'));
 const id='vacuum.t90',yes={visible:true,read:true,execute:true},lang=process.env.LANG_UI;
 const hass={language:lang,locale:{language:lang},config:{time_zone:'Europe/Rome'},user:{id:'u',is_admin:true,is_active:true},
  states:{[id]:{entity_id:id,state:'docked',attributes:{}}},connection:{subscribeMessage:async()=>()=>{}},callWS:async m=>{
   if(m.type.endsWith('/get_state'))return {settings:{sharing_intro_choice:'not_now'},tank_states:{[id]:{initialized:true,used_ml:280,last_reset_ts:Date.now()-60000,cycle_full_confirmed:true}}};
   if(m.type.endsWith('/list_vacuums'))return {vacuums:[{entity_id:id,name:'T90',identity_group:id,tracked_capacity_ml:4000}],balance_links:{}};
   if(m.type.endsWith('/get_feature_access'))return {capabilities:{water:yes},resources:{[id]:{water:yes}}};
   if(m.type.endsWith('/health'))return {robots:[{vacuum_entity:id,initialized:true,tracks_water:true,tank_empty:false,manual_empty_button:true,checks:[]}]};
   return {};}};
 const card=w.document.createElement('ha-vacuum-water-monitor');
 card.setConfig({devices:[{vacuum_entity:id,name:'T90'}],variant:'tile',show_support:false});
 card.hass=hass;w.document.body.append(card);await pause(150);await card._refreshHealth(true);
 const read=()=>{card._lastHtml='';card._render({preserveDraft:true});const g=card.shadowRoot.querySelector('.vwm-tile-action .vwm-actions');
  return {cls:g.className,buttons:[...g.querySelectorAll('[data-vwm-act]')].map(b=>({act:b.dataset.vwmAct,title:b.getAttribute('title'),aria:b.getAttribute('aria-label')}))};};
 const before=read();
 card._waterAction={vacuum:id,phase:'done',kind:'refill',message:'',undo:{token:'t',vacuum:id,expires:Date.now()+30000}};
 const during=read();
 card._startUndoCountdown();await pause(1100);
 const ticking=card.shadowRoot.querySelector('[data-vwm-act="undo"]');
 console.log(JSON.stringify({before,during,tick:{title:ticking.title,aria:ticking.getAttribute('aria-label')}}));
 clearInterval(card._undoTimer);dom.window.close();
})().catch(e=>{console.error(e.stack||e);process.exit(1)});
"""


def undo_state(lang):
    import json, os, subprocess
    env = {**os.environ, "CARD_JS": str(CARD), "LANG_UI": lang}
    result = subprocess.run(["node", "-e", UNDO_HARNESS], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stdout + result.stderr)
    return json.loads(result.stdout.strip().splitlines()[-1])


class TileUndoTests(unittest.TestCase):
    """Round 6: during the Undo countdown the tile shows only Undo (named), so
    the value is never cut (390 px: Refilled + Undo cut it to "4 L · 10...")."""

    def test_only_undo_is_shown_during_the_countdown(self):
        css = CARD.read_text(encoding="utf-8")
        self.assertIn(".card .vwm-tile-action .vwm-actions.has-undo .vwm-act:not(.vwm-undo){display:none}", css)
        for lang, word in (("pl", "Cofnij"), ("en", "Undo"), ("it", "Annulla")):
            with self.subTest(lang=lang):
                out = undo_state(lang)
                self.assertNotIn("has-undo", out["before"]["cls"])
                self.assertEqual([b["act"] for b in out["before"]["buttons"]], ["refill", "empty"])
                self.assertIn("has-undo", out["during"]["cls"])
                undo = [b for b in out["during"]["buttons"] if b["act"] == "undo"]
                self.assertEqual(len(undo), 1)
                self.assertEqual(undo[0]["title"], f"{word} (30 s)")
                self.assertEqual(undo[0]["aria"], undo[0]["title"])
                # The countdown keeps the name current.
                self.assertRegex(out["tick"]["title"], rf"^{word} \(29 s\)$")
                self.assertEqual(out["tick"]["aria"], out["tick"]["title"])

    def test_undo_keeps_the_tile_button_size(self):
        css = CARD.read_text(encoding="utf-8")
        # The !important size rules of tile actions also bind .vwm-undo (flex:0 1 auto).
        self.assertIn(".card .vwm-tile-action .vwm-act{flex:0 0 44px!important;width:44px!important", css)
        self.assertIn(".card .vwm-tile-action .vwm-act{flex:0 0 40px!important;width:40px!important", css)


if __name__ == "__main__":
    unittest.main()
