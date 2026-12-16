"""5.16.0 audit J2/J4 T1-T3: Repairs speak like the card (words, not codes; Tapo is linked)."""
from __future__ import annotations

import json
from pathlib import Path

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .test_ha_runtime import DOMAIN, VACUUM, _settle, _setup

TRANSLATIONS = Path(__file__).parents[1] / "custom_components" / DOMAIN / "translations"


async def test_accounting_paused_repair_names_the_reasons_in_words(hass) -> None:
    from custom_components.ha_vacuum_water_monitor.repairs import ConfirmFullFlow
    storage = await _setup(hass)
    await storage.async_set_tank_state(VACUUM, {"initialized": True, "used_ml": 240, "accounting_incomplete": True,
        "last_accounting_interruption": {"ts": 1791800000000,
                                         "reasons": ["area_reset", "area_anomaly", "gap_not_bridged", "new_code"]}})
    for language, expected in (
        ("en", "the cleaned-area counter jumped or restarted during cleaning; the robot's signals were unavailable "
               "for too long during cleaning; part of the water use could not be counted"),
        ("pl", "licznik sprzątanej powierzchni skoczył lub zaczął od zera podczas sprzątania; sygnały robota były "
               "zbyt długo niedostępne podczas sprzątania; części zużycia wody nie dało się policzyć"),
    ):
        hass.config.language = language
        flow = ConfirmFullFlow({"vacuum_entity": VACUUM, "check": "accounting_paused"})
        flow.hass = hass
        form = await flow.async_step_confirm()
        assert form["description_placeholders"]["reason"] == expected
    for language, label in (("en", "Why: {reason}."), ("pl", "Przyczyna: {reason}.")):
        text = json.loads((TRANSLATIONS / f"{language}.json").read_text())["issues"]["accounting_paused"]
        description = text["fix_flow"]["step"]["confirm"]["description"]
        assert label in description and "code" not in description and "kody" not in description


def test_polish_repairs_name_the_signal_section_like_the_card() -> None:
    pl = json.loads((TRANSLATIONS / "pl.json").read_text())["issues"]
    assert "Przypisanie sygnałów" in pl["mop_signal_unbound"]["description"]
    assert "Mapowanie" not in json.dumps(pl, ensure_ascii=False)


async def test_a_tapo_matter_pair_is_offered_as_link_not_hide(hass) -> None:
    native = MockConfigEntry(domain="tapo_rv30", title="Tapo")
    native.add_to_hass(hass)
    devices, entities = dr.async_get(hass), er.async_get(hass)
    robot = devices.async_get_or_create(config_entry_id=native.entry_id,
        identifiers={("tapo_rv30", "r1-robot")}, manufacturer="Tapo", model="RV50 Pro Omni")
    entities.async_get_or_create("vacuum", "tapo_rv30", native.entry_id + "_vacuum", device_id=robot.id,
        config_entry=native, suggested_object_id="r1_native")
    bridge_entry = MockConfigEntry(domain="matter", title="Matter")
    bridge_entry.add_to_hass(hass)
    bridge = devices.async_get_or_create(config_entry_id=bridge_entry.entry_id,
        identifiers={("matter", "r1-a")}, manufacturer="Tapo", model="Robot")
    entities.async_get_or_create("vacuum", "matter", "r1-vac-a", device_id=bridge.id,
        config_entry=bridge_entry, suggested_object_id="r1_a")
    hass.states.async_set("vacuum.r1_a", "docked")
    hass.states.async_set("vacuum.r1_native", "docked", {"status_code": 1, "mop_attached": True})
    entry = MockConfigEntry(domain=DOMAIN, title="VWM", data={}, options={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await _settle(hass)
    await _settle(hass, 60)
    issues = [i for (domain, key), i in ir.async_get(hass).issues.items()
              if domain == DOMAIN and key.startswith("possible_duplicate")]
    assert [i.translation_key for i in issues] == ["possible_duplicate_tapo"]
    assert issues[0].is_fixable and issues[0].data["check"] == "possible_duplicate"
    for language, link, hide in (("en", "Same robot: link", "hide the copy"),
                                 ("pl", "Ten sam robot: połącz", "ukryj kopię")):
        text = json.loads((TRANSLATIONS / f"{language}.json").read_text())["issues"]["possible_duplicate_tapo"]
        flow = text["fix_flow"]["step"]["init"]
        assert flow["menu_options"]["hide"] == link and hide not in json.dumps(text, ensure_ascii=False)
        assert "Tapo" in flow["description"] and "Matter" in flow["description"]
