"""VWM-PROD-1: the status under "Save notifications" / "Send a test" survives the re-render
that the server update after a save causes, and names what was really sent."""
from pathlib import Path
import json
import os
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "custom_components/ha_vacuum_water_monitor/www/ha-vacuum-water-monitor.js"

HARNESS = r"""
const {JSDOM}=require('jsdom'),fs=require('fs');
const pause=ms=>new Promise(r=>setTimeout(r,ms));
const opt=JSON.parse(process.env.OPT||'{}');
(async()=>{
 const dom=new JSDOM('<!doctype html><body></body>',{runScripts:'dangerously',url:'http://localhost/'}),w=dom.window;
 w.eval(fs.readFileSync(process.env.CARD_JS,'utf8'));require('./tests/catalog_preload.cjs')(w);
 const yes={visible:true,read:true,execute:true};
 let stored={events:{},persistent:!!opt.persistent,notify_services:opt.phones||[]};
 const calls=[];
 const hass={language:opt.lang||'en',locale:{language:opt.lang||'en'},user:{id:'u',is_admin:true,is_active:true},
  services:{notify:{mobile_app_pixel:{},mobile_app_old:{}}},
  states:{'vacuum.t90':{entity_id:'vacuum.t90',state:'docked',attributes:{friendly_name:'t90'}}},
  connection:{subscribeMessage:async()=>()=>{}},callWS:async m=>{const t=m.type.split('/').pop();calls.push(t);
   if(t==='get_state')return {settings:{sharing_intro_choice:'not_now',notifications:stored},tank_states:{'vacuum.t90':{initialized:true,used_ml:500,last_reset_ts:1}}};
   if(t==='list_vacuums')return {vacuums:[{entity_id:'vacuum.t90',name:'T90',identity_group:'vacuum.t90',balance_owner:'vacuum.t90',tracked_capacity_ml:4000,profile_key:'ecovacs_deebot_t90_pro_omni'}],balance_links:{}};
   if(t==='get_feature_access')return {capabilities:{water:yes,settings:yes,measurements:yes},resources:{'vacuum.t90':{water:yes,settings:yes,measurements:yes}}};
   if(t==='health')return {robots:[{vacuum_entity:'vacuum.t90',initialized:true,tracks_water:true,manual_empty_button:true,checks:[]}]};
   if(t==='profile_catalog')return {profiles:{},aliases:{},complete:true};
   if(t==='set_notification_settings'){stored=m.notifications;return {notifications:stored};}
   if(t==='send_test_notification')return {delivered:opt.delivered||[]};
   throw Error(t);
 }};
 const card=w.document.createElement('ha-vacuum-water-monitor');
 card.setConfig({vacuum_entity:'vacuum.t90',show_support:false,variant:'full'});card.hass=hass;w.document.body.append(card);
 await pause(200);
 card.setActiveTab('settings');await pause(50);
 const sr=card.shadowRoot;
 sr.querySelector('[data-settings-group="notifications"]')?.setAttribute('open','');
 const box=sr.querySelector('[data-notify-persistent]');box.checked=!!opt.persistent;
 sr.querySelectorAll('[data-notify-service]').forEach(i=>{i.checked=(opt.phones||[]).includes(i.dataset.notifyService);});
 sr.querySelector(opt.test?'[data-notify-test]':'[data-notify-save]').click();
 await pause(50);
 const out={};
 out.right=sr.querySelector('[data-notify-status]').textContent;
 // the server pushes the new settings: the tab is rendered again
 await card._ensureServerState(true);await pause(50);
 out.afterRender=card.shadowRoot.querySelector('[data-notify-status]').textContent;
 card.setActiveTab('history');await pause(20);card.setActiveTab('settings');await pause(20);
 out.afterTab=card.shadowRoot.querySelector('[data-notify-status]').textContent;
 console.log(JSON.stringify(out));card.remove();dom.window.close();
})().catch(e=>{console.error(e.stack||e);process.exit(1)});
"""


def run(**opt):
    env = {**os.environ, "CARD_JS": str(CARD), "OPT": json.dumps(opt)}
    result = subprocess.run(["node", "-e", HARNESS], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stdout + result.stderr)
    return json.loads(result.stdout.strip().splitlines()[-1])


class NotifyStatusTests(unittest.TestCase):
    def test_save_message_survives_the_rerender_and_goes_on_tab_change(self):
        for lang, text in (("en", "Notifications saved."), ("pl", "Zapisano powiadomienia.")):
            with self.subTest(lang=lang):
                out = run(lang=lang, persistent=True)
                self.assertEqual(out["right"], text)
                self.assertEqual(out["afterRender"], text)
                self.assertEqual(out["afterTab"], "")

    def test_test_with_only_the_home_assistant_notification_says_what_was_sent(self):
        out = run(lang="en", test=True, persistent=True, delivered=["persistent_notification"])
        self.assertEqual(out["afterRender"], "Notifications saved. Test sent: notification in Home Assistant.")
        out = run(lang="pl", test=True, persistent=True, delivered=["persistent_notification"])
        self.assertEqual(out["afterRender"], "Zapisano powiadomienia. Wysłano test: powiadomienie w Home Assistant.")

    def test_test_names_a_phone_that_did_not_get_it(self):
        out = run(lang="en", test=True, persistent=True, phones=["mobile_app_old"], delivered=["persistent_notification"])
        self.assertEqual(out["afterRender"], "Notifications saved. Test sent: notification in Home Assistant. Not delivered to: old.")
        out = run(lang="en", test=True, phones=["mobile_app_pixel"], delivered=["notify.mobile_app_pixel"])
        self.assertEqual(out["afterRender"], "Notifications saved. Test sent: pixel.")

    def test_nothing_selected_is_the_only_case_for_the_no_channel_message(self):
        out = run(lang="en", test=True, delivered=[])
        self.assertEqual(out["afterRender"], "Notifications saved. No notification channel is selected.")
        out = run(lang="en", test=True, phones=["mobile_app_old"], delivered=[])
        self.assertEqual(out["afterRender"], "Notifications saved. The test was not sent. Not delivered to: old.")


if __name__ == "__main__":
    unittest.main()
