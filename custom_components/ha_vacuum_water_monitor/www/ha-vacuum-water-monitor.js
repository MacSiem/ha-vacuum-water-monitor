/* HA Vacuum Water Monitor v5.18.0 (2026-12-22) — HACS integration bundled card */
(function() {
'use strict';

// HA Tools theme contrast algorithm, adapted from the maintained sibling
// ha-data-exporter/shared/ha-tools-ui.js; no shared runtime dependency.
function vwmApplyTheme(host) {
  const view=host?.ownerDocument?.defaultView;
  if (!host?.isConnected || !view?.getComputedStyle) return;
  const styles=view.getComputedStyle(host), dark=host.classList.contains('bento-dark');
  const parse=value=>{
    const text=String(value||'').trim(), hex=/^#([a-f0-9]{3}|[a-f0-9]{6})$/i.exec(text);
    if(hex)return (hex[1].length===3?[...hex[1]].map(c=>c+c).join(''):hex[1]).match(/../g).map(c=>parseInt(c,16));
    const rgb=/^rgba?\(\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)(?:\s*,\s*1(?:\.0+)?)?\s*\)$/i.exec(text);
    return rgb?rgb.slice(1,4).map(c=>Math.min(255,Math.round(Number(c)))):null;
  };
  const resolve=(value,fallback)=>{
    const raw=String(value||'').trim(),direct=parse(raw);if(direct)return direct;
    if(raw&&!raw.includes('var(')&&raw!=='transparent'&&view.CSS?.supports?.('color',raw)){
      const probe=host.ownerDocument.createElement('span');probe.style.display='none';probe.style.color=raw;host.append(probe);
      try{return parse(view.getComputedStyle(probe).color)||parse(fallback);}finally{probe.remove();}
    }
    return parse(fallback);
  };
  const lum=rgb=>rgb.map(c=>c/255).map(c=>c<=.04045?c/12.92:((c+.055)/1.055)**2.4).reduce((sum,c,i)=>sum+c*[.2126,.7152,.0722][i],0);
  const ratio=(a,b)=>(Math.max(lum(a),lum(b))+.05)/(Math.min(lum(a),lum(b))+.05);
  const hex=rgb=>'#'+rgb.map(c=>c.toString(16).padStart(2,'0')).join('');
  const adjusted=(original,background,minimum=4.5)=>{
    const backgrounds=Array.isArray(background[0])?background:[background];
    const worst=color=>Math.min(...backgrounds.map(bg=>ratio(color,bg)));
    const target=worst([0,0,0])>=worst([255,255,255])?0:255;let result=original;
    for(let step=1;worst(result)<minimum&&step<=20;step++) result=original.map(c=>Math.round(c+(target-c)*step*.05));
    return result;
  };
  const blend=(color,background,alpha)=>color.map((c,i)=>Math.round(c*alpha+background[i]*(1-alpha)));
  const composite=(value,background)=>{
    const raw=String(value||'').trim();
    const rgba=/^rgba\(\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*,\s*(0(?:\.\d+)?|\.\d+|1(?:\.0+)?)\s*\)$/i.exec(raw);
    if(rgba)return blend(rgba.slice(1,4).map(Number),background,Number(rgba[4]));
    return resolve(raw,hex(background));
  };
  const bg=resolve(styles.getPropertyValue('--ha-card-background')||styles.getPropertyValue('--card-background-color'),dark?'#1c1c1e':'#ffffff');
  const original=resolve(styles.getPropertyValue('--primary-color'),dark?'#818cf8':'#2563eb'),white=[255,255,255],ink=[15,23,42];
  const foreground=ratio(original,white)>=ratio(original,ink)?white:ink,target=foreground===white?0:255;let fill=original;
  for(let step=1;ratio(fill,foreground)<4.5&&step<=20;step++)fill=original.map(c=>Math.round(c+(target-c)*step*.05));
  const warn=adjusted(resolve(styles.getPropertyValue('--hat-warn-text'),dark?'#fab219':'#a16207'),bg);
  const crit=adjusted(resolve(styles.getPropertyValue('--hat-crit-text'),dark?'#f87171':'#b91c1c'),bg);
  const track=composite(styles.getPropertyValue('--divider-color')||'#dddddd',bg);
  const palette={warn:resolve(styles.getPropertyValue('--hat-warn'),'#fab219'),crit:resolve(styles.getPropertyValue('--hat-crit'),'#d03b3b')};
  const badgeColors={ok:parse('#22c55e'),warn:parse('#f59e0b'),crit:parse('#ef4444'),unknown:parse('#6b7280')};
  const badgeVars=Object.entries(badgeColors).map(([key,color])=>[`--vwm-badge-${key}`,hex(adjusted(color,blend(color,bg,32/255),5.2))]);
  const meterVars=Object.entries({...palette,normal:original}).map(([key,color])=>[`--vwm-meter-${key}`,hex(adjusted(color,track,3))]);
  const tipColor=parse('#3b82f6');
  const tip=adjusted(tipColor,[blend(tipColor,bg,.03),blend(tipColor,bg,.08)]);
  for(const [key,value] of [['--hat-primary-fill-computed',hex(fill)],['--hat-on-primary-computed',hex(foreground)],['--vwm-warn-text-computed',hex(warn)],['--vwm-crit-text-computed',hex(crit)],['--vwm-tip-text',hex(tip)],['--vwm-meter-track',hex(track)],...badgeVars,...meterVars])
    if(host.style.getPropertyValue(key)!==value)host.style.setProperty(key,value);
}

// Bundled shared/ha-tools-format.js (Energy canonical; no external resource needed).
// Localized presentation; raw values remain available to callers for details/export.
function createFormatUi(language = 'en', timeZone = 'UTC', preferences = {}) {
  const hourCycle = preferences.hourCycle || 'h23';
  // 12-hour clocks have no leading zero ("7:12 AM"); 24-hour keeps "07:12".
  const hour = hourCycle === 'h12' || hourCycle === 'h11' ? 'numeric' : '2-digit';
  const dateLanguage = preferences.dateLanguage || language;
  const stamp = value => typeof value === 'number' ? (Number.isFinite(value) ? value : NaN) : typeof value === 'string' && /^\d{4}-\d{2}-\d{2}T/.test(value) ? Date.parse(value) : NaN;
  const localized = (value, options, locale = language) => {
    const time = stamp(value);
    if (!Number.isFinite(time)) return null;
    try { return new Intl.DateTimeFormat(locale, {timeZone, ...options}).format(time); } catch (_) { return null; }
  };
  const clock = (value, withOffset = false) => localized(value, {hour, minute:'2-digit', hourCycle, ...(withOffset ? {timeZoneName:'shortOffset'} : {})});
  const date = (value, short = false) => localized(value, {day:'numeric', month:'short', ...(short ? {} : {year:'numeric'})}, dateLanguage);
  // The zone offset is shown only where two equal labels need it (a DST hour).
  const pointLabel = (value, withOffset = false) => localized(value, {year:'numeric', month:'short', day:'numeric', hour, minute:'2-digit', hourCycle, ...(withOffset ? {timeZoneName:'shortOffset'} : {})}, dateLanguage);
  const chartLabels = (values, resolution = 'hour') => {
    const showDate = resolution === 'day' || values.length > 1 && stamp(values.at(-1)) - stamp(values[0]) >= 86400000;
    const labels = values.map(value => resolution === 'day' ? date(value, true) : `${showDate ? date(value, true) + ' ' : ''}${clock(value)}`);
    const counts = new Map();
    for (const label of labels) counts.set(label, (counts.get(label) || 0) + 1);
    return labels.map((label, index) => counts.get(label) < 2 ? label : resolution === 'day' ? pointLabel(values[index], true)
      : `${showDate ? date(values[index], true) + ' ' : ''}${clock(values[index], true)}`);
  };
  // Compact 24-hour axis notation follows the display zone; full point labels
  // keep the user's clock/date preferences. Never move or discard measurements.
  const chartTicks = (values, resolution = 'hour') => {
    const labels = chartLabels(values, resolution);
    const shortHourly = resolution === 'hour' && values.length > 1 && stamp(values.at(-1)) - stamp(values[0]) <= 26 * 3600000;
    if (!shortHourly) return [...new Set([0, Math.floor((values.length-1)/2), values.length-1])]
      .filter(index => index >= 0 && index < values.length).map(index => ({index, label:labels[index]}));
    const parts = new Intl.DateTimeFormat('en-GB-u-nu-latn', {timeZone, hour:'2-digit', minute:'2-digit', hourCycle:'h23'});
    const ticks = [];
    values.forEach((value, index) => {
      const time = stamp(value);
      if (!Number.isFinite(time)) return;
      const fields = Object.fromEntries(parts.formatToParts(time).map(part => [part.type, part.value]));
      if (Number(fields.hour) % 3 !== 0) return;
      const label = localized(value, {hour:'2-digit', ...(fields.minute === '00' ? {} : {minute:'2-digit'}), hourCycle:'h23'});
      ticks.push({index, label});
    });
    if (!ticks.length) return values.length ? [{index:0, label:labels[0]}] : [];
    const counts = new Map();
    for (const tick of ticks) counts.set(tick.label, (counts.get(tick.label) || 0) + 1);
    return ticks.map(tick => counts.get(tick.label) === 1 ? tick : {...tick, label:clock(values[tick.index], true)});
  };
  // Numbers follow the profile's number format (5.17.0), words the language.
  const numberLocale = preferences.numberLocale || language;
  const key = JSON.stringify([language, timeZone, hourCycle, dateLanguage, numberLocale]);
  const numbers = new Intl.NumberFormat(numberLocale);
  const plurals = new Intl.PluralRules(language);
  const count = (value, forms) => `${numbers.format(value)} ${forms[plurals.select(value)] || forms.other}`;
  // The one date-and-time format of the card: HA profile language, time zone
  // and 12/24-hour clock (12-hour without a leading zero), no seconds.
  // Short form: the same month-name date without the year when it is the
  // current year ("Dec 6, 05:35"), never a numeric date such as 12/6/26.
  const yearOf = time => new Intl.DateTimeFormat('en-u-nu-latn', {timeZone, year:'numeric'}).format(time);
  const dateTime = (value, short = false) => {
    const time = typeof value === 'number' ? (value > 0 ? value : NaN) : stamp(value);
    if (!Number.isFinite(time)) return null;
    try {
      if (short) {
        return new Intl.DateTimeFormat(dateLanguage, {timeZone, month:'short', day:'numeric', ...(yearOf(time) === yearOf(Date.now()) ? {} : {year:'numeric'}),
          hour, minute:'2-digit', hourCycle}).format(new Date(time));
      }
      return new Intl.DateTimeFormat(dateLanguage, {timeZone, dateStyle:'medium', timeStyle:'short', hourCycle}).format(new Date(time));
    }
    catch (_) { return null; }
  };
  const range = (from, to) => {
    const first = Date.parse(from), last = Date.parse(to);
    if (!Number.isFinite(first) || !Number.isFinite(last) || last < first) return null;
    try {
      const day = new Intl.DateTimeFormat(dateLanguage, {timeZone, dateStyle:'medium'});
      const clock = new Intl.DateTimeFormat(language, {timeZone, hour, minute:'2-digit', hourCycle});
      return day.format(first) === day.format(last)
        ? `${day.format(first)} (${clock.format(first)}–${clock.format(last)})`
        : `${dateTime(from)} – ${dateTime(to)}`;
    } catch (_) { return null; }
  };
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const periodMarkup = ({start, end, label, source, measured, expected, unit, details = '', sourceTimeZone = ''}) => {
    const local = range(start, end);
    if (!local) return '';
    const coverage = typeof measured === 'number' && Number.isFinite(measured) && typeof expected === 'number' && Number.isFinite(expected)
      ? `${numbers.format(measured)}/${numbers.format(expected)} ${unit}` : '';
    const pl = String(language).startsWith('pl');
    return `<div class="energy-period-v4" style="overflow-wrap:break-word"><p data-energy-period-summary>${[source, label, local, coverage, timeZone].filter(Boolean).map(escape).join(' · ')}</p><details data-energy-period-details data-energy-period-key="${escape(start + '|' + end)}"><summary style="min-height:44px;box-sizing:border-box;padding:12px 0;display:list-item;list-style-position:inside;cursor:pointer">${pl ? 'Źródło i szczegóły czasu' : 'Source and time details'}</summary><p>${escape(details)}</p>${sourceTimeZone && sourceTimeZone !== timeZone ? `<p>${escape(pl ? 'Strefa pomiarów i granic okresu' : 'Measurement calendar time zone')}: ${escape(sourceTimeZone)}</p>` : ''}<p>UTC: ${escape(start)} — ${escape(end)}</p></details></div>`;
  };
  const capturePeriods = (root, previous, current) => {
    if (!previous || ['epoch','connection','user'].some(key => previous[key] !== current[key])) return [];
    return [...root.querySelectorAll('[data-energy-period-key]')].map(element => ({
      key:element.dataset.energyPeriodKey, open:element.open, focused:root.activeElement === element.querySelector('summary')
    }));
  };
  const restorePeriods = (root, records) => {
    for (const element of root.querySelectorAll('[data-energy-period-key]')) {
      const record = records.find(row => row.key === element.dataset.energyPeriodKey);
      if (!record) continue;
      element.open = record.open;
      if (record.focused) element.querySelector('summary')?.focus({preventScroll:true});
    }
  };
  return {timeZone, key, clock, date, pointLabel, chartLabels, chartTicks, number:(value, options)=>options ? new Intl.NumberFormat(numberLocale, options).format(value) : numbers.format(value), count, dateTime, range, periodMarkup, capturePeriods, restorePeriods};
}
// Presentation follows the HA profile; measurement and tariff calendars remain separate.
createFormatUi.forHass = hass => {
  const locale = hass?.locale || {};
  const systemLanguage = typeof navigator !== 'undefined' ? navigator.language : undefined;
  const language = locale.language || hass?.language || systemLanguage || 'en';
  const validZone = value => {
    if (typeof value !== 'string' || !(value === 'UTC' || value.includes('/')) || /^[+-]/.test(value)) return null;
    try { new Intl.DateTimeFormat('en', {timeZone:value}).format(0); return value; } catch (_) { return null; }
  };
  let systemZone;
  try { systemZone = validZone(Intl.DateTimeFormat().resolvedOptions().timeZone); } catch (_) {}
  const serverZone = validZone(hass?.config?.time_zone);
  const timeZone = (locale.time_zone === 'server' ? serverZone : systemZone) || serverZone || 'UTC';
  const clockLanguage = locale.time_format === 'system' ? systemLanguage || language : language;
  const hourCycle = locale.time_format === '12' ? 'h12' : locale.time_format === '24' ? 'h23'
    : new Intl.DateTimeFormat(clockLanguage, {hour:'numeric'}).resolvedOptions().hourCycle;
  const numberFormat = locale.number_format;
  const numberLocale = numberFormat && numberFormat !== 'language' && numberFormat !== 'none' ? _vwmNumberLocale(hass, language) : language;
  return createFormatUi(language, timeZone, {hourCycle, numberLocale, dateLanguage:locale.date_format === 'system' ? systemLanguage || language : language});
};
// Node tests use the canonical factory; vendored cards keep it local.
if (typeof module !== 'undefined') module.exports = {createFormatUi};



// Provenance: ha-tools-shared shared/ha-tools-card-layout.js 1.0.4 SHA256 d20f816edec8c73720bcc5c4726f1997be417d1387d1d00f165248f4156010bd
// HA_CARD_LAYOUT_START
// HA Tools card layout DB1 1.0.4 (ha-tools-shared shared/ha-tools-card-layout.js):
// variants, sections grid, appearance, tap/hold/double actions, small-card
// summary rendering, full-card dialog, ha-form editor schema and guarded
// registration. Vendored inside each consumer's closure, never a window API.
//
// Contract for consumers (one card):
//   const L = createCardLayoutV1();
//   setConfig(raw)      { this._raw = raw; this._layout = L.normalizeCardLayoutConfig(raw, SPEC); }
//   getGridOptions()    { return L.cardGridOptions(this._layout, SPEC); }
//   getCardSize()       { return L.cardSize(this._layout, SPEC); }
//   render small        root.innerHTML = `<style>${L.layoutCss}</style>` +
//                         L.renderSummary(this._layout, SPEC.summary(hass, this._layout), esc);
//                       L.bindCardActions(root.querySelector('[data-hat-open]'), {
//                         tap: () => L.fireTapAction(this, L.tapAction(this._layout), {tagName, config: L.fullConfigFor(this._raw), hass}),
//                         hold: ..., doubleTap: ... });
//   full card         reads showTitle(config): false inside the full-card dialog, where
//                       only the card's own title text is hidden (actions, status stay).
//   `variant` absent (normalized.variant === null) means the tool's own legacy
//   rendering and SPEC.fullGrid: existing YAML must render exactly as before.
//   Persist the raw config; the normalized object is runtime-only.
//
// State colours (1.0.4, one rule for the portfolio): ok and idle colour only
// the icon. warn and error also tint the card background with the theme's
// --warning-color / --error-color at STATE_TINT % over the card background
// (a translucent layer, so `flat` tints whatever is behind it the same way);
// text on a tinted card keeps >= 4.5:1 in HA's light and dark themes.
// accent: theme opts out (theme colour instead of state colour). Themes and
// card-mod override the layer with --ha-tools-warn-tint / --ha-tools-error-tint.
// Tools must not add their own state background on top of it.
// Compact (1.0.4): its height does not depend on width or the user's role.
// Every line is one line with an ellipsis and its full text in `title`;
// action buttons never wrap; when quick actions are configured but none is
// offered to this user (e.g. administrator-only actions for a household
// member) the empty action row keeps its height. The one exception is a
// notice (summary.notice, e.g. a missing entity): it wraps below the lines,
// because a warning cut by an ellipsis hides what to do.
// Missing entities (1.0.4): entityRefs / missingEntities / missingEntityNotice
// name an entity of the card's own YAML that no longer exists, with the
// editor's label of its field (never the raw key such as `tap_entity`).
function createCardLayoutV1() {
  // Not named VERSION: frontend publish checks take a plugin's own version from
  // a version constant of that name in the asset, and this module is vendored into plugins.
  const LAYOUT_VERSION = '1.0.4';
  const VARIANTS = ['button', 'tile', 'compact', 'full'];
  const TAP_KINDS = ['full', 'more-info', 'navigate'];
  const GESTURE_KINDS = ['none', 'full', 'more-info', 'navigate'];
  const APPEARANCES = ['card', 'flat', 'pill'];
  const ACCENTS = ['state', 'theme'];
  const STATES = ['ok', 'warn', 'error', 'idle'];
  const BOOLEANS = ['show_header', 'show_help', 'show_support', 'show_icon', 'show_name', 'show_state'];
  const MAX_QUICK_ACTIONS = 3;
  const BASE_DEFAULTS = {show_header:true, show_help:true, show_support:true, show_icon:true, show_name:true,
    show_state:true, appearance:'card', accent:'state', tap_target:'full', hold_action:'none', double_tap_action:'none'};
  const GRID = {
    button: {columns:6, rows:1, min_columns:3, min_rows:1, max_rows:1},
    tile: {columns:6, rows:1, min_columns:3, min_rows:1, max_rows:2},
    compact: {columns:12, rows:'auto', min_rows:2, min_columns:6},
  };
  const DEFAULT_FULL_GRID = {columns:12, min_rows:3, min_columns:6};
  // Shared by layoutCss and estimateRows: every text line is nowrap+ellipsis
  // and actions never wrap, so heights do not depend on the card width.
  const METRICS = {row:56, gap:8, pad:8, icon:36, line:20, small:16, action:36, lineGap:4};
  // Button and tile wider than 140 px follow Bubble Card's button (measured on
  // a live dashboard): 42 px icon circle, 24 px glyph, 10 px to the text, 13/18
  // name, 12/18 state at 70 % opacity, 16 px after the text.
  const BUTTON = {icon:42, glyph:24, textGap:10, name:13, state:12, line:18, end:16, stateOpacity:0.7};
  // Background tint of warn and error cards, in % of the state colour.
  const STATE_TINT = 16;
  const ENTITY_ID = /^[a-z0-9_]+\.[a-z0-9_]+$/;
  const ICON = /^[a-z0-9-]+:[a-z0-9-]+$/;
  const own = (object, key) => Object.prototype.hasOwnProperty.call(object, key);
  const copy = value => Array.isArray(value) ? value.map(copy) : value && typeof value === 'object' ? Object.fromEntries(Object.entries(value).map(([k, v]) => [k, copy(v)])) : value;
  const label = (value, language) => {
    if (value && typeof value === 'object') return String(String(language).startsWith('pl') ? value.pl ?? value.en ?? '' : value.en ?? value.pl ?? '');
    return value == null ? '' : String(value);
  };
  const validPath = value => typeof value === 'string' && value.length <= 512 && /^\/(?!\/)[^\s\\\u0000-\u001f\u007f]*$/.test(value);

  // ---- spec ---------------------------------------------------------------
  function checkSpec(spec = {}) {
    if (!spec || typeof spec !== 'object') throw new TypeError('card layout spec must be an object');
    const tabs = spec.tabs || [];
    if (!Array.isArray(tabs) || new Set(tabs).size !== tabs.length || tabs.some(id => typeof id !== 'string' || !id)) throw new TypeError('spec.tabs must be unique tab ids');
    if (spec.defaultTab !== undefined && !tabs.includes(spec.defaultTab)) throw new TypeError('spec.defaultTab must be one of spec.tabs');
    const variants = spec.variants || VARIANTS;
    if (!Array.isArray(variants) || !variants.length || variants.some(v => !VARIANTS.includes(v))) throw new TypeError('spec.variants must be a subset of ' + VARIANTS.join(', '));
    const quick = spec.quickActions || [];
    if (!Array.isArray(quick) || new Set(quick.map(a => a?.id)).size !== quick.length || quick.some(a => typeof a?.id !== 'string' || !a.id)) throw new TypeError('spec.quickActions must have unique ids');
    for (const [key, scope] of Object.entries(spec.scope || {})) {
      if (!['entity', 'area', 'select', 'text'].includes(scope?.selector)) throw new TypeError(`spec.scope.${key}.selector must be entity / area / select / text`);
      if (scope.selector === 'select' && !Array.isArray(scope.options)) throw new TypeError(`spec.scope.${key}.options must be a list`);
    }
    return {tabs, variants, quick, defaults:{...BASE_DEFAULTS, ...(spec.defaults || {})}, lenient:new Set(spec.lenientKeys || [])};
  }
  const defaultQuickActions = s => s.quick.filter(a => a.default === true).map(a => a.id).slice(0, MAX_QUICK_ACTIONS);
  const defaultTabFor = (spec, visible) => spec.defaultTab !== undefined && visible.includes(spec.defaultTab) ? spec.defaultTab : visible[0];

  // ---- normalization ------------------------------------------------------
  // Throws only for keys this module introduces. Keys listed in
  // spec.lenientKeys existed in the tool before DB1: an invalid value falls
  // back to the default exactly as the tool tolerated it. `title` never throws.
  function normalizeCardLayoutConfig(config, spec = {}) {
    if (config === undefined) config = {};
    if (!config || typeof config !== 'object' || Array.isArray(config)) throw new Error('Invalid configuration: expected an object');
    const s = checkSpec(spec);
    const out = {...config};
    const fail = (key, message) => { if (!s.lenient.has(key)) throw new Error(`${key}: ${message}`); return undefined; };
    const given = key => own(config, key) && config[key] !== undefined;

    // Variant. compact:true is the legacy flag; spec.legacyCompact keeps the
    // tool's old compact rendering (variant stays null, config.compact passes through).
    let variant = null;
    if (given('variant')) {
      variant = s.variants.includes(config.variant) ? config.variant : fail('variant', `expected one of ${s.variants.join(' / ')}`) ?? null;
    } else if (config.compact === true && !spec.legacyCompact && s.variants.includes('compact')) variant = 'compact';
    out.variant = variant;

    for (const key of BOOLEANS) out[key] = given(key) ? (typeof config[key] === 'boolean' ? config[key] : fail(key, 'expected true or false') ?? s.defaults[key]) : s.defaults[key];
    out.appearance = given('appearance') ? (APPEARANCES.includes(config.appearance) ? config.appearance : fail('appearance', 'expected card / flat / pill') ?? s.defaults.appearance) : s.defaults.appearance;
    out.accent = given('accent') ? (ACCENTS.includes(config.accent) ? config.accent : fail('accent', 'expected state / theme') ?? s.defaults.accent) : s.defaults.accent;
    if (given('icon') && !(typeof config.icon === 'string' && ICON.test(config.icon))) { fail('icon', 'expected an icon such as mdi:shield'); delete out.icon; }
    if (given('name') && typeof config.name !== 'string') { fail('name', 'expected text'); delete out.name; }
    if (given('title') && typeof config.title !== 'string' && typeof config.title !== 'number') delete out.title;

    // Entity and path used by tap/hold/double. spec.entityKey names a legacy
    // key (EO: `entity`) read when tap_entity is absent.
    const entity = given('tap_entity') ? config.tap_entity : spec.entityKey && given(spec.entityKey) ? config[spec.entityKey] : undefined;
    out.tap_entity = null;
    if (entity !== undefined) {
      if (typeof entity === 'string' && ENTITY_ID.test(entity)) out.tap_entity = entity;
      else if (given('tap_entity')) fail('tap_entity', 'expected an entity id such as sensor.example');
    }
    out.navigation_path = null;
    if (given('navigation_path')) {
      if (validPath(config.navigation_path)) out.navigation_path = config.navigation_path;
      else fail('navigation_path', 'expected a Home Assistant path starting with a single /');
    }
    const gesture = (key, kinds) => {
      if (!given(key)) return s.defaults[key];
      let value = config[key];
      if (typeof value === 'string' && value.startsWith('/') && kinds === TAP_KINDS) {
        // DH/Baby shipped `tap_target: /panel` before DB1.
        return validPath(value) ? {action:'navigate', navigation_path:value} : fail(key, 'path must start with a single /') ?? s.defaults[key];
      }
      if (typeof value === 'string' && spec.tapAliases && own(spec.tapAliases, value)) value = spec.tapAliases[value];
      if (typeof value === 'string') return kinds.includes(value) ? value : fail(key, `expected one of ${kinds.join(' / ')}`) ?? s.defaults[key];
      if (value && typeof value === 'object' && !Array.isArray(value) && kinds.includes(value.action)) {
        if (value.entity !== undefined && !(typeof value.entity === 'string' && ENTITY_ID.test(value.entity))) return fail(key, 'entity must be an entity id') ?? s.defaults[key];
        if (value.navigation_path !== undefined && !validPath(value.navigation_path)) return fail(key, 'navigation_path must start with a single /') ?? s.defaults[key];
        return {...value};
      }
      return fail(key, `expected one of ${kinds.join(' / ')}`) ?? s.defaults[key];
    };
    out.tap_target = gesture('tap_target', TAP_KINDS);
    out.hold_action = gesture('hold_action', GESTURE_KINDS);
    out.double_tap_action = gesture('double_tap_action', GESTURE_KINDS);
    for (const key of ['tap_target', 'hold_action', 'double_tap_action']) {
      const kind = typeof out[key] === 'string' ? out[key] : out[key].action;
      if (kind === 'more-info' && !(out[key].entity || out.tap_entity)) fail(key, 'more-info needs tap_entity');
      if (kind === 'navigate' && !(out[key].navigation_path || out.navigation_path)) fail(key, 'navigate needs navigation_path');
    }

    // Tabs exist only for tools that declare them; otherwise the keys pass through.
    if (s.tabs.length) {
      let visible = s.tabs;
      if (given('tabs')) {
        const tabs = config.tabs;
        if (Array.isArray(tabs) && tabs.length && new Set(tabs).size === tabs.length && tabs.every(id => s.tabs.includes(id))) visible = [...tabs];
        else fail('tabs', `expected a non-empty list of unique tabs from ${s.tabs.join(', ')}`);
      }
      out.tabs = visible;
      out.default_tab = defaultTabFor(spec, visible);
      if (given('default_tab')) {
        if (visible.includes(config.default_tab)) out.default_tab = config.default_tab;
        else fail('default_tab', `must be one of the visible tabs (${visible.join(', ')})`);
      }
    }

    if (s.quick.length) {
      out.quick_actions = defaultQuickActions(s);
      if (given('quick_actions')) {
        const ids = config.quick_actions, known = s.quick.map(a => a.id);
        if (Array.isArray(ids) && ids.length <= MAX_QUICK_ACTIONS && new Set(ids).size === ids.length && ids.every(id => known.includes(id))) out.quick_actions = [...ids];
        else fail('quick_actions', `expected up to ${MAX_QUICK_ACTIONS} unique actions from ${known.join(', ')}`);
      }
    }

    for (const [key, scope] of Object.entries(spec.scope || {})) {
      if (!given(key)) continue;
      const value = config[key], list = Array.isArray(value) ? value : [value];
      const ok = (scope.multiple ? Array.isArray(value) : !Array.isArray(value)) && list.every(item =>
        scope.selector === 'entity' ? typeof item === 'string' && ENTITY_ID.test(item) && (!scope.domain || item.startsWith(scope.domain + '.'))
          : scope.selector === 'select' ? scope.options.some(option => (option?.value ?? option) === item)
            : typeof item === 'string' && item.length > 0);
      // A lenient (pre-DB1) scope key keeps the tool's own handling of its value.
      if (!ok) fail(key, `invalid ${scope.selector}${scope.multiple ? ' list' : ''}`);
    }
    return out;
  }

  // ---- grid ---------------------------------------------------------------
  function cardGridOptions(normalized, spec = {}, state = {}) {
    const variant = normalized?.variant ?? null;
    if (state.expanded !== true && GRID[variant]) return {...GRID[variant]};
    if (variant === null && normalized?.compact === true && spec.legacyCompact?.grid) return {...spec.legacyCompact.grid};
    return {...(spec.fullGrid || DEFAULT_FULL_GRID)};
  }
  function cardSize(normalized, spec = {}, state = {}) {
    const variant = normalized?.variant ?? null;
    if (state.expanded !== true && (variant === 'button' || variant === 'tile')) return 1;
    if (state.expanded !== true && variant === 'compact') return spec.compactCardSize ?? 3;
    if (variant === null && normalized?.compact === true && spec.legacyCompact?.cardSize) return spec.legacyCompact.cardSize;
    return spec.fullCardSize ?? 6;
  }
  // Rows the small variant needs in a sections grid (56 px rows, 8 px gaps).
  function estimateRows(variant, shape = {}) {
    const m = METRICS;
    let height;
    if (variant === 'button' || variant === 'tile') height = m.row;
    else if (variant === 'compact') {
      height = m.pad * 2 + m.icon;
      if (shape.secondary) height += m.lineGap + m.line;
      if (Math.min(shape.actions || 0, MAX_QUICK_ACTIONS) > 0) height += m.lineGap + m.action;
    } else return null;
    return Math.max(1, Math.ceil((height + m.gap) / (m.row + m.gap)));
  }

  // ---- actions ------------------------------------------------------------
  // Descriptor: {kind:'open-full'|'more-info'|'navigate'|'none', entityId?, path?}
  function tapAction(normalized, which = 'tap') {
    const key = which === 'hold' ? 'hold_action' : which === 'double_tap' ? 'double_tap_action' : 'tap_target';
    const value = normalized?.[key] ?? (key === 'tap_target' ? 'full' : 'none');
    const kind = typeof value === 'string' ? value : value?.action;
    if (kind === 'more-info') {
      const entityId = value?.entity || normalized.tap_entity;
      return entityId ? {kind:'more-info', entityId} : {kind:'none'};
    }
    if (kind === 'navigate') {
      const path = value?.navigation_path || normalized.navigation_path;
      return validPath(path) ? {kind:'navigate', path} : {kind:'none'};
    }
    if (kind === 'full') return {kind:'open-full'};
    return {kind:'none'};
  }
  // Dispatches HA's own frontend events; never calls services. Returns true
  // when handled. 'open-full' needs fullCard = {tagName, config, hass?, title?, language?};
  // the dialog title is the small card's name, title or tool name (displayNameFor).
  function fireTapAction(host, descriptor, fullCard) {
    const win = host?.ownerDocument?.defaultView || (typeof window !== 'undefined' ? window : null);
    if (!win || !descriptor) return false;
    const Custom = win.CustomEvent || (typeof CustomEvent !== 'undefined' ? CustomEvent : null);
    if (descriptor.kind === 'more-info' && typeof descriptor.entityId === 'string' && ENTITY_ID.test(descriptor.entityId)) {
      host.dispatchEvent(new Custom('hass-more-info', {detail:{entityId:descriptor.entityId}, bubbles:true, composed:true}));
      return true;
    }
    if (descriptor.kind === 'navigate' && validPath(descriptor.path)) {
      win.history.pushState(null, '', descriptor.path);
      win.dispatchEvent(new Custom('location-changed', {detail:{replace:false}}));
      return true;
    }
    if (descriptor.kind === 'open-full' && fullCard?.tagName) return !!openFullCardDialog(host, fullCard.tagName, fullCard.config, fullCard);
    return false;
  }
  // Pointer, click and keyboard (Enter/Space) on the [data-hat-open] element.
  // Without a doubleTap handler a tap fires immediately.
  function bindCardActions(element, handlers = {}, options = {}) {
    const holdMs = options.holdMs ?? 500, doubleMs = options.doubleMs ?? 250;
    let holdTimer = null, tapTimer = null, held = false;
    const clearHold = () => { if (holdTimer !== null) clearTimeout(holdTimer); holdTimer = null; };
    const tap = () => {
      if (!handlers.doubleTap) { handlers.tap?.(); return; }
      if (tapTimer !== null) { clearTimeout(tapTimer); tapTimer = null; handlers.doubleTap(); return; }
      tapTimer = setTimeout(() => { tapTimer = null; handlers.tap?.(); }, doubleMs);
    };
    const down = event => {
      if (!handlers.hold || (event.button !== undefined && event.button !== 0)) return;
      held = false; clearHold();
      holdTimer = setTimeout(() => { holdTimer = null; held = true; handlers.hold(); }, holdMs);
    };
    const click = event => { clearHold(); if (held) { held = false; event.preventDefault?.(); return; } tap(); };
    const key = event => {
      if (event.repeat || (event.key !== 'Enter' && event.key !== ' ')) return;
      event.preventDefault?.(); handlers.tap?.();
    };
    const menu = event => { if (handlers.hold) event.preventDefault?.(); };
    const listeners = [['pointerdown', down], ['pointerup', clearHold], ['pointercancel', clearHold], ['pointerleave', clearHold], ['click', click], ['keydown', key], ['contextmenu', menu]];
    for (const [type, fn] of listeners) element.addEventListener(type, fn);
    return () => { clearHold(); if (tapTimer !== null) clearTimeout(tapTimer); tapTimer = null; for (const [type, fn] of listeners) element.removeEventListener(type, fn); };
  }
  // The config given to the full card inside the dialog: same tool settings,
  // full layout, no small-card keys (prevents a dialog opening a dialog).
  // The dialog header already shows the title, so show_title: false asks the
  // card to hide only its own title text; its header actions and status stay.
  // show_header is never set here: an explicit value in the YAML passes through.
  // A card that ignores show_title shows the title twice, which is harmless.
  function fullConfigFor(config = {}) {
    const out = copy(config);
    for (const key of ['compact', 'tap_target', 'tap_entity', 'navigation_path', 'hold_action', 'double_tap_action', 'appearance', 'accent', 'show_icon', 'show_name', 'show_state', 'icon', 'name', 'quick_actions']) delete out[key];
    out.variant = 'full';
    out.show_title = config?.show_title === true;
    return out;
  }
  // Whether a card shows its own title text (false only for show_title: false).
  const showTitle = config => config?.show_title !== false;
  // The full-card dialog title of a small card: its `name`, then its `title`,
  // then the tool's name, as renderSummary writes it on the [data-hat-open]
  // element; '' when absent.
  function displayNameFor(host) {
    const el = host?.shadowRoot?.querySelector?.('[data-hat-open][data-hat-name]');
    return el ? el.getAttribute('data-hat-name') || '' : '';
  }

  // ---- full card dialog ---------------------------------------------------
  const DIALOG_TAG = 'ha-tools-full-card-dialog-v1';
  // Behaviour revision of the dialog element. A window defines the element
  // once; when an older bundle defined it first, this copy uses its own tag
  // (DIALOG_TAG-r<revision>) instead of the older behaviour.
  const DIALOG_REVISION = 2;
  const DIALOG_CSS = `:host{position:fixed;inset:0;z-index:8;pointer-events:none}
dialog{pointer-events:auto;box-sizing:border-box;inline-size:min(calc(100vw - 32px),960px);max-inline-size:none;max-block-size:calc(100dvh - 32px);padding:0;border:var(--ha-card-border-width,1px) solid var(--ha-card-border-color,var(--divider-color,#e0e0e0));border-radius:var(--ha-dialog-border-radius,var(--ha-card-border-radius,12px));background:var(--ha-dialog-surface-background,var(--card-background-color,#fff));color:var(--primary-text-color,#212121);overflow:hidden;display:flex;flex-direction:column}
dialog:not([open]){display:none}
dialog::backdrop{background:var(--ha-dialog-scrim-color,var(--dialog-backdrop-color,rgba(0,0,0,.32)))}
header{display:flex;align-items:center;gap:8px;padding:8px 8px 8px 16px;border-block-end:1px solid var(--divider-color,#e0e0e0)}
h2{flex:1;min-inline-size:0;margin:0;font-size:18px;line-height:24px;font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
button{display:grid;place-items:center;inline-size:44px;block-size:44px;padding:0;border:0;border-radius:50%;background:transparent;color:inherit;font:inherit;cursor:pointer}
button:focus-visible{outline:2px solid var(--primary-color,#03a9f4);outline-offset:2px}
.body{overflow:auto;overscroll-behavior:contain;padding:8px;min-block-size:0}
[data-hat-guard]{position:absolute;inline-size:1px;block-size:1px;overflow:hidden;opacity:0}
@media (max-width:599px){dialog{inline-size:100vw;block-size:100dvh;max-block-size:100dvh;margin:0;border:0;border-radius:0}}`;
  // Sequential focus order of a subtree, across open shadow roots and slots
  // (flat tree order). Hidden, disabled and inert elements are skipped.
  function tabbableElements(root) {
    const out = [];
    const visible = el => typeof el.checkVisibility === 'function' ? el.checkVisibility({visibilityProperty:true, checkVisibilityCSS:true}) : el.getClientRects?.().length > 0;
    const tabbable = el => el.tabIndex >= 0 && el.disabled !== true && !el.matches?.(':disabled') && !el.inert && !el.hasAttribute?.('data-hat-guard') && visible(el);
    const children = node => {
      if (node.shadowRoot) return [...node.shadowRoot.children];
      if (node.localName === 'slot' && typeof node.assignedElements === 'function') {
        const assigned = node.assignedElements({flatten:true});
        if (assigned.length) return assigned;
      }
      return [...(node.children || [])];
    };
    const visit = node => { for (const el of children(node)) { if (el.inert) continue; if (tabbable(el)) out.push(el); visit(el); } };
    visit(root);
    return out;
  }
  // Where Tab / Shift+Tab must move focus so it never leaves the modal dialog;
  // null lets the browser move it. `inside` = focus is in the dialog,
  // `active` = the deepest focused element, `list` = tabbableElements(dialog).
  function tabTrapTarget({shift = false, inside = true, active = null, list = []} = {}) {
    if (!list.length) return null;
    const first = list[0], last = list[list.length - 1];
    if (!inside) return shift ? last : first;
    if (!shift && active === last) return first;
    if (shift && active === first) return last;
    return null;
  }
  // Where focus goes when the dialog closes: the opener while it is still in
  // the page; after the small card re-rendered (opener replaced), the
  // [data-hat-open] element of the same card, then the card itself.
  function returnTarget(opener, host) {
    if (opener?.isConnected) return opener;
    if (!host?.isConnected) return null;
    const open = host.shadowRoot?.querySelector?.('[data-hat-open]');
    return open?.isConnected ? open : host;
  }
  // Focused elements from the document down through open shadow roots.
  function activeChain(doc) {
    const chain = [];
    for (let a = doc.activeElement; a; a = a.shadowRoot?.activeElement) chain.push(a);
    return chain;
  }
  // True when `el` sits inside an open modal <dialog> other than `own`.
  function inOtherModal(el, own) {
    for (let n = el; n; n = n.parentNode || n.host) if (n !== own && n.localName === 'dialog' && n.matches?.(':modal')) return true;
    return false;
  }
  // Defined once per window, whichever bundle loads first.
  function defineFullCardDialog(win) {
    const existing = win.customElements.get(DIALOG_TAG);
    if (existing && (existing.haToolsRevision || 0) >= DIALOG_REVISION) return DIALOG_TAG;
    const tag = existing ? `${DIALOG_TAG}-r${DIALOG_REVISION}` : DIALOG_TAG;
    if (win.customElements.get(tag)) return tag;
    win.customElements.define(tag, class extends win.HTMLElement {
      static get haToolsRevision() { return DIALOG_REVISION; }
      open({tagName, config, hass, title, language, opener, host}) {
        const doc = this.ownerDocument, view = doc.defaultView, pl = String(language || '').startsWith('pl');
        const root = this.shadowRoot || this.attachShadow({mode:'open'});
        root.innerHTML = `<style>${DIALOG_CSS}</style><dialog aria-labelledby="t" aria-modal="true"><header><h2 id="t"></h2><button type="button" data-close autofocus><ha-icon icon="mdi:close" aria-hidden="true"></ha-icon></button></header><div class="body"></div><span data-hat-guard tabindex="0" aria-hidden="true"></span></dialog>`;
        root.querySelector('h2').textContent = title ? String(title) : '';
        const close = root.querySelector('[data-close]');
        close.setAttribute('aria-label', pl ? 'Zamknij' : 'Close');
        const card = doc.createElement(tagName);
        card.setConfig(copy(config || {}));
        if (hass) card.hass = hass;
        root.querySelector('.body').append(card);
        this._card = card; this._opener = opener || null; this._host = host || null;
        this._id = Math.random().toString(36).slice(2);
        this._popstate = () => { if (view.history.state?.haToolsFullCard !== this._id) this.close(true); };
        const dialog = root.querySelector('dialog');
        dialog.addEventListener('cancel', event => { event.preventDefault(); this.close(); });
        close.addEventListener('click', () => this.close());
        // Focus trap: Tab after the last control and Shift+Tab before the close
        // button wrap around, so focus never reaches the page or browser chrome.
        // A dialog Home Assistant opens on top (more-info from a row in the
        // full card) keeps its own focus; ours resumes when it closes.
        this._keydown = event => {
          if (event.key !== 'Tab' || event.altKey || event.ctrlKey || event.metaKey) return;
          const chain = activeChain(doc), active = chain[chain.length - 1] || null, inside = chain.includes(this);
          if (!inside && inOtherModal(active, dialog)) return;
          const target = tabTrapTarget({shift:event.shiftKey, inside, active, list:tabbableElements(dialog)});
          if (target) { event.preventDefault(); target.focus(); }
        };
        this._lastFocus = null;
        dialog.addEventListener('focusin', event => { this._lastFocus = event.composedPath()[0] || null; });
        this._dialogClosed = () => setTimeout(() => {
          if (!this._id) return;
          const chain = activeChain(doc), active = chain[chain.length - 1] || null;
          if (chain.includes(this) || inOtherModal(active, dialog)) return;
          (this._lastFocus?.isConnected ? this._lastFocus : close).focus({preventScroll:true});
        }, 0);
        // Navigation from inside the full card leaves the dialog behind.
        this._href = view.location.href;
        this._location = () => { if (view.location.href !== this._href) this.close(true); };
        root.querySelector('[data-hat-guard]').addEventListener('focus', () => close.focus());
        doc.addEventListener('keydown', this._keydown, true);
        view.history.pushState({...(view.history.state || {}), haToolsFullCard:this._id}, '', view.location.href);
        view.addEventListener('popstate', this._popstate);
        view.addEventListener('location-changed', this._location);
        view.addEventListener('dialog-closed', this._dialogClosed);
        dialog.showModal();
        this._setBackground(true);
        if (root.activeElement !== close) close.focus();
        return this;
      }
      // The page behind the modal is inert and hidden from assistive technology
      // while it is open; only what this dialog changed is restored. Mounted in
      // Home Assistant's root, that is the branch holding the page and the
      // opener plus the other body children; HA's own dialogs mounted beside
      // it stay usable, so more-info opened from the full card works.
      _backgroundTargets() {
        const doc = this.ownerDocument, mount = this.parentNode;
        const skip = el => el === this || el.inert || ['script', 'style', 'link', 'template', 'meta'].includes(el.localName);
        if (!mount || mount === doc.body) return [...doc.body.children].filter(el => !skip(el));
        let branch = null;
        for (let n = this._opener; n; n = n.parentNode || n.host) if (n.parentNode === mount) { branch = n; break; }
        return [...[...mount.children].filter(el => !skip(el) && (el === branch || el.localName === 'home-assistant-main')),
          ...[...doc.body.children].filter(el => el !== mount.host && !skip(el))];
      }
      _setBackground(hidden) {
        if (hidden) {
          this._background = [];
          for (const el of this._backgroundTargets()) {
            this._background.push([el, el.getAttribute('aria-hidden')]);
            el.inert = true; el.setAttribute('aria-hidden', 'true');
          }
          return;
        }
        for (const [el, aria] of this._background || []) {
          el.inert = false;
          if (aria === null) el.removeAttribute('aria-hidden'); else el.setAttribute('aria-hidden', aria);
        }
        this._background = [];
      }
      set hass(value) { if (this._card) this._card.hass = value; }
      get card() { return this._card || null; }
      disconnectedCallback() { if (this._id) this.close(true); }
      close(fromHistory = false) {
        if (!this._id) return;
        const doc = this.ownerDocument, view = doc.defaultView, id = this._id;
        this._id = null;
        view.removeEventListener('popstate', this._popstate);
        view.removeEventListener('location-changed', this._location);
        view.removeEventListener('dialog-closed', this._dialogClosed);
        doc.removeEventListener('keydown', this._keydown, true);
        this._setBackground(false);
        this.shadowRoot?.querySelector('dialog')?.close();
        if (!fromHistory && view.history.state?.haToolsFullCard === id) view.history.back();
        this.remove();
        returnTarget(this._opener, this._host)?.focus({preventScroll:true});
        this.dispatchEvent(new view.CustomEvent('closed'));
      }
    });
    return tag;
  }
  const openDialogs = new WeakMap();
  // Native <dialog>.showModal() plus a focus trap and an inert page behind it:
  // Tab wraps inside, Esc and browser back close it, focus returns to the
  // opener, full-screen sheet below 600 px. Forward hass with handle.hass = hass.
  // Mounted where Home Assistant mounts its own dialogs (the home-assistant
  // shadow root; document.body elsewhere), so the frontend events of the full
  // card (hass-more-info, hass-action, show-dialog, hass-notification,
  // context-request ...) reach HA's root listeners on their normal path.
  // The title is the small card's name, then its title, then the tool's name
  // (displayNameFor), then options.title, then the config's title.
  function openFullCardDialog(host, tagName, fullConfig, options = {}) {
    const doc = host.ownerDocument, win = doc.defaultView;
    const current = openDialogs.get(host);
    if (current?.isConnected) return current;
    const element = doc.createElement(defineFullCardDialog(win));
    const ha = doc.querySelector('home-assistant');
    (ha?.shadowRoot || doc.body).append(element);
    const opener = options.opener || host.shadowRoot?.activeElement || host;
    try {
      element.open({tagName, config:fullConfig, hass:options.hass ?? host.hass ?? host._hass,
        title:displayNameFor(host) || options.title || fullConfig?.title, language:options.language ?? (host.hass ?? host._hass)?.language, opener, host});
    } catch (error) { element.remove(); throw error; }
    openDialogs.set(host, element);
    element.addEventListener('closed', () => { if (openDialogs.get(host) === element) openDialogs.delete(host); });
    return element;
  }

  // ---- appearance and small-card rendering --------------------------------
  // Inline custom properties for the .hat-l root. Theme and card-mod users
  // override --ha-tools-* on the card host; defaults produce no overrides.
  function appearanceVars(normalized = {}) {
    const vars = {};
    if (normalized.appearance === 'pill') vars['--hat-l-radius'] = 'var(--ha-tools-card-radius,999px)';
    if (normalized.appearance === 'flat') {
      vars['--hat-l-bg'] = 'var(--ha-tools-card-background,transparent)';
      vars['--hat-l-border'] = 'var(--ha-tools-card-border,none)';
      vars['--hat-l-shadow'] = 'var(--ha-tools-card-box-shadow,none)';
    }
    if (normalized.accent === 'theme') {
      vars['--hat-l-accent'] = 'var(--ha-tools-accent,var(--primary-color,#03a9f4))';
      vars['--hat-l-glyph'] = 'var(--hat-l-accent)';
      vars['--hat-l-tint'] = 'transparent';
    }
    return vars;
  }
  const styleAttr = vars => Object.entries(vars).map(([k, v]) => `${k}:${v}`).join(';');
  const m = METRICS, b = BUTTON;
  const layoutCss = `.hat-l{container-type:inline-size;box-sizing:border-box;min-inline-size:0;block-size:100%;overflow:hidden;font:inherit;color:var(--primary-text-color,#212121);
--hat-l-state:var(--secondary-text-color,#727272);
--hat-l-bg:var(--ha-tools-card-background,var(--ha-card-background,var(--card-background-color,#fff)));
--hat-l-border:var(--ha-tools-card-border,var(--ha-card-border-width,1px) solid var(--ha-card-border-color,var(--divider-color,#e0e0e0)));
--hat-l-radius:var(--ha-tools-card-radius,var(--ha-card-border-radius,12px));
--hat-l-shadow:var(--ha-tools-card-box-shadow,var(--bubble-button-box-shadow,var(--bubble-box-shadow,var(--ha-card-box-shadow,none))));
--hat-l-pill-h:var(--ha-tools-pill-height,${m.row}px);
--hat-l-accent:var(--ha-tools-accent,var(--hat-l-state));
--hat-l-icon-bg:var(--ha-tools-icon-background,var(--bubble-button-icon-background-color,var(--bubble-icon-background-color,var(--secondary-background-color,#e5e5e5))));
--hat-l-glyph:var(--ha-tools-icon-color,var(--bubble-icon-color,var(--primary-text-color,#212121)));
background:var(--hat-l-bg);border:var(--hat-l-border);border-radius:var(--hat-l-radius);box-shadow:var(--hat-l-shadow);display:flex;align-items:center;gap:8px;padding:0 ${m.pad}px}
.hat-l[data-state=ok]{--hat-l-state:var(--success-color,#43a047)}
.hat-l[data-state=warn]{--hat-l-state:var(--warning-color,#ffa600)}
.hat-l[data-state=error]{--hat-l-state:var(--error-color,#db4437)}
.hat-l[data-state=idle]{--hat-l-state:var(--disabled-text-color,var(--secondary-text-color,#727272))}
.hat-l[data-state=warn],.hat-l[data-state=error]{--hat-l-glyph:var(--hat-l-accent)}
.hat-l[data-state=warn]{--hat-l-tint:var(--ha-tools-warn-tint,color-mix(in srgb,var(--hat-l-state) ${STATE_TINT}%,transparent))}
.hat-l[data-state=error]{--hat-l-tint:var(--ha-tools-error-tint,color-mix(in srgb,var(--hat-l-state) ${STATE_TINT}%,transparent))}
.hat-l[data-state=warn],.hat-l[data-state=error]{background:linear-gradient(var(--hat-l-tint),var(--hat-l-tint)),var(--hat-l-bg)}
.hat-l[data-variant=compact][data-state=warn] .hat-l-line,.hat-l[data-variant=compact][data-state=error] .hat-l-line,.hat-l[data-state=warn] .hat-l-summary,.hat-l[data-state=error] .hat-l-summary{color:color-mix(in srgb,var(--primary-text-color,#212121) 80%,transparent)}
.hat-l[data-variant=button]{block-size:var(--hat-l-pill-h)}
.hat-l-main{flex:1 1 auto;min-inline-size:0;display:flex;align-items:center;gap:${b.textGap}px;align-self:stretch;cursor:pointer;border-radius:inherit;outline:none;-webkit-tap-highlight-color:transparent;user-select:none}
.hat-l-main:focus-visible,.hat-l button:focus-visible{outline:2px solid var(--primary-color,#03a9f4);outline-offset:-2px}
.hat-l-icon{flex:none;display:grid;place-items:center;inline-size:${m.icon}px;block-size:${m.icon}px;border-radius:50%;color:var(--hat-l-accent);background:color-mix(in srgb,var(--hat-l-accent) 18%,transparent);--mdc-icon-size:22px}
.hat-l-text{flex:1 1 auto;min-inline-size:0;display:grid}
.hat-l-name,.hat-l-line,.hat-l-secondary{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-inline-size:0}
.hat-l-name{font-size:14px;line-height:${m.line}px;font-weight:500}
.hat-l-line{font-size:12px;line-height:${m.small}px;color:var(--secondary-text-color,#727272)}
.hat-l-value{font-weight:600;color:var(--primary-text-color,#212121)}
.hat-l[data-variant=button] .hat-l-icon,.hat-l[data-variant=tile] .hat-l-icon{inline-size:${b.icon}px;block-size:${b.icon}px;--mdc-icon-size:${b.glyph}px;color:var(--hat-l-glyph);background:var(--hat-l-icon-bg)}
.hat-l[data-variant=button] .hat-l-text,.hat-l[data-variant=tile] .hat-l-text{padding-inline-end:${b.end - m.pad}px}
.hat-l[data-variant=button] .hat-l-name,.hat-l[data-variant=tile] .hat-l-name{font-size:${b.name}px;line-height:${b.line}px;font-weight:600}
.hat-l[data-variant=button] .hat-l-line,.hat-l[data-variant=tile] .hat-l-line{font-size:${b.state}px;line-height:${b.line}px;color:var(--primary-text-color,#212121);opacity:${b.stateOpacity}}
.hat-l[data-variant=button] .hat-l-value,.hat-l[data-variant=tile] .hat-l-value{font-weight:400;color:inherit}
.hat-l-line .hat-l-secondary::before{content:" · "}
.hat-l-actions{flex:none;display:flex;flex-wrap:nowrap;gap:4px;min-inline-size:0}
.hat-l-actions button{display:inline-flex;align-items:center;justify-content:center;gap:6px;block-size:${m.action}px;min-inline-size:${m.action}px;padding:0 8px;border:0;border-radius:var(--ha-tools-action-radius,999px);background:color-mix(in srgb,var(--hat-l-accent) 14%,transparent);color:var(--primary-text-color,#212121);font:inherit;font-size:13px;cursor:pointer;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;--mdc-icon-size:20px}
.hat-l-actions button:disabled{opacity:.5;cursor:default}
.hat-l[data-variant=button] .hat-l-actions button{padding:0;inline-size:${m.action}px;border-radius:50%}
.hat-l[data-variant=button] .hat-l-action-label{display:none}
.hat-l[data-variant=compact]{display:grid;grid-template-columns:minmax(0,1fr);align-content:start;gap:${m.lineGap}px;padding:${m.pad}px}
.hat-l[data-variant=compact] .hat-l-main{align-self:auto;block-size:${m.icon}px}
.hat-l[data-variant=compact] .hat-l-text{grid-template-columns:minmax(0,1fr) auto;column-gap:8px;align-items:baseline}
.hat-l[data-variant=compact] .hat-l-line{font-size:14px;line-height:${m.line}px;text-align:end}
.hat-l-summary{font-size:13px;line-height:${m.line}px;color:var(--secondary-text-color,#727272);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.hat-l-notice{margin:0;font-size:13px;line-height:${m.line}px;color:var(--primary-text-color,#212121);white-space:normal;overflow-wrap:anywhere;min-inline-size:0}
.hat-l[data-variant=compact] .hat-l-actions button{flex:1 1 0;min-inline-size:0}
.hat-l[data-variant=compact] .hat-l-actions[data-hat-reserved]{block-size:${m.action}px}
@container (max-width:239px){.hat-l[data-variant=button] .hat-l-actions,.hat-l[data-variant=tile] .hat-l-actions,.hat-l[data-variant=button] .hat-l-line .hat-l-secondary,.hat-l[data-variant=tile] .hat-l-line .hat-l-secondary{display:none}.hat-l-action-label{display:none}}
@container (max-width:140px){.hat-l-name,.hat-l-line .hat-l-secondary,.hat-l[data-variant=button] .hat-l-actions,.hat-l[data-variant=tile] .hat-l-actions{display:none}.hat-l-main{gap:6px}.hat-l[data-variant=button] .hat-l-icon,.hat-l[data-variant=tile] .hat-l-icon{inline-size:${m.icon}px;block-size:${m.icon}px;--mdc-icon-size:22px}.hat-l[data-variant=button] .hat-l-text,.hat-l[data-variant=tile] .hat-l-text{padding-inline-end:0}.hat-l[data-variant=button] .hat-l-line,.hat-l[data-variant=tile] .hat-l-line{line-height:${m.small}px}}
@container (max-width:90px){.hat-l-icon{display:none}}`;

  function sanitizeSummary(summary = {}) {
    const text = value => value == null ? '' : typeof value === 'string' ? value : typeof value === 'number' && Number.isFinite(value) ? String(value) : '';
    return {
      icon: typeof summary.icon === 'string' && ICON.test(summary.icon) ? summary.icon : 'mdi:information-outline',
      name: text(summary.name), value: text(summary.value), secondary: text(summary.secondary), notice: text(summary.notice),
      state: STATES.includes(summary.state) ? summary.state : 'idle',
      actions: (Array.isArray(summary.actions) ? summary.actions : []).filter(a => a && typeof a.id === 'string' && a.id)
        .map(a => ({id:a.id, label:text(a.label) || a.id, icon:typeof a.icon === 'string' && ICON.test(a.icon) ? a.icon : '', disabled:a.disabled === true})),
    };
  }
  // Renders the button / tile / compact surface from one tool summary.
  // `esc` must escape & < > " ' (the tool's own HTML escaper). The
  // [data-hat-open] element is role=button tabindex=0: the consumer binds
  // bindCardActions() (click, hold, double tap, Enter and Space) to it, and
  // delegated clicks on [data-hat-action] buttons run quick actions.
  function renderSummary(normalized, summary, esc) {
    if (typeof esc !== 'function') throw new TypeError('renderSummary needs an HTML escape function');
    const n = normalized || {}, s = sanitizeSummary(summary);
    const variant = ['button', 'tile', 'compact'].includes(n.variant) ? n.variant : 'tile';
    const icon = typeof n.icon === 'string' && ICON.test(n.icon) ? n.icon : s.icon;
    const name = typeof n.name === 'string' && n.name ? n.name : s.name;
    // Dialog title: the card's name, then its title, then the tool's name.
    const title = (typeof n.title === 'string' || typeof n.title === 'number') ? String(n.title) : '';
    const dialogName = typeof n.name === 'string' && n.name ? n.name : title || s.name;
    const showIcon = n.show_icon !== false, showName = n.show_name !== false, showState = n.show_state !== false;
    const limit = variant === 'tile' ? 1 : MAX_QUICK_ACTIONS;
    const allowed = Array.isArray(n.quick_actions) ? n.quick_actions : null;
    const actions = (allowed ? allowed.map(id => s.actions.find(a => a.id === id)).filter(Boolean) : s.actions).slice(0, limit);
    const spoken = [name, s.value, s.secondary].filter(Boolean).join(', ');
    const style = styleAttr(appearanceVars(n));
    const compact = variant === 'compact', tip = text => compact && text ? ` title="${esc(text)}"` : '';
    const line = showState && (s.value || s.secondary) ? `<span class="hat-l-line"${tip(s.value)}>${s.value ? `<span class="hat-l-value">${esc(s.value)}</span>` : ''}${s.secondary && variant !== 'compact' ? `<span class="hat-l-secondary">${esc(s.secondary)}</span>` : ''}</span>` : '';
    const main = `<div class="hat-l-main" role="button" tabindex="0" data-hat-open data-hat-name="${esc(dialogName)}" aria-label="${esc(spoken || name || icon)}">`
      + (showIcon ? `<span class="hat-l-icon" aria-hidden="true"><ha-icon icon="${esc(icon)}"></ha-icon></span>` : '')
      + `<span class="hat-l-text">${showName && name ? `<span class="hat-l-name" title="${esc(name)}">${esc(name)}</span>` : ''}${line}</span></div>`;
    const summaryRow = variant === 'compact' && showState && s.secondary ? `<div class="hat-l-summary"${tip(s.secondary)}>${esc(s.secondary)}</div>` : '';
    // Compact only: the notice wraps (whole text visible); button and tile keep it in the tool's tooltip.
    const noticeRow = compact && s.notice ? `<p class="hat-l-notice" role="status">${esc(s.notice)}</p>` : '';
    const buttons = actions.length ? `<div class="hat-l-actions">${actions.map(a => `<button type="button" data-hat-action="${esc(a.id)}" aria-label="${esc(a.label)}"${variant === 'button' || compact ? ` title="${esc(a.label)}"` : ''}${a.disabled ? ' disabled' : ''}>${a.icon ? `<ha-icon icon="${esc(a.icon)}" aria-hidden="true"></ha-icon>` : ''}<span class="hat-l-action-label">${esc(a.label)}</span></button>`).join('')}</div>`
      : compact && Array.isArray(n.quick_actions) && n.quick_actions.length ? '<div class="hat-l-actions" data-hat-reserved aria-hidden="true"></div>' : '';
    return `<div class="hat-l" data-variant="${variant}" data-appearance="${esc(APPEARANCES.includes(n.appearance) ? n.appearance : 'card')}" data-state="${s.state}"${style ? ` style="${esc(style)}"` : ''}>${main}${summaryRow}${noticeRow}${buttons}</div>`;
  }
  // The original DB1 tile API: one value, one secondary line, one action.
  function tileMarkup({icon, name, value, secondary, state, actionLabel} = {}, esc) {
    return renderSummary({variant:'tile'}, {icon, name, value, secondary, state, actions:actionLabel ? [{id:'primary', label:actionLabel}] : []}, esc);
  }
  // Calls spec.summary(hass, normalized) and renders it; a throwing summary
  // renders an idle surface instead of breaking the dashboard.
  function renderCardSummary(spec, hass, normalized, esc) {
    let summary;
    try { summary = typeof spec?.summary === 'function' ? spec.summary(hass, normalized) : null; } catch (_) { summary = null; }
    return renderSummary(normalized, summary || {state:'idle'}, esc);
  }

  // ---- editor ---------------------------------------------------------------
  const LABELS = {
    title:['Title', 'Tytuł'], variant:['Card size', 'Rozmiar karty'], appearance_group:['Appearance', 'Wygląd'],
    interactions_group:['Interactions', 'Interakcje'], content_group:['Content', 'Zawartość'],
    appearance:['Style', 'Styl'], accent:['Colour', 'Kolor'], icon:['Icon', 'Ikona'], name:['Name', 'Nazwa'],
    show_icon:['Show icon', 'Pokaż ikonę'], show_name:['Show name', 'Pokaż nazwę'], show_state:['Show state', 'Pokaż stan'],
    show_header:['Show header', 'Pokaż nagłówek'], show_help:['Show help', 'Pokaż pomoc'], show_support:['Show support (administrator)', 'Pokaż wsparcie (administrator)'],
    tap_target:['Tap action', 'Akcja dotknięcia'], hold_action:['Hold action', 'Akcja przytrzymania'], double_tap_action:['Double tap action', 'Akcja podwójnego dotknięcia'],
    tap_entity:['Entity for details', 'Encja do szczegółów'], navigation_path:['Navigation path', 'Ścieżka widoku'],
    tabs:['Visible tabs', 'Widoczne zakładki'], default_tab:['First tab', 'Pierwsza zakładka'], quick_actions:['Quick actions (max 3)', 'Szybkie akcje (maks. 3)'],
  };
  const OPTION_LABELS = {
    button:['Button', 'Przycisk'], tile:['Tile', 'Kafelek'], compact:['Compact', 'Kompaktowa'], full:['Full', 'Pełna'],
    card:['Card', 'Karta'], flat:['Flat (no background)', 'Płaska (bez tła)'], pill:['Pill', 'Pigułka'],
    state:['By state', 'Według stanu'], theme:['Theme colour', 'Kolor motywu'],
    none:['Nothing', 'Nic'], 'more-info':['Entity details', 'Szczegóły encji'], navigate:['Open view', 'Otwórz widok'],
  };
  const OPTION_LABEL_FULL_ACTION = ['Open full card', 'Otwórz pełną kartę'];
  function editorLabels(language = 'en') {
    const i = String(language).startsWith('pl') ? 1 : 0;
    return Object.fromEntries(Object.entries(LABELS).map(([k, v]) => [k, v[i]]));
  }
  // ha-form schema. Pass {config} to hide fields that do not apply (entity
  // only for more-info, path only for navigate); omit it for the full list.
  function editorSchema(spec = {}, options = {}) {
    const s = checkSpec(spec), language = options.language || 'en', i = String(language).startsWith('pl') ? 1 : 0;
    const config = options.config, opt = id => ({value:id, label:OPTION_LABELS[id][i]});
    const action = id => id === 'full' ? {value:'full', label:OPTION_LABEL_FULL_ACTION[i]} : opt(id);
    const select = (ids, make = opt, extra = {}) => ({select:{mode:'dropdown', options:ids.map(make), ...extra}});
    const kinds = config ? ['tap_target', 'hold_action', 'double_tap_action'].map(k => typeof config[k] === 'string' ? config[k] : config[k]?.action) : null;
    const content = [{name:'title', selector:{text:{}}}];
    if (s.tabs.length) {
      const tabOptions = s.tabs.map(id => ({value:id, label:label(spec.tabLabels?.[id] ?? id, language)}));
      const visible = config && Array.isArray(config.tabs) && config.tabs.length ? tabOptions.filter(o => config.tabs.includes(o.value)) : tabOptions;
      content.push({name:'tabs', selector:{select:{multiple:true, mode:'list', options:tabOptions}}}, {name:'default_tab', selector:{select:{mode:'dropdown', options:visible}}});
    }
    for (const [key, scope] of Object.entries(spec.scope || {})) {
      const selector = scope.selector === 'entity' ? {entity:{multiple:!!scope.multiple, ...(scope.domain ? {filter:{domain:scope.domain}} : {})}}
        : scope.selector === 'area' ? {area:{multiple:!!scope.multiple}}
          : scope.selector === 'select' ? {select:{multiple:!!scope.multiple, mode:'dropdown', options:scope.options.map(o => typeof o === 'object' ? {value:o.value, label:label(o.label ?? o.value, language)} : {value:o, label:String(o)})}}
            : {text:{}};
      content.push({name:key, selector});
    }
    if (s.quick.length) content.push({name:'quick_actions', selector:{select:{multiple:true, mode:'list', options:s.quick.map(a => ({value:a.id, label:label(a.label ?? a.id, language)}))}}});
    content.push({name:'show_header', selector:{boolean:{}}}, {name:'show_help', selector:{boolean:{}}}, {name:'show_support', selector:{boolean:{}}});
    const appearance = [
      {name:'appearance', selector:select(APPEARANCES)}, {name:'accent', selector:select(ACCENTS)},
      {name:'icon', selector:{icon:{}}}, {name:'name', selector:{text:{}}},
      {name:'show_icon', selector:{boolean:{}}}, {name:'show_name', selector:{boolean:{}}}, {name:'show_state', selector:{boolean:{}}},
    ];
    const interactions = [
      {name:'tap_target', selector:select(TAP_KINDS, action)},
      {name:'hold_action', selector:select(GESTURE_KINDS, action)},
      {name:'double_tap_action', selector:select(GESTURE_KINDS, action)},
    ];
    if (!kinds || kinds.includes('more-info')) interactions.push({name:'tap_entity', selector:{entity:{}}});
    if (!kinds || kinds.includes('navigate')) interactions.push({name:'navigation_path', selector:{navigation:{}}});
    return [
      {name:'variant', selector:select(s.variants)},
      {name:'content_group', type:'expandable', flatten:true, schema:content},
      {name:'appearance_group', type:'expandable', flatten:true, schema:appearance},
      {name:'interactions_group', type:'expandable', flatten:true, schema:interactions},
    ];
  }
  const fieldNames = schema => schema.flatMap(item => item.type === 'expandable' ? fieldNames(item.schema) : [item.name]);
  // HA getConfigForm() result (HA 2025.2+): {schema, computeLabel, assertConfig}.
  function configForm(spec = {}, options = {}) {
    const labels = editorLabels(options.language);
    return {schema:editorSchema(spec, options), computeLabel:item => labels[item.name] ?? item.name,
      assertConfig:config => { normalizeCardLayoutConfig(config, spec); }};
  }
  // Applies an ha-form value-changed value to the stored config and removes
  // every DB1 key that equals its default, so YAML stays minimal. Keys the
  // form does not own (type, tool options, unknown legacy keys) are kept.
  function mergeEditorValue(config = {}, value = {}, spec = {}) {
    const s = checkSpec(spec), out = {...config}, owned = fieldNames(editorSchema(spec));
    for (const key of owned) {
      if (own(value, key) && value[key] !== undefined && value[key] !== null && value[key] !== '') out[key] = copy(value[key]);
      else delete out[key];
    }
    for (const [key, item] of Object.entries(value)) if (!owned.includes(key) && item !== undefined) out[key] = copy(item);
    // A chosen size wins over legacy compact:true at render time, so compact is kept:
    // clearing the size brings the card back to its earlier layout. Only a pure
    // alias (variant compact on a tool without legacy compact rendering) is dropped.
    if (out.variant === 'compact' && !spec.legacyCompact) delete out.compact;
    for (const key of [...BOOLEANS, 'appearance', 'accent', 'tap_target', 'hold_action', 'double_tap_action']) if (own(out, key) && out[key] === s.defaults[key]) delete out[key];
    const kinds = ['tap_target', 'hold_action', 'double_tap_action'].map(k => typeof out[k] === 'string' ? out[k] : out[k]?.action ?? (k === 'tap_target' ? 'full' : 'none'));
    if (!kinds.includes('more-info')) delete out.tap_entity;
    if (!kinds.includes('navigate')) delete out.navigation_path;
    if (s.tabs.length) {
      const visible = Array.isArray(out.tabs) && out.tabs.length ? out.tabs : s.tabs;
      if (Array.isArray(out.tabs) && (!out.tabs.length || (out.tabs.length === s.tabs.length && out.tabs.every((id, n) => id === s.tabs[n])))) delete out.tabs;
      if (own(out, 'default_tab') && (out.default_tab === defaultTabFor(spec, visible) || !visible.includes(out.default_tab))) delete out.default_tab;
    }
    if (Array.isArray(out.quick_actions)) {
      const fallback = defaultQuickActions(s);
      if (out.quick_actions.length === fallback.length && out.quick_actions.every((id, n) => id === fallback[n])) delete out.quick_actions;
    }
    for (const key of Object.keys(spec.scope || {})) if (Array.isArray(out[key]) && !out[key].length) delete out[key];
    return out;
  }

  // ---- missing entities -----------------------------------------------------
  // Entities named in the card's own YAML: tap_entity and the entity of a
  // more-info tap, hold or double tap. Statistic ids and tool options are the
  // tool's business. Keys are config paths ('tap_entity', 'hold_action.entity').
  const ENTITY_REF_LABEL = {tap_entity:'tap_entity', 'tap_target.entity':'tap_target', 'hold_action.entity':'hold_action', 'double_tap_action.entity':'double_tap_action'};
  function entityRefs(raw) {
    const out = [], c = raw && typeof raw === 'object' ? raw : {};
    const add = (key, id) => { id = typeof id === 'string' ? id.trim() : ''; if (ENTITY_ID.test(id) && !out.some(ref => ref.id === id)) out.push({key, id}); };
    add('tap_entity', c.tap_entity);
    for (const key of ['tap_target', 'hold_action', 'double_tap_action']) if (c[key] && typeof c[key] === 'object' && !Array.isArray(c[key])) add(`${key}.entity`, c[key].entity);
    return out;
  }
  // Nothing is reported before Home Assistant has sent its states.
  function missingEntities(raw, hass) {
    const states = hass?.states;
    if (!states || typeof states !== 'object') return [];
    let loaded = false; for (const _ in states) { loaded = true; break; }
    return loaded ? entityRefs(raw).filter(ref => !own(states, ref.id)) : [];
  }
  // {short, line, long}: short heading, line for a button or tile, long text for
  // the tooltip, the spoken label, Compact's notice and the full card. Each id is
  // followed by the editor's label of its field in the user's language.
  function missingEntityNotice(missing, options = {}) {
    const list = Array.isArray(missing) ? missing.filter(ref => ref && typeof ref.id === 'string') : [];
    const i = String(options.language || 'en').startsWith('pl') ? 1 : 0, t = (en, pl) => i ? pl : en;
    const many = list.length > 1;
    const short = many ? t('Entities not found', 'Nie znaleziono encji') : t('Entity not found', 'Nie znaleziono encji');
    const line = many ? t('Missing entities', 'Brak encji') : t('Missing entity', 'Brak encji');
    const field = key => { const text = LABELS[ENTITY_REF_LABEL[key]]?.[i]; return text ? text.charAt(0).toLocaleLowerCase(i ? 'pl' : 'en') + text.slice(1) : ''; };
    const names = list.map(ref => field(ref.key) ? `${ref.id} (${field(ref.key)})` : ref.id).join(', ');
    const help = options.admin === true
      ? t('Edit this card and choose an existing entity in the visual editor, or correct the entity id in YAML.', 'Edytuj tę kartę i wybierz istniejącą encję w edytorze wizualnym albo popraw identyfikator encji w YAML.')
      : t('Ask an administrator to update this card.', 'Poproś administratora o aktualizację tej karty.');
    return {short, line, long:`${short}: ${names}. ${many ? t('They may have been renamed or removed.', 'Mogły zostać przemianowane lub usunięte.') : t('It may have been renamed or removed.', 'Mogła zostać przemianowana lub usunięta.')} ${help}`};
  }

  // ---- registration -------------------------------------------------------
  // A resource loaded twice (HACS + manual, two dashboards) must not throw.
  function registerCardOnce(win, tag, ctor, customCardEntry) {
    let defined = false, listed = false;
    if (!win.customElements.get(tag)) { win.customElements.define(tag, ctor); defined = true; }
    if (customCardEntry) {
      if (!Array.isArray(win.customCards)) win.customCards = [];
      if (!win.customCards.some(card => card && card.type === customCardEntry.type)) { win.customCards.push({...customCardEntry}); listed = true; }
    }
    return {defined, listed};
  }

  return {
    VERSION:LAYOUT_VERSION, VARIANTS, METRICS, BUTTON_METRICS:copy(BUTTON), GRID:copy(GRID), DIALOG_TAG, DIALOG_REVISION, layoutCss, tileCss:layoutCss,
    normalizeCardLayoutConfig, cardGridOptions, cardSize, estimateRows,
    tapAction, fireTapAction, bindCardActions, fullConfigFor, showTitle, displayNameFor, defineFullCardDialog, openFullCardDialog, tabbableElements, tabTrapTarget, returnTarget,
    appearanceVars, renderSummary, renderCardSummary, tileMarkup,
    editorSchema, editorLabels, configForm, mergeEditorValue, registerCardOnce,
    entityRefs, missingEntities, missingEntityNotice,
  };
}
// HA_CARD_LAYOUT_END
const VWM_LAYOUT_API = createCardLayoutV1();

// XSS protection helper (reuse global from panel, fallback for standalone)
const _asText = (s) => String(s ?? '');
// Icons in the card are Home Assistant's own mdi icons, never emoji (5.16.0).
const _vwmIcon = (icon) => `<ha-icon class="vwm-i" icon="mdi:${icon}" aria-hidden="true"></ha-icon>`;
// Stored maintenance and robot icons are emoji from older versions; show them as mdi.
const VWM_EMOJI_ICON = {'\uD83D\uDD27': 'wrench', '\uD83E\uDDF9': 'broom', '\uD83D\uDCA7': 'water', '\uD83D\uDD0D': 'magnify',
  '\uD83D\uDCCB': 'clipboard-text-outline', '\uD83E\uDEA3': 'pail-outline', '\uD83E\uDD16': 'robot-vacuum'};
const _vwmEmojiIcon = (value) => {
  const text = String(value ?? '').replace(/\uFE0F/g, '').trim();
  if (!text) return '';
  if (/^mdi:[a-z0-9-]+$/.test(text)) return _vwmIcon(text.slice(4));
  if (VWM_EMOJI_ICON[text]) return _vwmIcon(VWM_EMOJI_ICON[text]);
  return /\p{Extended_Pictographic}/u.test(text) ? _vwmIcon('robot-vacuum') : _esc(text);
};
const _escBase = (s) => s.replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const _esc = (s) => _escBase(_asText(s));

// 5.17.0: every litre value shown on the card: one decimal; 0 is "0".
// Sensor states, attributes and Diagnostics keep their raw precision.
// ``locale`` follows Home Assistant's number format (see _vwmNumberLocale).
function _vwmLitres(value, locale) {
  const n = Number(value);
  if (!Number.isFinite(n)) return '--';
  if (Math.abs(n) < 0.05) return '0';
  try { return n.toLocaleString(locale, {minimumFractionDigits:1, maximumFractionDigits:1}); }
  catch (_) { return n.toFixed(1); }
}

// A litre range rounded outwards to 0.1 L: the lower end down, the upper end up,
// so it never claims more precision than it has and never collapses to "3.7–3.7".
function _vwmLitreRange(lower, upper, locale) {
  const lo = Math.max(0, Math.floor(Number(lower) * 10 + 1e-6) / 10);
  const hi = Math.max(lo, Math.ceil(Number(upper) * 10 - 1e-6) / 10);
  return lo === hi ? _vwmLitres(lo, locale) : `${_vwmLitres(lo, locale)}–${_vwmLitres(hi, locale)}`;
}

// Home Assistant's profile "Number format", as its own cards apply it:
// "language" (or none set) follows the language, "system" the browser,
// "comma_decimal" 1,234.5, "decimal_comma" 1.234,5, "space_comma" 1 234,5.
// The card speaks English, Polish and Italian; any other language gets English.
const _vwmLang = (language) => ['pl', 'it'].find(code => String(language || '').toLowerCase().startsWith(code)) || 'en';
function _vwmNumberLocale(hass, language) {
  const format = hass?.locale?.number_format;
  const fallback = language === 'pl' ? 'pl-PL' : language === 'it' ? 'it-IT' : language === 'en' ? 'en-US' : (language || 'en-US');
  if (format === 'comma_decimal') return 'en-US';
  if (format === 'decimal_comma') return 'de-DE';
  if (format === 'space_comma') return 'fr-FR';
  if (format === 'system') return (typeof navigator !== 'undefined' && navigator.language) || fallback;
  return fallback;
}
const SUPPORT_DISMISSED_KEY = 'ha-vacuum-water-monitor-support-dismissed';
const supportDismissed = () => { try { return localStorage.getItem(SUPPORT_DISMISSED_KEY) === '1'; } catch (_) { return false; } };
const ownDonateFooter = (lang = "en") => `<section class="donate-section" data-source="own-card"><a href="https://buymeacoffee.com/macsiem" target="_blank" rel="noopener noreferrer">${lang === "pl" ? "Opcjonalne wsparcie HA Tools" : lang === "it" ? "Sostegno facoltativo a HA Tools" : "Optional support for HA Tools"}</a><button type="button" class="support-dismiss" aria-label="${lang === "pl" ? "Ukryj odnośnik wsparcia" : lang === "it" ? "Nascondi il link di sostegno" : "Dismiss support link"}">×</button></section>`;

const VWM_DOMAIN = 'ha_vacuum_water_monitor';
// The integration can be downloaded from the HACS catalog. Only then does the
// card on its own tell administrators about it (note in the full card and one
// Home Assistant notification per minor version).
const INTEGRATION_AVAILABLE = true;
// Admin note in the card on its own; closing it hides it until the next minor version.
const VWM_INTEGRATION_INFO_KEY = 'ha-vacuum-water-monitor-integration-info-closed';
const VWM_INTEGRATION_NOTICE_KEY = 'ha-vacuum-water-monitor-integration-notified';
const VWM_INTEGRATION_NOTIFICATION_ID = 'ha_vacuum_water_monitor_integration_available';
let vwmIntegrationNoticePending = null;
const VWM_VERSION = '5.18.0';
const vwmMinorVersion = () => VWM_VERSION.split('.').slice(0, 2).join('.');
const VWM_SHARE_SCHEMA = 'vwm-calibration-share/1';
const VWM_SHARE_ISSUE_URL = 'https://github.com/MacSiem/ha-vacuum-water-monitor/issues/new';
// Mirrors estimation.py: deterministic uncertainty per estimate basis.
const VWM_BASIS_UNCERTAINTY = { fleet_posterior: 15, owner_device: 20, manufacturer_declared: 20, review_measured: 25, family_transfer: 35, class_prior: 50, generic_prior: 65 };
// Interruption reason codes in words, shared by the unknown-balance note, the
// Diagnostics and the integration's Repair (repairs.py REASON_GROUPS).
const VWM_INTERRUPTION_GROUPS = [
  [['sequential_phase_unobserved'], 'in a vacuum-then-mop mode the robot does not report which phase is running', 'w trybie „najpierw odkurzanie, potem mop” robot nie zgłasza, która faza trwa', 'in una modalità «prima aspirazione, poi lavaggio» il robot non indica quale fase è in corso'],
  [['observed_setting_unavailable'], 'a cleaning setting had no reading during cleaning', 'ustawienie sprzątania nie miało odczytu podczas sprzątania', "un'impostazione di pulizia non aveva un valore durante la pulizia"],
  [['accounting_context_changed'], 'a cleaning setting or signal changed mid-run in a way that could not be counted', 'w trakcie sprzątania zmieniło się ustawienie lub sygnał i tej części nie dało się policzyć', "durante la pulizia è cambiata un'impostazione o un segnale e quella parte non si è potuta contare"],
  [['area_reset', 'area_anomaly'], 'the cleaned-area counter jumped or restarted during cleaning', 'licznik sprzątanej powierzchni skoczył lub zaczął od zera podczas sprzątania', 'il contatore della superficie pulita è saltato o ripartito da zero durante la pulizia'],
  [['initial_area_exposure_unobserved'], 'the start of cleaning was not observed', 'nie zaobserwowano początku sprzątania', "l'inizio della pulizia non è stato osservato"],
  [['dock_activity_volume_unmeasured'], 'the dock used water that cannot be measured', 'stacja zużyła wodę, której nie da się zmierzyć', 'la base ha usato acqua che non si può misurare'],
  [['gap_not_bridged', 'area_gap', 'area_unavailable', 'active_time_gap', 'vacuum_unavailable', 'status_unavailable',
    'duration_unavailable', 'distance_reset_or_anomaly', 'wet_exposure_unavailable', 'physical_area_unit_or_exposure_unavailable'],
    "the robot's signals were unavailable for too long during cleaning", 'sygnały robota były zbyt długo niedostępne podczas sprzątania', 'i segnali del robot sono rimasti troppo a lungo non disponibili durante la pulizia'],
];

const VWM_BASIS_LABEL = {
  fleet_posterior: 'Learned from calibrated robots of this model',
  owner_device: 'Based on owner-device estimates checked against empty-tank signals',
  manufacturer_declared: 'Based on manufacturer-declared quantities',
  review_measured: 'Based on an independent review measurement',
  family_transfer: 'Based on a closely related model',
  class_prior: 'Typical for this mop system',
  generic_prior: 'Generic estimate for an unknown model — calibrates after “The tank is empty now”',
};
const _vwmMedian = (values) => {
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
};
// Python round() uses banker's rounding; match it for exact parity.
const _vwmRound = (value) => {
  const floor = Math.floor(value);
  const diff = value - floor;
  if (Math.abs(diff - 0.5) < 1e-9) return floor % 2 === 0 ? floor : floor + 1;
  return Math.round(value);
};
const _vwmUncertainty = (basis, logFactors) => {
  const base = Object.prototype.hasOwnProperty.call(VWM_BASIS_UNCERTAINTY, basis) ? VWM_BASIS_UNCERTAINTY[basis] : null;
  const factors = Array.isArray(logFactors) ? logFactors.map(Number).filter(Number.isFinite) : [];
  if (!factors.length) return base;
  if (factors.length < 3) return base === null ? 50 : base;
  const center = _vwmMedian(factors);
  const mad = _vwmMedian(factors.map(v => Math.abs(v - center))) * 1.4826;
  return Math.max(5, Math.min(50, _vwmRound((Math.exp(mad * 1.25) - 1) * 100 + 3)));
};
// Mirrors estimation._stored_window: a window written over by an older release is ignored.
const _vwmStoredWindow = (tankState) => {
  const stored = tankState ? tankState.calibration_log_factors : null;
  if (!Array.isArray(stored) || !stored.every(v => typeof v === 'number' && Number.isFinite(v))) return null;
  const window = stored.slice(-8);
  const samples = tankState.calibration_samples;
  if (Number.isInteger(samples) && samples !== window.length) return null;
  return window;
};
const VWM_REFILL_SOURCE_LABEL = {
  card: 'Refilled button',
  service: 'automation / script',
  button: 'refill button',
  lid: 'tank lid',
  dock_cleared: 'station alarm cleared',
  tank_reinserted: 'clean tank taken out and back',
  legacy: 'earlier version',
  entity: 'Refilled button (device page)',
  repair: 'confirmed in Repairs',
};
// 5.8.0 setup wizard and "Is everything working?" panel (texts per language).
// Translate display labels; preserve integration identifiers and evidence codes.
const VWM_WATER_TEXT_PL = {
  "Will the water last?": "Czy wystarczy wody?",
  "About": "Około",
  "cleanings": "sprzątań",
  "The forecast appears after 3 mopping runs (recorded: {n} of 3)": "Prognoza pojawi się po 3 sprzątaniach z mopem (zapisane: {n} z 3)",
  "Forecast unavailable: tank balance or consumption profile is unknown.": "Brak prognozy: stan zbiornika lub profil zużycia jest nieznany.",
  "Uncertainty range unavailable": "Zakres niepewności niedostępny",
  "How certain is the estimate?": "Jak pewny jest szacunek?",
  "Estimated range; not a physical volume measurement.": "Zakres szacunkowy; to nie jest fizyczny pomiar objętości.",
  "Comparison with the station signal, not a physical measurement.": "Porównanie z sygnałem stacji, nie pomiar fizyczny.",
  "Chart": "Wykres",
  "Data": "Dane",
  "Tank": "Zbiornik",
  "Error before learning": "Błąd przed nauką",
  "Learning": "Nauka",
  "Accepted": "Przyjęty",
  "Not learned": "Nienauczony",
  "Reason unavailable": "Powód niedostępny",
  "I confirm there are no unmeasured transfers or other water uses from this tank during a measurement cycle.": "Potwierdzam, że w cyklu pomiarowym z tego zbiornika nie ma niemierzonych przelewów ani innego zużycia wody.",
  "Manufacturer data — limited estimate; not used automatically": "Dane producenta — ograniczony szacunek; nieużywany automatycznie",
  "No empty-tank history yet": "Brak historii pustych zbiorników",
  "Typical error": "Typowy błąd",
  "Typical error after 3 accepted tanks": "Typowy błąd po 3 zaakceptowanych zbiornikach",
  "Estimate uncertainty": "Niepewność szacunku",
  "Uncertainty from": "Źródło niepewności",
  "Settings in the estimate": "Ustawienia w szacunku",
  "Not reported by the integration": "Integracja nie podaje",
  "Error": "Błąd",

  "Warning threshold (%)": "Próg ostrzeżenia (%)",
  "Critical threshold (%)": "Próg krytyczny (%)",
  "Save thresholds": "Zapisz progi",
  "Thresholds saved": "Progi zapisane",
  "Enter thresholds from 1 to 99%; critical must be lower than warning.": "Wpisz progi od 1 do 99%; krytyczny musi być niższy niż ostrzeżenie.",
  "Could not save thresholds. Try again.": "Nie udało się zapisać progów. Spróbuj ponownie.",
  "Only an administrator can change integration thresholds.": "Progi integracji może zmienić tylko administrator.",
  "Card YAML overrides this threshold": "YAML karty nadpisuje ten próg",
  "Create a reminder from the blueprint": "Utwórz przypomnienie z blueprintu",
  "The automation has its own threshold; changing these defaults does not change existing reminders.": "Automatyzacja ma własny próg; zmiana tych ustawień nie zmienia istniejących przypomnień.",
  "At this tank capacity": "Przy tej pojemności zbiornika",

  "Maintenance": "Konserwacja",
  "How it works": "Jak to działa",
  "Details": "Szczegóły",
  "Calibration and measurements": "Kalibracja i pomiary",
  "Robots": "Roboty",
  "Refilling": "Dolewanie",
  "Thresholds and reminders": "Progi i przypomnienia",
  "Notifications": "Powiadomienia",
  "Signals": "Sygnały",
  "Model and capacity": "Model i pojemność",
  "Settings sections": "Sekcje ustawień",
  "signals": "sygnałów",
  "automatic": "automatycznie",
  "manual": "ręcznie",
  "No station alert": "Brak alarmu stacji",
  "Station needs attention": "Stacja wymaga uwagi",
  "Card appearance and sensor overrides remain in the dashboard YAML editor.": "Wygląd karty i nadpisania czujników pozostają w edytorze YAML pulpitu.",

  "Water needs attention": "Sprawdź wodę",
  "Tracked tank: empty anchor": "Śledzony zbiornik: kotwica pustego zbiornika",
  "Tank empty": "Zbiornik pusty",
  "Tank empty — press Refilled after filling": "Zbiornik pusty — po napełnieniu naciśnij Dolano",
  "Refill the tank to resume the forecast.": "Napełnij zbiornik, aby wznowić prognozę.",
  "The level is a VWM estimate, not a physical volume measurement.": "Poziom to szacunek VWM, nie fizyczny pomiar objętości.",
  "Only a qualified full cycle can update nominal learning.": "Tylko pełny, zakwalifikowany cykl może aktualizować naukę nominalną.",
  "Marked with “The tank is empty now”": "Oznaczono przyciskiem „Zbiornik jest teraz pusty”",
  "Station signal": "Sygnał stacji",
  "Tracked tank: low-water anchor": "Śledzony zbiornik: kotwica niskiego poziomu",
  "VWM estimate": "Szacunek VWM",
  "Critical water level": "Krytyczny poziom wody",
  "Station reports water shortage": "Stacja zgłasza brak wody",
  "Clean water tank removed": "Zbiornik czystej wody wyjęty",
  "Clean water tank empty or not installed": "Zbiornik czystej wody pusty lub niewłożony",
  "Dirty water tank removed": "Zbiornik brudnej wody wyjęty",
  "Dirty water tank full": "Zbiornik brudnej wody pełny",
  "Check the listed tanks. Empty the dirty-water tank or put it back in place.": "Sprawdź wymienione zbiorniki. Opróżnij zbiornik brudnej wody lub włóż go na miejsce.",
  "Refill needed — the tracked tank is empty.": "Dolej wodę — śledzony zbiornik jest pusty.",
  "Last accounting interruption": "Ostatnie przerwanie bilansu",
  "Interruption reason codes": "Kody przyczyn przerwania",
  "Reported area": "Powierzchnia zgłoszona przez robota",
  "Area at interruption": "Powierzchnia przy przerwaniu",
  "Area change / limit": "Zmiana powierzchni / limit",
  "Observation interval": "Odstęp między odczytami",
  "VWM version at interruption": "Wersja VWM przy przerwaniu",
  "Balance restored": "Bilans przywrócony",
  "Learning status": "Stan nauki",
  "Learned tanks": "Zbiorniki wykorzystane w nauce",
  "Correction factor": "Współczynnik korekty",
  "Check the tanks": "Sprawdź zbiorniki",
  "Check the listed tanks. Refill the tracked clean-water tank, then confirm Refilled.": "Sprawdź wymienione zbiorniki. Napełnij śledzony zbiornik czystej wody, a potem potwierdź przyciskiem Dolano.",
  "Time unavailable": "Czas niedostępny",
  "Source": "Źródło",
  "Station water-shortage sensor": "Czujnik braku wody stacji",
  "Clean-water sensor": "Czujnik czystej wody",
  "Dirty-water sensor": "Czujnik brudnej wody",
  "No alert from this sensor": "Brak alarmu z tego czujnika",
  "Station signal unavailable": "Sygnał stacji niedostępny",
  "Level anchored by an estimate; this is not a physical volume measurement.": "Poziom oparty na szacowanej kotwicy; to nie jest fizyczny pomiar objętości.",

  "Recorded floor doses": "Zapisane dawki podłogi",
  "Recorded mop-wash doses": "Zapisane dawki mycia mopów",
  "Recorded whole-cycle doses": "Zapisane dawki całego cyklu",
  "Recorded sensor doses": "Zapisane dawki sensora",
  "Dose provenance": "Pochodzenie dawek",
  "Recorded since this ledger started; nominal level anchors are separate. A measured profile is still a prediction for later sessions.": "Zapis od uruchomienia tego dziennika; nominalne kotwice poziomu są osobne. Profil z pomiarów nadal daje prognozę późniejszych sesji.",

  "HA signal unavailable; declarations cannot override it.": "Sygnał HA jest niedostępny; deklaracje nie mogą go zastąpić.",
  "Physical whole-cycle calibration.": "Fizyczna kalibracja całego cyklu.",
  "The completed session uses a confirmed local total-dose profile within its measured area range. It replaces that session’s floor and wash estimate. Training spread is not verified physical accuracy; see local measurement quality for independent validation.": "Zakończona sesja korzysta z potwierdzonego lokalnego profilu całkowitej dawki w zmierzonym zakresie powierzchni. Zastępuje on estymatę podłogi i mycia tej sesji. Rozrzut prób treningowych nie potwierdza fizycznej dokładności; niezależną walidację sprawdzisz w jakości pomiarów lokalnych.",
  "Whole-cycle estimate pending.": "Estymata całego cyklu oczekuje na kwalifikację.",
  "A local total-dose profile can be qualified only after a complete session. Current usage is provisional; missing coverage or an area outside the measured range cannot use that profile.": "Lokalny profil całkowitej dawki można zakwalifikować dopiero po pełnej sesji. Obecne zużycie jest wstępne; niepełne dane lub powierzchnia poza zmierzonym zakresem wykluczają użycie profilu.",

  "The empty signal anchors the estimated level. Only a qualified full cycle can update nominal learning; it is not a physical volume measurement.": "Sygnał pustego zbiornika ustala szacowany poziom. Tylko pełny, zakwalifikowany cykl może aktualizować naukę nominalną; nie jest to fizyczny pomiar objętości.",
  "Confirm the technical settings before saving.": "Przed zapisem potwierdź ustawienia techniczne.",
  "Could not save collection settings. Check technical values and connection.": "Nie zapisano ustawień zbierania. Sprawdź wartości techniczne i połączenie.",
  "Enable this contribution preview": "Włącz podgląd tego wkładu",
  "Held-out maximum error": "Maksymalny błąd niezależnej weryfikacji",
  "I checked these technical settings for future cycles.": "Sprawdziłem te ustawienia techniczne dla przyszłych sprzątań.",
  "I reviewed this exact packet and agree to publish it under CC BY 4.0.": "Sprawdziłem dokładnie ten pakiet i zgadzam się na jego publikację na licencji CC BY 4.0.",
  "Independent accuracy is unverified.": "Niezależna dokładność nie została potwierdzona.",
  "Inspect every field before consent. Download the packet and attach it manually; opening the blank form does not upload it.": "Przed zgodą sprawdź każde pole. Pobierz pakiet i dołącz go ręcznie; otwarcie pustego formularza nie przesyła danych.",
  "Local measurement quality": "Jakość lokalnych pomiarów",
  "Normal tracking continues automatically. Missing wash and device settings can be declared here for future collection. This does not change the robot or old history. Leave unknown values blank; use not_applicable only for settings this device does not have.": "Zwykłe śledzenie działa automatycznie. Tutaj możesz zadeklarować brakujące ustawienia mycia i urządzenia dla przyszłych pomiarów. Nie zmienia to robota ani historii. Nieznane wartości zostaw puste; not_applicable oznacza ustawienie, którego urządzenie nie ma.",
  "Open maintained measurement form": "Otwórz formularz zgłoszenia pomiaru",
  "Prepare optional future measurements": "Przygotuj opcjonalne przyszłe pomiary",
  "Rejected outliers": "Odrzucone próbki odstające",
  "Resolution and training spread": "Rozdzielczość i rozrzut próbek kalibracji",
  "Sample": "Próbka",
  "Save a confirmed physical measurement before contributing.": "Przed udostępnieniem zapisz potwierdzony pomiar fizyczny.",
  "Save collection settings": "Zapisz ustawienia zbierania",
  "Saved for future collection. Old cycles stay unchanged.": "Zapisano dla przyszłych pomiarów. Dawne sprzątania pozostają bez zmian.",
  "Saved physical measurement": "Zapisany pomiar fizyczny",
  "Share a confirmed measurement (optional)": "Udostępnij potwierdzony pomiar (opcjonalnie)",
  "Sharing starts OFF. Select a saved physical measurement, inspect its exact JSON, then consent to publication for this packet. Nothing is sent automatically.": "Udostępnianie jest domyślnie wyłączone. Wybierz zapisany pomiar fizyczny, sprawdź dokładny JSON i wyraź zgodę na publikację tego pakietu. Nic nie jest przesyłane automatycznie.",
  "Technical metadata can identify a device indirectly. GitHub exposes your account. Request withdrawal in the repository; public copies may remain. Unknown context requires maintainer review and never enables a runtime rate.": "Dane techniczne mogą pośrednio identyfikować urządzenie. GitHub pokazuje Twoje konto. Wycofanie zgłoś w repozytorium; publiczne kopie mogą pozostać. Nieznany kontekst wymaga przeglądu maintainera i nie uruchamia współczynnika zużycia.",
  "Unknown; use not_applicable only if absent": "Nieznane; not_applicable tylko przy braku ustawienia",
  "Whole-cycle ml/m² is an experimental total-dose approximation within the measured area range. It does not identify separate wash or floor rates. Training spread excludes unknown systematic bias; outside the measured range, available automatic estimates continue.": "Zużycie całego cyklu w ml/m² to eksperymentalne przybliżenie w zmierzonym zakresie powierzchni. Nie wyznacza osobno dawek mycia i podłogi. Rozrzut próbek nie obejmuje nieznanego błędu systematycznego; poza zakresem pomiarów działają dostępne automatyczne estymaty.",
  "confirmed sample(s)": "potwierdzonych próbek",
  "Observed in HA; declarations cannot override it.": "Odczytane w HA; deklaracja tego nie zastępuje.",
  "Declare only a known technical setting for future cycles.": "Podaj tylko znane ustawienie techniczne dla przyszłych sprzątań.",
  "I always fill this reservoir to full at a detected refill.": "Przy wykrytym dolaniu zawsze napełniam ten zbiornik do pełna.",
  "Future detected refills can qualify nominal full-to-empty learning. This declaration does not measure ml or change previous cycles. Leave it off if you sometimes top up partially.": "Przyszłe wykryte dolewy mogą kwalifikować nominalną naukę pełny–pusty. Deklaracja nie mierzy ml i nie zmienia dawnych cykli. Wyłącz ją, jeśli czasem dolewasz tylko częściowo.",
  "Confirmed full-refill practice (optional)": "Potwierdzona praktyka pełnych dolewów (opcjonalnie)",
  "Contribute confirmed measurements from the History tab. Nominal empty-tank corrections are not physical volume samples.": "Potwierdzone pomiary udostępnisz z zakładki Historia. Nominalne korekty pustego zbiornika nie są próbkami fizycznej objętości.",
  "Closing the lid rebases the estimated level. Full-refill confirmation is required for nominal learning.": "Zamknięcie pokrywy ustawia szacowany poziom od nowa. Nauka nominalna wymaga potwierdzenia pełnego napełnienia.",
  "I always refill to the same full level after these automatic signals.": "Po tych automatycznych sygnałach zawsze napełniam zbiornik do tego samego pełnego poziomu.",
  "This declaration qualifies future automatic refills for nominal learning. It does not measure millilitres or change old cycles. Leave it OFF if a lid or cleared error can occur without a full refill.": "Ta deklaracja kwalifikuje przyszłe automatyczne napełnienia do nauki nominalnej. Nie mierzy mililitrów ani nie zmienia starych cykli. Pozostaw ją wyłączoną, jeśli pokrywa lub ustąpienie błędu nie oznacza pełnego napełnienia.",

  "active": "aktywny",
  "(active profile)": "(aktywny profil)",
  "mop system unknown": "system mopowania nieznany",
  "no estimate": "brak oszacowania",
  "Estimated wash:": "Szacowane mycie:",
  "ml/cycle": "ml/cykl",
  "Source": "Źródło",
  "ml clean-water capacity": "ml pojemności czystej wody",
  "clean-water capacity unknown": "pojemność czystej wody nieznana",
  "m² / fill (tested max)": "m² / napełnienie (maksimum testowe)",
  "m² / charge": "m² / ładowanie",
  "estimated mop modes": "szacowane tryby mopowania",
  "Estimated water usage by mode": "Szacowane zużycie wody według trybu",
  "labelled estimate": "oznaczone oszacowanie",
  "capacity unknown": "pojemność nieznana",
  "tank (floor only)": "zbiornik (tylko podłoga)",
  "No estimate for this model yet.": "Brak oszacowania dla tego modelu.",
  "Mop wash in dock:": "Mycie mopa w stacji:",
  "manufacturer data": "dane producenta",
  "low": "niski",
  "medium": "średni",
  "high": "wysoki",
  "max/deep": "maksymalny/dokładny",
  "Based on owner-device estimates checked against empty-tank signals": "Na podstawie szacunków na urządzeniu właściciela porównanych z sygnałami pustego zbiornika",
  "calibrates automatically.": "kalibruje się automatycznie.",
  "tracked clean-water capacity: dock tank for auto-refill models, otherwise the robot's built-in tank. Published robot and dirty-water capacities are shown separately in the model facts.": "Śledzona pojemność czystej wody: zbiornik stacji w modelach automatycznie dolewających wodę, w pozostałych zbiornik robota. Opublikowane pojemności zbiornika robota i brudnej wody podano osobno w danych modelu.",
  "estimated area the robot cleans on one full tank in given mode.": "Szacowana powierzchnia sprzątania z jednego pełnego zbiornika w danym trybie.",
  "reported area on one battery charge (regardless of water).": "Podana powierzchnia sprzątania na jednym ładowaniu (niezależnie od wody).",
  "Learned from calibrated devices of this model. Unknown capacities stay unknown; the device calibrates its own scale from empty-tank signals.": "Wyuczone na skalibrowanych urządzeniach tego modelu. Nieznane pojemności pozostają nieznane. Skala zużycia uczy się na kompletnych cyklach od dolania do pełna do rozpoznanego opróżnienia.",
  "Owner-device estimate; physical volume not independently measured. Unknown capacities stay unknown; the device calibrates its own scale from empty-tank signals.": "Szacunek na urządzeniu właściciela; objętość fizyczna nie została niezależnie zmierzona. Nieznane pojemności pozostają nieznane. Skala zużycia uczy się na kompletnych cyklach od dolania do pełna do rozpoznanego opróżnienia.",
  "Manufacturer-declared quantity. Unknown capacities stay unknown; the device calibrates its own scale from empty-tank signals.": "Ilość deklarowana przez producenta. Nieznane pojemności pozostają nieznane. Skala zużycia uczy się na kompletnych cyklach od dolania do pełna do rozpoznanego opróżnienia.",
  "Independent review measurement. Unknown capacities stay unknown; the device calibrates its own scale from empty-tank signals.": "Niezależny pomiar w recenzji. Nieznane pojemności pozostają nieznane. Skala zużycia uczy się na kompletnych cyklach od dolania do pełna do rozpoznanego opróżnienia.",
  "Transferred from a closely related model. Unknown capacities stay unknown; the device calibrates its own scale from empty-tank signals.": "Szacunek na podstawie podobnego modelu. Nieznane pojemności pozostają nieznane. Skala zużycia uczy się na kompletnych cyklach od dolania do pełna do rozpoznanego opróżnienia.",
  "Typical for this mop system; calibrates automatically. Unknown capacities stay unknown; the device calibrates its own scale from empty-tank signals.": "Szacunek dla tego systemu mopowania; kalibracja podczas zwykłego używania. Nieznane pojemności pozostają nieznane. Skala zużycia uczy się na kompletnych cyklach od dolania do pełna do rozpoznanego opróżnienia.",
  "Typical for this mop system (labelled estimate). No verified automatic empty-tank signal: confirm refills with Refilled and press \u201cThe tank is empty now\u201d when it runs dry, so the estimate calibrates; or enter your measured rate.": "Szacunek dla tego systemu mopowania. Brak zweryfikowanego automatycznego sygnału pustego zbiornika: potwierdzaj dolanie przyciskiem Dolano, a gdy zbiornik się opróżni, naciśnij \u201eZbiornik jest teraz pusty\u201d, aby szacunek się skalibrował; możesz też wpisać zmierzone zużycie.",
  "Unknown capacities stay unknown; the device calibrates its own scale from empty-tank signals.": "Nieznane pojemności pozostają nieznane. Skala zużycia uczy się na kompletnych cyklach od dolania do pełna do rozpoznanego opróżnienia.",
  "Model not recognised: set the tank capacity to enable percentages.": "Model nie został rozpoznany: ustaw pojemność śledzonego zbiornika, aby włączyć procentowy bilans.",
  "roller": "wałek",
  "rotating": "mopy obrotowe",
  "vibrating": "mop wibrujący",
  "static": "mop statyczny",
  "Needs a refill baseline.": "Potrzebny punkt odniesienia pełnego zbiornika.",
  "Accounting paused.": "Rozliczanie jest wstrzymane.",
  "Measured volume.": "Zmierzona objętość.",
  "The configured sensor for this reservoir takes precedence over all estimates.": "Odczyt przypisanego czujnika tego zbiornika ma pierwszeństwo przed szacunkami.",
  "The water warning does not identify the tracked reservoir. Accounting is unchanged.": "Ostrzeżenie o wodzie nie wskazuje śledzonego zbiornika. Bilans pozostaje bez zmian.",
  "Low-water threshold has no measured remaining volume. It cannot calibrate consumption.": "Próg niskiego poziomu nie podaje zmierzonej pozostałej objętości. Nie może kalibrować zużycia.",
  "Model or accounting signals changed. A new sample baseline is being established.": "Zmieniono model lub sygnały rozliczania. Ustalany jest nowy punkt odniesienia próbki.",
  "The vacuum is missing or unavailable. Accounting is paused.": "Robot nie jest dostępny. Rozliczanie jest wstrzymane.",
  "The configured duration signal is unavailable. No elapsed time is inferred.": "Przypisany sygnał czasu jest niedostępny. Czas nie jest zgadywany.",
  "The authoritative volume sensor is unavailable. Estimates will not replace it.": "Czujnik objętości jest niedostępny. Szacunki go nie zastępują.",
  "Confirm which reservoir the volume sensor measures.": "Potwierdź, który zbiornik mierzy czujnik objętości.",
  "Dock clean-water tank status": "Stan zbiornika czystej wody stacji",
  "Dock dirty-water tank status": "Stan zbiornika brudnej wody stacji",
  "Tank status reports conditions such as empty or missing, not the volume in ml. Recognized states depend on the integration. Water remaining may be estimated; a volume sensor measures it.": "Stan zbiornika informuje np. o pustym lub wyjętym zbiorniku, a nie o objętości w ml. Rozpoznawane stany zależą od integracji. Pozostałą ilość wody można oszacować; czujnik objętości ją mierzy.",
  "Volume sensor must publish mL or L.": "Czujnik objętości musi podawać mL lub L.",
  "Typical for this mop system": "Szacunek dla tego systemu mopowania",
  "Generic mopping estimate": "Początkowy szacunek mopowania",
  "Generic estimate for an unknown model — calibrates after “The tank is empty now”": "Ogólny szacunek dla nieznanego modelu — kalibruje się po „Zbiornik jest teraz pusty”",
  "Based on manufacturer-declared quantities": "Na podstawie ilości deklarowanych przez producenta",
  "Based on an independent review measurement": "Na podstawie niezależnego pomiaru w recenzji",
  "Based on a closely related model": "Na podstawie podobnego modelu",
  "Learned from calibrated robots of this model": "Wyuczone na skalibrowanych robotach tego modelu",
  "Labelled estimate": "Oznaczony szacunek",
  "Recorded": "Zapisane",
  "Effective": "Zastosowana",
  "Tracked reservoir capacity": "pojemność śledzonego zbiornika",
  "capacity": "pojemność",
  "no measurement": "brak pomiaru",
  "source unavailable": "źródło niedostępne",
  "Measured event stream": "Zmierzony strumień zdarzeń",
  "This robot does not expose a signal that shows when it mops (mop attached, mop mode or water level). Map one in Settings → Signal mapping so water use can be estimated.": "Brakuje sygnału określającego mopowanie (zamocowany mop, tryb mopowania lub poziom wody). Przypisz go w Ustawienia → Przypisanie sygnałów.",

  "Accounting status unknown.": "Stan rozliczania nieznany.",
  "No authoritative usage capability was supplied by the integration.": "Integracja nie podała obsługi rozliczania zużycia wody.",
  "Generic mopping estimate; calibrates automatically. Unknown capacities stay unknown; the device calibrates its own scale from empty-tank signals.": "Początkowy szacunek mopowania; kalibracja podczas zwykłego używania. Nieznane pojemności pozostają nieznane. Skala zużycia uczy się na kompletnych cyklach od dolania do pełna do rozpoznanego opróżnienia.",
  "any mode": "dowolny tryb",
  "unknown": "nieznany",
  "Optional support for HA Tools": "Opcjonalne wsparcie HA Tools",
  "Dismiss support link": "Ukryj odnośnik wsparcia",
  "Mop signal needed.": "Potrzebny sygnał mopowania.",
  "Tracked reservoir is empty.": "Śledzony zbiornik jest pusty.",
  "Low-water alert confirmed.": "Potwierdzony niski poziom wody.",
  "Missing rate.": "Brak współczynnika zużycia.",
  "Automatic estimate is paused until an applicable measured calibration rate is available.": "Szacunek jest wstrzymany do czasu uzyskania współczynnika pasującego do tego sprzątania.",
  "Unavailable signal.": "Sygnał niedostępny.",
  "Automatic estimate is waiting for a usable configured same-device status or area signal.": "Szacunek czeka na dostępny sygnał stanu lub powierzchni z tego robota.",
  "Calibrated for this robot.": "Kalibracja tego robota.",
  "Estimating now.": "Trwa szacowanie zużycia.",
  "Estimated usage.": "Szacowane zużycie.",
  "Measured calibration active.": "Kalibracja z pomiarów jest aktywna.",
  "This manual-only model is currently accounting from your measured calibration and same-device signal.": "Zużycie tego modelu jest liczone z Twojej kalibracji pomiarowej i sygnału tego robota.",
  "Manual-only.": "Rozliczanie ręczne.",
  "This model has capacity data but no published automatic usage telemetry. Add calibration and use manual refill to maintain the estimate.": "Znamy pojemność tego modelu, ale nie ma danych o automatycznym zużyciu. Dodaj kalibrację i potwierdzaj dolanie, aby prowadzić szacunek.",
  "Active automatic estimate.": "Trwa automatyczne szacowanie.",
  "Automatic estimate ready.": "Automatyczny szacunek jest gotowy.",

  "Select a recorded cycle. Optionally enter the water measured to refill the same reservoir to its starting level and your measurement resolution. Review the draft before downloading; nothing is uploaded.": "Wybierz zapisane sprzątanie. Opcjonalnie wpisz zmierzoną ilość wody dolanej do tego samego poziomu oraz dokładność pomiaru. Sprawdź szkic przed pobraniem; nic nie jest przesyłane.",
  "Recorded cycle": "Zapisane sprzątanie",
  "Cycle": "Sprzątanie",
  "Measured refill (ml)": "Zmierzona ilość dolanej wody (ml)",
  "Measurement resolution (ml)": "Dokładność pomiaru (ml)",
  "Private measured calibration": "Prywatna kalibracja na podstawie pomiarów",
  "Save a full-to-full refill for this device. Three distinct complete cycles with the same historical settings fit a whole-cycle dose per m². Independent validation cycles never change that fit. Partial cycles, missing context and changed settings cannot be used.": "Zapisz pomiar dolania od pełnego zbiornika do ponownie pełnego. Trzy różne kompletne sprzątania z tymi samymi zapisanymi ustawieniami pozwalają wyznaczyć zużycie całego cyklu na m². Pomiary do niezależnej weryfikacji nie zmieniają kalibracji. Nie można użyć niepełnych cykli, brakujących danych ani zmienionych ustawień.",
  "Instrument": "Przyrząd pomiarowy",
  "Graduated jug": "Dzbanek z podziałką",
  "Scale (water, converted to ml)": "Waga (woda przeliczona na ml)",
  "Flow meter": "Przepływomierz",
  "Sample purpose": "Cel pomiaru",
  "Training": "Kalibracja",
  "Independent validation": "Niezależna weryfikacja",
  "Same full reservoir level before and after; no intermediate refill or unmeasured transfer": "Ten sam pełny poziom zbiornika przed i po sprzątaniu; bez dolania w trakcie ani niezmierzonego przelewania",
  "Complete cycle observed from zero area, with unchanged settings and no interruption": "Pełne sprzątanie obserwowane od zerowej powierzchni, bez zmiany ustawień i przerwania",
  "Save private measurement": "Zapisz pomiar prywatnie",
  "The draft excludes identifiers and dates. Historical settings still need verification; estimates and elapsed time are not physical measurements or active mopping time.": "Szkic pomija identyfikatory i daty. Zapisane ustawienia wymagają sprawdzenia; szacunek wody i czas trwania nie są fizycznym pomiarem ani czasem aktywnego mopowania.",
  "Preview contribution draft": "Podgląd szkicu danych",
  "Contribution draft preview": "Podgląd szkicu danych",
  "Download reviewed draft": "Pobierz sprawdzony szkic",
  "No recorded cycle available.": "Brak zapisanych sprzątań.",
  "historical context": "dane zapisane podczas sprzątania",
  "complete single-context cycle": "pełne sprzątanie z niezmiennymi ustawieniami",
  "measured area": "zmierzona powierzchnia",
  "Not ready for fitting:": "Brak danych do kalibracji:",
  "Current settings cannot fill historical gaps.": "Bieżące ustawienia nie uzupełniają braków w historii.",
  "Historical context and complete area are recorded. Confirm the physical measurement boundaries below.": "Zapisano ustawienia i pełną powierzchnię. Poniżej potwierdź warunki fizycznego pomiaru.",
  "Enter measured ml and resolution, then confirm both measurement boundaries.": "Wpisz zmierzoną ilość wody i dokładność pomiaru, a następnie potwierdź oba warunki pomiaru.",
  "Saved privately.": "Zapisano prywatnie.",
  "sample(s)": "pomiarów",
  "device calibration available within its measured area range. Independent accuracy remains separate.": "kalibracja urządzenia dostępna w zmierzonym zakresie powierzchni. Dokładność wymaga niezależnej weryfikacji.",
  "for these settings; at least three distinct training cycles are needed.": "dla tych ustawień; potrzebne są co najmniej trzy różne sprzątania do kalibracji.",
  "Could not save. Check complete historical context, measurement boundaries, duplicate cycle and connection.": "Nie udało się zapisać. Sprawdź zapisane dane i warunki pomiaru, powtórzenie tego samego sprzątania oraz połączenie.",
  "Enter both measured refill and a positive resolution in ml.": "Wpisz zmierzoną ilość dolanej wody oraz dodatnią dokładność pomiaru w ml.",
  "Preparing preview…": "Przygotowywanie podglądu…",
  "Could not download the reviewed draft. Please try again.": "Nie udało się pobrać sprawdzonego szkicu. Spróbuj ponownie.",
  "Review every field. Missing context must be completed before submission. Nothing has been uploaded.": "Sprawdź każde pole. Uzupełnij brakujące dane przed wysłaniem. Nic nie zostało przesłane.",
  "Could not prepare the draft. Check the connection and recorded cycle, then retry.": "Nie udało się przygotować szkicu. Sprawdź połączenie i zapisane sprzątanie, a następnie spróbuj ponownie.",
  "Model identifier": "Identyfikator modelu",
  "Retail variant": "Wariant sprzedażowy",
  "Dock variant": "Wariant stacji",
  "Firmware": "Oprogramowanie urządzenia",
  "Integration": "Integracja",
  "Integration version": "Wersja integracji",
  "Reservoir": "Zbiornik",
  "Action": "Czynność",
  "Route": "Trasa",
  "Passes": "Liczba przejazdów",
  "Mop wash mode": "Tryb mycia mopa",
  "Mop wash frequency": "Częstotliwość mycia mopa",
  "Mop wash temperature": "Temperatura mycia mopa",
  "Adaptive mode": "Tryb adaptacyjny",
  "Detergent mode": "Tryb detergentu",
  "Task scope": "Zakres sprzątania",
  "Suction level": "Siła odkurzania",
  "Carpet policy": "Zachowanie na dywanach",
  "Model": "Model",
  "Tank": "Zbiornik",
  "Water usage (ml/m²)": "Zużycie wody (ml/m²)",
  "Coverage / tank": "Powierzchnia na zbiornik",
  "Coverage / charge": "Powierzchnia na ładowanie",
  "Notes": "Uwagi",

  "Share this model’s calibration summary to help improve initial estimates. Nothing is sent automatically: review the data and submit it yourself. The summary contains model, mop system, integration, capacity and tank calibration results; it excludes device names, identifiers, accounts, dates, rooms, maps, areas and firmware. Your GitHub username is visible on the issue.": "Udostępnij podsumowanie kalibracji tego modelu, aby pomóc ulepszyć początkowe szacunki. Nic nie jest wysyłane automatycznie: sprawdź dane i wyślij je samodzielnie. Podsumowanie zawiera model, system mopowania, integrację, pojemność i wyniki kalibracji zbiornika; pomija nazwy i identyfikatory urządzeń, konta, daty, pomieszczenia, mapy, powierzchnie i oprogramowanie. Na zgłoszeniu będzie widoczna Twoja nazwa użytkownika GitHub.",
  "Home Assistant reports no assignable entities for": "Home Assistant nie zgłasza sygnałów do przypisania dla",
  "The robot’s sensors must belong to the same HA device before they can be selected here.": "Czujniki robota muszą należeć do tego samego urządzenia HA, aby można je było tutaj wybrać.",
  "Optional measurements and contribution drafts": "Opcjonalne pomiary i szkice danych",
  "Normal water tracking does not require these measurements. Use them only if you want to provide independently measured data.": "Zwykłe liczenie wody nie wymaga tych pomiarów. Użyj ich tylko wtedy, gdy chcesz dodać niezależnie zmierzone dane.",
  "Current session": "Bieżące sprzątanie",
  "Area cleaned": "Posprzątana powierzchnia",
  "Water used": "Zużycie wody",
  "Duration": "Czas",
  "Today": "Dzisiaj",
  "Yesterday": "Wczoraj",
  "Last Session (HA)": "Ostatnie sprzątanie (HA)",
  "Logged Sessions": "Zapisane sprzątania",
  "No session history available. Start a cleaning to record sessions.": "Brak historii. Sprzątania będą zapisywane automatycznie.",
  "Log Manual Session": "Dodaj sprzątanie ręcznie (opcjonalnie)",
  "Area m²": "Powierzchnia m²",
  "Water ml": "Woda ml",
  "Duration (e.g. 45m)": "Czas (np. 45m)",
  "Log": "Dodaj",
  "Dismiss": "Ukryj podpowiedź",
  "All Devices": "Wszystkie roboty",
  "This Week (logged)": "Ostatnie 7 dni (zapisane)",
  "sessions": "sprzątania",
  "m² cleaned": "m² powierzchni",
  "L water": "L wody",
  "known": "z danymi",
  "Robot configuration database": "Baza modeli robotów",
  "Mode Legend": "Poziomy podawania wody",
  "Gentle water output": "Łagodne podawanie wody",
  "Standard water output": "Standardowe podawanie wody",
  "High water output": "Intensywne podawanie wody",
  "Deep cleaning": "Dokładne sprzątanie",
  "Sources": "Źródła",
  "Profile refreshed. Your calibration and history are preserved.": "Model został odświeżony. Kalibracja i historia zostały zachowane.",
  "Could not refresh the profile. Please try again.": "Nie udało się odświeżyć modelu. Spróbuj ponownie.",
  "Enter at least one calibration value.": "Wpisz co najmniej jedną własną wartość.",
  "Saving to Home Assistant…": "Zapisywanie w Home Assistant…",
  "Saved. Refill options apply right away.": "Zapisano. Sposoby dolania działają od razu.",

  "Signal mapping": "Przypisanie sygnałów",
  "Automatic": "Automatycznie",
  "currently bound": "obecne przypisanie",
  "several candidates found — please confirm": "Znaleziono kilka sygnałów — wybierz właściwy",
  "Save signal mapping": "Zapisz przypisania",
  "Vacuum status": "Stan robota",
  "Cleaned area": "Posprzątana powierzchnia",
  "Cleaning time": "Czas sprzątania",
  "Mop mode": "Tryb przejazdu",
  "Water output level": "Poziom podawania wody",
  "Cleaning mode": "Rodzaj sprzątania",
  "Mop attached": "Mop zamocowany",
  "Water tank attached": "Zbiornik zamocowany",
  "Water shortage": "Brak wody",
  "Dock clean water": "Czysta woda w stacji",
  "Dock dirty water": "Brudna woda w stacji",
  "Help improve estimates (optional, beta)": "Pomóż ulepszyć szacunki (opcjonalnie, beta)",
  "Copy summary": "Kopiuj podsumowanie",
  "Submit on GitHub": "Wyślij na GitHub",
  "I want to share calibration summaries without robot identifiers": "Chcę udostępniać podsumowania kalibracji bez identyfikatorów robota",
  "Nothing to share yet: the summary becomes available after the first calibrated empty tank.": "Nie ma jeszcze danych do udostępnienia. Podsumowanie pojawi się po pierwszym zbiorniku przyjętym do kalibracji.",
  "Add a robot first. Signal assignments are stored for each robot separately.": "Najpierw dodaj robota. Przypisania sygnałów zapisujemy osobno dla każdego robota.",
  "Signals are detected automatically. Choose a signal here to replace automatic detection; choose Automatic to restore it.": "Sygnały są wykrywane automatycznie. Wybierz sygnał tutaj, aby zastąpić wykrywanie; wybierz Automatycznie, aby je przywrócić.",

  "Refresh updates robot recognition from Home Assistant. Your tank sizes, calibration, signal assignments and history are kept.": "Odświeżenie aktualizuje rozpoznanie robota z Home Assistant. Twoje pojemności, kalibracja, przypisane sygnały i historia zostają zachowane.",
  "Use measured water loss for this reservoir and mode. A whole-cycle dock measurement includes washes: do not also enter a wash dose for that same water. Capacity and advertised floor coverage are not consumption measurements. The scope applies only to rates you enter here; changing the tank size restarts this robot's learned correction.": "Użyj zmierzonego ubytku wody z tego zbiornika i trybu. Pomiar całego cyklu obejmuje mycia w stacji: nie dodawaj wtedy osobnej dawki mycia dla tej samej wody. Pojemność i deklarowana powierzchnia sprzątania nie są pomiarami zużycia. Zakres dotyczy tylko wpisanych tutaj stawek; zmiana pojemności rozpoczyna uczenie korekty tego robota od nowa.",
  "Model details link to their sources. Water usage is an estimate unless a physical water sensor measures it.": "Dane modeli mają odnośniki do źródeł. Zużycie wody jest oszacowaniem, chyba że mierzy je fizyczny czujnik.",
  "HA Consumables": "Części do wymiany",
  "Custom Maintenance": "Własne czynności konserwacji",
  "Add Maintenance Item": "Dodaj czynność konserwacji",
  "Name (e.g. Clean sensors)": "Nazwa (np. Wyczyść czujniki)",
  "Every N days": "Co ile dni",
  "Maintenance icon": "Ikona konserwacji",
  "Wrench": "Klucz",
  "Brush": "Szczotka",
  "Filter": "Filtr",
  "Task": "Czynność",
  "Container": "Zbiornik",
  "Add": "Dodaj",
  "Mark as done today": "Oznacz jako wykonane dzisiaj",
  "Delete": "Usuń",
  "Calibration measurement scope": "Zakres własnego pomiaru",
  "Whole cycle (includes dock washes)": "Cały cykl (łącznie z myciem mopów)",
  "Floor only (dock washes measured separately)": "Sama podłoga (mycia mopów liczone osobno)",
  "Measured water use (ml/active minute)": "Zmierzone zużycie (ml na minutę pracy)",
  "Robot tank (ml)": "Zbiornik robota (ml)",
  "Mop washing (ml/cycle)": "Mycie mopów (ml na mycie)",
  "Coverage / charge (m²)": "Powierzchnia na ładowanie (m²)",
  "Remaining water at low-water alert (%)": "Pozostała woda przy ostrzeżeniu (%)",
  "Mopping modes — mode name and ml/m² usage:": "Tryby mopowania — nazwa i zużycie w ml/m²:",
  "+ Add mode": "+ Dodaj tryb",
  "Save": "Zapisz",
  "Clear": "Wyczyść",
  "Mopping mode name": "Nazwa trybu mopowania",
  "Measured ml per square metre": "Zmierzone ml na metr kwadratowy",
  "Missing your robot or have more accurate data?": "Brakuje Twojego robota lub masz dokładniejsze dane?",
  "Report data or correction on GitHub": "Zgłoś dane lub poprawkę na GitHub",
  "Effective calibration layers:": "Zastosowane ustawienia:",
  "default → resolved profile → device": "domyślne → rozpoznany profil → robot",
  "no device capacity override": "bez własnej pojemności robota",
  "Estimate evidence:": "Podstawa oszacowania:",
  "not available": "niedostępne",
  "Distinct reservoirs:": "Osobne zbiorniki:",
  "No maintenance data available. Add your own items below.": "Brak danych konserwacji. Poniżej możesz dodać własne czynności.",
  "Main Brush": "Szczotka główna",
  "Side Brush": "Szczotka boczna",
  "Sensor Cleaning": "Czyszczenie czujników",
  "Dock Brush": "Szczotka stacji",
  "Dock Strainer": "Sitko stacji",
  "After filling the tank, press Refilled in the Water tab. You can also use the other refill methods.": "Po dolaniu do pełna naciśnij Dolano w zakładce Woda. Możesz też używać pozostałych sposobów.",
  "A cleared empty-tank alarm starts a new balance. Confirm a full refill unless the full-refill practice was already enabled. Disable this option if the alarm can clear without refilling.": "Ustąpienie alarmu pustego zbiornika rozpoczyna nowy bilans. Potwierdź pełne dolanie, chyba że deklaracja pełnego dolewania była już włączona. Wyłącz tę opcję, jeśli alarm może ustąpić bez dolania.",
  "Choose a Home Assistant button. Pressing it confirms a full refill. Add it to a dashboard or connect it to a physical button.": "Wybierz przycisk Home Assistant. Naciśnięcie potwierdza dolanie do pełna. Dodaj go do pulpitu lub połącz z przyciskiem fizycznym.",
  "With supported refill and empty-tank signals, calibration learns during normal cleaning. You do not need to test each mode. The measurements below are optional overrides.": "Kalibracja uczy się podczas zwykłego sprzątania, gdy dostępne są sygnały dolania i pustego zbiornika. Nie musisz mierzyć każdego trybu. Poniższe pomiary są opcjonalnymi własnymi ustawieniami.",
  "Your measurements (optional)": "Własne pomiary (opcjonalnie)",
  "click to expand": "kliknij, aby rozwinąć",
  "Refresh detected profile": "Odśwież rozpoznany model",
  "Device management, tank reset methods and automations.": "Roboty, wykrywanie dolania i automatyzacje.",
  "Devices": "Roboty",
  "Add, remove, or discover vacuum cleaners in Home Assistant.": "Dodaj, usuń lub wyszukaj roboty w Home Assistant.",
  "Discovered vacuums (not configured)": "Wykryte roboty oczekujące na dodanie",
  "Manually added": "Dodane ręcznie",
  "Manual vacuum addition": "Ręczne dodawanie robota",
  "Enter vacuum entity_id if auto-discovery didn't find it": "Wpisz identyfikator encji vacuum, jeśli robot nie został wykryty.",
  "+ Add": "+ Dodaj",
  "Remove": "Usuń",
  "Tank reset methods": "Rozpoznawanie dolania",
  "Choose how Home Assistant detects a possible refill. A lid or cleared alarm needs full-tank confirmation unless you declared a full-refill practice.": "Wybierz, jak Home Assistant wykrywa możliwe dolanie. Pokrywa lub ustąpienie alarmu wymaga potwierdzenia pełnego zbiornika, chyba że zadeklarowano praktykę napełniania do pełna.",
  "On": "Włączone",
  "Off": "Wyłączone",
  "not available for this robot": "niedostępne dla tego robota",
  "Refilled button in this card": "Przycisk Dolano w tej karcie",
  "Automatic from the dock": "Automatycznie ze stacji",
  "Refill automatically when the dock's empty-tank error clears": "Rozpoznawaj dolanie, gdy stacja skasuje błąd pustego zbiornika",
  "Dashboard or physical button": "Przycisk na pulpicie lub przycisk fizyczny",
  "— Not used —": "— Nieużywane —",
  "+ Create input_button": "+ Utwórz przycisk",
  "Tank lid or door sensor": "Czujnik pokrywy zbiornika",
  "Automation, script or NFC tag": "Automatyzacja, skrypt lub tag NFC",
  "Call this action from anything in Home Assistant:": "Wywołaj tę akcję w Home Assistant:",
  "Save refill options": "Zapisz sposoby dolania",
  "Add the robot at any time. A complete water balance starts after a detected refill or confirmation that the tank is full.": "Możesz dodać robota w dowolnej chwili. Pełny bilans rozpocznie się po rozpoznanym dolaniu lub potwierdzeniu pełnego zbiornika.",
  "No Water": "Brak zbiornika",
  "EMPTY": "PUSTY",
  "LOW WATER": "MAŁO WODY",
  "Unknown": "Nieznane",
  "Critical": "Krytycznie mało",
  "Low": "Mało",
  "Cleaning": "Sprzątanie",
  "Idle": "Bezczynny",
  "Mop washing": "Mycie mopa",
  "Last session": "Ostatnia sesja",
  "Filter life": "Żywotność filtra",
  "days": "dni",
  "Never": "Nigdy",
  "Just now": "Przed chwilą",
  "Physical transfer balance": "Bilans przepływu fizycznego",
  "Transfer source": "Źródło przepływu",
  "External supply": "Dopływ zewnętrzny",
  "External drain": "Odpływ zewnętrzny",
  "Consumption method": "Metoda zużycia",
  "Evidence tier": "Poziom dowodów",
  "Estimate label": "Opis oszacowania",
  "Declared quantity": "Deklarowana ilość",
  "Estimate basis": "Podstawa oszacowania",
  "Estimate limitations": "Ograniczenia oszacowania",
  "Consumption profile": "Profil zużycia",
  "Dataset version": "Wersja zbioru danych",
  "Consumption evidence": "Dowody zużycia",
  "Observed holdout maximum error": "Zaobserwowany maksymalny błąd walidacji",
  "Independent accuracy": "Niezależna dokładność",
  "Applicable exposure": "Zakres zastosowania",
  "Integration adapter": "Adapter integracji",
  "Signal contract": "Kontrakt sygnałów",
  "Mop accounting gate": "Warunek rozliczania mopowania",
  "Profile": "Profil",
  "Resolution": "Rozpoznanie",
  "Tracked reservoir": "Śledzony zbiornik",
  "Not specified": "Nieokreślony",
  "Accounting": "Rozliczanie",
  "Active-time conversion": "Przelicznik czasu pracy",
  "Mop system": "System mopowania",
  "Estimated accuracy": "Szacowana dokładność",
  "Last empty tanks": "Ostatnie puste zbiorniki",
  "Calibration check": "Sprawdzenie kalibracji",
  "Water level": "Poziom wody",
  "Signal gaps bridged": "Uzupełnione przerwy sygnału",
  "Recent refills": "Ostatnie dolania",
  "Device calibration": "Kalibracja robota",
  "Water anchor": "Punkt odniesienia wody",
  "Tank percentages": "Procenty zbiorników",
  "Measured event stream": "Zmierzony strumień zdarzeń",
  "Derived estimate, calibrated on this robot": "Oszacowanie pochodne skalibrowane dla tego robota",
  "Derived estimate": "Oszacowanie pochodne",
  "Measured calibration": "Zmierzona kalibracja",
  "Measured": "Zmierzone",
  "Not measured": "Nie zmierzono",
  "affirmative mop mode or attachment required": "wymagany potwierdzony tryb mopowania lub założony mop",
  "An unusual tank result waits for the next tank to confirm it": "Nietypowy wynik zbiornika czeka na potwierdzenie następnym zbiornikiem",
  "Labelled estimate: cleaned area × route/water level + dock washes": "Opisane oszacowanie: umyta powierzchnia × trasa/poziom wody + mycia w stacji",
  "Refilled button": "przycisk Dolano",
  "automation / script": "automatyzacja / skrypt",
  "refill button": "przycisk dolania",
  "tank lid": "pokrywa zbiornika",
  "station alarm cleared": "alarm stacji ustąpił",
  "clean tank taken out and back": "zbiornik czystej wody wyjęty i włożony",
  "full: lid opened and clean tank taken out": "pełny: otwarta pokrywa i wyjęty zbiornik czystej wody",
  "full: refilled after the empty alarm": "pełny: dolano po alarmie braku wody",
  "Last tank event": "Ostatnie zdarzenie zbiornika",
  "Settings changed; the forecast returns after 3 mopping runs with these settings (recorded: {n} of 3)": "Ustawienia się zmieniły; prognoza wróci po 3 sprzątaniach z mopem przy tych ustawieniach (zapisane: {n} z 3)",
  "full confirmed by user": "pełność potwierdzona przez użytkownika",
  "full confirmed by automation": "pełność potwierdzona przez automatyzację",
  "full-refill practice enabled": "zadeklarowana praktyka pełnego napełniania",
  "Previous refill confirmed; recorded consumption retained.": "Potwierdzono wcześniejsze dolanie; zachowano naliczone zużycie.",
  "earlier version": "wcześniejsza wersja",
  "Refilled button (device page)": "przycisk Dolano (strona urządzenia)",
  "confirmed in Repairs": "potwierdzono w Naprawach",
  "Calibration": "Kalibracja",
  "Tracked tank": "Śledzony zbiornik",
  "Model reference": "Dane modelu",
  "Mop": "Mop",
  "Est. area/charge": "Szac. powierzchnia na ładowanie",
  "Est. floor area/tank": "Szac. powierzchnia na zbiornik",
  "standard route, excl. washes": "standardowa trasa, bez mycia mopów",
  "Estimated water usage per m²": "Szacowane zużycie wody na m²",
  "Configured base usage per m²": "Ustawione bazowe zużycie na m²",
  "Usage recorded.": "Zużycie zapisane.",
  "Water": "Woda",
  "Maint.": "Konserwacja",
  "History": "Historia",
  "Stats": "Statystyki",
  "Database": "Baza modeli",
  "Settings": "Ustawienia",
  "Recorded consumption is retained between mopping and mop-wash events. Accounting continues when supported water-use signals are observed.": "Zapisane zużycie pozostaje zachowane między mopowaniem a myciem mopów. Naliczanie jest kontynuowane po otrzymaniu sygnałów zużycia wody.",
  "Configured rates; accuracy is not verified.": "Ustawione stawki; dokładność nie została zweryfikowana.",
  "whole cycle, including washes": "cały cykl, z myciem mopów",
  "Dock Status": "Stan stacji",
  "Clean Water Box": "Zbiornik czystej wody",
  "Dirty Water Box": "Zbiornik brudnej wody",
  "Water Shortage": "Niedobór wody",
  "Mop Pad": "Nakładka mopa",
  "Empty": "Pusty",
  "Not installed": "Nie zamontowano",
  "Out / not installed": "Pusty / nie zamontowano",
  "Full — empty it": "Pełny — opróżnij",
  "Shortage!": "Brakuje wody!",
  "Normal": "W normie",
  "Drying...": "Suszenie…",
  "Attached": "Założona",
  "Detached": "Zdjęta",
  "Physical": "Fizyczny",
  "Recorded estimate (incomplete)": "Zapisane oszacowanie (niepełne)",
  "Water balance incomplete.": "Bilans wody jest niepełny.",
  "Consumption from available signals is still recorded. The recorded estimate may omit earlier usage, so remaining water is unknown. Refill the tracked tank to full and confirm to restore the balance.": "Zużycie z dostępnych sygnałów jest nadal zapisywane. Zapisane oszacowanie może pomijać wcześniejsze zużycie, więc pozostała ilość wody jest nieznana. Napełnij śledzony zbiornik do pełna i potwierdź, aby przywrócić bilans.",
  "Balanced": "Zbilansowany",
  "Unknown model": "Nieznany model",
  "This device doesn't track water levels": "Śledzenie wody nie jest skonfigurowane dla tego urządzenia",
  "No estimate for this model yet; set the tank capacity to enable tracking.": "Brak oszacowania dla tego modelu. Ustaw pojemność śledzonego zbiornika, aby włączyć bilans wody.",
  "Tank capacity saved. No built-in consumption estimate for this model.": "Pojemność zbiornika zapisana. Brak wbudowanego oszacowania zużycia dla tego modelu.",
  "Automatic consumption accounting needs a matching water-use rate and mopping signals.": "Automatyczne rozliczanie zużycia wymaga odpowiedniego tempa zużycia wody i sygnałów mopowania.",
  "Measured water use per minute": "Zmierzone zużycie na minutę",
  "Robot tank": "Zbiornik robota",
  "Mop wash": "Mycie mopa",
  "Coverage": "Powierzchnia",
  "must be greater than zero": "musi być większe od zera",
  "Low-water remaining percentage must be between 0 and 50": "Pozostała woda przy alarmie musi mieścić się między 0 a 50%",
  "Estimated cleaning speed must be greater than zero and at most 5 m²/min": "Szacowana prędkość sprzątania musi być większa od zera i nie większa niż 5 m²/min",
  "Each mopping mode needs a name and a value greater than zero": "Każdy tryb mopowania musi mieć nazwę i wartość większą od zera",
  "Could not save:": "Nie zapisano:",
  "Could not save. Try again.": "Nie udało się zapisać. Spróbuj ponownie.",
  "Saving…": "Zapisywanie…",
  "Could not save calibration. Please try again.": "Nie udało się zapisać kalibracji. Spróbuj ponownie.",
  "Saved in Home Assistant for this device.": "Zapisano w Home Assistant dla tego urządzenia.",
  "Could not clear calibration. Please try again.": "Nie udało się usunąć kalibracji. Spróbuj ponownie.",
  "Custom calibration cleared.": "Usunięto własną kalibrację.",
  "Completed mop washes (absolute integer counter)": "Ukończone mycia mopa (bezwzględny licznik całkowity)",
  "Device": "Urządzenie",
  "Device removed": "Usunięto urządzenie",
  "Could not remove device. Please try again.": "Nie udało się usunąć urządzenia. Spróbuj ponownie.",
  "Overdue": "Po terminie",
  "The water counter is not ready yet. Check the vacuum entity configuration.": "Licznik wody nie jest jeszcze gotowy. Sprawdź konfigurację encji robota.",
  "e.g.": "np.",
  "Creating…": "Tworzenie…",
  "Created": "Utworzono",
  "Helper created. Press Save refill options to use it.": "Utworzono pomocnika. Naciśnij Zapisz opcje dolewania, aby go użyć.",
  "No vacuum selected.": "Nie wybrano robota.",
  "Could not save signal mapping. Please try again.": "Nie udało się zapisać mapowania sygnałów. Spróbuj ponownie.",
  "Saved — signal mapping applied.": "Zapisano — mapowanie sygnałów działa.",
  "Must start with vacuum.": "Musi zaczynać się od vacuum.",
  "Added": "Dodano",
  "Already added": "Już dodany",
  "Vacuum": "Robot",
  "An earlier version created these automations:": "Wcześniejsza wersja utworzyła te automatyzacje:",
  "The options above now reset the tank directly. If a helper with this name exists, the automation also sets it to 0; keep the automation if that helper is your own counter:": "Powyższe opcje zerują teraz zbiornik bezpośrednio. Jeśli istnieje pomocnik o tej nazwie, automatyzacja ustawia go też na 0; zachowaj ją, jeśli to Twój własny licznik:",
};
const VWM_WATER_TEXT_IT = {
  "Will the water last?": "L'acqua basterà?",
  "About": "Circa",
  "cleanings": "pulizie",
  "The forecast appears after 3 mopping runs (recorded: {n} of 3)": "La previsione compare dopo 3 lavaggi (registrati: {n} di 3)",
  "Forecast unavailable: tank balance or consumption profile is unknown.": "Previsione non disponibile: il bilancio del serbatoio o il profilo di consumo non è noto.",
  "Uncertainty range unavailable": "Margine di incertezza non disponibile",
  "How certain is the estimate?": "Quanto è affidabile la stima?",
  "Estimated range; not a physical volume measurement.": "Intervallo stimato; non è una misura fisica del volume.",
  "Comparison with the station signal, not a physical measurement.": "Confronto con il segnale della base, non è una misura fisica.",
  "Chart": "Grafico",
  "Data": "Dati",
  "Tank": "Serbatoio",
  "Error before learning": "Errore prima dell'apprendimento",
  "Learning": "Apprendimento",
  "Accepted": "Accettato",
  "Not learned": "Non appreso",
  "Reason unavailable": "Motivo non disponibile",
  "I confirm there are no unmeasured transfers or other water uses from this tank during a measurement cycle.": "Confermo che durante un ciclo di misura questo serbatoio non ha altri trasferimenti o usi d'acqua non misurati.",
  "Manufacturer data — limited estimate; not used automatically": "Dati del produttore: stima limitata, non usata automaticamente",
  "No empty-tank history yet": "Nessuno svuotamento registrato finora",
  "Typical error": "Errore tipico",
  "Typical error after 3 accepted tanks": "Errore tipico dopo 3 serbatoi accettati",
  "Estimate uncertainty": "Incertezza della stima",
  "Uncertainty from": "Incertezza ricavata da",
  "Settings in the estimate": "Impostazioni nella stima",
  "Not reported by the integration": "Non comunicato dall'integrazione",
  "Error": "Errore",
  "Warning threshold (%)": "Soglia di avviso (%)",
  "Critical threshold (%)": "Soglia critica (%)",
  "Save thresholds": "Salva le soglie",
  "Thresholds saved": "Soglie salvate",
  "Enter thresholds from 1 to 99%; critical must be lower than warning.": "Inserisci soglie da 1 a 99%; quella critica deve essere inferiore a quella di avviso.",
  "Could not save thresholds. Try again.": "Impossibile salvare le soglie. Riprova.",
  "Only an administrator can change integration thresholds.": "Solo un amministratore può modificare le soglie dell'integrazione.",
  "Card YAML overrides this threshold": "Il codice YAML della scheda sostituisce questa soglia",
  "Create a reminder from the blueprint": "Crea un promemoria dal blueprint",
  "The automation has its own threshold; changing these defaults does not change existing reminders.": "L'automazione ha una soglia propria; cambiare questi valori predefiniti non modifica i promemoria esistenti.",
  "At this tank capacity": "Con questa capacità del serbatoio",
  "Maintenance": "Manutenzione",
  "How it works": "Come funziona",
  "Details": "Dettagli",
  "Calibration and measurements": "Calibrazione e misure",
  "Robots": "Robot",
  "Refilling": "Rabbocco",
  "Thresholds and reminders": "Soglie e promemoria",
  "Notifications": "Notifiche",
  "Signals": "Segnali",
  "Model and capacity": "Modello e capacità",
  "Settings sections": "Sezioni delle impostazioni",
  "signals": "segnali",
  "automatic": "automatici",
  "manual": "manuali",
  "No station alert": "Nessun avviso dalla base",
  "Station needs attention": "La base richiede attenzione",
  "Card appearance and sensor overrides remain in the dashboard YAML editor.": "L'aspetto della scheda e i sensori scelti a mano restano nell'editor YAML della plancia.",
  "Water needs attention": "L'acqua richiede attenzione",
  "Tracked tank: empty anchor": "Serbatoio monitorato: riferimento di vuoto",
  "Tank empty": "Serbatoio vuoto",
  "Tank empty — press Refilled after filling": "Serbatoio vuoto: premi Riempito dopo averlo riempito",
  "Refill the tank to resume the forecast.": "Riempi il serbatoio per riavere la previsione.",
  "The level is a VWM estimate, not a physical volume measurement.": "Il livello è una stima di VWM, non una misura fisica del volume.",
  "Only a qualified full cycle can update nominal learning.": "Solo un ciclo completo valido può aggiornare l'apprendimento nominale.",
  "Marked with “The tank is empty now”": "Segnato con «Il serbatoio ora è vuoto»",
  "Station signal": "Segnale della base",
  "Tracked tank: low-water anchor": "Serbatoio monitorato: riferimento di acqua bassa",
  "VWM estimate": "Stima di VWM",
  "Critical water level": "Livello dell'acqua critico",
  "Station reports water shortage": "La base segnala mancanza d'acqua",
  "Clean water tank removed": "Serbatoio dell'acqua pulita rimosso",
  "Clean water tank empty or not installed": "Serbatoio dell'acqua pulita vuoto o non inserito",
  "Dirty water tank removed": "Serbatoio dell'acqua sporca rimosso",
  "Dirty water tank full": "Serbatoio dell'acqua sporca pieno",
  "Check the listed tanks. Empty the dirty-water tank or put it back in place.": "Controlla i serbatoi indicati. Svuota il serbatoio dell'acqua sporca o rimettilo al suo posto.",
  "Refill needed — the tracked tank is empty.": "Serve un rabbocco: il serbatoio monitorato è vuoto.",
  "Last accounting interruption": "Ultima interruzione del conteggio",
  "Interruption reason codes": "Codici del motivo dell'interruzione",
  "Reported area": "Superficie comunicata",
  "Area at interruption": "Superficie all'interruzione",
  "Area change / limit": "Variazione / limite della superficie",
  "Observation interval": "Intervallo di osservazione",
  "VWM version at interruption": "Versione di VWM all'interruzione",
  "Balance restored": "Bilancio ripristinato",
  "Learning status": "Stato dell'apprendimento",
  "Learned tanks": "Serbatoi appresi",
  "Correction factor": "Fattore di correzione",
  "Check the tanks": "Controlla i serbatoi",
  "Check the listed tanks. Refill the tracked clean-water tank, then confirm Refilled.": "Controlla i serbatoi indicati. Riempi il serbatoio monitorato dell'acqua pulita, poi conferma con Riempito.",
  "Time unavailable": "Ora non disponibile",
  "Source": "Origine",
  "Station water-shortage sensor": "Sensore di mancanza d'acqua della base",
  "Clean-water sensor": "Sensore dell'acqua pulita",
  "Dirty-water sensor": "Sensore dell'acqua sporca",
  "No alert from this sensor": "Nessun avviso da questo sensore",
  "Station signal unavailable": "Segnale della base non disponibile",
  "Level anchored by an estimate; this is not a physical volume measurement.": "Livello riferito a una stima; non è una misura fisica del volume.",
  "Recorded floor doses": "Consumi registrati sul pavimento",
  "Recorded mop-wash doses": "Consumi registrati per il lavaggio dei panni",
  "Recorded whole-cycle doses": "Consumi registrati per ciclo completo",
  "Recorded sensor doses": "Consumi registrati dal sensore",
  "Dose provenance": "Origine dei consumi",
  "Recorded since this ledger started; nominal level anchors are separate. A measured profile is still a prediction for later sessions.": "Registrato dall'inizio di questo registro; i riferimenti di livello nominali sono separati. Anche un profilo misurato resta una previsione per le sessioni successive.",
  "HA signal unavailable; declarations cannot override it.": "Segnale di HA non disponibile; le dichiarazioni non possono sostituirlo.",
  "Physical whole-cycle calibration.": "Calibrazione fisica a ciclo completo.",
  "The completed session uses a confirmed local total-dose profile within its measured area range. It replaces that session’s floor and wash estimate. Training spread is not verified physical accuracy; see local measurement quality for independent validation.": "La sessione terminata usa un profilo locale confermato di consumo totale, entro la superficie misurata. Sostituisce la stima di pavimento e lavaggi di quella sessione. La dispersione dell'apprendimento non è una precisione fisica verificata; per la verifica indipendente vedi la qualità delle misure locali.",
  "Whole-cycle estimate pending.": "Stima a ciclo completo in attesa.",
  "A local total-dose profile can be qualified only after a complete session. Current usage is provisional; missing coverage or an area outside the measured range cannot use that profile.": "Un profilo locale di consumo totale può essere accettato solo dopo una sessione completa. Il consumo attuale è provvisorio; se manca la superficie o è fuori dall'intervallo misurato, il profilo non si può usare.",
  "The empty signal anchors the estimated level. Only a qualified full cycle can update nominal learning; it is not a physical volume measurement.": "Il segnale di vuoto fissa il livello stimato. Solo un ciclo completo valido può aggiornare l'apprendimento nominale; non è una misura fisica del volume.",
  "Confirm the technical settings before saving.": "Conferma le impostazioni tecniche prima di salvare.",
  "Could not save collection settings. Check technical values and connection.": "Impossibile salvare le impostazioni di raccolta. Controlla i valori tecnici e la connessione.",
  "Enable this contribution preview": "Attiva l'anteprima del contributo",
  "Held-out maximum error": "Errore massimo sui dati di verifica",
  "I checked these technical settings for future cycles.": "Ho controllato queste impostazioni tecniche per i cicli futuri.",
  "I reviewed this exact packet and agree to publish it under CC BY 4.0.": "Ho controllato esattamente questo pacchetto e accetto di pubblicarlo con licenza CC BY 4.0.",
  "Independent accuracy is unverified.": "La precisione indipendente non è verificata.",
  "Inspect every field before consent. Download the packet and attach it manually; opening the blank form does not upload it.": "Controlla ogni campo prima di dare il consenso. Scarica il pacchetto e allegalo a mano; aprire il modulo vuoto non lo carica.",
  "Local measurement quality": "Qualità delle misure locali",
  "Normal tracking continues automatically. Missing wash and device settings can be declared here for future collection. This does not change the robot or old history. Leave unknown values blank; use not_applicable only for settings this device does not have.": "Il monitoraggio normale continua da solo. Qui puoi dichiarare le impostazioni mancanti di lavaggio e del dispositivo per le raccolte future. Il robot e la cronologia passata non cambiano. Lascia vuoti i valori che non conosci; usa not_applicable solo per le impostazioni che questo dispositivo non ha.",
  "Open maintained measurement form": "Apri il modulo di misura",
  "Prepare optional future measurements": "Prepara misure future facoltative",
  "Rejected outliers": "Valori anomali scartati",
  "Resolution and training spread": "Risoluzione e dispersione dell'apprendimento",
  "Sample": "Campione",
  "Save a confirmed physical measurement before contributing.": "Salva una misura fisica confermata prima di contribuire.",
  "Save collection settings": "Salva le impostazioni di raccolta",
  "Saved for future collection. Old cycles stay unchanged.": "Salvato per le raccolte future. I cicli passati restano invariati.",
  "Saved physical measurement": "Misura fisica salvata",
  "Share a confirmed measurement (optional)": "Condividi una misura confermata (facoltativo)",
  "Sharing starts OFF. Select a saved physical measurement, inspect its exact JSON, then consent to publication for this packet. Nothing is sent automatically.": "La condivisione parte DISATTIVATA. Scegli una misura fisica salvata, controlla il suo JSON esatto, poi acconsenti alla pubblicazione di questo pacchetto. Niente viene inviato da solo.",
  "Technical metadata can identify a device indirectly. GitHub exposes your account. Request withdrawal in the repository; public copies may remain. Unknown context requires maintainer review and never enables a runtime rate.": "I dati tecnici possono identificare indirettamente un dispositivo. GitHub mostra il tuo account. Puoi chiederne il ritiro nel repository; possono restare copie pubbliche. Un contesto sconosciuto richiede il controllo di chi mantiene il progetto e non attiva mai un consumo in uso.",
  "Unknown; use not_applicable only if absent": "Sconosciuto; usa not_applicable solo se assente",
  "Whole-cycle ml/m² is an experimental total-dose approximation within the measured area range. It does not identify separate wash or floor rates. Training spread excludes unknown systematic bias; outside the measured range, available automatic estimates continue.": "I ml/m² a ciclo completo sono un'approssimazione sperimentale del consumo totale, entro la superficie misurata. Non distinguono lavaggi e pavimento. La dispersione dell'apprendimento non comprende errori sistematici ignoti; fuori dall'intervallo misurato continuano le stime automatiche disponibili.",
  "confirmed sample(s)": "campioni confermati",
  "Observed in HA; declarations cannot override it.": "Rilevato in HA; le dichiarazioni non possono sostituirlo.",
  "Declare only a known technical setting for future cycles.": "Dichiara solo un'impostazione tecnica nota per i cicli futuri.",
  "I always fill this reservoir to full at a detected refill.": "Quando viene rilevato un rabbocco, riempio sempre questo serbatoio fino in fondo.",
  "Future detected refills can qualify nominal full-to-empty learning. This declaration does not measure ml or change previous cycles. Leave it off if you sometimes top up partially.": "I prossimi rabbocchi rilevati possono valere per l'apprendimento nominale da pieno a vuoto. Questa dichiarazione non misura i ml e non cambia i cicli passati. Lasciala disattivata se a volte aggiungi solo un po' d'acqua.",
  "Confirmed full-refill practice (optional)": "Abitudine confermata di riempire del tutto (facoltativo)",
  "Contribute confirmed measurements from the History tab. Nominal empty-tank corrections are not physical volume samples.": "Contribuisci con misure confermate dalla scheda Cronologia. Le correzioni nominali da serbatoio vuoto non sono campioni fisici di volume.",
  "Closing the lid rebases the estimated level. Full-refill confirmation is required for nominal learning.": "La chiusura del coperchio fa ripartire il livello stimato. Per l'apprendimento nominale serve la conferma del riempimento completo.",
  "I always refill to the same full level after these automatic signals.": "Dopo questi segnali automatici riempio sempre fino allo stesso livello.",
  "This declaration qualifies future automatic refills for nominal learning. It does not measure millilitres or change old cycles. Leave it OFF if a lid or cleared error can occur without a full refill.": "Questa dichiarazione rende validi i prossimi rabbocchi automatici per l'apprendimento nominale. Non misura i millilitri e non cambia i cicli passati. Lasciala DISATTIVATA se il coperchio o l'errore risolto possono verificarsi senza un riempimento completo.",
  "active": "attivo",
  "(active profile)": "(profilo attivo)",
  "mop system unknown": "sistema di lavaggio sconosciuto",
  "no estimate": "nessuna stima",
  "Estimated wash:": "Lavaggio stimato:",
  "ml/cycle": "ml/ciclo",
  "ml clean-water capacity": "ml di capacità dell'acqua pulita",
  "clean-water capacity unknown": "capacità dell'acqua pulita sconosciuta",
  "m² / fill (tested max)": "m² / pieno (massimo provato)",
  "m² / charge": "m² / carica",
  "estimated mop modes": "modalità di lavaggio stimate",
  "Estimated water usage by mode": "Consumo d'acqua stimato per modalità",
  "labelled estimate": "stima dichiarata",
  "capacity unknown": "capacità sconosciuta",
  "tank (floor only)": "serbatoio (solo pavimento)",
  "No estimate for this model yet.": "Per questo modello non c'è ancora una stima.",
  "Mop wash in dock:": "Lavaggio dei panni nella base:",
  "manufacturer data": "dati del produttore",
  "low": "basso",
  "medium": "medio",
  "high": "alto",
  "max/deep": "massimo/profondo",
  "Based on owner-device estimates checked against empty-tank signals": "Basata su stime di dispositivi degli utenti, confrontate con i segnali di serbatoio vuoto",
  "calibrates automatically.": "si calibra da sola.",
  "tracked clean-water capacity: dock tank for auto-refill models, otherwise the robot's built-in tank. Published robot and dirty-water capacities are shown separately in the model facts.": "capacità monitorata dell'acqua pulita: serbatoio della base per i modelli con ricarica automatica, altrimenti il serbatoio integrato nel robot. Le capacità pubblicate del robot e dell'acqua sporca sono indicate a parte nei dati del modello.",
  "estimated area the robot cleans on one full tank in given mode.": "superficie stimata che il robot pulisce con un serbatoio pieno nella modalità indicata.",
  "reported area on one battery charge (regardless of water).": "superficie dichiarata con una carica della batteria (a prescindere dall'acqua).",
  "Learned from calibrated devices of this model. Unknown capacities stay unknown; the device calibrates its own scale from empty-tank signals.": "Appreso da dispositivi calibrati di questo modello. Le capacità sconosciute restano tali; il dispositivo calibra la propria scala con i segnali di serbatoio vuoto.",
  "Owner-device estimate; physical volume not independently measured. Unknown capacities stay unknown; the device calibrates its own scale from empty-tank signals.": "Stima da un dispositivo di un utente; volume fisico non misurato in modo indipendente. Le capacità sconosciute restano tali; il dispositivo calibra la propria scala con i segnali di serbatoio vuoto.",
  "Manufacturer-declared quantity. Unknown capacities stay unknown; the device calibrates its own scale from empty-tank signals.": "Quantità dichiarata dal produttore. Le capacità sconosciute restano tali; il dispositivo calibra la propria scala con i segnali di serbatoio vuoto.",
  "Independent review measurement. Unknown capacities stay unknown; the device calibrates its own scale from empty-tank signals.": "Misura da una recensione indipendente. Le capacità sconosciute restano tali; il dispositivo calibra la propria scala con i segnali di serbatoio vuoto.",
  "Transferred from a closely related model. Unknown capacities stay unknown; the device calibrates its own scale from empty-tank signals.": "Ripreso da un modello molto simile. Le capacità sconosciute restano tali; il dispositivo calibra la propria scala con i segnali di serbatoio vuoto.",
  "Typical for this mop system; calibrates automatically. Unknown capacities stay unknown; the device calibrates its own scale from empty-tank signals.": "Tipico di questo sistema di lavaggio; si calibra da solo. Le capacità sconosciute restano tali; il dispositivo calibra la propria scala con i segnali di serbatoio vuoto.",
  "Typical for this mop system (labelled estimate). No verified automatic empty-tank signal: confirm refills with Refilled and press “The tank is empty now” when it runs dry, so the estimate calibrates; or enter your measured rate.": "Tipico di questo sistema di lavaggio (stima dichiarata). Nessun segnale automatico verificato di serbatoio vuoto: conferma i rabbocchi con Riempito e premi «Il serbatoio ora è vuoto» quando finisce l'acqua, così la stima si calibra; oppure inserisci il consumo che hai misurato.",
  "Unknown capacities stay unknown; the device calibrates its own scale from empty-tank signals.": "Le capacità sconosciute restano tali; il dispositivo calibra la propria scala con i segnali di serbatoio vuoto.",
  "Model not recognised: set the tank capacity to enable percentages.": "Modello non riconosciuto: imposta la capacità del serbatoio per vedere le percentuali.",
  "roller": "a rullo",
  "rotating": "rotante",
  "vibrating": "vibrante",
  "static": "statico",
  "Needs a refill baseline.": "Serve un rabbocco di partenza.",
  "Accounting paused.": "Conteggio in pausa.",
  "Measured volume.": "Volume misurato.",
  "The configured sensor for this reservoir takes precedence over all estimates.": "Il sensore configurato per questo serbatoio ha la precedenza su tutte le stime.",
  "The water warning does not identify the tracked reservoir. Accounting is unchanged.": "L'avviso sull'acqua non indica quale serbatoio riguarda. Il conteggio resta invariato.",
  "Low-water threshold has no measured remaining volume. It cannot calibrate consumption.": "La soglia di acqua bassa non ha un volume residuo misurato. Non può calibrare il consumo.",
  "Model or accounting signals changed. A new sample baseline is being established.": "Il modello o i segnali del conteggio sono cambiati. Si sta creando un nuovo punto di partenza.",
  "The vacuum is missing or unavailable. Accounting is paused.": "Il robot manca o non è disponibile. Il conteggio è in pausa.",
  "The configured duration signal is unavailable. No elapsed time is inferred.": "Il segnale di durata configurato non è disponibile. Il tempo trascorso non viene dedotto.",
  "The authoritative volume sensor is unavailable. Estimates will not replace it.": "Il sensore di volume di riferimento non è disponibile. Le stime non lo sostituiscono.",
  "Confirm which reservoir the volume sensor measures.": "Conferma quale serbatoio misura il sensore di volume.",
  "Dock clean-water tank status": "Stato del serbatoio dell'acqua pulita della base",
  "Dock dirty-water tank status": "Stato del serbatoio dell'acqua sporca della base",
  "Tank status reports conditions such as empty or missing, not the volume in ml. Recognized states depend on the integration. Water remaining may be estimated; a volume sensor measures it.": "Lo stato del serbatoio segnala condizioni come vuoto o assente, non il volume in ml. Gli stati riconosciuti dipendono dall'integrazione. L'acqua rimasta può essere stimata; un sensore di volume la misura.",
  "Volume sensor must publish mL or L.": "Il sensore di volume deve fornire mL o L.",
  "Typical for this mop system": "Tipico di questo sistema di lavaggio",
  "Generic mopping estimate": "Stima generica del lavaggio",
  "Generic estimate for an unknown model — calibrates after “The tank is empty now”": "Stima generica per un modello sconosciuto: si calibra dopo «Il serbatoio ora è vuoto»",
  "Based on manufacturer-declared quantities": "Basata su quantità dichiarate dal produttore",
  "Based on an independent review measurement": "Basata su una misura da una recensione indipendente",
  "Based on a closely related model": "Basata su un modello molto simile",
  "Learned from calibrated robots of this model": "Appresa da robot calibrati di questo modello",
  "Labelled estimate": "Stima dichiarata",
  "Recorded": "Registrato",
  "Effective": "Effettivo",
  "Tracked reservoir capacity": "Capacità del serbatoio monitorato",
  "capacity": "capacità",
  "no measurement": "nessuna misura",
  "source unavailable": "origine non disponibile",
  "Measured event stream": "Flusso di eventi misurati",
  "This robot does not expose a signal that shows when it mops (mop attached, mop mode or water level). Map one in Settings → Signal mapping so water use can be estimated.": "Questo robot non fornisce un segnale che indichi quando lava (panno montato, modalità di lavaggio o livello dell'acqua). Assegnane uno in Impostazioni → Mappatura dei segnali per poter stimare il consumo d'acqua.",
  "Accounting status unknown.": "Stato del conteggio sconosciuto.",
  "No authoritative usage capability was supplied by the integration.": "L'integrazione non fornisce una misura affidabile del consumo.",
  "Generic mopping estimate; calibrates automatically. Unknown capacities stay unknown; the device calibrates its own scale from empty-tank signals.": "Stima generica del lavaggio; si calibra da sola. Le capacità sconosciute restano tali; il dispositivo calibra la propria scala con i segnali di serbatoio vuoto.",
  "any mode": "qualsiasi modalità",
  "unknown": "sconosciuto",
  "Optional support for HA Tools": "Sostegno facoltativo a HA Tools",
  "Dismiss support link": "Nascondi il link di sostegno",
  "Mop signal needed.": "Serve un segnale di lavaggio.",
  "Tracked reservoir is empty.": "Il serbatoio monitorato è vuoto.",
  "Low-water alert confirmed.": "Avviso di acqua bassa confermato.",
  "Missing rate.": "Consumo mancante.",
  "Automatic estimate is paused until an applicable measured calibration rate is available.": "La stima automatica è in pausa finché non c'è un consumo misurato applicabile.",
  "Unavailable signal.": "Segnale non disponibile.",
  "Automatic estimate is waiting for a usable configured same-device status or area signal.": "La stima automatica attende uno stato o una superficie utilizzabile dello stesso dispositivo.",
  "Calibrated for this robot.": "Calibrato per questo robot.",
  "Estimating now.": "Stima in corso.",
  "Estimated usage.": "Consumo stimato.",
  "Measured calibration active.": "Calibrazione misurata attiva.",
  "This manual-only model is currently accounting from your measured calibration and same-device signal.": "Questo modello solo manuale viene conteggiato con la tua calibrazione misurata e un segnale dello stesso dispositivo.",
  "Manual-only.": "Solo manuale.",
  "This model has capacity data but no published automatic usage telemetry. Add calibration and use manual refill to maintain the estimate.": "Per questo modello è nota la capacità, ma non ci sono dati automatici di consumo. Aggiungi una calibrazione e conferma i rabbocchi a mano per mantenere la stima.",
  "Active automatic estimate.": "Stima automatica attiva.",
  "Automatic estimate ready.": "Stima automatica pronta.",
  "Select a recorded cycle. Optionally enter the water measured to refill the same reservoir to its starting level and your measurement resolution. Review the draft before downloading; nothing is uploaded.": "Scegli un ciclo registrato. Se vuoi, inserisci l'acqua misurata per riportare lo stesso serbatoio al livello iniziale e la risoluzione della misura. Controlla la bozza prima di scaricarla; niente viene caricato.",
  "Recorded cycle": "Ciclo registrato",
  "Cycle": "Ciclo",
  "Measured refill (ml)": "Rabbocco misurato (ml)",
  "Measurement resolution (ml)": "Risoluzione della misura (ml)",
  "Private measured calibration": "Calibrazione misurata privata",
  "Save a full-to-full refill for this device. Three distinct complete cycles with the same historical settings fit a whole-cycle dose per m². Independent validation cycles never change that fit. Partial cycles, missing context and changed settings cannot be used.": "Salva un rabbocco da pieno a pieno per questo dispositivo. Tre cicli completi diversi con le stesse impostazioni determinano un consumo per m² a ciclo completo. I cicli di verifica indipendente non cambiano mai questo calcolo. Non si possono usare cicli parziali, senza contesto o con impostazioni cambiate.",
  "Instrument": "Strumento",
  "Graduated jug": "Caraffa graduata",
  "Scale (water, converted to ml)": "Bilancia (acqua, convertita in ml)",
  "Flow meter": "Misuratore di portata",
  "Sample purpose": "Scopo del campione",
  "Training": "Apprendimento",
  "Independent validation": "Verifica indipendente",
  "Same full reservoir level before and after; no intermediate refill or unmeasured transfer": "Stesso livello pieno del serbatoio prima e dopo; nessun rabbocco intermedio o trasferimento non misurato",
  "Complete cycle observed from zero area, with unchanged settings and no interruption": "Ciclo completo osservato da superficie zero, con impostazioni invariate e senza interruzioni",
  "Save private measurement": "Salva la misura privata",
  "The draft excludes identifiers and dates. Historical settings still need verification; estimates and elapsed time are not physical measurements or active mopping time.": "La bozza esclude identificativi e date. Le impostazioni passate vanno ancora verificate; stime e tempo trascorso non sono misure fisiche né tempo di lavaggio attivo.",
  "Preview contribution draft": "Anteprima della bozza del contributo",
  "Contribution draft preview": "Anteprima della bozza del contributo",
  "Download reviewed draft": "Scarica la bozza controllata",
  "No recorded cycle available.": "Nessun ciclo registrato disponibile.",
  "historical context": "contesto registrato",
  "complete single-context cycle": "ciclo completo con un solo contesto",
  "measured area": "superficie misurata",
  "Not ready for fitting:": "Non pronto per il calcolo:",
  "Current settings cannot fill historical gaps.": "Le impostazioni attuali non possono colmare le lacune del passato.",
  "Historical context and complete area are recorded. Confirm the physical measurement boundaries below.": "Contesto e superficie completa sono registrati. Conferma qui sotto i limiti della misura fisica.",
  "Enter measured ml and resolution, then confirm both measurement boundaries.": "Inserisci i ml misurati e la risoluzione, poi conferma entrambi i limiti della misura.",
  "Saved privately.": "Salvato in privato.",
  "sample(s)": "campioni",
  "device calibration available within its measured area range. Independent accuracy remains separate.": "calibrazione del dispositivo disponibile entro la superficie misurata. La precisione indipendente resta separata.",
  "for these settings; at least three distinct training cycles are needed.": "per queste impostazioni; servono almeno tre cicli di apprendimento diversi.",
  "Could not save. Check complete historical context, measurement boundaries, duplicate cycle and connection.": "Impossibile salvare. Controlla il contesto registrato, i limiti della misura, un eventuale ciclo doppio e la connessione.",
  "Enter both measured refill and a positive resolution in ml.": "Inserisci sia il rabbocco misurato sia una risoluzione positiva in ml.",
  "Preparing preview…": "Preparazione dell'anteprima…",
  "Could not download the reviewed draft. Please try again.": "Impossibile scaricare la bozza controllata. Riprova.",
  "Review every field. Missing context must be completed before submission. Nothing has been uploaded.": "Controlla ogni campo. Il contesto mancante va completato prima dell'invio. Niente è stato caricato.",
  "Could not prepare the draft. Check the connection and recorded cycle, then retry.": "Impossibile preparare la bozza. Controlla la connessione e il ciclo registrato, poi riprova.",
  "Model identifier": "Identificativo del modello",
  "Retail variant": "Variante commerciale",
  "Dock variant": "Variante della base",
  "Firmware": "Firmware",
  "Integration": "Integrazione",
  "Integration version": "Versione dell'integrazione",
  "Reservoir": "Serbatoio",
  "Action": "Azione",
  "Route": "Percorso",
  "Passes": "Passaggi",
  "Mop wash mode": "Modalità di lavaggio dei panni",
  "Mop wash frequency": "Frequenza di lavaggio dei panni",
  "Mop wash temperature": "Temperatura di lavaggio dei panni",
  "Adaptive mode": "Modalità adattiva",
  "Detergent mode": "Modalità del detergente",
  "Task scope": "Ambito dell'attività",
  "Suction level": "Livello di aspirazione",
  "Carpet policy": "Regola per i tappeti",
  "Model": "Modello",
  "Water usage (ml/m²)": "Consumo d'acqua (ml/m²)",
  "Coverage / tank": "Superficie / serbatoio",
  "Coverage / charge": "Superficie / carica",
  "Notes": "Note",
  "Share this model’s calibration summary to help improve initial estimates. Nothing is sent automatically: review the data and submit it yourself. The summary contains model, mop system, integration, capacity and tank calibration results; it excludes device names, identifiers, accounts, dates, rooms, maps, areas and firmware. Your GitHub username is visible on the issue.": "Condividi il riepilogo della calibrazione di questo modello per migliorare le stime iniziali. Niente viene inviato da solo: controlla i dati e inviali tu. Il riepilogo contiene modello, sistema di lavaggio, integrazione, capacità e risultati della calibrazione del serbatoio; esclude nomi dei dispositivi, identificativi, account, date, stanze, mappe, superfici e firmware. Nella segnalazione è visibile il tuo nome utente GitHub.",
  "Home Assistant reports no assignable entities for": "Home Assistant non segnala entità assegnabili per",
  "The robot’s sensors must belong to the same HA device before they can be selected here.": "I sensori del robot devono appartenere allo stesso dispositivo HA per poterli scegliere qui.",
  "Optional measurements and contribution drafts": "Misure facoltative e bozze di contributo",
  "Normal water tracking does not require these measurements. Use them only if you want to provide independently measured data.": "Per il normale monitoraggio dell'acqua queste misure non servono. Usale solo se vuoi fornire dati misurati in modo indipendente.",
  "Current session": "Sessione in corso",
  "Area cleaned": "Superficie pulita",
  "Water used": "Acqua usata",
  "Duration": "Durata",
  "Today": "Oggi",
  "Yesterday": "Ieri",
  "Last Session (HA)": "Ultima sessione (HA)",
  "Logged Sessions": "Sessioni registrate",
  "No session history available. Start a cleaning to record sessions.": "Nessuna cronologia delle sessioni. Avvia una pulizia per registrarle.",
  "Log Manual Session": "Registra una sessione a mano",
  "Area m²": "Superficie m²",
  "Water ml": "Acqua ml",
  "Duration (e.g. 45m)": "Durata (es. 45m)",
  "Log": "Registra",
  "Dismiss": "Chiudi",
  "All Devices": "Tutti i dispositivi",
  "This Week (logged)": "Questa settimana (registrate)",
  "sessions": "sessioni",
  "m² cleaned": "m² puliti",
  "L water": "L d'acqua",
  "known": "noti",
  "Robot configuration database": "Archivio delle configurazioni dei robot",
  "Mode Legend": "Legenda delle modalità",
  "Gentle water output": "Erogazione d'acqua delicata",
  "Standard water output": "Erogazione d'acqua normale",
  "High water output": "Erogazione d'acqua elevata",
  "Deep cleaning": "Pulizia profonda",
  "Sources": "Fonti",
  "Profile refreshed. Your calibration and history are preserved.": "Profilo aggiornato. Calibrazione e cronologia sono conservate.",
  "Could not refresh the profile. Please try again.": "Impossibile aggiornare il profilo. Riprova.",
  "Enter at least one calibration value.": "Inserisci almeno un valore di calibrazione.",
  "Saving to Home Assistant…": "Salvataggio in Home Assistant…",
  "Saved. Refill options apply right away.": "Salvato. Le opzioni di rabbocco valgono da subito.",
  "Signal mapping": "Mappatura dei segnali",
  "Automatic": "Automatico",
  "currently bound": "attualmente assegnato",
  "several candidates found — please confirm": "trovati più candidati: conferma quello giusto",
  "Save signal mapping": "Salva la mappatura dei segnali",
  "Vacuum status": "Stato del robot",
  "Cleaned area": "Superficie pulita",
  "Cleaning time": "Tempo di pulizia",
  "Mop mode": "Modalità di lavaggio",
  "Water output level": "Livello di erogazione dell'acqua",
  "Cleaning mode": "Modalità di pulizia",
  "Mop attached": "Panno montato",
  "Water tank attached": "Serbatoio dell'acqua montato",
  "Water shortage": "Mancanza d'acqua",
  "Dock clean water": "Acqua pulita della base",
  "Dock dirty water": "Acqua sporca della base",
  "Help improve estimates (optional, beta)": "Aiuta a migliorare le stime (facoltativo, beta)",
  "Copy summary": "Copia il riepilogo",
  "Submit on GitHub": "Invia su GitHub",
  "I want to share calibration summaries without robot identifiers": "Voglio condividere i riepiloghi di calibrazione senza identificativi del robot",
  "Nothing to share yet: the summary becomes available after the first calibrated empty tank.": "Non c'è ancora nulla da condividere: il riepilogo sarà disponibile dopo il primo serbatoio vuoto calibrato.",
  "Add a robot first. Signal assignments are stored for each robot separately.": "Aggiungi prima un robot. I segnali vengono salvati separatamente per ogni robot.",
  "Signals are detected automatically. Choose a signal here to replace automatic detection; choose Automatic to restore it.": "I segnali vengono rilevati da soli. Scegli qui un segnale per sostituire il rilevamento automatico; scegli Automatico per ripristinarlo.",
  "Refresh updates robot recognition from Home Assistant. Your tank sizes, calibration, signal assignments and history are kept.": "L'aggiornamento rilegge da Home Assistant il riconoscimento del robot. Capacità dei serbatoi, calibrazione, segnali assegnati e cronologia restano.",
  "Use measured water loss for this reservoir and mode. A whole-cycle dock measurement includes washes: do not also enter a wash dose for that same water. Capacity and advertised floor coverage are not consumption measurements. The scope applies only to rates you enter here; changing the tank size restarts this robot's learned correction.": "Usa l'acqua consumata misurata per questo serbatoio e questa modalità. Una misura della base a ciclo completo comprende i lavaggi: non inserire anche un consumo di lavaggio per la stessa acqua. La capacità e la superficie pubblicizzata non sono misure di consumo. L'ambito vale solo per i consumi che inserisci qui; cambiare la capacità del serbatoio azzera la correzione appresa per questo robot.",
  "Model details link to their sources. Water usage is an estimate unless a physical water sensor measures it.": "I dettagli del modello rimandano alle fonti. Il consumo d'acqua è una stima, salvo quando lo misura un sensore fisico.",
  "HA Consumables": "Materiali di consumo di HA",
  "Custom Maintenance": "Manutenzione personalizzata",
  "Add Maintenance Item": "Aggiungi una voce di manutenzione",
  "Name (e.g. Clean sensors)": "Nome (es. Pulire i sensori)",
  "Every N days": "Ogni N giorni",
  "Maintenance icon": "Icona della manutenzione",
  "Wrench": "Chiave inglese",
  "Brush": "Spazzola",
  "Filter": "Filtro",
  "Task": "Attività",
  "Container": "Contenitore",
  "Add": "Aggiungi",
  "Mark as done today": "Segna come fatto oggi",
  "Delete": "Elimina",
  "Calibration measurement scope": "Ambito della misura di calibrazione",
  "Whole cycle (includes dock washes)": "Ciclo completo (compresi i lavaggi nella base)",
  "Floor only (dock washes measured separately)": "Solo pavimento (lavaggi nella base misurati a parte)",
  "Measured water use (ml/active minute)": "Consumo d'acqua misurato (ml/minuto attivo)",
  "Robot tank (ml)": "Serbatoio del robot (ml)",
  "Mop washing (ml/cycle)": "Lavaggio dei panni (ml/ciclo)",
  "Coverage / charge (m²)": "Superficie / carica (m²)",
  "Remaining water at low-water alert (%)": "Acqua rimasta all'avviso di acqua bassa (%)",
  "Mopping modes — mode name and ml/m² usage:": "Modalità di lavaggio: nome e consumo in ml/m²:",
  "+ Add mode": "+ Aggiungi modalità",
  "Save": "Salva",
  "Clear": "Cancella",
  "Mopping mode name": "Nome della modalità di lavaggio",
  "Measured ml per square metre": "Ml misurati per metro quadrato",
  "Missing your robot or have more accurate data?": "Manca il tuo robot o hai dati più precisi?",
  "Report data or correction on GitHub": "Segnala dati o correzioni su GitHub",
  "Effective calibration layers:": "Livelli di calibrazione in uso:",
  "default → resolved profile → device": "predefinito → profilo riconosciuto → dispositivo",
  "no device capacity override": "nessuna capacità impostata per il dispositivo",
  "Estimate evidence:": "Basi della stima:",
  "not available": "non disponibile",
  "Distinct reservoirs:": "Serbatoi distinti:",
  "No maintenance data available. Add your own items below.": "Nessun dato di manutenzione. Aggiungi qui sotto le tue voci.",
  "Main Brush": "Spazzola principale",
  "Side Brush": "Spazzola laterale",
  "Sensor Cleaning": "Pulizia dei sensori",
  "Dock Brush": "Spazzola della base",
  "Dock Strainer": "Filtro a rete della base",
  "After filling the tank, press Refilled in the Water tab. You can also use the other refill methods.": "Dopo aver riempito il serbatoio, premi Riempito nella scheda Acqua. Puoi usare anche gli altri metodi di rabbocco.",
  "A cleared empty-tank alarm starts a new balance. Confirm a full refill unless the full-refill practice was already enabled. Disable this option if the alarm can clear without refilling.": "Quando l'allarme di serbatoio vuoto scompare, inizia un nuovo bilancio. Conferma il riempimento completo, a meno che tu non abbia già dichiarato di riempire sempre fino in fondo. Disattiva questa opzione se l'allarme può sparire senza rabbocco.",
  "Choose a Home Assistant button. Pressing it confirms a full refill. Add it to a dashboard or connect it to a physical button.": "Scegli un pulsante di Home Assistant. Premerlo conferma un riempimento completo. Aggiungilo a una plancia o collegalo a un pulsante fisico.",
  "With supported refill and empty-tank signals, calibration learns during normal cleaning. You do not need to test each mode. The measurements below are optional overrides.": "Con i segnali supportati di rabbocco e di serbatoio vuoto, la calibrazione impara durante la pulizia normale. Non devi provare ogni modalità. Le misure qui sotto sono valori facoltativi che la sostituiscono.",
  "Your measurements (optional)": "Le tue misure (facoltative)",
  "click to expand": "clicca per espandere",
  "Refresh detected profile": "Aggiorna il profilo rilevato",
  "Device management, tank reset methods and automations.": "Gestione dei dispositivi, metodi di rabbocco e automazioni.",
  "Devices": "Dispositivi",
  "Add, remove, or discover vacuum cleaners in Home Assistant.": "Aggiungi, rimuovi o cerca robot aspirapolvere in Home Assistant.",
  "Discovered vacuums (not configured)": "Robot trovati (non configurati)",
  "Manually added": "Aggiunto a mano",
  "Manual vacuum addition": "Aggiunta manuale di un robot",
  "Enter vacuum entity_id if auto-discovery didn't find it": "Inserisci l'entity_id del robot se la ricerca automatica non l'ha trovato",
  "+ Add": "+ Aggiungi",
  "Remove": "Rimuovi",
  "Tank reset methods": "Metodi di rabbocco",
  "Choose how Home Assistant detects a possible refill. A lid or cleared alarm needs full-tank confirmation unless you declared a full-refill practice.": "Scegli come Home Assistant rileva un possibile rabbocco. Un coperchio o un allarme risolto richiede la conferma del serbatoio pieno, a meno che tu non abbia dichiarato di riempire sempre fino in fondo.",
  "On": "Sì",
  "Off": "No",
  "not available for this robot": "non disponibile per questo robot",
  "Refilled button in this card": "Pulsante Riempito in questa scheda",
  "Automatic from the dock": "Automatico dalla base",
  "Refill automatically when the dock's empty-tank error clears": "Registra il rabbocco quando scompare l'errore di serbatoio vuoto della base",
  "Dashboard or physical button": "Pulsante sulla plancia o fisico",
  "— Not used —": "— Non usato —",
  "+ Create input_button": "+ Crea input_button",
  "Tank lid or door sensor": "Sensore del coperchio o dello sportello del serbatoio",
  "Automation, script or NFC tag": "Automazione, script o tag NFC",
  "Call this action from anything in Home Assistant:": "Richiama questa azione da qualsiasi punto di Home Assistant:",
  "Save refill options": "Salva le opzioni di rabbocco",
  "Add the robot at any time. A complete water balance starts after a detected refill or confirmation that the tank is full.": "Puoi aggiungere il robot in qualsiasi momento. Il bilancio completo dell'acqua inizia dopo un rabbocco rilevato o la conferma che il serbatoio è pieno.",
  "No Water": "Senza acqua",
  "EMPTY": "VUOTO",
  "LOW WATER": "ACQUA BASSA",
  "Unknown": "Sconosciuto",
  "Critical": "Critico",
  "Low": "Basso",
  "Cleaning": "In pulizia",
  "Idle": "Inattivo",
  "Mop washing": "Lavaggio dei panni",
  "Last session": "Ultima sessione",
  "Filter life": "Durata del filtro",
  "days": "giorni",
  "Never": "Mai",
  "Just now": "Proprio ora",
  "Physical transfer balance": "Bilancio fisico dei trasferimenti",
  "Transfer source": "Origine del trasferimento",
  "External supply": "Alimentazione esterna",
  "External drain": "Scarico esterno",
  "Consumption method": "Metodo di calcolo del consumo",
  "Evidence tier": "Livello di affidabilità",
  "Estimate label": "Etichetta della stima",
  "Declared quantity": "Quantità dichiarata",
  "Estimate basis": "Base della stima",
  "Estimate limitations": "Limiti della stima",
  "Consumption profile": "Profilo di consumo",
  "Dataset version": "Versione dei dati",
  "Consumption evidence": "Basi del consumo",
  "Observed holdout maximum error": "Errore massimo osservato nella verifica",
  "Independent accuracy": "Precisione indipendente",
  "Applicable exposure": "Utilizzo applicabile",
  "Integration adapter": "Adattatore dell'integrazione",
  "Signal contract": "Contratto dei segnali",
  "Mop accounting gate": "Condizione per contare il lavaggio",
  "Profile": "Profilo",
  "Resolution": "Riconoscimento",
  "Tracked reservoir": "Serbatoio monitorato",
  "Not specified": "Non specificato",
  "Accounting": "Conteggio",
  "Active-time conversion": "Conversione dal tempo attivo",
  "Mop system": "Sistema di lavaggio",
  "Estimated accuracy": "Precisione stimata",
  "Last empty tanks": "Ultimi serbatoi vuoti",
  "Calibration check": "Controllo della calibrazione",
  "Water level": "Livello dell'acqua",
  "Signal gaps bridged": "Interruzioni di segnale superate",
  "Recent refills": "Rabbocchi recenti",
  "Device calibration": "Calibrazione del dispositivo",
  "Water anchor": "Riferimento del livello",
  "Tank percentages": "Percentuali dei serbatoi",
  "Derived estimate, calibrated on this robot": "Stima derivata, calibrata su questo robot",
  "Derived estimate": "Stima derivata",
  "Measured calibration": "Calibrazione misurata",
  "Measured": "Misurato",
  "Not measured": "Non misurato",
  "affirmative mop mode or attachment required": "serve la conferma della modalità di lavaggio o del panno montato",
  "An unusual tank result waits for the next tank to confirm it": "Un risultato insolito attende la conferma del serbatoio successivo",
  "Labelled estimate: cleaned area × route/water level + dock washes": "Stima dichiarata: superficie pulita × percorso/livello dell'acqua + lavaggi nella base",
  "Refilled button": "Pulsante Riempito",
  "automation / script": "automazione / script",
  "refill button": "pulsante di rabbocco",
  "tank lid": "coperchio del serbatoio",
  "station alarm cleared": "allarme della base risolto",
  "clean tank taken out and back": "serbatoio dell'acqua pulita tolto e rimesso",
  "full: lid opened and clean tank taken out": "pieno: coperchio aperto e serbatoio dell'acqua pulita tolto",
  "full: refilled after the empty alarm": "pieno: riempito dopo l'allarme di vuoto",
  "Last tank event": "Ultimo evento del serbatoio",
  "Settings changed; the forecast returns after 3 mopping runs with these settings (recorded: {n} of 3)": "Impostazioni cambiate; la previsione torna dopo 3 lavaggi con queste impostazioni (registrati: {n} di 3)",
  "full confirmed by user": "pieno confermato dall'utente",
  "full confirmed by automation": "pieno confermato da un'automazione",
  "full-refill practice enabled": "abitudine di riempire del tutto attiva",
  "Previous refill confirmed; recorded consumption retained.": "Rabbocco precedente confermato; il consumo registrato è conservato.",
  "earlier version": "versione precedente",
  "Refilled button (device page)": "Pulsante Riempito (pagina del dispositivo)",
  "confirmed in Repairs": "confermato in Riparazioni",
  "Calibration": "Calibrazione",
  "Tracked tank": "Serbatoio monitorato",
  "Model reference": "Riferimento del modello",
  "Mop": "Panno",
  "Est. area/charge": "Superficie stimata/carica",
  "Est. floor area/tank": "Pavimento stimato/serbatoio",
  "standard route, excl. washes": "percorso normale, lavaggi esclusi",
  "Estimated water usage per m²": "Consumo d'acqua stimato per m²",
  "Configured base usage per m²": "Consumo base impostato per m²",
  "Usage recorded.": "Consumo registrato.",
  "Water": "Acqua",
  "Maint.": "Manut.",
  "History": "Cronologia",
  "Stats": "Statistiche",
  "Database": "Archivio",
  "Settings": "Impostazioni",
  "Recorded consumption is retained between mopping and mop-wash events. Accounting continues when supported water-use signals are observed.": "Il consumo registrato si conserva tra il lavaggio dei pavimenti e quello dei panni. Il conteggio continua quando arrivano segnali supportati di uso dell'acqua.",
  "Configured rates; accuracy is not verified.": "Consumi impostati; la precisione non è verificata.",
  "whole cycle, including washes": "ciclo completo, lavaggi compresi",
  "Dock Status": "Stato della base",
  "Clean Water Box": "Contenitore dell'acqua pulita",
  "Dirty Water Box": "Contenitore dell'acqua sporca",
  "Water Shortage": "Mancanza d'acqua",
  "Mop Pad": "Panno per lavare",
  "Empty": "Vuoto",
  "Not installed": "Non inserito",
  "Out / not installed": "Fuori / non inserito",
  "Full — empty it": "Pieno: svuotalo",
  "Shortage!": "Manca acqua!",
  "Normal": "Normale",
  "Drying...": "Asciugatura...",
  "Attached": "Montato",
  "Detached": "Smontato",
  "Physical": "Fisico",
  "Recorded estimate (incomplete)": "Stima registrata (incompleta)",
  "Water balance incomplete.": "Bilancio dell'acqua incompleto.",
  "Consumption from available signals is still recorded. The recorded estimate may omit earlier usage, so remaining water is unknown. Refill the tracked tank to full and confirm to restore the balance.": "Il consumo dai segnali disponibili viene comunque registrato. La stima può non comprendere l'uso precedente, quindi l'acqua rimasta non è nota. Riempi del tutto il serbatoio monitorato e conferma per ripristinare il bilancio.",
  "Balanced": "Bilanciata",
  "Unknown model": "Modello sconosciuto",
  "This device doesn't track water levels": "Questo dispositivo non misura il livello dell'acqua",
  "No estimate for this model yet; set the tank capacity to enable tracking.": "Per questo modello non c'è ancora una stima; imposta la capacità del serbatoio per attivare il monitoraggio.",
  "Tank capacity saved. No built-in consumption estimate for this model.": "Capacità del serbatoio salvata. Per questo modello non c'è una stima di consumo predefinita.",
  "Automatic consumption accounting needs a matching water-use rate and mopping signals.": "Per contare il consumo da solo servono un consumo adatto e segnali di lavaggio.",
  "Measured water use per minute": "Consumo misurato al minuto",
  "Robot tank": "Serbatoio del robot",
  "Mop wash": "Lavaggio dei panni",
  "Coverage": "Superficie",
  "must be greater than zero": "deve essere maggiore di zero",
  "Low-water remaining percentage must be between 0 and 50": "L'acqua rimasta all'avviso deve essere tra 0 e 50%",
  "Estimated cleaning speed must be greater than zero and at most 5 m²/min": "La velocità di pulizia stimata deve essere maggiore di zero e al massimo 5 m²/min",
  "Each mopping mode needs a name and a value greater than zero": "Ogni modalità di lavaggio deve avere un nome e un valore maggiore di zero",
  "Could not save:": "Impossibile salvare:",
  "Could not save. Try again.": "Impossibile salvare. Riprova.",
  "Saving…": "Salvataggio…",
  "Could not save calibration. Please try again.": "Impossibile salvare la calibrazione. Riprova.",
  "Saved in Home Assistant for this device.": "Salvato in Home Assistant per questo dispositivo.",
  "Could not clear calibration. Please try again.": "Impossibile cancellare la calibrazione. Riprova.",
  "Custom calibration cleared.": "Calibrazione personalizzata cancellata.",
  "Completed mop washes (absolute integer counter)": "Lavaggi dei panni completati (contatore assoluto intero)",
  "Device": "Dispositivo",
  "Device removed": "Dispositivo rimosso",
  "Could not remove device. Please try again.": "Impossibile rimuovere il dispositivo. Riprova.",
  "Overdue": "Scaduto",
  "The water counter is not ready yet. Check the vacuum entity configuration.": "Il contatore dell'acqua non è ancora pronto. Controlla la configurazione dell'entità del robot.",
  "e.g.": "es.",
  "Creating…": "Creazione…",
  "Created": "Creato",
  "Helper created. Press Save refill options to use it.": "Aiutante creato. Premi Salva le opzioni di rabbocco per usarlo.",
  "No vacuum selected.": "Nessun robot scelto.",
  "Could not save signal mapping. Please try again.": "Impossibile salvare la mappatura dei segnali. Riprova.",
  "Saved — signal mapping applied.": "Salvato: la mappatura dei segnali è attiva.",
  "Must start with vacuum.": "Deve iniziare con vacuum.",
  "Added": "Aggiunto",
  "Already added": "Già aggiunto",
  "Vacuum": "Robot",
  "An earlier version created these automations:": "Una versione precedente ha creato queste automazioni:",
  "The options above now reset the tank directly. If a helper with this name exists, the automation also sets it to 0; keep the automation if that helper is your own counter:": "Le opzioni qui sopra ora azzerano direttamente il serbatoio. Se esiste un aiutante con questo nome, l'automazione imposta a 0 anche quello; conserva l'automazione se è il tuo contatore:",
};

const VWM_SETUP_TEXT = {
  en: {
    setupTitle: (name) => `Set up water tracking: ${name}`,
    allGood: 'Setup checks passed',
    notTracked: 'Water tracking is not configured',
    remaining: 'Remaining', used: 'Used', lastRefill: 'Last refill', diagnostics: 'Diagnostics',
    model: 'Model', tank: 'Tank', accuracy: 'Estimated uncertainty', unknown: 'unknown',
    change: 'Change', save: 'Save', tankSize: 'Tank size', useModel: 'Use the model size',
    source: { user_option: 'your setting', card: 'card setting', calibration: 'calibration form', configured: 'configuration', model: 'model database' },
    calibrated: (n) => `Calibrated on ${n} empty ${n === 1 ? 'tank' : 'tanks'}`,
    learns: 'Calibrates itself each time the dock reports an empty tank',
    refill: {
      dock_auto: 'Refill: recognised automatically when the dock clears its empty-water error',
      button: 'Refill: your refill button', lid: 'Refill: tank lid sensor', measured: 'Level: measured by a sensor',
      manual: 'Refill: press Refilled after filling (card, device page or automation)',
    },
    fullQ: 'Is the clean-water tank full now?',
    fullAuto: 'Yes: tracking starts now. After a refill at the dock, confirm it once, or turn on "I always refill to full"; later dock refills are then counted automatically.',
    refillQ: 'Refill detected — is the tank full?',
    refillHint: 'A refill can be partial, so the level stays unknown until you confirm it. With "I always refill to full", later dock refills count as full automatically.',
    refillYes: 'Yes, it is full',
    refillEntityMissing: entity => `The refill sensor or button (${_esc(entity)}) does not exist. Choose it again in Settings → Refilling; until then refills are not detected.`,
    notRefill: 'That was not a refill',
    notRefillDone: 'Refill taken back; the water used before it is counted again.',
    alwaysFull: 'I always refill to full',
    alwaysFullSaved: 'Saved: refills at the dock now count as a full tank.',
    fullManual: 'Yes: tracking starts now. Not full: fill it first, then confirm.',
    pausedQ: 'The water balance is incomplete. Consumption from available signals is still recorded.',
    pausedHint: 'The remaining water is unknown. Fill the tracked tank to full and confirm to restore the balance. What the robot learned is kept.',
    missingRate: 'Missing water-use rate',
    missingRateHint: 'Water use cannot be calculated for the available signals. Enter a measured rate in Maintenance → Your measurements (optional). Confirming a full tank cannot supply this rate; remaining water stays unknown.',
    yesFull: 'Yes, the tank is full',
    needSize: 'The model database does not know this robot\u2019s tank. Enter the usable clean-water tank size.',
    mopSignal: 'No signal shows when this robot mops, so water use cannot be estimated yet.',
    openSignals: 'Choose the mop signal',
    invalidSize: 'Enter a tank size between 100 and 10000 ml.',
    failed: 'Could not save. Please try again.',
    supply: (n, d, f = String) => `Enough for about ${f(n)} ${n === 1 ? 'cleaning' : 'cleanings'}${d != null ? ` (about ${f(d)} ${d === 1 ? 'day' : 'days'})` : ''}`,
    lastTank: (e, note, f = String) => `Last empty tank: the estimate was ${e > 0 ? '+' : ''}${f(e)}%${note ? ` (${note})` : ' off, then learned'}`,
    typical: (e, f = String) => `Typical error of recent tanks: \u00B1${f(e)}%`,
    markEmpty: 'The tank is empty now',
    refilled: 'Refilled',
    markedEmpty: 'Marked empty; the estimate learns from this tank.',
    markedRefilled: 'Refill saved; tracking starts from a full tank.',
    actionsLabel: 'Water actions',
    working: 'Saving\u2026',
    undo: 'Undo',
    undoIn: (s) => `Undo (${s} s)`,
    undone: 'Undone; the previous state is back.',
    undoChanged: 'Cannot undo: the robot has used water since, or the tank changed.',
    undoExpired: 'Undo is no longer available.',
    noPermission: 'You can view the water level; an administrator can allow these actions.',
    info: {
      split_wash_completion_missing: 'Separate floor and mop-wash learning needs an absolute completed-wash counter. A station state or action button does not confirm completion; basic tracking still runs.',
      split_water_measurement_missing: 'Separate floor and mop-wash learning needs measured water use: a measured full refill or a clean-tank volume sensor. Area and wash state alone do not provide ml.',
      manual_refill: 'Tip: the robot\u2019s device page has a Refilled button you can put on a dashboard or an NFC tag.',
      no_empty_signal: 'This robot does not report an empty tank. When it runs out of water, press The tank is empty now at the top of the water card (or the same button on the robot\u2019s device page) so the estimate learns.',
      signal_unavailable: 'A robot signal is unavailable right now; counting resumes when it is back.',
      not_tracked: 'This robot does not report mopping. If it has a water tank, enter its size to start tracking.',
    },
    dirty: {
      title: 'Dirty-water tank', byRobot: 'Reported by the robot.', estimate: 'estimate',
      status: { ok: 'Not full', full: 'Full: empty it', full_or_missing: 'Full or not in place', missing: 'Not in place' },
      noSignal: 'The robot’s signal is unavailable right now.',
      about: (p) => `About ${p}% full`, atLeast: (p) => `At least ${p}% full`, shouldBeFull: 'Should be full: empty it',
      amount: (used, size) => `${used} of ${size} ml`, emptiedAt: (when) => `emptied ${when}`,
      note: 'Estimated from the clean water used since you last emptied it. Some of that water dries on the floor, so there may be less in the tank.',
      noteIncomplete: 'Part of the water use could not be counted, so the tank may be fuller than shown.',
      awaiting: 'Empty the tank and press Emptied. The estimate starts from that moment.',
      usageUnknown: 'The water used since the last emptying could not be counted. Look into the tank.',
      emptied: 'Emptied', marked: 'Saved; counting starts from an empty dirty-water tank.',
      shortFull: 'Dirty water: full', shortNear: 'Dirty water: almost full', shortCheck: 'Dirty water: check',
      needSize: 'The size of the dirty-water tank is missing. Enter it in Settings → Model and capacity.',
      robotReports: 'This robot reports its dirty-water tank itself; there is nothing to confirm.',
      sizeTitle: 'Dirty-water tank (optional)', sizeField: 'Dirty-water tank size',
      sizeMissing: 'Missing: the size of this tank. The model database has no value with a source, so nothing is estimated. Enter the size from the manual to see how full the tank is and to press Emptied.',
      sizeModel: (size) => `Size from the model database: ${size} ml.`, sizeOwn: (size) => `Your setting: ${size} ml.`,
      clear: 'Clear the size',
      eventWarning: 'Dirty-water tank almost full', eventFull: 'Dirty-water tank full or not in place',
    },
  },
  pl: {
    setupTitle: (name) => `Konfiguracja liczenia wody: ${name}`,
    allGood: 'Sprawdzenia konfiguracji zakończone',
    notTracked: 'Śledzenie wody nie jest skonfigurowane',
    remaining: 'Pozostało', used: 'Zużyto', lastRefill: 'Ostatnie dolanie', diagnostics: 'Diagnostyka',
    model: 'Model', tank: 'Zbiornik', accuracy: 'Szacowana niepewność', unknown: 'nieznany',
    change: 'Zmie\u0144', save: 'Zapisz', tankSize: 'Pojemno\u015B\u0107 zbiornika', useModel: 'U\u017Cyj pojemno\u015Bci modelu',
    source: { user_option: 'Twoje ustawienie', card: 'ustawienie karty', calibration: 'formularz kalibracji', configured: 'konfiguracja', model: 'baza modeli' },
    calibrated: (n) => `Skalibrowane na ${n} ${n === 1 ? 'pustym zbiorniku' : 'pustych zbiornikach'}`,
    learns: 'Kalibruje si\u0119 samo za ka\u017Cdym razem, gdy stacja zg\u0142osi pusty zbiornik',
    refill: {
      dock_auto: 'Dolanie: rozpoznawane automatycznie, gdy stacja skasuje b\u0142\u0105d braku wody',
      button: 'Dolanie: Tw\u00F3j przycisk dolania', lid: 'Dolanie: czujnik klapy zbiornika', measured: 'Poziom: mierzony czujnikiem',
      manual: 'Dolanie: po napełnieniu naci\u015Bnij Dolano (karta, strona urz\u0105dzenia albo automatyzacja)',
    },
    fullQ: 'Czy zbiornik czystej wody jest teraz pe\u0142ny?',
    fullAuto: 'Tak: liczenie startuje teraz. Po dolaniu w stacji potwierdź je raz albo włącz „Zawsze dolewam do pełna”, a kolejne dolania ze stacji będą liczone automatycznie.',
    refillQ: 'Wykryto dolanie — czy zbiornik jest pełny?',
    refillHint: 'Dolanie może być częściowe, więc poziom pozostaje nieznany do potwierdzenia. Z „Zawsze dolewam do pełna” kolejne dolania ze stacji liczą się jako pełne automatycznie.',
    refillYes: 'Tak, pełny',
    refillEntityMissing: entity => `Przypisany czujnik/przycisk dolania (${_esc(entity)}) nie istnieje — wybierz go ponownie w Ustawieniach → Dolewanie. Do tego czasu dolania nie są wykrywane.`,
    notRefill: 'To nie było dolanie',
    notRefillDone: 'Cofnięto dolanie; woda zużyta wcześniej znów się liczy.',
    alwaysFull: 'Zawsze dolewam do pełna',
    alwaysFullSaved: 'Zapisano: dolania ze stacji liczą się teraz jako pełny zbiornik.',
    fullManual: 'Tak: liczenie startuje teraz. Nie jest pe\u0142ny: najpierw go napełnij, potem potwierd\u017A.',
    pausedQ: 'Bilans wody jest niepełny. Zużycie z dostępnych sygnałów jest nadal zapisywane.',
    pausedHint: 'Pozostała ilość wody jest nieznana. Napełnij śledzony zbiornik do pełna i potwierdź, aby przywrócić bilans. Kalibracja robota zostaje zachowana.',
    missingRate: 'Brak tempa zużycia wody',
    missingRateHint: 'Dostępne sygnały nie pozwalają wyliczyć zużycia. Wpisz zmierzone tempo w Konserwacja → Własne pomiary (opcjonalnie). Potwierdzenie pełnego zbiornika nie ustali tego tempa; pozostała ilość wody pozostaje nieznana.',
    yesFull: 'Tak, zbiornik jest pe\u0142ny',
    needSize: 'Baza modeli nie zna zbiornika tego robota. Wpisz u\u017Cyteczn\u0105 pojemno\u015B\u0107 zbiornika czystej wody.',
    mopSignal: 'Brak sygna\u0142u, kiedy robot mopuje, wi\u0119c nie da si\u0119 jeszcze oszacowa\u0107 zu\u017Cycia wody.',
    openSignals: 'Wybierz sygna\u0142 mopowania',
    invalidSize: 'Wpisz pojemno\u015B\u0107 od 100 do 10000 ml.',
    failed: 'Nie uda\u0142o si\u0119 zapisa\u0107. Spr\u00F3buj ponownie.',
    supply: (n, d, f = String) => `Wystarczy na ok. ${f(n)} ${n === 1 ? 'sprz\u0105tanie' : !Number.isInteger(n) || (n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 10 || n % 100 >= 20)) ? 'sprz\u0105tania' : 'sprz\u0105ta\u0144'}${d != null ? ` (ok. ${f(d)} ${d === 1 ? 'dzie\u0144' : !Number.isInteger(d) ? 'dnia' : 'dni'})` : ''}`,
    lastTank: (e, note, f = String) => `Ostatni pusty zbiornik: szacunek ${e > 0 ? '+' : ''}${f(e)}%${note ? ` (${note})` : ', potem nauczony'}`,
    typical: (e, f = String) => `Typowy b\u0142\u0105d ostatnich zbiornik\u00F3w: \u00B1${f(e)}%`,
    markEmpty: 'Zbiornik jest teraz pusty',
    refilled: 'Dolano',
    markedEmpty: 'Oznaczono jako pusty; szacunek uczy si\u0119 z tego zbiornika.',
    markedRefilled: 'Zapisano dolanie; liczenie startuje od pe\u0142nego zbiornika.',
    actionsLabel: 'Akcje wody',
    working: 'Zapisywanie\u2026',
    undo: 'Cofnij',
    undoIn: (s) => `Cofnij (${s} s)`,
    undone: 'Cofni\u0119to; przywr\u00F3cono poprzedni stan.',
    undoChanged: 'Nie mo\u017Cna cofn\u0105\u0107: robot zu\u017Cy\u0142 ju\u017C wod\u0119 albo stan zbiornika si\u0119 zmieni\u0142.',
    undoExpired: 'Cofni\u0119cie nie jest ju\u017C dost\u0119pne.',
    noPermission: 'Mo\u017Cesz sprawdza\u0107 poziom wody; administrator mo\u017Ce w\u0142\u0105czy\u0107 te akcje.',
    info: {
      split_wash_completion_missing: 'Oddzielne uczenie podłogi i mycia mopa wymaga bezwzględnego licznika ukończonych myć. Stan stacji ani przycisk nie potwierdzają ukończenia; podstawowe śledzenie nadal działa.',
      split_water_measurement_missing: 'Oddzielne uczenie podłogi i mycia mopa wymaga pomiaru wody: zmierzonego dolania do pełna albo czujnika objętości czystego zbiornika. Powierzchnia i stan mycia nie podają ml.',
      manual_refill: 'Wskaz\u00F3wka: strona urz\u0105dzenia robota ma przycisk Dolano, kt\u00F3ry mo\u017Cesz doda\u0107 do panelu albo tagu NFC.',
      no_empty_signal: 'Ten robot nie zg\u0142asza pustego zbiornika. Gdy sko\u0144czy mu si\u0119 woda, naci\u015Bnij Zbiornik jest teraz pusty u g\u00F3ry karty wody (albo ten sam przycisk na stronie urz\u0105dzenia robota), a szacunek si\u0119 nauczy.',
      signal_unavailable: 'Sygna\u0142 robota jest chwilowo niedost\u0119pny; liczenie wr\u00F3ci, gdy si\u0119 pojawi.',
      not_tracked: 'Ten robot nie zg\u0142asza mopowania. Je\u015Bli ma zbiornik wody, wpisz jego pojemno\u015B\u0107, aby zacz\u0105\u0107 liczenie.',
    },
    dirty: {
      title: 'Zbiornik brudnej wody', byRobot: 'Zgłasza robot.', estimate: 'szacunek',
      status: { ok: 'Nie jest pełny', full: 'Pełny: opróżnij go', full_or_missing: 'Pełny albo wyjęty', missing: 'Wyjęty' },
      noSignal: 'Sygnał robota jest teraz niedostępny.',
      about: (p) => `Pełny w około ${p}%`, atLeast: (p) => `Pełny co najmniej w ${p}%`, shouldBeFull: 'Powinien być pełny: opróżnij go',
      amount: (used, size) => `${used} z ${size} ml`, emptiedAt: (when) => `opróżniono ${when}`,
      note: 'Szacunek z czystej wody zużytej od ostatniego opróżnienia. Część tej wody wysycha na podłodze, więc w zbiorniku może być jej mniej.',
      noteIncomplete: 'Części zużycia wody nie dało się policzyć, więc zbiornik może być pełniejszy, niż widać.',
      awaiting: 'Opróżnij zbiornik i naciśnij Opróżniony. Szacunek zaczyna się od tej chwili.',
      usageUnknown: 'Nie dało się policzyć wody zużytej od ostatniego opróżnienia. Zajrzyj do zbiornika.',
      emptied: 'Opróżniony', marked: 'Zapisano; liczenie zaczyna się od pustego zbiornika brudnej wody.',
      shortFull: 'Brudna woda: pełno', shortNear: 'Brudna woda: prawie pełno', shortCheck: 'Brudna woda: sprawdź',
      needSize: 'Brakuje pojemności zbiornika brudnej wody. Wpisz ją w Ustawienia → Model i pojemność.',
      robotReports: 'Ten robot sam zgłasza stan zbiornika brudnej wody; nie trzeba nic potwierdzać.',
      sizeTitle: 'Zbiornik brudnej wody (opcjonalnie)', sizeField: 'Pojemność zbiornika brudnej wody',
      sizeMissing: 'Brakuje pojemności tego zbiornika. Baza modeli nie ma wartości ze źródłem, więc nic nie jest szacowane. Wpisz pojemność z instrukcji, aby widzieć zapełnienie i móc nacisnąć Opróżniony.',
      sizeModel: (size) => `Pojemność z bazy modeli: ${size} ml.`, sizeOwn: (size) => `Twoje ustawienie: ${size} ml.`,
      clear: 'Usuń pojemność',
      eventWarning: 'Zbiornik brudnej wody prawie pełny', eventFull: 'Zbiornik brudnej wody pełny albo wyjęty',
    },
  },
  it: {
    setupTitle: (name) => `Configura il monitoraggio dell'acqua: ${name}`,
    allGood: 'Controlli della configurazione superati',
    notTracked: "Il monitoraggio dell'acqua non è configurato",
    remaining: 'Rimasta', used: 'Usata', lastRefill: 'Ultimo rabbocco', diagnostics: 'Diagnostica',
    model: 'Modello', tank: 'Serbatoio', accuracy: 'Incertezza stimata', unknown: 'sconosciuto',
    change: 'Cambia', save: 'Salva', tankSize: 'Capacità del serbatoio', useModel: 'Usa la capacità del modello',
    source: { user_option: 'la tua impostazione', card: 'impostazione della scheda', calibration: 'modulo di calibrazione', configured: 'configurazione', model: 'archivio dei modelli' },
    calibrated: (n) => `Calibrato su ${n} ${n === 1 ? 'serbatoio vuoto' : 'serbatoi vuoti'}`,
    learns: 'Si calibra da solo ogni volta che la base segnala il serbatoio vuoto',
    refill: {
      dock_auto: "Rabbocco: riconosciuto da solo quando scompare l'errore di acqua finita della base",
      button: 'Rabbocco: il tuo pulsante di rabbocco', lid: 'Rabbocco: sensore del coperchio del serbatoio', measured: 'Livello: misurato da un sensore',
      manual: 'Rabbocco: premi Riempito dopo aver riempito (scheda, pagina del dispositivo o automazione)',
    },
    fullQ: "Il serbatoio dell'acqua pulita ora è pieno?",
    fullAuto: 'Sì: il monitoraggio inizia ora. Dopo un rabbocco nella base confermalo una volta, oppure attiva «Riempio sempre fino in fondo»; i rabbocchi successivi nella base vengono poi contati da soli.',
    refillQ: 'Rabbocco rilevato: il serbatoio è pieno?',
    refillHint: 'Un rabbocco può essere parziale, quindi il livello resta sconosciuto finché non confermi. Con «Riempio sempre fino in fondo» i rabbocchi successivi nella base valgono da soli come pieno.',
    refillYes: 'Sì, è pieno',
    refillEntityMissing: entity => `Il sensore o il pulsante di rabbocco (${_esc(entity)}) non esiste. Sceglilo di nuovo in Impostazioni → Rabbocco; fino ad allora i rabbocchi non vengono rilevati.`,
    notRefill: 'Non era un rabbocco',
    notRefillDone: "Rabbocco annullato; l'acqua usata prima viene contata di nuovo.",
    alwaysFull: 'Riempio sempre fino in fondo',
    alwaysFullSaved: 'Salvato: i rabbocchi nella base ora valgono come serbatoio pieno.',
    fullManual: 'Sì: il monitoraggio inizia ora. Non è pieno: prima riempilo, poi conferma.',
    pausedQ: "Il bilancio dell'acqua è incompleto. Il consumo dai segnali disponibili viene comunque registrato.",
    pausedHint: "L'acqua rimasta non è nota. Riempi del tutto il serbatoio monitorato e conferma per ripristinare il bilancio. Quello che il robot ha appreso resta.",
    missingRate: "Manca il consumo d'acqua",
    missingRateHint: "Con i segnali disponibili non si può calcolare il consumo d'acqua. Inserisci un consumo misurato in Manutenzione → Le tue misure (facoltative). Confermare il serbatoio pieno non basta a ricavarlo; l'acqua rimasta resta sconosciuta.",
    yesFull: 'Sì, il serbatoio è pieno',
    needSize: "L'archivio dei modelli non conosce il serbatoio di questo robot. Inserisci la capacità utile del serbatoio dell'acqua pulita.",
    mopSignal: "Nessun segnale indica quando questo robot lava, quindi il consumo d'acqua non si può ancora stimare.",
    openSignals: 'Scegli il segnale di lavaggio',
    invalidSize: 'Inserisci una capacità tra 100 e 10000 ml.',
    failed: 'Impossibile salvare. Riprova.',
    supply: (n, d, f = String) => `Basta per circa ${f(n)} ${n === 1 ? 'pulizia' : 'pulizie'}${d != null ? ` (circa ${f(d)} ${d === 1 ? 'giorno' : 'giorni'})` : ''}`,
    lastTank: (e, note, f = String) => `Ultimo serbatoio vuoto: la stima era sbagliata del ${e > 0 ? '+' : ''}${f(e)}%${note ? ` (${note})` : ', poi appresa'}`,
    typical: (e, f = String) => `Errore tipico degli ultimi serbatoi: ±${f(e)}%`,
    markEmpty: 'Il serbatoio ora è vuoto',
    refilled: 'Riempito',
    markedEmpty: 'Segnato come vuoto; la stima impara da questo serbatoio.',
    markedRefilled: 'Rabbocco salvato; il monitoraggio riparte da un serbatoio pieno.',
    actionsLabel: "Azioni per l'acqua",
    working: 'Salvataggio…',
    undo: 'Annulla',
    undoIn: (s) => `Annulla (${s} s)`,
    undone: 'Annullato; è tornato lo stato precedente.',
    undoChanged: 'Impossibile annullare: nel frattempo il robot ha usato acqua o il serbatoio è cambiato.',
    undoExpired: "Non è più possibile annullare.",
    noPermission: "Puoi vedere il livello dell'acqua; un amministratore può autorizzare queste azioni.",
    info: {
      split_wash_completion_missing: "Per apprendere separatamente pavimento e lavaggio dei panni serve un contatore assoluto dei lavaggi completati. Uno stato della base o un pulsante non confermano il completamento; il monitoraggio di base funziona comunque.",
      split_water_measurement_missing: "Per apprendere separatamente pavimento e lavaggio dei panni serve il consumo d'acqua misurato: un riempimento completo misurato o un sensore di volume del serbatoio dell'acqua pulita. Superficie e stato di lavaggio da soli non danno i ml.",
      manual_refill: 'Suggerimento: la pagina del dispositivo del robot ha un pulsante Riempito che puoi mettere su una plancia o associare a un tag NFC.',
      no_empty_signal: "Questo robot non segnala il serbatoio vuoto. Quando finisce l'acqua, premi Il serbatoio ora è vuoto in alto nella scheda dell'acqua (o lo stesso pulsante nella pagina del dispositivo), così la stima impara.",
      signal_unavailable: 'Un segnale del robot al momento non è disponibile; il conteggio riprende quando torna.',
      not_tracked: "Questo robot non segnala il lavaggio. Se ha un serbatoio dell'acqua, inserisci la capacità per iniziare il monitoraggio.",
    },
    dirty: {
      title: "Serbatoio dell'acqua sporca", byRobot: 'Segnalato dal robot.', estimate: 'stima',
      status: { ok: 'Non è pieno', full: 'Pieno: svuotalo', full_or_missing: 'Pieno o non inserito', missing: 'Non inserito' },
      noSignal: 'Il segnale del robot al momento non è disponibile.',
      about: (p) => `Pieno al ${p}% circa`, atLeast: (p) => `Pieno almeno al ${p}%`, shouldBeFull: 'Dovrebbe essere pieno: svuotalo',
      amount: (used, size) => `${used} di ${size} ml`, emptiedAt: (when) => `svuotato: ${when}`,
      note: "Stima basata sull'acqua pulita usata dall'ultimo svuotamento. Una parte di quell'acqua si asciuga sul pavimento, quindi nel serbatoio può essercene meno.",
      noteIncomplete: "Una parte del consumo d'acqua non è stata conteggiata, quindi il serbatoio può essere più pieno di quanto indicato.",
      awaiting: 'Svuota il serbatoio e premi Svuotato. La stima parte da quel momento.',
      usageUnknown: "Non è stato possibile contare l'acqua usata dall'ultimo svuotamento. Controlla il serbatoio.",
      emptied: 'Svuotato', marked: "Salvato; il conteggio riparte dal serbatoio dell'acqua sporca vuoto.",
      shortFull: 'Acqua sporca: pieno', shortNear: 'Acqua sporca: quasi pieno', shortCheck: 'Acqua sporca: controlla',
      needSize: "Manca la capacità del serbatoio dell'acqua sporca. Inseriscila in Impostazioni → Modello e capacità.",
      robotReports: "Questo robot segnala da solo lo stato del serbatoio dell'acqua sporca; non c'è nulla da confermare.",
      sizeTitle: "Serbatoio dell'acqua sporca (facoltativo)", sizeField: "Capacità del serbatoio dell'acqua sporca",
      sizeMissing: "Manca la capacità di questo serbatoio. L'archivio dei modelli non ha un valore con una fonte, quindi non viene stimato nulla. Inserisci la capacità indicata nel manuale per vedere quanto è pieno e poter premere Svuotato.",
      sizeModel: (size) => `Capacità dall'archivio dei modelli: ${size} ml.`, sizeOwn: (size) => `La tua impostazione: ${size} ml.`,
      clear: 'Cancella la capacità',
      eventWarning: "Serbatoio dell'acqua sporca quasi pieno", eventFull: "Serbatoio dell'acqua sporca pieno o non inserito",
    },
  },
};
const VWM_TANK_REASON_LABEL = {
  calibration_sample_unconfirmed: 'unusual, waiting for the next tank to confirm',
  calibration_sample_outlier: 'not learned: far from the usual (for example a partly filled tank)',
  calibration_sample_out_of_range: 'not learned: observation outside the supported correction range',
  calibration_sample_over_capacity: 'not learned: prediction exceeds one tank; check refills or use a measured cycle',
  calibration_sample_incomplete_cycle: 'not learned: signals were missing',
  calibration_sample_no_refill_since_empty: 'not learned: no refill since the last empty tank',
  calibration_sample_sequential_estimate: 'not learned: a vacuum-then-mop run was estimated in this tank',
  calibration_sample_mixed_modes: 'not learned: this tank mixed vacuum-then-mop and vacuum-and-mop',
  calibration_sample_setting_crossing: 'not learned: settings changed too often in this tank',
  calibration_sample_partial_refill_possible: 'waiting: the tank may have been only partly refilled',
};
const VWM_TANK_REASON_LABEL_PL = {
  calibration_sample_unconfirmed: 'nietypowy, czeka na potwierdzenie przy nast\u0119pnym zbiorniku',
  calibration_sample_outlier: 'nienauczony: daleko od zwyk\u0142ego (np. zbiornik nape\u0142niony cz\u0119\u015Bciowo)',
  calibration_sample_out_of_range: 'nienauczony: pomiar poza obsługiwanym zakresem korekty',
  calibration_sample_over_capacity: 'nienauczony: prognoza przekracza jeden zbiornik; sprawdź dolania lub użyj zmierzonego cyklu',
  calibration_sample_incomplete_cycle: 'nienauczony: brakowa\u0142o sygna\u0142\u00F3w',
  calibration_sample_no_refill_since_empty: 'nienauczony: bez dolania od poprzedniego pustego zbiornika',
  calibration_sample_sequential_estimate: 'nienauczony: w tym zbiorniku szacowano tryb „najpierw odkurzanie, potem mop”',
  calibration_sample_mixed_modes: 'nienauczony: w tym zbiorniku mieszano tryby sprzątania',
  calibration_sample_setting_crossing: 'nienauczony: ustawienia zbyt często zmieniały się w tym zbiorniku',
  calibration_sample_partial_refill_possible: 'czeka: zbiornik mógł być dolany tylko częściowo',
};
const VWM_TANK_REASON_LABEL_IT = {
  calibration_sample_unconfirmed: 'insolito, in attesa di conferma dal prossimo serbatoio',
  calibration_sample_outlier: 'non appreso: lontano dal solito (per esempio serbatoio riempito in parte)',
  calibration_sample_out_of_range: "non appreso: osservazione fuori dall'intervallo di correzione supportato",
  calibration_sample_over_capacity: 'non appreso: la previsione supera un serbatoio; controlla i rabbocchi o usa un ciclo misurato',
  calibration_sample_incomplete_cycle: 'non appreso: mancavano dei segnali',
  calibration_sample_no_refill_since_empty: "non appreso: nessun rabbocco dall'ultimo serbatoio vuoto",
  calibration_sample_sequential_estimate: 'non appreso: in questo serbatoio è stato stimato un ciclo «prima aspirazione, poi lavaggio»',
  calibration_sample_mixed_modes: 'non appreso: in questo serbatoio sono state usate modalità di pulizia diverse',
  calibration_sample_setting_crossing: 'non appreso: in questo serbatoio le impostazioni sono cambiate troppo spesso',
  calibration_sample_partial_refill_possible: 'in attesa: il serbatoio potrebbe essere stato riempito solo in parte',
};
const VWM_EVENT = 'ha_vacuum_water_monitor_state_changed';


/**
 * HA Vacuum Water Monitor v3.0.0
 * Lovelace card for tracking vacuum cleaner water levels, history, maintenance and stats
 * Supports Roborock, Dreame, iRobot, Ecovacs, and generic vacuums
 * Multi-device | Tab navigation | Brand profiles | Auto-discovery | Maintenance scheduler
 * v3.0.0 - 2026-03-24
 */

// Brand profiles - pre-filled sensor names per brand/model
const BRAND_PROFILES = {
  'roborock_s8_maxv_ultra': {
    label: 'Roborock S8 MaxV Ultra',
    icon: '',
    water_total_ml: 4000,
    vacuum_entity: 'vacuum.roborock_s8_maxv_ultra',
    // Official Roborock integration entities only \u2014 private template sensors
    // and input_helpers (water_used_input, water_sensor, last_session_sensor,
    // last_reset_entity) are NOT baked into the profile because they render
    // as `unknown` on fresh HACS installs. Advanced users can still wire DIY
    // helpers via per-card YAML config (see README "Advanced YAML"). (v5.0.4)
    dock_error_sensor: 'sensor.roborock_s8_maxv_ultra_dock_error',
    main_brush_sensor: 'sensor.roborock_s8_maxv_ultra_main_brush_time_left',
    side_brush_sensor: 'sensor.roborock_s8_maxv_ultra_side_brush_time_left',
    filter_time_sensor: 'sensor.roborock_s8_maxv_ultra_filter_time_left',
    sensor_dirty_sensor: 'sensor.roborock_s8_maxv_ultra_sensor_time_left',
    dock_brush_sensor: 'sensor.roborock_s8_maxv_ultra_dock_maintenance_brush_time_left',
    dock_strainer_sensor: 'sensor.roborock_s8_maxv_ultra_dock_strainer_time_left',
    dock_clean_water_sensor: 'binary_sensor.roborock_s8_maxv_ultra_dock_clean_water_box',
    dock_dirty_water_sensor: 'binary_sensor.roborock_s8_maxv_ultra_dock_dirty_water_box',
    water_shortage_sensor: 'binary_sensor.roborock_s8_maxv_ultra_water_shortage',
    mop_attached_sensor: 'binary_sensor.roborock_s8_maxv_ultra_mop_attached',
    mop_drying_sensor: 'binary_sensor.roborock_s8_maxv_ultra_mop_drying',
    area_sensor: 'sensor.roborock_s8_maxv_ultra_cleaning_area',
    duration_sensor: 'sensor.roborock_s8_maxv_ultra_cleaning_time',
    last_clean_start: 'sensor.roborock_s8_maxv_ultra_last_clean_begin',
    last_clean_end: 'sensor.roborock_s8_maxv_ultra_last_clean_end',
    charge_sensor: 'sensor.roborock_s8_maxv_ultra_battery',
    // Wire the server-side state machine to the real Roborock select
    // entities \u2014 without these the tick falls back to `standard`/`medium`
    // defaults (~50% underestimation at deep/high mopping). (v5.0.4)
    mop_mode_entity: 'select.roborock_s8_maxv_ultra_mop_mode',
    mop_intensity_entity: 'select.roborock_s8_maxv_ultra_mop_intensity',
  },
  'roborock_q7': {
    label: 'Roborock Q7',
    icon: '',
    water_total_ml: 200,
    vacuum_entity: 'vacuum.roborock_q7',
    main_brush_sensor: 'sensor.roborock_q7_main_brush_time_left',
    side_brush_sensor: 'sensor.roborock_q7_side_brush_time_left',
    filter_time_sensor: 'sensor.roborock_q7_filter_time_left',
    charge_sensor: 'sensor.roborock_q7_battery',
  },
  'dreame_l20_ultra': {
    label: 'Dreame L20 Ultra',
    icon: '\uD83E\uDD16',
    water_total_ml: 4000,
    vacuum_entity: 'vacuum.dreame_l20_ultra',
    charge_sensor: 'sensor.dreame_l20_ultra_battery',
  },
  'irobot_j7': {
    label: 'iRobot j7+',
    icon: '',
    water_total_ml: 0,
    vacuum_entity: 'vacuum.irobot_j7',
    charge_sensor: 'sensor.irobot_j7_battery_level',
  },
  'ecovacs': {
    label: 'Ecovacs (generic)',
    icon: '\uD83E\uDD16',
    water_total_ml: 240,
    vacuum_entity: 'vacuum.ecovacs',
  },
  'generic': {
    label: 'Generic Vacuum',
    icon: '',
    water_total_ml: 0,
  },
};

// Mop wash states — status values that indicate the robot is washing or about to wash its mop
// Each transition INTO one of these states consumes `wash_volume_ml` of water (default 150 ml)
const MOP_WASH_STATES = [
  'washing_the_mop',
  'washing_the_mop_2',
  'going_to_wash_the_mop',
  'back_to_dock_washing_duster',
  'clean_mop_cleaning',
  'segment_clean_mop_cleaning',
  'zoned_clean_mop_cleaning',
];

// Default water dosing per m² by mop_mode (ml/m²)
const DEFAULT_USAGE_PER_M2 = {};
// Default multiplier by mop_intensity (or mop_water_level)
const DEFAULT_INTENSITY_FACTOR = { low: 0.8, medium: 1.0, high: 1.2, max: 1.3, custom: 1.0, smart_mode: 1.0, custom_water_flow: 1.0 };
// Default volume (ml) consumed per wash event
const DEFAULT_WASH_VOLUME_ML = null;
// Minimum area delta (m²) that triggers area-based dosing
const AREA_MIN_DELTA = 0.1;
// Minimum seconds between automatic resets (debounce)
const RESET_COOLDOWN_SEC = 60;

// Q1/Q2: Research-based calibration profiles per robot model
// Water usage (ml/m²) and cleaning efficiency data
// Model catalog (5.16.0): only the generic entry ships with the card. The
// integration sends the entries of the robots shown when the card loads, and
// the whole list when the model database opens (ha_vacuum_water_monitor/
// profile_catalog). Model recognition stays in the integration.
const CALIBRATION_DATA = {
  "generic": {
    "label": "Unknown model",
    "tank_ml": null,
    "robot_tank_ml": null,
    "water_per_m2": {},
    "mop_wash_ml": null,
    "estimate_basis": null,
    "uncertainty_percent": null,
    "notes": "Model not recognised: set the tank capacity to enable percentages."
  }
};
// Names the integration resolved, as sent (for example 'a170') -> catalog key.
const VWM_PROFILE_ALIASES = {};
const VWM_CATALOG = { complete: false, loading: null, asked: new Set() };
function vwmMergeCatalog(result) {
  if (!result || typeof result !== 'object') return;
  for (const [key, entry] of Object.entries(result.profiles || {})) {
    if (entry && typeof entry === 'object') CALIBRATION_DATA[key] = { ...(CALIBRATION_DATA[key] || {}), ...entry };
  }
  Object.assign(VWM_PROFILE_ALIASES, result.aliases || {});
  if (result.complete) VWM_CATALOG.complete = true;
}

// Published, model-specific facts are kept separate from estimated ml/m²
// values. This avoids treating conditional manufacturer maxima (for example
// "up to 240 m² per fill") as measured water-dosing rates.
function _calibrationFacts(model, lang = 'en') {
  if (!model) return [];
  const facts = [];
  const number = (value) => Number(value).toLocaleString('en-US');
  const add = (value, label) => {
    if (value !== undefined && value !== null) facts.push(`${number(value)} ${label}`);
  };
  add(model.dock_clean_tank_ml, 'ml clean dock');
  add(model.dock_dirty_tank_ml, 'ml dirty dock');
  add(model.robot_clean_tank_ml, 'ml robot');
  add(model.robot_dirty_tank_ml, 'ml robot dirty');
  if (model.tested_max_area_per_fill_m2) facts.push(`up to ${number(model.tested_max_area_per_fill_m2)} m²/fill (manufacturer test)`);
  if (model.mop_max_rpm) facts.push(`${number(model.mop_max_rpm)} rpm max`);
  if (model.mop_lift_max_mm) facts.push(`${number(model.mop_lift_max_mm)} mm lift max`);
  if (model.mop_pressure_max_n) facts.push(`${number(model.mop_pressure_max_n)} N pressure max`);
  if (model.water_flow_levels_count) facts.push(`${number(model.water_flow_levels_count)} water levels`);
  if (model.mop_wash_stages) facts.push(`${number(model.mop_wash_stages)}-stage mop wash`);
  if (model.continuous_fresh_water) facts.push('continuous fresh-water delivery');
  if (model.mop_wash_pre_task_ml) facts.push(`${number(model.mop_wash_pre_task_ml)} ml pre-task`);
  if (model.mop_wash_mid_task_ml) facts.push(`${number(model.mop_wash_mid_task_ml)} ml mid-task`);
  if (model.mop_wash_interval_m2_options) facts.push(`wash interval: ${model.mop_wash_interval_m2_options.join(' / ')} m² (default ${model.mop_wash_interval_m2_default} m²)`);
  if (model.mop_wash_interval_min_options) facts.push(`wash interval: ${model.mop_wash_interval_min_options.join(' / ')} min (default ${model.mop_wash_interval_min_default} min)`);
  if (model.mop_wash_frequency_levels) facts.push(`${number(model.mop_wash_frequency_levels)} wash-frequency levels`);
  if (model.mop_cleaning_preferences) facts.push(`${number(model.mop_cleaning_preferences)} mop-cleaning preferences`);
  if (model.mop_wash_temp_c) facts.push(`${number(model.mop_wash_temp_c)}°C wash`);
  if (model.drying_temp_c) facts.push(`${number(model.drying_temp_c)}°C drying air`);
  if (model.smart_dirt_detection) facts.push('smart dirt detection');
  if (model.auto_detergent) facts.push('automatic detergent dosing');
  if (!['pl', 'it'].includes(lang)) return facts;
  const labels = lang === 'it' ? {"ml clean dock":"ml di acqua pulita nella base","ml dirty dock":"ml di acqua sporca nella base","ml robot dirty":"ml di acqua sporca nel robot","ml robot":"ml nel robot","m²/fill (manufacturer test)":"m² a serbatoio (prova del produttore)","up to ":"fino a ","rpm max":"giri/min max","mm lift max":"mm di sollevamento max","N pressure max":"N di pressione max","water levels":"livelli d'acqua","-stage mop wash":" fasi di lavaggio dei panni","continuous fresh-water delivery":"erogazione continua di acqua pulita","ml pre-task":"ml prima dell'attività","ml mid-task":"ml durante l'attività","wash interval: ":"intervallo di lavaggio: ","(default ":"(predefinito ","wash-frequency levels":"livelli di frequenza di lavaggio","mop-cleaning preferences":"preferenze di lavaggio dei panni","°C wash":"°C di lavaggio","°C drying air":"°C di asciugatura","smart dirt detection":"rilevamento dello sporco","automatic detergent dosing":"dosaggio automatico del detergente"} : {"ml clean dock": "ml czystej wody w stacji", "ml dirty dock": "ml brudnej wody w stacji", "ml robot dirty": "ml brudnej wody w robocie", "ml robot": "ml w robocie", "m²/fill (manufacturer test)": "m² na zbiornik (test producenta)", "up to ": "do ", "rpm max": "obr./min maks.", "mm lift max": "mm uniesienia maks.", "N pressure max": "N nacisku maks.", "water levels": "poziomów wody", "-stage mop wash": " etapów mycia mopa", "continuous fresh-water delivery": "ciągłe podawanie czystej wody", "ml pre-task": "ml przed zadaniem", "ml mid-task": "ml w trakcie zadania", "wash interval: ": "odstęp mycia: ", "(default ": "(domyślnie ", "wash-frequency levels": "poziomów częstotliwości mycia", "mop-cleaning preferences": "ustawień mycia mopa", "°C wash": "°C mycia", "°C drying air": "°C suszenia", "smart dirt detection": "rozpoznawanie zabrudzeń", "automatic detergent dosing": "automatyczne dozowanie detergentu"};
  return facts.map(fact => Object.entries(labels).reduce((text, [from, to]) => text.split(from).join(to), fact));
}

/* ===== HA Tools split — inline shared infrastructure ===== */
// Bento Design System CSS (inline copy — keeps tool standalone)
const HA_VACUUM_WATER_MONITOR_BENTO_CSS = `
/* ═══════════════════════════════════════════════
   HA Tools — Bento Design System v2.0 (Premium)
   ═══════════════════════════════════════════════ */


/* keyboard a11y */
:focus-visible { outline: 2px solid var(--bento-primary, #6366f1); outline-offset: 2px; border-radius: 3px; }
:host {
  /* Brand palette — diamond top, gradient-friendly */
  --bento-primary: #6366f1;
  --bento-primary-2: #8b5cf6;
  --bento-primary-3: #ec4899;
  --bento-primary-hover: #4f46e5;
  --bento-primary-light: rgba(99, 102, 241, 0.08);
  --bento-primary-glow: rgba(99, 102, 241, 0.35);
  --bento-success: #10B981;
  --bento-success-light: rgba(16, 185, 129, 0.10);
  --bento-success-border: rgba(16, 185, 129, 0.25);
  --bento-error: #EF4444;
  --bento-error-light: rgba(239, 68, 68, 0.10);
  --bento-error-border: rgba(239, 68, 68, 0.25);
  --bento-warning: #F59E0B;
  --bento-warning-light: rgba(245, 158, 11, 0.10);
  --bento-warning-border: rgba(245, 158, 11, 0.25);
  --bento-info: #06b6d4;
  --bento-info-light: rgba(6, 182, 212, 0.10);
  --bento-info-border: rgba(6, 182, 212, 0.25);

  /* Theme */
  --bento-bg:     var(--primary-background-color, #fafaf9);
  --bento-bg-2:   var(--card-background-color, #f5f5f4);
  --bento-card:   var(--card-background-color, #ffffff);
  --bento-glass:  rgba(255, 255, 255, 0.7);
  --bento-border: var(--divider-color, #e7e5e4);
  --bento-border-strong: rgba(0, 0, 0, 0.08);
  --bento-text:           var(--primary-text-color,   #0c0a09);
  --bento-text-secondary: var(--secondary-text-color, #57534e);
  --bento-text-muted:     var(--secondary-text-color, #57534e);

  /* Radii */
  --bento-radius-xs: 8px;
  --bento-radius-sm: 12px;
  --bento-radius-md: 18px;
  --bento-radius-lg: 24px;
  --bento-radius-pill: 999px;

  /* Shadows — modern, layered */
  --bento-shadow-sm: 0 1px 2px rgba(0,0,0,0.04), 0 1px 3px rgba(0,0,0,0.02);
  --bento-shadow-md: 0 4px 12px rgba(0,0,0,0.05), 0 2px 6px rgba(0,0,0,0.03);
  --bento-shadow-lg: 0 24px 48px -12px rgba(0,0,0,0.10), 0 12px 24px -8px rgba(0,0,0,0.05);
  --bento-shadow-glow: 0 0 0 1px rgba(99,102,241,0.15), 0 8px 32px -8px rgba(99,102,241,0.25);

  /* Gradients */
  --bento-grad-primary: linear-gradient(135deg, #6366f1, #8b5cf6);
  --bento-grad-rainbow: linear-gradient(135deg, #6366f1 0%, #8b5cf6 50%, #ec4899 100%);
  --bento-grad-success: linear-gradient(135deg, #10b981, #34d399);
  --bento-grad-error:   linear-gradient(135deg, #ef4444, #f87171);
  --bento-grad-warning: linear-gradient(135deg, #f59e0b, #fbbf24);

  /* Motion */
  --bento-trans-fast: 0.15s cubic-bezier(0.4, 0, 0.2, 1);
  --bento-trans:      0.25s cubic-bezier(0.4, 0, 0.2, 1);
  --bento-trans-slow: 0.4s cubic-bezier(0.4, 0, 0.2, 1);

  /* Typography */
  font-family: var(--ha-font-family-body,var(--paper-font-body1_-_font-family,system-ui));
  font-feature-settings: "cv11" 1, "ss01" 1;
  letter-spacing: -0.01em;
  display: block;
  color: var(--bento-text);
  -webkit-font-smoothing: antialiased;
  -moz-osx-font-smoothing: grayscale;
}

/* ── Dark mode ───────────────────────────────── */
:host(.bento-dark) {
    --bento-bg:     var(--primary-background-color, #0a0a0f);
    --bento-bg-2:   var(--card-background-color,    #111119);
    --bento-card:   var(--card-background-color,    #16161f);
    --bento-glass:  rgba(22, 22, 31, 0.7);
    --bento-border: var(--divider-color,            #27272f);
    --bento-border-strong: rgba(255, 255, 255, 0.08);
    --bento-text:           var(--primary-text-color,   #fafaf9);
    --bento-text-secondary: var(--secondary-text-color, #d6d3d1);
    --bento-text-muted:     var(--secondary-text-color, #d6d3d1);
    --bento-primary:        #818cf8;
    --bento-primary-2:      #a78bfa;
    --bento-primary-3:      #f472b6;
    --bento-primary-light:  rgba(129, 140, 248, 0.12);
    --bento-primary-glow:   rgba(129, 140, 248, 0.45);
    --bento-success: #34d399;
    --bento-success-light:  rgba(52, 211, 153, 0.12);
    --bento-success-border: rgba(52, 211, 153, 0.30);
    --bento-error:   #f87171;
    --bento-error-light:    rgba(248, 113, 113, 0.12);
    --bento-error-border:   rgba(248, 113, 113, 0.30);
    --bento-warning: #fbbf24;
    --bento-warning-light:  rgba(251, 191, 36, 0.12);
    --bento-warning-border: rgba(251, 191, 36, 0.30);
    --bento-info:    #22d3ee;
    --bento-info-light:     rgba(34, 211, 238, 0.12);
    --bento-info-border:    rgba(34, 211, 238, 0.30);
    --bento-shadow-sm: 0 1px 2px rgba(0,0,0,0.4);
    --bento-shadow-md: 0 4px 12px rgba(0,0,0,0.4), 0 2px 6px rgba(0,0,0,0.2);
    --bento-shadow-lg: 0 24px 48px -12px rgba(0,0,0,0.6), 0 12px 24px -8px rgba(0,0,0,0.3);
    --bento-shadow-glow: 0 0 0 1px rgba(129,140,248,0.2), 0 8px 32px -8px rgba(129,140,248,0.5);
    --bento-grad-primary: linear-gradient(135deg, #818cf8, #a78bfa);
    --bento-grad-rainbow: linear-gradient(135deg, #818cf8, #a78bfa 50%, #f472b6);
    color-scheme: dark !important;
  }
:host(.bento-dark) .card, :host(.bento-dark) .card-container, :host(.bento-dark) .main-card, :host(.bento-dark) .panel-card {
    background: var(--bento-card) !important; color: var(--bento-text) !important; border-color: var(--bento-border) !important;
  }
:host(.bento-dark) input, :host(.bento-dark) select, :host(.bento-dark) textarea { background: var(--bento-bg-2); color: var(--bento-text); border-color: var(--bento-border); }
:host(.bento-dark) table th { background: var(--bento-bg-2); color: var(--bento-text-secondary); border-color: var(--bento-border); }
:host(.bento-dark) table td { color: var(--bento-text); border-color: var(--bento-border); }
:host(.bento-dark) pre, :host(.bento-dark) code { background: #1e1e2e !important; color: #e2e8f0 !important; }

/* ── Reset & motion preferences ──────────────── */
* { box-sizing: border-box; }
@media (prefers-reduced-motion: reduce) { * { animation-duration: 0s !important; transition-duration: 0s !important; } }

/* ── Main Card Wrapper ───────────────────────── */
.card {
  background: var(--bento-card);
  border: 1px solid var(--bento-border);
  border-radius: var(--bento-radius-md);
  box-shadow: var(--bento-shadow-md);
  color: var(--bento-text);
  font-family: var(--ha-font-family-body,var(--paper-font-body1_-_font-family,system-ui));
  position: relative;
  transition: box-shadow var(--bento-trans), border-color var(--bento-trans);
}

/* ── Header ──────────────────────────────────── */
.header {
  padding: 20px 24px 0;
  display: flex; align-items: center; gap: 12px;
}
.header-icon { font-size: 24px; }
.header-title {
  font-size: 18px; font-weight: 700; letter-spacing: -0.02em;
  color: var(--bento-text);
}
.header-badge {
  margin-left: auto;
  background: var(--bento-grad-primary); color: #fff;
  font-size: 12px; padding: 4px 10px; border-radius: var(--bento-radius-pill);
  font-weight: 700; letter-spacing: 0.04em; text-transform: uppercase;
  box-shadow: 0 4px 14px -2px var(--bento-primary-glow);
}
.content { padding: 20px 24px 24px; }

/* ── Tabs (modern pill style) ────────────────── */
.tabs, .tab-bar, .tab-nav, .tab-header {
  display: flex !important; gap: 4px !important;
  padding: 4px !important;
  background: var(--bento-bg-2) !important;
  border-radius: var(--bento-radius-pill) !important;
  margin-bottom: 20px !important;
  overflow: visible !important;
  -webkit-overflow-scrolling: touch !important;
  flex-wrap: wrap !important; border-bottom: 0 !important;
  width: 100%; max-width: 100%; box-sizing: border-box;
}
.tab, .tab-btn, .tab-button, .dtab {
  padding: 8px 16px !important;
  border: none !important; background: transparent !important; cursor: pointer !important;
  font-size: 13px !important; font-weight: 600 !important;
  font-family: var(--ha-font-family-body,var(--paper-font-body1_-_font-family,system-ui)) !important;
  color: var(--bento-text-secondary) !important;
  border-radius: var(--bento-radius-pill) !important;
  margin-bottom: 0 !important;
  transition: all var(--bento-trans) !important;
  white-space: normal !important; overflow-wrap: break-word; flex: 1 1 auto !important; text-align: center !important; min-height: 40px !important;
  letter-spacing: -0.005em !important;
}
.tab:hover, .tab-btn:hover, .tab-button:hover, .dtab:hover {
  color: var(--bento-text) !important;
  background: var(--bento-card) !important;
}
.tab.active, .tab-btn.active, .tab-button.active, .dtab.active {
  background: var(--bento-card) !important;
  color: var(--bento-primary) !important;
  box-shadow: var(--bento-shadow-sm) !important;
  font-weight: 700 !important;
}
.tab-content { display: block; }
.tab-content.active { animation: bentoFadeIn 0.35s cubic-bezier(0.4, 0, 0.2, 1); }
@keyframes bentoFadeIn {
  from { opacity: 0; transform: translateY(8px); }
  to   { opacity: 1; transform: translateY(0); }
}

/* ── Stat / KPI cards (premium) ──────────────── */
.stat-card, .stat-item, .metric-card, .kpi-card {
  background: var(--bento-bg-2) !important;
  border: 1px solid var(--bento-border) !important;
  border-radius: var(--bento-radius-sm) !important;
  padding: 18px !important;
  text-align: left !important;
  transition: transform var(--bento-trans), box-shadow var(--bento-trans), border-color var(--bento-trans);
  position: relative; overflow: hidden;
}
.stat-card::before, .metric-card::before, .kpi-card::before {
  content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 3px;
  background: var(--bento-grad-primary);
  opacity: 0; transition: opacity var(--bento-trans);
}
.stat-card:hover, .stat-item:hover, .metric-card:hover, .kpi-card:hover {
  transform: translateY(-2px); box-shadow: var(--bento-shadow-lg); border-color: var(--bento-primary-light);
}
.stat-card:hover::before, .metric-card:hover::before, .kpi-card:hover::before { opacity: 1; }
.stat-icon { font-size: 22px; margin-bottom: 6px; opacity: 0.85; }
.stat-value, .stat-val, .metric-value, .kpi-val {
  font-size: 26px; font-weight: 800; line-height: 1.1;
  letter-spacing: -0.02em; color: var(--bento-text);
  font-feature-settings: "tnum" 1;
}
.stat-label, .stat-lbl, .metric-label, .kpi-lbl {
  font-size: 12px; color: var(--bento-text-secondary);
  margin-top: 4px; text-transform: uppercase; letter-spacing: 0.06em; font-weight: 600;
}
.stat-num {
  font-size: 24px; font-weight: 800; color: var(--bento-primary);
  font-feature-settings: "tnum" 1; letter-spacing: -0.02em;
}
.stat-sub { font-size: 12px; color: var(--bento-text-muted); font-weight: 500; }

/* ── Overview grid ───────────────────────────── */
.overview-grid, .stats-grid, .summary-grid, .stat-cards, .kpi-grid, .metrics-grid {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
  gap: 12px; margin-bottom: 20px;
}

/* ── Section headers ─────────────────────────── */
.section-header, .section-title {
  display: flex; align-items: center; justify-content: space-between;
  position: relative; padding-left: 12px;
  font-size: 12px; font-weight: 700; color: var(--bento-text-secondary);
  text-transform: uppercase; letter-spacing: 0.08em;
  margin: 16px 0 10px;
}
.section-header::before, .section-title::before {
  content: ""; width: 4px; height: 4px; border-radius: 50%; background: var(--bento-primary);
  position: absolute; left: 0; top: 50%; transform: translateY(-50%); flex-shrink: 0;
}

/* ── Loading / Empty / Info ──────────────────── */
.loading-bar {
  height: 3px; border-radius: var(--bento-radius-pill);
  background: linear-gradient(90deg, var(--bento-primary), var(--bento-primary-2), transparent);
  background-size: 200% 100%;
  animation: bentoLoad 1.5s linear infinite; margin-bottom: 12px;
}
@keyframes bentoLoad { 0% { background-position: 200% 0; } 100% { background-position: -200% 0; } }

.empty-state, .no-data, .no-results {
  text-align: center; color: var(--bento-text-secondary);
  padding: 40px 20px; font-size: 14px;
  background: var(--bento-bg-2); border-radius: var(--bento-radius-md);
  border: 1px dashed var(--bento-border);
}
.info-note, .tip-box {
  font-size: 13px; color: var(--bento-text-secondary);
  background: var(--bento-primary-light);
  border-radius: var(--bento-radius-sm); padding: 12px 14px;
  border-left: 3px solid var(--bento-primary); margin-top: 12px;
  line-height: 1.55;
}
.last-updated {
  font-size: 12px; color: var(--bento-text-muted);
  text-align: right; margin-top: 12px; font-feature-settings: "tnum" 1;
}

/* ── Buttons (premium) ───────────────────────── */
.refresh-btn {
  background: var(--bento-bg-2); border: 1px solid var(--bento-border);
  border-radius: var(--bento-radius-pill); padding: 6px 14px;
  font-size: 12px; color: var(--bento-text-secondary);
  cursor: pointer; font-weight: 600; transition: all var(--bento-trans);
  font-family: var(--ha-font-family-body,var(--paper-font-body1_-_font-family,system-ui));
}
.refresh-btn:hover {
  background: var(--bento-card); color: var(--bento-primary);
  border-color: var(--bento-primary); transform: translateY(-1px);
  box-shadow: var(--bento-shadow-sm);
}
.toggle-btn, .action-btn {
  background: var(--bento-grad-primary); border: none;
  border-radius: var(--bento-radius-xs); padding: 8px 16px;
  font-size: 13px; color: #fff; cursor: pointer; font-weight: 600;
  transition: all var(--bento-trans); font-family: var(--ha-font-family-body,var(--paper-font-body1_-_font-family,system-ui));
  letter-spacing: -0.005em;
  box-shadow: 0 4px 12px -2px var(--bento-primary-glow);
}
.toggle-btn:hover, .action-btn:hover {
  transform: translateY(-1px);
  box-shadow: 0 8px 20px -4px var(--bento-primary-glow);
}
.send-btn, .btn-primary {
  width: 100%;
  background: var(--bento-grad-primary); color: #fff;
  border: none; border-radius: var(--bento-radius-sm);
  padding: 12px 20px; font-size: 14px; font-weight: 700;
  cursor: pointer; font-family: var(--ha-font-family-body,var(--paper-font-body1_-_font-family,system-ui));
  letter-spacing: -0.01em;
  transition: all var(--bento-trans);
  box-shadow: 0 4px 14px -2px var(--bento-primary-glow);
}
.send-btn:hover, .btn-primary:hover {
  transform: translateY(-2px);
  box-shadow: 0 12px 28px -6px var(--bento-primary-glow);
}
.send-btn:active, .btn-primary:active { transform: translateY(0); }
.send-btn:disabled, .btn-primary:disabled {
  opacity: 0.5; cursor: not-allowed; transform: none; box-shadow: none;
}

/* ── Badges / Status (modern pill) ───────────── */
.badge, .status-badge, .tag, .chip {
  padding: 4px 12px; border-radius: var(--bento-radius-pill);
  font-size: 12px; font-weight: 700; display: inline-flex; align-items: center; gap: 5px;
  letter-spacing: 0.04em; text-transform: uppercase;
  border: 1px solid;
}
.badge-ok, .badge-success { background: var(--bento-success-light); color: var(--bento-success); border-color: var(--bento-success-border); }
.badge-er, .badge-error   { background: var(--bento-error-light);   color: var(--bento-error);   border-color: var(--bento-error-border); }
.badge-warn, .badge-warning { background: var(--bento-warning-light); color: var(--bento-warning); border-color: var(--bento-warning-border); }
.badge-info { background: var(--bento-info-light); color: var(--bento-info); border-color: var(--bento-info-border); }

.count-badge {
  font-size: 12px; font-weight: 700; padding: 3px 10px;
  border-radius: var(--bento-radius-pill); display: inline-flex; align-items: center;
  font-feature-settings: "tnum" 1;
}
.error-badge { background: var(--bento-error-light); color: var(--bento-error); border: 1px solid var(--bento-error-border); }
.warn-badge  { background: var(--bento-warning-light); color: var(--bento-warning); border: 1px solid var(--bento-warning-border); }
.info-badge  { background: var(--bento-primary-light); color: var(--bento-primary); border: 1px solid var(--bento-border); }
.ok-badge    { background: var(--bento-success-light); color: var(--bento-success); border: 1px solid var(--bento-success-border); }

/* ── Tables (modern) ─────────────────────────── */
table { width: 100%; border-collapse: separate; border-spacing: 0; }
th {
  background: var(--bento-bg-2); color: var(--bento-text-secondary);
  font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em;
  padding: 12px 16px; text-align: left;
  border-bottom: 1px solid var(--bento-border);
}
th:first-child { border-top-left-radius: var(--bento-radius-sm); }
th:last-child  { border-top-right-radius: var(--bento-radius-sm); }
td {
  padding: 14px 16px; border-bottom: 1px solid var(--bento-border);
  color: var(--bento-text); font-size: 13px;
}
tr { transition: background var(--bento-trans-fast); }
tr:hover td { background: var(--bento-primary-light); }
tr:last-child td { border-bottom: 0; }

/* ── Forms / Inputs ──────────────────────────── */
input, select, textarea {
  padding: 10px 14px; border: 1.5px solid var(--bento-border);
  border-radius: var(--bento-radius-xs);
  background: var(--bento-card); color: var(--bento-text);
  font-size: 14px; font-family: var(--ha-font-family-body,var(--paper-font-body1_-_font-family,system-ui));
  transition: all var(--bento-trans); outline: none;
  letter-spacing: -0.005em;
}
input:focus, select:focus, textarea:focus {
  border-color: var(--bento-primary);
  box-shadow: 0 0 0 4px var(--bento-primary-light);
}
input::placeholder, textarea::placeholder { color: var(--bento-text-muted); }

/* ── Code blocks ─────────────────────────────── */
code {
  background: var(--bento-bg-2); padding: 2px 6px;
  border-radius: 4px; font-size: 12px;
  font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, monospace;
  border: 1px solid var(--bento-border);
}
pre {
  background: #1e1e2e; color: #e2e8f0;
  padding: 16px; border-radius: var(--bento-radius-sm);
  font-size: 12.5px; overflow-x: auto; line-height: 1.65;
  white-space: pre-wrap; overflow-wrap: break-word;
  font-family: "JetBrains Mono", ui-monospace, monospace;
  box-shadow: var(--bento-shadow-md);
}

/* ── Grid layouts ────────────────────────────── */
.schedule-grid, .send-grid {
  display: grid; grid-template-columns: 1fr 1fr; gap: 12px;
}
.schedule-card, .send-card, .info-card {
  background: var(--bento-bg-2); border: 1px solid var(--bento-border);
  border-radius: var(--bento-radius-sm); padding: 16px;
  transition: all var(--bento-trans);
}
.schedule-card:hover, .send-card:hover, .info-card:hover {
  border-color: var(--bento-primary-light); transform: translateY(-1px);
  box-shadow: var(--bento-shadow-md);
}

/* ── Log entries ─────────────────────────────── */
.log-entry {
  display: flex; flex-wrap: wrap; align-items: flex-start;
  gap: 4px 8px; padding: 10px 12px;
  border-radius: var(--bento-radius-sm); margin-bottom: 6px;
  font-size: 12.5px; min-width: 0; overflow: hidden;
  border: 1px solid transparent; transition: all var(--bento-trans-fast);
}
.error-entry { background: var(--bento-error-light); border-color: var(--bento-error-border); }
.warn-entry  { background: var(--bento-warning-light); border-color: var(--bento-warning-border); }
.log-time { color: var(--bento-text-muted); font-feature-settings: "tnum" 1; flex-shrink: 0; font-family: "JetBrains Mono", monospace; }
.log-domain {
  font-weight: 700; flex-shrink: 1; min-width: 0; max-width: 100%;
  overflow: hidden; text-overflow: ellipsis; overflow-wrap: break-word;
}
.error-domain { color: var(--bento-error); }
.warn-domain  { color: var(--bento-warning); }
.log-msg {
  color: var(--bento-text-secondary); flex-basis: 100%;
  overflow-wrap: break-word;
  white-space: pre-wrap; min-width: 0; line-height: 1.55;
}

/* ── Send status ─────────────────────────────── */
.send-status {
  padding: 12px 16px; border-radius: var(--bento-radius-sm);
  margin-top: 14px; font-size: 13px; font-weight: 600;
  text-align: center; letter-spacing: -0.005em;
  border: 1px solid;
}
.send-status.sending { background: var(--bento-primary-light); color: var(--bento-primary); border-color: var(--bento-border); }
.send-status.success { background: var(--bento-success-light); color: var(--bento-success); border-color: var(--bento-success-border); }
.send-status.error   { background: var(--bento-error-light);   color: var(--bento-error);   border-color: var(--bento-error-border); }

/* ── Scrollbar ───────────────────────────────── */
::-webkit-scrollbar { width: 8px; height: 8px; }
::-webkit-scrollbar-track { background: transparent; }
::-webkit-scrollbar-thumb { background: var(--bento-border); border-radius: var(--bento-radius-pill); border: 2px solid transparent; background-clip: content-box; }
::-webkit-scrollbar-thumb:hover { background: var(--bento-text-muted); background-clip: content-box; }

/* ── Animations ──────────────────────────────── */
@keyframes bentoSpin  { to { transform: rotate(360deg); } }
@keyframes bentoPulse { 0%,100% { opacity: 1; } 50% { opacity: .5; } }
@keyframes bentoSlideIn { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: translateY(0); } }
@keyframes bentoStaggerIn { from { opacity: 0; transform: translateY(12px) scale(0.98); } to { opacity: 1; transform: translateY(0) scale(1); } }

/* Apply stagger to grids of stat-cards */
.stats-grid > *, .overview-grid > *, .summary-grid > * {
  animation: bentoStaggerIn 0.35s cubic-bezier(0.4, 0, 0.2, 1) both;
}
.stats-grid > *:nth-child(1)  { animation-delay: 0.02s; }
.stats-grid > *:nth-child(2)  { animation-delay: 0.06s; }
.stats-grid > *:nth-child(3)  { animation-delay: 0.10s; }
.stats-grid > *:nth-child(4)  { animation-delay: 0.14s; }
.stats-grid > *:nth-child(5)  { animation-delay: 0.18s; }
.stats-grid > *:nth-child(6)  { animation-delay: 0.22s; }

/* ── Mobile — 768 px ─────────────────────────── */
@media (max-width: 768px) {
  .content { padding: 16px; }
  .header { padding: 16px 16px 0; }
  .tabs { gap: 2px !important; padding: 3px !important; }
  .tab, .tab-button, .tab-btn { padding: 6px 12px !important; font-size: 12px !important; }
  .overview-grid, .stats-grid, .summary-grid, .stat-cards, .kpi-grid, .metrics-grid {
    grid-template-columns: repeat(2, 1fr); gap: 10px;
  }
  .stat-value, .stat-val, .kpi-val, .metric-val { font-size: 22px; }
  .stat-label, .stat-lbl, .kpi-lbl, .metric-lbl { font-size: 12px; }
  .send-grid, .schedule-grid { grid-template-columns: 1fr; }
  .log-entry { flex-wrap: wrap; gap: 2px 6px; padding: 8px 10px; }
  .log-domain { max-width: 60%; font-size: 12px; }
  .log-msg { flex-basis: 100%; max-width: 100%; font-size: 12px; }
  pre { padding: 12px; font-size: 12px; }
  h2 { font-size: 18px; }
  h3 { font-size: 15px; }
  table { font-size: 12.5px; }
  th, td { padding: 10px 12px; }
}
@media (max-width: 480px) {
  .tabs { gap: 1px !important; padding: 2px !important; }
  .tab, .tab-button, .tab-btn { padding: 5px 10px !important; font-size: 12px !important; }
  .overview-grid, .stats-grid, .summary-grid { grid-template-columns: 1fr 1fr; }
  .stat-value, .stat-val, .kpi-val { font-size: 18px; }
}
`;
/* ============================================================ */

class HAVacuumWaterMonitor extends HTMLElement {
  static getConfigElement() { return document.createElement('ha-vacuum-water-monitor-editor'); }
  constructor() {
    super();
    this._toolId = this.tagName.toLowerCase().replace('ha-', '');
    this._lang = _vwmLang(navigator.language);
    this.attachShadow({ mode: 'open' });
    this._hass = null;
    this._config = {};
    this._lastRenderTime = 0;
    this._renderScheduled = false;
    this._firstRender = true;
    this._activeTab = 'water';
    this._activeDeviceIdx = 0;
    this._maintenanceItems = []; // custom maintenance items from HA Store
    this._userDevices = []; // user-added devices from HA Store
    this._refillConfig = {}; // refill method config from HA Store
    this._lastHtml = ''; // cache to prevent unnecessary DOM updates
    this._serverState = { settings: {}, tank_states: {} };
    this._discoveredVacuums = [];
    this._serverReady = false;
    this._featureAccess = null;
    this._accessDenied = false;
    this._accessEpoch = 0;
    this._serverLoadPromise = null;
    this._serverRefreshPending = false;
    this._serverUnsub = null;
    this._subscriptionGeneration = 0;
    this._subscriptionPending = null;
    this._health = {};
    this._healthAt = 0;
    this._healthPromise = null;
    this._capacityEdit = null;
  }

  // Theme luminance: getComputedStyle only on connect and when HA themes change,
  // never on ordinary state updates (5.14.2).
  _syncTheme(hass) {
    try {
      var _bg = (getComputedStyle(this).getPropertyValue('--card-background-color') || getComputedStyle(this).getPropertyValue('--primary-background-color') || '').trim();
      var _d = false;
      if (_bg) {
        var _h, _r, _g, _b, _m;
        if (_bg.charAt(0) === '#') { _h = _bg.slice(1); if (_h.length === 3) _h = _h.replace(/(.)/g, '$1$1'); _r = parseInt(_h.slice(0,2),16); _g = parseInt(_h.slice(2,4),16); _b = parseInt(_h.slice(4,6),16); }
        else { _m = _bg.match(/[\d.]+/g); if (_m) { _r = +_m[0]; _g = +_m[1]; _b = +_m[2]; } }
        if (_r != null) _d = (0.2126*_r + 0.7152*_g + 0.0722*_b) / 255 < 0.5;
      } else if (hass && hass.themes) { _d = !!hass.themes.darkMode; }
      this.classList.toggle('bento-dark', _d);
    } catch (e) {}
    vwmApplyTheme(this);
  }

  set hass(hass) {
    if (hass && (!this._themeSynced || hass.themes !== this._themeRef || hass.selectedTheme !== this._selectedThemeRef)) {
      this._themeRef = hass.themes; this._selectedThemeRef = hass.selectedTheme;
      this._themeSynced = !!this.isConnected;
      this._syncTheme(hass);
    }
    if (hass?.locale?.language || hass?.language) this._lang = _vwmLang(hass.locale?.language || hass.language);
    const previous = this._hass?.user, next = hass?.user;
    if (previous && (previous.id !== next?.id || previous.is_admin !== next?.is_admin || next?.is_active === false)) {
      this._closeServerSubscription(); this._serverReady = false;
      this._clearPrivateAccess();
    }
    this._hass = hass;
    if (!hass) return;
    this._syncPreviewMode();
    this._ensureServerState();

    // Gate ONLY the periodic hass-driven refresh: server Store changes render
    // independently via _ensureServerState(), and UI/tab actions call _render()
    // directly. Skipping when no vacuum.* state changed avoids a full DOM
    // rebuild (and scroll/focus loss) every 10s while nothing is happening.
    const sig = this._hassSignature(hass);
    if (!this._firstRender && sig === this._lastHassSig) return;

    const now = Date.now();
    if (!this._firstRender && now - this._lastRenderTime < 10000) {
      if (!this._renderScheduled) {
        this._renderScheduled = true;
        setTimeout(() => {
          this._renderScheduled = false;
          this._lastHassSig = this._hassSignature(this._hass);
          this._render({ preserveDraft: true });
          this._lastRenderTime = Date.now();
        }, 10000 - (now - this._lastRenderTime));
      }
      return;
    }
    this._firstRender = false;
    this._lastHassSig = sig;
    this._render({ preserveDraft: true });
    this._lastRenderTime = now;
  }

  // Only the robots this card shows (and their charge entity) decide a
  // re-render; a state update elsewhere in Home Assistant costs no loop over
  // all entities (5.16.0). Until a robot is known (for example while Home
  // Assistant starts), vacuum entities are still watched so they appear.
  _hassSignature(hass) {
    if (!hass || !hass.states) return '';
    const st = hass.states;
    const ids = [];
    for (const device of (this._config ? this._getDevices() : [])) {
      if (device?.vacuum_entity) ids.push(device.vacuum_entity);
      if (device?.charge_sensor) ids.push(device.charge_sensor);
    }
    for (const vacuum of this._discoveredVacuums || []) if (vacuum?.entity_id) ids.push(vacuum.entity_id);
    if (!ids.length) {
      for (const id in st) if (id.startsWith('vacuum.')) ids.push(id);
    }
    let s = '';
    for (const id of new Set(ids)) {
      const entity = st[id];
      s += id + '=' + (entity ? entity.state + ':' + String(entity.attributes?.battery_level ?? '') : '') + ';';
    }
    return s;
  }

  _captureDraftState() {
    const sr = this.shadowRoot;
    const active = sr && sr.activeElement;
    const activeEditable = active && active.matches?.('input, select, textarea') ? active : null;
    const calibrationExpanded = sr.getElementById('vwm-custom-calibration-body')?.style.display === 'block';
    const historyDraft = ['hist-area', 'hist-water', 'hist-duration'].some(id => Boolean(sr.getElementById(id)?.value));
    const historyVacuum = sr.getElementById('hist-area')?.closest('[data-history-owner]')?.dataset.historyOwner ?? null;
    const details = [...sr.querySelectorAll('details')].map(detail => ({ id: detail.id, className: detail.className, open: detail.open }));
    if (!activeEditable && !calibrationExpanded && !historyDraft && !details.length) return null;
    const controls = [...sr.querySelectorAll('input, select, textarea')];
    const activeIndex = activeEditable ? controls.indexOf(activeEditable) : -1;
    return {
      historyVacuum,
      controls: (activeEditable || calibrationExpanded || historyDraft || details.some(d => d.open && (d.id === "cal-plan" || d.id === "cal-sharing" || d.className.includes("contribution-form"))) ? controls : []).map((control, index) => ({
        index,
        id: control.id || '',
        value: control.value,
        checked: !!control.checked,
      })),
      activeIndex,
      activeId: activeEditable?.id || '',
      selectionStart: typeof activeEditable?.selectionStart === 'number' ? activeEditable.selectionStart : null,
      selectionEnd: typeof activeEditable?.selectionEnd === 'number' ? activeEditable.selectionEnd : null,
      calibrationExpanded,
      details,
    };
  }

  _restoreDraftState(draft) {
    if (!draft) return;
    const sr = this.shadowRoot;
    const details = [...sr.querySelectorAll('details')];
    for (const saved of draft.details || []) {
      const detail = details.find(item => saved.id ? item.id === saved.id : item.className === saved.className);
      if (detail) detail.open = saved.open;
    }
    const controls = [...sr.querySelectorAll('input, select, textarea')];
    for (const saved of draft.controls) {
      const control = saved.id ? sr.getElementById(saved.id) : controls[saved.index];
      if (!control || (control.readOnly && control.dataset.measurementField)) continue;
      if (saved.id?.startsWith('hist-') && draft.historyVacuum !== control.closest('[data-history-owner]')?.dataset.historyOwner) continue;
      control.value = saved.value;
      if ('checked' in control) control.checked = saved.checked;
    }
    const expanded = sr.getElementById('vwm-custom-calibration-body');
    if (expanded && draft.calibrationExpanded) { expanded.style.display = 'block'; expanded.previousElementSibling?.setAttribute('aria-expanded', 'true'); }
    const active = draft.activeId ? sr.getElementById(draft.activeId) : (draft.activeIndex >= 0 ? controls[draft.activeIndex] : null);
    if (!active || (draft.activeId?.startsWith('hist-') && draft.historyVacuum !== active.closest('[data-history-owner]')?.dataset.historyOwner)) return;
    active.focus();
    if (draft.selectionStart !== null && typeof active.setSelectionRange === 'function') {
      try { active.setSelectionRange(draft.selectionStart, draft.selectionEnd); } catch (e) {}
    }
  }

  get _t() {
    const T = {
      pl: {
        title: 'Monitor Odkurzacza i Wody',
        loading: 'Wczytywanie...',
        noData: 'Brak danych',
        error: 'B\u0142\u0105d',
        water: 'Woda',
        vacuum: 'Odkurzacz',
        maintenance: 'Konserwacja',
        status: 'Status',
        lastRun: 'Ostatnie uruchomienie',
        nextRun: 'Nast\u0119pne uruchomienie',
        fillLevel: 'Poziom nape\u0142nienia',
        tankEmpty: 'Zbiornik pusty',
        tankFull: 'Zbiornik pe\u0142ny',
        refill: 'Nape\u0142nij',
        clean: 'Wyczy\u015B\u0107',
        history: 'Historia',
        noDevices: 'Brak skonfigurowanych urz\u0105dze\u0144.',
        addVacuum: 'Dodaj odkurzacz w zak\u0142adce Ustawienia.',
      },
      en: {
        title: 'Vacuum & Water Monitor',
        loading: 'Loading...',
        noData: 'No data',
        error: 'Error',
        water: 'Water',
        vacuum: 'Vacuum',
        maintenance: 'Maintenance',
        status: 'Status',
        lastRun: 'Last run',
        nextRun: 'Next run',
        fillLevel: 'Fill level',
        tankEmpty: 'Tank empty',
        tankFull: 'Tank full',
        refill: 'Refill',
        clean: 'Clean',
        history: 'History',
        noDevices: 'No configured devices.',
        addVacuum: 'Add a vacuum in the Settings tab.',
      },
      it: {
        title: 'Monitor di robot e acqua',
        loading: 'Caricamento...',
        noData: 'Nessun dato',
        error: 'Errore',
        water: 'Acqua',
        vacuum: 'Robot',
        maintenance: 'Manutenzione',
        status: 'Stato',
        lastRun: 'Ultimo avvio',
        nextRun: 'Prossimo avvio',
        fillLevel: 'Livello di riempimento',
        tankEmpty: 'Serbatoio vuoto',
        tankFull: 'Serbatoio pieno',
        refill: 'Riempi',
        clean: 'Pulisci',
        history: 'Cronologia',
        noDevices: 'Nessun dispositivo configurato.',
        addVacuum: 'Aggiungi un robot nella scheda Impostazioni.',
      },
    };
    return T[this._lang] || T.en;
  }

  setConfig(config) {
    if (!config) throw new Error('Configuration required');

    this._authoredConfigKeys = new Set(Object.keys(config));
    const authoredDevices = Array.isArray(config.devices)
      ? config.devices.map(device => this._withAuthoredProvenance(device, Object.keys(device || {})))
      : config.devices;

    this._config = {
      title: config.title || 'Vacuum Monitor',
      theme: 'system',
      brand_profile: config.brand_profile || null,
      warning_threshold: config.warning_threshold || 20,
      critical_threshold: config.critical_threshold || 10,
      show_filter: config.show_filter !== false,
      show_session: config.show_session !== false,
      show_refill_button: config.show_refill_button !== false,
      show_consumables: config.show_consumables !== false,
      show_dock_status: config.show_dock_status !== false,
      show_history: config.show_history !== false,
      show_stats: config.show_stats !== false,
      default_tab: config.default_tab || 'water',
      ...config,
      ...(Array.isArray(authoredDevices) ? { devices: authoredDevices } : {}),
    };

    const validTabs = new Set(['water', 'maintenance', 'history', 'stats', 'database', 'settings']);
    let savedNavigation = {};
    try {
      savedNavigation = JSON.parse(localStorage.getItem('ha-tools-vacuum-water-monitor-settings') || '{}') || {};
    } catch (e) { console.debug('[ha-vacuum-water-monitor] caught:', e); }
    this._activeTab = validTabs.has(config.default_tab) ? config.default_tab
      : validTabs.has(savedNavigation._activeTab) ? savedNavigation._activeTab : 'water';
    const hashTab = (location.hash || '').split('/').pop();
    if (!config.default_tab && (location.hash || '').startsWith('#' + this._toolId + '/') && validTabs.has(hashTab)) this._activeTab = hashTab;
    if (this._activeTab === 'database') { this._pendingSettingsAnchor = 'model'; this._modelDbOpen = true; }
    this._activeTab = this._canonicalTab(this._activeTab);
    this._activeDeviceIdx = Number.isInteger(savedNavigation._activeDeviceIdx) && savedNavigation._activeDeviceIdx >= 0
      ? savedNavigation._activeDeviceIdx : 0;
    try { localStorage.setItem('ha-tools-vacuum-water-monitor-settings', JSON.stringify({ _activeTab: this._activeTab, _activeDeviceIdx: this._activeDeviceIdx })); } catch(e) { console.debug('[ha-vacuum-water-monitor] caught:', e); }
    this._applyServerSettings();
    // Serialize authored configuration with the state refresh. A separate save
    // can race the initial projection and leave the ready card on stale data.
    if (!this.preview) this._ensureServerState(true);
  }

  _variant() { return ['tile','compact','full'].includes(this._config?.variant) ? this._config.variant : (this._config?.compact ? 'compact' : 'full'); }
  getCardSize() { return !this._compactExpanded && this._variant() === 'tile' ? 1 : 4; }
  getGridOptions() {
    if (!this._compactExpanded && this._variant() === 'tile') return {columns:6, rows:1, min_columns:6, min_rows:1};
    if (!this._compactExpanded && !this._config?.variant && this._config?.compact) return {columns:6, rows:'auto', min_rows:3, min_columns:3};
    return {columns:12, rows:'auto', min_rows:2, min_columns:6};
  }

  // Card on its own (no integration): read-only list of the robots Home
  // Assistant reports; nothing is written and no integration request is sent.
  _cardOnlyHtml(full) {
    const pl = this._lang === 'pl', it = this._lang === 'it';
    const line = `<div class="empty-state" role="status">${pl?'Dane Vacuum Water Monitor pochodzą z integracji Vacuum Water Monitor, której nie ma w tym Home Assistant.':it ? "I dati di Vacuum Water Monitor vengono dall'integrazione Vacuum Water Monitor, che non è configurata in questo Home Assistant." : 'Vacuum Water Monitor data comes from the Vacuum Water Monitor integration, which is not set up in this Home Assistant.'}</div>`;
    if (!full) return line;
    const states = this._hass?.states || {};
    const configured = (Array.isArray(this._config?.devices) ? this._config.devices : [this._config])
      .map(device => device?.vacuum_entity).filter(id => typeof id === 'string' && id.startsWith('vacuum.'));
    const ids = configured.length ? configured : Object.keys(states).filter(id => id.startsWith('vacuum.')).sort();
    const rows = ids.filter(id => states[id]).map(id => {
      const st = states[id], battery = st.attributes?.battery_level;
      let label = st.state;
      try { label = this._hass.formatEntityState ? this._hass.formatEntityState(st) : st.state; } catch (_) { label = st.state; }
      return `<div class="row" data-vwm-card-only-robot><span class="row-label">${_esc(st.attributes?.friendly_name || id)}</span><span class="row-val">${_esc(label)}${Number.isFinite(Number(battery)) && battery !== null && battery !== '' ? ` · ${_esc(String(Math.round(Number(battery))))}%` : ''}</span></div>`;
    }).join('');
    return line + (rows ? `<div class="details" data-vwm-card-only>${rows}</div>` : '');
  }

  // One Home Assistant notification per minor version, from an administrator's
  // session only, and only if it is not already there.
  _notifyIntegrationAvailable() {
    if (!INTEGRATION_AVAILABLE || this.preview || !this._backendMissing || this._hass?.user?.is_admin !== true) return;
    const minor = vwmMinorVersion();
    try { if (localStorage.getItem(VWM_INTEGRATION_NOTICE_KEY) === minor) return; } catch (_) { /* no storage: the existing-notification check still applies */ }
    if (vwmIntegrationNoticePending) return;
    const hass = this._hass, pl = this._lang === 'pl', it = this._lang === 'it';
    vwmIntegrationNoticePending = (async () => {
      try {
        const existing = await hass.callWS({type: 'persistent_notification/get'}).catch(() => null);
        if (!Array.isArray(existing) || !existing.some(item => item?.notification_id === VWM_INTEGRATION_NOTIFICATION_ID)) {
          const href = `https://github.com/MacSiem/ha-vacuum-water-monitor#${pl ? 'przej%C5%9Bcie-na-integracj%C4%99' : 'move-to-the-integration'}`;
          await hass.callService('persistent_notification', 'create', {
            notification_id: VWM_INTEGRATION_NOTIFICATION_ID,
            title: 'Vacuum Water Monitor',
            message: pl
              ? `Integracja Vacuum Water Monitor jest dostępna w HACS. Tylko ona daje bilans wody, historię, prognozy, encje i panel boczny; dalszy rozwój i wsparcie są w integracji. [Przejście na integrację](${href})`
              : it ? `L'integrazione Vacuum Water Monitor è disponibile in HACS. Solo l'integrazione offre il bilancio dell'acqua, la cronologia, le previsioni, le entità e il pannello laterale; lo sviluppo e l'assistenza proseguono lì. [Passa all'integrazione](${href})` : `The Vacuum Water Monitor integration is available in HACS. Only the integration provides the water balance, history, forecasts, entities and the sidebar panel; further development and support continue there. [Move to the integration](${href})`,
          });
        }
        try { localStorage.setItem(VWM_INTEGRATION_NOTICE_KEY, minor); } catch (_) { /* checked against the notification next time */ }
      } catch (err) {
        console.debug('[ha-vacuum-water-monitor] integration notice not created:', err);
      } finally {
        vwmIntegrationNoticePending = null;
      }
    })();
  }

  _integrationInfoVisible(cfg) {
    if (!INTEGRATION_AVAILABLE || this.preview || !this._backendMissing || this._hass?.user?.is_admin !== true) return false;
    if (cfg.compact && !this._compactExpanded) return false;
    let closed = this._integrationInfoClosed;
    if (!closed) { try { closed = localStorage.getItem(VWM_INTEGRATION_INFO_KEY); } catch (_) { closed = null; } }
    return closed !== vwmMinorVersion();
  }

  _integrationInfoHtml() {
    const pl = this._lang === 'pl', it = this._lang === 'it';
    const features = pl ? [
      'bilans wody w zbiorniku i śledzenie dolewek dla każdego robota',
      'historia sesji, prognoza i uczenie zużycia dla modelu',
      'encje Home Assistant, akcja „mark_refilled” i blueprint przypomnienia o dolaniu',
      'naprawy, które prowadzą przez konfigurację, oraz panel boczny',
      'reguły dostępu dla domowników',
    ] : it ? [
      "bilancio dell'acqua nel serbatoio e registro dei rabbocchi per ogni robot",
      'cronologia delle sessioni, previsioni e apprendimento del consumo per modello',
      "entità di Home Assistant, l'azione mark_refilled e il blueprint per ricordare il rabbocco",
      'riparazioni che guidano la configurazione e il pannello laterale',
      'regole di accesso per chi vive in casa',
    ] : [
      'tank water balance and refill tracking for each robot',
      'session history, forecasts and per-model consumption learning',
      'Home Assistant entities, the mark_refilled action and the refill reminder blueprint',
      'Repairs that guide the setup, and the sidebar panel',
      'access rules for household members',
    ];
    const href = `https://github.com/MacSiem/ha-vacuum-water-monitor#${pl ? 'przej%C5%9Bcie-na-integracj%C4%99' : 'move-to-the-integration'}`;
    return `<aside class="vwm-integration-info" data-vwm-integration-info role="note" style="position:relative;margin:0 0 12px;padding:12px 40px 12px 14px;border:1px solid var(--divider-color,#d0d7de);border-radius:12px;background:var(--secondary-background-color,transparent);color:var(--primary-text-color);font-size:13px;line-height:1.5">
      <button type="button" data-vwm-integration-info-close aria-label="${pl?'Zamknij':it ? 'Chiudi' : 'Close'}" style="position:absolute;top:4px;right:4px;min-width:36px;min-height:36px;border:0;background:none;color:var(--secondary-text-color);font-size:18px;cursor:pointer">×</button>
      <div><strong>${pl?'Vacuum Water Monitor działa najlepiej z integracją':it ? 'Vacuum Water Monitor funziona al meglio con la sua integrazione' : 'Vacuum Water Monitor works best with its integration'}</strong></div>
      <div>${pl?'Tylko integracja daje:':it ? "Solo l'integrazione offre:" : 'Only the integration provides:'}</div>
      <ul style="margin:4px 0;padding-left:20px">${features.map(item => `<li>${_esc(item)}</li>`).join('')}</ul>
      <div>${pl?'Dalszy rozwój i wsparcie są w integracji; sama karta dostaje tylko poprawki.':it ? "Lo sviluppo e l'assistenza proseguono nell'integrazione; la sola scheda riceve soltanto correzioni." : 'Further development and support continue in the integration; the card on its own gets fixes only.'} <a href="${href}" target="_blank" rel="noopener noreferrer">${pl?'Przejście na integrację':it ? "Passa all'integrazione" : 'Move to the integration'}</a></div>
    </aside>`;
  }

  // Home Assistant calls the hass setter on every state change in the house.
  // Once loaded, the card follows Store changes through events; a full reload
  // (get_state, list_vacuums) happens at most every 5 minutes or on setConfig.
  async _ensureServerState(force = false) {
    if (!this._hass || !this.isConnected) return null;
    // Without the integration (card installed on its own) there is no data to
    // read: say so once and stay quiet until Home Assistant loads it.
    const components = this._hass.config?.components;
    const backendMissing = !this.preview && Array.isArray(components) && !components.includes(VWM_DOMAIN);
    if (backendMissing !== !!this._backendMissing) {
      this._backendMissing = backendMissing;
      this._serverLoadError = false;
      this._lastHtml = '';
      this._render({preserveDraft:true});
    }
    if (backendMissing) { this._notifyIntegrationAvailable(); return null; }
    if (this._serverLoadPromise) {
      if (force) this._serverRefreshPending = true;
      return this._serverLoadPromise;
    }
    if (!force && this._serverReady && Date.now() - (this._serverLoadedAt || 0) < 300000) return null;
    this._serverLoadedAt = Date.now();
    const accessEpoch = this._accessEpoch;
    this._serverLoadPromise = (async () => {
      try {
        const [state, listed] = await Promise.all([
          this._hass.callWS({ type: `${VWM_DOMAIN}/get_state` }),
          this._hass.callWS({ type: `${VWM_DOMAIN}/list_vacuums` }),
        ]);
        if (accessEpoch !== this._accessEpoch || !this.isConnected) return;
        await this._refreshFeatureAccess();
        if (accessEpoch !== this._accessEpoch || !this.isConnected) return;
        // Registry or settings changed while these snapshots were in flight.
        // Do not render them; the pending refresh will fetch both again.
        if (this._serverRefreshPending) return;
        this._serverState = {
          settings: (state && state.settings) || {},
          tank_states: (state && state.tank_states) || {},
          vacuum_aliases: (state && state.vacuum_aliases) || {},
          registry_identity_conflicts: (state && state.registry_identity_conflicts) || [],
          ambiguous_vacuum_ids: (state && state.ambiguous_vacuum_ids) || [],
        };
        this._discoveredVacuums = (listed && listed.vacuums) || [];
        this._balanceLinks = listed && listed.balance_links;
        // Model entries of the robots shown arrive before the first ready
        // render, so capacities never jump after it.
        await this._loadCatalog();
        if (accessEpoch !== this._accessEpoch || !this.isConnected) return;
        this._applyServerSettings();
        // Opening a dashboard never overwrites settings (5.16.0). A robot the
        // integration has no settings for yet imports this card's YAML once.
        await this._importYamlOnce();
        if (accessEpoch !== this._accessEpoch || !this.isConnected) return;
        this._subscribeServerEvents();
        this._refreshHealth(true);
        this._serverReady = true;
        this._serverLoadError = false;
        this._lastHtml = '';
        this._render({ preserveDraft: true });
      } catch (err) {
        if (accessEpoch !== this._accessEpoch) return;
        if (err?.code === 'unauthorized') {
          this._accessDenied = true;
          this._clearPrivateAccess(false);
          this._lastHtml = '';
          this._render();
        }
        if (err?.code !== 'unauthorized' && !this._serverReady) {
          this._serverLoadError = true; this._lastHtml = ''; this._render({preserveDraft:true});
        }
        console.error('[ha-vacuum-water-monitor] server state load failed:', err);
      } finally {
        this._serverLoadPromise = null;
        if (this._serverRefreshPending) {
          this._serverRefreshPending = false;
          await this._ensureServerState(true);
        }
      }
    })();
    return this._serverLoadPromise;
  }

  _closeServerSubscription(serverClosed = false) {
    this._subscriptionGeneration++;
    if (!serverClosed) this._serverUnsub?.();
    this._serverUnsub = null;
  }

  _subscribeServerEvents() {
    if (this._serverUnsub || this._subscriptionPending || !this._hass?.connection?.subscribeMessage) return;
    const generation = this._subscriptionGeneration;
    const pending = {};
    this._subscriptionPending = pending;
    this._hass.connection.subscribeMessage((event) => {
      if (generation !== this._subscriptionGeneration) return;
      if (event?.access_revoked) {
        this._closeServerSubscription(true);
        this._clearPrivateAccess(false); this._accessDenied = true; this._serverReady = false;
        this._lastHtml = ''; this._render(); return;
      }
      const data = (event && event.data) || {};
      if (data.feature_access_changed) {
        this._clearPrivateAccess(); this._accessDenied = true; this._lastHtml = ''; this._render();
        setTimeout(() => this._ensureServerState(true), 0); return;
      }
      if (Array.isArray(data.authorized_vacuums)) {
        const allowed = new Set(data.authorized_vacuums);
        const old = this._serverState.tank_states || {};
        if (Object.keys(old).some(entity => !allowed.has(entity))) {
          this._clearPrivateAccess(); this._accessDenied = true; this._lastHtml = ''; this._render();
          setTimeout(() => this._ensureServerState(true), 0); return;
        }
      }
      if (data.state_changed || data.registry_rename || data.registry_changed) this._waterHistory=null;
      if (data.registry_rename || data.registry_changed || data.settings_changed || data.state_changed || (data.settings && this._featureAccess)) setTimeout(() => this._ensureServerState(true), 0);
      if (data.settings && !this._featureAccess) {
        const linksChanged = JSON.stringify(this._robotLinks()) !== JSON.stringify(data.settings.robot_links || {});
        const devicesChanged = ['configured_devices', 'user_devices'].some(key =>
          JSON.stringify(this._serverState.settings?.[key] || []) !== JSON.stringify(data.settings[key] || []));
        this._serverState.settings = data.settings;
        this._applyServerSettings();
        // Linked programs live in discovery descriptors, not in settings.
        if (linksChanged || devicesChanged) setTimeout(() => this._ensureServerState(true), 0);
      }
      if (data.tank_states && data.partial) {
        // A refill or a run starting/ending changes the history the event leaves
        // out: reload the full state instead of waiting for the 5-minute refresh.
        const old = this._serverState.tank_states || {};
        const historyMoved = Object.entries(data.tank_states).some(([vacuum, tank]) =>
          !Object.hasOwn(old, vacuum) || (old[vacuum] || {}).last_reset_ts !== tank.last_reset_ts
          || (old[vacuum] || {}).session_start_ts !== tank.session_start_ts);
        if (historyMoved) setTimeout(() => this._ensureServerState(true), 0);
      }
      if (data.tank_states) {
        // Events carry the live balance only (history stays out of the
        // recorder); merge per vacuum so sessions and refills are kept.
        const merged = { ...(this._serverState.tank_states || {}) };
        for (const [vacuum, tank] of Object.entries(data.tank_states)) {
          merged[vacuum] = data.partial ? { ...(merged[vacuum] || {}), ...tank } : tank;
        }
        this._serverState.tank_states = merged;
      }
      // A refill, a paused count or a finished setup changes what the panel asks.
      const setupMoved = Boolean(data.tank_states) && Object.values(data.tank_states).some(tank => tank
        && ('initialized' in tank || 'accounting_incomplete' in tank || 'last_reset_ts' in tank));
      this._refreshHealth(Boolean(data.settings || data.settings_changed) || setupMoved);
      this._lastHtml = '';
      this._render({ preserveDraft: true });
    }, { type: `${VWM_DOMAIN}/subscribe` }).then((unsub) => {
      if (this._subscriptionPending === pending) this._subscriptionPending = null;
      if (generation !== this._subscriptionGeneration) {
        unsub();
        if (this._serverReady && !this._accessDenied) this._subscribeServerEvents();
      } else this._serverUnsub = unsub;
    }).catch((err) => {
      if (this._subscriptionPending === pending) this._subscriptionPending = null;
      console.debug('[ha-vacuum-water-monitor] event subscription failed:', err);
    });
  }

  // One report per robot from the server (the same one Repairs uses): tank size
  // and its source, accuracy, refill method and what needs the user.
  _refreshHealth(force = false) {
    if (!this._hass) return null;
    if (this._healthPromise) {
      if (force) this._healthAgain = true;
      return this._healthPromise;
    }
    const wait = 30000 - (Date.now() - (this._healthAt || 0));
    if (!force && wait > 0) {
      // Throttled, not dropped: one trailing refresh picks up the change.
      if (!this._healthTimer) this._healthTimer = setTimeout(() => { this._healthTimer = null; this._refreshHealth(true); }, wait);
      return null;
    }
    this._healthAt = Date.now();
    const accessEpoch = this._accessEpoch;
    this._healthPromise = this._hass.callWS({ type: `${VWM_DOMAIN}/health` })
      .then((result) => {
        if (accessEpoch !== this._accessEpoch) return;
        const map = {};
        for (const report of (result && result.robots) || []) {
          if (report && report.vacuum_entity) map[report.vacuum_entity] = report;
        }
        const changed = JSON.stringify(map) !== JSON.stringify(this._health || {});
        this._health = map;
        if (changed) { this._lastHtml = ''; this._render({ preserveDraft: true }); }
      })
      .catch((err) => { console.debug('[ha-vacuum-water-monitor] health report unavailable:', err); })
      .finally(() => {
        this._healthPromise = null;
        if (this._healthAgain) { this._healthAgain = false; this._refreshHealth(true); }
      });
    return this._healthPromise;
  }

  _healthFor(device) {
    return (device && (this._health || {})[device.vacuum_entity]) || null;
  }

  // Short first-run explanation; the setup panel asks the actual questions.
  _tipHtml() {
    const pl = this._lang === 'pl', it = this._lang === 'it';
    const items = pl ? [
      'Roboty s\u0105 wykrywane automatycznie, bez YAML.',
      'Dla ka\u017Cdego robota odpowiedz na pytanie w zak\u0142adce Woda (zwykle: czy zbiornik jest teraz pe\u0142ny?).',
      'Potwierdź pełne dolanie przyciskiem, chyba że pokrywa z wyjętym zbiornikiem, dolanie po alarmie braku wody albo deklaracja pełnego dolewania już je potwierdziły.',
      'Szacunek uczy się na pełnych cyklach zbiornika z obsługiwanymi sygnałami dolania i braku wody; wystarczy zwykłe sprzątanie.',
      'To, co wymaga uwagi, pojawia si\u0119 te\u017C w Ustawienia \u2192 Naprawy.',
    ] : it ? [
      'I robot vengono trovati da soli, senza YAML.',
      'Per ogni robot rispondi alla domanda nella scheda Acqua (di solito: il serbatoio ora è pieno?).',
      "Conferma il riempimento completo con il pulsante, a meno che non l'abbiano già confermato il coperchio con il serbatoio tolto, un rabbocco dopo l'allarme di vuoto o l'abitudine dichiarata di riempire del tutto.",
      'La stima impara dai cicli completi del serbatoio, con segnali supportati di rabbocco e di vuoto; basta la pulizia normale.',
      'Ciò che richiede la tua attenzione compare anche in Impostazioni \u2192 Riparazioni.',
    ] : [
      'Robots are found automatically, with no YAML.',
      'For each robot, answer the question in the Water tab (usually: is the tank full now?).',
      'Unless the lid with a removed tank, a refill after the empty alarm or the full-refill practice already confirmed it, confirm a full refill with the button.',
      'The estimate learns from complete tank cycles with supported refill and empty-tank signals; normal cleaning is enough.',
      'Anything that needs you also appears in Settings \u2192 Repairs.',
    ];
    return `<div class="tip-banner-title">${_vwmIcon('lightbulb-outline')} ${pl ? 'Jak to dzia\u0142a' : it ? 'Come funziona' : 'How it works'}</div><ul>${items.map(item => `<li>${item}</li>`).join('')}</ul>`;
  }

  _sharingIntroText() {
    return this._lang === 'pl' ? {
      question: 'Chcesz dowiedzieć się więcej o opcjonalnym udostępnianiu pomiarów?',
      link: 'Opcjonalne udostępnianie pomiarów',
      title: 'Opcjonalny wkład do wspólnej bazy pomiarów',
      purpose: 'Potwierdzone pomiary mogą pomóc ulepszyć szacunki dla różnych robotów i ustawień. Udostępnianie jest domyślnie wyłączone. Odmowa nie ogranicza monitorowania wody ani lokalnej kalibracji.',
      summary: 'Nic nie wysyłamy automatycznie. Przed ręcznym udostępnieniem zobaczysz dokładny pakiet i udzielisz osobnej zgody na jego publikację.',
      details: 'Jakie dane i na jakich zasadach?',
      retained: 'Pakiet zawiera model, wariant urządzenia i stacji, firmware, integrację, ustawienia oraz wybrany potwierdzony pomiar i jego jakość. Pomijamy identyfikatory domu i urządzeń, nazwy, konta, tokeny, IP, mapy, pomieszczenia, dokładne daty i czasy zdarzeń oraz surowe historie.',
      limits: 'Dane techniczne mogą pośrednio identyfikować urządzenie. Przy ręcznym zgłoszeniu GitHub pokazuje konto autora. Nie obiecujemy pełnej anonimowości.',
      process: 'Nic nie jest wysyłane automatycznie. Najpierw wybierasz pomiar i sprawdzasz dokładny lokalny podgląd JSON. Każdy pakiet wymaga osobnej zgody na publiczne udostępnienie na licencji CC BY 4.0; dopiero potem możesz pobrać plik i samodzielnie go zgłosić. Samo zainteresowanie nie udziela tej zgody.',
      change: 'Wybór możesz zmienić później w Ustawieniach. Zapisujemy go w tej instalacji Home Assistanta, aby nie pytać przy każdym otwarciu. Wycofanie opublikowanego wkładu zgłoś w repozytorium; publiczne kopie mogą pozostać.',
      decline: 'Nie teraz', more: 'Chcę dowiedzieć się więcej',
      declined: 'Zapisany wybór: nie teraz. Udostępnianie pozostaje wyłączone.',
      interested: 'Zapisany wybór: chcę dowiedzieć się więcej. To nie jest zgoda na publikację pakietu.',
      error: 'Nie udało się zapisać wyboru. Spróbuj ponownie; monitorowanie wody nadal działa.',
    } : this._lang === 'it' ? {
      question: 'Vuoi sapere di più sulla condivisione facoltativa delle misure?',
      link: 'Condivisione facoltativa delle misure',
      title: "Contributo facoltativo all'archivio comune delle misure",
      purpose: "Le misure confermate possono migliorare le stime per robot e impostazioni diversi. La condivisione parte DISATTIVATA. Rifiutare non limita il monitoraggio dell'acqua né la calibrazione locale.",
      summary: 'Niente viene inviato da solo. Prima di condividere a mano vedrai il pacchetto esatto e darai un consenso separato alla sua pubblicazione.',
      details: 'Quali dati e a quali condizioni?',
      retained: 'Il pacchetto contiene il modello, la variante del dispositivo e della base, il firmware, l\'integrazione, le impostazioni e la misura confermata scelta con la sua qualità. Omettiamo identificativi della casa e dei dispositivi, nomi, account, token, indirizzi IP, mappe, stanze, date e orari esatti degli eventi e cronologie grezze.',
      limits: "I dati tecnici possono identificare indirettamente un dispositivo. Un invio manuale su GitHub mostra l'account dell'autore. L'anonimato completo non è garantito.",
      process: "Niente viene inviato da solo. Prima scegli una misura e controlli l'anteprima JSON locale esatta. Ogni pacchetto richiede un consenso separato alla condivisione pubblica con licenza CC BY 4.0; solo dopo puoi scaricarlo e inviarlo tu. Volerne sapere di più non equivale a questo consenso.",
      change: 'Puoi cambiare la scelta più tardi nelle Impostazioni. È salvata in questa installazione di Home Assistant, così non la chiediamo a ogni visita. Per ritirare un contributo pubblicato scrivi nel repository; possono restare copie pubbliche.',
      decline: 'Non ora', more: 'Voglio saperne di più',
      declined: 'Scelta salvata: non ora. La condivisione resta DISATTIVATA.',
      interested: 'Scelta salvata: saperne di più. Non è un consenso a pubblicare un pacchetto.',
      error: "Impossibile salvare la scelta. Riprova; il monitoraggio dell'acqua funziona comunque.",
    } : {
      question: 'Would you like to learn about optional measurement sharing?',
      link: 'Optional measurement sharing',
      title: 'Optional contribution to the shared measurement database',
      purpose: 'Confirmed measurements can help improve estimates for different robots and settings. Sharing starts OFF. Declining does not limit water tracking or local calibration.',
      summary: 'Nothing is sent automatically. Before sharing manually, you will see the exact packet and give separate consent to its publication.',
      details: 'Which data and under what terms?',
      retained: 'The packet contains the model, device and dock variant, firmware, integration, settings, and the selected confirmed measurement and its quality. We omit home and device identifiers, names, accounts, tokens, IP addresses, maps, rooms, exact event dates and times, and raw histories.',
      limits: 'Technical metadata can identify a device indirectly. A manual GitHub submission shows the author’s account. Complete anonymity is not guaranteed.',
      process: 'Nothing is sent automatically. First select a measurement and inspect the exact local JSON preview. Each packet requires separate consent to public sharing under CC BY 4.0; only then can you download it and submit it yourself. Learning more does not give that consent.',
      change: 'You can change your choice later in Settings. It is saved in this Home Assistant installation so we do not ask on every visit. Request withdrawal of a published contribution in the repository; public copies may remain.',
      decline: 'Not now', more: 'I’d like to learn more',
      declined: 'Saved choice: not now. Sharing remains OFF.',
      interested: 'Saved choice: learn more. This is not consent to publish a packet.',
      error: 'Could not save your choice. Please try again; water tracking still works.',
    };
  }

  _buildSharingIntro(inSettings = false) {
    if (!this._serverReady) return '';
    const choice = this._serverState?.settings?.sharing_intro_choice;
    if (!inSettings && ['not_now', 'learn_more'].includes(choice)) return '';
    const L = this._sharingIntroText();
    const body = this._buildSharingIntroBody(inSettings, choice, L);
    // 5.16.0: on the main view the question is one collapsed line below the robot.
    return inSettings ? body : `<details id="vwm-sharing-intro" class="vwm-sharing-line"${this._sharingIntroOpen ? ' open' : ''}><summary>${_esc(L.link)}</summary>${body}</details>`;
  }

  _buildSharingIntroBody(inSettings, choice, L) {
    return `<section id="${inSettings ? 'vwm-sharing-information' : 'vwm-sharing-question'}" class="section-block" aria-label="${_esc(L.title)}" tabindex="-1">
      <div class="section-title">${_esc(['not_now', 'learn_more'].includes(choice) ? L.title : L.question)}</div>
      <p>${_esc(L.purpose)}</p><p>${_esc(L.summary)}</p>
      <details id="vwm-sharing-explanation"${inSettings ? ' open' : ''}><summary>${_esc(L.details)}</summary>
        <p>${_esc(L.retained)}</p><p>${_esc(L.limits)}</p><p>${_esc(L.process)}</p><p>${_esc(L.change)}</p>
      </details>
      ${inSettings && ['not_now', 'learn_more'].includes(choice) ? `<p>${_esc(choice === 'not_now' ? L.declined : L.interested)}</p>` : ''}
      <div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:12px">
        <button type="button" class="vwm-setup-btn" data-sharing-choice="not_now"${this._sharingIntroSaving ? ' disabled' : ''}>${_esc(L.decline)}</button>
        <button type="button" class="vwm-setup-btn" data-sharing-choice="learn_more"${this._sharingIntroSaving ? ' disabled' : ''}>${_esc(L.more)}</button>
      </div><p id="vwm-sharing-choice-status" role="status" aria-live="polite"></p>
    </section>`;
  }

  async _chooseSharingIntro(choice) {
    if (!['not_now', 'learn_more'].includes(choice) || this._sharingIntroSaving) return false;
    this._sharingIntroSaving = true;
    const enabled = this.shadowRoot.getElementById('cal-share-enabled');
    if (enabled) enabled.checked = false;
    this._invalidateContribution();
    this.shadowRoot.querySelectorAll('[data-sharing-choice]').forEach(button => { button.disabled = true; });
    const result = await this._saveServerSettings({ sharing_intro_choice: choice });
    this._sharingIntroSaving = false;
    if (!result.ok || result.settings?.sharing_intro_choice !== choice) {
      const status = this.shadowRoot.getElementById('vwm-sharing-choice-status');
      if (status) status.textContent = this._sharingIntroText().error;
      this.shadowRoot.querySelectorAll('[data-sharing-choice]').forEach(button => { button.disabled = false; });
      return false;
    }
    if (choice === 'learn_more') { this._activeTab = 'settings'; (this._settingsOpen = this._settingsOpen || new Set()).add('calibration'); }
    this._lastHtml = '';
    this._render();
    if (choice === 'learn_more') {
      const sharing = this.shadowRoot.getElementById('cal-sharing');
      if (sharing) sharing.open = true;
      this.shadowRoot.getElementById('vwm-sharing-information')?.focus();
    }
    return true;
  }

  _setupText() {
    return VWM_SETUP_TEXT[this._lang] || VWM_SETUP_TEXT.en;
  }

  _buildSetupPanel(device, report) {
    if (!report) return '';
    const L = this._setupText();
    const entity = _esc(device.vacuum_entity || '');
    const checks = Array.isArray(report.checks) ? report.checks : [];
    // The duplicate question has its own banner above the robot tabs.
    const blocking = checks.filter(c => c.severity !== 'info' && c.id !== 'possible_duplicate');
    const infos = checks.filter(c => c.severity === 'info');
    const locale = this._lang === 'pl' ? 'pl-PL' : this._lang === 'it' ? 'it-IT' : 'en-US';
    const capacity = Number(report.capacity_ml) > 0 ? `${Number(report.capacity_ml).toLocaleString(locale)} ml` : L.unknown;
    const facts = [
      report.model ? `${L.model}: ${_esc(report.model)}` : '',
      `${L.tank}: <b>${capacity}</b>${report.capacity_source ? ` (${_esc(L.source[report.capacity_source] || report.capacity_source)})` : ''} <button class="vwm-link" data-setup="edit-capacity" data-vacuum="${entity}">${L.change}</button>`,
      Number.isFinite(Number(report.uncertainty_percent)) && report.uncertainty_percent !== null ? `${L.accuracy}: \u00B1${Number(report.uncertainty_percent)}%` : '',
      Number(report.calibration_samples) > 0 ? L.calibrated(Number(report.calibration_samples)) : (report.can_calibrate ? L.learns : ''),
      L.refill[report.refill_method] || '',
      report.supply && report.supply.cleanings_left != null ? L.supply(Number(report.supply.cleanings_left), report.supply.days_left != null ? Number(report.supply.days_left) : null, value => this._formatUi().number(value, {maximumFractionDigits:1})) : '',
      report.last_tank && typeof report.last_tank.error_percent === 'number' && Number.isFinite(report.last_tank.error_percent)
        ? L.lastTank(Number(report.last_tank.error_percent), report.last_tank.accepted === true ? '' : ((this._lang === 'pl' ? VWM_TANK_REASON_LABEL_PL : this._lang === 'it' ? VWM_TANK_REASON_LABEL_IT : VWM_TANK_REASON_LABEL)[report.last_tank.reason] || (this._lang === 'pl' ? 'nienauczony' : this._lang === 'it' ? 'non appreso' : 'not learned')), value => this._formatUi().number(value, {maximumFractionDigits:1}))
        : '',
      Number(report.calibration_samples) >= 3 && report.typical_error_percent != null ? L.typical(Number(report.typical_error_percent), value => this._formatUi().number(value, {maximumFractionDigits:1})) : '',
    ].filter(Boolean);
    const needsSize = blocking.some(c => c.id === 'unknown_capacity') || (report.tracks_water === false);
    const editing = this._capacityEdit === device.vacuum_entity || needsSize;
    const modelSize = Number(report.model_capacity_ml) > 0 ? Number(report.model_capacity_ml) : null;
    const capacityEditor = editing ? `
      <div class="vwm-setup-row"><label>${L.tankSize} <input id="vwm-capacity-input" type="number" min="100" max="10000" step="50" value="${_esc(report.capacity_ml || modelSize || '')}"> ml</label>
        <button class="vwm-setup-btn" data-setup="save-capacity" data-vacuum="${entity}">${L.save}</button>
        ${report.capacity_source === 'user_option' ? `<button class="vwm-link" data-setup="reset-capacity" data-vacuum="${entity}">${L.useModel}${modelSize ? ` (${modelSize.toLocaleString(locale)} ml)` : ''}</button>` : ''}
      </div>` : '';
    const step = (text, hint, button) => `<div class="vwm-step"><b>${text}</b>${hint ? `<div class="vwm-hint">${hint}</div>` : ''}${button || ''}</div>`;
    const confirmBtn = `<button class="vwm-setup-btn primary" data-setup="confirm-full" data-vacuum="${entity}">${L.yesFull}</button>`;
    const steps = blocking.map((check) => {
      if (check.id === 'awaiting_refill') return step(L.fullQ, check.params && check.params.auto_refill ? L.fullAuto : L.fullManual, confirmBtn);
      if (check.id === 'missing_usage_rate') return step(L.missingRate, L.missingRateHint, '');
      if (check.id === 'accounting_paused') return step(L.pausedQ, L.pausedHint, confirmBtn);
      if (check.id === 'refill_unconfirmed') return step(L.refillQ, L.refillHint, confirmBtn);
      if (check.id === 'refill_entity_missing') return step(L.refillEntityMissing(String(check.params?.entity || '')), '', '');
      if (check.id === 'unknown_capacity') return step(L.needSize, '', '');
      if (check.id === 'mop_signal_unbound') return step(L.mopSignal, '', `<button class="vwm-setup-btn" data-setup="open-signals" data-vacuum="${entity}">${L.openSignals}</button>`);
      return '';
    }).join('');
    // The tank is empty now lives in the water card's action block (5.16.0).
    const hints = infos.map(c => L.info[c.id] ? `<div class="vwm-hint">${L.info[c.id]}</div>` : '').join('');
    const factsHtml = `<div class="vwm-facts">${facts.map(f => `<span>${f}</span>`).join('')}</div>`;
    if (!blocking.length) {
      const untracked = report.tracks_water === false || infos.some(c => c.id === 'not_tracked');
      const summary = untracked ? L.notTracked : `${_vwmIcon('check-circle-outline')} ${L.allGood}`;
      return `<details class="vwm-health"${editing ? ' open' : ''}><summary>${summary}</summary>${factsHtml}${capacityEditor}${hints}</details>`;
    }
    return `<div class="vwm-setup"><div class="vwm-setup-title">${L.setupTitle(_esc(report.name || device.vacuum_entity))}</div>${factsHtml}${capacityEditor}${steps}${hints}</div>`;
  }

  _clearPrivateAccess(refreshPending = true) {
    this._accessEpoch++;
    if (this._serverLoadPromise && refreshPending) this._serverRefreshPending = true;
    if (!refreshPending) this._serverRefreshPending = false;
    this._serverState = {settings:{}, tank_states:{}};
    this._featureAccess = null; this._discoveredVacuums = []; this._balanceLinks = null;
    this._health = {}; this._userDevices = []; this._refillConfig = {}; this._customCalib = null; this._waterHistory = null;
    this._invalidateContribution?.();
    this._localMeasurementGeneration = (this._localMeasurementGeneration || 0) + 1;
    this._localMeasurementStatus = null;
    this._reprofileStatus = null;
  }

  async _refreshFeatureAccess() {
    const accessEpoch = this._accessEpoch;
    try {
      const result = await this._hass.callWS({type:`${VWM_DOMAIN}/get_feature_access`});
      if (accessEpoch !== this._accessEpoch) return;
      this._featureAccess = result;
      this._accessDenied = result?.capabilities?.water?.read !== true;
      if (this._accessDenied) throw Object.assign(new Error('Access denied'), {code:'unauthorized'});
    } catch (err) {
      // An older backend has no policy endpoint; do not invent an access grant
      // after an authorization or connection error on this backend.
      if (err?.code === 'unknown_command' || String(err?.message || '').endsWith('/get_feature_access')) {
        this._featureAccess = null; this._accessDenied = false; return;
      }
      throw err;
    }
  }

  _featureAllowed(feature, operation, device = null) {
    if (!this._featureAccess) return !this._accessDenied;
    const entity = device?.vacuum_entity;
    const resource = entity && this._featureAccess.resources?.[entity];
    return entity ? resource?.[feature]?.[operation] === true
                  : this._featureAccess.capabilities?.[feature]?.[operation] === true;
  }

  _applyServerSettings() {
    const settings = (this._serverState && this._serverState.settings) || {};
    this._maintenanceItems = Array.isArray(settings.maintenance_items) ? [...settings.maintenance_items] : [];
    this._userDevices = Array.isArray(settings.user_devices) ? [...settings.user_devices] : [];
    this._refillConfig = settings.refill_config && typeof settings.refill_config === 'object' ? { ...settings.refill_config } : {};
    const custom = settings.custom_calibration || {};
    const activeDevice = this._selectedDevice();
    this._customCalib = this._customCalibrationFor(activeDevice, custom);
    if (settings.warning_threshold != null && !this._authoredConfigKeys?.has('warning_threshold')) this._config.warning_threshold = settings.warning_threshold;
    if (settings.critical_threshold != null && !this._authoredConfigKeys?.has('critical_threshold')) this._config.critical_threshold = settings.critical_threshold;
  }

  async _saveServerSettings(patch, {partial = false, expected = null} = {}) {
    if (!this._hass) return { ok: false, error: new Error('Home Assistant is unavailable') };
    try {
      const accessEpoch = this._accessEpoch;
      const result = await this._hass.callWS({ type: `${VWM_DOMAIN}/set_settings`, patch, ...(partial ? {partial:true} : {}), ...(expected ? {expected} : {}) });
      if (accessEpoch !== this._accessEpoch) return {ok:false, error:new Error('Access changed')};
      if (result && result.settings) {
        this._serverState.settings = result.settings;
        this._applyServerSettings();
      }
      if (result?.bindings_refreshed === false) { this._bindingRefreshState = 'failed'; this._lastHtml = ''; this._render({preserveDraft:true}); }
      if (Object.hasOwn(patch, 'robot_links') && result?.bindings_refreshed !== false) await this._ensureServerState(true);
      return { ok: true, settings: (result && result.settings) || this._serverState.settings };
    } catch (err) {
      console.error('[ha-vacuum-water-monitor] settings save failed:', err);
      return { ok: false, error: err };
    }
  }

  _sanitize(s) { try { return decodeURIComponent(escape(s)); } catch(e) { return s; } }

  _deviceIcon(value) {
    const icon = this._sanitize(value || '');
    return /^[\u{1F9A4}\u{1F986}]$/u.test(icon) ? '' : icon;
  }

  // Adds catalog entries as the integration sends them (also used by tests).
  static loadCatalog(result) { vwmMergeCatalog(result); }

  _configuredDevicesFromConfig() {
    if (!this._config) return [];
    if (this._config.devices && Array.isArray(this._config.devices)) {
      return this._config.devices.filter(d => !this._isAmbiguousConfiguredVacuum(d)).map(d => this._withAuthoredProvenance(
        d,
        d?.config_provenance?.authored_fields || Object.keys(d || {}).filter(key => key !== 'config_provenance')
      ));
    }
    const single = {};
    const keys = [
      'device_name','water_volume_sensor','water_volume_reservoir','water_anchor_reservoir','refill_on_clear','water_sensor','water_used_sensor','water_used_input','water_total_ml',
      'vacuum_entity','dock_error_sensor','filter_sensor','last_session_sensor',
      'last_reset_entity','main_brush_sensor','side_brush_sensor','filter_time_sensor',
      'sensor_dirty_sensor','dock_brush_sensor','dock_strainer_sensor',
      'dock_clean_water_sensor','dock_dirty_water_sensor','water_shortage_sensor','water_error_sensor',
      'mop_attached_sensor','water_box_attached_sensor','mop_drying_sensor','area_sensor','mopped_distance_sensor','duration_sensor','area_unit_entity','cleaning_active_sensor',
      'last_clean_start','last_clean_end','charge_sensor','status_sensor',
      'reset_door_sensor','mop_mode_entity','mop_intensity_entity','cleaning_mode_entity','usage_ml_per_m2','usage_ml_per_m','usage_ml_per_active_minute','rate_signal','calibration_scope','dock_variant',
      'water_per_m2','intensity_factor','wash_volume_ml','mop_wash_ml','icon',
      'brand_profile','tracked_capacity_ml','tank_ml','tracked_reservoir','signals',
      'accounting_evidence','evidence','uncertainty_percent','profile_locked','profile_override','locked_profile',
      'area_anomaly_ceiling_m2',
    ];
    const authored = this._authoredConfigKeys || new Set();
    keys.forEach(k => { if (authored.has(k)) single[k] = this._config[k]; });
    if (!Object.keys(single).length || !single.vacuum_entity || this._isAmbiguousConfiguredVacuum(single)) return [];
    return [this._withAuthoredProvenance(single, [...authored].filter(key => key in single))];
  }

  _filterExistingVacuums(devices) {
    if (!this._hass) return devices;
    return devices.filter(d => !d.vacuum_entity || !!this._hass.states[d.vacuum_entity]);
  }

  // One-time YAML import (5.16.0): a robot whose settings the integration does
  // not have yet takes this card's YAML once. Saved settings are never
  // overwritten, so cards with different YAML cannot change each other.
  _yamlImportCandidates() {
    if (this.preview) return [];
    const saved = [...(this._serverState?.settings?.configured_devices || []), ...(this._serverState?.settings?.user_devices || [])];
    const identity = new Set(['vacuum_entity', 'config_provenance', 'device_name', 'name', 'icon']);
    this._yamlImportTried = this._yamlImportTried || new Set();
    return this._filterExistingVacuums(this._configuredDevicesFromConfig())
      .filter(device => device?.vacuum_entity && !this._yamlImportTried.has(device.vacuum_entity))
      .filter(device => this._featureAllowed('settings', 'execute', device))
      .filter(device => {
        const entry = saved.find(item => item?.vacuum_entity === device.vacuum_entity);
        if (!entry) return true;
        if (entry.config_provenance?.yaml_imported) return false;
        return !Object.entries(entry).some(([key, value]) => !identity.has(key) && value !== null && value !== undefined && value !== '');
      })
      .filter(device => Object.keys(device).some(key => !identity.has(key)));
  }

  async _importYamlOnce() {
    const devices = this._yamlImportCandidates();
    if (!devices.length) return;
    devices.forEach(device => this._yamlImportTried.add(device.vacuum_entity));
    try {
      const saved = await this._hass.callWS({ type: `${VWM_DOMAIN}/set_settings`, patch: { configured_devices: devices }, partial: true, import_missing: true });
      if (saved?.settings) {
        this._serverState.settings = saved.settings;
        this._applyServerSettings();
      }
    } catch (err) {
      console.warn('[ha-vacuum-water-monitor] one-time YAML import skipped:', err?.message || err);
    }
  }

  static getStubConfig() {
    // Keep the stub minimal: a brand_profile here used to leak the profile's
    // default vacuum_entity into saved settings, creating a ghost device for
    // every user who added the card from the UI picker (issue #1, v5.1.7).
    return {
      variant: 'compact',
    };
  }

  // ── PERSISTENCE ──────────────────────────────────────────────────────────

  _loadMaintenanceItems() {
    this._applyServerSettings();
  }

  async _saveMaintenanceItems(next) {
    const expected = {maintenance_items: this._serverState.settings.maintenance_items || []};
    const result = await this._saveServerSettings({maintenance_items: next}, {expected});
    if (!result.ok) {
      this._toast(this._lang === 'pl' ? 'Nie zapisano. Odśwież kartę i spróbuj ponownie.' : this._lang === 'it' ? 'Non salvato. Aggiorna la scheda e riprova.' : 'Not saved. Refresh the card and retry.', true);
      await this._ensureServerState(true);
    }
    this._render({preserveDraft:true});
  }

  _loadUserDevices() {
    this._applyServerSettings();
  }

  _saveUserDevices(device) {
    return this._saveServerSettings({ user_devices: [device] }, {partial:true});
  }

  async _addUserDevice(entityId) {
    if (!entityId || !entityId.startsWith('vacuum.')) return false;
    if (this._userDevices.find(d => d.vacuum_entity === entityId)) return false;
    const state = this._hass && this._hass.states[entityId];
    const name = (state && state.attributes && state.attributes.friendly_name) || entityId;
    const descriptor = this._backendDescriptor({ vacuum_entity: entityId });
    const added = this._withAuthoredProvenance({
      vacuum_entity: entityId,
      name: descriptor?.name || name,
      icon: '\uD83E\uDD16',
    }, ['vacuum_entity']);
    const result = await this._saveUserDevices(added);
    if (!result.ok) { this._toast(this._lang === 'pl' ? 'Nie zapisano urządzenia.' : this._lang === 'it' ? 'Il dispositivo non è stato salvato.' : 'Device was not saved.', true); return false; }
    return true;
  }

  async _removeUserDevice(entityId) {
    if (!this._hass) return;
    const prev = this._userDevices;
    this._userDevices = this._userDevices.filter(d => d.vacuum_entity !== entityId);
    try {
      const result = await this._hass.callWS({ type: `${VWM_DOMAIN}/remove_user_device`, vacuum_entity: entityId });
      if (result && result.settings) {
        this._serverState.settings = result.settings;
        this._applyServerSettings();
      }
      this._toast(this._waterText('Device removed'));
      this._render();
    } catch (err) {
      this._userDevices = prev;
      console.error('[ha-vacuum-water-monitor] remove device failed:', err);
      this._toast(this._waterText('Could not remove device. Please try again.'), true);
      this._render();
    }
  }

  _toast(message, isError) {
    try {
      this.dispatchEvent(new CustomEvent('hass-notification', {
        detail: { message },
        bubbles: true,
        composed: true,
      }));
    } catch (e) {}
  }

  async _upsertUserDevicePatch(device, patch) {
    const entityId = device && device.vacuum_entity;
    if (!entityId) return;
    // A stale card must send only the fields this action actually edits.
    // Store merges provenance and other fields with the latest device.
    const changed = this._withAuthoredProvenance(
      {vacuum_entity: entityId, ...patch}, ['vacuum_entity', ...Object.keys(patch || {})]);
    const result = await this._saveUserDevices(changed);
    if (!result.ok) throw result.error;
  }

  // ── SERVER WATER STATE (replaces helper automations + browser app state) ───
  // The integration ticks the water state every 60s and stores it via HA Store.

  _loadWaterState(device) {
    const vid = (device && device.vacuum_entity) || 'unknown';
    const state = (this._serverState.tank_states || {})[vid];
    return { ...this._defaultWaterState(), ...(state && typeof state === 'object' && !Array.isArray(state) ? state : {}) };
  }

  _saveWaterState(device, state) {
    const vid = (device && device.vacuum_entity) || 'unknown';
    this._serverState.tank_states = { ...(this._serverState.tank_states || {}), [vid]: state };
  }

  _defaultWaterState() {
    return {
      used_ml: 0,
      initialized: false,
      last_reset_iso: null,
      last_status: null,
      last_area: null,
      last_duration_seconds: null,
      last_dock_err: null,
      last_door: null,
      last_reset_ts: 0,
      last_tick_ts: 0,
      water_empty_active: false,
      water_anchor_source: null,
      water_anchor_kind: null,
      water_anchor_confidence: null,
      water_anchor_candidate_source: null,
      water_anchor_candidate_since_ts: 0,
      calibration_factor: 1,
      calibration_samples: 0,
    };
  }

  // Returns true if HA already has helper entities for this device.
  // Mirror of the Python `_has_user_priv_helpers` in tick.py — if the device
  // config points at an existing input_number/template sensor for water tracking,
  // the user already has DIY automation/template accounting and we must defer.
  // Both card and tick must agree on this so the integration never overwrites
  // a user's pre-existing helper from JS, and never displays double-counted state.
  _hasPrivHelpers(device) {
    if (!this._hass || !device) return false;
    const inp = device.water_used_input && this._hass.states[device.water_used_input];
    return !!inp;
  }

  // Core state machine moved to Python tick.py in v5.
  _tickWaterState(device) {
    // Server-side tick owns accounting in v5.
  }

  // Manual reset (called from refill button when helper entities are absent)
  _resetWaterState(device) {
    if (!this._hass || !device?.vacuum_entity) return Promise.reject(new Error('Missing vacuum entity'));
    const before = this._loadWaterState(device), epoch = this._accessEpoch;
    return this._hass.callWS({ type: `${VWM_DOMAIN}/reset_tank`, vacuum_entity: device.vacuum_entity })
      .then((result) => {
        if (result && result.state) this._saveWaterState(
          { ...device, vacuum_entity: result.vacuum_entity || device.vacuum_entity }, result.state);
        const wasUnconfirmed = before.refill_full_unconfirmed === true ||
          (['lid', 'dock_cleared', 'tank_reinserted'].includes(before.last_reset_source) && before.cycle_full_confirmed !== true);
        if (wasUnconfirmed && result?.state?.cycle_full_confirmed === true && Number(result.state.used_ml) > 0 &&
            epoch === this._accessEpoch && this.isConnected && this._selectedDevice()?.vacuum_entity === device.vacuum_entity) {
          this._toast(this._waterText('Previous refill confirmed; recorded consumption retained.'));
        }
        this._lastHtml = '';
        this._render();
        return result;
      })
      .catch((err) => {
        console.error('[ha-vacuum-water-monitor] reset failed:', err);
        throw err;
      });
  }

  // Returns effective used_ml from integration state.
  _getEffectiveUsedMl(device) {
    const state = this._loadWaterState(device);
    return state.used_ml || 0;
  }

  _getEffectiveLastReset(device) {
    const state = this._loadWaterState(device);
    if (state.last_reset_iso) return state.last_reset_iso;
    const raw = Number(state.last_reset_ts);
    if (!Number.isFinite(raw) || raw <= 0) return null;
    return raw > 10000000000 ? raw : raw * 1000;
  }

  // Auto-add discovered vacuums that aren't yet in user devices (fresh HACS install UX)
  _autoAddDiscoveredVacuums() {
    return false;
  }

  _loadRefillConfig() {
    this._applyServerSettings();
  }

  _saveRefillConfig(shortId, changes) {
    return this._saveServerSettings({ refill_config: {[shortId]: changes} }, {partial:true});
  }

  // Get all input_button entities from HA
  _getInputButtons() {
    if (!this._hass) return [];
    return Object.values(this._hass.states)
      .filter(s => s.entity_id.startsWith('input_button.') || s.entity_id.startsWith('button.'))
      .map(s => ({ id: s.entity_id, name: (s.attributes && s.attributes.friendly_name) || s.entity_id }));
  }

  // Get all binary_sensor door/window/opening entities
  _getDoorSensors() {
    if (!this._hass) return [];
    return Object.values(this._hass.states)
      .filter(s => s.entity_id.startsWith('binary_sensor.') &&
        s.attributes && ['door', 'window', 'opening', 'garage_door'].includes(s.attributes.device_class))
      .map(s => ({ id: s.entity_id, name: (s.attributes && s.attributes.friendly_name) || s.entity_id, state: s.state }));
  }

  // Create input_button helper via HA API
  async _createRefillButton(device) {
    const shortId = (device.vacuum_entity || 'robot').replace('vacuum.', '');
    try {
      await this._hass.callWS({
        type: 'input_button/create',
        name: `Refill ${shortId}`,
        icon: 'mdi:water-sync',
      });
      return `input_button.refill_${shortId}`;
    } catch (e) {
      console.error('[VWM] Create input_button failed:', e);
      return null;
    }
  }


  // ── HELPERS ───────────────────────────────────────────────────────────────

  _getStateValue(entityId) {
    if (!this._hass || !entityId) return null;
    const state = this._hass.states?.[entityId];
    return state ? state.state : null;
  }

  _getAttr(entityId, attr) {
    if (!this._hass || !entityId) return null;
    const state = this._hass.states?.[entityId];
    return state && state.attributes ? state.attributes[attr] : null;
  }

  _normaliseModelKey(value) {
    return String(value || '').toLowerCase().replace(/\+/g, ' plus ').replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
  }

  // The integration recognises models (profiles.resolve_profile) and sends
  // profile_key. The card only follows an explicit choice: a model lock or a
  // brand_profile, by the name the integration resolved for it.
  _catalogKey(value) {
    if (value == null || value === '') return null;
    const raw = String(value);
    const key = VWM_PROFILE_ALIASES[raw] || VWM_PROFILE_ALIASES[this._normaliseModelKey(raw)] || raw;
    return CALIBRATION_DATA[key] && key !== 'generic' ? key : null;
  }

  _resolveProfileKey(device) {
    if (!device) return null;
    const authored = this._explicitDeviceKeys(device);
    if (device.profile_locked && authored.has('profile_locked')) {
      const locked = this._catalogKey(device.profile_override || device.locked_profile || device.brand_profile);
      if (locked) return locked;
    }
    if (device.profile_key) return String(device.profile_key);
    return this._catalogKey(device.brand_profile);
  }

  // Names of the models this card needs before its first render.
  _catalogNames() {
    const names = new Set();
    for (const vacuum of this._discoveredVacuums || []) if (vacuum?.profile_key) names.add(String(vacuum.profile_key));
    const devices = Array.isArray(this._config?.devices) ? this._config.devices : [this._config || {}];
    for (const device of devices) {
      for (const key of ['profile_override', 'locked_profile', 'brand_profile', 'profile_key']) {
        if (device && typeof device[key] === 'string' && device[key]) names.add(device[key]);
      }
    }
    return [...names].filter(name => !VWM_CATALOG.asked.has(name)).slice(0, 50);
  }

  async _loadCatalog(full = false) {
    if (!this._hass?.callWS || (full && VWM_CATALOG.complete)) return;
    const names = full ? null : this._catalogNames();
    if (!full && !names.length) return;
    if (names) names.forEach(name => VWM_CATALOG.asked.add(name));
    try {
      const result = await this._hass.callWS(names ? { type: `${VWM_DOMAIN}/profile_catalog`, keys: names } : { type: `${VWM_DOMAIN}/profile_catalog` });
      vwmMergeCatalog(result);
    } catch (err) {
      if (names) names.forEach(name => VWM_CATALOG.asked.delete(name));
      console.debug('[ha-vacuum-water-monitor] model catalog unavailable:', err);
    }
  }

  // The model database lists every model; it loads the first time it opens.
  // After a failed request it waits a minute before asking again.
  _ensureFullCatalog() {
    if (VWM_CATALOG.complete || VWM_CATALOG.loading || !this._hass?.callWS) return;
    if (Date.now() - (VWM_CATALOG.failedAt || 0) < 60000) return;
    VWM_CATALOG.loading = this._loadCatalog(true).finally(() => {
      VWM_CATALOG.loading = null;
      if (!VWM_CATALOG.complete) { VWM_CATALOG.failedAt = Date.now(); return; }
      if (!this.isConnected) return;
      this._lastHtml = '';
      this._render({ preserveDraft: true });
    });
  }

  _backendDescriptor(device) {
    const entity = String(device?.vacuum_entity || '').trim();
    if (!entity) return null;
    return (this._discoveredVacuums || []).find(item => item?.entity_id === entity) || null;
  }

  _explicitDeviceKeys(device) {
    return new Set(Array.isArray(device?.__vwmExplicitKeys) ? device.__vwmExplicitKeys : []);
  }

  _generatedDeviceKeys(device) {
    return new Set(Array.isArray(device?.__vwmGeneratedKeys) ? device.__vwmGeneratedKeys : []);
  }

  _withAuthoredProvenance(device, keys) {
    const source = device && typeof device === 'object' ? { ...device } : {};
    delete source.__vwmExplicitKeys;
    delete source.__vwmGeneratedKeys;
    return {
      ...source,
      config_provenance: { authored_fields: [...new Set((keys || []).map(String))] },
    };
  }

  _legacyFieldProvenance(device) {
    const source = device && typeof device === 'object' ? device : {};
    const provenance = source.config_provenance;
    if (provenance && Array.isArray(provenance.authored_fields)) {
      const explicit = new Set(provenance.authored_fields.map(String));
      return { explicit, generated: new Set(Object.keys(source).filter(key => key !== 'config_provenance' && !explicit.has(key))) };
    }
    const profile = BRAND_PROFILES[source.brand_profile];
    if (!profile) {
      return { explicit: new Set(Object.keys(source).filter(key => !['config_provenance', '__vwmExplicitKeys', '__vwmGeneratedKeys'].includes(key))), generated: new Set() };
    }
    const calibration = CALIBRATION_DATA[this._catalogKey(source.brand_profile)] || {};
    const migrationDefaults = {
      ...profile,
      tracked_capacity_ml: calibration.tank_ml,
      tank_ml: calibration.tank_ml,
      usage_ml_per_m2: calibration.mop_modes,
      water_per_m2: calibration.water_per_m2,
      intensity_factor: calibration.intensity_factors,
      wash_volume_ml: calibration.mop_wash_ml,
      mop_wash_ml: calibration.mop_wash_ml,
    };
    const explicit = new Set();
    const generated = new Set();
    for (const [key, value] of Object.entries(source)) {
      if (['config_provenance', '__vwmExplicitKeys', '__vwmGeneratedKeys'].includes(key)) continue;
      if (key === 'signals' || key === 'profile_locked') explicit.add(key);
      else if (key === 'brand_profile') (source.profile_locked ? explicit : generated).add(key);
      else if (Object.prototype.hasOwnProperty.call(migrationDefaults, key) && JSON.stringify(value) === JSON.stringify(migrationDefaults[key])) generated.add(key);
      else explicit.add(key);
    }
    return { explicit, generated };
  }

  _withExplicitKeys(device, keys = null) {
    const source = { ...(device || {}) };
    const inferred = this._legacyFieldProvenance(source);
    const explicit = keys === null ? inferred.explicit : new Set(keys);
    const generated = keys === null
      ? inferred.generated
      : new Set(Object.keys(source).filter(key => !explicit.has(key) && !['config_provenance', '__vwmExplicitKeys', '__vwmGeneratedKeys'].includes(key)));
    return { ...source, __vwmExplicitKeys: [...explicit], __vwmGeneratedKeys: [...generated] };
  }

  _decorateLegacyProfile(device) {
    const source = device && typeof device === 'object' ? device : {};
    const provenance = this._legacyFieldProvenance(source);
    const profile = BRAND_PROFILES[source.brand_profile];
    const decorated = profile ? { ...profile, ...source } : { ...source };
    return {
      ...decorated,
      __vwmExplicitKeys: [...provenance.explicit],
      __vwmGeneratedKeys: [...new Set([
        ...provenance.generated,
        ...Object.keys(profile || {}).filter(key => !provenance.explicit.has(key)),
      ])],
    };
  }

  _withBackendDescriptor(device) {
    const explicit = this._explicitDeviceKeys(device);
    const selected = device?.profile_locked && explicit.has('profile_locked')
      ? CALIBRATION_DATA[this._resolveProfileKey(device)]?.profile_descriptor : null;
    const applySelectedProfile = target => {
      for (const [key, value] of Object.entries(selected)) {
        if (!explicit.has(key)) target[key] = value;
      }
      return target;
    };
    const descriptor = this._backendDescriptor(device);
    if (!descriptor) return selected ? applySelectedProfile({ ...device }) : device || {};
    const generated = this._generatedDeviceKeys(device);
    const signals = descriptor.signals && typeof descriptor.signals === 'object' ? descriptor.signals : {};
    const merged = { ...(device || {}), vacuum_entity: descriptor.entity_id || device?.vacuum_entity };
    const bindingFields = new Set([
      'water_volume_sensor','water_volume_reservoir','water_anchor_reservoir','refill_on_clear','water_total_ml','tracked_capacity_ml','tank_ml','tracked_reservoir','low_water_anchor_remaining_percent','signals',
      'status_sensor','cleaning_active_sensor','area_sensor','duration_sensor',
      'mop_attached_attribute','mop_attachment_is_evidence','status_attribute','area_unit_entity','area_attribute','area_attribute_unit','duration_attribute','duration_attribute_unit','mop_intensity_attribute','water_box_attached_attribute','tank_semantics_confirmed','mop_evidence_required','signal_contract_version',
      'mop_mode_entity','mop_intensity_entity','cleaning_mode_entity','mop_attached_sensor','water_box_attached_sensor','water_box_detached_sensor',
      'usage_ml_per_m2','usage_ml_per_m','usage_ml_per_active_minute','rate_signal','calibration_scope','dock_variant','water_per_m2','intensity_factor','wash_volume_ml','mop_wash_ml',
      'accounting_evidence','time_accounting_evidence','estimated_m2_per_active_minute','evidence','profile_locked','profile_override','locked_profile','brand_profile',
      'dock_error_sensor','water_sensor','water_used_sensor','water_used_input',
      'dock_clean_water_sensor','dock_dirty_water_sensor','water_shortage_sensor','water_error_sensor','dock_status_sensor','tank_level_sensor','dock_tank_level_sensor','reset_door_sensor',
      'filter_sensor','last_session_sensor','last_reset_entity','main_brush_sensor','side_brush_sensor',
      'filter_time_sensor','sensor_dirty_sensor','dock_brush_sensor','dock_strainer_sensor',
      'mop_drying_sensor','last_clean_start','last_clean_end','charge_sensor','uncertainty_percent',
    ]);
    for (const key of generated) if (bindingFields.has(key)) delete merged[key];
    if (selected) applySelectedProfile(merged);
    // Match backend merge semantics: an authored `signals: {}` is an opt-out,
    // and every authored YAML field wins over discovery. Unmarked legacy card
    // profile defaults are not authored configuration and can be superseded.
    if (!explicit.has('signals')) {
      const effectiveSignals = { ...signals };
      for (const role of [
        'status_sensor','cleaning_active_sensor','area_sensor','duration_sensor','area_unit_entity',
        'mop_mode_entity','mop_intensity_entity','cleaning_mode_entity',
        'mop_attached_sensor','water_box_attached_sensor','water_box_detached_sensor','water_shortage_sensor',
        'dock_clean_water_sensor','dock_dirty_water_sensor','dock_error_sensor','dock_status_sensor','water_error_sensor','tank_level_sensor','dock_tank_level_sensor',
      ]) {
        const entity = signals[role];
        if (explicit.has(role)) {
          if (merged[role]) effectiveSignals[role] = merged[role];
          else delete effectiveSignals[role];
        }
        else if (entity) merged[role] = entity;
      }
      merged.signals = effectiveSignals;
    }
    const locked = Boolean(merged.profile_locked) && explicit.has('profile_locked');
    const profileFields = new Set(['profile_key','profile_source','profile_confidence','capability','evidence','tracked_reservoir','tracked_capacity_ml','reservoirs_ml','usage_ml_per_m2','usage_ml_per_m','usage_ml_per_active_minute','rate_signal','calibration_scope','dock_variant','wash_volume_ml','accounting_evidence','time_accounting_evidence','estimated_m2_per_active_minute','uncertainty_percent','low_water_anchor_remaining_percent',
      'estimate_basis','estimate_sources','mop_system','intensity_factor','sources','provenance','water_anchor_reservoir','water_anchor_reservoir_inferred','refill_on_clear','refill_on_clear_inferred']);
    for (const [key, value] of Object.entries(descriptor)) {
      if (key === 'entity_id' || key === 'vacuum_entity' || key === 'signals' || key === 'name') continue;
      if (locked && profileFields.has(key)) continue;
      if (value != null && !explicit.has(key)) merged[key] = value;
    }
    if (descriptor.name && (!merged.name || merged.name === merged.vacuum_entity)) merged.name = descriptor.name;
    // A hand-picked assignment from the Settings tab is the most recent human
    // decision about this device, so it wins over discovery here exactly as it
    // does in the backend tick — otherwise the card would render one binding
    // while the water counter used another.
    const signalOverrides = this._signalOverridesFor(merged.vacuum_entity);
    const overriddenRoles = Object.keys(signalOverrides).filter(role => this._overridableSignalRoles().has(role));
    if (overriddenRoles.length) {
      const overriddenSignals = { ...(merged.signals && typeof merged.signals === 'object' ? merged.signals : {}) };
      for (const role of overriddenRoles) {
        const entityId = signalOverrides[role];
        if (typeof entityId !== 'string' || !entityId.trim()) continue;
        merged[role] = entityId.trim();
        overriddenSignals[role] = entityId.trim();
      }
      merged.signals = overriddenSignals;
    }
    return merged;
  }

  // Navigation selects a device for this view without authoring or persisting
  // a Lovelace configuration or changing another card's settings.
  selectVacuumForView(entity) {
    this._viewVacuum = typeof entity === 'string' && entity.startsWith('vacuum.') ? entity : null;
    this._lastHtml = '';
    if (this._hass) this._render({preserveDraft:true});
  }

  _selectedDevice(devices = this._getDevices()) {
    if (this._viewVacuum) {
      let index=devices.findIndex(device=>device.vacuum_entity===this._viewVacuum);
      const links=this._robotLinks(), sort=x=>JSON.stringify(Object.entries(x||{}).sort(([a],[b])=>a.localeCompare(b)));
      const descriptor=this._backendDescriptor({vacuum_entity:this._viewVacuum});
      if(index<0 && this._balanceLinks && sort(this._balanceLinks)===sort(links) && this._featureAllowed('water','read',{vacuum_entity:this._viewVacuum}) && descriptor?.balance_owner)
        index=devices.findIndex(device=>device.vacuum_entity===descriptor.balance_owner);
      if (index<0) return null;
      this._activeDeviceIdx=index;
      this._viewVacuum=null;
    }
    return devices[this._activeDeviceIdx] || devices[0] || null;
  }

  _customCalibrationKey(device) {
    const entity = String(device?.vacuum_entity || '').trim().toLowerCase();
    return entity ? `entity:${entity}` : null;
  }

  _customCalibrationFor(device, customMap = null) {
    const custom = customMap || this._serverState?.settings?.custom_calibration || {};
    if (!custom || typeof custom !== 'object') return null;
    const entity = String(device?.vacuum_entity || '').trim().toLowerCase();
    const profile = device?.brand_profile;
    const resolved = this._resolveProfileKey(device);
    const keys = [
      entity ? `entity:${entity}` : '',
      profile || '',
      resolved || '',
      'default',
    ];
    for (const key of [...new Set(keys.filter(Boolean))]) {
      if (custom[key] && typeof custom[key] === 'object') return custom[key];
    }
    return null;
  }

  _normaliseCalibrationLayer(layer) {
    const source = layer && typeof layer === 'object' ? layer : {};
    const normalized = { ...source };
    const usage = {};
    for (const key of ['water_per_m2', 'usage_ml_per_m2']) {
      if (source[key] && typeof source[key] === 'object') Object.assign(usage, source[key]);
    }
    if (Object.keys(usage).length) normalized.usage_ml_per_m2 = usage;
    delete normalized.water_per_m2;
    for (const [canonical, legacy] of [['wash_volume_ml', 'mop_wash_ml'], ['tracked_capacity_ml', 'tank_ml']]) {
      const canonicalValue = Number(source[canonical]);
      const legacyValue = Number(source[legacy]);
      if (Number.isFinite(canonicalValue) && canonicalValue > 0) normalized[canonical] = canonicalValue;
      else if (Number.isFinite(legacyValue) && legacyValue > 0) normalized[canonical] = legacyValue;
      else delete normalized[canonical];
      delete normalized[legacy];
    }
    return normalized;
  }

  _effectiveCustomCalibration(device, customMap = null) {
    const custom = customMap || this._serverState?.settings?.custom_calibration || {};
    if (!custom || typeof custom !== 'object') return {};
    const entity = String(device?.vacuum_entity || '').trim().toLowerCase();
    const profile = device?.profile_key || this._resolveProfileKey(device);
    const keys = ['default', profile, entity ? `entity:${entity}` : ''].filter(Boolean);
    const merged = {};
    for (const key of keys) {
      const layer = custom[key];
      if (!layer || typeof layer !== 'object') continue;
      for (const [name, value] of Object.entries(this._normaliseCalibrationLayer(layer))) {
        merged[name] = value && typeof value === 'object' && !Array.isArray(value) && merged[name] && typeof merged[name] === 'object'
          ? { ...merged[name], ...value }
          : value;
      }
    }
    return merged;
  }

  _getDevices() {
    const links = this._robotLinks();
    const sortedLinks = value => JSON.stringify(Object.entries(value || {}).sort(([a], [b]) => a.localeCompare(b)));
    const mappingCurrent = this._balanceLinks && sortedLinks(this._balanceLinks) === sortedLinks(links);
    const devices = this._getDeviceCandidates().filter(device =>
      !this._accessDenied && (!this._featureAccess || (this._featureAllowed('water', 'visible', device) && this._featureAllowed('water', 'read', device)))).map(device => {
      const owner = mappingCurrent && this._backendDescriptor(device)?.balance_owner;
      if (!owner || owner === device.vacuum_entity || !this._discoveredVacuums.some(v => v.entity_id === owner)) return device;
      return this._withBackendDescriptor({ ...device, vacuum_entity: owner });
    });
    const groups = new Map();
    const stored = this._serverState?.tank_states || {};
    const groupOf = (d) => links[d.vacuum_entity] === 'distinct'
      ? `distinct:${d.vacuum_entity}`
      : (this._backendDescriptor(d)?.identity_group || d.vacuum_entity);
    const byEntity = new Map(devices.map(d => [d.vacuum_entity, d]));
    for (const device of devices) {
      const linked = links[device.vacuum_entity];
      const key = (linked && linked !== 'distinct' && byEntity.has(linked))
        ? groupOf(byEntity.get(linked))
        : groupOf(device);
      const current = groups.get(key);
      const rank = d => [(links[d.vacuum_entity] && links[d.vacuum_entity] !== 'distinct') ? 1 : 0,
        Object.hasOwn(stored, d.vacuum_entity) ? 0 : 1,
        ['matter', 'generic'].includes(this._backendDescriptor(d)?.integration_adapter) ? 1 : 0,
        d.vacuum_entity || ''].join('|');
      if (!current || rank(device) < rank(current)) groups.set(key, device);
    }
    return [...groups.values()];
  }

  _robotLinks() {
    const links = this._serverState?.settings?.robot_links;
    return links && typeof links === 'object' && !Array.isArray(links) ? links : {};
  }

  // A Matter-bridged robot of the same maker as one native robot is suggested
  // as a duplicate; the user decides, and can undo it here.
  _duplicateNoticeHtml() {
    const pl = this._lang === 'pl', it = this._lang === 'it';
    const links = this._robotLinks();
    const vacuums = this._discoveredVacuums || [];
    const nameOf = (id) => {
      const v = vacuums.find(x => x.entity_id === id);
      return _esc((v && v.name) || (this._hass?.states?.[id]?.attributes?.friendly_name) || id);
    };
    const parts = [];
    const configured = Array.isArray(this._config?.devices) ? this._config.devices : [this._config];
    for (const device of configured.filter(d => this._isAmbiguousConfiguredVacuum(d))) {
      const id = _esc(device.vacuum_entity);
      parts.push(`<div class="alert-banner alert-warn">${pl
        ? `Karta wstrzymana: identyfikator „${id}” należy teraz do innego robota. Zmień identyfikator w konfiguracji albo utwórz kartę z automatycznym wyborem.`
        : it ? `Scheda in pausa: «${id}» ora indica un altro robot. Aggiorna l'ID configurato o crea una scheda con la scelta automatica.` : `Card paused: "${id}" now identifies another robot. Update the configured ID or create a card with automatic selection.`}</div>`);
    }
    for (const conflict of this._serverState?.registry_identity_conflicts || []) {
      const id = _esc(conflict.entity_id || '');
      parts.push(`<div class="alert-banner alert-warn">${pl
        ? `Historia „${id}” została wstrzymana: nie można potwierdzić tożsamości robota.`
        : it ? `La cronologia di «${id}» è sospesa perché non è possibile confermare l'identità del robot.` : `History for "${id}" is held because the robot identity cannot be confirmed.`}</div>`);
    }
    for (const v of vacuums) {
      const target = v.possible_duplicate_of;
      const tapo = vacuums.find(x => x.entity_id === target)?.integration_adapter === 'tapo_rv30';
      if (target && !links[v.entity_id]) {
        parts.push(`<div class="alert-banner alert-warn dup-banner">${tapo ? (pl
          ? `Czy to ten sam robot? Połącz „${nameOf(v.entity_id)}” (Matter) z „${nameOf(target)}”. Karta wykorzysta dane z Tapo i wybrany program z Matter.`
          : it ? `È lo stesso robot? Collega «${nameOf(v.entity_id)}» (Matter) a «${nameOf(target)}». La scheda userà i dati di Tapo e il programma scelto da Matter.` : `Is this the same robot? Link "${nameOf(v.entity_id)}" (Matter) with "${nameOf(target)}". The card will use data from Tapo and the selected program from Matter.`) : pl
          ? `„${nameOf(v.entity_id)}” (Matter) wygląda na tego samego robota co „${nameOf(target)}”. Ukryć duplikat? Bilans będzie pochodził z integracji ${_esc(vacuums.find(x => x.entity_id === target)?.platform || target)}.`
          : it ? `«${nameOf(v.entity_id)}» (Matter) sembra lo stesso robot di «${nameOf(target)}». Nascondere il duplicato? Il bilancio userà l'integrazione ${_esc(vacuums.find(x => x.entity_id === target)?.platform || target)}.` : `"${nameOf(v.entity_id)}" (Matter) looks like the same robot as "${nameOf(target)}". Hide the duplicate? The balance will use the ${_esc(vacuums.find(x => x.entity_id === target)?.platform || target)} integration.`}
          <div class="dup-actions">
            <button class="dup-btn" data-dup="${_esc(v.entity_id)}" data-target="${_esc(target)}">${tapo ? (pl ? 'Połącz' : it ? 'Collega' : 'Link') : (pl ? 'Ukryj duplikat' : it ? 'Nascondi il duplicato' : 'Hide duplicate')}</button>
            <button class="dup-btn" data-dup="${_esc(v.entity_id)}" data-target="distinct">${pl ? 'To inny robot' : it ? 'È un altro robot' : 'It is another robot'}</button>
          </div></div>`);
      }
    }
    for (const [entity, target] of Object.entries(links)) {
      if (target && target !== 'distinct') {
        const tapo = vacuums.find(x => x.entity_id === target)?.integration_adapter === 'tapo_rv30';
        parts.push(`<div class="dup-hidden">${tapo ? (pl
          ? `Połączone: ${nameOf(target)}: dane z Tapo i wybrany program z Matter (${nameOf(entity)}).`
          : it ? `Collegati: ${nameOf(target)}: dati di Tapo e programma scelto da Matter (${nameOf(entity)}).` : `Linked: ${nameOf(target)}: data from Tapo and the selected program from Matter (${nameOf(entity)}).`) : pl
          ? `Ukryty duplikat: ${nameOf(entity)} (ten sam robot co ${nameOf(target)}).`
          : it ? `Duplicato nascosto: ${nameOf(entity)} (stesso robot di ${nameOf(target)}).` : `Hidden duplicate: ${nameOf(entity)} (same robot as ${nameOf(target)}).`}
          <button class="dup-btn dup-undo" data-dup="${_esc(entity)}" data-target="distinct">${tapo ? (pl ? 'Rozłącz' : it ? 'Scollega' : 'Unlink') : (pl ? 'Pokaż' : it ? 'Mostra' : 'Show')}</button></div>`);
      }
    }
    return parts.join('');
  }

  _isAmbiguousConfiguredVacuum(device) {
    return !!device?.vacuum_entity && (this._serverState?.ambiguous_vacuum_ids || []).includes(device.vacuum_entity);
  }

  _resolveConfiguredVacuum(device) {
    const entity = device?.vacuum_entity;
    const alias = this._serverState?.vacuum_aliases?.[entity];
    const known = this._discoveredVacuums || [];
    if (alias && !known.some(v => v.entity_id === entity) && known.some(v => v.entity_id === alias)) {
      return { ...device, vacuum_entity: alias };
    }
    return device;
  }

  _getDeviceCandidates() {
    if (this._config.devices && Array.isArray(this._config.devices)) {
      return this._config.devices.filter(d => !this._isAmbiguousConfiguredVacuum(d)).map(d => this._withBackendDescriptor(this._decorateLegacyProfile(this._resolveConfiguredVacuum(d))));
    }
    // Single device mode
    const single = {};
    const keys = [
      'device_name','water_volume_sensor','water_volume_reservoir','water_anchor_reservoir','refill_on_clear','water_sensor','water_used_sensor','water_used_input','water_total_ml',
      'vacuum_entity','dock_error_sensor','filter_sensor','last_session_sensor',
      'last_reset_entity','main_brush_sensor','side_brush_sensor','filter_time_sensor',
      'sensor_dirty_sensor','dock_brush_sensor','dock_strainer_sensor',
      'dock_clean_water_sensor','dock_dirty_water_sensor','water_shortage_sensor','water_error_sensor',
      'mop_attached_sensor','water_box_attached_sensor','mop_drying_sensor','area_sensor','mopped_distance_sensor','duration_sensor','cleaning_active_sensor',
      'last_clean_start','last_clean_end','charge_sensor','status_sensor',
      'reset_door_sensor','mop_mode_entity','mop_intensity_entity','cleaning_mode_entity',
      'usage_ml_per_m2','usage_ml_per_m','usage_ml_per_active_minute','rate_signal','calibration_scope','dock_variant',
      'water_per_m2','intensity_factor','wash_volume_ml','mop_wash_ml','icon',
      'brand_profile','tracked_capacity_ml','tank_ml','tracked_reservoir','signals',
      'accounting_evidence','evidence','uncertainty_percent','profile_locked','profile_override','locked_profile',
      'area_anomaly_ceiling_m2',
    ];
    const authoredSingle = this._authoredConfigKeys || new Set();
    keys.forEach(k => { if (authoredSingle.has(k)) single[k] = this._config[k]; });
    if (this._isAmbiguousConfiguredVacuum(single)) return [];
    Object.assign(single, this._resolveConfiguredVacuum(single));
    if (Object.keys(single).length === 0) {
      const serverDevices = (this._userDevices && this._userDevices.length)
        ? this._userDevices
        : (this._discoveredVacuums || []).map(v => ({
            vacuum_entity: v.entity_id,
            name: v.name || v.entity_id,
            icon: '\uD83E\uDD16',
          }));
      return serverDevices.map(d => {
        return this._withBackendDescriptor(this._decorateLegacyProfile(d));
      });
    }
    const discoveredSingle = (this._discoveredVacuums || []).find(v => v.entity_id === single.vacuum_entity);
    single.name = single.device_name || this._config.device_name
      || (discoveredSingle && discoveredSingle.name)
      || this._hass?.states?.[single.vacuum_entity]?.attributes?.friendly_name || this._waterText('Vacuum');
    // Merge config single device + user-added devices
    const userDevs = (this._userDevices || []).filter(ud => ud.vacuum_entity !== single.vacuum_entity).map(d => {
      return this._decorateLegacyProfile(d);
    });
    const singleProvenance = this._withAuthoredProvenance(
      single,
      [...(this._authoredConfigKeys || [])].filter(key => key in single)
    );
    return [this._decorateLegacyProfile(singleProvenance), ...userDevs].map(d => this._withBackendDescriptor(d));
  }

  // Old backends return no stable physical-device identity. Keep every vacuum
  // entity in that fallback instead of guessing that a shared manufacturer
  // means the native/Matter entities are one physical robot.
  _autoDiscoverVacuums() {
    if (this._discoveredVacuums && this._discoveredVacuums.length) return this._discoveredVacuums;
    if (!this._hass) return [];
    const all = Object.values(this._hass.states)
      .filter(s => s.entity_id.startsWith('vacuum.'));
    return all
      .map(s => ({
        entity_id: s.entity_id,
        name: (s.attributes && s.attributes.friendly_name) || s.entity_id,
        state: s.state,
        battery: s.attributes && s.attributes.battery_level,
      }));
  }

  // The user's own rate, if one is entered: the empty-tank correction still
  // scales it, so the details name both (audit J5 P1-3).
  _userRateSummary(device) {
    let custom = {};
    try { custom = this._effectiveCustomCalibration(device) || {}; } catch (e) { return null; }
    for (const [key, unit] of [['usage_ml_per_m2', 'ml/m\u00B2'], ['usage_ml_per_active_minute', 'ml/min']]) {
      const raw = custom[key];
      const values = raw && typeof raw === 'object' ? Object.values(raw) : [raw];
      const rates = [...new Set(values.map(Number).filter(value => Number.isFinite(value) && value > 0))];
      if (rates.length) return { value: rates.length === 1 ? rates[0] : null, unit };
    }
    return null;
  }

  _userRateCorrectionText(data) {
    if (!(Number(data?.calibrationSamples) > 0) || !data.userRate) return '';
    const pl = this._lang === 'pl', it = this._lang === 'it';
    const number = value => this._formatUi().number(Number(value), {maximumFractionDigits:2});
    const factor = number(data.calibrationFactor || 1);
    const rate = data.userRate.value != null ? `${number(data.userRate.value)} ${data.userRate.unit}` : '';
    return pl
      ? `${rate ? `Twoja stawka ${rate}` : 'Twoje stawki'} \u00D7 korekta ${factor} z pomiaru pustego zbiornika`
      : it ? `${rate ? `Il tuo consumo ${rate}` : 'I tuoi consumi'} \u00D7 correzione ${factor} dalla misura a serbatoio vuoto` : `${rate ? `Your rate ${rate}` : 'Your rates'} \u00D7 correction ${factor} from the empty-tank measurement`;
  }

  _calcDeviceData(device) {
    device = this._withBackendDescriptor(device);
    // The descriptor is authoritative when available. The old client catalog
    // is retained strictly as a fallback for pre-5.2 integration responses.
    const profileKey = this._resolveProfileKey(device);
    const calib = profileKey ? (CALIBRATION_DATA[profileKey] || null) : null;
    const customCalib = this._effectiveCustomCalibration(device);
    const explicit = this._explicitDeviceKeys(device);
    const configuredCapacity = ['water_total_ml', 'tracked_capacity_ml', 'tank_ml']
      .filter(key => explicit.has(key))
      .map(key => Number(device[key])).find(value => Number.isFinite(value) && value > 0);
    const descriptor = this._backendDescriptor(device);
    const backendCapacity = descriptor ? Number(descriptor.tracked_capacity_ml) : null;
    const profileCapacity = calib ? Number(calib.tank_ml) : null;
    const lockedProfile = Boolean(device.profile_locked) && explicit.has('profile_locked');
    const resolvedCapacity = lockedProfile
      ? (Number.isFinite(profileCapacity) && profileCapacity > 0 ? profileCapacity : null)
      : (Number.isFinite(backendCapacity) && backendCapacity > 0 ? backendCapacity : null);
    // The tank size chosen in Home Assistant (entity, Repairs, setup panel) wins.
    const optionCapacity = Number(this._serverState?.settings?.device_options?.[device.vacuum_entity]?.capacity_ml);
    const serverDevice = (this._serverState?.settings?.configured_devices || [])
      .find(entry => entry.vacuum_entity === device.vacuum_entity);
    const serverCapacity = ['water_total_ml', 'tracked_capacity_ml', 'tank_ml']
      .map(key => Number(serverDevice?.[key])).find(value => Number.isFinite(value) && value > 0);
    const supplySensor = Object.values(this._hass?.states || {}).find(item =>
      item?.entity_id?.startsWith('sensor.') && item.attributes?.vacuum_entity === device.vacuum_entity &&
      (item.attributes?.source === 'plumbed_supply' || item.attributes?.state_reason === 'plumbed_supply_unmeasured'));
    const isPlumbed = (!device.tracked_reservoir || device.tracked_reservoir === 'dock_clean') &&
      (device.dock_variant === 'plumbed' || Boolean(supplySensor));
    const totalMl = isPlumbed ? 0 : (Number.isFinite(optionCapacity) && optionCapacity > 0 ? optionCapacity : 0) || serverCapacity || configuredCapacity || customCalib.tracked_capacity_ml || resolvedCapacity || ((!descriptor || !Object.prototype.hasOwnProperty.call(descriptor, 'profile_key')) && Number.isFinite(profileCapacity) && profileCapacity > 0 ? profileCapacity : 0);
    let remainingL = null, percentRemaining = null, usedMl = null;
    const tankState = this._loadWaterState(device);
    // The live tank state takes precedence even when it explicitly clears the advisory.
    const liveTank = this._serverState?.tank_states?.[device.vacuum_entity];
    const advisory = liveTank && Object.prototype.hasOwnProperty.call(liveTank, 'clean_tank_advisory')
      ? liveTank.clean_tank_advisory : this._healthFor(device)?.clean_tank_advisory;
    const cleanTankAdvisory = !isPlumbed && ['low_water', 'missing'].includes(advisory) ? advisory : null;
    const measuredVolume = Boolean(device.water_volume_sensor || tankState.last_accounting_source === 'real_sensor');
    const calibrationWindow = _vwmStoredWindow(tankState) || [];
    const legacyResetTs = Number(tankState.last_reset_ts);
    let initialized = Boolean(
      tankState.initialized
      || tankState.last_reset_iso
      || (Number.isFinite(legacyResetTs) && legacyResetTs > 0)
    );
    let stateReason = initialized ? (tankState.last_accounting_reason || null) : 'awaiting_refill';

    // The integration state machine populates usedMl when no live water sensor exists.
    const configMissing = false; // standalone mode works out of the box — never flag as misconfigured

    // A fresh Store record defaults used_ml to zero. Treating that default as a
    // refill would falsely manufacture a 100% tank. Only show accounting after
    // an explicit/manual refill baseline has initialized the state.
    if (totalMl > 0 && initialized) {
      const jsUsed = tankState.used_ml;
      if (typeof jsUsed === 'number' && Number.isFinite(jsUsed)) {
        usedMl = jsUsed;
        remainingL = Math.max(0, totalMl - usedMl) / 1000;
        percentRemaining = Math.max(0, Math.min(100, (totalMl - usedMl) / totalMl * 100));
        if (tankState.water_empty_active && tankState.water_anchor_kind === 'empty') {
          remainingL = 0;
          percentRemaining = 0;
        }
      }
    }

    const userRate = Boolean(customCalib.usage_ml_per_m2 || customCalib.water_per_m2 || customCalib.usage_ml_per_active_minute || customCalib.wash_volume_ml || customCalib.mop_wash_ml)
      || ['usage_ml_per_m2', 'usage_ml_per_m', 'usage_ml_per_active_minute', 'wash_volume_ml'].some(key => explicit.has(key))
      || Boolean(device.consumption_calibration);
    const hasMopSignal = ['mop_attached_sensor', 'mop_mode_entity', 'cleaning_mode_entity', 'water_box_attached_sensor', 'water_box_attached_attribute', 'water_box_detached_sensor'].some(key => device[key])
      || Boolean(device.mop_intensity_entity && device.mop_intensity_is_evidence);
    if (!userRate && device.estimate_basis && device.mop_evidence_required === true && !hasMopSignal) {
      remainingL = percentRemaining = usedMl = null;
      stateReason = 'mop_signal_unbound';
    }

    const refillUnconfirmed = tankState.refill_full_unconfirmed === true
      || (['lid', 'dock_cleared', 'tank_reinserted'].includes(tankState.last_reset_source) && tankState.cycle_full_confirmed !== true);
    if (tankState.accounting_incomplete || (refillUnconfirmed && !tankState.water_empty_active)) {
      remainingL = percentRemaining = usedMl = null;
      stateReason = 'accounting_incomplete';
      // Empty proves remaining usable water; historical consumption stays unknown.
      if (initialized && tankState.water_empty_active && tankState.water_anchor_kind === 'empty') {
        remainingL = percentRemaining = 0;
        stateReason = 'water_empty';
      }
    }

    if (device.accounting_event_sensor) {
      const balance = tankState.accounting_v2 || {};
      const measured = balance.balances_ml?.[device.tracked_reservoir];
      const valid = balance.status === 'known' && typeof measured === 'number' && Number.isFinite(measured) && measured >= 0;
      initialized = valid;
      remainingL = valid ? measured / 1000 : null;
      percentRemaining = usedMl = null;
      stateReason = valid ? null : (balance.reason || 'unknown_stream_reservoir');
    }

    if (device.water_volume_sensor || tankState.last_accounting_source === 'real_sensor') {
      const measured = tankState.last_water_volume_ml;
      const valid = typeof measured === 'number' && Number.isFinite(measured) && measured >= 0;
      initialized = valid;
      stateReason = tankState.last_accounting_reason || null;
      remainingL = valid ? measured / 1000 : null;
      usedMl = valid && totalMl > 0 ? Math.max(0, totalMl - measured) : null;
      percentRemaining = valid && totalMl > 0 ? Math.max(0, Math.min(100, measured / totalMl * 100)) : null;
    }

    // Explicit DIY helpers own this balance. Never show stale Store values if
    // the helper is unavailable or the current user cannot read its sources.
    const external = tankState.external_counter;
    const externalMode = Boolean(device.water_used_input || device.water_used_sensor || device.water_sensor || external);
    if (externalMode) {
      const source = external || {};
      usedMl = typeof source.used_ml === 'number' && Number.isFinite(source.used_ml) && source.used_ml >= 0 ? source.used_ml : null;
      const remaining = source.remaining_sensor ? source.remaining_ml : (usedMl !== null && totalMl > 0 ? Math.max(0, totalMl - usedMl) : null);
      remainingL = typeof remaining === 'number' && Number.isFinite(remaining) && remaining >= 0 ? remaining / 1000 : null;
      percentRemaining = remainingL !== null && totalMl > 0 ? Math.max(0, Math.min(100, remainingL * 1000 / totalMl * 100)) : null;
      initialized = usedMl !== null || remainingL !== null;
      stateReason = initialized ? null : 'external_counter_unavailable';
    }

    if (isPlumbed) {
      remainingL = percentRemaining = null;
      if (!externalMode) usedMl = null;
      initialized = externalMode && usedMl !== null;
      stateReason = initialized ? null : 'plumbed_supply_unmeasured';
    }

    const dockErr = this._getStateValue(device.dock_error_sensor);
    const waterAnchorKind = tankState.water_anchor_kind || null;
    const anchorActive = Boolean(tankState.water_empty_active);
    const waterLow = !isPlumbed && !externalMode && anchorActive && waterAnchorKind === 'shortage';
    const waterEmpty = !isPlumbed && !externalMode && anchorActive && !waterLow;
    const vacState = this._getStateValue(device.vacuum_entity);
    // Match the backend's explicit wash vocabulary and its status-source precedence.
    const washKey = value => String(value || '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
    const washStates = ['washing', 'washing_the_mop', 'washing_the_mop_2', 'clean_mop_cleaning', 'segment_clean_mop_cleaning', 'zoned_clean_mop_cleaning', 'lavage_de_la_serpillere', 'lavage_des_serpilleres', 'mop_washing', 'washing_mop'];
    const activity = device.status_sensor ? this._getStateValue(device.status_sensor) : (this._getAttr(device.vacuum_entity, 'status') || vacState);
    const isMopWashing = washStates.includes(washKey(activity)) || washStates.includes(washKey(this._getStateValue(device.dock_status_sensor))) || (device.integration_adapter === 'tapo_rv30' && device.tapo_status_contract !== 2 && this._getAttr(device.vacuum_entity, 'status_code') === 15);
    const isCleaning = device.integration_adapter === 'tapo_rv30'
      ? (device.tapo_status_contract === 2 ? this._normaliseModelKey(this._getStateValue(device.status_sensor)) === 'cleaning' : this._getAttr(device.vacuum_entity, 'status_code') === 1)
      : ['cleaning', 'running', 'sweeping', 'mopping', 'vacuuming'].includes(this._normaliseModelKey(vacState));
    const charge = this._getStateValue(device.charge_sensor) ||
      this._getAttr(device.vacuum_entity, 'battery_level');

    let filterDays = null;
    const filterRaw = this._getStateValue(device.filter_sensor);
    if (filterRaw !== null && filterRaw !== 'unavailable') filterDays = parseFloat(filterRaw);

    let sessionMl = null;
    const sessionRaw = this._getStateValue(device.last_session_sensor);
    if (sessionRaw !== null && sessionRaw !== 'unavailable') sessionMl = parseFloat(sessionRaw);
    const auxiliary = external || tankState.external_metadata;
    if (externalMode || device.last_session_sensor) sessionMl = auxiliary?.last_session_ml ?? null;

    const lastReset = externalMode || device.last_reset_entity ? (auxiliary?.last_reset || null) : this._getEffectiveLastReset(device);

    // Cleaning stats
    const tapoModern = device.integration_adapter === 'tapo_rv30' && device.tapo_status_contract === 2;
    const areaUnit = tapoModern ? this._getAttr(device.area_sensor, 'unit_of_measurement') : this._getStateValue(device.area_unit_entity);
    const rawArea = tapoModern ? this._getStateValue(device.area_sensor) : (this._getStateValue(device.area_sensor) ?? this._getAttr(device.vacuum_entity, device.area_attribute));
    const areaCleaned = device.integration_adapter !== 'tapo_rv30' ? rawArea : (areaUnit === 'm²' ? rawArea : (tapoModern && areaUnit === 'ft²' && Number.isFinite(Number(rawArea)) && rawArea !== null ? Number(rawArea) * 0.09290304 : null));
    const durationSensorValue = this._getStateValue(device.duration_sensor);
    let durationSec = durationSensorValue ?? this._getAttr(device.vacuum_entity, device.duration_attribute);
    const durationUnit = durationSensorValue != null
      ? this._getAttr(device.duration_sensor, 'unit_of_measurement') : device.duration_attribute_unit;
    if (durationSec != null && ['min', 'minutes'].includes(durationUnit)) durationSec = Number(durationSec) * 60;
    else if (durationSec != null && ['h', 'hours'].includes(durationUnit)) durationSec = Number(durationSec) * 3600;
    const lastCleanStart = this._getStateValue(device.last_clean_start);
    const lastCleanEnd = this._getStateValue(device.last_clean_end);

    const _parseHours = (sensor) => {
      const raw = this._getStateValue(sensor);
      if (raw === null || raw === 'unavailable' || raw === 'unknown') return null;
      return parseFloat(raw);
    };

    const mainBrushH = _parseHours(device.main_brush_sensor);
    const sideBrushH = _parseHours(device.side_brush_sensor);
    const filterH = _parseHours(device.filter_time_sensor);
    const sensorH = _parseHours(device.sensor_dirty_sensor);
    const dockBrushH = _parseHours(device.dock_brush_sensor);
    const dockStrainerH = _parseHours(device.dock_strainer_sensor);

    const dockCleanWaterState = this._normaliseModelKey(this._getStateValue(device.dock_clean_water_sensor));
    const dockDirtyWaterState = this._normaliseModelKey(this._getStateValue(device.dock_dirty_water_sensor));
    const dockCleanWaterProblem = ['on', 'empty', 'missing'].includes(dockCleanWaterState);
    const dockDirtyWaterProblem = ['on', 'full', 'missing'].includes(dockDirtyWaterState);
    const dockCleanWaterFull = dockCleanWaterProblem; // compatibility with old render helpers
    const dockDirtyWaterFull = dockDirtyWaterProblem;
    const waterShortage = ['on', 'true', 'shortage', 'low'].includes(this._normaliseModelKey(this._getStateValue(device.water_shortage_sensor)));
    const mopAttached = ['on', 'true', 'attached', 'installed', 'present', 'ok'].includes(this._normaliseModelKey(this._getStateValue(device.mop_attached_sensor)));
    const mopDrying = ['on', 'true', 'active', 'drying', 'drying_mop'].includes(this._normaliseModelKey(this._getStateValue(device.mop_drying_sensor)));
    const tankLevel = this._getStateValue(device.tank_level_sensor);
    const dockTankLevel = this._getStateValue(device.dock_tank_level_sensor);

    const nominalActive = tankState.nominal_time_resolution?.status === 'active' && tankState.last_accounting_evidence === 'nominal_full_to_empty_time';
    const physicalWhole = tankState.last_accounting_source === 'whole_cycle' && tankState.consumption_resolution?.source === 'device_calibration' && !tankState.last_accounting_reason;
    return {
      totalMl: isPlumbed ? null : totalMl, remainingL, percentRemaining, usedMl,
      // Warnings use the upper-usage bound, so they come early rather than late.
      percentWarn: this._conservativePercent(percentRemaining, usedMl, totalMl, this._healthFor(device)?.uncertainty_percent),
      partialUsedMl: stateReason === 'accounting_incomplete' && initialized
        && typeof tankState.used_ml === 'number' && Number.isFinite(tankState.used_ml)
        && tankState.used_ml >= 0 ? tankState.used_ml : null,
      initialized, stateReason, externalMode, cleanTankAdvisory,
      sessionActive: Boolean(tankState.session_start_ts),
      profileKey: device.profile_key || profileKey || null,
      profileSource: device.profile_source || (device.profile_key ? 'backend' : 'legacy_client_fallback'),
      profileConfidence: device.profile_confidence || null,
      integrationAdapter: device.integration_adapter || null,
      signalContractVersion: device.signal_contract_version ?? null,
      mopEvidenceRequired: device.mop_evidence_required === true,
      capability: device.capability || 'unknown',
      evidence: device.evidence || null,
      accountingEvidence: tankState.last_accounting_evidence || ((customCalib.usage_ml_per_m2 || customCalib.wash_volume_ml) ? 'user_calibration' : device.accounting_evidence || null),
      lastAccountingInterruption: tankState.last_accounting_interruption || null,
      sequentialEstimate: tankState.cycle_sequential_estimate === true,
      refillUnconfirmed: refillUnconfirmed && !tankState.accounting_incomplete,
      refillRevertable: Boolean(tankState.refill_revert && tankState.refill_revert.ts === tankState.last_reset_ts && tankState.refill_full_unconfirmed === true),
      lastUnmeasuredDockActivity: tankState.last_unmeasured_dock_activity || null,
      accountingSource: tankState.last_accounting_source || null,
      accountingRate: tankState.last_accounting_rate_ml ?? null,
      consumptionResolution: tankState.consumption_resolution || null,
      cycleActionTotals: tankState.cycle_action_totals || {},
      reservoirLevels: tankState.reservoir_levels || null,
      accountingV2: tankState.accounting_v2 || null,
      nominalTimeResolution: tankState.nominal_time_resolution || null,
      estimateBasis: userRate || measuredVolume || physicalWhole || nominalActive ? null : (device.estimate_basis || null),
      estimateSources: userRate || measuredVolume || physicalWhole || nominalActive ? [] : (device.estimate_sources || []),
      uncertaintyKind: nominalActive ? 'nominal_tank_repeatability' : !userRate && !measuredVolume && !physicalWhole && device.estimate_basis
        ? (calibrationWindow.length >= 3 ? 'calibration_spread' : 'prior_band') : null,
      // 5.17.0: where the band comes from (the last full-to-empty tanks).
      ...(r => ({uncertaintySource:r?.uncertainty_source || null, uncertaintyRefills:r?.uncertainty_refills >= 0 ? Number(r.uncertainty_refills) : null,
        uncertaintyLastTs:r?.uncertainty_last_ts > 0 ? Number(r.uncertainty_last_ts) : null, uncertaintyMode:r?.uncertainty_mode || null,
        consumptionSettings:r?.consumption_settings || null}))(this._healthFor(device)),
      mopSystem: device.mop_system || null,
      calibrationLogFactors: _vwmStoredWindow(tankState) || [],
      calibrationHistory: Array.isArray(tankState.calibration_history) ? tankState.calibration_history.filter(t => t && typeof t === 'object' && !Array.isArray(t)) : [],
      // One source (5.16.1): the band the integration reports in its health
      // check (e.g. ±75 % for a vacuum-then-mop estimate); the local
      // derivation is only a fallback before the first health answer.
      uncertaintyPercent: Number.isFinite(Number(this._healthFor(device)?.uncertainty_percent)) && this._healthFor(device)?.uncertainty_percent !== null
        ? Number(this._healthFor(device).uncertainty_percent)
        : userRate || measuredVolume || physicalWhole || nominalActive ? null : device.estimate_basis
        ? _vwmUncertainty(device.estimate_basis, _vwmStoredWindow(tankState)
          || (Number(tankState.calibration_samples) > 0 && Number(tankState.calibration_factor) > 0 ? [Math.log(Number(tankState.calibration_factor))] : []))
        : (typeof device.uncertainty_percent === 'number' && Number.isFinite(device.uncertainty_percent) ? device.uncertainty_percent : null),
      lastResetSource: externalMode || device.last_reset_entity ? null : (tankState.last_reset_source || null),
      lastResetConfirmationSource: externalMode || device.last_reset_entity ? null : (tankState.cycle_full_confirmation_source || null),
      refillHistory: Array.isArray(tankState.refill_history) ? tankState.refill_history.filter(r => r && typeof r === 'object' && !Array.isArray(r)) : [],
      calibrationPending: tankState.calibration_pending_log_factor != null,
      intensityUnmapped: tankState.intensity_unmapped || null,
      bridgedGaps: Number.isFinite(Number(tankState.bridged_gaps)) ? Number(tankState.bridged_gaps) : 0,
      calibrationFactor: Number.isFinite(Number(tankState.calibration_factor)) ? Number(tankState.calibration_factor) : 1,
      calibrationSamples: Number.isFinite(Number(tankState.calibration_samples)) ? Number(tankState.calibration_samples) : 0,
      userRate: this._userRateSummary(device),
      estimatedM2PerActiveMinute: Number.isFinite(Number(device.estimated_m2_per_active_minute)) ? Number(device.estimated_m2_per_active_minute) : null,
      waterAnchorSource: tankState.water_anchor_source || null,
      waterAnchorKind: tankState.water_anchor_kind || null,
      waterAnchorConfidence: tankState.water_anchor_confidence || null,
      tankSemanticsConfirmed: device.tank_semantics_confirmed === true,
      tankLevel, dockTankLevel,
      reservoirsMl: device.reservoirs_ml && typeof device.reservoirs_ml === 'object' ? device.reservoirs_ml : {},
      trackedReservoir: device.tracked_reservoir || null,
      signals: device.signals && typeof device.signals === 'object' ? device.signals : {},
      waterEmpty, waterLow, isCleaning, isMopWashing, filterDays, sessionMl, lastReset, vacState, vacUnavailable: ['unavailable', 'unknown'].includes(String(vacState || '').toLowerCase()), charge,
      mainBrushH, sideBrushH, filterH, sensorH, dockBrushH, dockStrainerH,
      dockCleanWaterState, dockDirtyWaterState, dockCleanWaterProblem, dockDirtyWaterProblem,
      dockCleanWaterFull, dockDirtyWaterFull, waterShortage, mopAttached, mopDrying,
      areaCleaned, durationSec, lastCleanStart, lastCleanEnd,
      configMissing,
    };
  }

  _waterText(value) {
    const texts = {pl: VWM_WATER_TEXT_PL, it: VWM_WATER_TEXT_IT}[this._lang];
    return texts && typeof value === 'string' && Object.hasOwn(texts, value) ? texts[value] : value;
  }

  // Mirrors sensor_calculations.conservative_remaining_percent.
  _conservativePercent(percent, usedMl, totalMl, uncertainty) {
    if (percent == null || !Number.isFinite(Number(percent))) return null;
    const spread = Number(uncertainty);
    if (!(Number(totalMl) > 0) || !(Number(usedMl) >= 0) || !Number.isFinite(spread) || spread <= 0) return Number(percent);
    const used = Number(usedMl) * (1 + Math.min(spread, 100) / 100);
    return Math.min(Number(percent), Math.max(0, Math.round((Number(totalMl) - used) / Number(totalMl) * 1000) / 10));
  }

  _warnPercent(data) {
    return data.percentWarn != null ? data.percentWarn : data.percentRemaining;
  }

  _getStatus(data, cfg) {
    if (data.waterEmpty) return { label: this._waterText('EMPTY'), color: '#ef4444', icon: 'alert-outline' };
    if (data.vacUnavailable) return { label: this._lang === 'pl' ? 'Robot niedostępny' : this._lang === 'it' ? 'Robot non disponibile' : 'Robot unavailable', color: '#f59e0b', icon: 'alert-outline' };
    if (data.waterLow || data.waterShortage) return { label: this._waterText('LOW WATER'), color: '#f59e0b', icon: 'alert-outline' };
    if (data.totalMl === 0 || data.percentRemaining === null) return { label: this._waterText('Unknown'), color: '#6b7280', icon: 'help-circle-outline' };
    if (this._warnPercent(data) <= (cfg.critical_threshold || 10)) return { label: this._waterText('Critical'), color: '#ef4444', icon: 'alarm-light-outline' };
    if (this._warnPercent(data) <= (cfg.warning_threshold || 20)) return { label: this._waterText('Low'), color: '#f59e0b', icon: 'alert-outline' };
    return { label: 'OK', color: '#22c55e', icon: 'check-circle-outline' };
  }

  _formatReset(dt) {
    if (!dt || dt === 'unknown') return this._waterText('Never');
    try {
      const d = new Date(dt);
      if (isNaN(d.getTime())) return dt;
      const now = new Date();
      const diffH = (now - d) / 3600000;
      if (diffH < 1) return this._waterText('Just now');
      if (diffH < 24) return this._lang === 'pl' ? Math.round(diffH) + ' godz. temu' : this._lang === 'it' ? Math.round(diffH) + ' h fa' : Math.round(diffH) + 'h ago';
      return this._lang === 'pl' ? Math.round(diffH / 24) + ' dni temu' : this._lang === 'it' ? Math.round(diffH / 24) + (Math.round(diffH / 24) === 1 ? ' giorno fa' : ' giorni fa') : Math.round(diffH / 24) + ' days ago';
    } catch { return dt; }
  }

  _hoursToDisplay(hours) {
    if (hours === null) return null;
    if (hours < 0) return { text: this._waterText('Overdue'), color: '#ef4444' };
    const h = Math.round(hours);
    if (h < 24) return { text: h + 'h', color: h < 5 ? '#ef4444' : '#f59e0b' };
    const d = Math.round(hours / 24);
    return { text: `${d} ${this._waterText('days')}`, color: d < 3 ? '#ef4444' : d < 14 ? '#f59e0b' : '#22c55e' };
  }

  _formatDuration(seconds) {
    if (!seconds || isNaN(seconds)) return null;
    const sec = parseInt(seconds);
    const m = Math.floor(sec / 60);
    const h = Math.floor(m / 60);
    if (h > 0) return h + 'h ' + (m % 60) + 'm';
    return m + 'm';
  }

  // ── GAUGE SVG ─────────────────────────────────────────────────────────────

  _buildGaugeSVG(percent, color, size = 110) {
    const r = 42, cx = 55, cy = 55;
    const circumference = 2 * Math.PI * r;
    const clampedPct = Math.max(0, Math.min(100, percent || 0));
    const dashOffset = circumference * (1 - clampedPct / 100);
    return `
      <svg width="${size}" height="${size}" viewBox="0 0 110 110">
        <circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="var(--vwm-overlay-medium, rgba(0,0,0,0.1))" stroke-width="9"/>
        <circle cx="${cx}" cy="${cy}" r="${r}" fill="none"
          stroke="${color}" stroke-width="9"
          stroke-dasharray="${circumference}"
          stroke-dashoffset="${dashOffset}"
          stroke-linecap="round"
          transform="rotate(-90 ${cx} ${cy})"
          style="transition: stroke-dashoffset 0.6s ease; filter: drop-shadow(0 0 4px ${color})"/>
        <text x="${cx}" y="${cy - 3}" text-anchor="middle" fill="var(--vwm-text, #1a1a2e)" font-size="17" font-weight="700" font-family="Inter,sans-serif">
          ${percent !== null ? Math.round(clampedPct) + '%' : '--'}
        </text>
        <text x="${cx}" y="${cy + 15}" text-anchor="middle" fill="var(--vwm-text-secondary, #6b7280)" font-size="12" font-family="Inter,sans-serif">${_esc(this._setupText().remaining.toLocaleLowerCase(this._lang))}</text>
      </svg>`;
  }

  _buildBatteryBar(charge) {
    if ((typeof charge !== 'number' && typeof charge !== 'string') || String(charge).trim() === '') return '';
    const value = Number(charge);
    if (!Number.isFinite(value) || value < 0 || value > 100) return '';
    const pct = Math.round(value);
    const color = pct < 20 ? '#ef4444' : pct < 40 ? '#f59e0b' : '#22c55e';
    return `<div class="battery-bar">
      <span class="battery-icon">${_vwmIcon('battery')}</span>
      <div class="battery-track"><div class="battery-fill" style="width:${pct}%;background:${color}"></div></div>
      <span class="battery-pct" style="color:${color}">${pct}%</span>
    </div>`;
  }

  // ── TAB: WATER ─────────────────────────────────────────────────────────────

  _buildWaterAlert(device, data) {
    const reasons = [];
    const tank = this._serverState?.tank_states?.[device.vacuum_entity] || {};
    const add = (key, label, entity, source, ts) => {
      const state = entity && this._hass?.states?.[entity];
      const date = state?.last_changed ? new Date(state.last_changed) : ts > 0 ? new Date(ts) : null;
      const time = date && Number.isFinite(date.getTime())
        ? `<time datetime="${date.toISOString()}">${_esc(this._haDateTime(date.getTime(), true) || '')}</time>`
        : `<span class="unknown-time">${this._waterText('Time unavailable')}</span>`;
      reasons.push(`<li data-alert-reason="${key}"><b>${this._waterText(label)}</b><br><small data-alert-source>${this._waterText('Source')}: ${_esc(state?.attributes?.friendly_name || this._waterText(source))} · ${time}</small></li>`);
    };
    if (data.waterEmpty) {
      const source = tank.water_anchor_source;
      const fromButton = source === 'user_empty';
      add('empty', 'Tank empty', fromButton ? null : source, fromButton ? 'Marked with “The tank is empty now”' : 'Station signal', tank.last_empty_anchor_ts);
    }
    if (data.waterLow) add('low', 'Tracked tank: low-water anchor', null, 'VWM estimate', tank.last_empty_anchor_ts);
    if (data.waterShortage) add('shortage', 'Station reports water shortage', device.water_shortage_sensor, 'Station water-shortage sensor');
    if (data.dockCleanWaterProblem) add('clean', data.dockCleanWaterState === 'missing' ? 'Clean water tank removed' : 'Clean water tank empty or not installed', device.dock_clean_water_sensor, 'Clean-water sensor');
    if (data.dockDirtyWaterProblem) add('dirty', data.dockDirtyWaterState === 'missing' ? 'Dirty water tank removed' : 'Dirty water tank full', device.dock_dirty_water_sensor, 'Dirty-water sensor');
    if (!data.waterEmpty && !data.waterLow && data.percentRemaining != null && this._warnPercent(data) <= this._config.critical_threshold) add('critical', 'Critical water level', null, 'VWM estimate', tank.last_tick_ts);
    if (!reasons.length) return '';
    const warn = this._warnPercent(data);
    const lowBound = reasons.some(r => r.includes('data-alert-reason="critical"')) && warn != null && data.percentRemaining != null
      && warn < Number(data.percentRemaining) - 0.5
      ? `<p data-alert-bound>${_esc(this._lang === 'pl'
        ? `Szacunek pokazuje ${this._formatUi().number(Number(data.percentRemaining), {maximumFractionDigits: 0})}%, ale w granicach swojej niepewności zbiornik może mieć już tylko ${this._formatUi().number(warn, {maximumFractionDigits: 0})}%. Ostrzeżenia liczą się od tej ostrożnej wartości.`
        : this._lang === 'it' ? `La stima indica ${this._formatUi().number(Number(data.percentRemaining), {maximumFractionDigits: 0})}%, ma entro la sua incertezza il serbatoio potrebbe essere già al ${this._formatUi().number(warn, {maximumFractionDigits: 0})}%. Gli avvisi partono da questo valore prudente.` : `The estimate shows ${this._formatUi().number(Number(data.percentRemaining), {maximumFractionDigits: 0})}%, but within its uncertainty the tank may already be down to ${this._formatUi().number(warn, {maximumFractionDigits: 0})}%. Warnings count from this cautious value.`)}</p>` : '';
    // A confirmed empty tank on its own gets a plain title; its row then only names the source.
    const onlyEmpty = data.waterEmpty && reasons.length === 1;
    const reasonList = onlyEmpty ? [reasons[0].replace(/^(<li data-alert-reason="empty">)<b>[^<]*<\/b><br>/, '$1')] : reasons;
    return `<section class="water-alert section-block" role="status" aria-live="polite"><b>${_vwmIcon('alert-outline')} ${this._waterText(onlyEmpty ? 'Tank empty' : 'Water needs attention')}</b><ul>${reasonList.join('')}</ul>${lowBound}
      ${(data.waterEmpty || data.waterLow) ? `<p>${this._waterText('The level is a VWM estimate, not a physical volume measurement.')}${data.waterEmpty ? ' ' + this._waterText('Only a qualified full cycle can update nominal learning.') : ''}${data.waterLow && data.percentRemaining != null ? ` ${data.percentRemaining}%` : ''}</p>` : ''}
      <p>${data.externalMode ? (this._lang === 'pl' ? 'Sprawdź zbiorniki i obsłuż dolanie we własnej automatyzacji licznika.' : this._lang === 'it' ? 'Controlla i serbatoi e gestisci i rabbocchi nella tua automazione del contatore.' : 'Check the tanks and handle refills in your counter automation.') : this._waterText(data.dockDirtyWaterProblem && !data.waterEmpty && !data.waterLow && !data.waterShortage && !data.dockCleanWaterProblem && !(data.percentRemaining != null && this._warnPercent(data) <= this._config.critical_threshold) ? 'Check the listed tanks. Empty the dirty-water tank or put it back in place.' : 'Check the listed tanks. Refill the tracked clean-water tank, then confirm Refilled.')}</p>
      <button type="button" data-water-action>${this._waterText('Check the tanks')}</button></section>`;
  }

  _buildCalibrationInfo(device, data) {
    const cfg = this._config;
    // Q1/Q2: Calibration info based on brand profile
    let calibHtml = '';
    // Prefer per-device brand_profile (auto-detected) over card-level YAML config.
    // Mirror of the v4 plugin fix — see ha-vacuum-water-monitor.js commit
    // 6f6444a for rationale.
    const profileKey = (device && this._resolveProfileKey(device)) || cfg.brand_profile || 'generic';
    const calib = typeof CALIBRATION_DATA !== 'undefined' ? CALIBRATION_DATA[profileKey] || CALIBRATION_DATA['generic'] : null;
    if (calib) {
      const effectiveDevice = this._withBackendDescriptor(device);
      const customCalib = this._effectiveCustomCalibration(effectiveDevice);
      const explicit = this._explicitDeviceKeys(effectiveDevice);
      const validRates = value => Object.fromEntries(Object.entries(value || {})
        .filter(([, rate]) => Number.isFinite(Number(rate)) && Number(rate) > 0)
        .map(([key, rate]) => [key, Number(rate)]));
      const customRates = validRates(customCalib.usage_ml_per_m2 || customCalib.water_per_m2);
      const explicitRates = explicit.has('usage_ml_per_m2') ? validRates(effectiveDevice.usage_ml_per_m2) : {};
      const configuredRates = Object.keys(customRates).length > 0 || Object.keys(explicitRates).length > 0;
      const usage = {...(configuredRates && calib.estimate_basis ? {} : validRates(calib.water_per_m2)),
        ...customRates, ...explicitRates};
      const levels = Object.entries(usage).map(([k,v]) => `<span style="display:inline-block;padding:3px 10px;background:var(--bento-bg,#f0f4f8);border-radius:6px;margin:2px 4px;font-size:12px;"><b>${_esc(this._waterText(k))}:</b> ${v} ml/m²</span>`).join('');
      const referenceUsage = usage.standard || usage.medium || usage.default || Object.values(usage)[0] || null;
      const factor = Number(data.calibrationFactor) > 0 ? Number(data.calibrationFactor) : 1;
      const estAreaPerTank = data.accountingSource !== 'whole_cycle' && referenceUsage && data.totalMl > 0 ? Math.round(data.totalMl / (referenceUsage * factor)) : null;
      const scope = explicit.has('calibration_scope') ? effectiveDevice.calibration_scope
        : customCalib.calibration_scope || (configuredRates ? 'whole_cycle' : 'floor_only');
      const trackedCapacity = Number(data.totalMl) > 0 ? Number(data.totalMl) : null;
      const modelCapacity = Number(calib.tank_ml) > 0 ? Number(calib.tank_ml) : null;
      const capacityGuidance = trackedCapacity
        ? 'Tank capacity saved. No built-in consumption estimate for this model.'
        : 'No estimate for this model yet; set the tank capacity to enable tracking.';
      const calibrationNote = trackedCapacity && calib === CALIBRATION_DATA.generic
        ? 'Automatic consumption accounting needs a matching water-use rate and mopping signals.'
        : calib.notes;
      const facts = _calibrationFacts(calib, this._lang);
      calibHtml = `
        <div style="margin-top:16px;padding:16px;background:var(--bento-bg,#f8fafc);border:1.5px solid var(--bento-border,#e2e8f0);border-radius:12px;">
          <div style="font-weight:700;font-size:14px;margin-bottom:8px;">${_vwmIcon('ruler-square')} ${this._waterText('Calibration')}: ${_esc(this._waterText(calib.label))}</div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;font-size:13px;">
            <div>${_vwmIcon('pail-outline')} ${this._waterText('Tracked tank')}: <b>${trackedCapacity ? `${trackedCapacity.toLocaleString('en-US')} ml` : this._waterText('unknown')}</b></div>
            ${modelCapacity && modelCapacity !== trackedCapacity ? `<div>${_vwmIcon('book-open-variant')} ${this._waterText('Model reference')}: <b>${modelCapacity.toLocaleString('en-US')} ml</b></div>` : ''}
            <div>${_vwmIcon('broom')} ${this._waterText('Mop')}: <b>${_esc(this._waterText(calib.mop_type || (calib.mop_system && calib.mop_system !== 'unknown' ? String(calib.mop_system).replace(/_/g, ' ') : this._waterText('unknown'))))}</b></div>
            ${calib.avg_area_per_charge ? `<div>${_vwmIcon('ruler')} ${this._waterText('Est. area/charge')}: <b>~${calib.avg_area_per_charge} m²</b></div>` : ''}
            ${estAreaPerTank ? `<div>${_vwmIcon('ruler')} ${this._waterText('Est. floor area/tank')}: <b>~${estAreaPerTank} m²</b> <span style="font-size:12px;color:var(--bento-text-secondary,#64748b)">(${this._waterText(scope === 'whole_cycle' ? 'whole cycle, including washes' : 'standard route, excl. washes')})</span></div>` : ''}
          </div>
          ${facts.length ? `<div style="display:flex;flex-wrap:wrap;gap:4px;margin-top:10px">${facts.map(fact => `<span style="padding:3px 8px;border-radius:6px;background:rgba(59,130,246,0.08);font-size:12px;color:var(--bento-text-secondary,#64748b)">${_esc(fact)}</span>`).join('')}</div>` : ''}
          ${levels ? `<div style="margin-top:10px;font-size:12px;"><b>${this._waterText(configuredRates ? 'Configured base usage per m²' : 'Estimated water usage per m²')}:</b> ${levels}</div>` : `<div style="margin-top:10px;font-size:12px;color:var(--bento-text-secondary,#64748b)">${calib.estimate_basis ? _esc(this._waterText(VWM_BASIS_LABEL[calib.estimate_basis] || '')) + ' \u00B7 ' + this._waterText('calibrates automatically.') : this._waterText(capacityGuidance)}</div>`}
          ${configuredRates ? `<div style="margin-top:8px;font-size:12px;color:var(--bento-text-secondary,#64748b);">${this._waterText('Configured rates; accuracy is not verified.')}</div>` : calibrationNote ? '<div style="margin-top:8px;font-size:12px;color:var(--bento-text-secondary,#64748b);font-style:italic;">' + _vwmIcon('lightbulb-outline') + ' ' + _esc(this._waterText(calibrationNote)) + '</div>' : ''}
        </div>`;
    }


    return calibHtml;
  }

  _supplyPresentation(device, data) {
    if (data.externalMode) return {report:null, known:false, band:null, range:() => null, waterRange:() => null};
    const report = this._healthFor(device);
    const uncertainty = report?.uncertainty_percent ?? data.uncertaintyPercent;
    const band = typeof uncertainty === 'number' && Number.isFinite(uncertainty) && uncertainty >= 0 ? uncertainty / 100 : null;
    const known = data.initialized && typeof data.remainingL === 'number' && Number.isFinite(data.remainingL) && data.remainingL >= 0 && Boolean(data.profileKey) && data.profileKey !== 'generic' && report?.initialized !== false;
    const range = (value, digits=0, capacity=Infinity) => {
      if (band == null || typeof value !== 'number' || !Number.isFinite(value) || value < 0) return null;
      const lower = Math.max(0, value * (1-band));
      const upper = Math.min(capacity, value * (1+band));
      const format = n => n.toLocaleString(this._lang === 'pl' ? 'pl-PL' : this._lang === 'it' ? 'it-IT' : 'en-US', {minimumFractionDigits:digits,maximumFractionDigits:digits});
      return `${format(digits ? lower : Math.floor(lower))}–${format(digits ? upper : Math.ceil(upper))}`;
    };
    // The uncertainty belongs to the water used, as in the backend: remaining
    // spans total - used x (1 +- band). Without a known tank size there is no range.
    const waterRange = (remaining, capacity) => {
      if (band == null || typeof remaining !== 'number' || !Number.isFinite(remaining) || remaining < 0 || !(capacity > 0) || !Number.isFinite(capacity)) return null;
      const used = Math.max(0, capacity - remaining);
      const lower = Math.max(0, capacity - used * (1 + band));
      const upper = Math.min(capacity, capacity - used * (1 - band));
      // One decimal, rounded outwards (the range never narrows); a range that
      // differs only below 0.1 L shows its outer tenths, never "3,7–3,7".
      return _vwmLitreRange(lower, upper, this._litreLocale());
    };
    return {report, known, band, range, waterRange};
  }

  // 5.17.0: the range in litres and the refills it rests on; the band in % is in Diagnostics.
  _bandSource(device, data, p = this._supplyPresentation(device, data)) {
    const water = p.known && !data.waterEmpty ? p.waterRange(data.remainingL, data.totalMl / 1000) : null;
    if (!water) return null;
    const pl = this._lang === 'pl', it = this._lang === 'it', n = data.uncertaintyRefills, f = this._formatUi();
    if (data.uncertaintySource !== 'refills' || !(n >= 1)) return {line: pl ? `Szacunek ${water} L · dokładniej po pierwszym dolaniu do pełna` : it ? `Stima ${water} L · più precisa dopo il primo riempimento completo` : `Estimate ${water} L · more accurate after the first refill to full`,
      note: pl ? ' Dokładniej po pierwszym dolaniu do pełna.' : it ? ' Più precisa dopo il primo riempimento completo.' : ' More accurate after the first refill to full.'};
    const count = `${pl ? 'z' : it ? 'da' : 'from'} ${f.number(n)} ${pl ? (n === 1 ? 'dolania' : 'dolań') : it ? (n === 1 ? 'rabbocco' : 'rabbocchi') : n === 1 ? 'refill' : 'refills'}`;
    const last = data.uncertaintyLastTs ? `${pl ? 'ostatnie' : it ? 'ultimo' : 'last'} ${f.date(data.uncertaintyLastTs, true)}` : '';
    return {line: [`${water} L`, count, last].filter(Boolean).join(' · '), note: ` ${pl ? 'Zakres' : it ? 'Intervallo' : 'Range'} ${count} ${pl ? 'do pełna' : it ? 'fino al pieno' : 'to full'}${last ? ` (${last})` : ''}.`};
  }

  _bandSourceDiagnostic(d) {
    const pl = this._lang === 'pl', it = this._lang === 'it', n = d.uncertaintyRefills, f = this._formatUi();
    const mode = {sequential: pl ? 'najpierw odkurzanie, potem mop' : it ? 'prima aspirazione, poi lavaggio' : 'vacuum then mop', simultaneous: pl ? 'odkurzanie i mop razem' : it ? 'aspirazione e lavaggio insieme' : 'vacuum and mop together'}[d.uncertaintyMode];
    const tail = (mode ? ` (${mode})` : '') + (d.uncertaintyLastTs && n >= 1 ? `, ${pl ? 'ostatnie' : it ? 'ultimo' : 'last'} ${f.date(d.uncertaintyLastTs, true)}` : '');
    if (d.uncertaintySource === 'refills' && n >= 1) return f.count(n, pl ? {one:'dolanie', few:'dolania', many:'dolań', other:'dolania'} : it ? {one:'rabbocco', many:'rabbocchi', other:'rabbocchi'} : {one:'refill', other:'refills'}) + (pl ? ' do pełna' : it ? ' fino al pieno' : ' to full') + tail;
    return d.uncertaintySource === 'prior' ? (pl ? 'wstępny szacunek, jeszcze bez dolania do pełna' : it ? 'stima iniziale, ancora nessun riempimento completo' : 'initial estimate, no refill to full yet') + tail : null;
  }

  _buildSupplyAnswer(device, data) {
    if (data.stateReason === 'plumbed_supply_unmeasured') {
      const explanation = this._lang === 'pl' ? 'Stacja jest podłączona do wody; brak pomiaru poboru i prognozy pozostałych sprzątań.' : this._lang === 'it' ? "La base è collegata alla rete idrica; il prelievo d'acqua e le pulizie rimanenti non sono misurati." : 'The dock uses a plumbed supply; water draw and remaining cleanings are not measured.';
      return `<section class="supply-answer"><h3>${this._waterText('Will the water last?')}</h3><p>${explanation}</p></section>`;
    }
    if (data.externalMode) {
      const isCounter = this._healthFor(device)?.supply?.reason === 'external_counter';
      const explanation = isCounter
        ? (this._lang === 'pl' ? 'Brak prognozy: bilans pochodzi z licznika zewnętrznego, który nie określa liczby pozostałych sprzątań.' : this._lang === 'it' ? 'Previsione non disponibile: il bilancio viene da un contatore esterno, che non indica quante pulizie restano.' : 'Forecast unavailable: the balance comes from an external counter, which does not establish remaining cleanings.')
        : (this._lang === 'pl' ? 'Brak prognozy dla zewnętrznego źródła wody. Bilans pochodzi ze skonfigurowanego źródła zewnętrznego.' : this._lang === 'it' ? "Previsione non disponibile per una fonte d'acqua esterna. Il bilancio viene dalla fonte esterna configurata." : 'Forecast unavailable for an external water source. The balance comes from the configured external source.');
      return `<section class="supply-answer"><h3>${this._waterText('Will the water last?')}</h3><p>${explanation}</p></section>`;
    }
    const {report, known, band, range, waterRange} = this._supplyPresentation(device, data);
    const supply = report?.supply;
    // An empty tank is exactly 0 L; a 0–0 range adds nothing.
    const water = known && !data.waterEmpty ? waterRange(data.remainingL, data.totalMl / 1000) : null;
    let answer = `<p>${this._waterText('Forecast unavailable: tank balance or consumption profile is unknown.')}</p>`;
    if (data.waterEmpty) answer = `<p data-refill-needed>${this._waterText('Refill the tank to resume the forecast.')}</p>`;
    else if (known) {
      if (data.remainingL === 0) answer = `<p data-refill-needed>${this._waterText('Refill needed — the tracked tank is empty.')}</p>`;
      else if (supply?.reason === 'remaining_unknown') answer = `<p>${this._waterText('Forecast unavailable: tank balance or consumption profile is unknown.')}</p>`;
      else if (!supply || Number(supply.basis_runs || 0) < 3) {
        const message = supply?.context_changed ? 'Settings changed; the forecast returns after 3 mopping runs with these settings (recorded: {n} of 3)' : 'The forecast appears after 3 mopping runs (recorded: {n} of 3)';
        answer = `<p data-learning>${this._waterText(message).replace('{n}', String(Math.max(0, Number(supply?.basis_runs || 0))))}</p>`;
      }
      else {
        const runs = range(supply.cleanings_left);
        const days = range(supply.days_left);
        answer = runs ? `<p class="supply-main" data-cleanings-range>${this._waterText('About')} <b>${runs} ${this._waterText('cleanings')}</b></p>${days ? `<p data-days-range>${this._waterText('About')} ${days} ${this._waterText('days')}</p>` : ''}` : `<p>${this._waterText('Uncertainty range unavailable')}</p>`;
      }
    }
    return `<section class="supply-answer"><h3>${this._waterText('Will the water last?')}</h3>${answer}
      ${water ? `<p data-water-range>${this._setupText().remaining}: <b>${water} L</b></p>` : ''}
      ${data.waterEmpty ? '' : `<small data-band-source>${this._waterText('Estimated range; not a physical volume measurement.')}${known && band != null ? _esc(this._bandSource(device, data)?.note || '') : ''}</small>`}
      <button class="vwm-link" data-open-confidence>${this._waterText('How certain is the estimate?')}</button></section>`;
  }

  _tankErrorPercent(tank) {
    const value = tank?.error_percent;
    if (typeof value !== 'number' || !Number.isFinite(value)) return '?';
    return `${value > 0 ? '+' : ''}${this._formatUi().number(value, {maximumFractionDigits:1})}%`;
  }

  // Why a tank did not teach the calibration; a plain statement when the
  // reason was not recorded (never "Reason unavailable").
  _tankReasonText(tank) {
    if (tank?.accepted) return this._waterText('Accepted');
    return (this._lang === 'pl' ? VWM_TANK_REASON_LABEL_PL : this._lang === 'it' ? VWM_TANK_REASON_LABEL_IT : VWM_TANK_REASON_LABEL)[tank?.reason]
      || (this._lang === 'pl' ? 'nieużyty do kalibracji' : this._lang === 'it' ? 'non usato per la calibrazione' : 'not used for calibration');
  }

  _tankErrorText(tank) {
    return this._tankErrorPercent(tank) + (tank.accepted ? '' : ` (${this._tankReasonText(tank)})`);
  }

  _buildEstimateConfidence(device, data) {
    const history = data.calibrationHistory || [];
    const tanks = history.slice(0,5);
    const report = this._healthFor(device);
    const accepted = history.filter(t => t.accepted === true && typeof t.error_percent === 'number' && Number.isFinite(t.error_percent)).length;
    const typical = accepted >= 3 && typeof report?.typical_error_percent === 'number' && Number.isFinite(report.typical_error_percent) ? report.typical_error_percent : null;
    const labels = this._lang === 'pl' ? VWM_TANK_REASON_LABEL_PL : this._lang === 'it' ? VWM_TANK_REASON_LABEL_IT : VWM_TANK_REASON_LABEL;
    const rows = tanks.map((tank,i) => `<tr><th scope="row">${i+1}</th><td data-tank-error>${_esc(this._tankErrorPercent(tank))}</td><td>${_esc(this._tankReasonText(tank))}</td></tr>`).join('');
    const max = Math.max(1,...tanks.map(t => typeof t.error_percent === 'number' && Number.isFinite(t.error_percent) ? Math.abs(t.error_percent) : 0));
    const chart = tanks.map((tank,i) => `<div class="tank-chart-row"><span>${this._waterText('Tank')} ${i+1}</span><span class="tank-chart-track"><i style="width:${typeof tank.error_percent === 'number' && Number.isFinite(tank.error_percent) ? Math.abs(tank.error_percent)/max*100 : 0}%;background:${tank.accepted ? 'var(--bento-primary,#3b82f6)' : 'var(--bento-text-secondary,#64748b)'}"></i></span><span>${_esc(this._tankErrorText(tank))}</span></div>`).join('');
    return `<details id="vwm-confidence" class="section-block"><summary>${this._waterText('How certain is the estimate?')}</summary>
      <p data-confidence-caption>${this._waterText('Comparison with the station signal, not a physical measurement.')}</p>
      ${typical != null ? `<p data-typical-error>${this._waterText('Typical error')}: ${typical}%</p>` : `<p>${this._waterText('Typical error after 3 accepted tanks')}</p>`}
      ${tanks.length ? `<div class="confidence-switch" role="group" aria-label="${this._waterText('How certain is the estimate?')}"><button data-confidence-view="chart" aria-pressed="true">${this._waterText('Chart')}</button><button data-confidence-view="data" aria-pressed="false">${this._waterText('Data')}</button></div>
      <div data-confidence-panel="chart">${chart}</div><div data-confidence-panel="data" hidden><table><thead><tr><th>${this._waterText('Tank')}</th><th>${this._waterText('Error before learning')}</th><th>${this._waterText('Learning')}</th></tr></thead><tbody>${rows}</tbody></table></div>` : `<p>${this._waterText('No empty-tank history yet')}</p>`}</details>`;
  }

  // Refilled and The tank is empty now, visible without expanding anything
  // (#26). The empty action follows the robot's button entity: only robots
  // without their own empty-tank signal. One request per press; Undo for 30 s.
  _buildWaterActions(device, data, report, compact = false) {
    const cfg = this._config || {};
    if (data.externalMode || data.stateReason === 'plumbed_supply_unmeasured') return '';
    const L = this._setupText();
    const vacuum = _esc(device.vacuum_entity || '');
    const allowed = this._featureAllowed('water', 'execute', device);
    const pending = this._waterAction && this._waterAction.vacuum === device.vacuum_entity ? this._waterAction : null;
    const busy = pending?.phase === 'busy';
    // The dirty-water tank shows its own message and Undo (_buildDirtyTank).
    const own = pending?.scope === 'dirty' && !compact ? null : pending;
    const refill = cfg.show_refill_button !== false
      ? `<button type="button" class="vwm-act refill-btn" data-vwm-act="refill" data-vacuum="${vacuum}" title="${_esc(L.refilled)}"${busy || !allowed ? ' disabled' : ''}>${_vwmIcon('water-plus')}<span>${_esc(L.refilled)}</span></button>` : '';
    const showEmpty = report && report.manual_empty_button === true && report.tracks_water !== false
      && report.initialized && !report.tank_empty;
    const empty = showEmpty
      ? `<button type="button" class="vwm-act" data-vwm-act="empty" data-vacuum="${vacuum}" title="${_esc(L.markEmpty)}"${busy || !allowed ? ' disabled' : ''}>${_vwmIcon('water-off-outline')}<span>${_esc(L.markEmpty)}</span></button>` : '';
    if (!refill && !empty) return '';
    const undo = allowed ? this._undoButton(own, vacuum, busy) : '';
    const message = own && busy ? L.working : own?.message || (!allowed ? L.noPermission : '');
    const tone = own?.phase === 'error' ? ' error' : '';
    return `<div class="vwm-actions${compact ? ' compact' : ''}${undo ? ' has-undo' : ''}" role="group" aria-label="${_esc(L.actionsLabel)}">
      <div class="vwm-action-buttons">${refill}${empty}${undo}</div>
      <p class="vwm-action-status${tone}" role="status" aria-live="polite">${_esc(message)}</p></div>`;
  }

  _undoButton(pending, vacuum, busy) {
    const remaining = pending?.undo ? Math.max(0, Math.ceil((pending.undo.expires - Date.now()) / 1000)) : 0;
    if (!remaining) return '';
    const label = _esc(this._setupText().undoIn(remaining));
    return `<button type="button" class="vwm-act vwm-undo" data-vwm-act="undo" data-vacuum="${vacuum}" title="${label}" aria-label="${label}"${busy ? ' disabled' : ''}>${_vwmIcon('undo-variant')}<span data-undo-label>${label}</span></button>`;
  }

  // The dock's dirty-water tank (5.18.0, #26): the robot's own report, else a labelled
  // estimate. Nothing at all for robots without such a tank; a robot whose dirty-tank
  // sensor already has its row in Dock Status is not repeated here.
  _dirtyTank(device) {
    const tank = this._healthFor(device)?.dirty_tank;
    return tank && (tank.can_mark_emptied || !device.dock_dirty_water_sensor) ? tank : null;
  }

  _dirtyTankShort(device) {
    const tank = this._dirtyTank(device), D = this._setupText().dirty;
    return !tank ? '' : tank.status === 'full' ? D.shortFull : tank.status === 'nearly_full' ? D.shortNear
      : ['full_or_missing', 'missing'].includes(tank.status) ? D.shortCheck : '';
  }

  _buildDirtyTank(device) {
    const tank = this._dirtyTank(device);
    if (!tank) return '';
    const L = this._setupText(), D = L.dirty, f = this._formatUi();
    const estimate = tank.source === 'estimate';
    const alert = ['full', 'full_or_missing', 'missing'].includes(tank.status);
    const number = value => f.number(Number(value), {maximumFractionDigits: 0});
    let value = '', note = '';
    if (!estimate) {
      value = D.status[tank.status] || '';
      note = tank.status ? D.byRobot : D.noSignal;
    } else if (tank.status) {
      value = `${tank.status === 'full' ? D.shouldBeFull : tank.incomplete ? D.atLeast(number(tank.percent)) : D.about(number(tank.percent))} (${D.estimate})`;
      note = tank.incomplete ? D.noteIncomplete : D.note;
    } else note = tank.reason === 'usage_unknown' ? D.usageUnknown : D.awaiting;
    const when = tank.emptied_ts ? this._haDateTime(tank.emptied_ts, true) : null;
    const facts = [estimate && tank.used_ml != null && tank.capacity_ml ? D.amount(number(tank.used_ml), number(tank.capacity_ml)) : '', when ? D.emptiedAt(when) : ''].filter(Boolean).join(' · ');
    const vacuum = _esc(device.vacuum_entity || '');
    const allowed = this._featureAllowed('water', 'execute', device);
    const pending = this._waterAction?.vacuum === device.vacuum_entity ? this._waterAction : null;
    const own = pending?.scope === 'dirty' ? pending : null;
    const busy = pending?.phase === 'busy';
    const button = tank.can_mark_emptied
      ? `<button type="button" class="vwm-act" data-vwm-act="dirty-emptied" data-vacuum="${vacuum}" title="${_esc(D.emptied)}"${busy || !allowed ? ' disabled' : ''}>${_vwmIcon('pail-remove-outline')}<span>${_esc(D.emptied)}</span></button>` : '';
    const undo = allowed ? this._undoButton(own, vacuum, busy) : '';
    const message = own && busy ? L.working : own?.message || (button && !allowed ? L.noPermission : '');
    const tone = alert ? ' alert' : tank.status === 'nearly_full' ? ' warn' : '';
    return `<section class="section-block vwm-dirty${tone}" data-dirty-tank="${_esc(tank.source)}" data-dirty-status="${_esc(tank.status || tank.reason || '')}">
      <div class="vwm-dirty-head"><b>${_vwmIcon('pail-outline')} ${_esc(D.title)}</b>${value ? `<span class="vwm-dirty-value"${alert ? ' role="status"' : ''}>${alert ? _vwmIcon('alert-outline') + ' ' : ''}${_esc(value)}</span>` : ''}</div>
      ${facts ? `<p data-dirty-facts>${_esc(facts)}</p>` : ''}<p class="vwm-dirty-note">${_esc(note)}</p>
      ${button || undo || message ? `<div class="vwm-actions"><div class="vwm-action-buttons">${button}${undo}</div><p class="vwm-action-status${own?.phase === 'error' ? ' error' : ''}" role="status" aria-live="polite">${_esc(message)}</p></div>` : ''}</section>`;
  }

  // Settings: the tank's size, and what is missing when there is no estimate.
  _buildDirtyTankSettings(device) {
    const setup = this._healthFor(device)?.dirty_tank_setup;
    if (!setup) return '';
    const L = this._setupText(), D = L.dirty, vacuum = _esc(device.vacuum_entity || '');
    const number = value => this._formatUi().number(Number(value), {maximumFractionDigits: 0});
    const size = Number(setup.capacity_ml) > 0 ? Number(setup.capacity_ml) : null;
    const own = setup.capacity_source === 'user_option', model = Number(setup.model_capacity_ml) > 0;
    const hint = !size ? D.sizeMissing : own ? D.sizeOwn(number(size)) : D.sizeModel(number(size));
    return `<details class="section-block" data-dirty-size><summary>${_esc(D.sizeTitle)}</summary><p>${_esc(hint)}</p>
      <div class="vwm-action-buttons" data-capacity-form><label class="vwm-capacity-field">${_esc(D.sizeField)} <input id="vwm-dirty-capacity" type="number" min="100" max="10000" step="50" inputmode="numeric" value="${_esc(size || '')}"> ml</label>
      <button type="button" class="vwm-act" data-setup="save-dirty-capacity" data-vacuum="${vacuum}">${_esc(L.save)}</button>${own ? `<button type="button" class="vwm-act" data-setup="reset-dirty-capacity" data-vacuum="${vacuum}">${_esc(model ? `${L.useModel} (${number(setup.model_capacity_ml)} ml)` : D.clear)}</button>` : ''}</div></details>`;
  }

  // An unknown model (audit J2 R3): ask for the tank size at the top instead of a bare "unknown".
  _buildCapacityPrompt(device, data, report) {
    const unknown = data.stateReason === 'unknown_capacity'
      || (report?.checks || []).some(check => check.id === 'unknown_capacity');
    if (!unknown || data.externalMode) return '';
    const pl = this._lang === 'pl', it = this._lang === 'it';
    const vacuum = _esc(device.vacuum_entity || '');
    const allowed = this._featureAllowed('settings', 'execute', device);
    const title = pl ? 'Podaj pojemność zbiornika' : it ? 'Inserisci la capacità del serbatoio' : 'Enter the tank size';
    const hint = pl ? 'Baza modeli nie zna zbiornika tego robota, więc pozostała woda jest nieznana. Wpisz użyteczną pojemność zbiornika czystej wody (ml).'
      : it ? "L'archivio dei modelli non conosce il serbatoio di questo robot, quindi l'acqua rimasta non è nota. Inserisci la capacità utile del serbatoio dell'acqua pulita (ml)." : 'The model database does not know this robot’s tank, so the remaining water is unknown. Enter the usable clean-water tank size (ml).';
    const form = allowed
      ? `<div class="vwm-action-buttons" data-capacity-form><label class="vwm-capacity-field">${pl ? 'Pojemność' : it ? 'Capacità del serbatoio' : 'Tank size'} <input type="number" min="100" max="10000" step="50" inputmode="numeric" aria-label="${_esc(title)}"> ml</label><button type="button" class="vwm-act refill-btn" data-setup="save-capacity" data-vacuum="${vacuum}">${pl ? 'Zapisz' : it ? 'Salva' : 'Save'}</button></div>`
      : `<p>${pl ? 'Pojemność może wpisać osoba z uprawnieniem do ustawień.' : it ? 'La capacità può essere inserita da chi è autorizzato a modificare le impostazioni.' : 'Someone allowed to change settings can enter the size.'}</p>`;
    return `<section class="refill-confirm section-block" role="status" data-capacity-prompt><b>${_esc(title)}</b><p>${_esc(hint)}</p>${form}</section>`;
  }

  // A dock/lid refill nobody confirmed as full: ask at the top of the water card.
  _buildRefillConfirm(device, data) {
    if (!data.refillUnconfirmed || data.waterEmpty || data.externalMode || this._config?.show_refill_button === false) return '';
    const L = this._setupText();
    const vacuum = _esc(device.vacuum_entity || '');
    const busy = this._waterAction?.vacuum === device.vacuum_entity && this._waterAction?.phase === 'busy';
    const water = this._featureAllowed('water', 'execute', device);
    // Hidden, not greyed out, for people who may not change settings.
    const always = this._featureAllowed('settings', 'execute', device)
      ? `<button type="button" class="vwm-act" data-vwm-act="always-full" data-vacuum="${vacuum}"${busy ? ' disabled' : ''}>${_esc(L.alwaysFull)}</button>` : '';
    return `<section class="refill-confirm section-block" role="status" data-refill-confirm><b>${_esc(L.refillQ)}</b><p>${_esc(L.refillHint)}</p>
      <div class="vwm-action-buttons"><button type="button" class="vwm-act refill-btn" data-vwm-act="refill" data-vacuum="${vacuum}"${busy || !water ? ' disabled' : ''}>${_vwmIcon('water-check')}<span>${_esc(L.refillYes)}</span></button>${always}${data.refillRevertable
      ? `<button type="button" class="vwm-act" data-vwm-act="not-refill" data-vacuum="${vacuum}"${busy || !water ? ' disabled' : ''}>${_esc(L.notRefill)}</button>` : ''}</div></section>`;
  }

  async _runWaterAction(kind, vacuum) {
    const L = this._setupText();
    if (!vacuum || !this._hass) return;
    // A second press while the first is on its way is ignored: one request only.
    if (this._waterAction?.phase === 'busy') return;
    const previous = this._waterAction && this._waterAction.vacuum === vacuum ? this._waterAction : null;
    // Undo belongs to the tank whose action it takes back.
    const scope = kind === 'dirty-emptied' || (kind === 'undo' && previous?.scope === 'dirty') ? 'dirty' : 'clean';
    this._waterAction = { vacuum, phase: 'busy', kind, scope };
    this._lastHtml = '';
    this._render({ preserveDraft: true });
    const epoch = this._accessEpoch;
    try {
      let result;
      if (kind === 'refill') result = await this._resetWaterState({ vacuum_entity: vacuum });
      else if (kind === 'always-full') {
        result = await this._hass.callWS({ type: `${VWM_DOMAIN}/confirm_full_refill_practice`, vacuum_entity: vacuum });
        if (result && result.state) this._saveWaterState({ vacuum_entity: vacuum }, result.state);
      } else if (kind === 'not-refill') {
        result = await this._hass.callWS({ type: `${VWM_DOMAIN}/not_a_refill`, vacuum_entity: vacuum });
        if (result && result.state) this._saveWaterState({ vacuum_entity: result.vacuum_entity || vacuum }, result.state);
      } else if (kind === 'empty') {
        result = await this._hass.callWS({ type: `${VWM_DOMAIN}/mark_empty`, vacuum_entity: vacuum });
        if (result && result.state) this._saveWaterState({ vacuum_entity: result.vacuum_entity || vacuum }, result.state);
      } else if (kind === 'dirty-emptied') {
        result = await this._hass.callWS({ type: `${VWM_DOMAIN}/mark_dirty_emptied`, vacuum_entity: vacuum });
        if (result && result.state) this._saveWaterState({ vacuum_entity: result.vacuum_entity || vacuum }, result.state);
      } else {
        const token = previous?.undo?.token;
        if (!token) throw Object.assign(new Error('undo_unavailable'), { code: 'undo_unavailable' });
        result = await this._hass.callWS({ type: `${VWM_DOMAIN}/undo_action`, vacuum_entity: previous.undo.vacuum || vacuum, token });
        if (result && result.state) this._saveWaterState({ vacuum_entity: result.vacuum_entity || vacuum }, result.state);
      }
      if (epoch !== this._accessEpoch) return;
      const offer = kind !== 'undo' && result?.undo?.token ? result.undo : null;
      this._waterAction = {
        vacuum, phase: 'done', kind, scope,
        message: kind === 'refill' ? L.markedRefilled : kind === 'always-full' ? L.alwaysFullSaved : kind === 'not-refill' ? L.notRefillDone : kind === 'empty' ? L.markedEmpty : kind === 'dirty-emptied' ? L.dirty.marked : L.undone,
        undo: offer ? { token: offer.token, vacuum: result.vacuum_entity || vacuum,
          expires: Date.now() + Math.max(1, Number(offer.seconds) || 30) * 1000 } : null,
      };
      if (offer) this._startUndoCountdown();
      this._refreshHealth(true);
    } catch (err) {
      if (epoch !== this._accessEpoch) return;
      console.error('[ha-vacuum-water-monitor] water action failed:', err);
      const code = err?.code;
      this._waterAction = { vacuum, phase: 'error', kind, scope,
        message: code === 'undo_changed' ? L.undoChanged : code === 'undo_expired' || code === 'undo_unavailable' ? L.undoExpired
          : code === 'dirty_capacity_unknown' ? L.dirty.needSize : code === 'dirty_reported_by_robot' ? L.dirty.robotReports : L.failed };
    }
    this._lastHtml = '';
    this._render({ preserveDraft: true });
  }

  // Count the Undo label down in place; the card is not rebuilt every second.
  _startUndoCountdown() {
    clearInterval(this._undoTimer);
    this._undoTimer = setInterval(() => {
      const pending = this._waterAction;
      if (!pending?.undo || !this.isConnected) { clearInterval(this._undoTimer); return; }
      const left = Math.ceil((pending.undo.expires - Date.now()) / 1000);
      if (left <= 0) {
        clearInterval(this._undoTimer);
        this._waterAction = { ...pending, undo: null };
        this._lastHtml = '';
        this._render({ preserveDraft: true });
        return;
      }
      const label = this.shadowRoot?.querySelector('[data-undo-label]');
      if (label) label.textContent = this._setupText().undoIn(left);
      const undoButton = label?.closest('[data-vwm-act="undo"]');
      if (undoButton) { undoButton.title = this._setupText().undoIn(left); undoButton.setAttribute('aria-label', undoButton.title); }
    }, 1000);
  }

  // The ring shows the point estimate; the range next to it carries the uncertainty.
  _gaugePercent(device, data) {
    const percent = Number(data.percentRemaining);
    return Number.isFinite(percent) ? Math.max(0, Math.min(100, percent)) : null;
  }

  _buildWaterTab(device, data) {
    const L = this._setupText();
    const cfg = {...this._config, compact:this._variant() !== 'full'};
    const status = this._getStatus(data, cfg);
    // After a confirmed empty tank (button or station signal) the ring shows 0 % and
    // the state says what to do; no "unknown" next to the EMPTY badge.
    const gaugePercent = data.waterEmpty ? (data.totalMl > 0 ? 0 : null)
      : data.totalMl > 0 && data.percentRemaining != null ? this._gaugePercent(device, data) : null;
    const gaugeSvg = gaugePercent != null ? this._buildGaugeSVG(gaugePercent, status.color, 110) : '';
    const emptyNote = data.waterEmpty ? `<p class="tank-empty" role="status" data-tank-empty>${this._waterText('Tank empty — press Refilled after filling')}</p>` : '';

    const presentation = this._supplyPresentation(device, data);
    const waterRange = presentation.known && !data.waterEmpty ? presentation.waterRange(data.remainingL, data.totalMl / 1000) : null;
    const remainingText = waterRange ? `${waterRange} L` : data.remainingL != null ? `${_vwmLitres(Number(data.remainingL), this._litreLocale())} L` : '--';
    const usedText = data.usedMl != null ? `${_vwmLitres(Number(data.usedMl)/1000, this._litreLocale())} L` : '--';
    const partialUsedRow = data.partialUsedMl != null
      ? `<div class="row"><span class="row-label">${this._waterText('Recorded estimate (incomplete)')}</span><span class="row-val">${_vwmLitres(data.partialUsedMl / 1000, this._litreLocale())} L</span></div>` : '';

    const robotUnavailableText = this._lang === 'pl' ? 'Robot niedostępny' : this._lang === 'it' ? 'Robot non disponibile' : 'Robot unavailable';
    const vacStateChip = data.vacUnavailable
      ? `<span class="chip chip-idle chip-unavailable" data-robot-unavailable>${_vwmIcon('alert-outline')} ${_esc(robotUnavailableText)}</span>`
      : data.vacState
      ? `<span class="chip ${data.isCleaning || data.isMopWashing ? 'chip-active' : 'chip-idle'}">${data.isMopWashing ? _vwmIcon('water') + ' ' + this._waterText('Mop washing') : data.isCleaning ? _vwmIcon('broom') + ' ' + this._waterText('Cleaning') : _vwmIcon('sleep') + ' ' + this._waterText('Idle')}</span>`
      : '';

    let extraRows = '';
    if (cfg.show_session !== false && data.sessionMl != null && !isNaN(data.sessionMl)) {
      extraRows += `<div class="row"><span class="row-label">${_vwmIcon('water')} ${this._waterText('Last session')}</span><span class="row-val">${_esc(this._formatMl(data.sessionMl))}</span></div>`;
    }
    if (cfg.show_filter !== false && data.filterDays != null && !isNaN(data.filterDays)) {
      const filterColor = data.filterDays < 7 ? '#ef4444' : data.filterDays < 30 ? '#f59e0b' : '#22c55e';
      extraRows += `<div class="row"><span class="row-label">${_vwmIcon('magnify')} ${this._waterText('Filter life')}</span><span class="row-val" style="color:${filterColor}">${this._formatUi().number(data.filterDays || 0, {maximumFractionDigits:0})} ${this._waterText('days')}</span></div>`;
    }
    if (data.lastReset) {
      const automaticEvent = ['lid', 'dock_cleared', 'tank_reinserted'].includes(data.lastResetSource);
      const sourceLabel = data.lastResetSource && VWM_REFILL_SOURCE_LABEL[data.lastResetSource] ? this._waterText(VWM_REFILL_SOURCE_LABEL[data.lastResetSource]) : '';
      const confirmation = data.lastResetConfirmationSource;
      const confirmedLabel = !automaticEvent || !confirmation ? '' : confirmation === 'declared_full_refill_practice'
        ? this._waterText('full-refill practice enabled') : confirmation === 'lid_and_clean_tank_removed'
          ? this._waterText('full: lid opened and clean tank taken out') : confirmation === 'refill_after_empty'
          ? this._waterText('full: refilled after the empty alarm') : confirmation === 'service'
          ? this._waterText('full confirmed by automation') : this._waterText('full confirmed by user');
      const refillSource = [sourceLabel, confirmedLabel, this._refillEvidence((data.refillHistory || [])[0])].filter(Boolean).map(text => ` \u00B7 ${text}`).join('');
      const refillLabel = automaticEvent ? this._waterText('Last tank event') : L.lastRefill;
      extraRows += `<div class="row row-long"><span class="row-label">${_vwmIcon('refresh')} ${refillLabel}</span><span class="row-val">${_esc(this._formatReset(data.lastReset) + refillSource)}</span></div>`;
    }
    if (data.charge !== null && data.charge !== undefined) {
      extraRows += this._buildBatteryBar(data.charge);
    }

    // Refilled resets the integration's HA Store state; see _buildWaterActions.
    const actionReport = data.externalMode ? null : this._healthFor(device);
    const actionsHtml = this._buildWaterActions(device, data, actionReport);
    const compactRefill = this._buildWaterActions(device, data, actionReport, true);

    const alertBanner = this._buildWaterAlert(device, data);
    const tankAdvisory = data.cleanTankAdvisory === 'low_water'
      ? (this._lang === 'pl' ? 'Stacja zgłasza niski poziom wody w zbiorniku' : this._lang === 'it' ? 'La base segnala poca acqua nel serbatoio' : 'Station reports low water in the tank')
      : data.cleanTankAdvisory === 'missing'
        ? (this._lang === 'pl' ? 'Stacja zgłasza brak zbiornika czystej wody' : this._lang === 'it' ? "La base segnala che manca il serbatoio dell'acqua pulita" : 'Station reports the clean-water tank is missing') : '';
    const shortTankAdvisory = (data.cleanTankAdvisory === 'low_water'
      ? (this._lang === 'pl' ? 'Mało wody · stacja' : this._lang === 'it' ? 'Poca acqua · base' : 'Low water · station')
      : data.cleanTankAdvisory === 'missing'
        ? (this._lang === 'pl' ? 'Brak zbiornika · stacja' : this._lang === 'it' ? 'Serbatoio assente · base' : 'Tank missing · station') : '')
      || (data.vacUnavailable && !data.waterEmpty ? robotUnavailableText : '');
    // The dirty-water tank never hides a clean-water warning in the small views.
    const dirtyShort = shortTankAdvisory || data.waterEmpty || data.waterLow || data.waterShortage ? '' : this._dirtyTankShort(device);

    const configMissingBanner = data.configMissing
      ? `<div style="padding:12px 16px;background:rgba(245,158,11,0.08);border:1.5px solid #f59e0b;border-radius:8px;margin-bottom:12px;">
          <div style="display:flex;align-items:center;gap:8px;">
            <span style="font-size:18px">${_vwmIcon('wrench')}</span>
            <div style="font-size:13px;color:var(--bento-text,#1a1a2e);">
              ${this._waterText('The water counter is not ready yet. Check the vacuum entity configuration.')}
            </div>
          </div>
        </div>`
      : '';

    const healthReport = data.externalMode ? null : this._healthFor(device);
    // Describe only the currently assigned inputs, not a model-wide capability claim.
    const sparseMatter = device.platform === 'matter' && data.profileKey === 'dreame_x50_ultra' && !data.externalMode && !data.initialized
      && !['area_sensor','area_attribute','mopped_distance_sensor','water_volume_sensor','water_sensor','water_used_sensor','water_used_input','tank_level_sensor','dock_tank_level_sensor','wash_completed_sensor','dock_status_sensor'].some(key => device[key] || data.signals?.[key])
      && !['usage_ml_per_m2','usage_ml_per_m','usage_ml_per_active_minute','wash_volume_ml','mop_wash_ml'].some(key => typeof device[key] === 'object' ? Object.keys(device[key] || {}).length : Boolean(device[key]))
      && !Object.keys(this._effectiveCustomCalibration(device).usage_ml_per_m2 || {}).length
      && !Object.keys(this._effectiveCustomCalibration(device).usage_ml_per_active_minute || {}).length;
    const sparseMatterHtml = sparseMatter ? `<p role="status">${this._lang === 'pl'
      ? 'Dla tego połączenia Matter nie przypisano sygnałów powierzchni, wody ani mycia mopa. Stan wody pozostaje nieznany; pojemność modelu to specyfikacja, nie pomiar.'
      : this._lang === 'it' ? "Per questa connessione Matter non sono assegnati segnali di superficie, acqua o lavaggio dei panni. L'acqua rimasta non è nota; la capacità del modello è un dato di fabbrica, non una misura." : 'No area, water or mop-wash signals are assigned for this Matter connection. Water remaining is unknown; model capacity is a specification, not a measurement.'}</p>` : '';
    const setupHtml = data.stateReason === 'plumbed_supply_unmeasured' ? '' : this._buildSetupPanel(device, healthReport);
    const setupBlocking = Boolean(healthReport && healthReport.status === 'action_needed');
    // The setup panel asks the question the guidance box would only describe.
    const accountingHtml = data.stateReason === 'plumbed_supply_unmeasured' ? '' : data.externalMode ? `<div role="status">${this._lang === 'pl' ? 'Stan pochodzi z zewnętrznego licznika i odświeża się po jego zmianie. Dolanie obsłuż we własnej automatyzacji; VWM nie resetuje licznika.' : this._lang === 'it' ? "Lo stato dell'acqua segue il tuo contatore esterno. Gestisci i rabbocchi nella tua automazione; VWM non azzera il contatore." : 'Water state follows your external counter. Handle refills in your own automation; VWM does not reset the counter.'}</div>` : setupBlocking && ['awaiting_refill', 'accounting_incomplete', 'mop_signal_unbound'].includes(data.stateReason)
      ? '' : this._buildAccountingGuidance(data);
    const nominal = this._serverState?.tank_states?.[device.vacuum_entity]?.nominal_time_resolution;
    const learning = healthReport?.physical_learning_resolution || this._serverState?.tank_states?.[device.vacuum_entity]?.physical_learning_resolution;
    const diagnosticsHtml = data.externalMode ? '' : this._buildDiagnostics({...data, nominalTimeResolution: nominal, physicalLearningResolution: learning});

    const dockHtml = (cfg.show_dock_status !== false) ? this._buildDockSection(device, data) : '';
    // A mop-capable robot still needs water setup when its tank size is unknown.
    const noWaterTracking = !device.water_total_ml &&
      !data.totalMl &&  // No calibration data either
      !device.water_sensor &&
      !(healthReport && healthReport.tracks_water === true);

    if (cfg.compact && !this._compactExpanded) {
      const tile = this._variant() === 'tile';
      const runEstimate=presentation.report?.supply?.cleanings_left;
      const forecast = presentation.known && (presentation.report?.supply?.reason === 'empty' || Number(presentation.report?.supply?.basis_runs || 0) >= 3) && typeof runEstimate==='number' && Number.isFinite(runEstimate) && runEstimate>=0
        ? (presentation.range(runEstimate) || this._formatUi().number(runEstimate,{maximumFractionDigits:1})) : null;
      const percent = data.percentRemaining != null && Number.isFinite(Number(data.percentRemaining))
        ? Math.max(0, Math.min(100, Number(data.percentRemaining))) : null;
      const unknown = data.waterEmpty ? this._waterText('Tank empty') : this._lang === 'pl' ? 'Stan zbiornika nieznany' : this._lang === 'it' ? 'Stato del serbatoio sconosciuto' : 'Tank state unknown';
      const forecastText = data.waterEmpty ? this._waterText('Refill the tank to resume the forecast.')
        : forecast ? `${this._waterText('About')} ${forecast} ${this._waterText('cleanings')}`
        : (this._lang === 'pl' ? 'Prognoza niedostępna' : this._lang === 'it' ? 'Previsione non disponibile' : 'Forecast unavailable');
      const runs = Number(presentation.report?.supply?.cleanings_left);
      const warnPercent = percent == null ? null : Math.max(0, Math.min(100, Number(this._warnPercent(data))));
      const settings=this._serverState?.settings||{};
      const authoredPercent=this._authoredConfigKeys?.has('warning_threshold')||this._authoredConfigKeys?.has('critical_threshold') ||
        (settings.warning_threshold != null && Number(settings.warning_threshold)!==20) || (settings.critical_threshold != null && Number(settings.critical_threshold)!==10);
      const warning = data.waterEmpty ? status.label : shortTankAdvisory || dirtyShort || (data.waterLow || data.waterShortage ? status.label
        : authoredPercent && percent!==null && warnPercent<=Number(cfg.critical_threshold||10) ? this._waterText('Critical')
        : authoredPercent && percent!==null && warnPercent<=Number(cfg.warning_threshold||20) ? this._waterText('Low')
        : !authoredPercent && forecast && Number.isFinite(runs) && runs < 1 ? (this._lang==='pl'?'Krytycznie mało wody':this._lang==='it' ? 'Acqua quasi finita' : 'Water critically low')
        : !authoredPercent && forecast && Number.isFinite(runs) && runs <= 2 ? (this._lang==='pl'?'Mało wody':this._lang==='it' ? 'Poca acqua' : 'Water low') : '');
      const critical = data.waterEmpty || (authoredPercent && percent!==null && warnPercent<=Number(cfg.critical_threshold||10)) || (!authoredPercent && forecast && runs<1);
      const tone = critical ? 'crit' : warning ? 'warn' : 'normal';
      const meter = percent == null ? '' : `<div class="vwm-meter ${tone}" role="progressbar" aria-label="${_esc(L.remaining)}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${percent}"><span style="width:${percent}%"></span></div>`;
      const displayTitle=this._authoredConfigKeys?.has('title') && typeof cfg.title==='string' && cfg.title.trim() ? cfg.title : (this._lang==='pl'?(tile?'Woda robota':'Woda w robocie'):this._lang==='it' ? 'Acqua del robot' : 'Robot water');
      const shortValue = data.remainingL == null ? unknown : `${_vwmLitres(data.remainingL, this._litreLocale())} L${percent===null?'':' · '+this._formatUi().number(percent,{maximumFractionDigits:0})+'%'}`;
      if (tile) return `<div class="tab-content vwm-compact vwm-tile"><button type="button" class="vwm-tile-surface" id="vwm-expand" data-r6-open>
        <span class="vwm-icon ${tone}"><ha-icon icon="mdi:water-percent" aria-hidden="true"></ha-icon></span><span class="vwm-tile-copy" title="${_esc(displayTitle + ' · ' + (data.remainingL == null ? shortTankAdvisory || unknown : shortValue) + (dirtyShort ? ' · ' + dirtyShort : ''))}"><strong>${_esc(displayTitle)}</strong>
        <span class="vwm-tile-long">${_esc(data.remainingL == null ? shortTankAdvisory || unknown : dirtyShort ? shortValue.split(' · ')[0] + ' · ' + dirtyShort : shortValue + (shortTankAdvisory ? ' · ' + shortTankAdvisory : forecast ? ' · ' + forecastText : ''))}</span>
        <span class="vwm-tile-short">${_esc(shortTankAdvisory || (data.remainingL == null && !data.waterEmpty ? (this._lang === 'pl' ? 'Nieznany' : this._lang === 'it' ? 'Sconosciuto' : 'Unknown') : shortValue))}</span></span></button>
        <div class="vwm-tile-action">${compactRefill}</div></div>`;
      const name=device.name || device.device_name || device.vacuum_entity || '';
      const subtitle=(data.lastReset?this._formatReset(data.lastReset)+' · ':'')+name;
      const bandSource=data.waterEmpty ? null : this._bandSource(device, data, presentation);
      const confidence=data.waterEmpty ? this._waterText('Tank empty — press Refilled after filling') : bandSource ? bandSource.line : (this._lang==='pl'?'Pewność nieznana':this._lang==='it' ? 'Affidabilità sconosciuta' : 'Confidence unknown');
      const main=data.remainingL==null?`<span class="vwm-unknown">${_esc(unknown)}</span>`:`<span class="vwm-main-value">${_esc(_vwmLitres(data.remainingL, this._litreLocale()))}</span><span class="vwm-main-unit">${data.totalMl>0?' / '+_esc(_vwmLitres(data.totalMl/1000, this._litreLocale())):''} L</span>`;
      return `<div class="tab-content vwm-compact"><button type="button" class="vwm-compact-surface" id="vwm-expand" data-r6-open>
        <div class="vwm-compact-heading"><span class="vwm-icon ${tone}"><ha-icon icon="mdi:water-percent" aria-hidden="true"></ha-icon></span><span class="vwm-heading-copy"><strong>${_esc(displayTitle)}</strong><small title="${_esc(subtitle)}">${_esc(subtitle)}</small></span>${warning?`<span class="vwm-state-chip ${tone}">${_esc(warning)}</span>`:''}</div>
        <div class="vwm-value-row"><span>${main}</span><small>${_esc(forecastText)}</small></div>${meter}<div class="vwm-confidence"><span>${percent===null?'':_esc(this._formatUi().number(percent,{maximumFractionDigits:0}))+'%'}</span><span data-band-source>${_esc(confidence)}</span></div></button>
        <div class="vwm-compact-actions">${compactRefill}<button type="button" data-r6-details>${this._lang==='pl'?'Szczegóły':this._lang==='it' ? 'Dettagli' : 'Details'}</button></div>
      </div>`;
    }
    return `
      <div class="tab-content">
        ${this._buildCapacityPrompt(device, data, healthReport)}${this._buildRefillConfirm(device, data)}
        ${noWaterTracking ? `${emptyNote || `<p class="tank-unknown" role="status">${this._lang === 'pl' ? 'Stan zbiornika nieznany' : this._lang === 'it' ? 'Stato del serbatoio sconosciuto' : 'Tank state unknown'}</p>`}${actionsHtml}` : `
        <div class="vwm-top">
          <div class="gauge-wrap">
            ${vacStateChip}
            ${data.vacUnavailable ? `<p class="robot-unavailable-note" role="status">${_esc(this._lang === 'pl' ? 'Robot jest niedostępny; poziom wody to ostatni znany stan.' : this._lang === 'it' ? "Il robot non è disponibile; il livello dell'acqua è l'ultimo noto." : 'The robot is unavailable; the water level is the last known.')}</p>` : ''}
            ${gaugeSvg}${emptyNote || (gaugeSvg ? '' : `<p class="tank-unknown" role="status">${this._lang === 'pl' ? 'Stan zbiornika nieznany' : this._lang === 'it' ? 'Stato del serbatoio sconosciuto' : 'Tank state unknown'}</p>`)}
          </div>
          ${actionsHtml}
        </div>`}
        ${this._buildDirtyTank(device)}
        ${this._buildSupplyAnswer(device, data)}
        ${alertBanner}
        ${tankAdvisory ? `<section class="water-alert section-block" role="status" aria-live="polite">${_vwmIcon('alert-outline')} ${_esc(tankAdvisory)}</section>` : ''}
        ${noWaterTracking ? '' : `
        <div class="device-body">
          <div class="details">
            <div class="row"><span class="row-label">${_vwmIcon('water-percent')} ${L.remaining}</span><span class="row-val">${data.remainingL == null ? `${this._waterText(data.waterEmpty ? 'Tank empty' : 'Unknown')}${data.totalMl > 0 ? ' / '+_vwmLitres(data.totalMl/1000, this._litreLocale())+' L' : ''}` : `${remainingText} / ${_vwmLitres(data.totalMl/1000, this._litreLocale())} L`}</span></div>
            <div class="row"><span class="row-label">${_vwmIcon('water-outline')} ${L.used}</span><span class="row-val">${usedText}</span></div>
            ${partialUsedRow}
            ${extraRows}
          </div>
        </div>
        ${this._buildBalanceUnknownNote(data)}${this._buildSequentialEstimateNote(device, data)}`}
        ${noWaterTracking && data.charge !== null ? `<div class="details">${this._buildBatteryBar(data.charge)}</div>` : ''}
        ${dockHtml}
        <details class="water-details section-block"><summary>${this._waterText('Details')}</summary>${configMissingBanner}${sparseMatterHtml}${setupHtml}${accountingHtml}${diagnosticsHtml}</details>
        ${data.externalMode ? '' : this._buildEstimateConfidence(device, data)}
      </div>`;
  }

  // Why the level is unknown and what to do, in plain words, for every user.
  _buildBalanceUnknownNote(data) {
    if (data.stateReason !== 'accounting_incomplete' || data.externalMode) return '';
    const pl = this._lang === 'pl', it = this._lang === 'it';
    const interruption = data.lastAccountingInterruption && typeof data.lastAccountingInterruption === 'object'
      && !(data.lastAccountingInterruption.resolved_ts > 0) ? data.lastAccountingInterruption : null;
    const reasons = Array.isArray(interruption?.reasons) ? interruption.reasons.map(String) : [];
    const groups = VWM_INTERRUPTION_GROUPS;
    const first = reasons.find(code => groups.some(([codes]) => codes.includes(code)));
    const group = groups.find(([codes]) => codes.includes(first));
    const unconfirmed = !interruption && data.refillUnconfirmed;
    const reason = unconfirmed
      ? (pl ? 'wykryto dolanie, ale nikt nie potwierdził pełnego zbiornika' : it ? 'è stato rilevato un rabbocco, ma nessuno ha confermato che il serbatoio è pieno' : 'a refill was detected, but nobody confirmed the tank is full')
      : group ? group[pl ? 2 : it ? 3 : 1] : (pl ? 'części zużycia wody nie dało się policzyć' : it ? "una parte del consumo d'acqua non è stata conteggiata" : 'part of the water use could not be counted');
    const ts = Number(interruption?.ts);
    const since = !unconfirmed && Number.isFinite(ts) && ts > 0 ? this._haDateTime(ts, true) : null;
    const head = pl ? (since ? `Poziom wody nieznany od ${since}` : 'Poziom wody nieznany') : (it ? (since ? `Livello dell'acqua sconosciuto dal ${since}` : "Livello dell'acqua sconosciuto") : since ? `Water level unknown since ${since}` : 'Water level unknown');
    const action = unconfirmed
      ? (pl ? 'Jeśli zbiornik jest teraz pełny, naciśnij Dolano.' : it ? 'Se ora il serbatoio è pieno, premi Riempito.' : 'If the tank is full now, press Refilled.')
      : first === 'sequential_phase_unobserved'
        ? (pl ? 'Wybierz tryb jednoczesny (odkurzanie i mop razem) albo naciśnij Dolano po napełnieniu zbiornika.' : it ? 'Scegli la modalità simultanea (aspirazione e lavaggio insieme) oppure premi Riempito dopo aver riempito il serbatoio.' : 'Choose the simultaneous mode (vacuum and mop together) or press Refilled after filling the tank.')
      : (pl ? 'Po napełnieniu zbiornika naciśnij Dolano.' : it ? 'Dopo aver riempito il serbatoio, premi Riempito.' : 'After you fill the tank, press Refilled.');
    return `<p class="balance-unknown" role="status" data-balance-unknown="${_esc(unconfirmed ? 'refill_unconfirmed' : first || 'unknown')}">${_esc(`${head}: ${reason}. ${action}`)}</p>`;
  }

  _buildAccountingGuidance(data) {
    const box = (title, text, color = '#64748b') => `<div class="accounting-guidance" style="border-color:${color}"><b>${this._waterText(title)}</b><span>${this._waterText(text)}</span></div>`;
    if (data.stateReason === 'mop_signal_unbound') {
      return box('Mop signal needed.', 'This robot does not expose a signal that shows when it mops (mop attached, mop mode or water level). Map one in Settings \u2192 Signal mapping so water use can be estimated.', '#f59e0b');
    }
    if (data.stateReason === 'plumbed_supply_unmeasured') {
      return box('Water balance incomplete.', this._lang === 'pl' ? 'Zasilanie wodociągowe nie ma skończonego poziomu zbiornika. Podłącz licznik poboru, aby pokazać zmierzone zużycie.' : this._lang === 'it' ? "L'allacciamento alla rete idrica non ha un livello di serbatoio. Collega un contatore dell'acqua per vedere il consumo misurato." : 'A mains supply has no finite tank level. Connect a supply meter to show measured consumption.');
    }
    if (data.stateReason === 'accounting_incomplete') {
      if (data.lastUnmeasuredDockActivity && data.lastAccountingInterruption && data.lastUnmeasuredDockActivity.ts >= data.lastAccountingInterruption.ts) return box('Water balance incomplete.', this._lang === 'pl' ? 'Wykryto sygnał czynności stacji, ale brak pomiaru jej objętości. Bilans może być niepełny.' : this._lang === 'it' ? "È stata rilevata un'attività della base, ma il suo volume non è stato misurato. Il bilancio può essere incompleto." : 'A dock activity signal was observed, but its volume was not measured. The balance may be incomplete.', '#f59e0b');
      if ((data.lastAccountingInterruption?.reasons || []).includes('wet_exposure_unavailable')) return box('Water balance incomplete.', this._lang === 'pl' ? 'Brak wiarygodnej powierzchni, mokrego dystansu lub czasu dla tego odcinka.' : this._lang === 'it' ? 'Per questo intervallo non erano disponibili superficie, distanza bagnata o tempo affidabili.' : 'No reliable area, wet distance or time was available for this interval.', '#f59e0b');
      return box(this._waterText('Water balance incomplete.'), this._waterText('Consumption from available signals is still recorded. The recorded estimate may omit earlier usage, so remaining water is unknown. Refill the tracked tank to full and confirm to restore the balance.'), '#f59e0b');
    }
    if (!data.initialized && !['missing_area_rate','missing_time_rate','missing_wash_rate'].includes(data.stateReason)) {
      const capability = data.capability === 'manual_only'
        ? (this._lang === 'it' ? ' Solo manuale: aggiungi una calibrazione e conferma i rabbocchi a mano per mantenere la stima.' : ' Manual-only: add calibration and use manual refill to maintain the estimate.')
        : '';
      return box('Needs a refill baseline.', (this._lang === 'pl' ? `Pozostała i zużyta woda są nieznane, dopóki nie potwierdzisz pełnego śledzonego zbiornika przyciskiem Dolano.${data.capability === 'manual_only' ? ' Rozliczanie ręczne: dodaj kalibrację i potwierdzaj dolanie.' : ''}` : this._lang === 'it' ? `L'acqua rimasta e quella usata restano sconosciute finché non premi Riempito con il serbatoio monitorato pieno.${capability}` : `Water remaining and used are unknown until you press Refilled with a full tracked reservoir.${capability}`), '#f59e0b');
    }
    const blockedReasons = {
      water_anchor_reservoir_unverified: 'The water warning does not identify the tracked reservoir. Accounting is unchanged.',
      shortage_volume_unmeasured: 'Low-water threshold has no measured remaining volume. It cannot calibrate consumption.',
      accounting_context_changed: 'Model or accounting signals changed. A new sample baseline is being established.',
      vacuum_unavailable: 'The vacuum is missing or unavailable. Accounting is paused.',
      duration_unavailable: 'The configured duration signal is unavailable. No elapsed time is inferred.',
      real_sensor_unavailable: 'The authoritative volume sensor is unavailable. Estimates will not replace it.',
      real_sensor_reservoir_unverified: 'Confirm which reservoir the volume sensor measures.',
      real_sensor_unit_unknown: 'Volume sensor must publish mL or L.',
    };
    if (blockedReasons[data.stateReason]) return box('Accounting paused.', blockedReasons[data.stateReason], '#f59e0b');
    if (data.accountingSource === 'real_sensor') return box('Measured volume.', 'The configured sensor for this reservoir takes precedence over all estimates.');
    if (data.waterEmpty || data.waterLow || data.waterShortage || ['water_empty', 'water_low'].includes(data.stateReason)) return '';
    if (data.stateReason === 'missing_area_rate' || data.stateReason === 'missing_wash_rate' || data.stateReason === 'missing_time_rate') {
      return box('Missing rate.', 'Automatic estimate is paused until an applicable measured calibration rate is available.', '#f59e0b');
    }
    if (data.stateReason === 'area_unavailable' || data.stateReason === 'area_gap' || data.stateReason === 'status_unavailable') {
      return box('Unavailable signal.', 'Automatic estimate is waiting for a usable configured same-device status or area signal.', '#f59e0b');
    }
    if (data.accountingSource === 'whole_cycle' && !data.stateReason && data.consumptionResolution?.source === 'device_calibration') {
      return box('Physical whole-cycle calibration.', 'The completed session uses a confirmed local total-dose profile within its measured area range. It replaces that session’s floor and wash estimate. Training spread is not verified physical accuracy; see local measurement quality for independent validation.');
    }
    if (data.stateReason === 'whole_cycle_pending') {
      if (data.sessionActive === false) {
        return box('Usage recorded.', 'Recorded consumption is retained between mopping and mop-wash events. Accounting continues when supported water-use signals are observed.');
      }
      return box('Whole-cycle estimate pending.', 'A local total-dose profile can be qualified only after a complete session. Current usage is provisional; missing coverage or an area outside the measured range cannot use that profile.', '#f59e0b');
    }
    const active = Boolean(data.accountingSource && Number.isFinite(Number(data.accountingRate)) && Number(data.accountingRate) > 0 && !data.stateReason);
    const hasUncertainty = data.uncertaintyPercent != null && Number.isFinite(Number(data.uncertaintyPercent));
    const uncertainty = hasUncertainty
      ? (this._lang === 'pl' ? ' Wstępny szacunek; dokładniej po pierwszym dolaniu do pełna.' : this._lang === 'it' ? ' Stima iniziale; più precisa dopo il primo riempimento completo.' : ' Initial estimate; more accurate after the first refill to full.')
      : '';
    const samples = Math.max(0, Number(data.calibrationSamples) || 0);
    const accuracy = hasUncertainty ? (data.uncertaintySource === 'refills' && data.uncertaintyRefills >= 1 ? '' : uncertainty)
      + (this._lang === 'pl' ? ' Dokładność fizyczna nie jest potwierdzona.' : this._lang === 'it' ? ' La precisione fisica non è verificata.' : ' Physical accuracy is not verified.') : '';
    if (samples > 0) {
      const factor = Number.isFinite(Number(data.calibrationFactor)) ? Number(data.calibrationFactor) : 1;
      return box('Calibrated for this robot.', (this._lang === 'pl' ? `Kalibracja na ${samples} cyklach zbiornika (współczynnik ×${this._formatUi().number(factor, {maximumFractionDigits:2})}).${accuracy} Kolejne poprawne cykle pełnego zbiornika ulepszają szacunek automatycznie.` : this._lang === 'it' ? `Calibrato su ${samples} ${samples === 1 ? 'serbatoio vuoto' : 'serbatoi vuoti'} (correzione \u00D7${this._formatUi().number(factor, {maximumFractionDigits:2})}).${accuracy} I cicli completi da pieno a vuoto la affinano da soli.` : `Calibrated on ${samples} empty ${samples === 1 ? 'tank' : 'tanks'} (correction \u00D7${this._formatUi().number(factor, {maximumFractionDigits:2})}).${accuracy} Complete refill-to-empty cycles refine it automatically.`), '#22c55e');
    }
    if (data.estimateBasis) {
      const label = this._waterText(VWM_BASIS_LABEL[data.estimateBasis] || 'Labelled estimate');
      return box(active ? 'Estimating now.' : 'Estimated usage.', (this._lang === 'pl' ? `${_esc(label)}.${accuracy} Potwierdzony sygnał pustego śledzonego zbiornika może kalibrować szacunek; bez niego można dodać kalibrację z pomiaru.` : this._lang === 'it' ? `${_esc(label)}.${accuracy} Un segnale verificato di vuoto del serbatoio monitorato può calibrare questa stima; altrimenti aggiungi una calibrazione misurata.` : `${_esc(label)}.${accuracy} A verified empty signal for the tracked tank can calibrate this estimate; otherwise add a measured calibration.`), '#22c55e');
    }
    if (data.capability === 'manual_only' && active && data.accountingEvidence === 'user_calibration') {
      return box('Measured calibration active.', 'This manual-only model is currently accounting from your measured calibration and same-device signal.', '#22c55e');
    }
    if (data.capability === 'manual_only') {
      return box('Manual-only.', 'This model has capacity data but no published automatic usage telemetry. Add calibration and use manual refill to maintain the estimate.', '#f59e0b');
    }
    if (data.capability === 'automatic_estimate') {
      const activeSource = data.accountingSource === 'active_time'
        ? (this._lang === 'pl' ? `Zużycie jest szacowane z czasu aktywnego mopowania, ponieważ integracja nie podaje powierzchni.${uncertainty}` : this._lang === 'it' ? `Il consumo è stimato dal tempo di lavaggio attivo, perché questa integrazione non fornisce la superficie pulita.${uncertainty}` : `Usage is being estimated from active time while mopping because this integration does not expose cleaned area.${uncertainty}`)
        : (this._lang === 'pl' ? `Zużycie jest szacowane z wykrytych sygnałów trybu, intensywności, powierzchni i mycia mopów.${uncertainty}` : this._lang === 'it' ? `Il consumo è stimato dai segnali rilevati di modalità, intensità, superficie e lavaggio.${uncertainty}` : `Usage is being estimated from the discovered mode, intensity, area, and wash signals.${uncertainty}`);
      const recorded = Number.isFinite(Number(data.usedMl)) && Number(data.usedMl) > 0;
      return box(active ? 'Active automatic estimate.' : recorded ? this._waterText('Usage recorded.') : 'Automatic estimate ready.',
        active ? activeSource : recorded
          ? this._waterText('Recorded consumption is retained between mopping and mop-wash events. Accounting continues when supported water-use signals are observed.')
          : (this._lang === 'pl' ? `Rozliczanie rozpocznie się po rozpoznaniu obsługiwanego stanu mopowania.${uncertainty}` : this._lang === 'it' ? `Il conteggio inizierà quando arriverà uno stato di lavaggio supportato.${uncertainty}` : `Accounting will begin when a supported mopping status is observed.${uncertainty}`), '#22c55e');
    }
    return box('Accounting status unknown.', 'No authoritative usage capability was supplied by the integration.', '#64748b');
  }

  _physicalLearningRows(learning) {
    if (!learning || typeof learning !== 'object' || !learning.status) return [];
    const pl = this._lang === 'pl', it = this._lang === 'it';
    const labels = {
      active:['Aktywna','Active','Attivo'], provisional:['Wstępna','Provisional','Provvisorio'], unavailable:['Niedostępna','Unavailable','Non disponibile'],
      bound_reservoir_volume_sensor:['Czujnik objętości zbiornika','Reservoir volume sensor','Sensore di volume del serbatoio'], whole_session:['Cała sesja','Whole session','Sessione intera'],
      physical_model_selected:['Wybrano wyuczony model','Learned model selected','Modello appreso scelto'], physical_binding_removed_or_anchor_required:['Brak dawnego czujnika lub wymaganej kotwicy','Former sensor or required anchor missing','Manca il sensore precedente o il riferimento richiesto'],
      physical_binding_removed:['Usunięto przypisanie czujnika','Sensor binding removed','Collegamento del sensore rimosso'], physical_observation_in_progress:['Trwa obserwacja','Observation in progress','Osservazione in corso'],
      physical_start_boundary_unobserved:['Nie zaobserwowano początku sesji','Session start was not observed','Inizio della sessione non osservato'], physical_session_incomplete:['Niepełna sesja','Incomplete session','Sessione incompleta'],
      physical_observation_gap:['Przerwa w obserwacji','Observation gap',"Interruzione nell'osservazione"], physical_exposure_incomplete:['Niepełna ekspozycja','Incomplete exposure','Superficie osservata incompleta'],
      physical_exposure_unavailable:['Brak ekspozycji lub pomiaru','Exposure or measurement unavailable','Superficie o misura non disponibile'], physical_context_or_binding_changed:['Zmienił się kontekst lub czujnik','Context or sensor changed','Contesto o sensore cambiato'],
      physical_exposure_reset:['Zresetowano powierzchnię','Area counter reset','Contatore della superficie azzerato'], physical_exposure_anomaly:['Nietypowy przyrost powierzchni','Anomalous area change','Variazione anomala della superficie'],
      physical_refill_or_level_increase:['Dolanie lub wzrost poziomu','Refill or level increase','Rabbocco o aumento del livello'], physical_no_observed_draw_or_exposure:['Brak poboru lub powierzchni','No draw or area observed','Nessun consumo o superficie osservati'],
      physical_invalid_saved_observation:['Nieprawidłowy zapis obserwacji','Invalid saved observation','Osservazione salvata non valida'], physical_outlier_pending:['Odchylenie oczekuje potwierdzenia','Outlier awaiting confirmation','Valore anomalo in attesa di conferma'],
      physical_shift_confirmed:['Potwierdzono zmianę zużycia','Consumption change confirmed','Variazione del consumo confermata'], physical_sample_accepted:['Przyjęto próbkę','Sample accepted','Campione accettato'],
      vacuum_unavailable:['Robot niedostępny','Robot unavailable','Robot non disponibile'], real_sensor_unavailable:['Czujnik niedostępny','Sensor unavailable','Sensore non disponibile'],
      real_sensor_reservoir_unverified:['Niepotwierdzony zbiornik czujnika','Sensor reservoir not confirmed','Serbatoio del sensore non confermato'], real_sensor_unit_unknown:['Nieznana jednostka czujnika','Sensor unit unknown','Unità del sensore sconosciuta'],
      real_sensor_out_of_range:['Odczyt poza zakresem','Sensor value out of range',"Valore del sensore fuori dall'intervallo"], real_sensor_baseline:['Oczekiwanie na kolejny odczyt','Waiting for another reading',"In attesa di un'altra lettura"],
      real_sensor_refill_observed:['Wykryto dolanie','Refill detected','Rabbocco rilevato']
    };
    const label = code => labels[code]?.[pl ? 0 : it ? 2 : 1] || String(code || '');
    const rows = [[pl ? 'Nauka z pomiaru' : it ? 'Apprendimento dalla misura' : 'Learning from measurement', label(learning.status)]];
    for (const [key, title] of [['source',pl?'Źródło':it ? 'Origine' : 'Source'], ['scope',pl?'Zakres':it ? 'Ambito' : 'Scope'], ['reason',pl?'Przyczyna':it ? 'Motivo' : 'Reason']])
      if (learning[key]) rows.push([title, label(learning[key])]);
    for (const [key, title] of [['sample_count',pl?'Próbki':it ? 'Campioni' : 'Samples'], ['pending_count',pl?'Oczekujące próbki':it ? 'Campioni in attesa' : 'Pending samples']])
      if (typeof learning[key] === 'number' && Number.isFinite(learning[key])) rows.push([title, String(learning[key])]);
    const rate = learning.coefficient_ml_per_m2 ?? learning.coefficient;
    if (typeof rate === 'number' && Number.isFinite(rate)) rows.push([pl?'Zużycie na sesję':it ? 'Consumo della sessione' : 'Session consumption', `${this._formatUi().number(rate, {maximumFractionDigits:3})} ml/m²`]);
    return rows;
  }

  // Rows in the card's language; _buildDiagnostics also builds them once in
  // English (numbers and dates too) for the support report (5.16.1).
  _diagnosticRows(data) {
    const rows = [];
    const interruption = data.lastAccountingInterruption;
    if (interruption && typeof interruption === 'object') {
      rows.push(['Last accounting interruption', this._haDateTime(interruption.ts, true) || this._waterText('Time unavailable')]);
      rows.push(['Interruption reason codes', Array.isArray(interruption.reasons) ? interruption.reasons.join(', ') : this._waterText('Reason unavailable')]);
      const sample = interruption.area_observation;
      if (sample && typeof sample === 'object') {
        const finite = value => typeof value === 'number' && Number.isFinite(value);
        const number = value => this._formatUi().number(value, {maximumFractionDigits:3});
        if (finite(sample.raw_value)) rows.push(['Reported area', `${number(sample.raw_value)} ${typeof sample.unit === 'string' ? sample.unit.slice(0, 32) : 'm²'}`]);
        if (finite(sample.previous_m2) && finite(sample.current_m2)) rows.push(['Area at interruption', `${number(sample.previous_m2)} → ${number(sample.current_m2)} m²`]);
        if (finite(sample.delta_m2) && finite(sample.ceiling_m2)) rows.push(['Area change / limit', `${number(sample.delta_m2)} / ${number(sample.ceiling_m2)} m²`]);
        if (finite(sample.interval_seconds)) rows.push(['Observation interval', `${number(sample.interval_seconds)} s`]);
        if (typeof sample.version === 'string') rows.push(['VWM version at interruption', sample.version.slice(0, 32)]);
      }
      if (interruption.resolved_ts > 0) {
        const how = VWM_REFILL_SOURCE_LABEL[interruption.refill_source];
        rows.push(['Balance restored', `${this._haDateTime(interruption.resolved_ts, true) || this._waterText('Time unavailable')}${how ? ` (${this._waterText(how)})` : ''}`]);
      }
    }
    const actionLabels = {floor_mopping:'Recorded floor doses',mop_wash:'Recorded mop-wash doses',whole_cycle:'Recorded whole-cycle doses',real_sensor:'Recorded sensor doses'};
    for (const [action, amount] of Object.entries(data.cycleActionTotals || {})) {
      if (typeof amount === 'number' && Number.isFinite(amount) && amount >= 0) rows.push([actionLabels[action] || action, this._formatMl(amount)]);
    }
    if (Object.keys(data.cycleActionTotals || {}).length) rows.push(['Dose provenance', 'Recorded since this ledger started; nominal level anchors are separate. A measured profile is still a prediction for later sessions.']);
    for (const [name, level] of Object.entries(data.reservoirLevels || {})) {
      if (level && typeof level === 'object') rows.push([`${this._waterText('Physical')} ${name}`, level.volume_ml == null
        ? `${this._waterText('Unknown')}: ${level.reason || this._waterText('no measurement')}` : this._formatMl(level.volume_ml)]);
    }
    const balance = data.accountingV2;
    if (balance && typeof balance === 'object') {
      rows.push(['Physical transfer balance', balance.status === 'known' ? 'Measured event stream' : `${this._waterText('Unknown')}: ${balance.reason || this._waterText('source unavailable')}`]);
      if (balance.status === 'known') {
        if (balance.source_contract_id) rows.push(['Transfer source', balance.source_contract_id]);
        for (const [name, ml] of Object.entries(balance.balances_ml || {})) {
          if (typeof ml === 'number' && Number.isFinite(ml) && ml >= 0) rows.push([`${this._waterText('Balanced')} ${name}`, this._formatMl(ml)]);
        }
        for (const [label, ml] of [['External supply', balance.external_supply_ml], ['External drain', balance.external_drain_ml]]) {
          if (typeof ml === 'number' && Number.isFinite(ml) && ml >= 0) rows.push([label, this._formatMl(ml)]);
        }
      }
    }
    const resolved = data.consumptionResolution;
    const nominalActive = data.nominalTimeResolution?.status === 'active' && data.accountingEvidence === 'nominal_full_to_empty_time';
    if (nominalActive) {
      rows.push(['Consumption method', this._lang === 'pl' ? 'Nominalne zużycie całego zbiornika na aktywną minutę mopowania; obejmuje niewidoczną wodę stacji.' : this._lang === 'it' ? "Consumo nominale dell'intero serbatoio per minuto di lavaggio attivo; comprende l'acqua della base non osservata." : 'Nominal whole-tank depletion per active mopping minute; includes unobserved dock water.']);
      rows.push(['Evidence tier', this._lang === 'pl' ? 'Prywatny szacunek nominalny; dokładność fizyczna nieustalona.' : this._lang === 'it' ? 'Stima nominale privata; precisione fisica non stabilita.' : 'Private nominal estimate; physical accuracy not established.']);
    }
    const labelledEstimate = !nominalActive && Boolean(data.estimateBasis) && (!resolved || resolved.source === 'unknown');
    if (labelledEstimate) {
      rows.push(['Consumption method', 'Labelled estimate: cleaned area \u00D7 route/water level + dock washes']);
      rows.push(['Evidence tier', Number(data.calibrationSamples) > 0 ? 'Derived estimate, calibrated on this robot' : 'Derived estimate']);
    }
    if (resolved && typeof resolved === 'object' && !labelledEstimate && !nominalActive) {
      rows.push(['Consumption method', [resolved.source, resolved.method, resolved.reason].filter(Boolean).join(' / ')]);
      if (resolved.source === 'manufacturer_data') {
        rows.push(['Evidence tier', 'Manufacturer data — limited estimate; not used automatically']);
        if (resolved.label) rows.push(['Estimate label', resolved.label]);
        if (resolved.quantity?.value != null && resolved.quantity?.unit) rows.push(['Declared quantity', `${Number.isFinite(Number(resolved.quantity.value)) ? this._formatUi().number(Number(resolved.quantity.value)) : resolved.quantity.value} ${resolved.quantity.unit}`]);
        if (resolved.basis_ids?.length) rows.push(['Estimate basis', resolved.basis_ids.join(', ')]);
        if (resolved.limitations?.length) rows.push(['Estimate limitations', resolved.limitations.join('; ')]);
      } else if (resolved.source === 'verified_model' || resolved.source === 'device_calibration') {
        rows.push(['Evidence tier', resolved.source === 'device_calibration' ? 'Measured calibration' : 'Measured']);
      } else if (resolved.source === 'unknown') {
        rows.push(['Evidence tier', 'Unknown','Sconosciuto']);
      }
      if (resolved.profile_id) rows.push(['Consumption profile', resolved.profile_id]);
      if (resolved.dataset_version) rows.push(['Dataset version', resolved.dataset_version]);
      if (resolved.confidence) rows.push(['Consumption evidence', resolved.confidence]);
      if (resolved.validation?.max_error_ml != null) rows.push(['Observed holdout maximum error', `${this._formatMl(resolved.validation.max_error_ml)} (${this._lang === 'pl' ? 'to nie gwarantowana granica' : this._lang === 'it' ? 'non è un limite garantito' : 'not a guaranteed bound'})`]);
      else rows.push(['Independent accuracy', 'Not measured']);
      if (resolved.exposure_domain) rows.push(['Applicable exposure', `${resolved.exposure_domain.min}–${resolved.exposure_domain.max}; ${resolved.unit || ''}`]);
    }
    if (data.integrationAdapter) rows.push(['Integration adapter', data.integrationAdapter]);
    if (data.signalContractVersion != null) rows.push(['Signal contract', `v${data.signalContractVersion}`]);
    if (data.mopEvidenceRequired) rows.push(['Mop accounting gate', 'affirmative mop mode or attachment required']);
    if (data.profileKey) rows.push(['Profile', data.profileKey]);
    if (data.profileSource || data.profileConfidence) rows.push(['Resolution', [data.profileSource, data.profileConfidence].filter(Boolean).join(' / ')]);
    if (data.trackedReservoir || data.totalMl) rows.push(['Tracked reservoir', `${this._waterText(data.trackedReservoir || 'Not specified')}${data.totalMl ? ` (${this._formatMl(data.totalMl)})` : ''}`]);
    for (const [key, value] of Object.entries(data.reservoirsMl || {})) {
      if (value != null) rows.push([key, this._formatMl(value)]);
    }
    for (const [role, entity] of Object.entries(data.signals || {})) {
      if (entity) rows.push([role, entity]);
    }
    if (data.accountingSource || data.stateReason || data.accountingEvidence) rows.push(['Accounting', [data.accountingSource, data.accountingRate != null ? `rate ${data.accountingRate}` : null, data.stateReason, data.accountingEvidence].filter(Boolean).join(' / ')]);
    if (data.estimatedM2PerActiveMinute != null && Number.isFinite(Number(data.estimatedM2PerActiveMinute))) rows.push(['Active-time conversion', `${this._formatUi().number(Number(data.estimatedM2PerActiveMinute), {maximumFractionDigits:3})} m\u00B2/min`]);
    if (data.estimateBasis) rows.push(['Estimate basis', VWM_BASIS_LABEL[data.estimateBasis] || data.estimateBasis]);
    if (data.mopSystem) rows.push(['Mop system', String(data.mopSystem).replace(/_/g, ' ')]);
    if (data.uncertaintyPercent != null && Number.isFinite(Number(data.uncertaintyPercent))) rows.push(['Estimate uncertainty', `\u00B1${this._formatUi().number(Number(data.uncertaintyPercent), {maximumFractionDigits:1})}%`]);
    const bandSource = this._bandSourceDiagnostic(data);
    if (bandSource) rows.push(['Uncertainty from', bandSource]);
    const cs = data.consumptionSettings, pl = this._lang === 'pl', it = this._lang === 'it';
    const csName = k => (pl ? {water_level:'poziom wody',cleaning_mode:'tryb sprzątania',mop_route:'trasa mopowania',passes:'liczba przejazdów',wash_frequency:'częstotliwość mycia mopa',wash_mode:'tryb mycia mopa',carpet:'dywany',mop_drying:'suszenie mopa',tank_empty_signal:'sygnał pustego zbiornika'}
      : it ? {water_level:"livello dell'acqua",cleaning_mode:'modalità di pulizia',mop_route:'percorso di lavaggio',passes:'passaggi',wash_frequency:'frequenza di lavaggio dei panni',wash_mode:'modalità di lavaggio dei panni',carpet:'tappeti',mop_drying:'asciugatura dei panni',tank_empty_signal:'segnale di serbatoio vuoto'} : {water_level:'water level',cleaning_mode:'cleaning mode',mop_route:'mop route',passes:'passes',wash_frequency:'mop wash frequency',wash_mode:'mop wash mode',carpet:'carpets',mop_drying:'mop drying',tank_empty_signal:'empty-tank signal'})[k] || k;
    if (cs?.read?.length) rows.push(['Settings in the estimate', cs.read.map(csName).join(', ')]);
    if (cs?.unavailable?.length) rows.push(['Not reported by the integration', cs.unavailable.map(csName).join(', ')]);
    const tanks = (data.calibrationHistory || []).slice(0, 5);
    if (tanks.length) rows.push(['Last empty tanks', tanks.map(t => this._tankErrorText(t)).join(' · ')]);
    if (data.calibrationPending) rows.push(['Calibration check', 'An unusual tank result waits for the next tank to confirm it']);
    if (data.intensityUnmapped) rows.push(['Water level', `\u201C${data.intensityUnmapped}\u201D: this water level has no conversion factor, so the remaining water is unknown until the next refill. Choose a fixed water level or enter your own rate in Settings.`]);
    if (Number(data.bridgedGaps) > 0) rows.push(['Signal gaps bridged', String(Number(data.bridgedGaps))]);
    const refills = (data.refillHistory || []).slice(0, 5);
    if (refills.length) rows.push(['Recent refills', refills.map(r => {
      const how = VWM_REFILL_SOURCE_LABEL[r.source];
      return `${this._haDateTime(r.ts, true) || this._waterText('Time unavailable')}${how ? ` (${this._waterText(how)})` : ''}`;
    }).join(' · ')]);
    const userRateText = this._userRateCorrectionText(data);
    if (userRateText) rows.push([this._lang === 'pl' ? 'Twoja stawka i korekta' : this._lang === 'it' ? 'Il tuo consumo e la correzione' : 'Your rate and correction', userRateText]);
    else if (Number(data.calibrationSamples) > 0) {
      const samples = Number(data.calibrationSamples);
      const tanksText = this._formatUi().count(samples, this._lang === 'pl' ? {one:'zbiornik', few:'zbiorniki', many:'zbiorników', other:'zbiornika'} : this._lang === 'it' ? {one:'serbatoio', many:'serbatoi', other:'serbatoi'} : {one:'tank', other:'tanks'});
      rows.push(['Device calibration', `${tanksText} / ${this._lang === 'pl' ? 'korekta' : this._lang === 'it' ? 'correzione' : 'correction'} \u00D7${this._formatUi().number(Number(data.calibrationFactor || 1), {maximumFractionDigits:2})}`]);
    }
    if (data.waterAnchorSource || data.waterAnchorKind || data.waterAnchorConfidence) rows.push(['Water anchor', [data.waterAnchorSource, data.waterAnchorKind, data.waterAnchorConfidence].filter(Boolean).join(' / ')]);
    if ((data.tankLevel != null || data.dockTankLevel != null) && !data.tankSemanticsConfirmed) {
      const levels = [data.tankLevel, data.dockTankLevel].filter(value => value != null).map(value => Number.isFinite(Number(value)) ? `${this._formatUi().number(Number(value))}%` : String(value)).join(' / ');
      rows.push(['Tank percentages', this._lang === 'pl'
        ? `dostępne (${levels}); nieużywane automatycznie, dopóki model nie potwierdzi, który zbiornik (czysta czy brudna woda) opisują`
        : this._lang === 'it' ? `disponibili (${levels}); non usate automaticamente finché il modello non conferma quale serbatoio (acqua pulita o sporca) descrivono` : `available (${levels}); not used automatically until the model confirms which tank (clean or dirty water) they describe`]);
    }
    return rows;
  }

  _inEnglish(build) {
    const lang = this._lang, hass = this._hass;
    this._lang = 'en';
    this._hass = hass ? {...hass, language: 'en', locale: {...(hass.locale || {}), language: 'en', number_format: 'language', date_format: 'language'}} : hass;
    try { return build(); } finally { this._lang = lang; this._hass = hass; }
  }

  _buildDiagnostics(data) {
    const rows = this._diagnosticRows(data);
    if (!rows.length && !data.nominalTimeResolution && !data.physicalLearningResolution?.status) return '';
    const reportRows = this._inEnglish(() => this._diagnosticRows(data));
    const pl = this._lang === 'pl', it = this._lang === 'it';
    const signalRoles = new Set(Object.keys(data.signals || {}));
    const humanRows = [];
    let signalCount = 0;
    for (const [label, value] of rows) {
      if (signalRoles.has(label)) { signalCount += 1; continue; }
      humanRows.push(this._humanDiagnosticRow(label, value, data));
    }
    if (signalCount) {
      const where = humanRows.findIndex(([label]) => label === (pl ? 'Bilans wody' : it ? "Conteggio dell'acqua" : 'Water accounting'));
      const row = [pl ? 'Przypisane sygnały' : it ? 'Segnali assegnati' : 'Assigned signals', `${this._formatUi().count(signalCount, pl ? {one:'sygnał', few:'sygnały', many:'sygnałów', other:'sygnału'} : it ? {one:'segnale', many:'segnali', other:'segnali'} : {one:'signal', other:'signals'})}; ${pl ? 'encje w szczegółach zgłoszenia' : it ? 'entità nei dettagli per la segnalazione' : 'entities in reporting details'}`];
      if (where >= 0) humanRows.splice(where, 0, row); else humanRows.push(row);
    }
    humanRows.push(...this._physicalLearningRows(data.physicalLearningResolution));
    if (data.physicalLearningResolution?.status) reportRows.push(['physical_learning_resolution', JSON.stringify(data.physicalLearningResolution)]);
    const nominal = data.nominalTimeResolution;
    if (nominal && typeof nominal === 'object') {
      const count = Number.isFinite(Number(nominal.sample_count)) ? Math.max(0, Number(nominal.sample_count)) : 0;
      const stage = nominal.status === 'active' ? (pl ? 'Szacunek czasowy aktywny' : it ? 'Stima a tempo attiva' : 'Time estimate active')
        : nominal.status === 'provisional' ? (pl ? 'Wstępna nauka zużycia' : it ? 'Apprendimento provvisorio del consumo' : 'Provisional consumption learning')
        : (pl ? 'Oczekiwanie na pełny cykl zbiornika' : it ? 'In attesa di un ciclo completo del serbatoio' : 'Waiting for a complete tank cycle');
      const cycles = this._formatUi().count(count, pl ? {one:'cykl', few:'cykle', many:'cykli', other:'cyklu'} : it ? {one:'ciclo', many:'cicli', other:'cicli'} : {one:'cycle', other:'cycles'});
      humanRows.push([pl ? 'Nauka zużycia' : it ? 'Apprendimento del consumo' : 'Consumption learning', `${stage} · ${cycles}. ${pl ? 'Podstawa: nominalny czas od pełnego do pustego zbiornika. Dokładność nie została ustalona.' : it ? 'Base: tempo nominale da pieno a vuoto. La precisione non è stabilita.' : 'Basis: nominal full-to-empty time. Accuracy has not been established.'}`]);
      const rate = Number(nominal.usage_ml_per_active_minute);
      if (nominal.usage_ml_per_active_minute != null && Number.isFinite(rate) && rate > 0) humanRows.push([pl ? 'Nominalne zużycie w czasie' : it ? 'Consumo nominale nel tempo' : 'Nominal time consumption', `${this._formatUi().number(rate, {maximumFractionDigits:3})} ml/min · ${pl ? 'szacunek, nie pomiar objętości' : it ? 'stima, non una misura di volume' : 'estimate, not a volume measurement'}`]);
      const residual = Number(nominal.residual_assumed_percent);
      if (nominal.residual_assumed_percent != null && Number.isFinite(residual)) humanRows.push([pl ? 'Założona pozostałość przy sygnale pustego zbiornika' : it ? 'Residuo presunto al segnale di vuoto' : 'Assumed residual at empty-tank signal', `${this._formatUi().number(residual)}% · ${pl ? 'założenie, nie zmierzony poziom' : it ? 'ipotesi, non un livello misurato' : 'assumption, not a measured level'}`]);
      reportRows.push(['nominal_time_resolution', JSON.stringify(nominal)]);
    }
    return `<details class="diagnostics"><summary>${this._setupText().diagnostics}</summary><div class="diagnostics-grid">${humanRows.map(([label, value]) => `<span class="diagnostics-label">${_esc(label)}</span><span class="diagnostics-value">${_esc(value)}</span>`).join('')}</div>
      <details class="diagnostics-report"><summary>${pl ? 'Do zgłoszenia' : it ? 'Per la segnalazione' : 'For reporting'}</summary><pre id="vwm-diagnostic-report" tabindex="0" aria-label="${pl ? 'Szczegóły do zgłoszenia' : it ? 'Dettagli per la segnalazione' : 'Reporting details'}">${_esc(reportRows.map(([label,value]) => `${label}: ${value}`).join('\n'))}</pre><button type="button" id="vwm-copy-diagnostics">${pl ? 'Kopiuj' : it ? 'Copia' : 'Copy'}</button><span id="vwm-copy-status" role="status"></span></details></details>`;
  }

  _formatUi() { return createFormatUi.forHass(this._hass); }

  // Litres follow Home Assistant's number format; without one, the card language (5.17.0).
  _litreLocale() { return this._hass?.locale?.number_format && !['language', 'none'].includes(this._hass.locale.number_format) ? _vwmNumberLocale(this._hass, this._lang) : _vwmNumberLocale(null, this._hass ? (this._hass.locale?.language || this._hass.language || this._lang) : this._lang); }

  // A moment as Home Assistant's profile shows it (language, time zone,
  // 12/24-hour clock), without seconds; the one formatter of the card (5.16.1).
  _haDateTime(ts, short = false) {
    const time = typeof ts === 'string' && !/^\d+$/.test(ts) ? Date.parse(ts) : Number(ts);
    if (!Number.isFinite(time) || time <= 0) return null;
    return this._formatUi().dateTime(time, short);
  }

  _interruptionWords(reasons) {
    const pl = this._lang === 'pl', it = this._lang === 'it';
    const words = [];
    for (const code of (Array.isArray(reasons) ? reasons.map(String) : [])) {
      const group = VWM_INTERRUPTION_GROUPS.find(([codes]) => codes.includes(code));
      const phrase = group ? group[pl ? 2 : it ? 3 : 1] : (pl ? 'części zużycia wody nie dało się policzyć' : it ? "una parte del consumo d'acqua non è stata conteggiata" : 'part of the water use could not be counted');
      if (!words.includes(phrase)) words.push(phrase);
    }
    return words.join('; ');
  }

  // Vacuum-then-mop without a reported phase (5.16.1, #26): the level is a
  // labelled estimate with a wider band, never "unknown".
  _buildSequentialEstimateNote(device, data) {
    if (data.externalMode || !data.initialized || data.stateReason === 'accounting_incomplete') return '';
    const report = this._healthFor(device);
    const sequential = report?.estimate_method === 'sequential_phase_estimate'
      || (report?.estimate_method == null && data.sequentialEstimate);
    if (!sequential) return '';
    const pl = this._lang === 'pl', it = this._lang === 'it';
    const text = pl
      ? 'Tryb „najpierw odkurzanie, potem mop”: robot nie umył mopa między fazami, więc część powierzchni liczona jest szacunkowo jak mopowana — zakres jest szerszy.'
      : it ? "Modalità «prima aspirazione, poi lavaggio»: il robot non ha lavato il panno tra le due fasi, quindi una parte del pavimento è stimata come lavata; l'intervallo è più ampio." : 'Vacuum-then-mop mode: the robot did not wash its mop between the phases, so part of the floor is estimated as mopped — the range is wider.';
    return `<p class="sequential-estimate" role="note" data-sequential-estimate>${_esc(text)}</p>`;
  }

  _humanDiagnosticCode(value) {
    const pl = this._lang === 'pl', it = this._lang === 'it';
    const labels = {
      dock_clean:['Zbiornik czystej wody stacji','Station clean-water tank',"Serbatoio dell'acqua pulita della base"], dock_dirty:['Zbiornik brudnej wody stacji','Station dirty-water tank',"Serbatoio dell'acqua sporca della base"],
      robot_clean:['Zbiornik czystej wody robota','Robot clean-water tank',"Serbatoio dell'acqua pulita del robot"], robot_dirty:['Zbiornik brudnej wody robota','Robot dirty-water tank',"Serbatoio dell'acqua sporca del robot"], detergent:['Zbiornik detergentu','Detergent tank','Serbatoio del detergente'],
      volume_sensor_unbound:['Czujnik objętości nieprzypisany','Volume sensor not assigned','Sensore di volume non assegnato'], incomplete_context:['Brak pełnego kontekstu pomiaru','Measurement context incomplete','Contesto della misura incompleto'],
      unknown:['Nieznany','Unknown','Sconosciuto'], high:['Wysoka pewność dopasowania','High matching confidence','Riconoscimento molto affidabile'], medium:['Średnia pewność dopasowania','Medium matching confidence','Riconoscimento mediamente affidabile'], low:['Niska pewność dopasowania','Low matching confidence','Riconoscimento poco affidabile'],
      model_id:['Identyfikator modelu integracji','Integration model identifier',"Identificativo del modello nell'integrazione"], locked_override:['Zweryfikowane dopasowanie modelu','Reviewed model mapping','Corrispondenza del modello verificata'],
      verified_model:['Pomiar dla modelu','Model measurement','Misura per il modello'], device_calibration:['Kalibracja tego robota','This robot calibration','Calibrazione di questo robot'], real_sensor:['Czujnik objętości','Volume sensor','Sensore di volume'],
      manufacturer_data:['Dane producenta','Manufacturer data','Dati del produttore'], active_time:['Czas aktywnego mopowania','Active mopping time','Tempo di lavaggio attivo'], area:['Powierzchnia mopowania','Mopped area','Superficie lavata'],
      missing_area_rate:['Brak współczynnika zużycia dla powierzchni','Area consumption rate missing','Manca il consumo per superficie'], missing_time_rate:['Brak współczynnika zużycia dla czasu','Time consumption rate missing','Manca il consumo per tempo'],
      missing_wash_rate:['Brak dawki mycia mopów','Mop wash dose missing','Manca il consumo per il lavaggio dei panni'], accounting_incomplete:['Niepełny bilans wody','Water balance incomplete',"Bilancio dell'acqua incompleto"],
      stale_event_stream:['Nieaktualne zdarzenia pomiarowe','Measurement events are stale','Eventi di misura non aggiornati'], awaiting_refill:['Oczekiwanie na potwierdzenie pełnego zbiornika','Waiting for a full tank baseline','In attesa della conferma di serbatoio pieno'],
      labeled_estimate:['Szacunek opisany jako przybliżony','Labelled estimate','Stima dichiarata'], not_established:['Dokładność nieustalona','Accuracy not established','Precisione non stabilita'],
      floor_only:['Tylko mopowanie podłogi','Floor mopping only','Solo lavaggio del pavimento'], rotating_pads:['Mopy obrotowe','Rotating mop pads','Panni rotanti'], pad:['Nakładka mopująca','Mop pad','Panno'], roller:['Wałek mopujący','Roller mop','Rullo'],
    };
    return labels[value]?.[pl ? 0 : it ? 2 : 1] || (pl ? 'Szczegóły techniczne w bloku „Do zgłoszenia”' : it ? 'Dettagli tecnici in «Per la segnalazione»' : 'Technical details in “For reporting”');
  }

  _humanDiagnosticRow(label, value, data) {
    const pl = this._lang === 'pl', it = this._lang === 'it';
    const code = value => this._humanDiagnosticCode(String(value));
    const text = value => this._waterText(value);
    // Several codes without a label read the same; show that text once.
    const codes = values => [...new Set(values.filter(Boolean).map(code))].join(' · ');
    // Original translated prefix must also be recognized in PL.
    for (const [name, level] of Object.entries(data.reservoirLevels || {})) {
      if (label === `${text('Physical')} ${name}`) {
        const title = `${code(name)} · ${pl ? 'zmierzona objętość' : it ? 'volume misurato' : 'measured volume'}`;
        if (level?.volume_ml != null) return [title, this._formatMl(level.volume_ml)];
        if (level?.reason === 'volume_sensor_unbound') return [title, pl ? 'Brak pomiaru objętości. Stan zbiornika nie podaje ml; dostępny szacunek poziomu jest pokazywany osobno.' : it ? "Nessuna misura di volume. Lo stato del serbatoio non indica i ml; se disponibile, il livello stimato è mostrato a parte." : 'No volume measurement. Tank status does not report ml; an available estimated level is shown separately.'];
        return [title, code(level?.reason || 'unknown')];
      }
    }
    if (label.startsWith(text('Balanced') + ' ')) return [code(label.slice((text('Balanced')+' ').length)), value];
    if (label in (data.reservoirsMl || {})) return [code(label), value];
    const specific = {
      'Consumption method': [pl ? 'Metoda zużycia' : it ? 'Metodo di calcolo del consumo' : 'Consumption method', data.consumptionResolution && !(data.estimateBasis && data.consumptionResolution.source === 'unknown') ? [data.consumptionResolution.source,data.consumptionResolution.method,data.consumptionResolution.reason].filter(Boolean).map(code).join(' · ') : text(value)],
      'Resolution': [pl ? 'Dopasowanie modelu' : it ? 'Riconoscimento del modello' : 'Model matching', codes([data.profileSource,data.profileConfidence])],
      'Profile': [pl ? 'Model' : it ? 'Modello' : 'Model', pl ? 'Profil dopasowany; identyfikator w szczegółach zgłoszenia' : it ? 'Profilo riconosciuto; identificativo nei dettagli per la segnalazione' : 'Profile matched; identifier in reporting details'],
      'Consumption profile': [pl ? 'Profil zużycia' : it ? 'Profilo di consumo' : 'Consumption profile', pl ? 'Profil wybrany; identyfikator w szczegółach zgłoszenia' : it ? 'Profilo scelto; identificativo nei dettagli per la segnalazione' : 'Profile selected; identifier in reporting details'],
      'Accounting': [pl ? 'Bilans wody' : it ? "Conteggio dell'acqua" : 'Water accounting', codes([data.accountingSource,data.stateReason,data.accountingEvidence])],
      'Tracked reservoir': [pl ? 'Śledzony zbiornik' : it ? 'Serbatoio monitorato' : 'Tracked reservoir', `${data.trackedReservoir ? code(data.trackedReservoir) : text('Not specified')}${data.totalMl ? ' · '+this._formatMl(data.totalMl) : ''}`],
      'Interruption reason codes': [pl ? 'Przyczyna przerwania' : it ? "Motivo dell'interruzione" : 'Interruption reason', this._interruptionWords(data.lastAccountingInterruption?.reasons) || (pl ? 'Przyczyna niedostępna' : it ? 'Motivo non disponibile' : 'Reason unavailable')],
      'Physical transfer balance': [pl ? 'Bilans przepływu wody' : it ? 'Bilancio fisico dei trasferimenti' : 'Physical transfer balance', data.accountingV2?.status === 'known' ? text('Measured event stream') : code(data.accountingV2?.reason || 'unknown')],
      'Estimate basis': [text('Estimate basis'), text(VWM_BASIS_LABEL[data.estimateBasis] || 'Unknown')],
      'Estimate label': [text('Estimate label'), text(value)],
      'Water anchor': [pl ? 'Punkt odniesienia poziomu' : it ? "Riferimento del livello dell'acqua" : 'Water level baseline', codes([data.waterAnchorSource,data.waterAnchorKind,data.waterAnchorConfidence])],
      'Consumption evidence': [pl ? 'Pewność dowodów zużycia' : it ? 'Affidabilità dei dati di consumo' : 'Consumption evidence confidence', code(value)],
      'Transfer source': [pl ? 'Źródło przepływu' : it ? 'Origine del trasferimento' : 'Transfer source', pl ? 'Źródło przypisane; identyfikator w zgłoszeniu' : it ? 'Origine assegnata; identificativo nella segnalazione' : 'Source assigned; identifier in report'],
      'Integration adapter': [pl ? 'Połączenie z integracją' : it ? "Connessione dell'integrazione" : 'Integration connection', pl ? 'Adapter rozpoznany; nazwa w zgłoszeniu' : it ? 'Adattatore riconosciuto; nome nella segnalazione' : 'Adapter recognized; name in report'],
      'Mop system': [pl ? 'Rodzaj mopa' : it ? 'Sistema di lavaggio' : 'Mop system', code(data.mopSystem)],
      // The engine counts nothing for an unmapped level; the balance is incomplete until the next refill.
      ...(data.intensityUnmapped ? {'Water level': [pl ? 'Poziom wody' : it ? "Livello dell'acqua" : 'Water level', pl
        ? `\u201E${data.intensityUnmapped}\u201D: ten poziom wody nie ma przelicznika, więc pozostała woda jest nieznana do następnego dolania. Wybierz stały poziom wody albo wpisz własną stawkę w Ustawieniach.`
        : it ? `«${data.intensityUnmapped}»: per questo livello dell'acqua manca un fattore di conversione, quindi l'acqua rimasta non è nota fino al prossimo rabbocco. Scegli un livello fisso o inserisci il tuo consumo nelle Impostazioni.` : `\u201C${data.intensityUnmapped}\u201D: this water level has no conversion factor, so the remaining water is unknown until the next refill. Choose a fixed water level or enter your own rate in Settings.`]} : {}),
    };
    if (specific[label]) return specific[label];
    // Only code-shaped values are hidden. Numbers and bounded interruption evidence stay readable.
    const safe = /[a-z]+_[a-z]+/.test(String(value)) ? code(String(value)) : text(value);
    return [text(label), safe];
  }

  _formatMl(value) {
    let numeric = NaN;
    try { numeric = Number(value); } catch (err) {}
    return Number.isFinite(numeric) ? `${this._formatUi().number(numeric)} ml` : `${_asText(value)} ml`;
  }


  _buildDockSection(device, data) {
    const items = [];
    if (device.dock_clean_water_sensor) {
      const problem = data.dockCleanWaterProblem ?? data.dockCleanWaterFull;
      const value = data.dockCleanWaterState === 'empty' ? 'Empty'
        : data.dockCleanWaterState === 'missing' ? 'Not installed'
        : problem ? 'Out / not installed' : ['off', 'ok', 'normal', 'installed'].includes(data.dockCleanWaterState) ? 'No alert from this sensor' : 'Station signal unavailable';
      items.push({ label: _vwmIcon('water') + ' ' + this._waterText('Clean Water Box'), value, color: problem ? '#ef4444' : '#22c55e', icon: problem ? 'alert-outline' : 'check-circle-outline' });
    }
    if (device.dock_dirty_water_sensor) {
      const problem = data.dockDirtyWaterProblem ?? data.dockDirtyWaterFull;
      const value = data.dockDirtyWaterState === 'full' ? 'Full — empty it'
        : data.dockDirtyWaterState === 'missing' ? 'Not installed'
        : problem ? 'Full — empty it' : ['off', 'ok', 'normal', 'installed'].includes(data.dockDirtyWaterState) ? 'No alert from this sensor' : 'Station signal unavailable';
      items.push({ label: _vwmIcon('pail-outline') + ' ' + this._waterText('Dirty Water Box'), value, color: problem ? '#ef4444' : '#22c55e', icon: problem ? 'alarm-light-outline' : 'check-circle-outline' });
    }
    if (device.water_shortage_sensor) {
      items.push({ label: _vwmIcon('water-percent') + ' ' + this._waterText('Water Shortage'), value: data.waterShortage ? 'Station reports water shortage' : ['off', 'false', 'normal', 'ok'].includes(this._normaliseModelKey(this._getStateValue(device.water_shortage_sensor))) ? 'No alert from this sensor' : 'Station signal unavailable', color: data.waterShortage ? '#ef4444' : '#22c55e', icon: data.waterShortage ? 'alert-outline' : 'check-circle-outline' });
    }
    if (device.mop_attached_sensor) {
      items.push({ label: _vwmIcon('broom') + ' ' + this._waterText('Mop Pad'), value: data.mopAttached ? (data.mopDrying ? 'Drying...' : 'Attached') : 'Detached', color: data.mopAttached ? (data.mopDrying ? '#f59e0b' : '#22c55e') : '#6b7280', icon: data.mopAttached ? (data.mopDrying ? 'weather-windy' : 'check-circle-outline') : 'close-circle-outline' });
    }
    if (items.length === 0) return '';
    const problem = data.waterEmpty || data.waterLow || data.waterShortage || data.dockCleanWaterProblem || data.dockDirtyWaterProblem;
    return `<details class="section-block dock-status" ${problem ? 'open' : ''}><summary class="section-title">${_vwmIcon('home-outline')} ${this._waterText('Dock Status')} · ${this._waterText(problem ? 'Station needs attention' : 'No station alert')}</summary>
      ${items.map(item => `<div class="dock-row"><span class="row-label">${item.label}</span><span class="dock-val" style="color:${item.color}">${item.icon ? _vwmIcon(item.icon) : ''} ${this._waterText(item.value)}</span></div>`).join('')}
    </details>`;
  }

  // ── TAB: MAINTENANCE ───────────────────────────────────────────────────────

  _buildCustomMeasurements(device, data) {
    const customCalibration = this._customCalibrationFor(device) || {};
    const effectiveCalibrationData = this._effectiveCustomCalibration(device);
    const reservoirRows = Object.entries(data.reservoirsMl || {})
      .filter(([, value]) => value != null)
      .map(([name, value]) => `<span>${_esc(name)}: <b>${_esc(this._formatMl(value))}</b></span>`)
      .join(' · ');
    const reservoirLabel = data.trackedReservoir ? (this._lang === 'pl' ? `${this._waterText('capacity')} ${_asText(data.trackedReservoir).replace(/_/g, ' ')}` : this._lang === 'it' ? `${this._waterText('capacity')} ${_asText(data.trackedReservoir).replace(/_/g, ' ')}` : `${_asText(data.trackedReservoir).replace(/_/g, ' ')} capacity`) : this._waterText('Tracked reservoir capacity');
    const effectiveCalibration = `<div style="margin:0 0 12px;padding:10px 12px;background:var(--vwm-overlay-light,rgba(0,0,0,0.04));border-radius:8px;font-size:12px;line-height:1.5"><b>${this._waterText("Effective")} ${_esc(reservoirLabel)}:</b> ${data.totalMl ? _esc(this._formatMl(data.totalMl)) : this._waterText('unknown')}${data.trackedReservoir ? ` (${_esc(data.trackedReservoir)})` : ''}<br><b>${this._waterText("Effective calibration layers:")}</b> ${this._waterText("default → resolved profile → device")} (${_esc(effectiveCalibrationData.tracked_capacity_ml || this._waterText("no device capacity override"))})<br><b>${this._waterText("Estimate evidence:")}</b> ${_esc(data.accountingEvidence || data.evidence || this._waterText('not available'))}<br>${reservoirRows ? `<b>${this._waterText("Distinct reservoirs:")}</b> ${reservoirRows}` : ''}</div>`;
    const savedModeRows = Object.entries(customCalibration.usage_ml_per_m2 || customCalibration.water_per_m2 || {});
    const calibrationModeRows = [
      ...savedModeRows,
      ...Array.from({ length: Math.max(0, 3 - savedModeRows.length) }, () => ['', '']),
    ].map(([name, value]) => `
      <div style="display:flex;gap:4px;align-items:center;flex-wrap:wrap;min-width:0">
        <input type="text" value="${_esc(String(name))}" placeholder="${this._waterText('e.g.')} standard" style="flex:1;min-width:80px;padding:4px 6px;border:1px solid var(--bento-border);border-radius:4px;background:var(--bento-bg);color:var(--bento-text);font-size:12px" class="vwm-mode-name" aria-label="${_esc(this._waterText("Mopping mode name"))}">
        <input type="number" min="0.1" step="0.1" value="${_esc(value === '' ? '' : String(value))}" placeholder="ml/m\u00B2" style="width:70px;padding:4px 6px;border:1px solid var(--bento-border);border-radius:4px;background:var(--bento-bg);color:var(--bento-text);font-size:12px" class="vwm-mode-val" aria-label="${_esc(this._waterText("Measured ml per square metre"))}">
      </div>`).join('');
    return `        <div class="section-block">
          <button type="button" class="section-title" aria-expanded="false" aria-controls="vwm-custom-calibration-body" style="cursor:pointer;background:transparent;border:0;color:inherit;text-align:left" onclick="const open=this.nextElementSibling.style.display==='none';this.nextElementSibling.style.display=open?'block':'none';this.setAttribute('aria-expanded',String(open))">
            ${_vwmIcon('cog-outline')} ${this._waterText("Your measurements (optional)")} <span style="font-size:12px;color:var(--bento-text-muted);font-weight:400">${this._waterText("click to expand")}</span>
          </button>
          <div id="vwm-custom-calibration-body" style="display:none;margin-top:8px">
            ${effectiveCalibration}
            <div style="font-size:12px;color:var(--bento-text-secondary);margin-bottom:10px;line-height:1.5">
              ${this._waterText("With supported refill and empty-tank signals, calibration learns during normal cleaning. You do not need to test each mode. The measurements below are optional overrides.")}
            </div>
            <p>${this._waterText("Use measured water loss for this reservoir and mode. A whole-cycle dock measurement includes washes: do not also enter a wash dose for that same water. Capacity and advertised floor coverage are not consumption measurements. The scope applies only to rates you enter here; changing the tank size restarts this robot's learned correction.")}</p>
            <label>${this._waterText("Calibration measurement scope")}
              <select id="vwm-custom-scope" style="width:100%;max-width:100%;min-width:0;background:var(--bento-bg);color:var(--bento-text);padding:8px;border:1px solid var(--bento-border);border-radius:6px">
                <option value="whole_cycle" ${(customCalibration.calibration_scope || (device && device.calibration_scope)) === 'whole_cycle' ? 'selected' : ''}>${this._waterText("Whole cycle (includes dock washes)")}</option>
                <option value="floor_only" ${(customCalibration.calibration_scope || (device && device.calibration_scope)) !== 'whole_cycle' ? 'selected' : ''}>${this._waterText("Floor only (dock washes measured separately)")}</option>
              </select>
            </label>
            <label>${this._waterText("Measured water use (ml/active minute)")}
              <input type="number" id="vwm-custom-minute-rate" min="0.001" step="any" value="${_esc(String(customCalibration.usage_ml_per_active_minute?.default || ''))}">
            </label>
            <div id="vwm-custom-form" style="display:grid;grid-template-columns:1fr 1fr;gap:8px">
              <label style="font-size:12px;color:var(--bento-text-secondary)">
                ${_esc(reservoirLabel)} (ml)
                <input type="number" id="vwm-custom-tank" min="1" step="1" value="${_esc(String(customCalibration.tracked_capacity_ml || customCalibration.tank_ml || ''))}" placeholder="${this._waterText('e.g.')} 3000" style="width:100%;padding:6px 8px;border:1px solid var(--bento-border);border-radius:6px;background:var(--bento-bg);color:var(--bento-text);font-size:12px;margin-top:2px">
              </label>
              <label style="font-size:12px;color:var(--bento-text-secondary)">
                ${this._waterText("Robot tank (ml)")}
                <input type="number" id="vwm-custom-robot-tank" min="1" step="1" value="${_esc(String(customCalibration.robot_tank_ml || ''))}" placeholder="${this._waterText('e.g.')} 350" style="width:100%;padding:6px 8px;border:1px solid var(--bento-border);border-radius:6px;background:var(--bento-bg);color:var(--bento-text);font-size:12px;margin-top:2px">
              </label>
              <label style="font-size:12px;color:var(--bento-text-secondary)">
                ${this._waterText("Mop washing (ml/cycle)")}
                <input type="number" id="vwm-custom-wash" min="1" step="1" value="${_esc(String(customCalibration.wash_volume_ml || customCalibration.mop_wash_ml || ''))}" placeholder="${this._waterText('e.g.')} 150" style="width:100%;padding:6px 8px;border:1px solid var(--bento-border);border-radius:6px;background:var(--bento-bg);color:var(--bento-text);font-size:12px;margin-top:2px">
              </label>
              <label style="font-size:12px;color:var(--bento-text-secondary)">
                ${this._waterText("Coverage / charge (m²)")}
                <input type="number" id="vwm-custom-area" min="1" step="1" value="${_esc(String(customCalibration.avg_area_per_charge || ''))}" placeholder="${this._waterText('e.g.')} 250" style="width:100%;padding:6px 8px;border:1px solid var(--bento-border);border-radius:6px;background:var(--bento-bg);color:var(--bento-text);font-size:12px;margin-top:2px">
              </label>
              <label style="font-size:12px;color:var(--bento-text-secondary)">
                ${this._waterText("Remaining water at low-water alert (%)")}
                <input type="number" id="vwm-custom-low-water" min="0" max="50" step="1" value="${_esc(String(customCalibration.low_water_anchor_remaining_percent ?? ''))}" placeholder="10" style="width:100%;padding:6px 8px;border:1px solid var(--bento-border);border-radius:6px;background:var(--bento-bg);color:var(--bento-text);font-size:12px;margin-top:2px">
              </label>

            </div>
            <div style="margin-top:10px">
              <div style="font-size:12px;color:var(--bento-text-secondary);margin-bottom:6px">${this._waterText("Mopping modes — mode name and ml/m² usage:")}</div>
              <div id="vwm-custom-modes" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:6px">
                ${calibrationModeRows}
              </div>
              <div style="margin-top:6px;text-align:right">
                <button onclick="this.getRootNode().host._addCustomMode()" style="padding:4px 10px;border:1px solid var(--bento-border);border-radius:4px;background:var(--bento-card);color:var(--bento-text-secondary);font-size:12px;cursor:pointer">${this._waterText("+ Add mode")}</button>
              </div>
            </div>
            <div style="margin-top:12px;display:flex;gap:8px">
              <button id="vwm-custom-save" onclick="this.getRootNode().host._saveCustomCalibration()" style="flex:1;padding:8px 16px;border:none;border-radius:8px;background:#3b82f6;color:white;font-weight:600;font-size:12px;cursor:pointer">${_vwmIcon('content-save-outline')} ${this._waterText("Save")}</button>
              <button onclick="this.getRootNode().host._clearCustomCalibration()" style="padding:8px 16px;border:1px solid var(--bento-border);border-radius:8px;background:var(--bento-card);color:var(--bento-text-secondary);font-size:12px;cursor:pointer">${_vwmIcon('delete-outline')} ${this._waterText("Clear")}</button>
            </div>
            <div id="vwm-custom-status" role="status" aria-live="polite" style="min-height:18px;margin-top:6px;font-size:12px;color:var(--bento-text-secondary)"></div>
          </div>
        </div>
        <div class="section-block" style="text-align:center;padding:16px">
          <div style="font-size:12px;color:var(--bento-text-secondary);margin-bottom:8px">
            ${this._waterText("Missing your robot or have more accurate data?")}
          </div>
          <a href="https://github.com/MacSiem/ha-vacuum-water-monitor/issues/new?title=Calibration+data+for+[MODEL]&body=Model:%0ATank+ml:%0AWater+per+m2:%0AMop+wash+ml:%0ASource:%0A" target="_blank" rel="noopener" style="display:inline-flex;align-items:center;gap:6px;padding:8px 20px;border-radius:8px;background:#24292e;color:white;font-size:12px;font-weight:600;text-decoration:none;cursor:pointer">
            <svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor"><path fill-rule="evenodd" d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z"/></svg>
            ${this._waterText("Report data or correction on GitHub")}
          </a>
          <div style="margin-top:6px;font-size:12px;color:var(--bento-text-muted)">
            ${this._waterText("Model details link to their sources. Water usage is an estimate unless a physical water sensor measures it.")}
          </div>
        </div>
`;
  }

  _buildMaintenanceTab(device, data) {
    // Known default max lifespans (hours) per consumable type.
    // These match Roborock factory defaults; other brands vary but are similar order-of-magnitude.
    // The HA sensor may expose a `max` attribute — we prefer that when available.
    const CON_MAX_H = {
      main_brush:    300,
      side_brush:    200,
      filter:        150,
      sensor:         30,
      dock_brush:    300,
      dock_strainer: 200,
    };

    // Helper: resolve life % remaining for a consumable.
    // Tries sensor's own `max` attribute first, then falls back to CON_MAX_H default.
    const _lifePct = (sensorKey, hours) => {
      if (hours === null || isNaN(hours)) return null;
      const sensorField = {
        main_brush:    device.main_brush_sensor,
        side_brush:    device.side_brush_sensor,
        filter:        device.filter_time_sensor,
        sensor:        device.sensor_dirty_sensor,
        dock_brush:    device.dock_brush_sensor,
        dock_strainer: device.dock_strainer_sensor,
      }[sensorKey];
      const attrMax = sensorField ? this._getAttr(sensorField, 'max') : null;
      const maxH = (attrMax !== null && !isNaN(parseFloat(attrMax)) && parseFloat(attrMax) > 0)
        ? parseFloat(attrMax)
        : (CON_MAX_H[sensorKey] || 200);
      if (hours <= 0) return 0;
      return Math.min(100, Math.max(0, (hours / maxH) * 100));
    };

    // Bar color based on life % remaining: GREEN >50%, AMBER 20-50%, RED <=20%
    const _lifePctColor = (pct) => {
      if (pct === null) return '#6b7280';
      if (pct > 50) return '#22c55e';
      if (pct > 20) return '#f59e0b';
      return '#ef4444';
    };

    // HA consumables from sensors
    const haItems = [
      { label: _vwmIcon('broom') + ' ' + this._waterText("Main Brush"), hours: data.mainBrushH, key: 'main_brush' },
      { label: _vwmIcon('brush') + ' ' + this._waterText("Side Brush"), hours: data.sideBrushH, key: 'side_brush' },
      { label: _vwmIcon('magnify') + ' ' + this._waterText('Filter'), hours: data.filterH, key: 'filter' },
      { label: _vwmIcon('water') + ' ' + this._waterText("Sensor Cleaning"), hours: data.sensorH, key: 'sensor' },
      { label: _vwmIcon('refresh') + ' ' + this._waterText("Dock Brush"), hours: data.dockBrushH, key: 'dock_brush' },
      { label: _vwmIcon('link-variant') + ' ' + this._waterText("Dock Strainer"), hours: data.dockStrainerH, key: 'dock_strainer' },
    ].filter(i => i.hours !== null);

    const haRows = haItems.map(item => {
      const pct = _lifePct(item.key, item.hours);
      if (pct === null) return '';
      const barColor = _lifePctColor(pct);
      const hoursDisp = this._hoursToDisplay(item.hours);
      const pctLabel = Math.round(pct) + '%';
      const hoursLabel = hoursDisp ? hoursDisp.text : '';
      const valLabel = hoursLabel ? `${pctLabel} · ${hoursLabel}` : pctLabel;
      return `<div class="consumable-row">
        <span class="con-label">${item.label}</span>
        <div class="con-bar-wrap"><div class="con-bar"><div class="con-bar-fill" style="background:${barColor};opacity:0.85;width:${pct.toFixed(1)}%"></div></div></div>
        <span class="con-val con-val-wide" style="color:${barColor}">${valLabel}</span>
      </div>`;
    }).join('');
    // Custom maintenance items from HA Store
    const now = Date.now();
    const customRows = this._maintenanceItems.map((item, idx) => {
      const daysSince = item.lastDone ? Math.max(0, Math.floor((now - item.lastDone) / 86400000)) : null;
      const daysLeft = item.intervalDays && daysSince !== null ? item.intervalDays - daysSince : null;
      const cap = n => (Math.abs(n) > 36500 ? '36\u00A0500+' : String(n));
      let color = '#22c55e', statusText = 'OK';
      if (daysLeft !== null) {
        if (daysLeft < 0) { color = '#ef4444'; statusText = this._lang === 'pl' ? `${cap(Math.abs(daysLeft))} dni po terminie` : this._lang === 'it' ? `in ritardo di ${cap(Math.abs(daysLeft))} g` : `${cap(Math.abs(daysLeft))}d overdue`; }
        else if (daysLeft < 7) { color = '#f59e0b'; statusText = this._lang === 'pl' ? `Pozostało dni: ${cap(daysLeft)}` : this._lang === 'it' ? `tra ${cap(daysLeft)} g` : `${cap(daysLeft)}d left`; }
        else { statusText = this._lang === 'pl' ? `Pozostało dni: ${cap(daysLeft)}` : this._lang === 'it' ? `tra ${cap(daysLeft)} g` : `${cap(daysLeft)}d left`; }
      } else if (daysSince !== null) {
        statusText = this._lang === 'pl' ? `${cap(daysSince)} dni temu` : this._lang === 'it' ? `${cap(daysSince)} g fa` : `${cap(daysSince)}d ago`;
        color = '#6b7280';
      }
      return `<div class="custom-maint-row" data-idx="${idx}">
        <span class="con-label">${_vwmEmojiIcon(this._sanitize(item.icon || '\uD83D\uDD27'))} ${_esc(this._sanitize(item.name))}</span>
        <span class="con-val" style="color:${color}">${statusText}</span>
        <button class="maint-done-btn" data-idx="${idx}" title="${_esc(this._waterText("Mark as done today"))}">${_vwmIcon('check-circle-outline')}</button>
        <button class="maint-del-btn" data-idx="${idx}" title="${_esc(this._waterText("Delete"))}">${_vwmIcon('delete-outline')}</button>
      </div>`;
    }).join('');

    return `
      <div class="tab-content">
        ${haRows ? `<div class="section-block"><div class="section-title">${_vwmIcon('timer-outline')} ${this._waterText("HA Consumables")}</div>${haRows}</div>` : ''}
        ${haItems.length === 0 && this._maintenanceItems.length === 0 ? `<div class="empty-state">${this._waterText("No maintenance data available. Add your own items below.")}</div>` : ''}
        ${this._maintenanceItems.length > 0 ? `<div class="section-block"><div class="section-title">${_vwmIcon('clipboard-text-outline')} ${this._waterText("Custom Maintenance")}</div>${customRows}</div>` : ''}
        <div class="section-block">
          <div class="section-title">${_vwmIcon('plus')} ${this._waterText("Add Maintenance Item")}</div>
          <div class="add-maint-form">
            <input class="maint-input" id="maint-name" aria-label="${_esc(this._waterText("Name (e.g. Clean sensors)"))}" placeholder="${_esc(this._waterText("Name (e.g. Clean sensors)"))}" type="text"/>
            <input class="maint-input maint-days" id="maint-days" aria-label="${_esc(this._waterText("Every N days"))}" placeholder="${_esc(this._waterText("Every N days"))}" type="number" min="1" max="365"/>
            <select class="maint-input maint-icon" id="maint-icon" aria-label="${_esc(this._waterText("Maintenance icon"))}">
              <option value="\uD83D\uDD27">${this._waterText("Wrench")}</option>
              <option value="\uD83E\uDDF9">${this._waterText("Brush")}</option>
              <option value="\uD83D\uDCA7">${this._waterText("Water")}</option>
              <option value="\uD83D\uDD0D">${this._waterText("Filter")}</option>
              <option value="\uD83D\uDCCB">${this._waterText("Task")}</option>
              <option value="\uD83E\uDEA3">${this._waterText("Container")}</option>
            </select>
            <button class="maint-add-btn">${_vwmIcon('plus')} ${this._waterText("Add")}</button>
          </div>
        </div>

      </div>`;
  }

  // ── TAB: HISTORY ───────────────────────────────────────────────────────────

  _buildPrivateMeasurements(device) {
    const rawCycles = this._serverState?.tank_states?.[device?.vacuum_entity]?.automatic_sessions;
    const recordedCycles = Array.isArray(rawCycles) ? rawCycles.filter(s => s && typeof s === 'object' && Number.isFinite(s.ts)) : [];
    const contributionForm = `<details class="section-block contribution-form">
      <summary class="section-title">${this._waterText("Optional measurements and contribution drafts")}</summary>
      ${this._buildMeasurementPlan(device)}
      ${this._buildLocalMeasurementSummary(device)}
      <p>${this._waterText("Normal water tracking does not require these measurements. Use them only if you want to provide independently measured data.")}</p>
      <p>${this._waterText("Select a recorded cycle. Optionally enter the water measured to refill the same reservoir to its starting level and your measurement resolution. Review the draft before downloading; nothing is uploaded.")}</p>
      <label>${this._waterText("Recorded cycle")} <select id="cal-cycle" class="maint-input" ${recordedCycles.length ? '' : 'disabled'}>
        ${recordedCycles.slice(0, 50).map((s, i) => `<option value="${rawCycles.indexOf(s)}" data-cycle-ts="${Number(s.ts)}">${this._waterText("Cycle")} ${i + 1} — ${_esc(this._haDateTime(s.ts) || this._waterText('Time unavailable'))}</option>`).join('')}
      </select></label>
      <label>${this._waterText("Measured refill (ml)")} <input id="cal-observed" class="maint-input" type="number" min="0" step="any" /></label>
      <label>${this._waterText("Measurement resolution (ml)")} <input id="cal-resolution" class="maint-input" type="number" min="0" step="any" /></label>
      <div class="section-title">${this._waterText("Private measured calibration")}</div>
      <p id="cal-readiness">${_esc(this._measurementReadiness(recordedCycles[0]))}</p>
      <p>${this._waterText("Save a full-to-full refill for this device. Three distinct complete cycles with the same historical settings fit a whole-cycle dose per m². Independent validation cycles never change that fit. Partial cycles, missing context and changed settings cannot be used.")}</p>
      <label>${this._waterText("Instrument")} <select id="cal-instrument" class="maint-input"><option value="graduated_jug">${this._waterText("Graduated jug")}</option><option value="scale_water">${this._waterText("Scale (water, converted to ml)")}</option><option value="flow_meter">${this._waterText("Flow meter")}</option></select></label>
      <label>${this._waterText("Sample purpose")} <select id="cal-purpose" class="maint-input"><option value="training">${this._waterText("Training")}</option><option value="validation">${this._waterText("Independent validation")}</option></select></label>
      <label><span><input type="checkbox" id="cal-boundaries" /> ${this._waterText("Same full reservoir level before and after; no intermediate refill or unmeasured transfer")}</span></label>
      <label><span><input type="checkbox" id="cal-uninterrupted" /> ${this._waterText("Complete cycle observed from zero area, with unchanged settings and no interruption")}</span></label>
      <button type="button" id="cal-save" class="maint-add-btn" ${recordedCycles.length ? '' : 'disabled'}>${this._waterText("Save private measurement")}</button>
      <div id="cal-local-status" role="status" aria-live="polite">${this._localMeasurementStatus && this._localMeasurementStatus.owner === device?.vacuum_entity ? _esc(this._localMeasurementStatus.text) : ''}</div>
    </details>`;

    return contributionForm;
  }

  _requestWaterHistory(device) {
    const vacuum = device?.vacuum_entity;
    if (this.preview || !this._serverReady || !vacuum || !this._featureAllowed('water','read',device) || !this._hass) return;
    const sensor = Object.values(this._hass.states || {}).find(s => s.entity_id?.startsWith('sensor.') && s.attributes?.vacuum_entity === vacuum && s.attributes?.unit_of_measurement === '%' && Object.hasOwn(s.attributes,'remaining_ml'));
    const key = sensor?.entity_id;
    if (!key) { this._waterHistory = {vacuum,status:'unavailable'}; return; }
    const cached = this._waterHistory;
    if (cached?.vacuum === vacuum && cached?.sensor === key && Date.now()-cached.at < 300000) return;
    const now=Date.now(), epoch=this._accessEpoch;
    const pending=this._waterHistory={vacuum,sensor:key,status:'loading',at:now};
    this._hass.callWS({type:'history/history_during_period',entity_ids:[key],start_time:new Date(now-30*86400000).toISOString(),end_time:new Date(now).toISOString(),significant_changes_only:false,minimal_response:false}).then(result=>{
      if (epoch !== this._accessEpoch || this._waterHistory !== pending) return;
      const raw=Array.isArray(result?.[key]) ? result[key] : [];
      // HA history websocket returns compressed `s`/`lc`/`lu` states, with
      // timestamps in seconds, even when minimal_response is false. Keep the
      // long-form representation too for older clients and fixtures.
      const points=raw.map(record=>{
        const stamp=record.lc ?? record.lu ?? record.last_changed ?? record.last_updated;
        const ts=typeof stamp==='number' ? stamp*1000 : Date.parse(stamp);
        const state=record.s ?? record.state;
        const value=(typeof state==='string' && state.trim()!=='' && !['unknown','unavailable'].includes(state)) || typeof state==='number' ? Number(state) : null;
        return {ts,value};
      }).filter(point=>Number.isFinite(point.ts)).map(point=>({...point,value:Number.isFinite(point.value)&&point.value>=0&&point.value<=100?point.value:null})).sort((a,b)=>a.ts-b.ts);
      this._waterHistory={vacuum,sensor:key,status:'ready',at:now,points};
      this._lastHtml=''; this._render({preserveDraft:true});
    }).catch(()=>{if(epoch!==this._accessEpoch || this._waterHistory!==pending)return;this._waterHistory={vacuum,sensor:key,status:'error',at:now};this._lastHtml='';this._render({preserveDraft:true});});
  }

  // Display bounds (5.17.0): a stored value beyond these is not a real session and shows as unknown.
  _sessionNumber(value, max = Infinity) {
    if (value === null || value === undefined || (typeof value === 'string' && !value.trim())) return null;
    if (typeof value !== 'number' && typeof value !== 'string') return null;
    if (typeof value === 'string' && !/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(value.trim())) return null;
    const parsed=Number(value);
    return Number.isFinite(parsed) && parsed>=0 && parsed<=max ? parsed : null;
  }

  _sessionWater(value) { return this._sessionNumber(value, 1e6); }
  _sessionArea(value) { return this._sessionNumber(value, 1e5); }

  _buildWaterHistory(device, data, sessions) {
    this._requestWaterHistory(device);
    // Normalize only the presentation copy. Old manual strings remain intact
    // in Store and adding a new session must not rewrite historical records.
    sessions=sessions.map(session=>({...session,water:this._sessionWater(session.water)}));
    const pl=this._lang==='pl', it = this._lang==='it', h=this._waterHistory?.vacuum===device?.vacuum_entity?this._waterHistory:null;
    const label=(en,pol,ita)=>pl?pol:it ? ita : en;
    const time=ts=>this._haDateTime(ts,true)||'';
    const points=h?.points || [], now=Date.now(), first=now-30*86400000;
    const forecast=this._supplyPresentation(device,data), days=forecast.report?.supply?.days_left;
    const showBand=forecast.known && forecast.band!==null && Number(forecast.report?.supply?.basis_runs||0)>=3 && typeof days==='number' && Number.isFinite(days) && days>=0;
    const forecastStart=showBand ? now+Math.max(0,days*(1-forecast.band))*86400000 : null;
    const forecastEnd=showBand ? now+days*(1+forecast.band)*86400000 : null;
    const last=showBand?Math.max(now+1,forecastEnd):now;
    const x=ts=>Math.max(0,Math.min(100,(ts-first)/(last-first)*100)), y=v=>100-v;
    const bandLabel=showBand ? label('Estimated empty interval','Szacowany przedział opróżnienia','Periodo stimato di svuotamento')+': '+time(forecastStart)+' – '+time(forecastEnd) : '';
    const band=showBand?(forecastStart===forecastEnd
      ? `<line data-r6-band-point data-chart-tip="${_esc(bandLabel)}" x1="${x(forecastStart)}" x2="${x(forecastStart)}" y1="0" y2="100" stroke="var(--primary-color,#0284c7)" stroke-dasharray="1 2" tabindex="0"><title>${_esc(bandLabel)}</title></line>`
      : `<rect data-chart-tip="${_esc(bandLabel)}" x="${x(forecastStart)}" y="0" width="${x(forecastEnd)-x(forecastStart)}" height="100" fill="var(--primary-color,#0284c7)" opacity=".12" tabindex="0"><title>${_esc(bandLabel)}</title></rect>`):'';
    let path='', previous=null;
    for(const p of points){if(p.value===null){previous=null;continue;} const px=x(p.ts),py=y(p.value); path+=previous?` H ${px} V ${py}`:` M ${px} ${py}`;previous=p;}
    const refills=(data.refillHistory||[]).filter(r=>Number.isFinite(r.ts)&&r.ts>=first&&r.ts<=last);
    const pct=v=>`${this._formatUi().number(v,{maximumFractionDigits:1})}%`;
    const rows=points.map(p=>`<tr><td>${_esc(time(p.ts))}</td><td>${p.value===null?label('Unknown','Nieznany','Sconosciuto'):_esc(pct(p.value))}</td></tr>`).join('');
    const dots=points.filter(p=>p.value!==null).map(p=>`<circle cx="${x(p.ts)}" cy="${y(p.value)}" r="1" fill="var(--primary-color,#0284c7)" tabindex="0" data-chart-tip="${_esc(time(p.ts)+' · '+pct(p.value))}"><title>${_esc(time(p.ts)+' · '+pct(p.value))}</title></circle>`).join('');
    const refillRows=refills.map(r=>`<tr><td>${_esc(time(r.ts))}</td><td>${label('Refilled','Dolano','Riempito')}</td></tr>`).join('');
    const marks=refills.map(r=>`<line x1="${x(r.ts)}" x2="${x(r.ts)}" y1="0" y2="100" stroke="var(--warning-color,#b45309)" stroke-dasharray="2 2" tabindex="0" data-chart-tip="${_esc(label('Refilled','Dolano','Riempito')+' · '+time(r.ts))}"><title>${_esc(label('Refilled','Dolano','Riempito')+' · '+time(r.ts))}</title></line>`).join('');
    const valid=sessions.filter(s=>typeof s.water==='number'&&Number.isFinite(s.water)&&s.water>=0);
    const max=Math.max(1,...valid.map(s=>s.water));
    const evidence=s=>s.water==null ? label('Unknown','Nieznany','Sconosciuto') : s.evidence==='labeled_estimate' ? label('Labelled estimate','Szacunek oznaczony','Stima dichiarata') : s.type==='automatic' ? label('Recorded','Zapisano','Registrato') : label('Manual entry','Wpis ręczny','Voce manuale');
    const quantity=s=>typeof s.water==='number'&&Number.isFinite(s.water)&&s.water>=0
      ? `${s.evidence==='labeled_estimate'?'~':''}${this._formatUi().number(s.water)} ml` : label('Unknown','Nieznany','Sconosciuto');
    const tip=s=>`${time(s.ts)} · ${quantity(s)} · ${evidence(s)}`;
    const bars=valid.map(s=>`<div class="r6-session-bar"><span>${_esc(time(s.ts))}</span><div tabindex="0" data-r6-session-evidence="${_esc(s.evidence||'recorded')}" data-chart-tip="${_esc(tip(s))}" aria-label="${_esc(tip(s))}" title="${_esc(tip(s))}"><i style="width:${s.water/max*100}%"></i></div><span>${_esc(quantity(s))} · ${_esc(evidence(s))}</span></div>`).join('');
    const sessionRows=sessions.map(s=>`<tr><td>${_esc(time(s.ts))}</td><td>${_esc(quantity(s))} · ${_esc(evidence(s))}</td></tr>`).join('');
    // Compare complete single-context automatic sessions of the same method,
    // context and area. Coverage here is complete session exposure, not hours
    // or a claim that every calendar-period run was recorded.
    const complete=valid.filter(s=>s.type==='automatic'&&s.accounting_valid===true&&s.exposure_complete===true&&s.context&&s.segments===1&&typeof s.area==='number'&&s.area>0&&s.method);
    const latest=complete[0], comparable=latest?complete.slice(1).filter(s=>JSON.stringify(s.context)===JSON.stringify(latest.context)&&s.method===latest.method&&s.evidence===latest.evidence&&Math.abs(s.area-latest.area)/latest.area<=0.1):[];
    const average=comparable.length ? comparable.reduce((a,s)=>a+s.water,0)/comparable.length : null;
    const percent=average!==null && comparable.length>=3 && valid.length===sessions.length && complete.length===sessions.length && comparable.length===complete.length-1 && average>0 ? (latest.water-average)/average*100 : null;
    const compare=average!==null ? `${_esc(evidence(latest))} · ${label('Latest comparable session','Ostatnia porównywalna sesja','Ultima sessione confrontabile')}: ${_esc(this._formatUi().number(latest.water))} ml · ${label('mean of','średnia z','media di')} ${comparable.length} (${label('complete exposure, same context and method, area within 10%','pełne pokrycie sesji, ten sam kontekst i metoda, powierzchnia ±10%','sessione completa, stesso contesto e metodo, superficie ±10%')}): ${_esc(this._formatUi().number(average,{maximumFractionDigits:1}))} ml · ${latest.water-average>=0?'+':''}${_esc(this._formatUi().number(latest.water-average,{maximumFractionDigits:1}))} ml ${percent===null ? label('No percentage: insufficient complete sessions.','Bez procentu: za mało pełnych sesji.','Nessuna percentuale: troppo poche sessioni complete.') : `(${percent>=0?'+':''}${_esc(this._formatUi().number(percent,{maximumFractionDigits:1}))}%)`}` : label('No comparison — incomplete comparable data.','Brak porównania — niepełne porównywalne dane.','Nessun confronto: dati confrontabili incompleti.');
    // Calendar-local days, including only the same elapsed part of the last
    // day in the previous period. DST changes do not assume 24-hour days.
    const local=new Intl.DateTimeFormat('en-CA',{timeZone:this._hass?.config?.time_zone||undefined,year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'});
    const localPart=ts=>{const p=Object.fromEntries(local.formatToParts(new Date(ts)).map(v=>[v.type,v.value]));return {day:Date.UTC(+p.year,+p.month-1,+p.day)/86400000,second:+p.hour*3600 + +p.minute*60 + +p.second};};
    const today=localPart(now), currentPeriod=[], previousPeriod=[];
    for(const session of sessions){const p=localPart(session.ts),delta=today.day-p.day;if(delta>=0&&delta<7)currentPeriod.push(session);else if(delta>=7&&delta<14&&(delta!==7||p.second<=today.second))previousPeriod.push(session);}
    const reference=currentPeriod.find(s=>complete.includes(s));
    const comparablePeriod=arr=>reference?arr.filter(s=>complete.includes(s)&&JSON.stringify(s.context)===JSON.stringify(reference.context)&&s.method===reference.method&&s.evidence===reference.evidence&&Math.abs(s.area-reference.area)/reference.area<=0.1):[];
    const cur=comparablePeriod(currentPeriod), prev=comparablePeriod(previousPeriod);
    const coverage=arr=>arr.length?comparablePeriod(arr).length/arr.length:0;
    const prevMean=prev.length?prev.reduce((sum,s)=>sum+s.water,0)/prev.length:null;
    const curMean=cur.length?cur.reduce((sum,s)=>sum+s.water,0)/cur.length:null;
    const periodReady=curMean!==null&&prevMean!==null&&coverage(currentPeriod)>=0.9&&coverage(previousPeriod)>=0.9;
    const periodDelta=periodReady?curMean-prevMean:null, periodPercent=periodReady&&prevMean>0?periodDelta/prevMean*100:null;
    const periodText=periodReady?`${_esc(evidence(reference))} · ${label('Comparable recorded sessions, current 7 local days vs previous 7 at the same local time','Porównywalne zapisane sesje, bieżące 7 dni lokalnych vs poprzednie 7 do tej samej godziny','Sessioni registrate confrontabili: ultimi 7 giorni locali rispetto ai 7 precedenti alla stessa ora')}: ${_esc(this._formatUi().number(curMean,{maximumFractionDigits:1}))} / ${_esc(this._formatUi().number(prevMean,{maximumFractionDigits:1}))} ml · ${periodDelta>=0?'+':''}${_esc(this._formatUi().number(periodDelta,{maximumFractionDigits:1}))} ml${periodPercent===null?'':` (${periodPercent>=0?'+':''}${_esc(this._formatUi().number(periodPercent,{maximumFractionDigits:1}))}%)`} · ${Math.round(coverage(currentPeriod)*100)}% / ${Math.round(coverage(previousPeriod)*100)}% ${label('of recorded sessions complete','zapisanych sesji pełnych','delle sessioni registrate complete')}`:label('No period comparison — incomplete or incomparable recorded sessions.','Brak porównania okresów — niepełne lub nieporównywalne zapisane sesje.','Nessun confronto tra periodi: sessioni registrate incomplete o non confrontabili.');
    const status=h?.status==='loading'?label('Loading history…','Ładowanie historii…','Caricamento della cronologia…'):h?.status==='error'?label('Could not load history.','Nie udało się wczytać historii.','Impossibile caricare la cronologia.'):label('No recorded water-level history.','Brak zapisanej historii poziomu wody.',"Nessuna cronologia del livello dell'acqua.");
    const tips=[...points.map(p=>`${time(p.ts)} · ${p.value===null?label('Unknown','Nieznany','Sconosciuto'):pct(p.value)}`),...refills.map(r=>`${label('Refilled','Dolano','Riempito')} · ${time(r.ts)}`),...(showBand?[bandLabel]:[])];
    const draw=Boolean(path || refills.length || showBand);
    return `<section class="section-block r6-history"><h3>${label('Water history','Historia wody',"Cronologia dell'acqua")}</h3><p>${label('Source: HA Recorder, last 30 days, local time. Gaps are unknown.','Źródło: HA Recorder, ostatnie 30 dni, czas lokalny. Luki są nieznane.','Origine: HA Recorder, ultimi 30 giorni, ora locale. Gli intervalli vuoti sono sconosciuti.')}</p>
      ${!path?`<p role="status">${status}</p>${h?.status==='error'?`<button type="button" data-history-retry>${label('Retry','Spróbuj ponownie','Riprova')}</button>`:''}`:''}
      ${draw?`<div data-r6-chart><svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label="${label('Water level (%)','Poziom wody (%)',"Livello dell'acqua (%)")}">${band}<path d="${path}" fill="none" stroke="var(--primary-color,#0284c7)" vector-effect="non-scaling-stroke"/>${marks}${dots}</svg>
      <div class="r6-chart-axis"><span>${_esc(time(first))}</span><span>${_esc(time(last))}</span></div><p>${label('Level (%)','Poziom (%)','Livello (%)')}${refills.length?' · '+label('Refill','Dolanie','Rabbocco'):''}${showBand?' · '+_esc(bandLabel):''}</p>
      <label>${label('Inspect chart point','Sprawdź punkt wykresu','Controlla un punto del grafico')} <select data-chart-selector><option value="">${label('Select…','Wybierz…','Scegli…')}</option>${tips.map(t=>`<option value="${_esc(t)}">${_esc(t)}</option>`).join('')}</select></label><p data-chart-tooltip role="status" aria-live="polite"></p></div>`:''}
      ${points.length||refills.length||showBand?`<details><summary>${label('Data','Dane','Dati')}</summary><table><thead><tr><th>${label('Time','Czas','Ora')}</th><th>%</th></tr></thead><tbody>${rows}${refillRows}${showBand?`<tr><td>${_esc(time(forecastStart))} – ${_esc(time(forecastEnd))}</td><td>${_esc(bandLabel)}</td></tr>`:''}</tbody></table></details>`:''}
      <h3>${label('Water per session','Woda na sesję','Acqua per sessione')}</h3>${bars||`<p>${label('No measured session water.','Brak zapisanej ilości wody na sesję.',"Nessuna quantità d'acqua registrata per sessione.")}</p>`}<details><summary>${label('Data','Dane','Dati')}</summary><table data-r6-session-data><tbody>${sessionRows}</tbody></table></details><p>${compare}</p><p>${periodText}</p><p>${label('Room-level water is unavailable unless the producer records measured room boundaries.','Woda na pokój jest niedostępna, dopóki producent nie zapisuje zmierzonych granic pokoi.',"L'acqua per stanza non è disponibile, a meno che il produttore non registri i confini misurati delle stanze.")}</p></section>`;
  }

  // Never a negative age (5.17.0): a moment in the future shows as today, or as its date when it is more than a day ahead.
  _sessionAgeLabel(daysAgo, ts) {
    if (daysAgo < 0) return daysAgo < -1 ? (this._haDateTime(ts, true) || this._waterText('Today')) : this._waterText('Today');
    return daysAgo === 0 ? this._waterText('Today') : daysAgo === 1 ? this._waterText('Yesterday') : (this._lang === 'pl' ? daysAgo + ' dni temu' : this._lang === 'it' ? daysAgo + ' g fa' : daysAgo + 'd ago');
  }

  _calendarDaysAgo(ts) {
    const format = new Intl.DateTimeFormat('en-CA', {timeZone:this._hass?.config?.time_zone || undefined,year:'numeric',month:'2-digit',day:'2-digit'});
    const day = value => { const parts=Object.fromEntries(format.formatToParts(new Date(value)).map(p=>[p.type,p.value])); return Date.UTC(Number(parts.year),Number(parts.month)-1,Number(parts.day)); };
    return Math.floor((day(Date.now())-day(ts))/86400000);
  }

  _buildHistoryTab(device, data) {
    const sessions = this._getSessionsFromStorage(device);

    // Show current session stats if cleaning
    let currentSession = '';
    if (data.isCleaning && data.areaCleaned) {
      currentSession = `<div class="current-session-card">
        <div class="cs-title">${_vwmIcon('refresh')} ${this._waterText("Current session")}</div>
        <div class="cs-row"><span>${_vwmIcon('map-outline')} ${this._waterText("Area cleaned")}</span><span>${data.areaCleaned != null ? this._formatUi().number(Number(data.areaCleaned), {minimumFractionDigits:1,maximumFractionDigits:1}) : '--'} m\u00B2</span></div>
        ${typeof data.sessionMl === 'number' && Number.isFinite(data.sessionMl) && data.sessionMl >= 0 ? `<div class="cs-row"><span>${_vwmIcon('water')} ${this._waterText("Water used")}</span><span>${_esc(this._formatMl(data.sessionMl))}</span></div>` : ''}
        ${data.durationSec ? `<div class="cs-row"><span>${_vwmIcon('timer-outline')} ${this._waterText("Duration")}</span><span>${this._formatDuration(data.durationSec)}</span></div>` : ''}
      </div>`;
    }

    // Last session from HA sensors
    let lastSessionHtml = '';
    if (data.lastCleanEnd && data.lastCleanEnd !== 'unknown') {
      const endDate = new Date(data.lastCleanEnd);
      const daysAgo = this._calendarDaysAgo(endDate.getTime());
      const label = this._sessionAgeLabel(daysAgo, endDate.getTime());
      lastSessionHtml = `<div class="session-row">
        <div class="session-date">${label} <span class="session-time">${this._formatUi().clock(endDate.getTime())}</span></div>
        <div class="session-stats">
          ${data.areaCleaned ? `<span class="session-stat">${_vwmIcon('map-outline')} ${data.areaCleaned != null ? this._formatUi().number(Number(data.areaCleaned), {maximumFractionDigits:0}) : '--'}\u00A0m\u00B2</span>` : ''}
          ${data.durationSec ? `<span class="session-stat">${_vwmIcon('timer-outline')} ${this._formatDuration(data.durationSec)}</span>` : ''}
        </div>
      </div>`;
    }

    // Manual sessions from HA Store
    const manualRows = sessions.slice(0, 10).map(s => {
      const water=this._sessionWater(s.water), area=this._sessionArea(s.area);
      const d = new Date(s.ts);
      const daysAgo = this._calendarDaysAgo(s.ts);
      const label = this._sessionAgeLabel(daysAgo, s.ts);
      return `<div class="session-row">
        <div class="session-date">${label} <span class="session-time">${this._formatUi().clock(d.getTime())}</span></div>
        <div class="session-stats">
          ${area !== null ? `<span class="session-stat">${_vwmIcon('map-outline')} ${this._formatUi().number(area)}\u00A0m\u00B2</span>` : ''}
          ${water !== null ? `<span class="session-stat" title="${s.evidence === 'labeled_estimate' ? this._waterText('Labelled estimate') : s.type === 'automatic' ? this._waterText('Recorded') : (this._lang==='pl'?'Wpis ręczny':this._lang==='it' ? 'Voce manuale' : 'Manual entry')}">${_vwmIcon('water')} ${s.evidence === 'labeled_estimate' ? '~' : ''}${_esc(this._formatMl(water).replace(/ (?=ml$)/, '\u00A0'))}</span>` : ''}
          ${s.duration && !(Number.isFinite(Number(s.duration)) && (Number(s.duration) < 0 || Number(s.duration) > 10080)) ? `<span class="session-stat">${_vwmIcon('timer-outline')} ${_esc(Number.isFinite(Number(s.duration)) ? this._formatUi().number(Number(s.duration))+'\u00A0min' : s.duration)}</span>` : ''}
        </div>
      </div>`;
    }).join('');

    const noHistory = !lastSessionHtml && !manualRows && !data.isCleaning;

    return `
      <div class="tab-content">
        ${this._buildStatsTab(this._getDevices())}
        ${this._buildWaterHistory(device, data, sessions)}
        ${currentSession}
        ${lastSessionHtml ? `<div class="section-block"><div class="section-title">${_vwmIcon('calendar-month-outline')} ${this._waterText("Last Session (HA)")}</div>${lastSessionHtml}</div>` : ''}
        ${manualRows ? `<div class="section-block"><div class="section-title">${_vwmIcon('chart-bar')} ${this._waterText("Logged Sessions")}</div>${manualRows}</div>` : ''}
        ${noHistory ? `<div class="empty-state">${this._waterText("No session history available. Start a cleaning to record sessions.")}</div>` : ''}
        <div class="section-block">
          <div class="section-title">${_vwmIcon('pencil-outline')} ${this._waterText("Log Manual Session")}</div>
          <div class="add-maint-form" data-history-owner="${_esc(device.vacuum_entity || '')}">
            <input class="maint-input" id="hist-area" aria-label="${_esc(this._waterText("Area m²"))}" placeholder="${_esc(this._waterText("Area m²"))}" type="number" min="0"/>
            <input class="maint-input maint-days" id="hist-water" aria-label="${_esc(this._waterText("Water ml"))}" placeholder="${_esc(this._waterText("Water ml"))}" type="number" min="0"/>
            <input class="maint-input maint-days" id="hist-duration" aria-label="${_esc(this._waterText("Duration (e.g. 45m)"))}" placeholder="${_esc(this._waterText("Duration (e.g. 45m)"))}" type="text"/>
            <button class="maint-add-btn" id="hist-log-btn">${_vwmIcon('plus')} ${this._waterText("Log")}</button>
          </div>
        </div>
      </div>`;
  }

  // "1 sprzątanie / 2 sprzątania / 5 sprzątań", "1 session / 2 sessions" (5.16.1).
  _sessionsWord(value) {
    const pl = this._lang === 'pl', it = this._lang === 'it';
    const form = new Intl.PluralRules(pl ? 'pl' : it ? 'it' : 'en').select(Number(value) || 0);
    const forms = pl ? {one:'sprzątanie', few:'sprzątania', many:'sprzątań', other:'sprzątania'} : it ? {one:'sessione', many:'sessioni', other:'sessioni'} : {one:'session', other:'sessions'};
    return forms[form] || forms.other;
  }

  _getSessionsFromStorage(device) {
    const key = (device && (device.vacuum_entity || device.name)) || 'default';
    const sessions = ((this._serverState.settings || {}).sessions || {})[key];
    const rawAutomatic = this._serverState?.tank_states?.[device?.vacuum_entity]?.automatic_sessions;
    const automatic = Array.isArray(rawAutomatic) ? rawAutomatic : [];
    return [...(Array.isArray(sessions) ? sessions : []), ...automatic]
      .filter(s => s && typeof s === 'object' && Number.isFinite(s.ts)).sort((a,b) => b.ts-a.ts);
  }

  _measurementReadiness(session) {
    if (!session || typeof session !== 'object') return this._waterText("No recorded cycle available.");
    const missing = [];
    const labels = {"model_id": "Model identifier", "sku": "Retail variant", "dock_variant": "Dock variant", "firmware": "Firmware", "integration_id": "Integration", "integration_version": "Integration version", "reservoir": "Reservoir", "action": "Action", "mop_mode": "Mop mode", "water_level": "Water level", "route": "Route", "passes": "Passes", "wash_mode": "Mop wash mode", "wash_frequency": "Mop wash frequency", "wash_temperature": "Mop wash temperature", "adaptive_mode": "Adaptive mode", "detergent_mode": "Detergent mode", "cleaning_mode": "Cleaning mode", "task_scope": "Task scope", "suction_level": "Suction level", "carpet_policy": "Carpet policy"};
    const ctx = session.context;
    if (!ctx || typeof ctx !== 'object') missing.push(this._waterText("historical context"));
    else {
      for (const key of ['model_id','sku','dock_variant','firmware','integration_id','integration_version','reservoir','action']) {
        if (!ctx[key] || ['unknown','unavailable'].includes(ctx[key])) missing.push(this._waterText(labels[key]));
      }
      for (const key of ['mop_mode','water_level','route','passes','wash_mode','wash_frequency','wash_temperature','adaptive_mode','detergent_mode','cleaning_mode','task_scope','suction_level','carpet_policy']) {
        if (!ctx.settings?.[key] || ['unknown','unavailable'].includes(ctx.settings[key])) missing.push(this._waterText(labels[key]));
      }
    }
    if (!session.exposure_complete || session.segments !== 1) missing.push(this._waterText("complete single-context cycle"));
    if (!(Number.isFinite(session.area) && session.area > 0)) missing.push(this._waterText("measured area"));
    return missing.length ? `${this._waterText("Not ready for fitting:")} ${missing.join(', ')}. ${this._waterText("Current settings cannot fill historical gaps.")}`
      : this._waterText("Historical context and complete area are recorded. Confirm the physical measurement boundaries below.");
  }

  async _saveLocalMeasurement(device) {
    const sr = this.shadowRoot;
    const status = sr.getElementById('cal-local-status');
    const button = sr.getElementById('cal-save');
    const rawVolume = sr.getElementById('cal-observed')?.value;
    const rawResolution = sr.getElementById('cal-resolution')?.value;
    const volume = Number(rawVolume), resolution = Number(rawResolution);
    if (!rawVolume || !rawResolution || !Number.isFinite(volume) || !Number.isFinite(resolution) ||
        volume <= 0 || resolution <= 0 || resolution >= volume ||
        !sr.getElementById('cal-boundaries')?.checked || !sr.getElementById('cal-uninterrupted')?.checked) {
      if (status) status.textContent = this._waterText("Enter measured ml and resolution, then confirm both measurement boundaries.");
      return false;
    }
    if (button?.disabled) return false;
    if (button) button.disabled = true;
    const generation = this._localMeasurementGeneration || 0;
    const request = {type:'ha_vacuum_water_monitor/save_measurement', vacuum_entity:device.vacuum_entity,
      session_index:Number(sr.getElementById('cal-cycle')?.value),
      session_ts:Number(sr.getElementById('cal-cycle')?.selectedOptions[0]?.dataset.cycleTs),
      measurement:{observed_ml:volume,resolution_ml:resolution,
        instrument:sr.getElementById('cal-instrument')?.value,
        purpose:sr.getElementById('cal-purpose')?.value,boundaries_confirmed:true,uninterrupted:true}};
    try {
      const result = await this._hass.callWS(request);
      if (result?.saved !== true || (result.sample_count != null && (!Number.isInteger(result.sample_count) || result.sample_count < 1))) throw new Error('Invalid measurement acknowledgement');
      if (generation !== (this._localMeasurementGeneration || 0) || this._selectedDevice()?.vacuum_entity !== device.vacuum_entity) return true;
      let message;
      if (result.bindings_refreshed === false) {
        this._bindingRefreshState = 'failed';
        message = this._bindingRefreshMessage();
      } else {
        message = result.sample_count == null ? this._waterText("Saved privately.") : result.calibration
          ? `${this._waterText("Saved privately.")} ${result.sample_count} ${this._waterText("sample(s)")}; ${this._waterText("device calibration available within its measured area range. Independent accuracy remains separate.")}`
          : `${this._waterText("Saved privately.")} ${result.sample_count} ${this._waterText("sample(s)")} ${this._waterText("for these settings; at least three distinct training cycles are needed.")}`;
      }
      this._localMeasurementStatus = {owner: device.vacuum_entity, text: message};
      if (result.bindings_refreshed === false) this._render({preserveDraft:true});
      const current = sr.getElementById('cal-local-status');
      if (current) current.textContent = message;
      return true;
    } catch (_) {
      if (generation === (this._localMeasurementGeneration || 0) && this._selectedDevice()?.vacuum_entity === device.vacuum_entity) {
        const message = this._waterText("Could not save. Check complete historical context, measurement boundaries, duplicate cycle and connection.");
        this._localMeasurementStatus = {owner: device.vacuum_entity, text: message};
        const current = sr.getElementById('cal-local-status'); if (current) current.textContent = message;
      }
      return false;
    } finally {
      if (sr.getElementById('cal-save') === button && button) button.disabled = false;
    }
  }

  _measurementFields() {
    return {sku:'Retail variant',dock_variant:'Dock variant',firmware:'Firmware',integration_version:'Integration version',
      mop_mode:'Mop mode',water_level:'Water level',route:'Route',passes:'Passes',wash_mode:'Mop wash mode',
      wash_frequency:'Mop wash frequency',wash_temperature:'Mop wash temperature',adaptive_mode:'Adaptive mode',
      detergent_mode:'Detergent mode',cleaning_mode:'Cleaning mode',task_scope:'Task scope',
      suction_level:'Suction level',carpet_policy:'Carpet policy'};
  }

  _buildMeasurementPlan(device) {
    if (!device?.vacuum_entity) return '';
    const plan = this._serverState?.settings?.measurement_plans?.[device.vacuum_entity] || {};
    const context = this._serverState?.tank_states?.[device.vacuum_entity]?.last_consumption_context || {};
    const axes = new Set(['sku','dock_variant','firmware','integration_version']);
    const fields = Object.entries(this._measurementFields()).map(([key,label]) => {
      const observed = ['observed','unavailable'].includes(context.field_sources?.[key]);
      const value = observed ? (axes.has(key) ? context[key] : context.settings?.[key])
        : (axes.has(key) ? plan[key] : plan.settings?.[key]);
      return `<label style="display:block;margin:8px 0">${_esc(this._waterText(label))}
        <input id="cal-plan-${key}" class="maint-input" data-measurement-field="${key}" value="${_esc(value || '')}" maxlength="48"
          ${observed ? 'readonly' : ''} placeholder="${_esc(this._waterText('Unknown; use not_applicable only if absent'))}" />
        <span>${this._waterText(context.field_sources?.[key] === 'unavailable' ? 'HA signal unavailable; declarations cannot override it.' : observed ? 'Observed in HA; declarations cannot override it.' : 'Declare only a known technical setting for future cycles.')}</span></label>`;
    }).join('');
    return `<details id="cal-plan" class="section-block"><summary>${this._waterText('Prepare optional future measurements')}</summary>
      <p>${this._waterText('Normal tracking continues automatically. Missing wash and device settings can be declared here for future collection. This does not change the robot or old history. Leave unknown values blank; use not_applicable only for settings this device does not have.')}</p>
      ${fields}
      <label><input type="checkbox" id="cal-plan-no-transfer" ${plan.split_no_unmeasured_transfer === true ? 'checked' : ''} /> ${this._waterText('I confirm there are no unmeasured transfers or other water uses from this tank during a measurement cycle.')}</label>
      <label><input type="checkbox" id="cal-plan-confirm" ${plan.confirmed === true ? 'checked' : ''} /> ${this._waterText('I checked these technical settings for future cycles.')}</label>
      <button type="button" id="cal-plan-save" class="maint-add-btn">${this._waterText('Save collection settings')}</button>
      <p id="cal-plan-status" role="status" aria-live="polite"></p>
    </details>`;
  }

  async _saveMeasurementPlan(device) {
    const sr = this.shadowRoot, status = sr.getElementById('cal-plan-status'), button = sr.getElementById('cal-plan-save');
    if (!sr.getElementById('cal-plan-confirm')?.checked) {
      if (status) status.textContent = this._waterText('Confirm the technical settings before saving.');
      return false;
    }
    const axes = new Set(['sku','dock_variant','firmware','integration_version']);
    const plan = {confirmed:true, settings:{}, split_no_unmeasured_transfer: !!sr.getElementById('cal-plan-no-transfer')?.checked};
    sr.querySelectorAll('[data-measurement-field]').forEach(input => {
      if (input.readOnly) return;
      const key = input.dataset.measurementField, value = input.value.trim() || null;
      if (axes.has(key)) plan[key] = value; else plan.settings[key] = value;
    });
    if (button) button.disabled = true;
    try {
      const result = await this._hass.callWS({type:'ha_vacuum_water_monitor/set_measurement_plan',vacuum_entity:device.vacuum_entity,plan});
      if (result?.saved !== true) throw new Error('Unacknowledged plan');
      if (result.bindings_refreshed === false) { this._bindingRefreshState = 'failed'; this._render({preserveDraft:true}); const current = sr.getElementById('cal-plan-status'); if (current) current.textContent = this._bindingRefreshMessage(); return true; }
      if (sr.getElementById('cal-plan-status') === status && status) status.textContent = this._waterText('Saved for future collection. Old cycles stay unchanged.');
      return true;
    } catch (_) {
      if (sr.getElementById('cal-plan-status') === status && status) status.textContent = this._waterText('Could not save collection settings. Check technical values and connection.');
      return false;
    } finally { if (sr.getElementById('cal-plan-save') === button && button) button.disabled = false; }
  }

  _buildConfirmedSharing(device) {
    if (!device?.vacuum_entity) return '';
    const records = this._serverState?.settings?.local_measurements?.[device.vacuum_entity];
    const samples = (Array.isArray(records) ? records : []).filter(s => s?.confirmed === true && typeof s.id === 'string');
    return `<details id="cal-sharing" class="section-block"><summary>${this._waterText('Share a confirmed measurement (optional)')}</summary>
      <p>${this._waterText('Sharing starts OFF. Select a saved physical measurement, inspect its exact JSON, then consent to publication for this packet. Nothing is sent automatically.')}</p>
      <label><input type="checkbox" id="cal-share-enabled" /> ${this._waterText('Enable this contribution preview')}</label>
      <label>${this._waterText('Saved physical measurement')} <select class="maint-input" id="cal-share-sample" ${samples.length ? '' : 'disabled'}>
        ${samples.slice(-50).reverse().map((s,i) => `<option value="${_esc(s.id)}">${this._waterText('Sample')} ${samples.length-i} — ${_esc(s.area_m2)} m² / ${_esc(s.observed_ml)} ml — ${this._waterText(s.purpose === 'validation' ? 'Independent validation' : 'Training')}</option>`).join('')}
      </select></label>
      <button type="button" id="cal-preview" class="maint-add-btn" disabled>${this._waterText('Preview contribution draft')}</button>
      <p id="cal-export-status" role="status" aria-live="polite">${samples.length ? '' : this._waterText('Save a confirmed physical measurement before contributing.')}</p>
      <textarea id="cal-export-preview" aria-label="${this._waterText('Contribution draft preview')}" readonly hidden style="width:100%;box-sizing:border-box;min-height:220px"></textarea>
      <label><input type="checkbox" id="cal-share-consent" disabled /> ${this._waterText('I reviewed this exact packet and agree to publish it under CC BY 4.0.')}</label>
      <p>${this._waterText('Technical metadata can identify a device indirectly. GitHub exposes your account. Request withdrawal in the repository; public copies may remain. Unknown context requires maintainer review and never enables a runtime rate.')}</p>
      <button type="button" id="cal-download" class="maint-add-btn" disabled>${this._waterText('Download reviewed draft')}</button>
      <a id="cal-submit" target="_blank" rel="noopener noreferrer" aria-disabled="true">${this._waterText('Open maintained measurement form')}</a>
    </details>`;
  }

  _invalidateContribution() {
    this._calibrationPreviewGeneration = (this._calibrationPreviewGeneration || 0) + 1;
    this._confirmedContribution = null;
    this._contributionSampleId = this._contributionSourceFingerprint = this._contributionDevice = null;
    const sr = this.shadowRoot;
    const preview = sr.getElementById('cal-export-preview');
    if (preview) { preview.value = ''; preview.hidden = true; }
    const consent = sr.getElementById('cal-share-consent');
    if (consent) { consent.checked = false; consent.disabled = true; }
    const download = sr.getElementById('cal-download');
    if (download) { download.disabled = true; download.onclick = null; }
    const submit = sr.getElementById('cal-submit');
    if (submit) { submit.removeAttribute('href'); submit.setAttribute('aria-disabled','true'); }
  }

  _contributionStillCurrent() {
    const sr = this.shadowRoot, sampleId = sr.getElementById('cal-share-sample')?.value;
    const stored = this._serverState?.settings?.local_measurements?.[this._contributionDevice];
    return Boolean(this._confirmedContribution && sr.getElementById('cal-share-enabled')?.checked
      && sampleId === this._contributionSampleId && Array.isArray(stored)
      && JSON.stringify(stored.find(s => s?.id === sampleId)) === this._contributionSourceFingerprint);
  }

  _renderContributionConsent() {
    const sr = this.shadowRoot, packet = this._confirmedContribution;
    const enabled = sr.getElementById('cal-share-enabled')?.checked === true;
    const consented = enabled && sr.getElementById('cal-share-consent')?.checked === true;
    const preview = sr.getElementById('cal-export-preview'), download = sr.getElementById('cal-download'), submit = sr.getElementById('cal-submit');
    if (!packet || !enabled || !preview || !this._contributionStillCurrent()) { this._invalidateContribution(); return; }
    packet.publication_consent = consented;
    const content = JSON.stringify(packet, null, 2) + '\n';
    preview.value = content;
    if (download) {
      download.disabled = !consented;
      download.onclick = consented ? () => {
        if (!sr.getElementById('cal-share-consent')?.checked || this._confirmedContribution !== packet || preview.value !== content || !this._contributionStillCurrent()) return;
        try {
          const url = URL.createObjectURL(new Blob([content], {type:'application/json'}));
          const link = document.createElement('a'); link.href = url; link.download = 'vacuum-confirmed-measurement.json'; link.click();
          setTimeout(() => URL.revokeObjectURL(url),1000);
        } catch (_) {
          const status = sr.getElementById('cal-export-status');
          if (status) status.textContent = this._waterText('Could not download the reviewed draft. Please try again.');
        }
      } : null;
    }
    if (submit) {
      if (consented) submit.href = 'https://github.com/MacSiem/vacuum-consumption-data/issues/new?template=measurement.yml';
      else submit.removeAttribute('href');
      submit.setAttribute('aria-disabled', String(!consented));
    }
  }

  async _previewCalibration(device) {
    const sr = this.shadowRoot, status = sr.getElementById('cal-export-status'), preview = sr.getElementById('cal-export-preview');
    if (!sr.getElementById('cal-share-enabled')?.checked || !sr.getElementById('cal-share-sample')?.value) return false;
    const sampleId = sr.getElementById('cal-share-sample').value;
    const stored = this._serverState?.settings?.local_measurements?.[device.vacuum_entity];
    const sample = Array.isArray(stored) ? stored.find(s => s?.id === sampleId) : null;
    if (!sample) return false;
    const fingerprint = JSON.stringify(sample);
    this._invalidateContribution();
    const generation = this._calibrationPreviewGeneration;
    if (status) status.textContent = this._waterText('Preparing preview…');
    try {
      const packet = await this._hass.callWS({type:'ha_vacuum_water_monitor/contribution_preview',vacuum_entity:device.vacuum_entity,
        sample_ids:[sampleId]});
      if (generation !== this._calibrationPreviewGeneration || sr.getElementById('cal-export-preview') !== preview || !sr.getElementById('cal-share-enabled')?.checked) return false;
      if (packet?.kind !== 'confirmed_measurement_contribution' || packet.publication_consent !== false || packet.runtime_eligible !== false) throw new Error('Invalid contribution preview');
      const current = this._serverState?.settings?.local_measurements?.[device.vacuum_entity];
      if (!Array.isArray(current) || JSON.stringify(current.find(s => s?.id === sampleId)) !== fingerprint) return false;
      this._confirmedContribution = packet;
      this._contributionSampleId = sampleId;
      this._contributionSourceFingerprint = fingerprint;
      this._contributionDevice = device.vacuum_entity;
      preview.hidden = false;
      sr.getElementById('cal-share-consent').disabled = false;
      this._renderContributionConsent();
      if (status) status.textContent = this._waterText('Inspect every field before consent. Download the packet and attach it manually; opening the blank form does not upload it.');
      return true;
    } catch (_) {
      if (generation === this._calibrationPreviewGeneration && status) status.textContent = this._waterText('Could not prepare the draft. Check the connection and recorded cycle, then retry.');
      return false;
    }
  }

  _buildLocalMeasurementSummary(device) {
    if (!device?.vacuum_entity) return '';
    const settings = this._serverState?.settings || {};
    const stored = settings.local_measurements?.[device.vacuum_entity];
    const samples = (Array.isArray(stored) ? stored : []).filter(s => s?.confirmed === true);
    const storedProfiles = settings.consumption_calibrations?.[device.vacuum_entity];
    const profiles = (Array.isArray(storedProfiles) ? storedProfiles : storedProfiles ? [storedProfiles] : []).filter(p => p && typeof p === 'object');
    return `<div class="section-block"><div class="section-title">${this._waterText('Local measurement quality')}</div>
      <p>${samples.length} ${this._waterText('confirmed sample(s)')}; ${samples.filter(s => s.purpose === 'training').length} ${this._waterText('Training')}; ${samples.filter(s => s.purpose === 'validation').length} ${this._waterText('Independent validation')}.</p>
      ${profiles.map(p => `<p>${_esc(p.context?.firmware || '')} / ${_esc(p.context?.settings?.wash_mode || '')}: ${_esc(p.sample_count || p.evidence_ids?.length || 0)} ${this._waterText('sample(s)')}, ${_esc(Number.isFinite(p.coefficient) ? this._formatUi().number(p.coefficient, {minimumFractionDigits:2,maximumFractionDigits:2}) : '?')} ml/m²,
        ${_esc(p.exposure_domain?.min ?? '?')}–${_esc(p.exposure_domain?.max ?? '?')} m²;
        ${this._waterText('Rejected outliers')}: ${_esc(p.rejected_ids?.length || 0)}.
        ${this._waterText('Resolution and training spread')}: ${_esc(Number.isFinite(p.uncertainty_percent) ? this._formatUi().number(p.uncertainty_percent, {minimumFractionDigits:1,maximumFractionDigits:1}) + '%' : '?')}.
        ${p.validation?.validation_ids?.length ? `${this._waterText('Held-out maximum error')}: ${_esc(Number.isFinite(p.validation.max_error_ml) ? this._formatUi().number(p.validation.max_error_ml, {minimumFractionDigits:1,maximumFractionDigits:1}) : '?')} ml / ${_esc(Number.isFinite(p.validation.max_relative_error) ? this._formatUi().number(p.validation.max_relative_error * 100, {minimumFractionDigits:1,maximumFractionDigits:1}) + '%' : '?')}.` : this._waterText('Independent accuracy is unverified.')}</p>`).join('')}
      <p>${this._waterText('Whole-cycle ml/m² is an experimental total-dose approximation within the measured area range. It does not identify separate wash or floor rates. Training spread excludes unknown systematic bias; outside the measured range, available automatic estimates continue.')}</p>
    </div>`;
  }

  _restoreContributionPreview(device) {
    const sr = this.shadowRoot, sampleId = sr.getElementById('cal-share-sample')?.value;
    const button = sr.getElementById('cal-preview');
    if (button) button.disabled = !sr.getElementById('cal-share-enabled')?.checked || !sampleId;
    if (!this._confirmedContribution) return;
    const stored = this._serverState?.settings?.local_measurements?.[device?.vacuum_entity];
    const sample = Array.isArray(stored) ? stored.find(s => s?.id === sampleId) : null;
    if (device?.vacuum_entity !== this._contributionDevice || sampleId !== this._contributionSampleId
        || JSON.stringify(sample) !== this._contributionSourceFingerprint || !sr.getElementById('cal-share-enabled')?.checked) {
      this._invalidateContribution(); return;
    }
    const preview = sr.getElementById('cal-export-preview'), consent = sr.getElementById('cal-share-consent');
    if (preview) preview.hidden = false;
    if (consent) consent.disabled = false;
    this._renderContributionConsent();
  }

  async _saveSession(device, session) {
    const key = (device && (device.vacuum_entity || device.name)) || 'default';
    const all = { ...(((this._serverState.settings || {}).sessions) || {}) };
    const sessions = this._getSessionsFromStorage(device).filter(item => item.type !== 'automatic');
    sessions.unshift({ ...session, ts: Date.now() });
    all[key] = sessions.slice(0, 50);
    const result = await this._saveServerSettings({sessions: all}, {expected: {sessions: this._serverState.settings.sessions || {}}});
    if (!result.ok) { this._toast(this._lang === 'pl' ? 'Nie zapisano. Odśwież kartę i spróbuj ponownie.' : this._lang === 'it' ? 'Non salvato. Aggiorna la scheda e riprova.' : 'Not saved. Refresh the card and retry.', true); await this._ensureServerState(true); }
    return result.ok;
  }

  // ── TAB: STATS ─────────────────────────────────────────────────────────────

  _buildStatsTab(devices) {
    // Summary across all devices
    const rows = devices.map(device => {
      const data = this._calcDeviceData(device);
      const status = this._getStatus(data, this._config);
      const pct = data.percentRemaining !== null ? Math.round(data.percentRemaining) : null;
      return `<div class="stats-row">
        <span class="stats-device">${_vwmEmojiIcon(this._deviceIcon(device.icon))} ${_esc(this._sanitize(device.name || 'Vacuum'))}</span>
        <span class="stats-status" style="color:${status.color}">${status.icon ? _vwmIcon(status.icon) : ''} ${status.label}</span>
        <span class="stats-pct" style="color:${status.color}">${pct !== null ? pct + '%' : '--'}</span>
      </div>`;
    }).join('');

    return `
      <div class="tab-content">
        ${devices.length > 1 ? `<div class="section-block"><div class="section-title">${_vwmIcon('chart-bar')} ${this._waterText("All Devices")}</div>${rows}</div>` : ''}
        ${devices.length > 0 ? this._buildWeeklyStats(devices) : ''}
        ${devices.length === 0 ? `<div class="empty-state">${this._t.noDevices}<br>${this._t.addVacuum}</div>` : ''}
      </div>`;
  }

  _buildWeeklyStats(devices) {
    // Weekly summary from local storage sessions
    const allSessions = [];
    devices.forEach(d => {
      const sessions = this._getSessionsFromStorage(d);
      sessions.forEach(s => allSessions.push({ ...s, device: d.name }));
    });

    const weekAgo = Date.now() - 7 * 86400000;
    const thisWeek = allSessions.filter(s => s.ts > weekAgo && s.ts <= Date.now() + 3600000);
    const knownArea = thisWeek.map(s=>this._sessionArea(s.area)).filter(value=>value!==null);
    const totalArea = knownArea.reduce((sum, value)=>sum+value,0);
    const knownWater = thisWeek.map(s=>this._sessionWater(s.water)).filter(value=>value!==null);
    const totalWater = knownWater.reduce((sum, value) => sum + value, 0);
    const totalSessions = thisWeek.length;

    return `<div class="section-block">
      <div class="section-title">${_vwmIcon('calendar-week')} ${this._waterText("This Week (logged)")}</div>
      <div class="stats-grid">
        <div class="stat-box"><div class="stat-num">${this._formatUi().number(totalSessions)}</div> <div class="stat-label">${_esc(this._sessionsWord(totalSessions))}</div></div>
        <div class="stat-box"><div class="stat-num">${knownArea.length ? this._formatUi().number(totalArea, {maximumFractionDigits:0}) : '—'}</div> <div class="stat-label">${this._waterText("m² cleaned")} (${knownArea.length}/${thisWeek.length} ${this._waterText("known")})</div></div>
        <div class="stat-box"><div class="stat-num">${knownWater.length ? _vwmLitres(totalWater / 1000, this._litreLocale()) : '—'}</div> <div class="stat-label">${this._waterText("L water")} (${knownWater.length}/${thisWeek.length} ${this._waterText("known")})</div></div>
      </div>
    </div>`;
  }


  // ── TAB: DATABASE ─────────────────────────────────────────────────────────


  _reprofileDevice() {
    if (this._reprofilePromise) return this._reprofilePromise;
    this._reprofilePromise = this._runReprofileDevice().finally(() => { this._reprofilePromise = null; });
    return this._reprofilePromise;
  }

  async _runReprofileDevice() {
    const device = this._selectedDevice() || {};
    const status = this.shadowRoot?.getElementById('vwm-reprofile-status');
    if (!device.vacuum_entity || !this._hass?.callWS) return false;
    const accessEpoch = this._accessEpoch;
    try {
      const result = await this._hass.callWS({type: `${VWM_DOMAIN}/reprofile`, vacuum_entity: device.vacuum_entity});
      if (accessEpoch !== this._accessEpoch) return false;
      this._serverState = {...this._serverState, settings: result.settings};
      this._discoveredVacuums = result.vacuums || [];
      this._balanceLinks = result.balance_links;
      if (result.bindings_refreshed === false) this._bindingRefreshState = 'failed';
      this._reprofileStatus = {owner: device.vacuum_entity, text: result.bindings_refreshed === false ? this._bindingRefreshMessage() : (!(result.vacuums || []).find(v => v.entity_id === device.vacuum_entity)?.profile_key
        ? (this._lang === 'pl' ? 'Odświeżono profil, ale model nadal jest nieznany. Kalibracja i historia zostały zachowane.' : this._lang === 'it' ? 'Profilo aggiornato, ma il modello è ancora sconosciuto. Calibrazione e cronologia sono conservate.' : 'Profile refreshed, but the model is still unknown. Calibration and history are preserved.')
        : this._waterText("Profile refreshed. Your calibration and history are preserved."))};
      this._render({preserveDraft:true});
      return true;
    } catch (error) {
      if (status) status.textContent = this._waterText("Could not refresh the profile. Please try again.");
      return false;
    }
  }

  async _saveCustomCalibration() {
    const shadow = this.shadowRoot;
    const status = shadow.getElementById('vwm-custom-status');
    const saveButton = shadow.getElementById('vwm-custom-save');
    const tank = shadow.getElementById('vwm-custom-tank')?.value;
    const robotTank = shadow.getElementById('vwm-custom-robot-tank')?.value;
    const wash = shadow.getElementById('vwm-custom-wash')?.value;
    const area = shadow.getElementById('vwm-custom-area')?.value;
    const lowWaterRemaining = shadow.getElementById('vwm-custom-low-water')?.value;
    const estimatedSpeed = shadow.getElementById('vwm-custom-speed')?.value;
    const minuteRate = shadow.getElementById('vwm-custom-minute-rate')?.value;
    const modeNames = shadow.querySelectorAll('.vwm-mode-name');
    const modeVals = shadow.querySelectorAll('.vwm-mode-val');
    const modes = {};
    const custom = {};
    const measurementScope = shadow.getElementById('vwm-custom-scope')?.value || 'whole_cycle';
    const addPositiveInteger = (raw, key, label) => {
      if (raw === '' || raw == null) return;
      const value = Number(raw);
      if (!Number.isFinite(value) || value <= 0) throw new Error(`${this._waterText(label)} ${this._waterText('must be greater than zero')}`);
      custom[key] = Math.round(value);
    };
    try {
      if (minuteRate !== '' && minuteRate != null) {
        const rate = Number(minuteRate);
        if (!Number.isFinite(rate) || rate <= 0) throw new Error(`${this._waterText('Measured water use per minute')} ${this._waterText('must be greater than zero')}`);
        custom.usage_ml_per_active_minute = {default: rate};
      }
      addPositiveInteger(tank, 'tracked_capacity_ml', 'Tracked reservoir');
      addPositiveInteger(robotTank, 'robot_tank_ml', 'Robot tank');
      addPositiveInteger(wash, 'wash_volume_ml', 'Mop wash');
      addPositiveInteger(area, 'avg_area_per_charge', 'Coverage');
      if (lowWaterRemaining !== '' && lowWaterRemaining != null) {
        const value = Number(lowWaterRemaining);
        if (!Number.isFinite(value) || value < 0 || value > 50) {
          throw new Error(this._waterText('Low-water remaining percentage must be between 0 and 50'));
        }
        custom.low_water_anchor_remaining_percent = Math.round(value);
      }
      if (estimatedSpeed !== '' && estimatedSpeed != null) {
        const value = Number(estimatedSpeed);
        if (!Number.isFinite(value) || value <= 0 || value > 5) {
          throw new Error(this._waterText('Estimated cleaning speed must be greater than zero and at most 5 m²/min'));
        }
        custom.estimated_m2_per_active_minute = value;
      }
      modeNames.forEach((nameInput, i) => {
        const name = nameInput.value?.trim();
        const raw = modeVals[i]?.value?.trim();
        if (!name && !raw) return;
        const value = Number(raw);
        if (!name || !Number.isFinite(value) || value <= 0) {
          throw new Error(this._waterText('Each mopping mode needs a name and a value greater than zero'));
        }
        modes[name] = value;
      });
    } catch (err) {
      if (status) { status.textContent = `${this._waterText('Could not save:')} ${err.message}`; status.style.color = '#ef4444'; }
      return false;
    }
    if (Object.keys(modes).length > 0) {
      custom.usage_ml_per_m2 = modes;
    }
    if (Object.keys(custom).length === 0) {
      if (status) { status.textContent = this._waterText("Enter at least one calibration value."); status.style.color = '#ef4444'; }
      return false;
    }
    const activeDevice = this._selectedDevice();
    // The scope describes a measured rate; a capacity or wash dose alone must not change it.
    if (custom.usage_ml_per_m2 || custom.usage_ml_per_active_minute) custom.calibration_scope = measurementScope;
    // The capacity field is labelled with the tracked reservoir; keep that pairing.
    if (custom.tracked_capacity_ml && activeDevice && activeDevice.tracked_reservoir) custom.tracked_reservoir = activeDevice.tracked_reservoir;
    const key = this._customCalibrationKey(activeDevice);
    if (!key) {
      if (status) status.textContent = this._lang === 'pl' ? 'Wybierz dostępnego robota.' : this._lang === 'it' ? 'Scegli un robot disponibile.' : 'Select an available robot.';
      return false;
    }
    const all = { ...(((this._serverState.settings || {}).custom_calibration) || {}) };
    const existing = this._normaliseCalibrationLayer(all[key]);
    // Preserve fields the current form does not edit (and every other device)
    // while applying this device's calibration changes.
    all[key] = {
      ...existing,
      ...custom,
      ...(custom.usage_ml_per_m2 ? {
        usage_ml_per_m2: { ...(existing.usage_ml_per_m2 || {}), ...custom.usage_ml_per_m2 },
      } : {}),
    };
    if (saveButton) { saveButton.disabled = true; saveButton.textContent = this._waterText('Saving…'); }
    if (status) { status.textContent = this._waterText("Saving to Home Assistant…"); status.style.color = 'var(--bento-text-secondary)'; }
    const optionEntity = activeDevice && activeDevice.vacuum_entity;
    const patch = {custom_calibration: {[key]: custom}};
    if (custom.tracked_capacity_ml && optionEntity && this._serverState?.settings?.device_options?.[optionEntity]?.capacity_ml) patch.device_options = {[optionEntity]: {capacity_ml:null}};
    const result = await this._saveServerSettings(patch, {partial:true});
    const currentSaveButton = shadow.getElementById('vwm-custom-save');
    const currentStatus = shadow.getElementById('vwm-custom-status');
    if (currentSaveButton) { currentSaveButton.disabled = false; currentSaveButton.textContent = this._waterText('Save'); }
    if (!result.ok) {
      if (currentStatus) { currentStatus.textContent = this._waterText('Could not save calibration. Please try again.'); currentStatus.style.color = '#ef4444'; }
      return false;
    }
    this._customCalib = custom;
    if (currentStatus) { currentStatus.textContent = this._waterText('Saved in Home Assistant for this device.'); currentStatus.style.color = '#22c55e'; }
    return true;
  }

  async _clearCustomCalibration() {
    const status = this.shadowRoot.getElementById('vwm-custom-status');
    const activeDevice = this._selectedDevice();
    const key = this._customCalibrationKey(activeDevice);
    if (!key) {
      if (status) status.textContent = this._lang === 'pl' ? 'Wybierz dostępnego robota.' : this._lang === 'it' ? 'Scegli un robot disponibile.' : 'Select an available robot.';
      return false;
    }
    const all = { ...(((this._serverState.settings || {}).custom_calibration) || {}) };
    delete all[key];
    const result = await this._saveServerSettings({ custom_calibration: {[key]:null} }, {partial:true});
    const currentStatus = this.shadowRoot.getElementById('vwm-custom-status') || status;
    if (!result.ok) {
      if (currentStatus) { currentStatus.textContent = this._waterText('Could not clear calibration. Please try again.'); currentStatus.style.color = '#ef4444'; }
      return false;
    }
    this._customCalib = null;
    this._lastHtml = '';
    this._render({ preserveDraft: false });
    const refreshedBody = this.shadowRoot.getElementById('vwm-custom-calibration-body');
    const refreshedStatus = this.shadowRoot.getElementById('vwm-custom-status');
    if (refreshedBody) refreshedBody.style.display = 'block';
    if (refreshedStatus) { refreshedStatus.textContent = this._waterText('Custom calibration cleared.'); refreshedStatus.style.color = '#22c55e'; }
    return true;
  }

  _loadCustomCalibration() {
    this._applyServerSettings();
  }

  _addCustomMode() {
    const container = this.shadowRoot.getElementById('vwm-custom-modes');
    if (!container) return;
    const div = document.createElement('div');
    div.style.cssText = 'display:flex;gap:4px;align-items:center';
    div.innerHTML = '<input type="text" placeholder="' + _esc(this._waterText('Mopping mode name')) + '" style="flex:1;padding:4px 6px;border:1px solid var(--bento-border);border-radius:4px;background:var(--bento-bg);color:var(--bento-text);font-size:12px" class="vwm-mode-name" aria-label="' + _esc(this._waterText('Mopping mode name')) + '"><input type="number" placeholder="ml/m\u00B2" style="width:60px;padding:4px 6px;border:1px solid var(--bento-border);border-radius:4px;background:var(--bento-bg);color:var(--bento-text);font-size:12px" class="vwm-mode-val" aria-label="' + _esc(this._waterText('Measured ml per square metre')) + '"><span onclick="this.parentElement.remove()" style="cursor:pointer;color:var(--bento-text-muted);font-size:14px">\u00D7</span>';
    container.appendChild(div);
  }
  // 5.16.0: the full model list is collapsed and searchable; it loads only when opened.
  _buildModelDatabaseDetails() {
    const pl = this._lang === 'pl', it = this._lang === 'it';
    const open = !!this._modelDbOpen;
    return `<details id="vwm-model-db" class="vwm-model-db"${open ? ' open' : ''}><summary>${_vwmIcon('book-open-variant')} ${pl ? 'Lista modeli' : it ? 'Elenco dei modelli' : 'Model list'}</summary>
      ${open ? `<label class="vwm-model-search">${pl ? 'Szukaj modelu' : it ? 'Cerca modelli' : 'Search models'} <input type="search" id="vwm-model-search" autocomplete="off" value="${_esc(this._modelSearch || '')}" placeholder="${pl ? 'np. Roborock S8' : it ? 'es. Roborock S8' : 'e.g. Roborock S8'}"></label>${this._buildDatabaseTab()}` : ''}
    </details>`;
  }

  _filterModelRows(root) {
    const query = String(this._modelSearch || '').trim().toLowerCase();
    let shown = 0;
    root.querySelectorAll('tr[data-model-search]').forEach(row => {
      const match = !query || row.dataset.modelSearch.includes(query);
      row.hidden = !match; if (match) shown++;
    });
    const status = root.getElementById ? root.getElementById('vwm-model-count') : null;
    if (status) status.textContent = this._lang === 'pl' ? `Pokazane modele: ${shown}` : this._lang === 'it' ? `Modelli mostrati: ${shown}` : `Models shown: ${shown}`;
  }

  _buildDatabaseTab() {
    this._ensureFullCatalog();
    const models = Object.entries(CALIBRATION_DATA);
    const activeDevice = this._selectedDevice();
    const activeProfileKey = this._resolveProfileKey(activeDevice) || this._catalogKey(this._config.brand_profile);
    const cellSt = 'padding:6px 8px;font-size:12px;border-bottom:1px solid var(--vwm-border,#e5e7eb);vertical-align:top';
    const headSt = cellSt + ';font-weight:700;color:var(--vwm-text-secondary,#6b7280);background:var(--vwm-surface,#f3f4f6);position:sticky;top:0;z-index:1';
    const numSt = 'text-align:center;font-weight:600';
    const tagSt = 'display:inline-block;flex-shrink:0;white-space:nowrap;padding:2px 7px;border-radius:6px;font-size:12px;font-weight:600;margin:1px 2px';

    const levelColor = (val) => {
      if (val <= 6) return 'background:rgba(34,197,94,0.15);color:#16a34a';
      if (val <= 12) return 'background:rgba(59,130,246,0.12);color:#3b82f6';
      if (val <= 18) return 'background:rgba(245,158,11,0.12);color:#d97706';
      return 'background:rgba(239,68,68,0.12);color:#ef4444';
    };

    const rows = models.map(([key, m]) => {
      const levels = Object.entries(m.water_per_m2 || {});
      const publishedFacts = _calibrationFacts(m, this._lang);
      const levelTags = levels.map(([mode, val]) => {
        const estArea = m.tank_ml ? Math.round(m.tank_ml / val) : '?';
        return `<span style="${tagSt};${levelColor(val)}" title="${mode}: ${val} ml/m\u00B2 \u2192 ~${estArea} m\u00B2/tank">${mode}: ${val}</span>`;
      }).join(' ');

      // Area estimates per mode
      const areaEstimates = levels.map(([mode, val]) => {
        if (!m.tank_ml) return '';
        const area = Math.round(m.tank_ml / val);
        return `<span style="${tagSt};background:var(--vwm-overlay-light,rgba(0,0,0,0.04));color:var(--vwm-text-secondary,#6b7280)">${mode}: ~${area} m\u00B2</span>`;
      }).join(' ');

      const isActive = activeProfileKey === key;
      const rowBg = isActive ? 'background:rgba(59,130,246,0.06)' : '';

      return `<tr style="${rowBg}" data-model-search="${_esc(String([m.label, key, m.mop_type || ''].join(' ')).toLowerCase())}">
        <td style="${cellSt}">
          <div style="font-weight:600;font-size:12px">${m.label}${isActive ? ` <span style="color:#3b82f6;font-size:12px">${_vwmIcon('check-circle-outline')} ${this._waterText("active")}</span>` : ''}</div>
          <div style="font-size:12px;color:var(--vwm-text-muted,#9ca3af);margin-top:2px">${_esc(m.mop_type || (m.mop_system && m.mop_system !== 'unknown' ? String(m.mop_system).replace(/_/g, ' ') : this._waterText("mop system unknown")))}</div>
        </td>
        <td style="${cellSt};${numSt}">${m.tank_ml ? `${Number(m.tank_ml).toLocaleString('en-US')} ml` : this._waterText("unknown")}</td>
        <td style="${cellSt}">${levelTags ? `${levelTags}${m.estimate_basis ? `<div style="font-size:12px;color:var(--vwm-text-muted,#9ca3af);margin-top:2px">${_esc(this._waterText(VWM_BASIS_LABEL[m.estimate_basis] || ''))}${m.uncertainty_percent ? ` \u00B7 \u00B1${m.uncertainty_percent}%` : ''}</div>` : ''}` : `<span style="color:var(--vwm-text-muted,#9ca3af)">${this._waterText("no estimate")}</span>`}</td>
        <td style="${cellSt}">${areaEstimates || '—'}</td>
        <td style="${cellSt};${numSt}">${m.avg_area_per_charge ? m.avg_area_per_charge + ' m\u00B2' : '—'}</td>
        <td style="${cellSt};font-size:12px;color:var(--vwm-text-secondary,#6b7280);max-width:220px">
          ${publishedFacts.length ? `<div style="display:flex;flex-wrap:wrap;gap:2px;margin-bottom:4px">${publishedFacts.map(fact => `<span style="${tagSt};background:rgba(59,130,246,0.08);color:var(--vwm-text-secondary,#6b7280)">${_esc(fact)}</span>`).join('')}</div>` : ''}
          ${_esc(this._waterText(m.notes || ''))}${m.mop_wash_ml ? ' | ' + this._waterText('Estimated wash:') + ' ' + m.mop_wash_ml + this._waterText('ml/cycle') : ''}
        </td>
      </tr>`;
    }).join('');

    // Summary card for active profile
    let activeCard = '';
    const active = activeProfileKey ? CALIBRATION_DATA[activeProfileKey] : null;
    if (active) {
      const levels = Object.entries(active.water_per_m2 || {});
      const publishedFacts = _calibrationFacts(active, this._lang);
      const sourceLinks = (active.source_urls || []).map((url, index) => `<a href="${_esc(url)}" target="_blank" rel="noopener noreferrer" style="color:#3b82f6">${this._waterText("Source")}${active.source_urls.length > 1 ? ' ' + (index + 1) : ''}</a>`).join(' · ');
      activeCard = `
        <div style="margin-bottom:14px;padding:14px;background:rgba(59,130,246,0.06);border:1.5px solid rgba(59,130,246,0.2);border-radius:12px">
          <div style="font-weight:700;font-size:14px;margin-bottom:8px"> ${active.label} <span style="font-size:12px;color:#3b82f6;font-weight:500">${this._waterText("(active profile)")}</span></div>
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:8px;margin-bottom:10px">
            <div style="text-align:center;padding:10px;background:var(--vwm-bg,#fff);border-radius:10px;border:1px solid var(--vwm-border,#e5e7eb)">
              <div style="font-size:20px;font-weight:700;color:var(--bento-text)">${active.tank_ml ? Number(active.tank_ml).toLocaleString('en-US') : '\u2014'}</div>
              <div style="font-size:12px;color:var(--bento-text-muted)">${active.tank_ml ? this._waterText("ml clean-water capacity") : this._waterText("clean-water capacity unknown")}</div>
            </div>
            <div style="text-align:center;padding:10px;background:var(--vwm-bg,#fff);border-radius:10px;border:1px solid var(--vwm-border,#e5e7eb)">
              <div style="font-size:20px;font-weight:700;color:var(--bento-text)">${active.tested_max_area_per_fill_m2 || active.avg_area_per_charge || '—'}</div>
              <div style="font-size:12px;color:var(--bento-text-muted)">${active.tested_max_area_per_fill_m2 ? this._waterText("m² / fill (tested max)") : this._waterText("m² / charge")}</div>
            </div>
            <div style="text-align:center;padding:10px;background:var(--vwm-bg,#fff);border-radius:10px;border:1px solid var(--vwm-border,#e5e7eb)">
              <div style="font-size:20px;font-weight:700;color:var(--bento-text)">${levels.length}</div>
              <div style="font-size:12px;color:var(--bento-text-muted)">${this._waterText("estimated mop modes")}</div>
            </div>
          </div>
          ${publishedFacts.length ? `<div style="display:flex;flex-wrap:wrap;gap:4px;margin-bottom:10px">${publishedFacts.map(fact => `<span style="${tagSt};background:rgba(59,130,246,0.08);color:var(--vwm-text-secondary,#6b7280)">${_esc(fact)}</span>`).join('')}</div>` : ''}
          <div style="font-size:12px;font-weight:600;margin-bottom:6px">${this._waterText("Estimated water usage by mode")}${active.uncertainty_percent ? ` (\u00B1${active.uncertainty_percent}%, ${_esc(this._waterText(VWM_BASIS_LABEL[active.estimate_basis] || 'labelled estimate'))})` : ''}:</div>
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:6px">
            ${levels.length ? levels.map(([mode, val]) => {
              const area = active.tank_ml ? Math.round(active.tank_ml / val) : null;
              const pct = Math.round((val / Math.max(...levels.map(l => l[1]))) * 100);
              return `<div style="padding:8px;background:var(--vwm-bg,#fff);border-radius:8px;border:1px solid var(--vwm-border,#e5e7eb)">
                <div style="font-size:12px;font-weight:700;text-transform:uppercase;color:var(--bento-text-secondary);margin-bottom:4px">${mode}</div>
                <div style="font-size:16px;font-weight:700;color:var(--bento-text)">${val} <span style="font-size:12px;font-weight:400">ml/m\u00B2</span></div>
                <div style="margin:4px 0;height:4px;background:rgba(59,130,246,0.12);border-radius:2px;overflow:hidden"><div style="height:100%;width:${pct}%;border-radius:2px;background:${val <= 8 ? '#22c55e' : val <= 14 ? '#3b82f6' : val <= 18 ? '#f59e0b' : '#ef4444'}"></div></div>
                <div style="font-size:12px;color:var(--bento-text-muted)">${area ? `\u2248 ${area} m\u00B2 / ${this._waterText("tank (floor only)")}` : this._waterText("capacity unknown")}</div>
              </div>`;
            }).join('') : `<div style="font-size:12px;color:var(--bento-text-secondary)">${this._waterText("No estimate for this model yet.")}</div>`}
          </div>
          ${active.mop_type ? `<div style="margin-top:8px;font-size:12px;color:var(--bento-text-secondary)">${_vwmIcon('broom')} ${active.mop_type}</div>` : ''}
          ${active.notes ? `<div style="margin-top:4px;font-size:12px;color:var(--bento-text-muted);font-style:italic">${_vwmIcon('lightbulb-outline')} ${_esc(this._waterText(active.notes))}</div>` : ''}
          ${active.mop_wash_ml ? `<div style="margin-top:4px;font-size:12px;color:var(--bento-text-secondary)">${_vwmIcon('shower-head')} ${this._waterText("Mop wash in dock:")} ${active.mop_wash_ml}${this._waterText("ml/cycle")}${active.mop_wash_modes ? ' (' + Object.entries(active.mop_wash_modes).map(([k,v]) => k + ': ' + v + 'ml').join(', ') + ')' : ''}</div>` : ''}
          ${sourceLinks ? `<div style="margin-top:6px;font-size:12px">${this._waterText("Sources")}: ${sourceLinks} · ${_esc(this._waterText(active.data_quality || 'manufacturer data'))}</div>` : ''}
        </div>`;
    }

    return `
      <div class="tab-content">
        ${activeCard}
        <div class="section-block">
          <div class="section-title">${_vwmIcon('book-open-variant')} ${this._waterText("Robot configuration database")}</div>
          ${VWM_CATALOG.complete ? '' : `<p class="vwm-hint" role="status">${VWM_CATALOG.failedAt && !VWM_CATALOG.loading ? (this._lang === 'pl' ? 'Nie uda\u0142o si\u0119 wczyta\u0107 listy modeli; spr\u00F3buj ponownie za chwil\u0119.' : this._lang === 'it' ? "Impossibile caricare l'elenco dei modelli; riprova tra un minuto." : 'The model list could not be loaded; try again in a minute.') : (this._lang === 'pl' ? 'Wczytywanie listy modeli\u2026' : this._lang === 'it' ? "Caricamento dell'elenco dei modelli\u2026" : 'Loading the model list\u2026')}</p>`}
          <p id="vwm-model-count" role="status" aria-live="polite" class="vwm-hint"></p>
          <div style="overflow-x:auto;margin-top:8px;border:1px solid var(--vwm-border,#e5e7eb);border-radius:10px">
            <table style="width:100%;border-collapse:collapse;font-size:12px">
              <thead>
                <tr>
                  <th style="${headSt};text-align:left;min-width:140px">${this._waterText("Model")}</th>
                  <th style="${headSt};${numSt};min-width:60px">${this._waterText("Tank")}</th>
                  <th style="${headSt};text-align:left;min-width:160px">${this._waterText("Water usage (ml/m²)")}</th>
                  <th style="${headSt};text-align:left;min-width:160px">${this._waterText("Coverage / tank")}</th>
                  <th style="${headSt};${numSt};min-width:70px">${this._waterText("Coverage / charge")}</th>
                  <th style="${headSt};text-align:left;min-width:120px">${this._waterText("Notes")}</th>
                </tr>
              </thead>
              <tbody>
                ${rows}
              </tbody>
            </table>
          </div>
        </div>

        <div class="section-block">
          <div class="section-title">\u2139\uFE0F ${this._waterText("Mode Legend")}</div>
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:6px;margin-top:8px;font-size:12px">
            <div style="display:flex;align-items:center;gap:6px"><span style="${tagSt};${levelColor(5)}">${this._waterText("low")}</span> ${this._waterText("Gentle water output")}</div>
            <div style="display:flex;align-items:center;gap:6px"><span style="${tagSt};${levelColor(10)}">${this._waterText("medium")}</span> ${this._waterText("Standard water output")}</div>
            <div style="display:flex;align-items:center;gap:6px"><span style="${tagSt};${levelColor(16)}">${this._waterText("high")}</span> ${this._waterText("High water output")}</div>
            <div style="display:flex;align-items:center;gap:6px"><span style="${tagSt};${levelColor(22)}">${this._waterText("max/deep")}</span> ${this._waterText("Deep cleaning")}</div>
          </div>
          <div style="margin-top:10px;font-size:12px;color:var(--bento-text-secondary);line-height:1.5">
            <strong>${this._waterText("Tank")}</strong> — ${this._waterText("tracked clean-water capacity: dock tank for auto-refill models, otherwise the robot's built-in tank. Published robot and dirty-water capacities are shown separately in the model facts.")}<br>
            <strong>${this._waterText("Coverage / tank")}</strong> — ${this._waterText("estimated area the robot cleans on one full tank in given mode.")}<br>
            <strong>${this._waterText("Coverage / charge")}</strong> — ${this._waterText("reported area on one battery charge (regardless of water).")}
          </div>
        </div>
      </div>`;
  }

  _estimateUncertainty(basis, logFactors) {
    return _vwmUncertainty(basis, logFactors);
  }

  _storedCalibrationWindow(tankState) {
    return _vwmStoredWindow(tankState);
  }

  _calibrationSharingEnabled() {
    const sharing = this._serverState?.settings?.calibration_sharing;
    return Boolean(sharing && sharing.enabled === true);
  }

  // Builds the only data that can ever leave Home Assistant through this card.
  // It is shown in full before sharing and contains no entity ids, names,
  // device/account identifiers, timestamps, areas, rooms, maps or firmware.
  _buildCalibrationSharePayload(device, data) {
    const round = (value, step) => (value != null && Number.isFinite(Number(value)) ? Math.round(Number(value) / step) * step : null);
    const tanks = (data?.calibrationHistory || []).slice(0, 12).map(t => ({
      predicted_ml: round(t.predicted_ml, 10),
      target_ml: round(t.target_ml, 10),
      error_percent: round(t.error_percent, 0.1) === null ? null : Number(round(t.error_percent, 0.1).toFixed(1)),
      accepted: t.accepted === true,
    }));
    return {
      schema: VWM_SHARE_SCHEMA,
      integration_version: VWM_VERSION,
      profile_key: data?.profileKey || null,
      mop_system: data?.mopSystem || null,
      integration_adapter: data?.integrationAdapter || null,
      estimate_basis: data?.estimateBasis || null,
      tracked_reservoir: data?.trackedReservoir || null,
      tracked_capacity_ml: round(data?.totalMl, 10),
      calibration_factor: data?.calibrationFactor != null && Number.isFinite(Number(data.calibrationFactor)) ? Number(Number(data.calibrationFactor).toFixed(3)) : null,
      calibrated_tanks: Number(data?.calibrationSamples) || 0,
      tanks,
    };
  }

  _buildCalibrationSharingSection(device, data) {
    return this._buildSharingIntro(true) + this._buildConfirmedSharing(device);
  }

  _calibrationShareUrl() {
    return 'https://github.com/MacSiem/vacuum-consumption-data/issues/new?template=measurement.yml';
  }

  async _setCalibrationSharing(enabled) {
    const patch = { calibration_sharing: { enabled: Boolean(enabled), schema: VWM_SHARE_SCHEMA, changed_at: new Date().toISOString() } };
    const result = await this._saveServerSettings(patch);
    this._lastHtml = '';
    this._render();
    return result;
  }

  _buildThresholdSettings(data) {
    const settings = this._serverState?.settings || {};
    const admin = Boolean(this._hass?.user?.is_admin);
    const row = (key, label, fallback) => {
      const value = settings[key] ?? fallback;
      const override = this._authoredConfigKeys?.has(key);
      return `<label>${this._waterText(label)}<input id="vwm-${key.replace('_','-')}" type="number" min="1" max="99" step="any" value="${_esc(String(value))}" ${admin ? '' : 'disabled'}></label>
        ${data.totalMl > 0 ? `<small>${this._waterText('At this tank capacity')}: <output data-threshold-liters="${key}" data-capacity="${data.totalMl}">${_vwmLitres(data.totalMl * value / 100000, this._litreLocale())} L</output></small>` : ''}
        ${override ? `<p>${this._waterText('Card YAML overrides this threshold')}: ${_esc(String(this._config[key]))}%</p>` : ''}`;
    };
    return `<div class="threshold-form">${row('warning_threshold','Warning threshold (%)',20)}${row('critical_threshold','Critical threshold (%)',10)}
      <button id="vwm-save-thresholds" type="button" ${admin ? '' : 'disabled'}>${this._waterText('Save thresholds')}</button>
      ${admin ? '' : `<p>${this._waterText('Only an administrator can change integration thresholds.')}</p>`}
      <div id="vwm-threshold-status" role="status" aria-live="polite"></div>
      <p><a href="https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FMacSiem%2Fha-vacuum-water-monitor%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fha_vacuum_water_monitor%2Frefill_reminder.yaml" target="_blank" rel="noopener">${this._waterText('Create a reminder from the blueprint')}</a></p>
      <p>${this._waterText('The automation has its own threshold; changing these defaults does not change existing reminders.')}</p></div>`;
  }

  // 5.16.0: water notifications out of the box; events, HA notification and phones.
  _notificationSettings() {
    const stored = this._serverState?.settings?.notifications || {};
    const events = { warning: true, critical: true, empty: true, unknown: false, ...(stored.events || {}) };
    events.dirty_warning ??= events.warning;
    events.dirty_full ??= events.empty;
    const services = Array.isArray(stored.notify_services) ? stored.notify_services : [];
    return { events, persistent: stored.persistent !== false, notify_services: services, phone_count: Number(stored.phone_count) || services.length };
  }

  _buildNotificationSettings(device) {
    const pl = this._lang === 'pl', it = this._lang === 'it';
    const config = this._notificationSettings();
    const allowed = this._featureAllowed('settings', 'execute', device);
    const off = allowed ? '' : ' disabled';
    const box = (id, checked, label) => `<label class="vwm-check"><input type="checkbox" ${id}${checked ? ' checked' : ''}${off}><span>${_esc(label)}</span></label>`;
    const events = [
      ['warning', pl ? 'Niski poziom (próg ostrzeżenia)' : it ? 'Poca acqua (soglia di avviso)' : 'Low water (warning threshold)'],
      ['critical', pl ? 'Bardzo niski poziom (próg krytyczny)' : it ? 'Pochissima acqua (soglia critica)' : 'Very low water (critical threshold)'],
      ['empty', pl ? 'Zbiornik pusty' : it ? 'Serbatoio vuoto' : 'Tank empty'],
      ['unknown', pl ? 'Bilans wody nieznany' : it ? "Bilancio dell'acqua sconosciuto" : 'Water balance unknown'],
      // Only where a robot has a dirty-water tank to report on.
      ...(Object.values(this._health || {}).some(report => report?.dirty_tank)
        ? [['dirty_warning', this._setupText().dirty.eventWarning], ['dirty_full', this._setupText().dirty.eventFull]] : []),
    ].map(([key, label]) => box(`data-notify-event="${key}"`, config.events[key], label)).join('');
    // Phone names are for administrators only (5.18.0); others see how many are chosen.
    const admin = this._hass?.user?.is_admin === true;
    const services = admin ? Object.keys(this._hass?.services?.notify || {}).filter(name => name.startsWith('mobile_app_')) : [];
    for (const name of admin ? config.notify_services : []) if (!services.includes(name)) services.push(name);
    const phones = !admin ? `<p data-notify-phone-count>${_esc(pl ? `Telefony wybrane przez administratora: ${config.phone_count}` : it ? `Telefoni scelti da un amministratore: ${config.phone_count}` : `Phones chosen by an administrator: ${config.phone_count}`)}</p>` : services.length
      ? services.map(name => box(`data-notify-service="${_esc(name)}"`, config.notify_services.includes(name), name.replace(/^mobile_app_/, ''))).join('')
      : `<p>${pl ? 'Brak telefonów z aplikacją Home Assistant (notify.mobile_app_…).' : it ? "Nessun telefono con l'app Home Assistant (notify.mobile_app_…)." : 'No phones with the Home Assistant app (notify.mobile_app_…).'}</p>`;
    return `<div class="notification-form" data-notification-form>
      <p>${pl ? 'Przypomnienie przychodzi raz na zbiornik, na poziomie ostrożnym. Po dolaniu wraca.' : it ? 'Ogni promemoria arriva una volta per serbatoio, in base al livello prudente. Torna dopo un rabbocco.' : 'Each reminder comes once per tank, on the cautious level. It comes back after a refill.'}</p>
      <fieldset><legend>${pl ? 'Kiedy powiadamiać' : it ? 'Quando avvisare' : 'When to notify'}</legend>${events}</fieldset>
      <fieldset><legend>${pl ? 'Gdzie' : it ? 'Dove' : 'Where'}</legend>${box('data-notify-persistent', config.persistent, pl ? 'Powiadomienie w Home Assistant' : it ? 'Notifica in Home Assistant' : 'Notification in Home Assistant')}${phones}</fieldset>
      ${allowed ? `<div class="vwm-action-buttons"><button type="button" class="vwm-act" data-notify-save>${pl ? 'Zapisz powiadomienia' : it ? 'Salva le notifiche' : 'Save notifications'}</button><button type="button" class="vwm-act" data-notify-test>${pl ? 'Wyślij test' : it ? 'Invia una prova' : 'Send a test'}</button></div>`
        : `<p>${pl ? 'Tylko osoba z uprawnieniem do ustawień może zmienić powiadomienia.' : it ? 'Le notifiche possono essere modificate solo da chi è autorizzato a modificare le impostazioni.' : 'Only someone allowed to change settings can change notifications.'}</p>`}
      <p data-notify-status role="status" aria-live="polite">${_esc(this._notifyMessage?.text || '')}</p></div>`;
  }

  // 5.17.0: the status under the buttons lives on the instance, not in the DOM. The server
  // update that follows a save re-renders the tab and would otherwise wipe it.
  _setNotifyMessage(text) {
    clearTimeout(this._notifyMessageTimer);
    this._notifyMessage = text ? { text } : null;
    const show = () => { const node = this.shadowRoot?.querySelector('[data-notify-status]'); if (node) node.textContent = this._notifyMessage?.text || ''; };
    show();
    if (text) this._notifyMessageTimer = setTimeout(() => { this._notifyMessage = null; show(); }, 8000);
  }

  _notifyTestMessage(delivered, selectedServices, phones = null) {
    const pl = this._lang === 'pl', it = this._lang === 'it';
    const label = key => key === 'persistent_notification' ? (pl ? 'powiadomienie w Home Assistant' : it ? 'notifica in Home Assistant' : 'notification in Home Assistant')
      : String(key).replace(/^notify\.(mobile_app_)?/, '');
    const sent = (delivered || []).map(label);
    // Someone who is not an administrator learns the number of phones, not their names.
    if (phones !== null && phones > 0) sent.push(pl ? `telefony: ${phones}` : it ? `telefoni: ${phones}` : `phones: ${phones}`);
    const missed = phones !== null ? [] : selectedServices.filter(name => !(delivered || []).includes(`notify.${name}`)).map(name => name.replace(/^mobile_app_/, ''));
    if (!sent.length && !missed.length) return pl ? 'Nie wybrano żadnego miejsca powiadomień.' : it ? 'Nessun canale di notifica scelto.' : 'No notification channel is selected.';
    let text = sent.length ? (pl ? `Wysłano test: ${sent.join(', ')}.` : it ? `Prova inviata: ${sent.join(', ')}.` : `Test sent: ${sent.join(', ')}.`) : (pl ? 'Test nie został wysłany.' : it ? 'La prova non è stata inviata.' : 'The test was not sent.');
    if (missed.length) text += pl ? ` Nie dotarł do: ${missed.join(', ')}.` : it ? ` Non recapitata a: ${missed.join(', ')}.` : ` Not delivered to: ${missed.join(', ')}.`;
    return text;
  }

  async _saveNotificationSettings(root, test = false) {
    const pl = this._lang === 'pl', it = this._lang === 'it';
    const events = {};
    root.querySelectorAll('[data-notify-event]').forEach(input => { events[input.dataset.notifyEvent] = input.checked; });
    const notifications = { events, persistent: Boolean(root.querySelector('[data-notify-persistent]')?.checked),
      ...(this._hass?.user?.is_admin === true ? { notify_services: [...root.querySelectorAll('[data-notify-service]')].filter(input => input.checked).map(input => input.dataset.notifyService) } : {}) };
    let saved = false;
    try {
      const result = await this._hass.callWS({ type: `${VWM_DOMAIN}/set_notification_settings`, notifications });
      saved = true;
      if (this._serverState?.settings) this._serverState.settings.notifications = result?.notifications || notifications;
      let message = pl ? 'Zapisano powiadomienia.' : it ? 'Notifiche salvate.' : 'Notifications saved.';
      if (test) {
        const sent = await this._hass.callWS({ type: `${VWM_DOMAIN}/send_test_notification` });
        message = (pl ? 'Zapisano powiadomienia. ' : it ? 'Notifiche salvate. ' : 'Notifications saved. ') + this._notifyTestMessage(sent?.delivered, notifications.notify_services || [], typeof sent?.phones_delivered === 'number' ? sent.phones_delivered : null);
      }
      this._setNotifyMessage(message);
    } catch (err) {
      console.error('[ha-vacuum-water-monitor] notification settings failed:', err);
      this._setNotifyMessage(saved ? (pl ? 'Zapisano, ale nie udało się wysłać testu. Spróbuj ponownie.' : it ? 'Salvato, ma la prova non è partita. Riprova.' : 'Saved, but the test could not be sent. Try again.')
        : (pl ? 'Nie udało się zapisać. Spróbuj ponownie.' : it ? 'Impossibile salvare. Riprova.' : 'Could not save. Try again.'));
    }
  }

  // 5.16.0: Settings opens with section headings only; a section stays open once opened.
  _settingsGroupOpen(id, devices) {
    this._settingsOpen = this._settingsOpen || new Set();
    return this._settingsOpen.has(id) || (id === 'robots' && !(devices || []).length);
  }

  _buildSettingsTab(device, data) {
    const devices = this._getDevices();
    const canEdit = this._featureAllowed('settings', 'execute', device);

    // --- Device discovery section ---
    const discovered = this._autoDiscoverVacuums();
    const configuredIds = devices.map(d => d.vacuum_entity).filter(Boolean);
    const undiscovered = discovered.filter(v => !configuredIds.includes(v.entity_id));

    const fullTankTip = (undiscovered.length > 0 || devices.length === 0) ? `<div style="margin:10px 0;padding:10px 14px;background:rgba(59,130,246,0.1);border:1.5px solid rgba(59,130,246,0.25);border-radius:10px;font-size:12px;line-height:1.5;color:var(--vwm-text,#1e293b)">${_vwmIcon('lightbulb-outline')} ${this._waterText("Add the robot at any time. A complete water balance starts after a detected refill or confirmation that the tank is full.")}</div>` : '';

    const discoveredHtml = undiscovered.length > 0 ? `
      <div class="section-block">
        <div class="section-title">${_vwmIcon('magnify')} ${this._waterText("Discovered vacuums (not configured)")}</div>
        ${undiscovered.map(v => `<div class="disc-row" style="cursor:pointer" data-entity="${_esc(v.entity_id)}">
          <span class="disc-name"> ${_esc(this._sanitize(v.name))}</span>
          <span class="disc-id">${_esc(v.entity_id)}</span>
          <span class="disc-state" style="color:${v.state === 'cleaning' ? 'var(--vwm-badge-ok,#15803d)' : 'var(--secondary-text-color)'}">${_esc(this._sanitize(v.state))}</span>
          ${v.battery ? `<span class="disc-bat">${_vwmIcon('battery')} ${_esc(v.battery)}%</span>` : ''}
          ${!canEdit ? '' : `<button class="maint-add-btn disc-add-btn" data-entity="${_esc(v.entity_id)}" style="padding:3px 10px;font-size:12px">${this._waterText("+ Add")}</button>`}
        </div>`).join('')}
      </div>` : '';

    const userDevsHtml = (this._userDevices || []).length > 0 ? `<div class="section-block"><div class="section-title">${_vwmIcon('plus')} ${this._waterText("Manually added")}</div>${this._userDevices.map(ud => `<div class="disc-row"><span class="disc-name">${_vwmEmojiIcon(this._deviceIcon(ud.icon))} ${_esc(this._sanitize(ud.name || this._hass?.states?.[ud.vacuum_entity]?.attributes?.friendly_name || ud.vacuum_entity))}</span><span class="disc-id">${_esc(ud.vacuum_entity)}</span><button class="maint-del-btn user-dev-remove" data-entity="${_esc(ud.vacuum_entity)}" title="${_esc(this._waterText("Remove"))}">${_vwmIcon('delete-outline')}</button></div>`).join('')}</div>` : '';

    return `
      <div class="tab-content">
        <div style="margin-bottom:16px">
          <div style="font-size:15px;font-weight:700;color:var(--bento-text);margin-bottom:4px">${_vwmIcon('cog-outline')} ${this._waterText("Settings")}</div>
          <div style="font-size:12px;color:var(--bento-text-secondary)">${this._waterText("Device management, tank reset methods and automations.")}</div>
        </div>

        ${canEdit ? '' : `<p class="vwm-readonly-note" role="note">${_vwmIcon('lock-outline')} ${this._lang === 'pl' ? 'Tylko administrator może zmieniać te ustawienia. Możesz je przeglądać.' : this._lang === 'it' ? 'Solo un amministratore può modificare queste impostazioni. Puoi vederle.' : 'Only an administrator can change these settings. You can view them.'}</p>`}
        <nav class="settings-toc" aria-label="${this._waterText('Settings sections')}">${[['robots','Robots'],['refill','Refilling'],['thresholds','Thresholds and reminders'],['notifications','Notifications'],['signals','Signals'],['calibration','Calibration and measurements'],['model','Model and capacity']].map(([id,label]) => `<a href="#vwm-settings-${id}" data-settings-anchor="${id}">${this._waterText(label)}</a>`).join('')}</nav>
        <section id="vwm-settings-robots" tabindex="-1"><details class="vwm-settings-group" data-settings-group="robots"${this._settingsGroupOpen('robots', devices) ? ' open' : ''}><summary><h3>${this._waterText('Robots')}</h3></summary>
        <!-- Device management -->
        <div style="background:var(--vwm-overlay-light,rgba(0,0,0,0.03));border:1.5px solid var(--vwm-border,#e5e7eb);border-radius:14px;padding:16px;margin-bottom:16px">
          <div style="font-size:14px;font-weight:700;color:var(--bento-text);margin-bottom:4px;display:flex;align-items:center;gap:8px">
             ${this._waterText("Devices")}
          </div>
          <div style="font-size:12px;color:var(--bento-text-secondary);margin-bottom:12px;line-height:1.5">
            ${this._waterText("Add, remove, or discover vacuum cleaners in Home Assistant.")}
          </div>
          ${userDevsHtml}
          ${fullTankTip}
          ${discoveredHtml}
          ${canEdit ? `<div class="section-block" style="margin-top:12px">
            <div class="section-title">${this._waterText("Manual vacuum addition")}</div>
            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:8px">
              <input type="text" id="manual-vacuum-entity" placeholder="vacuum.roborock_s7" style="flex:1;min-width:200px;padding:8px 12px;border:1.5px solid var(--bento-border,#e2e8f0);border-radius:8px;font-size:13px;background:var(--bento-card,#fff);color:var(--bento-text,#1e293b)">
              <button class="btn-primary" id="btn-add-manual-vacuum" style="padding:8px 16px;white-space:nowrap">${this._waterText("+ Add")}</button>
            </div>
            <p style="margin:6px 0 0;font-size:12px;color:var(--bento-text-secondary,#64748B)">${this._waterText("Enter vacuum entity_id if auto-discovery didn't find it")}</p>
          </div>` : ''}
        </div>

        </details></section><section id="vwm-settings-refill" tabindex="-1"><details class="vwm-settings-group" data-settings-group="refill"${this._settingsGroupOpen('refill', devices) ? ' open' : ''}><summary><h3>${this._waterText('Refilling')}</h3></summary>
        <!-- Refill methods -->
        <div style="background:var(--vwm-overlay-light,rgba(0,0,0,0.03));border:1.5px solid var(--vwm-border,#e5e7eb);border-radius:14px;padding:16px">
          <div style="font-size:14px;font-weight:700;color:var(--bento-text);margin-bottom:4px;display:flex;align-items:center;gap:8px">
            ${_vwmIcon('refresh')} ${this._waterText("Tank reset methods")}
          </div>
          <div style="font-size:12px;color:var(--bento-text-secondary);margin-bottom:12px;line-height:1.5">
            ${this._waterText("Choose how Home Assistant detects a possible refill. A lid or cleared alarm needs full-tank confirmation unless you declared a full-refill practice.")}
          </div>

          ${this._buildRefillMethodCard(device, data)}
        </div>
        </details></section>
        <section id="vwm-settings-thresholds" tabindex="-1"><details class="vwm-settings-group" data-settings-group="thresholds"${this._settingsGroupOpen('thresholds', devices) ? ' open' : ''}><summary><h3>${this._waterText('Thresholds and reminders')}</h3></summary>${this._buildThresholdSettings ? this._buildThresholdSettings(data) : ''}</details></section>
        <section id="vwm-settings-notifications" tabindex="-1"><details class="vwm-settings-group" data-settings-group="notifications"${this._settingsGroupOpen('notifications', devices) ? ' open' : ''}><summary><h3>${this._waterText('Notifications')}</h3></summary>${this._buildNotificationSettings(device)}</details></section>
        <section id="vwm-settings-signals" tabindex="-1"><details class="vwm-settings-group" data-settings-group="signals"${this._settingsGroupOpen('signals', devices) ? ' open' : ''}><summary><h3>${this._waterText('Signals')}</h3></summary>${this._buildSignalSummary(device)}</details></section>
        ${this._featureAllowed('measurements', 'visible', device) && this._featureAllowed('measurements', 'read', device) ? `<section id="vwm-settings-calibration" tabindex="-1"><details class="vwm-settings-group" data-settings-group="calibration"${this._settingsGroupOpen('calibration', devices) ? ' open' : ''}><summary><h3>${this._waterText('Calibration and measurements')}</h3></summary>
          <p data-learning-status>${this._waterText('Learning status')}: ${this._waterText('Learned tanks')} <b>${Math.max(0, Number(data.calibrationSamples) || 0)}</b> · ${this._waterText('Correction factor')} <b>×${this._formatUi().number(Number(data.calibrationFactor || 1), {maximumFractionDigits:2})}</b></p>${this._userRateCorrectionText(data) ? `<p data-user-rate-correction>${_esc(this._userRateCorrectionText(data))}</p>` : ''}
          ${this._buildCalibrationInfo(device, data)}${this._buildCustomMeasurements(device, data)}${this._buildPrivateMeasurements(device)}${this._buildCalibrationSharingSection(device, data)}
        </details></section>` : ''}
        <section id="vwm-settings-model" tabindex="-1"><details class="vwm-settings-group" data-settings-group="model"${this._settingsGroupOpen('model', devices) ? ' open' : ''}><summary><h3>${this._waterText('Model and capacity')}</h3></summary><button type="button" onclick="this.getRootNode().host._reprofileDevice()">${this._waterText("Refresh detected profile")}</button><div id="vwm-reprofile-status" role="status" aria-live="polite">${this._reprofileStatus && this._reprofileStatus.owner === device?.vacuum_entity ? _esc(this._reprofileStatus.text) : ''}</div><p>${this._waterText("Refresh updates robot recognition from Home Assistant. Your tank sizes, calibration, signal assignments and history are kept.")}</p>${this._buildSetupPanel(device, this._healthFor(device))}${this._buildDirtyTankSettings(device)}${this._buildModelDatabaseDetails()}</details></section>
        ${this._buildFeatureAccessEditor()}
        <p>${this._waterText('Card appearance and sensor overrides remain in the dashboard YAML editor.')}</p>
      </div>`;
  }

  _buildFeatureAccessEditor() {
    if (this._hass?.user?.is_admin !== true || !this._featureAccess?.policy) return '';
    const pl = this._lang === 'pl', it = this._lang === 'it', policy = this._featureAccess.policy;
    const labels = pl ? {water:'Woda',settings:'Ustawienia',measurements:'Pomiary',visible:'Widoczność',read:'Odczyt',execute:'Akcje',inherit:'Domyślne',household:'Domownicy',admin:'Administrator',selected_users:'Wybrani użytkownicy'}
      : it ? {water:'Acqua',settings:'Impostazioni',measurements:'Misure',visible:'Visibilità',read:'Lettura',execute:'Azioni',inherit:'Predefinito',household:'Persone di casa',admin:'Amministratore',selected_users:'Utenti scelti'} : {water:'Water',settings:'Settings',measurements:'Measurements',visible:'Visibility',read:'Read',execute:'Actions',inherit:'Default',household:'Household',admin:'Administrator',selected_users:'Selected users'};
    const rows = ['water','settings','measurements'].flatMap(feature => ['visible','read','execute'].map(operation => {
      const rule = policy.features?.[feature]?.[operation] || {mode:'inherit'};
      return `<fieldset data-access-row data-feature="${feature}" data-operation="${operation}"><legend>${_esc(labels[feature])} · ${_esc(labels[operation])}</legend>
        <select data-access-mode aria-label="${_esc(labels[feature]+' '+labels[operation])}">${['inherit','household','admin','selected_users'].map(mode => `<option value="${mode}" ${rule.mode === mode ? 'selected' : ''}>${_esc(labels[mode])}</option>`).join('')}</select>
        <label>${pl ? 'Identyfikatory użytkowników, po przecinku' : it ? 'ID degli utenti, separati da virgole' : 'User IDs, comma separated'} <input data-access-users value="${_esc((rule.user_ids || []).join(', '))}"></label>
        <label><input type="checkbox" data-access-limit ${Object.prototype.hasOwnProperty.call(rule, 'entity_ids') ? 'checked' : ''}> ${pl ? 'Ogranicz do wskazanych robotów (pusta lista: żaden)' : it ? 'Limita ai robot elencati (elenco vuoto: nessuno)' : 'Limit to listed robots (empty list: none)'}</label>
        <label>${pl ? 'Roboty: entity_id, po przecinku' : it ? 'ID delle entità dei robot, separati da virgole' : 'Robot entity IDs, comma separated'} <input data-access-entities value="${_esc((rule.entity_ids || []).join(', '))}"></label></fieldset>`;
    })).join('');
    return `<section id="vwm-settings-access"><details class="vwm-settings-group" data-settings-group="access"${this._settingsGroupOpen('access') ? ' open' : ''}><summary><h3>${pl ? 'Dostęp użytkowników' : it ? 'Accesso degli utenti' : 'User access'}</h3></summary><p>${pl ? 'Uprawnienia VWM kontrolują funkcje i dane udostępniane przez VWM. Stany natywnych encji pozostają dostępne zgodnie z uprawnieniami Home Assistanta; brak prawa do odkurzacza nie odbiera automatycznie prawa do jego sensora. Wywołania bez użytkownika działają tylko bez jawnych reguł.' : it ? "I permessi di VWM controllano le funzioni e i dati forniti da VWM. Gli stati delle altre entità restano disponibili secondo i permessi di Home Assistant; negare il robot non nega automaticamente il suo sensore. Le chiamate senza utente funzionano solo senza regole esplicite." : 'VWM permissions control features and data provided by VWM. Native entity states remain available according to Home Assistant permissions; denying the vacuum does not automatically deny its sensor. Calls without a user work only without explicit rules.'}</p><p>${pl ? 'Po zmianie tożsamości robota lub ponownym użyciu jego entity_id usuń ten identyfikator z danej reguły i zapisz, a następnie dodaj go ponownie i zapisz. Samo ponowne zapisanie starej reguły nie przyznaje dostępu nowemu robotowi.' : it ? "Se cambia l'identità di un robot o un ID entità viene riutilizzato, togli quell'ID dalla regola interessata e salva, poi aggiungilo di nuovo e salva. Salvare solo la vecchia regola non dà accesso al nuovo robot." : 'After a robot identity changes or an entity ID is reused, remove that ID from the affected rule and save, then add it again and save. Saving the old rule alone does not grant access to the new robot.'}</p>${rows}<button type="button" id="vwm-access-save">${pl ? 'Zapisz dostęp' : it ? "Salva l'accesso" : 'Save access'}</button><p id="vwm-access-status" role="status"></p></details></section>`;
  }

  _refillChoices(device) {
    const vacuum = (device && device.vacuum_entity) || '';
    const stored = this._serverState && this._serverState.settings && this._serverState.settings.refill_settings;
    if (stored && typeof stored === 'object' && stored[vacuum] && typeof stored[vacuum] === 'object') return { ...stored[vacuum] };
    const legacy = this._refillConfig[vacuum.replace('vacuum.', '')] || {};
    const choices = {};
    if (typeof legacy.buttonEntity === 'string') choices.button_entity = legacy.buttonEntity;
    if (typeof legacy.sensorEntity === 'string') choices.lid_entity = legacy.sensorEntity;
    return choices;
  }

  _refillEvidence(record) {
    if (!record || typeof record.full_confirmed !== 'boolean') return this._lang === 'pl' ? 'Starszy wpis — brak informacji o potwierdzeniu' : this._lang === 'it' ? 'Voce più vecchia: conferma non disponibile' : 'Older entry — confirmation unavailable';
    const status = record.full_confirmed ? (this._lang === 'pl' ? 'Pełne potwierdzone' : this._lang === 'it' ? 'Pieno confermato' : 'Full confirmed') : (this._lang === 'pl' ? 'Pełne niepotwierdzone' : this._lang === 'it' ? 'Pieno non confermato' : 'Full unconfirmed');
    const names = this._lang === 'pl'
      ? {lid:'otwarcie pokrywy', clean_tank_removed:'wyjęcie czystego zbiornika', lid_and_clean_tank_removed:'pokrywa i czysty zbiornik', refill_after_empty:'dolanie po alarmie pustego zbiornika', declared_full_refill_practice:'zadeklarowane pełne dolanie', card:'potwierdzenie na karcie', button:'potwierdzenie przyciskiem', service:'potwierdzenie przez usługę'}
      : this._lang === 'it' ? {lid:'coperchio aperto', clean_tank_removed:"serbatoio dell'acqua pulita tolto", lid_and_clean_tank_removed:"coperchio e serbatoio dell'acqua pulita", refill_after_empty:"rabbocco dopo l'allarme di vuoto", declared_full_refill_practice:'abitudine dichiarata di riempire del tutto', card:'confermato sulla scheda', button:'confermato con il pulsante', service:"confermato con l'azione"} : {lid:'lid opened', clean_tank_removed:'clean tank removed', lid_and_clean_tank_removed:'lid and clean tank', refill_after_empty:'refill after empty alarm', declared_full_refill_practice:'declared full refill practice', card:'confirmed on card', button:'confirmed by button', service:'confirmed by service'};
    const label = value => names[value] || value;
    const evidence = Array.isArray(record.evidence) ? record.evidence.map(label).join(', ') : '';
    return [status, record.full_reason && label(record.full_reason), evidence].filter(Boolean).join(' · ');
  }

  _buildRefillMethodCard(device, data = {}) {
    const vacuum = (device && device.vacuum_entity) || '';
    const choices = this._refillChoices(device);
    const legacy = this._refillConfig[vacuum.replace('vacuum.', '')] || {};
    const buttons = this._getInputButtons();
    const sensors = this._getDoorSensors();
    const selectedButton = choices.button_entity || '';
    const selectedLid = choices.lid_entity || (typeof device?.reset_door_sensor === 'string' ? device.reset_door_sensor : '');
    const withSelected = (list, id) => (id && !list.some(item => item.id === id) ? [{ id, name: id, state: this._getStateValue(id) || 'unavailable' }, ...list] : list);
    const buttonOpts = withSelected(buttons, selectedButton).map(b =>
      `<option value="${_esc(b.id)}" ${selectedButton === b.id ? 'selected' : ''}>${_esc(this._sanitize(b.name))}</option>`).join('');
    const sensorOpts = withSelected(sensors, selectedLid).map(item =>
      `<option value="${_esc(item.id)}" ${selectedLid === item.id ? 'selected' : ''}>${_esc(this._sanitize(item.name))} (${_esc(this._sanitize(item.state))})</option>`).join('');
    const autoAvailable = Boolean(device && (device.dock_error_sensor || device.dock_clean_water_sensor || device.water_error_sensor));
    const autoDefault = Boolean(device && (device.refill_on_clear || device.refill_on_clear_inferred));
    const autoChecked = typeof choices.auto_refill === 'boolean' ? choices.auto_refill : autoDefault;

    const statusOn = `<span style="color:var(--vwm-badge-ok,#15803d);font-size:12px;font-weight:600">${_vwmIcon('check-circle-outline')} ${this._waterText("On")}</span>`;
    const statusOff = `<span style="color:var(--vwm-text-muted,#9ca3af);font-size:12px">— ${this._waterText("Off")}</span>`;
    const cardSt = 'margin-bottom:10px;padding:14px;background:var(--vwm-bg,#fff);border-radius:12px;border:1.5px solid var(--vwm-border,#e5e7eb)';
    const labelSt = 'font-weight:700;font-size:13px;margin-bottom:6px;display:flex;align-items:center;gap:6px;flex-wrap:wrap';
    const descSt = 'font-size:12px;color:var(--vwm-text-secondary,#6b7280);line-height:1.5;margin-bottom:10px';
    const selectSt = 'width:100%;max-width:100%;min-width:0;padding:8px 12px;border:1.5px solid var(--vwm-border,#e5e7eb);border-radius:8px;font-size:12px;background:var(--vwm-bg,#fff);color:var(--vwm-text,#1e293b);font-family:var(--ha-font-family-body,var(--paper-font-body1_-_font-family,system-ui))';
    const btnSt = 'padding:7px 16px;border-radius:8px;font-size:12px;font-weight:600;cursor:pointer;font-family:var(--ha-font-family-body,var(--paper-font-body1_-_font-family,system-ui))';
    const btnSuccess = btnSt + ';background:rgba(34,197,94,0.12);color:var(--vwm-badge-ok,#15803d);border:1px solid rgba(34,197,94,0.3)';
    const legacyIds = [legacy.buttonAutoId, legacy.sensorAutoId].filter(id => typeof id === 'string' && id);
    const legacyNotice = legacyIds.length ? `
      <div style="${cardSt};border-color:rgba(245,158,11,0.4)">
        <div style="${descSt};margin-bottom:8px">${this._waterText('An earlier version created these automations:')} ${legacyIds.map(id => `<code>automation.${_esc(id)}</code>`).join(', ')}. ${this._waterText('The options above now reset the tank directly. If a helper with this name exists, the automation also sets it to 0; keep the automation if that helper is your own counter:')} <code>input_number.${_esc(vacuum.replace('vacuum.', ''))}_water_used_ml</code></div>
        <button id="vwm-refill-legacy-remove" style="${btnSt};background:rgba(239,68,68,0.08);color:#ef4444;border:1px solid rgba(239,68,68,0.2)">Remove old automation</button>
      </div>` : '';
    const refills = (data.refillHistory || []).slice(0, 5);
    const history = refills.length ? `<div style="font-size:12px;color:var(--vwm-text-secondary,#6b7280);margin-top:8px">${this._waterText('Recent refills')}: ${refills.map(r => `${_esc(this._formatReset(r.ts))} (${_esc(this._waterText(VWM_REFILL_SOURCE_LABEL[r.source] || r.source))} · ${_esc(this._refillEvidence(r))})`).join(', ')}</div>` : '';

    return `
      <div style="${cardSt}">
        <div style="${labelSt}">① ${this._waterText("Refilled button in this card")} ${statusOn}</div>
        <div style="${descSt};margin-bottom:0">${this._waterText("After filling the tank, press Refilled in the Water tab. You can also use the other refill methods.")}</div>
      </div>

      <div style="${cardSt}">
        <div style="${labelSt}">② ${this._waterText("Automatic from the dock")} ${autoAvailable ? (autoChecked ? statusOn : statusOff) : `<span style="color:var(--vwm-text-muted,#9ca3af);font-size:12px">${this._waterText("not available for this robot")}</span>`}</div>
        <div style="${descSt}">${this._waterText("A cleared empty-tank alarm starts a new balance. Confirm a full refill unless the full-refill practice was already enabled. Disable this option if the alarm can clear without refilling.")}</div>
        <label style="display:flex;gap:8px;align-items:center;font-size:12px">
          <input type="checkbox" id="vwm-refill-auto" ${autoChecked ? 'checked' : ''} ${autoAvailable ? '' : 'disabled'}>
          ${this._waterText("Refill automatically when the dock's empty-tank error clears")}
        </label>
      </div>

      <div style="${cardSt}">
        <div style="${labelSt}">③ ${this._waterText("Dashboard or physical button")} ${selectedButton ? statusOn : statusOff}</div>
        <div style="${descSt}">${this._waterText("Choose a Home Assistant button. Pressing it confirms a full refill. Add it to a dashboard or connect it to a physical button.")}</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
          <select id="vwm-refill-button" style="${selectSt};flex:1;min-width:180px">
            <option value="">${this._waterText("\u2014 Not used \u2014")}</option>
            ${buttonOpts}
          </select>
          <button id="refill-btn-create" style="${btnSuccess}">${this._waterText("+ Create input_button")}</button>
        </div>
      </div>

      <div style="${cardSt}">
        <div style="${labelSt}">④ ${this._waterText("Tank lid or door sensor")} ${selectedLid ? statusOn : statusOff}</div>
        <div style="${descSt}">${this._waterText("Closing the lid rebases the estimated level. Full-refill confirmation is required for nominal learning.")}</div>
        <select id="vwm-refill-lid" style="${selectSt}">
          <option value="">${this._waterText("\u2014 Not used \u2014")}</option>
          ${sensorOpts}
        </select>
      </div>

      <div style="${cardSt}">
        <div style="${labelSt}">⑤ ${this._waterText("Automation, script or NFC tag")}</div>
        <div style="${descSt};margin-bottom:6px">${this._waterText("Call this action from anything in Home Assistant:")}</div>
        <pre style="margin:0;padding:8px 10px;border-radius:8px;background:var(--vwm-overlay-light,rgba(0,0,0,0.04));color:var(--vwm-text,#1e293b);font-size:12px;white-space:pre-wrap;overflow-wrap:anywhere;user-select:all">action: ha_vacuum_water_monitor.mark_refilled
target:
  entity_id: ${_esc(vacuum)}</pre>
      </div>

      <div style="${cardSt}"><label><input type="checkbox" id="vwm-refill-full-practice" ${choices.full_refill_practice_confirmed === true ? 'checked' : ''} /> ${this._waterText('I always refill to the same full level after these automatic signals.')}</label>
        <p style="${descSt}">${this._waterText('This declaration qualifies future automatic refills for nominal learning. It does not measure millilitres or change old cycles. Leave it OFF if a lid or cleared error can occur without a full refill.')}</p></div>
      <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
        <button class="btn-primary" id="vwm-refill-save" style="padding:8px 16px">${this._waterText("Save refill options")}</button>
        <span id="vwm-refill-status" role="status" aria-live="polite" style="font-size:12px"></span>
      </div>
      ${history}
      ${legacyNotice}`;
  }

  async _saveRefillChoices(device) {
    const sr = this.shadowRoot;
    const status = sr.getElementById('vwm-refill-status');
    const auto = sr.getElementById('vwm-refill-auto');
    const button = sr.getElementById('vwm-refill-button')?.value || null;
    const lid = sr.getElementById('vwm-refill-lid')?.value || null;
    if (!this._hass || !device?.vacuum_entity) return false;
    const shortId = device.vacuum_entity.replace('vacuum.', '');
    const legacyBefore = { ...(this._refillConfig[shortId] || {}) };
    const lidBefore = ((this._userDevices || []).find(d => d && d.vacuum_entity === device.vacuum_entity) || {}).reset_door_sensor;
    let saved = false;
    try {
      const result = await this._hass.callWS({
        type: `${VWM_DOMAIN}/set_refill_settings`,
        vacuum_entity: device.vacuum_entity,
        auto_refill: auto && !auto.disabled ? auto.checked : null,
        button_entity: button,
        lid_entity: lid,
        ...(sr.getElementById("vwm-refill-full-practice") ? {full_refill_practice_confirmed: sr.getElementById("vwm-refill-full-practice").checked} : {}),
      });
      saved = true;
      if (result && result.settings) {
        this._serverState.settings = result.settings;
        this._applyServerSettings();
      }
      if (result?.bindings_refreshed === false) this._bindingRefreshState = 'failed';
      // Bindings made by the pre-5.7 card: the legacy button/lid config and a lid in
      // the user device must not keep a removed choice active.
      if (legacyBefore.buttonEntity || legacyBefore.sensorEntity) {
        const next = { ...(this._refillConfig[shortId] || legacyBefore) };
        delete next.buttonEntity;
        delete next.sensorEntity;
        this._refillConfig[shortId] = next;
        const cleared = await this._saveRefillConfig(shortId, {buttonEntity:null, sensorEntity:null});
        if (!cleared.ok) throw cleared.error;
      }
      const userDevice = (this._userDevices || []).find(d => d && d.vacuum_entity === device.vacuum_entity);
      if (userDevice && lidBefore && lidBefore !== lid) {
        await this._upsertUserDevicePatch(device, { reset_door_sensor: null });
      }
      if (result?.bindings_refreshed === false) { this._lastHtml = ''; this._render({preserveDraft:true}); }
      const currentStatus = sr.getElementById('vwm-refill-status') || status;
      if (currentStatus) { currentStatus.textContent = result?.bindings_refreshed === false ? this._bindingRefreshMessage() : this._waterText("Saved. Refill options apply right away."); currentStatus.style.color = '#22c55e'; }
      return true;
    } catch (err) {
      if (status) { status.textContent = saved ? (this._lang === 'pl' ? 'Opcje zapisano, ale usunięcie starych powiązań nie powiodło się. Spróbuj ponownie.' : this._lang === 'it' ? 'Opzioni salvate, ma non è stato possibile rimuovere i vecchi collegamenti. Riprova.' : 'Options saved, but old bindings could not be removed. Please retry.') : this._waterText('Could not save. Try again.'); status.style.color = '#ef4444'; }
      return false;
    }
  }

  async _removeLegacyRefillAutomations(device) {
    const shortId = ((device && device.vacuum_entity) || '').replace('vacuum.', '');
    const legacy = this._refillConfig[shortId] || {};
    for (const key of ['buttonAutoId', 'sensorAutoId']) {
      const id = legacy[key];
      if (typeof id !== 'string' || !id) continue;
      try {
        await this._hass.callApi('DELETE', `config/automation/config/${encodeURIComponent(id)}`);
      } catch (err) {
        // Already removed by hand, or automations.yaml is not UI-managed.
        console.warn('[ha-vacuum-water-monitor] old refill automation not removed:', id, err);
      }
      delete legacy[key];
    }
    this._refillConfig[shortId] = legacy;
    const cleared = await this._saveRefillConfig(shortId, {buttonAutoId:null, sensorAutoId:null});
    if (!cleared.ok) this._toast(this._lang === 'pl' ? 'Nie zapisano zmian starych automatyzacji.' : this._lang === 'it' ? 'Impossibile salvare le modifiche alle vecchie automazioni.' : 'Could not save old automation changes.', true);
    this._render();
  }

  // ── SIGNAL MAPPING ─────────────────────────────────────────────────────────

  // Roles offered for manual assignment, in the order they are rendered.
  _signalRoleCatalog() {
    return [
      ['status_sensor', 'Vacuum status'],
      ['area_sensor', 'Cleaned area'],
      ['duration_sensor', 'Cleaning time'],
      ['wash_completed_sensor', 'Completed mop washes (absolute integer counter)'],
      ['mop_mode_entity', 'Mop mode'],
      ['mop_intensity_entity', 'Water output level'],
      ['cleaning_mode_entity', 'Cleaning mode'],
      ['mop_attached_sensor', 'Mop attached'],
      ['water_box_attached_sensor', 'Water tank attached'],
      ['water_shortage_sensor', 'Water shortage'],
      ['dock_clean_water_sensor', 'Dock clean-water tank status'],
      ['dock_dirty_water_sensor', 'Dock dirty-water tank status'],
    ];
  }

  // Roles the backend accepts as an override — mirrors _DIRECT_SIGNAL_FIELDS so
  // the card never binds a stored override the tick would ignore, and never
  // writes a non-signal device field from stored settings.
  _overridableSignalRoles() {
    return new Set([
      'status_sensor', 'cleaning_active_sensor', 'area_sensor', 'duration_sensor', 'wash_completed_sensor',
      'mop_mode_entity', 'mop_intensity_entity', 'cleaning_mode_entity',
      'mop_attached_sensor', 'water_box_attached_sensor', 'water_box_detached_sensor',
      'water_shortage_sensor', 'dock_clean_water_sensor', 'dock_dirty_water_sensor',
      'dock_error_sensor', 'dock_status_sensor', 'water_error_sensor',
      'tank_level_sensor', 'dock_tank_level_sensor',
    ]);
  }

  _signalOverridesFor(vacuumEntity) {
    const all = this._serverState?.settings?.signal_overrides;
    if (!all || typeof all !== 'object') return {};
    const entry = all[String(vacuumEntity || '')];
    return entry && typeof entry === 'object' ? entry : {};
  }

  _buildSignalSummary(device) {
    const roles = this._signalRoleCatalog().map(([role]) => role);
    const overrides = this._signalOverridesFor(device?.vacuum_entity || '');
    const manual = roles.filter(role => overrides[role]).length;
    const automatic = roles.filter(role => !overrides[role] && device?.signals?.[role]).length;
    return `<details class="signal-summary"><summary>${manual + automatic} ${this._waterText('signals')}: ${automatic} ${this._waterText('automatic')}, ${manual} ${this._waterText('manual')}</summary>${this._buildSignalMappingSection(device)}</details>`;
  }

  _buildSignalMappingSection(device) {
    const sectionSt = 'background:var(--vwm-overlay-light,rgba(0,0,0,0.03));border:1.5px solid var(--vwm-border,#e5e7eb);border-radius:14px;padding:16px;margin-bottom:16px';
    const header = `
      <div style="font-size:14px;font-weight:700;color:var(--bento-text);margin-bottom:4px;display:flex;align-items:center;gap:8px">
        ${_vwmIcon('link-variant')} ${this._waterText("Signal mapping")}
      </div>
      <div style="font-size:12px;color:var(--bento-text-secondary);margin-bottom:12px;line-height:1.5">
        ${this._waterText("Signals are detected automatically. Choose a signal here to replace automatic detection; choose Automatic to restore it.")}
        <p>${this._waterText("Tank status reports conditions such as empty or missing, not the volume in ml. Recognized states depend on the integration. Water remaining may be estimated; a volume sensor measures it.")}</p>
      </div>`;

    const vacId = String(device?.vacuum_entity || '');
    if (!vacId) {
      return `
        <div style="${sectionSt}">
          ${header}
          <div style="font-size:12px;color:var(--bento-text-secondary);line-height:1.5">${this._waterText("Add a robot first. Signal assignments are stored for each robot separately.")}</div>
        </div>`;
    }

    const signals = device?.signals && typeof device.signals === 'object' ? device.signals : {};
    const overrides = this._signalOverridesFor(vacId);
    const ambiguous = new Set((Array.isArray(device?.ambiguous_roles) ? device.ambiguous_roles : []).map(role => String(role)));
    const siblings = (Array.isArray(device?.sibling_entities) ? device.sibling_entities : [])
      .filter(entry => entry && typeof entry === 'object' && entry.entity_id);

    const optionLabel = (entry) => {
      const entityId = String(entry.entity_id);
      const name = this._sanitize(String(entry.name || entityId));
      const extras = [entry.device_class, entry.unit_of_measurement]
        .filter(value => value != null && String(value) !== '')
        .map(value => this._sanitize(String(value)));
      return `${name} \u2014 ${entityId}${extras.length ? ' \u00B7 ' + extras.join(' \u00B7 ') : ''}`;
    };

    const rowSt = 'padding:10px 12px;margin-bottom:8px;background:var(--vwm-bg,#fff);border:1.5px solid var(--vwm-border,#e5e7eb);border-radius:10px';
    const rowWarnSt = 'padding:10px 12px;margin-bottom:8px;background:rgba(245,158,11,0.08);border:1.5px solid rgba(245,158,11,0.45);border-radius:10px';
    const selectSt = 'width:100%;margin-top:6px;padding:7px 10px;border:1.5px solid var(--vwm-border,#e5e7eb);border-radius:8px;font-size:12px;background:var(--vwm-bg,#fff);color:var(--vwm-text,#1e293b);font-family:var(--ha-font-family-body,var(--paper-font-body1_-_font-family,system-ui))';
    const labelSt = 'font-size:12px;font-weight:700;color:var(--bento-text)';

    const descriptor = this._backendDescriptor(device);
    const explicit = this._explicitDeviceKeys(device);
    const dreameTankRoles = {
      dock_clean_water_sensor: 'clean_water_tank_status_sensor',
      dock_dirty_water_sensor: 'dirty_water_tank_status_sensor',
    };
    const rows = this._signalRoleCatalog().map(([role, label]) => {
      const current = String(overrides[role] || '');
      const dreameRole = dreameTankRoles[role];
      const discoveredStatus = device?.integration_adapter === 'dreame_vacuum' && dreameRole && !explicit.has(role) && !explicit.has('signals')
        ? descriptor?.signals?.[dreameRole] || signals[dreameRole] : '';
      const automatic = current ? '' : String(device?.[role] || signals[role] || discoveredStatus || '');
      const listed = siblings.some(entry => String(entry.entity_id) === current);
      const options = [`<option value=""${current ? '' : ' selected'}>${this._waterText("Automatic")}${automatic ? ` — ${_esc(automatic)}` : ''}</option>`];
      if (current && !listed) {
        const gone = this._hass?.states && !this._hass.states[current];
        options.push(`<option value="${_esc(current)}" selected>${_esc(current)} (${gone
          ? (this._lang === 'pl' ? 'encja nie istnieje — wybierz ponownie' : this._lang === 'it' ? "l'entità non esiste: sceglila di nuovo" : 'entity does not exist — choose again')
          : this._waterText("currently bound")})</option>`);
      }
      for (const entry of siblings) {
        const entityId = String(entry.entity_id);
        if (role === 'wash_completed_sensor' && !/^(sensor|counter)\./.test(entityId)) continue;
        options.push(`<option value="${_esc(entityId)}"${entityId === current ? ' selected' : ''}>${_esc(optionLabel(entry))}</option>`);
      }
      // Once the user has assigned this role by hand, the backend's ambiguity
      // is settled — keeping the warning would make a resolved row look broken.
      const isAmbiguous = ambiguous.has(role) && !overrides[role];
      return `
        <div style="${isAmbiguous ? rowWarnSt : rowSt}">
          <div style="${labelSt}">
            ${_esc(this._waterText(label))}
            ${isAmbiguous ? `<span style="margin-left:6px;font-size:12px;font-weight:600;color:#b45309">${_vwmIcon('alert-outline')} ${this._waterText("several candidates found — please confirm")}</span>` : ''}
          </div>
          <select class="vwm-signal-select" id="vwm-signal-${_esc(role)}" data-role="${_esc(role)}" style="${selectSt}">
            ${options.join('')}
          </select>
        </div>`;
    }).join('');

    const noSiblings = siblings.length === 0 ? `
      <div style="margin-bottom:10px;padding:10px 14px;background:rgba(245,158,11,0.1);border:1.5px solid rgba(245,158,11,0.25);border-radius:10px;font-size:12px;line-height:1.5;color:var(--vwm-text,#1e293b)">
        ${_vwmIcon('alert-outline')} ${this._waterText("Home Assistant reports no assignable entities for")} <strong>${_esc(vacId)}</strong>. ${this._waterText("The robot’s sensors must belong to the same HA device before they can be selected here.")}
      </div>` : '';

    return `
      <div style="${sectionSt}">
        ${header}
        ${noSiblings}
        ${rows}
        <div style="${rowSt}">
          <label for="vwm-former-volume-sensor" style="${labelSt}">${this._lang === 'pl' ? 'Dawny czujnik objętości dla wyuczonego modelu' : this._lang === 'it' ? 'Sensore di volume usato in passato per il modello appreso' : 'Former volume sensor for the learned model'}</label>
          <p>${this._lang === 'pl' ? 'Podaj identyfikator wcześniej używanego czujnika, aby korzystać z jego modelu po odłączeniu i kolejnym potwierdzonym pełnym dolaniu.' : this._lang === 'it' ? "Inserisci l'entità del sensore usato in passato per usare il suo modello appreso dopo averlo scollegato e aver confermato un nuovo riempimento completo." : 'Enter the previously used sensor entity to use its learned model after disconnecting it and confirming a new full refill.'}</p>
          <input id="vwm-former-volume-sensor" type="text" placeholder="sensor.example" value="${_esc((this._serverState?.settings?.configured_devices || []).find(item => item.vacuum_entity === vacId)?.physical_learning_source_sensor ?? device?.physical_learning_source_sensor ?? '')}" style="${selectSt}">
          <button type="button" id="vwm-former-volume-save">${this._waterText('Save')}</button><span id="vwm-former-volume-status" role="status" aria-live="polite"></span>
        </div>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:10px">
          <button id="vwm-signal-save" style="padding:8px 16px;border:none;border-radius:8px;background:#3b82f6;color:#fff;font-weight:600;font-size:12px;cursor:pointer;font-family:var(--ha-font-family-body,var(--paper-font-body1_-_font-family,system-ui))">${_vwmIcon('content-save-outline')} ${this._waterText("Save signal mapping")}</button>
          <span id="vwm-signal-status" role="status" aria-live="polite" style="font-size:12px;color:var(--bento-text-secondary)"></span>
        </div>
      </div>`;
  }

  // ── MULTI-DEVICE TABS ──────────────────────────────────────────────────────

  _buildDeviceTabs(devices) {
    if (devices.length <= 1) return '';
    return `<div class="device-tabs${devices.length > 4 ? ' many' : ''}" role="group" aria-label="${this._lang === 'pl' ? 'Roboty' : this._lang === 'it' ? 'Robot' : 'Robots'}">
      ${devices.map((d, i) => `<button class="dtab ${i === this._activeDeviceIdx ? 'dtab-active' : ''}" data-didx="${i}" title="${_esc(this._sanitize(d.name || this._waterText('Device') + ' ' + (i+1)))}">${_vwmEmojiIcon(this._deviceIcon(d.icon))} ${_esc(this._sanitize(d.name || this._waterText('Device') + ' ' + (i+1)))}</button>`).join('')}
    </div>`;
  }

  // ── MAIN RENDER ───────────────────────────────────────────────────────────

  _bindingRefreshMessage() {
    return this._lang === 'pl' ? 'Zapisano, ale nie udało się odświeżyć powiązań. Spróbuj odświeżyć ponownie.' : this._lang === 'it' ? "Salvato, ma non è stato possibile aggiornare i collegamenti. Ripeti l'aggiornamento." : 'Saved, but bindings could not be refreshed. Retry the refresh.';
  }

  async _retryBindingRefresh() {
    try {
      const result = await this._hass.callWS({type:`${VWM_DOMAIN}/refresh_bindings`});
      if (result?.bindings_refreshed !== true) throw new Error('Refresh failed');
      if (result.settings) this._serverState.settings = result.settings;
      if (result.vacuums) this._discoveredVacuums = result.vacuums;
      if (result.balance_links) this._balanceLinks = result.balance_links;
      this._bindingRefreshState = 'recovered';
      this._localMeasurementStatus = null;
      this._reprofileStatus = null;
      this._applyServerSettings();
    } catch (_) { this._bindingRefreshState = 'failed'; }
    this._lastHtml = '';
    this._render({preserveDraft:true});
  }

  _render({ preserveDraft = false } = {}) {
    const draft = preserveDraft ? this._captureDraftState() : null;
    if (!this._hass) return;
    vwmApplyTheme(this);
   try {
    const devices = this._getDevices();
    const device = this._selectedDevice(devices) || {};
    if (devices.length && !devices[this._activeDeviceIdx]) this._activeDeviceIdx = 0;
    const data = Object.keys(device).length ? this._calcDeviceData(device) : {};

    const cfg = {...this._config, compact:this._variant() !== 'full'};
    const status = data.vacState !== undefined ? this._getStatus(data, cfg) : { label: '--', color: '#6b7280', icon: '' };

    // Tabs definition
    const tabs = [
      { id: 'water', icon: 'water', label: 'Water' },
      { id: 'history', icon: 'calendar-month-outline', label: 'History' },
      { id: 'maintenance', icon: 'wrench', label: 'Maintenance' },
      { id: 'settings', icon: 'cog-outline', label: 'Settings' },
    ].filter(tab => (!Array.isArray(cfg.tabs) || cfg.tabs.includes(tab.id)) &&
      (tab.id !== 'settings' || (this._featureAllowed('settings', 'visible', device) && this._featureAllowed('settings', 'read', device))));
    if (!tabs.length) tabs.push({id:'water', icon:'', label:'Water'});
    if (!tabs.some(tab => tab.id === this._activeTab)) this._activeTab = tabs[0].id;

    const tabNav = `<div class="tab-nav" role="tablist">
      ${tabs.map(t => `<button class="tab-btn ${this._activeTab === t.id ? 'tab-active' : ''}" data-tab="${t.id}" role="tab" id="vwm-tab-${t.id}" aria-controls="vwm-tab-panel" tabindex="${this._activeTab === t.id ? 0 : -1}" aria-selected="${this._activeTab === t.id}" aria-pressed="${this._activeTab === t.id}"><span aria-hidden="true" class="tab-icon">${t.icon ? _vwmIcon(t.icon) : ''}</span> ${_esc(this._waterText(t.label))}</button>`).join('')}
    </div>`;

    const badgeTone = status.color === '#ef4444' ? 'crit' : status.color === '#f59e0b' ? 'warn' : status.color === '#22c55e' ? 'ok' : 'unknown';
    const deviceHeader = devices.length > 0 ? `
      <div class="device-header">
        <div><div class="device-name">${_vwmEmojiIcon(this._deviceIcon(device.icon))} ${_esc(this._sanitize(device.name || this._waterText('Vacuum')))}</div>${data.profileKey && data.profileKey !== 'generic' && CALIBRATION_DATA[data.profileKey]?.label ? `<div>${this._waterText('Model')}: ${_esc(CALIBRATION_DATA[data.profileKey].label)}</div>` : ''}</div>
        ${data.vacState !== undefined ? `<div class="status-badge" style="background:${status.color}20;color:var(--vwm-badge-${badgeTone},${status.color});border:1px solid ${status.color}40">${status.icon ? _vwmIcon(status.icon) : ''} ${status.label}</div>` : ''}
      </div>` : '';

    let tabContent = '';
    if (cfg.compact && !this._compactExpanded) tabContent = devices.length ? this._buildWaterTab(device, data) : `<div class="empty-state">${this._t.noDevices}<br>${this._t.addVacuum}<button type="button" id="vwm-expand" data-r6-open>${this._lang==='pl'?'Otwórz pełną kartę':this._lang==='it' ? 'Apri la scheda completa' : 'Open full card'}</button></div>`;
    else if (this._activeTab === 'water') tabContent = devices.length
      ? this._buildWaterTab(device, data)
      : `<div class="empty-state">${this._t.noDevices}<br>${this._t.addVacuum}</div>`;
    else if (this._activeTab === 'maintenance') tabContent = this._buildMaintenanceTab(device, data);
    else if (this._activeTab === 'history') tabContent = this._buildHistoryTab(device, data);
    else if (this._activeTab === 'stats') tabContent = this._buildStatsTab(devices);
    else if (this._activeTab === 'database') tabContent = this._buildDatabaseTab();
    else if (this._activeTab === 'settings') tabContent = this._buildSettingsTab(device, data);
    const configured = Array.isArray(cfg.devices) ? cfg.devices : [cfg];
    const blockedConfiguredRobot = configured.some(d => this._isAmbiguousConfiguredVacuum(d));
    const restrictedCandidates = this._featureAccess && this._getDeviceCandidates().some(candidate =>
      !this._featureAllowed('water', 'visible', candidate) || !this._featureAllowed('water', 'read', candidate));
    if (!devices.length && restrictedCandidates) tabContent = `<div class="empty-state" role="status">${this._lang === 'pl' ? 'Brak dostępnych robotów.' : this._lang === 'it' ? 'Nessun robot disponibile.' : 'No available robots.'}</div>`;
    if (!devices.length && blockedConfiguredRobot) tabContent = `<div class="empty-state">${this._lang === 'pl' ? 'Wybór robota wymaga aktualizacji.' : this._lang === 'it' ? 'La scelta dei robot va aggiornata.' : 'The robot selection needs updating.'}</div>`;

    if (!this.preview && !this._serverReady && !this._accessDenied) tabContent = this._serverLoadError
      ? `<div role="alert">${this._lang==='pl'?'Nie udało się wczytać danych.':this._lang==='it' ? 'Impossibile caricare i dati.' : 'Could not load data.'} <button type="button" data-server-retry>${this._lang==='pl'?'Spróbuj ponownie':this._lang==='it' ? 'Riprova' : 'Retry'}</button></div>`
      : cfg.compact && !this._compactExpanded
        ? `<div class="vwm-compact vwm-skeleton ${this._variant()==='tile'?'vwm-tile':''}" role="status" aria-label="${this._lang==='pl'?'Ładowanie danych':this._lang==='it' ? 'Caricamento dei dati' : 'Loading data'}"><span class="vwm-icon" aria-hidden="true"></span><span class="vwm-skeleton-lines" aria-hidden="true"><i></i><i></i></span></div>`
        : `<div role="status">${this._lang==='pl'?'Ładowanie danych…':this._lang==='it' ? 'Caricamento dei dati…' : 'Loading data…'}</div>`;
    const cardOnly = !this.preview && !!this._backendMissing;
    if (cardOnly) tabContent = this._cardOnlyHtml(!(cfg.compact && !this._compactExpanded));
    if (this._viewVacuum && this._serverReady) tabContent = `<div class="empty-state" role="status">${this._lang==='pl'?'Wybrany robot nie jest dostępny.':this._lang==='it' ? 'Il robot scelto non è disponibile.' : 'The selected robot is unavailable.'}</div>`;
    if (this._accessDenied) tabContent = `<div role="alert">${this._lang === 'pl' ? 'Brak dostępu. Skontaktuj się z administratorem.' : this._lang === 'it' ? 'Accesso negato. Rivolgiti a un amministratore.' : 'Access denied. Contact an administrator.'}</div>`;
    const deviceTabsHtml = this._buildDeviceTabs(devices);

    const _newHtml = `
      <style>${HA_VACUUM_WATER_MONITOR_BENTO_CSS}
/* === HA Tools split — premium banners (donate / intro / prereq) === */

/* Donation footer — diamond top */
.donate-section { margin:8px 0 0; padding:4px 0; background:none; border:0; box-shadow:none; min-height:0; display:flex; gap:8px; align-items:center; flex-wrap:wrap; }
.donate-section a { font-size:12px; color:var(--secondary-text-color,#64748b); font-weight:400; text-decoration:underline; }
.donate-section .support-dismiss { margin-left:auto; padding:2px 6px; border:0; background:none; color:var(--secondary-text-color,#64748b); cursor:pointer; }

/* Prereq banner — premium */
.prereq-banner {  display: flex; align-items: flex-start; gap: 14px; padding: 16px 20px;  border-radius: var(--bento-radius-sm, 12px); margin: 0 0 16px;  font-size: 13px; line-height: 1.55; border: 1px solid;  font-family: var(--ha-font-family-body,var(--paper-font-body1_-_font-family,system-ui)); letter-spacing: -0.005em;  position: relative; overflow: hidden;}
.prereq-banner::before {  content: ''; position: absolute; left: 0; top: 0; bottom: 0; width: 3px;}
.prereq-banner.prereq-error { background: rgba(239,68,68,0.06); border-color: rgba(239,68,68,0.25); color: #991b1b; }
.prereq-banner.prereq-error::before { background: linear-gradient(180deg, #ef4444, #f87171); }
.prereq-banner.prereq-info  { background: rgba(99,102,241,0.06); border-color: rgba(99,102,241,0.25); color: #4338ca; }
.prereq-banner.prereq-info::before  { background: linear-gradient(180deg, #6366f1, #8b5cf6); }
.prereq-banner .prereq-icon { font-size: 22px; line-height: 1; padding-top: 2px; flex-shrink: 0; }
.prereq-banner .prereq-text { flex: 1; min-width: 0; }
.prereq-banner .prereq-text strong { font-weight: 700; letter-spacing: -0.01em; }
.prereq-banner code {  background: rgba(0,0,0,0.06); padding: 1px 7px; border-radius: 5px;  font-size: 12px; font-family: 'JetBrains Mono', ui-monospace, monospace;  border: 1px solid rgba(0,0,0,0.08);}
.prereq-banner .prereq-cta {  display: inline-flex; align-items: center; padding: 8px 16px; border-radius: 10px;  background: linear-gradient(135deg, #6366f1, #8b5cf6); color: #fff !important;  text-decoration: none; font-weight: 700; font-size: 12.5px; flex-shrink: 0;  letter-spacing: -0.005em;  box-shadow: 0 4px 14px -2px rgba(99,102,241,0.45);  transition: all 0.2s cubic-bezier(0.4,0,0.2,1);}
.prereq-banner .prereq-cta:hover { transform: translateY(-1px); box-shadow: 0 8px 24px -4px rgba(99,102,241,0.6); }
:host(.bento-dark) .prereq-banner.prereq-error { background: rgba(248,113,113,0.10); border-color: rgba(248,113,113,0.30); color: #fca5a5; }
:host(.bento-dark) .prereq-banner.prereq-info { background: rgba(129,140,248,0.10); border-color: rgba(129,140,248,0.30); color: #c7d2fe; }
:host(.bento-dark) .prereq-banner code { background: rgba(255,255,255,0.06); border-color: rgba(255,255,255,0.10); }
@media (max-width: 600px) {  .prereq-banner { flex-direction: column; align-items: stretch; padding-left: 20px; }  .prereq-banner .prereq-cta { align-self: flex-start; } }

/* First-run intro banner — premium */
.intro-banner {  position: relative; padding: 18px 52px 18px 22px; margin: 0 0 18px;  background: linear-gradient(135deg, rgba(99,102,241,0.08), rgba(236,72,153,0.06));  border: 1px solid rgba(99,102,241,0.20);  border-radius: var(--bento-radius-sm, 12px);  font-size: 13px; line-height: 1.55; overflow: hidden;  font-family: var(--ha-font-family-body,var(--paper-font-body1_-_font-family,system-ui)); letter-spacing: -0.005em;  animation: bentoSlideIn 0.4s cubic-bezier(0.4, 0, 0.2, 1);}
.intro-banner::before {  content: ''; position: absolute; top: 0; left: 0; right: 0; height: 3px;  background: linear-gradient(90deg, #6366f1, #8b5cf6, #ec4899);}
.intro-banner .intro-headline {  font-weight: 700; font-size: 14.5px; margin-bottom: 10px; letter-spacing: -0.02em;  background: linear-gradient(135deg, #6366f1, #ec4899);  -webkit-background-clip: text; background-clip: text; color: transparent;  display: flex; align-items: center; gap: 8px;}
.intro-banner .intro-steps {  margin: 8px 0 0; padding: 0; list-style: none; counter-reset: introstep;}
.intro-banner .intro-steps li {  margin-bottom: 8px; line-height: 1.55; color: var(--bento-text, #0c0a09);  padding-left: 32px; position: relative; counter-increment: introstep;  font-size: 12.5px;}
.intro-banner .intro-steps li::before {  content: counter(introstep); position: absolute; left: 0; top: -1px;  width: 22px; height: 22px; border-radius: 50%;  background: var(--bento-card, #fff); border: 1px solid rgba(99,102,241,0.25);  display: flex; align-items: center; justify-content: center;  font-size: 12px; font-weight: 800; color: #6366f1;  font-family: 'JetBrains Mono', ui-monospace, monospace;  font-feature-settings: 'tnum' 1;}
.intro-banner .intro-dismiss {  position: absolute; top: 12px; right: 14px;  background: var(--bento-card, transparent); border: 1px solid var(--bento-border, transparent);  cursor: pointer; font-size: 14px; line-height: 1;  color: var(--bento-text-secondary, #64748B);  padding: 4px 8px; border-radius: 999px;  transition: all 0.15s ease;}
.intro-banner .intro-dismiss:hover {  background: var(--bento-bg-2, #e7e5e4); color: var(--bento-text, #0c0a09);  transform: rotate(90deg);}
:host(.bento-dark) .intro-banner { background: linear-gradient(135deg, rgba(129,140,248,0.14), rgba(244,114,182,0.10)); border-color: rgba(129,140,248,0.30); }
:host(.bento-dark) .intro-banner .intro-headline { background: linear-gradient(135deg, #a5b4fc, #f9a8d4); -webkit-background-clip: text; background-clip: text; color: transparent; }
:host(.bento-dark) .intro-banner .intro-steps li { color: #fafaf9; }
:host(.bento-dark) .intro-banner .intro-steps li::before { background: #16161f; border-color: rgba(129,140,248,0.35); color: #a5b4fc; }
:host(.bento-dark) .intro-banner .intro-dismiss { background: #16161f; border-color: #27272f; color: #d6d3d1; }
:host(.bento-dark) .intro-banner .intro-dismiss:hover { background: #27272f; color: #fafaf9; }


        .tank-empty { margin:8px auto; font-weight:600; text-align:center; color:var(--vwm-crit-text-computed,#b91c1c); overflow-wrap:break-word; max-width:16rem; }
        .water-alert { border:1px solid var(--error-color,#ef4444); background:rgba(239,68,68,.06); padding:14px; border-radius:12px; overflow-wrap:break-word; margin-bottom:12px; }
        .water-alert ul { padding-left:20px; } .water-alert li { margin:8px 0; } .water-alert small { color:var(--secondary-text-color,#64748b); }
        .water-alert button { min-height:44px; color:inherit; background:var(--bento-card); border:1px solid var(--bento-border); border-radius:8px; padding:8px 12px; }
        * { box-sizing: border-box; }

        
/* ===== BENTO DESIGN SYSTEM (local fallback) ===== */

:host {
  --bento-primary: #3B82F6;
  --bento-primary-hover: #2563EB;
  --bento-primary-light: rgba(59, 130, 246, 0.08);
  --bento-success: #10B981;
  --bento-success-light: rgba(16, 185, 129, 0.08);
  --bento-error: #EF4444;
  --bento-error-light: rgba(239, 68, 68, 0.08);
  --bento-warning: #F59E0B;
  --bento-warning-light: rgba(245, 158, 11, 0.08);
  --bento-bg: var(--primary-background-color, #F8FAFC);
  --bento-card: var(--card-background-color, #FFFFFF);
  --bento-border: var(--divider-color, #E2E8F0);
  --bento-text: var(--primary-text-color, #1E293B);
  --bento-text-secondary: var(--secondary-text-color, #64748B);
  --bento-text-muted: var(--secondary-text-color, #57534e);
  --bento-radius-xs: 6px;
  --bento-radius-sm: 10px;
  --bento-radius-md: 16px;
  --bento-shadow-sm: 0 1px 3px rgba(0,0,0,0.04), 0 1px 2px rgba(0,0,0,0.06);
  --bento-shadow-md: 0 4px 12px rgba(0,0,0,0.05), 0 2px 4px rgba(0,0,0,0.04);
  --bento-shadow-lg: 0 8px 25px rgba(0,0,0,0.06), 0 4px 10px rgba(0,0,0,0.04);
  --bento-transition: all 0.2s cubic-bezier(0.4, 0, 0.2, 1);
}

:host {
  display: block;
  font-family: var(--ha-font-family-body,var(--paper-font-body1_-_font-family,system-ui));
  --vwm-bg: var(--bento-card);
  --vwm-text: var(--bento-text);
  --vwm-text-secondary: var(--bento-text-secondary);
  --vwm-text-muted: var(--bento-text-muted);
  --vwm-border: var(--bento-border);
  --vwm-surface: var(--bento-bg);
  --vwm-overlay-light: var(--bento-primary-light);
  --vwm-overlay-medium: rgba(0,0,0,0.08);
}
        .card { background: var(--bento-card) !important; border-radius: 16px; padding: 16px; color: var(--bento-text); line-height:1.45;
  border: 1px solid var(--bento-border) !important;
  border-radius: var(--bento-radius-md) !important;
  box-shadow: var(--bento-shadow-sm);
}
        .card-title { font-size: 15px; font-weight: 700; color: var(--bento-text-secondary); margin-bottom: 10px; display: flex; align-items: center; gap: 8px; }
        .device-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }
        .device-name { font-weight: 600; font-size: 14px; }
        .status-badge { font-size: 12px; font-weight: 600; padding: 3px 10px; border-radius: 20px; letter-spacing: 0.3px; }
        /* Device tabs */
        .device-tabs { display: flex; gap: 6px; margin-bottom: 10px; flex-wrap: wrap; }
        .device-tabs.many { flex-wrap: nowrap; overflow-x: auto; scroll-snap-type: x proximity; padding-bottom: 4px; scrollbar-width: thin; }
        .device-tabs.many .dtab { flex: 0 0 auto !important; max-width: 14rem; white-space: nowrap !important; overflow: hidden; text-overflow: ellipsis; overflow-wrap: normal !important; scroll-snap-align: start; }
        .vwm-sharing-line { margin: 12px 0 0; }
        .vwm-settings-group > summary { display: list-item; cursor: pointer; min-height: 44px; padding: 6px 0; box-sizing: border-box; }
        .vwm-settings-group > summary h3 { display: inline; margin: 0; font-size: 16px; }
        .vwm-model-db { margin-top: 12px; }
        .vwm-model-db > summary { display: list-item; cursor: pointer; min-height: 44px; padding: 10px 0; box-sizing: border-box; font-weight: 600; }
        .vwm-model-search { display: flex; flex-direction: column; gap: 4px; margin: 8px 0; font-size: 14px; }
        .vwm-model-search input { padding: 8px 12px; border: 1.5px solid var(--bento-border,#e2e8f0); border-radius: 8px; font-size: 14px; background: var(--bento-card,#fff); color: var(--bento-text,#1e293b); }
        .vwm-readonly-note { margin: 0 0 12px; padding: 10px 12px; border-radius: 10px; background: var(--secondary-background-color,#f1f5f9); color: var(--primary-text-color,#111827); font-size: 14px; }
        .vwm-sharing-line > summary { display: list-item; cursor: pointer; color: var(--primary-text-color, #111827); text-decoration: underline; text-underline-offset: 3px; font-size: 14px; padding: 10px 0; min-height: 44px; box-sizing: border-box; }
        .dtab { background: var(--bento-primary-light); color: var(--bento-text-secondary); border: 1px solid var(--bento-border); border-radius: 20px; padding: 4px 12px; font-size: 12px; cursor: pointer; font-family: var(--ha-font-family-body,var(--paper-font-body1_-_font-family,system-ui)); transition: all 0.2s; }
        .dtab-active { background: rgba(99,102,241,0.2); color: #818cf8; border-color: rgba(99,102,241,0.4); }
        /* Tab navigation */
        .tab-nav { display: flex; gap: 2px; margin-bottom: 14px; background: var(--bento-primary-light); border-radius: 10px; padding: 3px; border-bottom: none !important; }
        .tab-btn { flex: 1; background: transparent; color: var(--bento-text-muted); border: none; border-radius: 8px; padding: 7px 4px; font-size: 12px; font-weight: 600; cursor: pointer; font-family: var(--ha-font-family-body,var(--paper-font-body1_-_font-family,system-ui)); transition: all 0.2s; }
        .tab-active { background: rgba(59,130,246,0.12); color: var(--bento-text); }
        /* Content */
        :host { container-type: inline-size; min-width: 0; }
        .card { overflow-wrap: break-word; }
        .card-title, .device-name { min-width: 0; overflow-wrap: break-word; }
        .device-header { flex-wrap: wrap; gap: 6px; }
        .dtab { min-width: 0; max-width: 100%; white-space: normal; overflow-wrap: break-word; }
        .tab-nav { flex-wrap: wrap; }
        .tab-btn { flex-basis: 54px; min-width: 0; white-space: normal; overflow-wrap: break-word; }
        .tab-content { }
        @keyframes fadeIn { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: translateY(0); } }
        .device-body { display: flex; align-items: center; gap: 16px; }
        .gauge-wrap { display: flex; flex-direction: column; align-items: center; gap: 6px; flex-shrink: 0; }
        .details { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; }
        .row { display: flex; justify-content: space-between; align-items: center; gap:12px; min-height:30px; padding:4px 0; font-size: 12px; }
        .row-label { color: var(--bento-text-secondary); min-width:0; line-height:1.4; }
        .row-val { font-weight: 600; color: var(--bento-text); flex:1 1 8rem; min-width:0; white-space:normal; overflow-wrap:break-word; text-align:right; }
        @container (max-width: 360px) {
          .device-body { flex-direction: column; align-items: stretch; }
          .gauge-wrap { align-self: center; }
          .details { width: 100%; }
          .row { flex-wrap: wrap; gap: 4px 8px; }
          .row-label, .row-val { flex-basis: 100%; text-align: left; }
          .diagnostics-grid { grid-template-columns: minmax(0,1fr); padding: 8px; }
          .diagnostics-label { min-width: 0; }
        }
        .accounting-guidance { display:grid; gap:4px; padding:12px 14px; margin-bottom:14px; border:1px solid; border-radius:10px; font-size:12px; line-height:1.55; color:var(--bento-text,#1a1a2e); }
        .accounting-guidance b { font-size:12px; }
        .diagnostics { margin-top:16px; color:var(--bento-text-secondary,#64748b); }
        .diagnostics summary { cursor:pointer; font-size:12px; font-weight:700; padding:8px 0; }
        .diagnostics-grid { display:grid; grid-template-columns:minmax(128px,auto) minmax(0,1fr); gap:9px 16px; margin-top:8px; padding:14px; border-radius:10px; background:var(--vwm-overlay-light,rgba(0,0,0,0.03)); font-size:12px; line-height:1.5; }
        .diagnostics-label { font-weight:650; color:var(--bento-text,#1a1a2e); }
        .diagnostics-value { min-width:0; overflow-wrap:anywhere; }
        @media (max-width: 480px) { .diagnostics-grid { grid-template-columns:1fr; gap:3px; } .diagnostics-value { margin-bottom:7px; } }
        .chip { font-size: 12px; padding: 2px 8px; border-radius: 12px; font-weight: 500; }
        .chip-active { background: rgba(34,197,94,0.15); color: #22c55e; border: 1px solid rgba(34,197,94,0.3); animation: pulse 1.5s infinite; }
        .chip-idle { background: var(--bento-primary-light); color: var(--bento-text-muted); border: 1px solid var(--bento-border); }
        @keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.6; } }
        .refill-wrap { margin-top: 12px; text-align: right; }
        .balance-unknown { margin: 10px 0 0; padding: 8px 12px; border-left: 3px solid #f59e0b; border-radius: 6px; font-size: 13px; line-height: 1.5; color: var(--bento-text, #1a1a2e); background: rgba(245,158,11,0.08); }
        .refill-btn { background: rgba(59,130,246,0.15); color: #60a5fa; border: 1px solid rgba(59,130,246,0.3); border-radius: 8px; padding: 7px 16px; font-size: 13px; font-weight: 600; cursor: pointer; transition: all 0.2s; font-family: var(--ha-font-family-body,var(--paper-font-body1_-_font-family,system-ui)); }
        .refill-btn:hover { background: rgba(59,130,246,0.25); }
        .alert-banner { background: rgba(239,68,68,0.15); border: 1px solid rgba(239,68,68,0.3); color: #fca5a5; border-radius: 8px; padding: 8px 12px; font-size: 12px; font-weight: 500; margin-bottom: 10px; }
        .alert-warn { background: rgba(245,158,11,0.15); border-color: rgba(245,158,11,0.3); color: #fcd34d; }
        .no-water-note { color: var(--bento-text-muted); font-size: 12px; text-align: center; padding: 12px 0; }
        /* Sections */
        .section-block { margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--bento-border); }
        .section-title { font-size: 12px; line-height:1.4; font-weight: 700; color: var(--bento-text-muted); text-transform: uppercase; letter-spacing: 0.7px; margin-bottom: 10px; }
        /* Dock */
        .dock-row { display: flex; justify-content: space-between; align-items: center; gap:12px; min-height:32px; font-size: 12px; padding: 5px 0; }
        .dock-val { font-weight: 600; font-size: 12px; }
        /* Consumables */
        .consumable-row { display: flex; align-items: center; gap: 10px; min-height:32px; padding: 5px 0; }
        .con-label { font-size: 12px; line-height:1.4; color: var(--bento-text-secondary); width: 112px; flex-shrink: 0; }
        .con-bar-wrap { flex: 1; }
        .con-bar { height: 6px; background: rgba(59,130,246,0.10); border-radius: 3px; overflow: hidden; }
        .con-bar-fill { height: 100%; border-radius: 3px; transition: width 0.5s ease; }
        .con-val { font-size: 12px; font-weight: 600; width: 62px; text-align: right; flex-shrink: 0; }
        .con-val-wide { width: 80px; }
        /* Custom maintenance */
        .custom-maint-row { display: flex; align-items: center; gap: 8px; padding: 4px 0; font-size: 12px; }
        .custom-maint-row .con-label { flex: 1; width: auto; min-width: 0; }
        .custom-maint-row .con-val { width: auto; max-width: 55%; flex-shrink: 1; overflow-wrap: normal; word-break: normal; }
        .maint-done-btn, .maint-del-btn { background: none; border: none; cursor: pointer; font-size: 14px; padding: 2px; }
        /* Add form */
        .add-maint-form { display: flex; gap: 6px; flex-wrap: wrap; }
        .contribution-form { display: grid; gap: 10px; font-size: 12px; line-height: 1.5; }
        .contribution-form p { margin: 0; }
        .contribution-form label { display: grid; gap: 4px; }
        .contribution-form .maint-input { width: 100%; box-sizing: border-box; }
        .contribution-form button { justify-self: start; max-width: 100%; white-space: normal; }
        .contribution-form button:disabled { opacity: 0.45; cursor: default; }
        .maint-input { background: var(--bento-primary-light); border: 1px solid var(--bento-border); border-radius: 6px; color: var(--bento-text); padding: 6px 10px; font-size: 12px; font-family: var(--ha-font-family-body,var(--paper-font-body1_-_font-family,system-ui)); flex: 1; min-width: 80px; }
        .maint-days, .maint-icon { max-width: 100px; }
        .maint-input::placeholder { color: var(--bento-text-muted); }
        .maint-add-btn { background: rgba(34,197,94,0.15); color: #22c55e; border: 1px solid rgba(34,197,94,0.3); border-radius: 6px; padding: 6px 12px; font-size: 12px; font-weight: 600; cursor: pointer; font-family: var(--ha-font-family-body,var(--paper-font-body1_-_font-family,system-ui)); white-space: nowrap; }
        #vwm-custom-form label { display:grid; gap:4px; font-size:12px !important; line-height:1.4; }
        #vwm-custom-form input { min-height:34px; font-size:12px !important; }
        @media (max-width: 520px) { #vwm-custom-form { grid-template-columns:1fr !important; } .device-body { align-items:flex-start; } }
        /* History */
        .current-session-card { background: rgba(34,197,94,0.08); border: 1px solid rgba(34,197,94,0.2); border-radius: 10px; padding: 10px 14px; margin-bottom: 10px; }
        .cs-title { font-size: 12px; font-weight: 700; color: #22c55e; margin-bottom: 6px; }
        .cs-row { display: flex; justify-content: space-between; font-size: 12px; padding: 2px 0; color: var(--bento-text-secondary); }
        .session-row { display: flex; justify-content: space-between; align-items: center; padding: 6px 0; border-bottom: 1px solid var(--bento-border); font-size: 12px; }
        .session-date { color: var(--bento-text-secondary); font-weight: 500; }
        .session-time { color: var(--bento-text-muted); font-size: 12px; }
        .session-stats { display: flex; gap: 8px; flex-wrap: wrap; }
        .session-stat { background: var(--bento-primary-light); border-radius: 10px; padding: 2px 8px; font-size: 12px; color: var(--bento-text-secondary); }
        /* Stats */
        .stats-row { display: flex; align-items: center; gap: 8px; padding: 5px 0; font-size: 12px; border-bottom: 1px solid var(--bento-border); }
        .stats-device { flex: 1; font-weight: 500; }
        .stats-status { font-size: 12px; }
        .stats-pct { font-weight: 700; font-size: 13px; width: 35px; text-align: right; }
        .stats-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-top: 8px; }
        .stat-box { background: var(--bento-primary-light); border-radius: 10px; padding: 10px; text-align: center; }
        .stat-num { font-size: 20px; font-weight: 700; color: var(--bento-text); }
        .stat-label { font-size: 12px; color: var(--bento-text-muted); margin-top: 2px; }
        /* Discovered */
        .disc-row { display: flex; align-items: center; gap: 8px; padding: 5px 0; font-size: 12px; border-bottom: 1px solid var(--bento-border); flex-wrap: wrap; }
        .disc-name { font-weight: 500; }
        .disc-id { color: var(--bento-text-muted); font-size: 12px; font-family: monospace; flex: 1; }
        .disc-state { font-size: 12px; font-weight: 600; }
        .disc-bat { font-size: 12px; color: var(--bento-text-secondary); }
        /* Battery */
        .battery-bar { display: flex; align-items: center; gap: 6px; font-size: 12px; padding: 2px 0; }
        .battery-icon { flex-shrink: 0; }
        .battery-track { flex: 1; height: 6px; background: rgba(59,130,246,0.12); border-radius: 3px; overflow: hidden; }
        .battery-fill { height: 100%; border-radius: 3px; transition: width 0.4s; }
        .battery-pct { font-weight: 700; font-size: 12px; width: 35px; text-align: right; }
        /* Empty */
        .empty-state { text-align: center; color: var(--bento-text-secondary); padding: 20px; font-size: 13px; line-height: 1.5; }

/* Tips banner */
.tip-banner {
  background: linear-gradient(135deg, rgba(59,130,246,0.08), rgba(59,130,246,0.03));
  border: 1.5px solid rgba(59,130,246,0.2);
  border-radius: 12px;
  padding: 14px 16px;
  margin-bottom: 16px;
  font-size: 13px;
  line-height: 1.6;
  position: relative;
}
.tip-banner-title { font-weight: 700; font-size: 14px; margin-bottom: 6px; color: var(--vwm-tip-text,#3B82F6); }
.tip-banner ul { margin: 6px 0 0 16px; padding: 0; }
.tip-banner li { margin-bottom: 3px; }
.tip-banner .tip-dismiss {
  position: absolute; top: 8px; right: 10px;
  background: none; border: none; cursor: pointer;
  font-size: 16px; color: var(--secondary-text-color, #888); opacity: 0.6;
}
.tip-banner .tip-dismiss:hover { opacity: 1; }
.dup-actions { display: flex; gap: 8px; margin-top: 8px; flex-wrap: wrap; }
.vwm-setup { border: 1.5px solid #6366f1; border-radius: 12px; padding: 14px 16px; margin-bottom: 12px; background: rgba(99,102,241,0.06); }
.vwm-setup-title { font-weight: 700; font-size: 14px; margin-bottom: 6px; }
.vwm-facts { display: flex; flex-direction: column; gap: 3px; font-size: 12.5px; margin: 6px 0; color: var(--bento-text-secondary, #64748b); }
.vwm-step { margin-top: 10px; font-size: 13px; }
.vwm-step .vwm-setup-btn { margin-top: 8px; }
.vwm-hint { font-size: 12px; color: var(--bento-text-secondary, #64748b); margin-top: 4px; }
.vwm-setup-row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin: 8px 0; font-size: 13px; }
.vwm-setup-row input { width: 90px; padding: 4px 6px; border-radius: 6px; border: 1px solid var(--divider-color, #cbd5e1); background: transparent; color: inherit; font: inherit; }
.vwm-setup-btn { border: 1px solid #6366f1; background: transparent; color: inherit; border-radius: 8px; padding: 6px 12px; cursor: pointer; font: inherit; font-weight: 600; }
.vwm-setup-btn.primary { background: #6366f1; color: #fff; }
.vwm-setup-btn:disabled { opacity: 0.6; cursor: default; }
.vwm-link { border: none; background: none; color: #6366f1; cursor: pointer; font: inherit; padding: 0 2px; text-decoration: underline; }
.vwm-health { margin: 12px 0; font-size: 13px; border: 1px solid var(--bento-border, #e2e8f0); border-radius: 10px; padding: 8px 12px; }
.vwm-health summary { cursor: pointer; font-weight: 600; }
.dup-btn { border: 1px solid var(--divider-color, #cbd5e1); background: transparent; color: inherit; border-radius: 8px; padding: 4px 10px; cursor: pointer; font: inherit; }
.dup-hidden { font-size: 13px; opacity: 0.8; margin: 4px 0 8px; display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.tip-banner.hidden { display: none; }

      

:host(.bento-dark) {
    --bento-bg: var(--primary-background-color, #1a1a2e);
    --bento-card: var(--card-background-color, #16213e);
    --bento-text: var(--primary-text-color, #e2e8f0);
    --bento-text-secondary: var(--secondary-text-color, #94a3b8);
    --bento-border: var(--divider-color, #334155);
    --bento-shadow-sm: 0 1px 3px rgba(0,0,0,0.3);
    --bento-shadow-md: 0 4px 12px rgba(0,0,0,0.4);
  }
/* === DARK MODE ADDED - old comment below === */



.tab-nav { display:grid !important; grid-template-columns:minmax(0,.85fr) minmax(0,.9fr) minmax(0,1.2fr) minmax(0,1.05fr); gap:2px !important; overflow:visible !important; }
.tab-nav .tab-btn { min-height:44px !important; padding:8px 2px !important; font-size:12px !important; min-width:0; white-space:nowrap !important; }
.tab-nav .tab-btn[aria-selected="true"] { background:var(--bento-card) !important; color:var(--bento-primary) !important; box-shadow:var(--bento-shadow-sm) !important; }
.tab-icon { display:none; }
:focus-visible { outline:3px solid var(--primary-color,#2563eb) !important; outline-offset:2px; }
.card-title { display:flex; justify-content:space-between; gap:8px; align-items:center; }
#vwm-help { min-width:44px; min-height:44px; border:1px solid var(--bento-border); border-radius:50%; background:var(--bento-card); color:var(--bento-text); cursor:pointer; }
.water-details > summary, .dock-status > summary, .signal-summary > summary { min-height:44px; padding:12px 0; cursor:pointer; }
.threshold-form label { display:flex; flex-direction:column; gap:6px; margin:12px 0 6px; } .threshold-form input, .threshold-form button { min-height:44px; padding:8px; color:var(--bento-text); background:var(--bento-card); border:1px solid var(--bento-border); border-radius:8px; }
.supply-answer { padding:16px; margin:8px 0 12px; background:var(--bento-primary-light); border:1px solid var(--bento-border); border-radius:12px; }
.supply-answer h3 { margin:0; font-size:12px; text-transform:uppercase; color:var(--bento-text-secondary); } .supply-main { font-size:20px; } .supply-answer small { display:block; }
#vwm-confidence > summary { min-height:44px; padding:12px 0; cursor:pointer; }
.confidence-switch { display:flex; gap:8px; margin:12px 0; } .confidence-switch button { min-height:44px; padding:8px 12px; background:var(--bento-card); color:var(--bento-text); border:1px solid var(--bento-border); border-radius:8px; }
.confidence-switch button[aria-pressed="true"] { border-color:var(--bento-primary); }
.tank-chart-row { display:grid; grid-template-columns:70px minmax(30px,1fr); gap:6px; margin:12px 0; font-size:12px; } .tank-chart-row > span:last-child { grid-column:1/-1; }
.tank-chart-track { background:var(--bento-bg); border-radius:4px; height:14px; } .tank-chart-track i { display:block; height:100%; border-radius:4px; }
#vwm-confidence table { width:100%; table-layout:fixed; font-size:12px; border-collapse:collapse; } #vwm-confidence th, #vwm-confidence td { padding:8px 4px; text-align:left; overflow-wrap:break-word; border-bottom:1px solid var(--bento-border); }
.settings-toc { display:flex; flex-wrap:wrap; gap:8px; margin-bottom:20px; }
.card .btn-primary { background: var(--hat-primary-fill-computed, #4338ca) !important; color: var(--hat-on-primary-computed, #fff) !important; }
.settings-toc a { display:inline-flex; align-items:center; min-height:44px; padding:8px 12px; border-radius:8px; border:1px solid var(--bento-border); color:#1d4ed8; }
:host(.bento-dark) .settings-toc a { color:#c7d2fe; }
[id^="vwm-settings-"] { scroll-margin:12px; min-width:0; overflow-wrap:break-word; margin-bottom:24px; }
[id^="vwm-settings-"] h3 { font-size:16px; margin:12px 0; }
input, select, textarea { max-width:100%; min-width:0; }
@container (max-width:520px) { .add-maint-form > .maint-input:first-child { flex:1 1 100%; max-width:none; } .add-maint-form > .maint-days, .add-maint-form > .maint-icon { flex:1 1 8.5rem; max-width:none; } .diagnostics-grid { grid-template-columns:minmax(0,1fr); gap:3px; } .diagnostics-value { margin-bottom:7px; } #vwm-custom-form, #vwm-custom-modes { grid-template-columns:1fr !important; } [id^="vwm-settings-"] [style*="grid-template-columns"] { grid-template-columns:1fr !important; } }

/* Bound tokens are checked in CI; native QA checks the consumed result. */
.card .tab-nav .tab-btn { font-size:14px !important; white-space:normal !important; line-height:1.2; }
.card .tab-nav .tab-btn[aria-selected="true"] { color:#1d4ed8 !important; }
:host(.bento-dark) .card .tab-nav .tab-btn[aria-selected="true"] { color:#c7d2fe !important; }
.card .vwm-link { color:#1d4ed8 !important; }
:host(.bento-dark) .card .vwm-link { color:#c7d2fe !important; }
.card :focus-visible { outline-color:#1d4ed8 !important; }
:host(.bento-dark) .card :focus-visible { outline-color:#c7d2fe !important; }
.card h3, .card .section-title { letter-spacing:.04em !important; }

/* v5 family readability and native fields: evaluated against consumed theme in QA. */
:host { color-scheme:light; font-size:14px; min-width:0; }
:host(.bento-dark) { color-scheme:dark; }
.card { max-width:1200px; margin-inline:auto; box-sizing:border-box; min-width:0; }
.card :where(p,span,label,li,td,th,button,input,select,textarea,summary,small,div,a) { font-size:14px !important; }
.card :where(.diagnostics-label,.diagnostics-value,.session-time,.session-date,small,.chip,.status-badge) { font-size:12px !important; }
.card :where(.device-name,.supply-main,h3) { font-size:18px !important; }
.card :where(p,span,label,td,th,div,a) { min-width:0; overflow-wrap:break-word; }
.card :where(code,pre,.entity-id,.diagnostics-value) { overflow-wrap:anywhere; }
 .card :where(button,input,select,textarea,summary) { min-height:44px; box-sizing:border-box; }
.card button { min-width:44px; }
:host,.card,.card :where(button,input,select,textarea) { font-family:var(--ha-font-family-body,var(--paper-font-body1_-_font-family,system-ui)) !important; }
.card :where(input,select,textarea) { color:var(--primary-text-color,#1c1c1c); background:var(--card-background-color,#fff); accent-color:var(--primary-color,#1976d2); }
:host(.bento-dark) .card :focus-visible, :host .card :focus-visible { outline:2px solid var(--hat-primary,var(--primary-color,#2563eb)) !important; outline-offset:2px !important; }
.card .refill-btn, .card #vwm-signal-save, .card #vwm-custom-save, .card .vwm-setup-btn.primary { color:#fff !important; background:#1d4ed8 !important; }
.card .refill-btn:hover, .card #vwm-signal-save:hover, .card #vwm-custom-save:hover, .card .vwm-setup-btn.primary:hover { background:#1e40af !important; }
.card .refill-btn:disabled { opacity:1; background:#475569 !important; color:#fff !important; }
.card :where(.row-label,.row-val,.device-name,.session-stat) { white-space:normal; overflow-wrap:break-word; }
.card :where(.badge,.status-badge,.tag,.chip) { white-space:nowrap; flex:0 0 auto; max-width:100%; }
.card .device-name { overflow:visible; text-overflow:clip; }
.card .row { gap:8px; align-items:flex-start; }
.card .maint-add-btn { color:var(--primary-text-color,#1c1c1c); background:var(--card-background-color,#fff); }
.tip-banner { padding:0 12px; }
.tip-banner > summary { cursor:pointer; padding-block:12px; }
.card svg text { font-size:12px !important; }
.card pre { font-size:12px !important; }
.diagnostics-report pre { white-space:pre; overflow:auto; overflow-wrap:normal; word-break:normal; max-width:100%; font-size:12px !important; }
.vwm-compact { display:flex; flex-wrap:wrap; align-items:center; gap:12px; }
.vwm-compact > p, .vwm-compact > small { flex-basis:100%; margin:0; }
.card .vwm-compact .supply-main { font-size:18px !important; font-weight:700; }
ha-card{display:block;container-type:inline-size}ha-card > .card{background:transparent !important;border:0 !important;border-radius:0 !important;box-shadow:none !important}.card:has(.vwm-compact) {padding:12px}
.card:has(.vwm-compact) .card-title {display:none}
.vwm-compact {display:grid; gap:12px; min-width:0}
.vwm-compact small{display:block;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:12px;color:var(--secondary-text-color,#666)}
.vwm-compact-heading,.vwm-compact-actions {display:flex; align-items:center; gap:12px}
.vwm-compact-actions button{min-height:44px}
.card .vwm-compact-actions .refill-btn{background:var(--hat-primary-fill-computed,#2563eb)!important;color:var(--hat-on-primary-computed,#fff)!important;border:0;border-radius:999px;padding:8px 16px;font-weight:600}
.card .vwm-compact-actions [data-r6-details],.card .vwm-tile-action .refill-btn{background:var(--hat-chip,var(--secondary-background-color,#f3f4f6))!important;color:var(--primary-text-color,#111827)!important;border:0;border-radius:999px;padding:8px 16px;font-weight:500}
.card .vwm-compact-actions .refill-btn:disabled,.card .vwm-tile-action .refill-btn:disabled{opacity:.6}

.vwm-compact-surface{display:grid;gap:8px;width:100%;padding:0;border:0;background:transparent;color:var(--primary-text-color);text-align:left;cursor:pointer}
.vwm-icon{width:36px;height:36px;flex:0 0 36px;display:grid;place-items:center;border-radius:50%;background:var(--secondary-background-color,#eef2f6);color:var(--primary-color,#0284c7)}
.vwm-icon ha-icon{--mdc-icon-size:20px;width:20px;height:20px}.vwm-icon.warn{color:var(--vwm-warn-text-computed,#9a5b05)}.vwm-icon.crit{color:var(--vwm-crit-text-computed,#b91c1c)}
@supports (background:color-mix(in srgb, red 18%, white)){.vwm-icon{background:color-mix(in srgb,var(--primary-color,#2563eb) 18%,var(--card-background-color,#fff))}.vwm-icon.warn{background:color-mix(in srgb,var(--hat-warn,#fab219) 18%,var(--card-background-color,#fff))}.vwm-icon.crit{background:color-mix(in srgb,var(--hat-crit,#d03b3b) 18%,var(--card-background-color,#fff))}}
.vwm-heading-copy{display:grid;min-width:0;flex:1}.vwm-heading-copy strong{font-size:16px;font-weight:600}.vwm-state-chip{font-size:12px!important;border:1px solid currentColor;border-radius:999px;padding:3px 8px}.vwm-state-chip.warn{color:var(--vwm-warn-text-computed,#9a5b05)}.vwm-state-chip.crit{color:var(--vwm-crit-text-computed,#b91c1c)}
.vwm-value-row{display:flex;align-items:center;justify-content:space-between;gap:8px}.vwm-value-row small{max-width:46%;white-space:normal;text-align:right}.card .vwm-main-value{font-size:28px!important;font-weight:600;line-height:1}.vwm-main-unit{font-size:14px!important;color:var(--secondary-text-color,#666)}
.vwm-confidence{display:flex;justify-content:space-between;gap:8px;color:var(--secondary-text-color,#666)}.card .vwm-confidence span{font-size:12px!important}
.r6-chart-axis{display:flex;justify-content:space-between;gap:8px;font-size:12px}.r6-history svg{display:block;width:100%;height:160px;border-bottom:1px solid var(--divider-color);overflow:visible}
.r6-history table{width:100%;border-collapse:collapse;text-align:left}.r6-history th,.r6-history td{padding:6px}
.r6-session-bar{display:grid;grid-template-columns:minmax(80px,auto) 1fr auto;gap:8px;align-items:center;font-size:14px}.r6-session-bar div{background:var(--divider-color,#ddd);height:12px}.r6-session-bar i{display:block;height:100%;background:var(--primary-color,#0284c7)}
.vwm-meter{height:8px;border-radius:8px;background:var(--vwm-meter-track,#ddd);overflow:hidden}
.vwm-meter span{display:block;height:100%;background:var(--vwm-meter-normal,var(--primary-color,#03a9f4))}.vwm-meter.warn span{background:var(--vwm-meter-warn,var(--hat-warn,#fab219))}.vwm-meter.crit span{background:var(--vwm-meter-crit,var(--hat-crit,#d03b3b))}
ha-card:has(.vwm-tile){height:56px;box-sizing:border-box}.card:has(.vwm-tile){height:100%;padding:5px 8px 5px 12px;border:0;box-shadow:none}.vwm-tile-surface{border:0;background:transparent;color:var(--primary-text-color);text-align:left;cursor:pointer}
.vwm-tile{display:flex;justify-content:space-between;flex-wrap:nowrap;height:44px;gap:4px}.vwm-skeleton:not(.vwm-tile){min-height:176px;display:flex;align-items:flex-start}.vwm-skeleton-lines{display:grid;gap:8px;flex:1}.vwm-skeleton-lines i{display:block;height:10px;width:70%;background:var(--divider-color,#ddd);border-radius:5px}.vwm-skeleton-lines i+ i{width:45%}
.vwm-tile-surface{display:flex;align-items:center;gap:8px;flex:1;min-width:0;padding:0}
.vwm-tile-copy{display:grid;min-width:0}.vwm-tile-copy strong,.vwm-tile-copy span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.vwm-tile-copy span{font-size:12px !important}.vwm-tile-short{display:none}
@container (max-width:279px){.vwm-tile-long{display:none}.vwm-tile-short{display:block}}
/* Narrow tile: Refilled only, so the level text stays readable; the empty-tank action is one tap away in the open card. */
@container (max-width:299px){.card .vwm-tile-action [data-vwm-act="empty"]{display:none}}
@container (max-width:360px){.card .tab-nav{grid-template-columns:repeat(2,minmax(0,1fr))}}
@container (max-width:180px){
  .card:has(.vwm-compact:not(.vwm-tile)){padding:8px}
  .vwm-compact:not(.vwm-tile){gap:8px}
  .vwm-compact-heading{gap:6px}
  .vwm-compact-heading .vwm-icon{width:24px;height:24px;flex-basis:24px}
  .vwm-heading-copy strong{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .vwm-value-row{display:grid;gap:2px}
  .vwm-value-row small{max-width:none;text-align:left;overflow-wrap:normal}
  .card .vwm-main-value{font-size:22px!important}
  .vwm-confidence{flex-wrap:wrap;gap:2px 6px}
  .vwm-compact-actions{display:grid;grid-template-columns:minmax(0,1fr);gap:6px}
  .card .vwm-compact-actions button{width:100%;padding:8px 4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
}
/* 5.14.2: narrow-width readability of label/value rows */
.card .row { flex-wrap:wrap; }
.card .row-label { flex:0 1 auto; }
.card .row-val { flex:1 1 9rem; overflow-wrap:break-word; }
.card .row.row-long { flex-direction:column; align-items:stretch; gap:2px; }
.card .row.row-long > .row-label, .card .row.row-long > .row-val { flex:0 0 auto; text-align:left; }
.card :where(p,span,label,td,th,div,a) { overflow-wrap:break-word; }
.card :where(.row-label,.row-val,.device-name,.session-stat) { overflow-wrap:break-word; }
.card .stats-grid { grid-template-columns:repeat(auto-fit,minmax(9rem,1fr)); }
.card .stat-box .stat-label { overflow-wrap:normal; word-break:normal; hyphens:auto; }
@container (max-width:520px){.device-body{flex-direction:column;align-items:stretch}.gauge-wrap{align-self:center}.details{width:100%}}
@container (max-width:360px){.card .row-label,.card .row-val{flex-basis:100%;text-align:left}}
/* 5.16.0: action block at the top (state, ring, actions), icons, touch targets */
:host { --vwm-secondary-base: var(--secondary-text-color, #57534e); }
/* 5.16.0: secondary text keeps at least 4.5:1 on the card's tinted panels in light and dark themes. */
.card { --vwm-secondary: color-mix(in srgb, var(--vwm-secondary-base) 72%, var(--primary-text-color, #111827));
  --secondary-text-color: var(--vwm-secondary, currentColor);
  --bento-text-secondary: var(--vwm-secondary, currentColor); --bento-text-muted: var(--vwm-secondary, currentColor);
  --vwm-text-secondary: var(--vwm-secondary, currentColor); --vwm-text-muted: var(--vwm-secondary, currentColor); }
.card ha-icon.vwm-i { --mdc-icon-size:18px; width:18px; height:18px; flex:0 0 auto; vertical-align:-3px; }
.card .vwm-top { display:flex; align-items:center; gap:16px; margin-bottom:14px; }
.card .vwm-top .gauge-wrap { flex:0 0 auto; }
.card .vwm-actions { flex:1 1 12rem; min-width:0; display:grid; gap:6px; }
.card .vwm-action-buttons { display:flex; flex-wrap:wrap; gap:8px; }
.card .refill-confirm { border:1px solid var(--primary-color,#1d4ed8); border-radius:12px; padding:12px; margin:0 0 12px; overflow-wrap:break-word; }
.card .refill-confirm p { margin:6px 0 10px; }
.card .vwm-dirty { overflow-wrap:break-word; }
.card .vwm-dirty:is(.alert,.warn) { padding:12px; border-radius:12px; }
.card .vwm-dirty.alert { border:1px solid var(--error-color,#b91c1c); }
.card .vwm-dirty.warn { border:1px solid var(--warning-color,#b45309); }
.card .vwm-dirty-head { display:flex; flex-wrap:wrap; justify-content:space-between; gap:4px 12px; }
.card .vwm-dirty-value { font-weight:600; }
.card .vwm-dirty p { margin:6px 0 0; }
.card .vwm-dirty .vwm-dirty-note { font-size:13px; line-height:1.4; color:var(--bento-text-secondary,#475569); }
.card .vwm-dirty .vwm-actions { margin-top:10px; }
.card .vwm-capacity-field { display:flex; align-items:center; gap:8px; flex:0 1 auto; }
.card .vwm-capacity-field input { min-height:44px; width:8rem; padding:6px 8px; font:inherit; }
.notification-form fieldset { border:1px solid var(--bento-border,#cbd5e1); border-radius:10px; margin:10px 0; padding:8px 12px; }
.notification-form .vwm-check { display:flex; align-items:center; gap:10px; min-height:44px; overflow-wrap:break-word; }
.notification-form .vwm-check input { width:22px; height:22px; flex:0 0 auto; }
.card .vwm-act { display:inline-flex; align-items:center; justify-content:center; gap:6px; flex:1 1 10rem; min-height:44px; min-width:44px; padding:8px 14px; border-radius:10px; font:inherit; font-size:14px; font-weight:600; line-height:1.25; text-align:center; white-space:normal; overflow-wrap:break-word; cursor:pointer; border:1px solid var(--bento-border,#cbd5e1); background:var(--secondary-background-color,#f1f5f9); color:var(--primary-text-color,#111827); }
.card .vwm-act:disabled { cursor:default; opacity:.65; }
.card .vwm-act:focus-visible { outline:3px solid var(--primary-color,#1d4ed8); outline-offset:2px; }
.card .vwm-act.vwm-undo { flex:0 1 auto; background:transparent; }
.card .vwm-action-status { margin:0; font-size:13px; line-height:1.4; color:var(--bento-text-secondary,#475569); }
.card .vwm-action-status:empty { display:none; }
.card .vwm-action-status.error { color:var(--error-color,#b91c1c); }
.card .vwm-actions.compact { flex:1 1 100%; }
.card .vwm-compact-actions .vwm-actions .vwm-act, .card .vwm-tile-action .vwm-act { border-radius:999px; }
.card .vwm-compact-actions { align-items:flex-start; }
.card .vwm-compact-actions .vwm-actions.compact { flex:1 1 12rem; }
.card .vwm-compact-actions > [data-r6-details] { flex:0 0 auto; white-space:nowrap; }
.card button, .card summary, .card select, .card input:not([type="checkbox"]):not([type="radio"]) { min-height:44px; }
.card button { min-width:44px; }
.card .vwm-link { display:inline-flex; align-items:center; min-height:44px; }
.card .tab-btn ha-icon.vwm-i { --mdc-icon-size:20px; width:20px; height:20px; }
@container (max-width:449px){.card .vwm-top{flex-direction:column;align-items:stretch}.card .vwm-top .gauge-wrap{align-self:center}.card .vwm-top .vwm-actions{flex:0 0 auto}.card .vwm-action-buttons{flex-direction:column}.card .vwm-act{flex:0 0 auto;width:100%}}
/* 5.16.1: the one-row tile keeps its text; its actions are round icon buttons in
   one row (names stay readable to screen readers and as a tooltip), never a
   stacked column that spills out of the 56 px tile. */
.card .vwm-tile-action{flex:0 0 auto;display:flex;align-items:center;min-width:0}
.card .vwm-tile-action .vwm-actions{flex:0 0 auto;margin:0;padding:0;gap:0}
.card .vwm-tile-action .vwm-action-buttons{display:flex;flex-direction:row!important;flex-wrap:nowrap;gap:4px}
.card .vwm-tile-action .vwm-act{flex:0 0 44px!important;width:44px!important;height:44px;min-height:44px;padding:0!important;gap:0}
.card .vwm-tile-action .vwm-act>span,.card .vwm-tile-action .vwm-action-status{position:absolute!important;width:1px;height:1px;margin:-1px;padding:0;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap;border:0}
/* Narrow tile (half a phone grid, cards of 160-241 px): the level and percentage
   always fit; the icon gets smaller, the action is 40 px and only the name may
   shorten. The container is ha-card's content box (card width minus its 1 px
   border in Home Assistant), so 157 px here means a 159 px card: from a 160 px
   card the action is shown; below that the tile keeps the value and opens the
   card for Refilled. */
@container (max-width:239px){.card:has(.vwm-tile){padding:5px 4px 5px 7px}.vwm-tile .vwm-tile-surface{gap:6px}.vwm-tile .vwm-icon{width:24px;height:24px;flex:0 0 24px;--mdc-icon-size:16px}.card .vwm-tile-action .vwm-act{flex:0 0 40px!important;width:40px!important;min-width:40px;height:40px;min-height:40px}}
@container (max-width:157px){.card .vwm-tile-action{display:none}}
/* While Undo is offered the tile shows only Undo, in place of Refilled and The
   tank is empty now, so the level and percentage stay whole during the countdown. */
.card .vwm-tile-action .vwm-actions.has-undo .vwm-act:not(.vwm-undo){display:none}
@media (prefers-reduced-motion:reduce){.card *{animation-duration:.001ms !important;transition-duration:.001ms !important}}
</style>
      <ha-card><div class="card">
        <div class="card-title">${_esc(this._config.title)}${cfg.compact && this._compactExpanded ? `<button type="button" id="vwm-collapse">${this._lang === 'pl' ? 'Zwiń kartę' : this._lang === 'it' ? 'Riduci la scheda' : 'Collapse card'}</button>` : ''}</div>
        ${this._bindingRefreshState ? `<div data-vwm-refresh-status role="status">${this._bindingRefreshState === 'failed' ? this._bindingRefreshMessage() : (this._lang === 'pl' ? 'Powiązania odświeżono.' : this._lang === 'it' ? 'Collegamenti aggiornati.' : 'Bindings refreshed.')} ${this._bindingRefreshState === 'failed' ? `<button type="button" data-vwm-refresh-retry>${this._lang === 'pl' ? 'Odśwież ponownie' : this._lang === 'it' ? "Ripeti l'aggiornamento" : 'Retry refresh'}</button>` : ''}</div>` : ''}
        ${this._integrationInfoVisible(cfg) ? this._integrationInfoHtml() : ''}
        ${cardOnly || (cfg.compact && !this._compactExpanded && !blockedConfiguredRobot && !(this._serverState?.registry_identity_conflicts || []).length) ? '' : this._duplicateNoticeHtml()}
        ${cardOnly || (cfg.compact && !this._compactExpanded) ? '' : deviceTabsHtml}
        ${cardOnly || (cfg.compact && !this._compactExpanded) ? '' : deviceHeader}
        ${cardOnly || (cfg.compact && !this._compactExpanded) ? '' : tabNav}
        <div id="vwm-tab-panel" ${cfg.compact && !this._compactExpanded ? 'role="region" aria-label="'+(this._lang==='pl'?'Woda':this._lang==='it' ? 'Acqua' : 'Water')+'"' : 'role="tabpanel" aria-labelledby="vwm-tab-'+this._activeTab+'"'}>${tabContent}</div>
        ${cfg.show_help !== false && !cardOnly && !(cfg.compact && !this._compactExpanded) ? `<details class="tip-banner" id="tip-banner"><summary>${this._waterText('How it works')}</summary>${this._tipHtml()}</details>` : ''}
        ${this._activeTab !== 'settings' && !cardOnly && !(cfg.compact && !this._compactExpanded) ? this._buildSharingIntro() : ''}

        ${this._hass?.user?.is_admin && this._config.show_support !== false && !supportDismissed() && !(cfg.compact && !this._compactExpanded) ? ownDonateFooter(this._lang) : ''}

      
        </div></ha-card>`;

    // Only update DOM if content actually changed
    if (_newHtml !== this._lastHtml) {
      // Keep the already-rendered HA slot so restored focus is immediately valid.
      const style = this.shadowRoot.firstElementChild;
      const card = style?.nextElementSibling;
      if (style?.localName === 'style' && card?.localName === 'ha-card') {
        // Parse in the active document so existing inline handlers are live.
        const fragment = document.createRange().createContextualFragment(_newHtml);
        const nextStyle = fragment.querySelector('style');
        const nextCard = fragment.querySelector('ha-card');
        if (style.textContent !== nextStyle.textContent) style.textContent = nextStyle.textContent;
        card.replaceChildren(...nextCard.childNodes);
      } else {
        this.shadowRoot.innerHTML = _newHtml;
      }
      this._lastHtml = _newHtml;
      if (this.preview) this.shadowRoot.querySelectorAll('button,input,select,textarea').forEach(control=>{control.setAttribute('aria-disabled','true');});
      else this._attachListeners(devices, device);
      this._restoreDraftState(draft);
    }
    this._restoreContributionPreview(device);
   } catch(err) {
    // Show error with tip banner
    const _newHtml = `
      <style>
        :host { display: block; }
        .err-container { max-width: 700px; margin: 30px auto; padding: 20px; }
        .err-card { background: var(--bento-error-light, rgba(239,68,68,0.05)); border: 1.5px solid rgba(239,68,68,0.2); border-radius: 12px; padding: 20px; margin-bottom: 20px; text-align: center; }
        .err-icon { font-size: 48px; margin-bottom: 10px; }
        .err-msg { font-size: 13px; color: var(--bento-text-muted, #888); margin-top: 8px; font-family: monospace; }
        .tip-banner { background: linear-gradient(135deg, rgba(59,130,246,0.08), rgba(59,130,246,0.03)); border: 1.5px solid rgba(59,130,246,0.2); border-radius: 12px; padding: 14px 16px; font-size: 13px; line-height: 1.6; }
        .tip-banner-title { font-weight: 700; font-size: 14px; margin-bottom: 6px; color: var(--bento-primary, #3B82F6); }
        .tip-banner ul { margin: 6px 0 0 16px; padding: 0; }
        .tip-banner li { margin-bottom: 3px; }
        </style>
      <ha-card><div class="err-container" role="alert">
        <div class="err-card">
          <div class="err-icon">${_vwmIcon('alert-outline')}</div>
          <div><strong>${this._lang==='pl'?'Nie udało się wyświetlić karty.':this._lang==='it' ? 'Impossibile mostrare la scheda.' : 'Could not display the card.'}</strong></div>
          <details><summary>${this._lang==='pl'?'Szczegóły':this._lang==='it' ? 'Dettagli' : 'Details'}</summary><code>${_esc(this._sanitize(err.message || 'Unknown error'))}</code></details>
        </div>
        <div class="tip-banner">
          ${this._tipHtml()}
        </div>
      </div></ha-card>`;
    this.shadowRoot.innerHTML = _newHtml; this._lastHtml = _newHtml;
    console.warn('[VacuumWaterMonitor] Render error:', err);
   }
  }

  _attachListeners(devices, device) {
    const sr = this.shadowRoot;
    sr.querySelectorAll('[data-sharing-choice]').forEach(button => {
      button.addEventListener('click', () => this._chooseSharingIntro(button.dataset.sharingChoice));
    });
    sr.querySelector('.support-dismiss')?.addEventListener('click', () => {
      try { localStorage.setItem(SUPPORT_DISMISSED_KEY, '1'); } catch (_) {}
      sr.querySelector('.donate-section[data-source="own-card"]')?.remove();
    });
    sr.querySelector('[data-water-action]')?.addEventListener('click', () => {
      const dock = sr.querySelector('.dock-status');
      if (dock) { dock.open = true; dock.scrollIntoView?.({block:'nearest'}); dock.querySelector('summary')?.focus(); }
      else { sr.querySelector('.refill-btn')?.focus(); }
    });
    const help = sr.querySelector('#tip-banner');
    if (help) {
      const user = this._hass?.user?.id || 'local';
      const narrow = window.innerWidth < 500;
      const key = 'vwm-help-state:' + user;
      if (this._helpNarrow !== narrow || this._helpUser !== user) this._helpOpen = undefined;
      this._helpNarrow = narrow; this._helpUser = user;
      try { help.open = this._helpOpen ?? (!narrow && localStorage.getItem(key) !== 'closed'); } catch (_) {}
      help.addEventListener('toggle', () => {
        this._helpOpen = help.open;
        try { localStorage.setItem(key, help.open ? 'open' : 'closed'); } catch (_) {}
      });
    }
    const openTarget = () => {
      if (this._config.tap_target === 'more-info' && device.vacuum_entity) {
        this.dispatchEvent(new CustomEvent('hass-more-info',{detail:{entityId:device.vacuum_entity},bubbles:true,composed:true})); return;
      }
      if (this._config.tap_target === 'panel') {
        const query=device.vacuum_entity ? '?vacuum='+encodeURIComponent(device.vacuum_entity) : '';
        history.pushState(null,'','/vacuum-water-monitor'+query); window.dispatchEvent(new Event('location-changed')); return;
      }
      this._compactExpanded = true; this._render({preserveDraft:true});
      sr.querySelector('.tab-btn[aria-selected="true"]')?.focus();
    };
    sr.querySelector('#vwm-expand')?.addEventListener('click', openTarget);
    sr.querySelector('[data-r6-details]')?.addEventListener('click', () => {
      this._compactExpanded=true; this._render({preserveDraft:true}); sr.querySelector('.tab-btn[aria-selected="true"]')?.focus();
    });
    sr.querySelector('[data-vwm-integration-info-close]')?.addEventListener('click', () => {
      try { localStorage.setItem(VWM_INTEGRATION_INFO_KEY, vwmMinorVersion()); } catch (_) { /* hidden for this page only */ }
      this._integrationInfoClosed = vwmMinorVersion();
      this._lastHtml = ''; this._render({preserveDraft:true});
    });
    sr.querySelector('#vwm-collapse')?.addEventListener('click', () => {
      this._compactExpanded = false; this._render({preserveDraft:true}); sr.querySelector('#vwm-expand')?.focus();
    });
    sr.querySelector('#vwm-copy-diagnostics')?.addEventListener('click', async () => {
      const report = sr.querySelector('#vwm-diagnostic-report');
      const status = sr.querySelector('#vwm-copy-status');
      try {
        await navigator.clipboard.writeText(report.textContent);
        status.textContent = this._lang === 'pl' ? 'Skopiowano' : this._lang === 'it' ? 'Copiato' : 'Copied';
      } catch (_) {
        const range = document.createRange(); range.selectNodeContents(report);
        const selection = window.getSelection(); selection.removeAllRanges(); selection.addRange(range);
        status.textContent = this._lang === 'pl' ? 'Zaznaczono tekst do ręcznego skopiowania' : this._lang === 'it' ? 'Testo selezionato da copiare a mano' : 'Text selected for manual copying';
      }
    });

    sr.querySelector('#vwm-access-save')?.addEventListener('click', async () => {
      const status = sr.querySelector('#vwm-access-status');
      const features = {};
      for (const row of sr.querySelectorAll('[data-access-row]')) {
        const feature = row.dataset.feature, operation = row.dataset.operation;
        const mode = row.querySelector('[data-access-mode]').value;
        const ids = row.querySelector('[data-access-users]').value.split(',').map(x => x.trim()).filter(Boolean);
        const entities = row.querySelector('[data-access-entities]').value.split(',').map(x => x.trim()).filter(Boolean);
        const limited = row.querySelector('[data-access-limit]').checked;
        if (mode === 'inherit' && !limited) continue;
        const rule = {mode, ...(mode === 'selected_users' ? {user_ids:ids} : {}), ...(limited ? {entity_ids:entities} : {})};
        (features[feature] ||= {})[operation] = rule;
      }
      try {
        await this._hass.callWS({type:`${VWM_DOMAIN}/set_feature_access`, policy:{schema:1,features}});
        await this._refreshFeatureAccess();
        if (status) status.textContent = this._lang === 'pl' ? 'Dostęp zapisano.' : this._lang === 'it' ? 'Accesso salvato.' : 'Access saved.';
      } catch (err) { if (status) status.textContent = this._lang === 'pl' ? 'Nie zapisano dostępu. Sprawdź dane i uprawnienia.' : this._lang === 'it' ? 'Accesso non salvato. Controlla i dati inseriti e i permessi.' : 'Access was not saved. Check the inputs and permissions.'; }
    });
    if (!this._featureAllowed('water', 'execute', device)) sr.querySelectorAll('[data-vwm-act], [data-setup="confirm-full"]').forEach(button => { button.disabled = true; });
    const readOnlyReason = this._lang === 'pl' ? 'Tylko administrator może to zmienić.' : this._lang === 'it' ? 'Può modificarlo solo un amministratore.' : 'Only an administrator can change this.';
    const lock = control => { control.disabled = true; if (!control.title) control.title = readOnlyReason; control.setAttribute('aria-description', readOnlyReason); };
    if (!this._featureAllowed('settings', 'execute', device)) sr.querySelectorAll('.dup-btn, #hist-log-btn, .maint-done-btn, .maint-del-btn, #vwm-tab-panel .maint-add-btn:not(#cal-save), #vwm-settings-robots input, #vwm-settings-robots button, #vwm-settings-refill input, #vwm-settings-refill select, #vwm-settings-refill button, #vwm-settings-signals input, #vwm-settings-signals select, #vwm-settings-signals button, #vwm-settings-model button, #vwm-dirty-capacity').forEach(lock);
    if (!this._featureAllowed('measurements', 'execute', device)) sr.querySelectorAll('#vwm-settings-calibration input, #vwm-settings-calibration select, #vwm-settings-calibration button').forEach(lock);
    const chartTip=sr.querySelector('[data-chart-tooltip]');
    sr.querySelectorAll('[data-chart-tip]').forEach(point=>{const show=()=>{if(chartTip)chartTip.textContent=point.dataset.chartTip;};point.addEventListener('focus',show);point.addEventListener('pointerenter',show);point.addEventListener('click',show);});
    sr.querySelector('[data-chart-selector]')?.addEventListener('change',event=>{if(chartTip)chartTip.textContent=event.target.value;});
    sr.querySelector('[data-server-retry]')?.addEventListener('click', () => {this._serverLoadError=false;this._ensureServerState(true);this._lastHtml='';this._render({preserveDraft:true});});
    sr.querySelector('[data-history-retry]')?.addEventListener('click', () => {this._waterHistory=null;this._lastHtml='';this._render({preserveDraft:true});});
    sr.querySelector('[data-vwm-refresh-retry]')?.addEventListener('click', () => this._retryBindingRefresh());
    sr.querySelectorAll('.dup-btn').forEach(btn => {
      btn.addEventListener('click', async (e) => {
        e.stopPropagation();
        const entity = btn.dataset.dup;
        const target = btn.dataset.target;
        if (!entity || !target) return;
        btn.disabled = true;
        const result = await this._saveServerSettings({ robot_links: { [entity]: target } }, {partial:true});
        if (!result.ok) btn.disabled = false;
        this._lastHtml = '';
        this._render({ preserveDraft: true });
      });
    });

    // Setup panel: confirm a full tank, set or reset the tank size, open signal mapping.
    sr.querySelectorAll('[data-setup]').forEach(btn => {
      btn.addEventListener('click', async (e) => {
        e.preventDefault();
        e.stopPropagation();
        const L = this._setupText();
        const action = btn.dataset.setup;
        const vacuum = btn.dataset.vacuum;
        if (!vacuum) return;
        if (action === 'edit-capacity') {
          this._capacityEdit = this._capacityEdit === vacuum ? null : vacuum;
          this._lastHtml = '';
          this._render({ preserveDraft: true });
          return;
        }
        if (action === 'open-signals') { this.setActiveTab('settings'); this._pendingSettingsAnchor = 'signals'; this._lastHtml = ''; this._render(); return; }
        let value;
        const sizeKey = { 'save-capacity': 'capacity_ml', 'reset-capacity': 'capacity_ml', 'save-dirty-capacity': 'dirty_capacity_ml', 'reset-dirty-capacity': 'dirty_capacity_ml' }[action];
        if (sizeKey) {
          const input = btn.closest('[data-capacity-form]')?.querySelector('input[type="number"]') || sr.getElementById('vwm-capacity-input');
          value = action.startsWith('reset-') ? null : Number(input && input.value);
          if (value !== null && !(Number.isFinite(value) && value >= 100 && value <= 10000)) {
            this._toast(L.invalidSize, true);
            return;
          }
        }
        btn.disabled = true;
        try {
          if (action === 'confirm-full') {
            await this._resetWaterState({ vacuum_entity: vacuum });
          } else if (sizeKey) {
            const result = await this._hass.callWS({ type: `${VWM_DOMAIN}/set_device_options`, vacuum_entity: vacuum, options: { [sizeKey]: value } });
            if (result && result.settings) { this._serverState.settings = result.settings; this._applyServerSettings(); }
            if (result?.bindings_refreshed === false) this._bindingRefreshState = 'failed';
            this._capacityEdit = null;
          }
          await this._refreshHealth(true);
        } catch (err) {
          console.error('[ha-vacuum-water-monitor] setup action failed:', err);
          this._toast((err && err.message) || L.failed, true);
        }
        btn.disabled = false;
        this._lastHtml = '';
        this._render({ preserveDraft: true });
      });
    });

    // Refilled, The tank is empty now and Undo: one request per press.
    sr.querySelectorAll('[data-vwm-act]').forEach(btn => {
      btn.addEventListener('click', (event) => {
        event.preventDefault();
        event.stopPropagation();
        if (btn.disabled) return;
        btn.disabled = true;
        this._runWaterAction(btn.dataset.vwmAct, btn.dataset.vacuum);
      });
    });

    for (const key of ['warning_threshold','critical_threshold']) {
      sr.getElementById('vwm-' + key.replace('_','-'))?.addEventListener('input', event => {
        const output = sr.querySelector(`[data-threshold-liters="${key}"]`);
        if (output) output.textContent = event.target.value !== '' && Number.isFinite(Number(event.target.value)) ? _vwmLitres(Number(output.dataset.capacity) * Number(event.target.value) / 100000, this._litreLocale()) + ' L' : '—';
      });
    }
    sr.querySelectorAll('[data-notify-save],[data-notify-test]').forEach(button => button.addEventListener('click', async () => {
      const form = button.closest('[data-notification-form]'); if (!form) return;
      button.disabled = true;
      await this._saveNotificationSettings(form, button.hasAttribute('data-notify-test'));
      button.disabled = false;
    }));
    sr.querySelector('#vwm-save-thresholds')?.addEventListener('click', async event => {
      if (!this._hass?.user?.is_admin) return;
      const warning = Number(sr.getElementById('vwm-warning-threshold').value);
      const critical = Number(sr.getElementById('vwm-critical-threshold').value);
      const status = sr.getElementById('vwm-threshold-status');
      if (!(warning >= 1 && warning <= 99 && critical >= 1 && critical < warning)) {
        status.textContent = this._waterText('Enter thresholds from 1 to 99%; critical must be lower than warning.'); return;
      }
      event.currentTarget.disabled = true;
      const result = await this._saveServerSettings({warning_threshold:warning, critical_threshold:critical});
      const button = sr.getElementById('vwm-save-thresholds'); if (button) button.disabled = false;
      const message = sr.getElementById('vwm-threshold-status');
      if (message) message.textContent = this._waterText(result.ok ? 'Thresholds saved' : 'Could not save thresholds. Try again.');
    });
    sr.querySelector('[data-open-confidence]')?.addEventListener('click', () => {
      const panel = sr.getElementById('vwm-confidence'); if (panel) { panel.open = true; panel.scrollIntoView?.({block:'nearest'}); panel.querySelector('summary')?.focus(); }
    });
    sr.querySelectorAll('[data-confidence-view]').forEach(button => button.addEventListener('click', () => {
      sr.querySelectorAll('[data-confidence-view]').forEach(b => b.setAttribute('aria-pressed', String(b === button)));
      sr.querySelectorAll('[data-confidence-panel]').forEach(panel => { panel.hidden = panel.dataset.confidencePanel !== button.dataset.confidenceView; });
    }));
    // Tab navigation
    sr.querySelectorAll('.tab-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        this._setNotifyMessage('');
        this._activeTab = this._canonicalTab(btn.dataset.tab);
        history.replaceState(null, '', location.pathname + '#' + this._toolId + '/' + this._activeTab);
        try { localStorage.setItem('ha-tools-vacuum-water-monitor-settings', JSON.stringify({ _activeTab: this._activeTab, _activeDeviceIdx: this._activeDeviceIdx })); } catch(e) { console.debug('[ha-vacuum-water-monitor] caught:', e); }
        this._render();
      });
    });

    sr.querySelectorAll('.tab-btn').forEach(btn => btn.addEventListener('keydown', event => {
      const tabs = [...sr.querySelectorAll('.tab-btn')];
      const index = tabs.indexOf(btn);
      const next = event.key === 'ArrowRight' ? (index + 1) % tabs.length : event.key === 'ArrowLeft' ? (index + tabs.length - 1) % tabs.length : event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : null;
      if (next === null) return;
      event.preventDefault(); const id = tabs[next].dataset.tab; tabs[next].click(); sr.querySelector(`[data-tab="${id}"]`)?.focus();
    }));
    sr.querySelectorAll('[data-settings-anchor]').forEach(link => link.addEventListener('click', event => {
      event.preventDefault(); const section = sr.getElementById('vwm-settings-' + link.dataset.settingsAnchor);
      const group = section?.querySelector('details.vwm-settings-group'); if (group && !group.open) group.open = true;
      section?.scrollIntoView?.({block:'start'}); section?.focus();
    }));
    const modelDb = sr.getElementById('vwm-model-db');
    modelDb?.addEventListener('toggle', () => {
      if (modelDb.open === !!this._modelDbOpen) return;
      this._modelDbOpen = modelDb.open;
      if (modelDb.open) this._ensureFullCatalog();
      this._lastHtml = ''; this._render({ preserveDraft: true });
      if (modelDb.open) this.shadowRoot.getElementById('vwm-model-search')?.focus({preventScroll:true});
    });
    const modelSearch = sr.getElementById('vwm-model-search');
    if (modelSearch) { this._filterModelRows(sr); modelSearch.addEventListener('input', () => { this._modelSearch = modelSearch.value; this._filterModelRows(sr); }); }
    sr.querySelectorAll('details.vwm-settings-group').forEach(group => group.addEventListener('toggle', () => {
      this._settingsOpen = this._settingsOpen || new Set();
      if (group.open) this._settingsOpen.add(group.dataset.settingsGroup); else this._settingsOpen.delete(group.dataset.settingsGroup);
    }));
    if (this._pendingSettingsAnchor) { const section = sr.getElementById('vwm-settings-' + this._pendingSettingsAnchor); const group = section?.querySelector('details.vwm-settings-group'); if (group) { group.open = true; (this._settingsOpen = this._settingsOpen || new Set()).add(this._pendingSettingsAnchor); } section?.scrollIntoView?.({block:'start'}); section?.focus(); this._pendingSettingsAnchor = null; }
    sr.getElementById('vwm-sharing-intro')?.addEventListener('toggle', event => { this._sharingIntroOpen = event.target.open; });
    const activeChip = sr.querySelector('.device-tabs.many .dtab-active');
    if (activeChip && activeChip.parentElement) {
      const strip = activeChip.parentElement;
      if (activeChip.offsetLeft + activeChip.offsetWidth > strip.scrollLeft + strip.clientWidth || activeChip.offsetLeft < strip.scrollLeft) strip.scrollLeft = Math.max(0, activeChip.offsetLeft - 8);
    }
    // Device tabs
    sr.querySelectorAll('.dtab').forEach(btn => {
      btn.addEventListener('click', () => {
        this._viewVacuum = null;
        this._activeDeviceIdx = parseInt(btn.dataset.didx) || 0;
        try { localStorage.setItem('ha-tools-vacuum-water-monitor-settings', JSON.stringify({ _activeTab: this._activeTab, _activeDeviceIdx: this._activeDeviceIdx })); } catch(e) { console.debug('[ha-vacuum-water-monitor] caught:', e); }
        this._render();
      });
    });

    // Maintenance: add item
    const maintAddBtn = sr.querySelector('.maint-add-btn');
    if (maintAddBtn) {
      maintAddBtn.addEventListener('click', async () => {
        const name = (sr.querySelector('#maint-name') || {}).value || '';
        const days = parseInt((sr.querySelector('#maint-days') || {}).value) || null;
        const icon = (sr.querySelector('#maint-icon') || {}).value || '\uD83D\uDD27';
        if (!name.trim()) return;
        await this._saveMaintenanceItems([...this._maintenanceItems, { name: name.trim(), intervalDays: days, icon, lastDone: null }]);
      });
    }

    // Maintenance: mark done
    sr.querySelectorAll('.maint-done-btn').forEach(btn => {
      btn.addEventListener('click', async () => {
        const idx = parseInt(btn.dataset.idx);
        if (this._maintenanceItems[idx]) await this._saveMaintenanceItems(this._maintenanceItems.map((item, i) => i === idx ? {...item, lastDone: Date.now()} : item));
      });
    });

    // Maintenance: delete
    sr.querySelectorAll('.maint-del-btn').forEach(btn => {
      btn.addEventListener('click', async () => {
        const idx = parseInt(btn.dataset.idx);
        await this._saveMaintenanceItems(this._maintenanceItems.filter((_, i) => i !== idx));
      });
    });

    // History: log manual session
    const histLogBtn = sr.querySelector('#hist-log-btn');
    if (histLogBtn) {
      histLogBtn.addEventListener('click', async () => {
        const area = (sr.querySelector('#hist-area') || {}).value || '';
        const waterInput = (sr.querySelector('#hist-water') || {}).value || '';
        const duration = (sr.querySelector('#hist-duration') || {}).value || '';
        if (!area && !waterInput && !duration) return;
        const water = this._sessionNumber(waterInput);
        const saved = await this._saveSession(device, { area, water, duration });
        const current = ['hist-area', 'hist-water', 'hist-duration'].map(id => sr.getElementById(id));
        const sameOwner = current[0]?.closest('[data-history-owner]')?.dataset.historyOwner === (device?.vacuum_entity || '');
        if (saved && sameOwner && current.every((input, index) => input && input.value === [area, waterInput, duration][index])) {
          current.forEach(input => { input.value = ''; });
        }
        this._render({preserveDraft:true});
      });
    }

    // Refill methods toggle
    const calSave = sr.querySelector('#cal-save');
    if (calSave) calSave.addEventListener('click', () => this._saveLocalMeasurement(device));
    sr.getElementById('cal-plan-save')?.addEventListener('click', () => this._saveMeasurementPlan(device));
    sr.querySelectorAll('[data-measurement-field]').forEach(input => input.addEventListener('input', () => {
      const confirm = sr.getElementById('cal-plan-confirm'); if (confirm) confirm.checked = false;
    }));
    for (const id of ['cal-share-enabled','cal-share-sample']) {
      sr.getElementById(id)?.addEventListener('change', () => {
        this._invalidateContribution();
        this._restoreContributionPreview(device);
      });
    }
    sr.getElementById('cal-share-consent')?.addEventListener('change', () => this._renderContributionConsent());
    const calPreview = sr.querySelector('#cal-preview');
    if (calPreview) calPreview.addEventListener('click', () => this._previewCalibration(device));
    for (const id of ['cal-cycle', 'cal-observed', 'cal-resolution']) {
      sr.getElementById(id)?.addEventListener('input', () => {
        this._invalidateContribution();
        this._localMeasurementGeneration = (this._localMeasurementGeneration || 0) + 1;
        this._localMeasurementStatus = null;
        const localStatus = sr.getElementById('cal-local-status');
        if (localStatus) localStatus.textContent = '';
        if (id === 'cal-cycle') {
          const index = Number(sr.getElementById(id)?.value);
          const sessions = this._serverState?.tank_states?.[device?.vacuum_entity]?.automatic_sessions;
          const readiness = sr.getElementById('cal-readiness');
          if (readiness) readiness.textContent = this._measurementReadiness(Array.isArray(sessions) ? sessions[index] : null);
          for (const confirmId of ['cal-boundaries','cal-uninterrupted']) {
            const checkbox = sr.getElementById(confirmId); if (checkbox) checkbox.checked = false;
          }
        }
        const download = sr.getElementById('cal-download');
        if (download) download.disabled = true;
        const preview = sr.getElementById('cal-export-preview');
        if (preview) { preview.value = ''; preview.hidden = true; }
      });
    }

    const refillSave = sr.querySelector('#vwm-refill-save');
    if (refillSave) refillSave.addEventListener('click', () => this._saveRefillChoices(device));
    const refillLegacyRemove = sr.querySelector('#vwm-refill-legacy-remove');
    if (refillLegacyRemove) refillLegacyRemove.addEventListener('click', () => this._removeLegacyRefillAutomations(device));
    const btnCreate = sr.querySelector('#refill-btn-create');
    if (btnCreate) {
      btnCreate.addEventListener('click', async () => {
        btnCreate.textContent = this._waterText('Creating…');
        const newId = await this._createRefillButton(device);
        if (newId) {
          btnCreate.textContent = this._waterText('Created');
          const select = sr.querySelector('#vwm-refill-button');
          if (select) {
            if (![...select.options].some(option => option.value === newId)) select.add(new Option(newId, newId));
            select.value = newId;
          }
          const status = sr.getElementById('vwm-refill-status');
          if (status) { status.textContent = this._waterText('Helper created. Press Save refill options to use it.'); status.style.color = 'var(--bento-text-secondary)'; }
        } else {
          btnCreate.textContent = this._waterText('Error');
          setTimeout(() => { btnCreate.textContent = this._waterText('+ Create input_button'); }, 2000);
        }
      });
    }

    // Signal mapping: manual entity assignment for roles auto-discovery could
    // not resolve (or resolved ambiguously). Stored per vacuum in the HA Store.
    const formerVolumeSave = sr.querySelector('#vwm-former-volume-save');
    if (formerVolumeSave) formerVolumeSave.addEventListener('click', async () => {
      const status = sr.querySelector('#vwm-former-volume-status');
      const value = String(sr.querySelector('#vwm-former-volume-sensor')?.value || '').trim();
      if (value && !/^sensor\.[a-z0-9_]+$/.test(value)) {
        if (status) status.textContent = this._lang === 'pl' ? 'Podaj identyfikator sensor.*.' : this._lang === 'it' ? "Inserisci l'ID di un'entità sensor.*." : 'Enter a sensor.* entity ID.';
        return;
      }
      if (!device?.vacuum_entity) return;
      formerVolumeSave.disabled = true;
      const result = await this._saveServerSettings({configured_devices:[{vacuum_entity:device.vacuum_entity, physical_learning_source_sensor:value || null, config_provenance:{authored_fields:['physical_learning_source_sensor']}}]}, {partial:true});
      const current = sr.querySelector('#vwm-former-volume-status');
      if (current) current.textContent = result.ok ? (this._lang === 'pl' ? 'Zapisano.' : this._lang === 'it' ? 'Salvato.' : 'Saved.') : (this._lang === 'pl' ? 'Nie zapisano. Spróbuj ponownie.' : this._lang === 'it' ? 'Impossibile salvare. Riprova.' : 'Could not save. Try again.');
      const button = sr.querySelector('#vwm-former-volume-save');
      if (button) button.disabled = false;
    });

    const signalSave = sr.querySelector('#vwm-signal-save');
    if (signalSave) {
      signalSave.addEventListener('click', async () => {
        const status = sr.querySelector('#vwm-signal-status');
        const vacuumId = String(device?.vacuum_entity || '');
        if (!vacuumId) {
          if (status) status.innerHTML = `<span style="color:#ef4444">${this._waterText('No vacuum selected.')}</span>`;
          return;
        }
        const all = { ...(this._serverState?.settings?.signal_overrides || {}) };
        const previous = all[vacuumId] && typeof all[vacuumId] === 'object' ? all[vacuumId] : {};
        const entry = { ...previous };
        // Compare against the raw backend descriptor, not `device.signals`:
        // the latter already has any stored override applied, so it would
        // always compare equal and no change could ever be saved.
        const descriptor = this._backendDescriptor(device);
        const autoSignals = descriptor?.signals && typeof descriptor.signals === 'object' ? descriptor.signals : {};
        const explicitKeys = this._explicitDeviceKeys(device);
        const ambiguousRoles = new Set((Array.isArray(device?.ambiguous_roles) ? device.ambiguous_roles : []).map(r => String(r)));
        sr.querySelectorAll('.vwm-signal-select').forEach(select => {
          const role = select.dataset.role;
          if (!role) return;
          const value = String(select.value || '').trim();
          // Baseline is what this role would resolve to with no override at
          // all: an authored YAML field where present, otherwise discovery.
          // Comparing against discovery alone would silently pin a YAML value
          // as an override and make later YAML edits stop taking effect.
          const baseline = explicitKeys.has(role)
            ? String(device?.[role] ?? '')
            : String(autoSignals[role] ?? '');
          // Only a genuine correction is stored, so confirming what discovery
          // already found does not pin the role and the device keeps
          // benefiting from future detection improvements. An ambiguous role
          // is the exception: there the confirmation is the point, and it also
          // clears the warning.
          if (value && (value !== baseline || ambiguousRoles.has(role))) entry[role] = value;
          else delete entry[role];
        });
        if (Object.keys(entry).length) all[vacuumId] = entry;
        else delete all[vacuumId];
        signalSave.disabled = true;
        signalSave.textContent = this._waterText('Saving…');
        if (status) { status.textContent = this._waterText('Saving to Home Assistant…'); status.style.color = 'var(--bento-text-secondary)'; }
        const changes = {};
        for (const key of new Set([...Object.keys(previous), ...Object.keys(entry)])) {
          if (previous[key] !== entry[key]) changes[key] = Object.hasOwn(entry, key) ? entry[key] : null;
        }
        const result = await this._saveServerSettings({ signal_overrides: {[vacuumId]: changes} }, {partial:true});
        const currentSave = sr.querySelector('#vwm-signal-save');
        const currentStatus = sr.querySelector('#vwm-signal-status');
        if (currentSave) { currentSave.disabled = false; currentSave.textContent = this._waterText('Save signal mapping'); }
        if (!result.ok) {
          if (currentStatus) currentStatus.innerHTML = `<span style="color:#ef4444">${this._waterText('Could not save signal mapping. Please try again.')}</span>`;
          return;
        }
        if (currentStatus) currentStatus.innerHTML = `<span style="color:#22c55e">${this._waterText('Saved — signal mapping applied.')}</span>`;
        setTimeout(() => this._render(), 1500);
      });
    }

    // Add manual vacuum
    const addManualBtn = sr.querySelector('#btn-add-manual-vacuum');
    if (addManualBtn) {
      addManualBtn.addEventListener('click', async () => {
        const input = sr.querySelector('#manual-vacuum-entity');
        const entityId = (input && input.value || '').trim();
        if (!entityId) return;
        if (!entityId.startsWith('vacuum.')) {
          addManualBtn.textContent = this._waterText('Must start with vacuum.');
          addManualBtn.style.color = '#ef4444';
          setTimeout(() => { addManualBtn.textContent = this._waterText('+ Add'); addManualBtn.style.color = ''; }, 2000);
          return;
        }
        if (await this._addUserDevice(entityId)) {
          addManualBtn.textContent = this._waterText('Added');
          addManualBtn.style.color = '#22c55e';
          setTimeout(() => { addManualBtn.textContent = this._waterText('+ Add'); addManualBtn.style.color = ''; this._render(); }, 800);
        } else {
          addManualBtn.textContent = this._waterText('Already added');
          setTimeout(() => { addManualBtn.textContent = this._waterText('+ Add'); addManualBtn.style.color = ''; }, 1500);
        }
      });
    }

    // Click discovered vacuum to add
    sr.querySelectorAll('.disc-add-btn').forEach(btn => {
      btn.addEventListener('click', async (e) => {
        e.stopPropagation();
        const entityId = btn.dataset.entity;
        if (await this._addUserDevice(entityId)) {
          btn.textContent = this._waterText('Added');
          btn.style.color = '#22c55e';
          setTimeout(() => this._render(), 800);
        }
      });
    });

    // Remove user-added device
    sr.querySelectorAll('.user-dev-remove').forEach(btn => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this._removeUserDevice(btn.dataset.entity);
        this._render();
      });
    });

  }

  get preview() { return Boolean(this._explicitPreview || this._pickerPreview); }

  set preview(value) {
    const previous = this.preview;
    this._explicitPreview = Boolean(value);
    if (previous === this.preview) return;
    this._syncPreviewMode();
    if (this.isConnected) {
      this._lastHtml = '';
      this._render({preserveDraft:true});
      this._ensureServerState(true);
    }
  }

  _syncPreviewMode() {
    if (this.preview) {
      if (!this.inert && !this.hasAttribute('inert')) {
        this.inert = true;
        this._ownsPreviewInert = true;
      }
    } else if (this._ownsPreviewInert) {
      this.inert = false;
      this._ownsPreviewInert = false;
    }
  }

  connectedCallback() {
    // HA's native card picker assigns hass/config while detached and does not
    // set preview. Identify its shadow-root host before any Store writes.
    let picker = false;
    for (let node=this; node;) {
      if (node.localName === 'hui-card-picker' || node.localName === 'hui-suggestion-picker') {
        picker = true;
        break;
      }
      const root=node.getRootNode?.();
      node=node.parentElement || root?.host || null;
    }
    this._pickerPreview = picker;
    if (this._hass) { this._themeSynced = true; this._syncTheme(this._hass); }
    this._syncPreviewMode();
    this._lastHtml = '';
    this._render({preserveDraft:true});
    this._ensureServerState(true);
  }

  disconnectedCallback() {
    // Clear render scheduling and release the live subscription.
    this._renderScheduled = false;
    this._closeServerSubscription();
    this._serverReady = false;
  }

  _canonicalTab(tabId) {
    return ({stats:'history', database:'settings'})[tabId] || (['water','history','maintenance','settings'].includes(tabId) ? tabId : 'water');
  }

  setActiveTab(tabId) {
    this._pendingSettingsAnchor = tabId === 'database' ? 'model' : null;
    if (tabId === 'database') this._modelDbOpen = true;
    if (this._canonicalTab(tabId) !== this._activeTab) this._setNotifyMessage('');
    this._activeTab = this._canonicalTab(tabId);
    try { localStorage.setItem('ha-tools-vacuum-water-monitor-settings', JSON.stringify({_activeTab:this._activeTab, _activeDeviceIdx:this._activeDeviceIdx})); } catch (_) {}
    this._render();
  }

}

VWM_LAYOUT_API.registerCardOnce(window, 'ha-vacuum-water-monitor', HAVacuumWaterMonitor, {
  type: 'ha-vacuum-water-monitor',
  name: 'Vacuum Water Monitor',
  description: 'Track water levels, maintenance schedule, cleaning history, and stats for robot vacuums. Multi-device, brand profiles, auto-discovery.',
  preview: true,
});

class HaVacuumWaterMonitorEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this._config = {};
  }
  setConfig(config) {
    this._config = { ...config };
    // Load persisted UI state
    try {
      const _saved = localStorage.getItem('ha-tools-vacuum-water-monitor-settings');
      if (_saved) {
        const _s = JSON.parse(_saved);
        if (_s._activeTab) this._activeTab = _s._activeTab;
        if (_s._activeDeviceIdx !== undefined) this._activeDeviceIdx = _s._activeDeviceIdx;
      }
    } catch(e) { console.debug('[ha-vacuum-water-monitor] caught:', e); }
    this._render();
  }
  _dispatch() {
    this.dispatchEvent(new CustomEvent('config-changed', { detail: { config: this._config }, bubbles: true, composed: true }));
  }
  set hass(value) {
    const language = value?.locale?.language || value?.language || 'en';
    const changed = language !== (this._hass?.locale?.language || this._hass?.language || 'en');
    this._hass = value;
    this.classList.toggle('bento-dark', !!value?.themes?.darkMode);
    if (changed || !this.shadowRoot.firstChild) this._render();
  }
  _render() {
    const pl = (this._hass?.locale?.language || this._hass?.language || 'en').startsWith('pl'), it = (this._hass?.locale?.language || this._hass?.language || 'en').startsWith('it');
    const labels = pl ? {title:'Tytuł', default_tab:'Zakładka początkowa', tabs:'Widoczne zakładki', show_help:'Pokaż pomoc', show_support:'Pokaż wsparcie', compact:'Dawny widok kompaktowy', variant:'Wariant karty', tap:'Dotknięcie karty'}
      : it ? {title:'Titolo', default_tab:'Scheda iniziale', tabs:'Schede visibili', show_help:'Mostra la guida', show_support:'Mostra il sostegno', compact:'Vecchia vista compatta', variant:'Variante della scheda', tap:'Tocco sulla scheda'} : {title:'Title', default_tab:'Default tab', tabs:'Visible tabs', show_help:'Show help', show_support:'Show support', compact:'Legacy compact view', variant:'Card variant', tap:'Card tap'};
    const tabs = [['water',pl?'Woda':it ? 'Acqua' : 'Water'],['history',pl?'Historia':it ? 'Cronologia' : 'History'],['maintenance',pl?'Konserwacja':it ? 'Manutenzione' : 'Maintenance'],['settings',pl?'Ustawienia':it ? 'Impostazioni' : 'Settings']];
    const visibleTabs = tabs.filter(([id])=>!Array.isArray(this._config.tabs)||this._config.tabs.includes(id));
    if (!visibleTabs.length) visibleTabs.push(tabs[0]);
    this.shadowRoot.innerHTML = `<style>
      :host {display:block;padding:16px;color:var(--primary-text-color);color-scheme:light;font-size:14px}
      :host(.bento-dark){color-scheme:dark}
      label {display:block;margin-block:12px} input,select {min-height:44px;max-width:100%;box-sizing:border-box;font-size:14px;color:var(--primary-text-color);background:var(--card-background-color);border:1px solid var(--divider-color);padding:8px} fieldset{min-width:0} legend{font-size:14px}
      :focus-visible{outline:2px solid var(--primary-color);outline-offset:2px}
      </style><h3>Vacuum Water Monitor</h3>
      <label for="cf_title">${labels.title}</label><input id="cf_title" value="${_esc(this._config.title ?? 'Vacuum Water Monitor')}">
      <label for="cf_default_tab">${labels.default_tab}</label><select id="cf_default_tab">${visibleTabs.map(([id,label])=>`<option value="${id}" ${this._config.default_tab===id?'selected':''}>${label}</option>`).join('')}</select>
      <label for="cf_variant">${labels.variant}</label><select id="cf_variant"><option value="" ${!this._config.variant?'selected':''}>${pl?'Zgodny ze starą konfiguracją':it ? 'Configurazione precedente' : 'Legacy configuration'}</option>${['tile','compact','full'].map(v=>`<option value="${v}" ${this._config.variant===v?'selected':''}>${v}</option>`).join('')}</select>
      <label for="cf_tap_target">${labels.tap}</label><select id="cf_tap_target">${[['full',pl?'Pełna karta':it ? 'Scheda completa' : 'Full card'],['more-info',pl?'Więcej informacji HA':it ? 'Altre informazioni di HA' : 'HA more info'],['panel',pl?'Panel VWM':it ? 'Pannello VWM' : 'VWM panel']].map(([id,label])=>`<option value="${id}" ${(this._config.tap_target||'full')===id?'selected':''}>${label}</option>`).join('')}</select>
      <fieldset><legend>${labels.tabs}</legend>${tabs.map(([id,label])=>`<label><input type="checkbox" data-tab-option="${id}" ${!Array.isArray(this._config.tabs)||this._config.tabs.includes(id)?'checked':''}>${label}</label>`).join('')}</fieldset>
      ${['show_help','show_support',...(!this._config.variant?['compact']:[])].map(key=>`<label><input id="cf_${key}" type="checkbox" ${key==='compact' ? this._config[key]===true?'checked':'' : this._config[key]!==false?'checked':''}>${labels[key]}</label>`).join('')}`;
    this.shadowRoot.querySelector('#cf_title').addEventListener('input', e => { this._config={...this._config,title:e.target.value};this._dispatch(); });
    this.shadowRoot.querySelector('#cf_tap_target').addEventListener('change', e => {this._config={...this._config,tap_target:e.target.value};this._dispatch();});
    this.shadowRoot.querySelector('#cf_variant').addEventListener('change', e => { const next={...this._config}; if(e.target.value) next.variant=e.target.value; else delete next.variant; this._config=next; this._dispatch(); this._render(); this.shadowRoot.querySelector('#cf_variant')?.focus(); });
    this.shadowRoot.querySelector('#cf_default_tab').addEventListener('change', e => { this._config={...this._config,default_tab:e.target.value};this._dispatch(); });
    for (const key of ['show_help','show_support',...(!this._config.variant?['compact']:[])]) this.shadowRoot.querySelector('#cf_'+key).addEventListener('change',e=>{this._config={...this._config,[key]:e.target.checked};this._dispatch();});
    this.shadowRoot.querySelectorAll('[data-tab-option]').forEach(input=>input.addEventListener('change',()=>{
      const selected=[...this.shadowRoot.querySelectorAll('[data-tab-option]:checked')].map(node=>node.dataset.tabOption);
      if (!selected.length) {input.checked=true;return;}
      // Keep legacy/extension tab IDs untouched during visual editing.
      const extra=(this._config.tabs||[]).filter(id=>!tabs.some(([known])=>known===id));
      this._config={...this._config,tabs:[...selected,...extra],default_tab:selected.includes(this._config.default_tab)?this._config.default_tab:selected[0]};this._dispatch();this._render();this.shadowRoot.querySelector(`[data-tab-option="${input.dataset.tabOption}"]`)?.focus();
    }));
  }
  connectedCallback() { this._render(); }
}
if (!customElements.get('ha-vacuum-water-monitor-editor')) { customElements.define('ha-vacuum-water-monitor-editor', HaVacuumWaterMonitorEditor); }

})();
