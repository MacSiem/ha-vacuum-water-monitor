"""5.18.0 visual review: text contrast, the percentage line, the editor and the Italian tile."""
import json
import re
import unittest

from test_518_card import HARNESS, ROOT, node, tank

# Home Assistant default theme: primary text and card background.
THEMES = {"light": ("#212121", "#ffffff"), "dark": ("#e1e1e1", "#1c1c1c")}


def show(body, **payload):
    return node(HARNESS % body, payload)


def rgb(value):
    return [int(value[i:i + 2], 16) for i in (1, 3, 5)]


def ratio(theme, tint=None):
    """Contrast of the theme text on the card, with the optional rgba() tint over it."""
    foreground, card = (rgb(value) for value in THEMES[theme])
    if tint:
        r, g, b, a = (float(part) for part in re.match(r"rgba\(([^)]*)\)", tint).group(1).split(","))
        card = [a * top + (1 - a) * below for top, below in zip((r, g, b), card)]

    def luminance(color):
        channel = [v / 255 for v in color]
        channel = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in channel]
        return .2126 * channel[0] + .7152 * channel[1] + .0722 * channel[2]

    high, low = sorted((luminance(foreground), luminance(card)), reverse=True)
    return (high + .05) / (low + .05)


# Every state below is produced by the card itself from entity and server states.
STATES = r"""
 const put=(entity,state)=>{hass.states[entity]={entity_id:entity,state,attributes:{}};};
 put('binary_sensor.clean','on');put('binary_sensor.dirty','off');put('binary_sensor.short','unknown');put('binary_sensor.mop','off');
 const style=el=>el.getAttribute('style')||'';
 const out={filter:[]};
 const config=days=>{put('sensor.filter',days);card.setConfig({devices:[{vacuum_entity:id,name:'T90',dock_clean_water_sensor:'binary_sensor.clean',
   dock_dirty_water_sensor:'binary_sensor.dirty',water_shortage_sensor:'binary_sensor.short',mop_attached_sensor:'binary_sensor.mop',filter_sensor:'sensor.filter'}],show_support:false});card.hass=hass;};
 for(const days of ['3','20','90']){
  config(days);await pause(150);card._serverState.registry_identity_conflicts=[{entity_id:id}];await draw('water');
  const row=[...root().querySelectorAll('.row')].find(r=>/Filter life/.test(r.textContent)),value=row.querySelector('.row-val');
  out.filter.push({own:style(value),icon:value.querySelector('span ha-icon').getAttribute('icon'),color:style(value.querySelector('span'))});
 }
 out.dock=[...root().querySelectorAll('.dock-val')].map(v=>({own:style(v),text:v.textContent.trim(),icon:!!v.querySelector('span[style] ha-icon')}));
 out.banner=root().querySelector('.alert-banner.alert-warn').textContent.trim();
 out.css=[...root().querySelectorAll('style')].map(s=>s.textContent).join('\n');
 card._modelDbOpen=true;await draw('settings');
 out.chips=[...root().querySelectorAll('span[style*="padding:2px 7px"][style*="background:rgba"]')].map(style);
 return out;
"""

CSS = "[...root().querySelectorAll('style')].map(s=>s.textContent).join('\\n')"


def rule(css, selector):
    return re.findall(r"(?m)^\s*" + re.escape(selector) + r" \{([^}]*)\}", css)[-1]


class ContrastTests(unittest.TestCase):
    def assert_readable(self, label, tint=None):
        for theme in THEMES:
            self.assertGreaterEqual(ratio(theme, tint), 4.5, f"{label} {theme}")

    def test_warning_banner_station_filter_and_level_chips_use_the_theme_text(self):
        out = show(STATES)
        self.assertIn("History for", out["banner"])
        warn = rule(out["css"], ".alert-warn")
        self.assertIn("color: var(--bento-text)", warn)
        self.assert_readable("banner", re.search(r"background: (rgba\([^)]*\))", warn).group(1))

        self.assertEqual(len(out["dock"]), 4)
        for value in out["dock"]:
            self.assertEqual(value["own"], "", value)  # the colour is on the icon only
            self.assertTrue(value["icon"] and value["text"], value)

        self.assertEqual([v["icon"] for v in out["filter"]],
                         ["mdi:alarm-light-outline", "mdi:alert-outline", "mdi:check-circle-outline"])
        for value in out["filter"]:
            self.assertEqual(value["own"], "", value)
            self.assertTrue(value["color"].startswith("color:"), value)
        self.assert_readable("station and filter text")

        levels = [chip for chip in out["chips"] if "color:var(--bento-text)" in chip]
        self.assertGreaterEqual(len({chip.split("background:")[1] for chip in levels}), 4)
        for chip in levels:
            self.assert_readable("level chip", re.search(r"background:(rgba\([^)]*\))", chip).group(1))
        for chip in out["chips"]:
            self.assertNotRegex(chip, r"(?<![-\w])color:#")

    def test_failed_action_is_marked_by_a_border_and_readable_text(self):
        out = show(r"""
 await draw('water');
 root().querySelector('[data-vwm-act="dirty-emptied"]').click();await pause(80);await draw('water');
 const status=root().querySelector('.vwm-action-status.error');
 return {text:status&&status.textContent.trim(),css:%s};
""" % CSS, tank=tank(), fail="unknown_error")
        self.assertTrue(out["text"])
        error = rule(out["css"], ".card .vwm-action-status.error")
        self.assertIn("color:var(--bento-text)", error)
        self.assertIn("border-left:3px solid var(--error-color", error)
        self.assert_readable("action error")


class LayoutAndTextTests(unittest.TestCase):
    def test_polish_repair_names_the_dock_like_english_does(self):
        def text(lang):
            path = ROOT / f"custom_components/ha_vacuum_water_monitor/translations/{lang}.json"
            return json.loads(path.read_text(encoding="utf-8"))["issues"]["awaiting_refill"]["fix_flow"]["step"]["confirm"]["description"]

        self.assertIn("After a refill at the dock", text("en"))
        self.assertIn("Po dolaniu w stacji potwierdź", text("pl"))

    def test_percentage_stays_on_one_line(self):
        out = show(r"""
 await draw('water');
 return {first:root().querySelector('.vwm-confidence span').textContent,css:%s};
""" % CSS, variant="compact")
        self.assertRegex(out["first"], r"^\d+%$")
        self.assertIn(".vwm-confidence span:first-child{white-space:nowrap;flex:0 0 auto}", out["css"])

    def test_italian_title_is_shorter_only_on_the_tile(self):
        body = "await draw('water');return root().querySelector('%s').textContent;"
        self.assertEqual(show(body % ".vwm-tile-copy strong", lang="it", variant="tile"), "Acqua robot")
        self.assertIn("Acqua del robot", show(body % ".card", lang="it", variant="compact"))

    def test_editor_checkbox_row_and_variant_names(self):
        out = show(r"""
 const read=language=>{const editor=w.document.createElement('ha-vacuum-water-monitor-editor');editor.setConfig({variant:'tile'});
  editor.hass={language,locale:{language},states:{}};w.document.body.append(editor);
  const r=editor.shadowRoot,boxes=[...r.querySelectorAll('input[type=checkbox]')];
  return {options:[...r.querySelectorAll('#cf_variant option')].slice(1).map(o=>[o.value,o.textContent]),
   css:r.querySelector('style').textContent,boxes:boxes.length>0&&boxes.every(i=>i.parentElement.tagName==='LABEL')};};
 return {pl:read('pl'),en:read('en'),it:read('it')};
""")
        for lang, names in (("pl", ["Kafelek", "Kompaktowa", "Pełna"]), ("en", ["Tile", "Compact", "Full"]),
                            ("it", ["Riquadro", "Compatta", "Completa"])):
            self.assertEqual(out[lang]["options"], [list(pair) for pair in zip(["tile", "compact", "full"], names)])
            self.assertTrue(out[lang]["boxes"])
        self.assertIn("label:has(input[type=checkbox]){display:flex;align-items:center;gap:8px;min-height:50px}", out["en"]["css"])
        self.assertIn("input[type=checkbox]{min-height:0;width:20px;height:20px;padding:0;", out["en"]["css"])


if __name__ == "__main__":
    unittest.main()
