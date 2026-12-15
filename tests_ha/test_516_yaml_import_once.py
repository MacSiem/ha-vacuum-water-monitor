"""5.16.0 C3: a card's YAML is imported once for a robot without saved settings; never overwrites."""
from homeassistant.helpers import entity_registry as er
from .test_ha_runtime import DOMAIN, VACUUM, _setup, _settle


def _card_payload(helper, total=4000):
    # Exactly what the card sends: its YAML robot with authored provenance.
    device = {"vacuum_entity": VACUUM, "water_total_ml": total, "water_used_input": helper}
    return {"type": f"{DOMAIN}/set_settings", "partial": True, "import_missing": True,
            "patch": {"configured_devices": [{**device, "config_provenance": {"authored_fields": list(device)}}]}}


async def _send(client, payload):
    await client.send_json_auto_id(payload)
    return await client.receive_json()


async def test_fresh_install_imports_yaml_hooks_once_and_second_card_changes_nothing(hass, hass_ws_client):
    storage = await _setup(hass)
    hass.states.async_set("input_number.card_a_used", "500", {"unit_of_measurement": "mL"})
    hass.states.async_set("input_number.card_b_used", "900", {"unit_of_measurement": "mL"})
    client = await hass_ws_client(hass)
    first = await _send(client, _card_payload("input_number.card_a_used"))
    assert first["success"], first
    saved = (await storage.async_get_state())["settings"]["configured_devices"]
    assert len(saved) == 1 and saved[0]["water_used_input"] == "input_number.card_a_used"
    assert saved[0]["config_provenance"]["yaml_imported"] is True
    await hass.data[DOMAIN]["ticker"].run(None)
    await _settle(hass)
    registry = er.async_get(hass)
    entity = next(e.entity_id for e in registry.entities.values() if e.platform == DOMAIN
                  and e.unique_id.endswith("_water_used_since_refill") and "robot" in e.unique_id)
    assert float(hass.states.get(entity).state) == 500  # the integration's own sensor sees the YAML hook

    # A second card with different YAML: no write, the first import stays.
    second = await _send(client, _card_payload("input_number.card_b_used", total=6000))
    assert second["success"] and second["result"].get("imported") is False
    after = (await storage.async_get_state())["settings"]["configured_devices"]
    assert after == saved
    # Re-opening the first card after the user cleared the hook in Settings does not re-import.
    assert (await _send(client, {"type": f"{DOMAIN}/set_settings", "partial": True, "patch": {"configured_devices": [
        {"vacuum_entity": VACUUM, "water_used_input": None}]}}))["success"]
    again = await _send(client, _card_payload("input_number.card_a_used"))
    assert again["success"] and again["result"].get("imported") is False
    assert (await storage.async_get_state())["settings"]["configured_devices"][0].get("water_used_input") is None


async def test_yaml_import_never_overwrites_settings_saved_in_the_integration(hass, hass_ws_client):
    storage = await _setup(hass)
    await storage.async_set_settings({"configured_devices": [{"vacuum_entity": VACUUM, "water_total_ml": 3000}]})
    client = await hass_ws_client(hass)
    result = await _send(client, _card_payload("input_number.card_a_used"))
    assert result["success"] and result["result"].get("imported") is False
    saved = (await storage.async_get_state())["settings"]["configured_devices"]
    assert saved == [{"vacuum_entity": VACUUM, "water_total_ml": 3000}]
    # An import may carry only robot entries.
    bad = await _send(client, {"type": f"{DOMAIN}/set_settings", "partial": True, "import_missing": True,
                               "patch": {"configured_devices": [], "robot_links": {}}})
    assert not bad["success"]
