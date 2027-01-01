// Standalone RED/GREEN harness. Run under the owner's FIFO receipt on frozen sources.
// VWM_CARD_FILE=<baseline or candidate JS> node .github/card-v5-dom.cjs
const {JSDOM}=require('jsdom');
const fs=require('fs');const assert=require('assert/strict');
const source=fs.readFileSync(process.env.VWM_CARD_FILE || 'ha-vacuum-water-monitor.js','utf8');
const tests=[];const test=(name,fn)=>tests.push([name,fn]);
function fixture(language='en',config={}) {
 const dom=new JSDOM('<!doctype html><html><body></body></html>',{runScripts:'dangerously',url:'http://localhost/'});
 dom.window.eval(source);
 const card=dom.window.document.createElement('ha-vacuum-water-monitor');
 card.setConfig({type:'custom:ha-vacuum-water-monitor',...config});
 card._lang=language;card._hass={language,locale:{language,time_format:'24',time_zone:'server'},config:{time_zone:'Europe/Warsaw'},states:{},user:{is_admin:false}};
 const device={vacuum_entity:'vacuum.demo',name:'Robot',water_total_ml:4000};
 const data={totalMl:4000,percentRemaining:null,remainingL:null,usedMl:null,charge:null,stateReason:'missing_time_rate',initialized:false,calibrationHistory:[],refillHistory:[],vacState:'docked'};
 card._getDevices=()=>[device];card._calcDeviceData=()=>data;card._healthFor=()=>null;
 card._ensureServerState=()=>null;card._serverReady=true;dom.window.document.body.append(card);card._render();return {dom,card,device,data,sr:card.shadowRoot};
}
test('unknown state replaces the empty ring in PL and EN',()=>{
 for(const [lang,unknown,refill] of [['pl','Stan zbiornika nieznany','Dolano'],['en','Tank state unknown','Refilled']]) {
  const {dom,sr}=fixture(lang);
  assert.ok(sr.querySelector('.tank-unknown')?.textContent.includes(unknown));
  assert.equal(sr.querySelector('.gauge-wrap svg'),null);
  assert.ok(sr.querySelector('.refill-btn')?.textContent.includes(refill));
  dom.window.close();
 }
});
test('a confirmed empty tank reads as empty with the next step, with and without a known capacity, PL and EN',()=>{
 for(const [lang,state,forecast,refill] of [['pl','Zbiornik pusty — po napełnieniu naciśnij Dolano','Napełnij zbiornik, aby wznowić prognozę.','Dolano'],['en','Tank empty — press Refilled after filling','Refill the tank to resume the forecast.','Refilled']]) {
  for(const capacity of [4000,0]) for(const compact of [false,true]) {
   const {dom,card,device,data,sr}=fixture(lang,compact?{compact:true}:{});
   device.water_total_ml=capacity||undefined;
   Object.assign(data,{totalMl:capacity,initialized:true,waterEmpty:true,remainingL:capacity?0:null,percentRemaining:capacity?0:null,usedMl:capacity||null,stateReason:'water_empty'});
   card._render();
   const text=sr.textContent;
   assert.doesNotMatch(text,/Tank state unknown|Stan zbiornika nieznany|empty anchor|kotwic|Forecast unavailable|Prognoza niedostępna/,`${lang} capacity=${capacity} compact=${compact}`);
   assert.ok(sr.querySelector('.refill-btn')?.textContent.includes(refill));
   if(!compact){
    assert.ok(sr.querySelector('[data-tank-empty]')?.textContent.includes(state),`${lang} capacity=${capacity} state`);
    assert.equal(Boolean(sr.querySelector('.gauge-wrap svg')),capacity>0,'ring at 0% only when the capacity is known');
    assert.ok(text.includes(forecast),`${lang} forecast`);
    assert.equal((text.match(/not a physical volume measurement|nie fizyczny pomiar objętości|fizycznym pomiarem objętości|fizyczny pomiar objętości/g)||[]).length,1,`${lang} capacity=${capacity} one disclaimer`);
   }
   dom.window.close();
  }
 }
});
test('missing rate is visible and refill does not claim to repair it',()=>{
 const {dom,card,data,sr}=fixture('en',{compact:true});
 sr.querySelector('#vwm-expand').click();
 assert.match(sr.textContent,/Time consumption rate missing/);
 assert.match(card._buildAccountingGuidance(data),/paused until an applicable measured calibration rate/);
 data.initialized=false;
 assert.doesNotMatch(card._buildAccountingGuidance(data),/until you press Refilled/);
 dom.window.close();
});
test('compact exposes refill and full card, then restores compact with keyboard focus',()=>{
 const {dom,card,sr}=fixture('pl',{compact:true,default_tab:'history'});
 assert.ok(sr.querySelector('.refill-btn'));assert.ok(sr.querySelector('#vwm-expand'));
 assert.equal(sr.querySelector('[role=tablist]'),null);
 assert.ok(card.getGridOptions().min_columns<=3);assert.equal(card.getGridOptions().rows,'auto');
 sr.querySelector('#vwm-expand').click();
 assert.ok(sr.querySelector('[role=tablist]'));assert.ok(sr.querySelector('#vwm-collapse'));
 sr.querySelector('#vwm-collapse').click();
 assert.equal(sr.activeElement?.id,'vwm-expand');assert.ok(sr.querySelector('.vwm-compact'));
 dom.window.close();
});
test('compact tile reserves a usable narrow height and keeps details behind expansion',()=>{
 const {dom,card,sr}=fixture('en',{compact:true});
 card._duplicateNoticeHtml=()=>'<p data-extra-duplicate>Detailed duplicate controls</p>';
 card._lastHtml='';card._render();
 assert.equal(sr.querySelector('[data-extra-duplicate]'),null);
 assert.equal(sr.querySelector('.device-header'),null);
 assert.equal(card.getGridOptions().columns,6);
 assert.equal(card.getGridOptions().rows,'auto');
 sr.querySelector('#vwm-expand').click();
 assert.ok(sr.querySelector('[data-extra-duplicate]'));assert.ok(sr.querySelector('.device-header'));
 assert.equal(card.getGridOptions().rows,'auto');
 dom.window.close();
});
test('first wide help opens once and remembers explicit close over render/recreation',async()=>{
 const {dom,card,sr}=fixture('en');
 let help=sr.querySelector('details#tip-banner');assert.ok(help);assert.equal(help.open,true);
 assert.equal(help.querySelectorAll(':scope > summary').length,1);
 help.open=true;help.dispatchEvent(new dom.window.Event('toggle'));
 help.open=false;help.dispatchEvent(new dom.window.Event('toggle'));
 card._lastHtml='';card._render();assert.equal(sr.querySelector('#tip-banner').open,false);
 const second=dom.window.document.createElement('ha-vacuum-water-monitor');second.setConfig({});second._hass=card._hass;second._getDevices=card._getDevices;second._calcDeviceData=card._calcDeviceData;second._healthFor=()=>null;second._render();
 assert.equal(second.shadowRoot.querySelector('#tip-banner').open,false);
 card._config.show_help=false;card._render();assert.equal(sr.querySelector('#tip-banner'),null);
 dom.window.close();
});
test('mobile starts with closed help even after wide-screen opening, preserving explicit mobile reading',()=>{
 const {dom,card,sr}=fixture('en');
 let help=sr.querySelector('#tip-banner');help.open=true;help.dispatchEvent(new dom.window.Event('toggle'));
 Object.defineProperty(dom.window,'innerWidth',{configurable:true,value:390});
 card._lastHtml='';card._render();help=sr.querySelector('#tip-banner');assert.equal(help.open,false);
 help.open=true;help.dispatchEvent(new dom.window.Event('toggle'));card._lastHtml='';card._render();
 assert.equal(sr.querySelector('#tip-banner').open,true);
 dom.window.close();
});
test('diagnostic codes are confined to escaped copyable report; evidence retained',async()=>{
 for(const language of ['pl','en']) {
 const {dom,card,sr}=fixture(language);
 const data={reservoirLevels:{dock_clean:{reason:'volume_sensor_unbound'},dock_dirty:{volume_ml:3900}},profileKey:'<script>bad()</script>',profileSource:'model_id',profileConfidence:'high',consumptionResolution:{source:'unknown',reason:'incomplete_context'},lastAccountingInterruption:{ts:1000,reasons:['area_delta_too_large'],area_observation:{raw_value:120,previous_m2:2,current_m2:120,delta_m2:118,ceiling_m2:10,interval_seconds:60,version:'5.11.3'}},nominalTimeResolution:{status:'provisional',sample_count:1,accuracy:'not_established',basis:'nominal_full_to_empty_time'}};
 sr.innerHTML=card._buildDiagnostics(data);
 const human=sr.querySelector('.diagnostics-grid').textContent;
 assert.doesNotMatch(human,/dock_clean|dock_dirty|volume_sensor_unbound|incomplete_context|model_id|area_delta_too_large/);
 assert.match(human,language==='pl'?/Brak pomiaru objętości\. Stan zbiornika nie podaje ml/:/No volume measurement\. Tank status does not report ml/);
 assert.match(human,/118/);assert.match(human,/120/);assert.match(human,/60/);
 assert.match(human,language==='pl'?/Dokładność nie została ustalona/:/Accuracy has not been established/);
 const report=sr.querySelector('#vwm-diagnostic-report');assert.match(report.textContent,/volume_sensor_unbound/);assert.match(report.textContent,/area_delta_too_large/);assert.equal(sr.querySelector('script'),null);
 let copied;Object.defineProperty(dom.window.navigator,'clipboard',{value:{writeText:async text=>{copied=text;}}});
 card._attachListeners([],{});sr.querySelector('#vwm-copy-diagnostics').click();await Promise.resolve();
 assert.equal(copied,report.textContent);
 dom.window.close();
 }
});
test('visual editor previews all options while retaining unknown keys and device roles',()=>{
 const {dom,card}=fixture('en');
 const editor=dom.window.document.createElement('ha-vacuum-water-monitor-editor');
 const original={type:'custom:ha-vacuum-water-monitor',title:'Original',default_tab:'water',tabs:['water','history','extension-tab'],show_help:true,show_support:true,compact:false,custom_extension:{keep:true},devices:[{vacuum_entity:'vacuum.demo',duration_sensor:'sensor.runtime'}]};
 editor.setConfig(original);let config;editor.addEventListener('config-changed',event=>{config=event.detail.config;});
 const es=editor.shadowRoot;
 es.querySelector('#cf_title').value='Preview title';es.querySelector('#cf_title').dispatchEvent(new dom.window.Event('input'));
 for(const key of ['show_help','show_support','compact']) {const input=es.querySelector('#cf_'+key);assert.ok(input,key);input.checked=key==='compact';input.dispatchEvent(new dom.window.Event('change'));}
 const select=es.querySelector('#cf_default_tab');assert.ok(select);select.value='history';select.dispatchEvent(new dom.window.Event('change'));
 es.querySelector('[data-tab-option=history]').checked=false;es.querySelector('[data-tab-option=history]').dispatchEvent(new dom.window.Event('change'));
 assert.deepEqual(JSON.parse(JSON.stringify(config.custom_extension)),original.custom_extension);
 assert.deepEqual(JSON.parse(JSON.stringify(config.devices)),original.devices);assert.ok(config.tabs.includes('extension-tab'));
 assert.equal(config.default_tab,'water');assert.equal(config.show_help,false);assert.equal(config.show_support,false);assert.equal(config.compact,true);
 card.setConfig(config);card._render();
 assert.match(card.shadowRoot.querySelector('.card-title').textContent,/Preview title/);assert.ok(card.shadowRoot.querySelector('.vwm-compact'));assert.equal(card.shadowRoot.querySelector('#tip-banner'),null);
 dom.window.close();
});
test('editor state refresh preserves a focused draft and offers only visible default tabs',()=>{
 const {dom}=fixture('en');
 const editor=dom.window.document.createElement('ha-vacuum-water-monitor-editor');
 editor.setConfig({tabs:['water','history'],default_tab:'water'});
 editor.hass={language:'en',states:{}};dom.window.document.body.append(editor);
 const input=editor.shadowRoot.querySelector('#cf_title');input.focus();input.value='Editing';input.dispatchEvent(new dom.window.Event('input'));
 editor.hass={language:'en',states:{'sensor.unrelated':{state:'2'}}};
 assert.equal(editor.shadowRoot.activeElement?.id,'cf_title');
 assert.equal(editor.shadowRoot.querySelector('#cf_title').value,'Editing');
 assert.deepEqual([...editor.shadowRoot.querySelector('#cf_default_tab').options].map(option=>option.value),['water','history']);
 dom.window.close();
});
test('tab arrows, Home and End activate and focus visible tabs',()=>{
 const {dom,sr}=fixture('en',{tabs:['water','history','settings']});
 const send=(id,key)=>sr.querySelector('[data-tab='+id+']').dispatchEvent(new dom.window.KeyboardEvent('keydown',{key,bubbles:true}));
 send('water','ArrowRight');assert.equal(sr.activeElement?.dataset.tab,'history');assert.equal(sr.activeElement?.getAttribute('aria-selected'),'true');
 send('history','End');assert.equal(sr.activeElement?.dataset.tab,'settings');
 send('settings','Home');assert.equal(sr.activeElement?.dataset.tab,'water');
 assert.equal(sr.querySelector('[data-tab=maintenance]'),null);
 dom.window.close();
});
test('HA time zone and numeric locale are used in actual visible history output',()=>{
 const {dom,card}=fixture('pl');
 card._getSessionsFromStorage=()=>[{ts:Date.parse('2026-10-18T10:30:00Z'),area:10,water_ml:100,source:'manual'}];
 const html=card._buildHistoryTab({vacuum_entity:'vacuum.demo'},{});
 card.shadowRoot.innerHTML=html;
 assert.match(card.shadowRoot.textContent,/12:30/);
 assert.match(card._formatMl(1234.5),/1[\s\u00a0\u202f]?234,5/);
 dom.window.close();
});
test('active nominal time data removes the unrelated model prior and describes its actual method',()=>{
 const {dom,card,device}=fixture('en');
 delete card._calcDeviceData;
 card._withBackendDescriptor=d=>d;card._backendDescriptor=()=>null;card._effectiveCustomCalibration=()=>({});
 card._serverState={tank_states:{'vacuum.demo':{initialized:true,used_ml:100,last_accounting_evidence:'nominal_full_to_empty_time',nominal_time_resolution:{status:'active',sample_count:3,accuracy:'not_established'}}}};
 const data=card._calcDeviceData({...device,estimate_basis:'class_prior',uncertainty_percent:50});
 assert.equal(data.estimateBasis,null);assert.equal(data.uncertaintyPercent,null);
 assert.equal(data.uncertaintyKind,'nominal_tank_repeatability');
 card.shadowRoot.innerHTML=card._buildDiagnostics(data);
 const human=card.shadowRoot.querySelector('.diagnostics-grid').textContent;
 assert.match(human,/whole-tank depletion per active mopping minute/i);
 assert.doesNotMatch(human,/cleaned area|±50%/);
 dom.window.close();
});
test('partial recorded consumption follows the HA numeric locale',()=>{
 const {dom,card,device,data}=fixture('pl');
 data.partialUsedMl=1400;data.initialized=true;data.stateReason='accounting_incomplete';
 card.shadowRoot.innerHTML=card._buildWaterTab(device,data);
 assert.match(card.shadowRoot.textContent,/1,4 L/);assert.doesNotMatch(card.shadowRoot.textContent,/1\.4 L/);
 dom.window.close();
});
test('recorded history formats decimal summaries, areas and numeric minutes with HA locale',()=>{
 const {dom,card,device}=fixture('pl');
 card._getSessionsFromStorage=()=>[{ts:Date.now(),area:4.5,water:600,duration:45.5}];
 card.shadowRoot.innerHTML=card._buildHistoryTab(device,{});
 const text=card.shadowRoot.textContent;
 assert.match(text,/0,6/);assert.match(text,/4,5[ \u00a0]m²/);assert.match(text,/45,5[ \u00a0]min/);
 dom.window.close();
});
test('threshold volume labels follow HA locale initially and during editing',()=>{
 const {dom,card,device}=fixture('pl');card._hass.user.is_admin=true;
 card.shadowRoot.innerHTML=card._buildThresholdSettings({totalMl:4000});
 assert.match(card.shadowRoot.textContent,/0,8 L/);assert.doesNotMatch(card.shadowRoot.textContent,/0\.8 L/);
 card._attachListeners([device],{});
 const field=card.shadowRoot.querySelector('#vwm-warning-threshold');field.value='15';field.dispatchEvent(new dom.window.Event('input'));
 assert.match(card.shadowRoot.textContent,/0,6 L/);assert.doesNotMatch(card.shadowRoot.textContent,/0\.6 L/);
 dom.window.close();
});
test('Tapo minute attributes render as minutes and unverified area units stay hidden',()=>{
 const {dom,card}=fixture('en');delete card._calcDeviceData;
 const device={vacuum_entity:'vacuum.demo',integration_adapter:'tapo_rv30',water_total_ml:5000,
   area_attribute:'clean_area',area_attribute_unit:'m²',area_unit_entity:'select.units',
   duration_attribute:'clean_time_min',duration_attribute_unit:'min'};
 card._hass.states={'vacuum.demo':{state:'cleaning',attributes:{clean_area:3,clean_time_min:3,status_code:1}},
   'select.units':{state:'m²',attributes:{}}};
 let data=card._calcDeviceData(device);
 assert.equal(card._formatDuration(data.durationSec),'3m');assert.equal(data.areaCleaned,3);
 const discovered={entity_id:'vacuum.demo',...device,signals:{area_unit_entity:'select.units'}};delete discovered.area_unit_entity;
 card._discoveredVacuums=[discovered];delete device.area_unit_entity;
 data=card._calcDeviceData(device);assert.equal(data.areaCleaned,3);
 card._hass.states['select.units'].state='ft²';data=card._calcDeviceData(device);
 assert.equal(data.areaCleaned,null);
 card._hass.states['vacuum.demo'].attributes.status_code=2;
 assert.equal(card._calcDeviceData(device).isCleaning,false);
 dom.window.close();
});
// Boundary fake: HA stores the decision and returns the newly resolved descriptor.
// Removing the descriptor refresh must leave the card's effective program stale.
async function linkedFixture(language='en',authored={}) {
 const f=fixture(language,{devices:[{vacuum_entity:'vacuum.tapo',...authored}]});
 const {card}=f;delete card._ensureServerState;delete card._getDevices;
 let settings={robot_links:{},configured_devices:JSON.parse(JSON.stringify(card._config.devices.map(d=>card._withAuthoredProvenance(d,Object.keys(d)))))};
 let subscriber;let lists=0;
 const descriptors=()=>[
  {entity_id:'vacuum.tapo',name:'TapoVac',integration_adapter:'tapo_rv30',signals:settings.robot_links['vacuum.matter']==='vacuum.tapo'?{cleaning_mode_entity:'select.matter_program'}:{}},
  {entity_id:'vacuum.matter',name:'Matter robot',integration_adapter:'matter',possible_duplicate_of:'vacuum.tapo',signals:{cleaning_mode_entity:'select.matter_program'}}
 ];
 card._hass.states={'vacuum.tapo':{state:'docked',attributes:{}},'vacuum.matter':{state:'docked',attributes:{}},'select.matter_program':{state:'vacuum_and_mop',attributes:{}}};
 card._hass.callWS=async request=>{
  if(request.type.endsWith('/set_settings')) {settings={...settings,...request.patch};return {settings};}
  if(request.type.endsWith('/get_state')) return {settings,tank_states:{}};
  if(request.type.endsWith('/list_vacuums')) {lists++;return {vacuums:descriptors()};}
  if(request.type.endsWith('/health')) return {robots:[]};
  throw Error('Unexpected WS '+request.type);
 };
 card._hass.connection={subscribeMessage:async callback=>{subscriber=callback;return ()=>{};}};
 await card._ensureServerState(true);
 return {...f,lists:()=>lists,event:async links=>{
  settings={...settings,robot_links:links};subscriber({data:{settings}});
  await new Promise(resolve=>setTimeout(resolve,10));
  if(card._serverLoadPromise) await card._serverLoadPromise;
 }};
}
const settleLink=async card=>{
 await new Promise(resolve=>setTimeout(resolve,10));
 if(card._serverLoadPromise) await card._serverLoadPromise;
};
test('Tapo confirmation explains Tapo data plus Matter program in PL and EN',async()=>{
 for(const lang of ['pl','en']) {
  const {dom,sr}=await linkedFixture(lang);
  const notice=sr.querySelector('.dup-banner');
  assert.match(notice.textContent,lang==='pl'?/Czy to ten sam robot\?/:/Is this the same robot\?/);
  assert.match(notice.textContent,lang==='pl'?/dane.*Tapo.*program.*Matter/i:/data.*Tapo.*program.*Matter/i);
  assert.equal(notice.querySelector('[data-target="vacuum.tapo"]').textContent,lang==='pl'?'Połącz':'Link');
  dom.window.close();
 }
});
test('real link and unlink clicks refresh the effective program without recreating the card',async()=>{
 for(const lang of ['pl','en']) {
  const {dom,card,sr}=await linkedFixture(lang);
  assert.equal(card._getDevices()[0].cleaning_mode_entity,undefined);
  sr.querySelector('[data-dup="vacuum.matter"][data-target="vacuum.tapo"]').click();await settleLink(card);
  assert.equal(card._getDevices()[0].cleaning_mode_entity,'select.matter_program');
  assert.match(sr.querySelector('.dup-hidden').textContent,lang==='pl'?/Połączone/:/Linked/);
  const unlink=sr.querySelector('.dup-undo');assert.equal(unlink.textContent,lang==='pl'?'Rozłącz':'Unlink');
  unlink.click();await settleLink(card);
  assert.equal(card._getDevices().find(d=>d.vacuum_entity==='vacuum.tapo').cleaning_mode_entity,undefined);
  assert.equal(card.isConnected,true);
  dom.window.close();
 }
});
test('link refresh preserves authored roles and authored empty signals',async()=>{
 for(const authored of [{cleaning_mode_entity:'select.hand_picked'},{signals:{}}]) {
  const {dom,card,sr}=await linkedFixture('en',authored);
  const before=JSON.stringify(card._config.devices);
  sr.querySelector('[data-target="vacuum.tapo"]').click();await settleLink(card);
  const device=card._getDevices()[0];
  if(authored.cleaning_mode_entity) assert.equal(device.cleaning_mode_entity,'select.hand_picked');
  else {assert.equal(device.cleaning_mode_entity,undefined);assert.deepEqual(JSON.parse(JSON.stringify(device.signals)),{});}
  assert.equal(JSON.stringify(card._config.devices),before);
  assert.equal(card._backendDescriptor(device).signals.cleaning_mode_entity,'select.matter_program');
  dom.window.close();
 }
});
test('settings event refreshes linked descriptors once and ignores unchanged links',async()=>{
 const {dom,card,event,lists}=await linkedFixture();const initial=lists();
 await event({'vacuum.matter':'vacuum.tapo'});
 assert.equal(card._getDevices()[0].cleaning_mode_entity,'select.matter_program');
 assert.equal(lists(),initial+1);
 await event({'vacuum.matter':'vacuum.tapo'});assert.equal(lists(),initial+1);
 await event({'vacuum.matter':'distinct'});
 assert.equal(card._getDevices().find(d=>d.vacuum_entity==='vacuum.tapo').cleaning_mode_entity,undefined);
 assert.equal(lists(),initial+2);dom.window.close();
});
test('unknown balance says since when, why and what to do in PL and EN for admins and household',()=>{
 const ts=Date.UTC(2026,11,12,14,21,12);
 for(const [lang,head,reason,action] of [
  ['en','Water level unknown since','a cleaning setting or signal changed mid-run in a way that could not be counted','After you fill the tank, press Refilled.'],
  ['pl','Poziom wody nieznany od','w trakcie sprzątania zmieniło się ustawienie lub sygnał i tej części nie dało się policzyć','Po napełnieniu zbiornika naciśnij Dolano.']]) {
  for(const admin of [false,true]) {
   const {dom,card,device,data}=fixture(lang);card._hass.user.is_admin=admin;
   Object.assign(data,{stateReason:'accounting_incomplete',initialized:true,partialUsedMl:962,
     lastAccountingInterruption:{ts,reasons:['accounting_context_changed'],source:'unknown'}});
   card.shadowRoot.innerHTML=card._buildWaterTab(device,data);
   const note=card.shadowRoot.querySelector('.balance-unknown');
   assert.ok(note,`${lang} admin=${admin}`);
   const since=card._haDateTime(ts,true); // HA time zone, no seconds; 5.17.0: no year in the current year, like History
   assert.ok(since && note.textContent.includes(`${head} ${since}: ${reason}. ${action}`),note.textContent);
   assert.equal(note.getAttribute('role'),'status');
   assert.ok(!note.closest('details'),'visible without opening Details');
   dom.window.close();
  }
 }
});
test('Settings → Notifications: events, HA notification and phones; read-only without settings access',async()=>{
 for(const [lang,title,save,test] of [['pl','Powiadomienia','Zapisz powiadomienia','Wyślij test'],['en','Notifications','Save notifications','Send a test']]) {
  for(const settings of [true,false]) {
   const {dom,card,device}=fixture(lang);
   const calls=[];
   card._hass.services={notify:{mobile_app_pixel:{},mobile_app_ipad:{},persistent_notification:{}}};
   card._hass.user={...card._hass.user,is_admin:true}; // 5.18.0: phone names are for administrators
   card._hass.callWS=async msg=>{calls.push(msg);return msg.type.endsWith('/send_test_notification')?{delivered:['notify.mobile_app_pixel']}:{notifications:msg.notifications};};
   card._serverState={settings:{notifications:{events:{warning:true,critical:true,empty:true,unknown:false},persistent:true,notify_services:[]}},tank_states:{}};
   card._featureAccess={resources:{'vacuum.demo':{settings:{visible:true,read:true,execute:settings}}}};
   card.shadowRoot.innerHTML=`<div>${card._buildSettingsTab?'':''}${card._buildNotificationSettings(device)}</div>`;
   const form=card.shadowRoot.querySelector('[data-notification-form]');
   assert.ok(form);
   assert.equal(card._waterText('Notifications'),title);
   const phones=[...form.querySelectorAll('[data-notify-service]')].map(i=>i.dataset.notifyService);
   assert.deepEqual(phones,['mobile_app_pixel','mobile_app_ipad'],'only mobile_app phones');
   assert.ok(form.querySelector('[data-notify-event="warning"]').checked);
   assert.ok(!form.querySelector('[data-notify-event="unknown"]').checked,'unknown is off by default');
   assert.ok(form.querySelector('[data-notify-persistent]').checked,'HA notification on by default');
   if(settings){
    assert.ok(form.querySelector('[data-notify-save]').textContent.includes(save));
    assert.ok(form.querySelector('[data-notify-test]').textContent.includes(test));
    form.querySelector('[data-notify-service="mobile_app_pixel"]').checked=true;
    form.querySelector('[data-notify-event="critical"]').checked=false;
    await card._saveNotificationSettings(form,true);
    assert.deepEqual(JSON.parse(JSON.stringify(calls[0])),{type:'ha_vacuum_water_monitor/set_notification_settings',notifications:{events:{warning:true,critical:false,empty:true,unknown:false},persistent:true,notify_services:['mobile_app_pixel']}});
    assert.equal(calls[1].type,'ha_vacuum_water_monitor/send_test_notification');
    assert.equal(form.querySelector('[data-notify-status]').textContent,lang==='pl'?'Zapisano powiadomienia. Wysłano test: pixel.':'Notifications saved. Test sent: pixel.');
    // the message lives on the card, so the re-render after the save keeps it (VWM-PROD-1)
    card.shadowRoot.innerHTML=`<div>${card._buildNotificationSettings(device)}</div>`;
    assert.ok(card.shadowRoot.querySelector('[data-notify-status]').textContent.includes('pixel'));
   } else {
    assert.equal(form.querySelector('[data-notify-save]'),null);
    assert.ok([...form.querySelectorAll('input')].every(i=>i.disabled),'read-only for a household member');
   }
   dom.window.close();
  }
 }
});
test('your own rate is shown with the empty-tank correction that scales it, PL and EN',()=>{
 for(const [lang,want] of [['pl','Twoja stawka 8 ml/m² × korekta 1,33 z pomiaru pustego zbiornika'],['en','Your rate 8 ml/m² × correction 1.33 from the empty-tank measurement']]) {
  const {dom,card,device}=fixture(lang);
  card._serverState={settings:{custom_calibration:{'entity:vacuum.demo':{usage_ml_per_m2:{default:8}}}},tank_states:{}};
  const userRate=card._userRateSummary(device);
  assert.deepEqual({...userRate},{value:8,unit:'ml/m²'});
  card.shadowRoot.innerHTML=card._buildDiagnostics({calibrationSamples:3,calibrationFactor:1.3333,userRate,calibrationHistory:[],refillHistory:[]});
  assert.ok(card.shadowRoot.textContent.includes(want),`${lang}: ${card.shadowRoot.textContent.slice(0,300)}`);
  assert.equal(card._userRateCorrectionText({calibrationSamples:0,calibrationFactor:1,userRate}),'','no correction learned yet');
  dom.window.close();
 }
});
test('unmapped water level distinguishes an unknown balance from a wider estimate, PL and EN',()=>{
 for(const [lang,unknown,wide] of [
  ['en','the remaining water is unknown until the next refill','the estimate continues with a wider range and this tank does not teach calibration'],
  ['pl','pozostała woda jest nieznana do następnego dolania','szacunek trwa dalej z szerszym zakresem, a ten zbiornik nie uczy kalibracji']]) {
  for(const [reason,want,absent] of [['accounting_incomplete',unknown,wide],[null,wide,unknown]]) {
   const {dom,card}=fixture(lang);
   card.shadowRoot.innerHTML=card._buildDiagnostics({intensityUnmapped:'smart_mode',stateReason:reason,calibrationHistory:[],refillHistory:[]});
   const text=card.shadowRoot.textContent;
   assert.ok(text.includes(want),`${lang} ${reason}: ${text.slice(0,400)}`);
   assert.ok(!text.includes(absent),`${lang} ${reason}: contradictory diagnostic`);
   assert.ok(!/average level|średni poziom/i.test(text),lang);
   dom.window.close();
  }
 }
});
test('an unconfirmed dock refill asks at the top; "always full" only for people who may change settings; "not a refill" takes it back',()=>{
 for(const [lang,q,yes,always] of [['en','Refill detected — is the tank full?','Yes, it is full','I always refill to full'],['pl','Wykryto dolanie — czy zbiornik jest pełny?','Tak, pełny','Zawsze dolewam do pełna']]) {
  for(const settings of [true,false]) {
   const {dom,card,device,data}=fixture(lang);
   card._featureAccess={resources:{'vacuum.demo':{water:{visible:true,read:true,execute:true},settings:{visible:true,read:true,execute:settings}}}};
   Object.assign(data,{stateReason:'accounting_incomplete',initialized:true,refillUnconfirmed:true});
   card.shadowRoot.innerHTML=card._buildWaterTab(device,data);
   const box=card.shadowRoot.querySelector('[data-refill-confirm]');
   assert.ok(box&&box.textContent.includes(q),`${lang} prompt`);
   assert.equal(box,card.shadowRoot.querySelector('.tab-content').firstElementChild,'prompt is first on the water tab');
   const confirm=box.querySelector('[data-vwm-act="refill"]');
   assert.ok(confirm&&confirm.textContent.includes(yes)&&!confirm.disabled,'household with water access may confirm');
   const button=box.querySelector('[data-vwm-act="always-full"]');
   if(settings) assert.ok(button&&button.textContent.includes(always));
   else assert.equal(button,null,'hidden, not greyed out, without settings access');
   assert.equal(box.querySelector('[data-vwm-act="not-refill"]'),null,'no take-back without a revertable refill');
   card.shadowRoot.innerHTML=card._buildWaterTab(device,{...data,refillRevertable:true});
   const notRefill=card.shadowRoot.querySelector('[data-refill-confirm] [data-vwm-act="not-refill"]');
   assert.ok(notRefill&&notRefill.textContent.includes(lang==='pl'?'To nie było dolanie':'That was not a refill')&&!notRefill.disabled);
   dom.window.close();
  }
 }
 const {dom,card,device,data}=fixture('en');
 card.shadowRoot.innerHTML=card._buildWaterTab(device,{...data,initialized:true});
 assert.equal(card.shadowRoot.querySelector('[data-refill-confirm]'),null,'no prompt without an unconfirmed refill');
 dom.window.close();
});
test('an unknown model asks for the tank size at the top and labels its generic estimate, PL and EN',async()=>{
 for(const [lang,title,label] of [['pl','Podaj pojemność zbiornika','Ogólny szacunek dla nieznanego modelu — kalibruje się po „Zbiornik jest teraz pusty”'],['en','Enter the tank size','Generic estimate for an unknown model — calibrates after “The tank is empty now”']]) {
  for(const settings of [true,false]) {
   const {dom,card,device,data}=fixture(lang);
   card._featureAccess={resources:{'vacuum.demo':{water:{visible:true,read:true,execute:true},settings:{visible:true,read:true,execute:settings}}}};
   card._health={'vacuum.demo':{vacuum_entity:'vacuum.demo',checks:[{id:'unknown_capacity',severity:'warning',params:{}}]}};
   Object.assign(data,{stateReason:'unknown_capacity',initialized:true});
   card.shadowRoot.innerHTML=card._buildWaterTab(device,data);
   const box=card.shadowRoot.querySelector('[data-capacity-prompt]');
   assert.ok(box&&box.textContent.includes(title),`${lang} capacity prompt`);
   const save=box.querySelector('[data-setup="save-capacity"]');
   if(settings) {
    assert.ok(save&&box.querySelector('input[type="number"]'),'field and save for settings access');
    const calls=[];card._hass.callWS=async msg=>{calls.push(msg);return {};};
    card._refreshHealth=async()=>{};card._render=()=>{};
    card._attachListeners([device],device);
    box.querySelector('input[type="number"]').value='4000';
    save.click();await new Promise(r=>setTimeout(r,0));
    assert.deepEqual(JSON.parse(JSON.stringify(calls[0])),{type:'ha_vacuum_water_monitor/set_device_options',vacuum_entity:'vacuum.demo',options:{capacity_ml:4000}},'the prompt saves the typed size');
   }
   else assert.equal(save,null,'household sees no field');
   dom.window.close();
  }
  const {dom,card}=fixture(lang);
  assert.equal(card._waterText(card._lang==='pl'?'Generic estimate for an unknown model — calibrates after “The tank is empty now”':'Generic estimate for an unknown model — calibrates after “The tank is empty now”'),label);
  dom.window.close();
 }
});
test('a missing refill sensor/button is a setup step; a manual signal bound to a missing entity says so, PL and EN',()=>{
 for(const [lang,step,gone] of [['pl','Przypisany czujnik/przycisk dolania (input_button.gone) nie istnieje — wybierz go ponownie w Ustawieniach → Dolewanie','encja nie istnieje — wybierz ponownie'],['en','The refill sensor or button (input_button.gone) does not exist','entity does not exist — choose again']]) {
  const {dom,card,device}=fixture(lang);
  const html=card._buildSetupPanel(device,{vacuum_entity:'vacuum.demo',checks:[{id:'refill_entity_missing',severity:'warning',params:{kind:'button',entity:'input_button.gone'}}]});
  assert.ok(html.includes(step),html);
  card._signalOverridesFor=()=>({mop_attached_sensor:'binary_sensor.gone'});
  const section=card._buildSignalMappingSection(device);
  assert.ok(section.includes(`binary_sensor.gone (${gone})`),'missing manual entity is named');
  dom.window.close();
 }
});
test('a sequential mode says why the balance is unknown and what to do, PL and EN',()=>{
 for(const [lang,text] of [
  ['en','in a vacuum-then-mop mode the robot does not report which phase is running. Choose the simultaneous mode (vacuum and mop together) or press Refilled after filling the tank.'],
  ['pl','w trybie „najpierw odkurzanie, potem mop” robot nie zgłasza, która faza trwa. Wybierz tryb jednoczesny (odkurzanie i mop razem) albo naciśnij Dolano po napełnieniu zbiornika.']]) {
  const {dom,card,device,data}=fixture(lang);
  Object.assign(data,{stateReason:'accounting_incomplete',initialized:true,
    lastAccountingInterruption:{ts:Date.UTC(2026,11,16,9,0,0),reasons:['sequential_phase_unobserved'],source:'unknown'}});
  card.shadowRoot.innerHTML=card._buildWaterTab(device,data);
  const note=card.shadowRoot.querySelector('[data-balance-unknown="sequential_phase_unobserved"]');
  assert.ok(note&&note.textContent.includes(text),note?.textContent);
  dom.window.close();
 }
});
test('unknown balance names signal loss, an unconfirmed refill and an unknown reason plainly',()=>{
 const cases=[
  [{reasons:['gap_not_bridged','area_gap_resumed']},"the robot's signals were unavailable for too long during cleaning",'After you fill the tank, press Refilled.'],
  [{reasons:['some_future_code']},'part of the water use could not be counted','After you fill the tank, press Refilled.'],
  [null,'a refill was detected, but nobody confirmed the tank is full','If the tank is full now, press Refilled.']];
 for(const [interruption,reason,action] of cases) {
  const {dom,card,device,data}=fixture('en');
  Object.assign(data,{stateReason:'accounting_incomplete',initialized:true,
   lastAccountingInterruption:interruption?{ts:Date.UTC(2026,11,12,14,0,0),...interruption}:null,refillUnconfirmed:!interruption});
  const box=dom.window.document.createElement('div');box.innerHTML=card._buildBalanceUnknownNote(data);
  const text=box.textContent;assert.ok(text.includes(reason),text);assert.ok(text.includes(action),text);
  if(!interruption) assert.ok(text.includes('Water level unknown:'));
  dom.window.close();
 }
 const {dom,card,data}=fixture('pl');
 Object.assign(data,{stateReason:'accounting_incomplete',initialized:true,lastAccountingInterruption:null,refillUnconfirmed:true});
 assert.ok(card._buildBalanceUnknownNote(data).includes('Poziom wody nieznany: wykryto dolanie, ale nikt nie potwierdził pełnego zbiornika. Jeśli zbiornik jest teraz pełny, naciśnij Dolano.'));
 data.stateReason=null;assert.equal(card._buildBalanceUnknownNote(data),'');
 data.stateReason='accounting_incomplete';data.externalMode=true;assert.equal(card._buildBalanceUnknownNote(data),'');
 dom.window.close();
});
test('household tank view reaches the unknown-balance note through the real data path',()=>{
 const {dom,card,device}=fixture('pl');delete card._calcDeviceData;
 card._hass.states={'vacuum.demo':{state:'docked',attributes:{}}};
 // The non-measurement view carries only the time and reason codes.
 card._serverState={settings:{},tank_states:{'vacuum.demo':{initialized:true,used_ml:500,accounting_incomplete:true,last_reset_ts:1,
  last_accounting_interruption:{ts:Date.UTC(2026,11,12,14,21,12),reasons:['accounting_context_changed']}}}};
 const data=card._calcDeviceData(device);
 assert.equal(data.stateReason,'accounting_incomplete');
 const box=dom.window.document.createElement('div');box.innerHTML=card._buildBalanceUnknownNote(data);
 assert.ok(box.textContent.startsWith('Poziom wody nieznany od '),box.textContent);
 assert.ok(box.textContent.endsWith('Po napełnieniu zbiornika naciśnij Dolano.'),box.textContent);
 dom.window.close();
});
test('low-water warnings use the cautious bound and say so in PL and EN',()=>{
 for(const [lang,text] of [['en','within its uncertainty the tank may already be down to 7%'],['pl','zbiornik może mieć już tylko 7%']]) {
  const {dom,card,device,data}=fixture(lang);
  Object.assign(data,{stateReason:null,initialized:true,percentRemaining:16.2,remainingL:0.65,usedMl:3352,totalMl:4000});
  card._serverState={tank_states:{'vacuum.demo':{}},settings:{}};
  data.percentWarn=card._conservativePercent(16.2,3352,4000,11);
  assert.equal(data.percentWarn,7);
  assert.equal(card._getStatus(data,card._config).label,card._waterText('Critical'));
  const box=dom.window.document.createElement('div');box.innerHTML=card._buildWaterAlert(device,data);
  assert.ok(box.querySelector('[data-alert-reason="critical"]'));
  assert.ok(box.querySelector('[data-alert-bound]')?.textContent.includes(text),box.textContent);
  data.percentWarn=null;assert.equal(card._getStatus(data,card._config).label,card._waterText('Low'));
  assert.equal(card._conservativePercent(50,2000,4000,null),50);
  dom.window.close();
 }
});
(async()=>{let failed=0;for(const [name,fn] of tests){try{await fn();console.log('PASS '+name);}catch(error){failed++;console.error('FAIL '+name+'\n'+error.stack);}}if(failed)process.exitCode=1;})();
