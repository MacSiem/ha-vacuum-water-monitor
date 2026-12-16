"""5.16.0 (audit J4 R2): bound refill entities follow a rename; a missing one is reported."""
from __future__ import annotations

from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .test_ha_runtime import DOMAIN, VACUUM, _settle, _setup


async def _health(client):
    await client.send_json_auto_id({"type": f"{DOMAIN}/health"})
    robots = (await client.receive_json())["result"]["robots"]
    return next(r for r in robots if r["vacuum_entity"] == VACUUM)


async def test_renamed_lid_and_overridden_signal_follow_the_new_entity_id(hass, hass_ws_client) -> None:
    storage = await _setup(hass)
    zha = MockConfigEntry(domain="zha", title="zha")
    zha.add_to_hass(hass)
    registry = er.async_get(hass)
    registry.async_get_or_create("binary_sensor", "zha", "aqara-1", suggested_object_id="lid", config_entry=zha)
    hass.states.async_set("binary_sensor.lid", "off", {"device_class": "door"})
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/set_refill_settings", "vacuum_entity": VACUUM,
                                    "auto_refill": None, "button_entity": None, "lid_entity": "binary_sensor.lid"})
    assert (await client.receive_json())["success"]
    await storage.async_set_settings({"signal_overrides": {VACUUM: {"mop_attached_sensor": "binary_sensor.lid"}}},
                                     partial=True)
    registry.async_update_entity("binary_sensor.lid", new_entity_id="binary_sensor.kitchen_dock_lid")
    hass.states.async_remove("binary_sensor.lid")
    hass.states.async_set("binary_sensor.kitchen_dock_lid", "off", {"device_class": "door"})
    await _settle(hass)
    settings = await storage.async_get_settings()
    assert settings["refill_settings"][VACUUM]["lid_entity"] == "binary_sensor.kitchen_dock_lid"
    assert settings["signal_overrides"][VACUUM]["mop_attached_sensor"] == "binary_sensor.kitchen_dock_lid"
    assert "refill_entity_missing" not in [c["id"] for c in (await _health(client))["checks"]]


async def test_a_missing_bound_refill_entity_is_reported(hass, hass_ws_client) -> None:
    await _setup(hass)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/set_refill_settings", "vacuum_entity": VACUUM,
                                    "auto_refill": None, "button_entity": "input_button.gone",
                                    "lid_entity": None})
    assert (await client.receive_json())["success"]
    await _settle(hass)
    check = next(c for c in (await _health(client))["checks"] if c["id"] == "refill_entity_missing")
    assert check["params"] == {"kind": "button", "entity": "input_button.gone"}
    await _settle(hass, 60)
    issues = [i for (domain, key), i in ir.async_get(hass).issues.items()
              if domain == DOMAIN and key.startswith("refill_entity_missing")]
    assert issues and issues[0].translation_placeholders["entity"] == "input_button.gone"
