"""5.18.0: notify.mobile_app_* names are phone names; only administrators see them."""
from __future__ import annotations

import json

from homeassistant.auth.const import GROUP_ID_USER
from pytest_homeassistant_custom_component.common import async_mock_service

from .test_ha_runtime import DOMAIN, VACUUM, _setup

PHONES = ["mobile_app_annas_phone", "mobile_app_kitchen_tablet"]
HOUSEHOLD = {"schema": 1, "features": {"settings": {"execute": {"mode": "household"}}}}


async def _call(client, payload):
    await client.send_json_auto_id(payload)
    return await client.receive_json()


async def _member(hass, hass_ws_client, hass_admin_user):
    storage = await _setup(hass)
    calls = [async_mock_service(hass, "notify", phone) for phone in PHONES]
    admin = await hass_ws_client(hass)
    assert (await _call(admin, {"type": f"{DOMAIN}/set_feature_access", "policy": HOUSEHOLD}))["success"]
    saved = await _call(admin, {"type": f"{DOMAIN}/set_notification_settings",
                                "notifications": {"notify_services": PHONES}})
    assert saved["result"]["notifications"]["notify_services"] == PHONES
    sent = await _call(admin, {"type": f"{DOMAIN}/send_test_notification"})
    assert f"notify.{PHONES[0]}" in sent["result"]["delivered"]
    hass_admin_user.groups = [await hass.auth.async_get_group(GROUP_ID_USER)]
    return storage, calls, await hass_ws_client(hass)


async def test_no_response_shows_a_phone_name_to_the_household(hass, hass_ws_client, hass_admin_user):
    storage, calls, client = await _member(hass, hass_ws_client, hass_admin_user)
    for payload in ({"type": f"{DOMAIN}/get_state"}, {"type": f"{DOMAIN}/health"},
                    {"type": f"{DOMAIN}/list_vacuums"}, {"type": f"{DOMAIN}/get_feature_access"},
                    {"type": f"{DOMAIN}/set_settings", "patch": {"sharing_intro_choice": "not_now"}},
                    {"type": f"{DOMAIN}/set_device_options", "vacuum_entity": VACUUM, "options": {}},
                    {"type": f"{DOMAIN}/set_notification_settings", "notifications": {"events": {"warning": False}}},
                    {"type": f"{DOMAIN}/send_test_notification"}):
        response = await _call(client, payload)
        assert "mobile_app_" not in json.dumps(response), payload["type"]
        if payload["type"].endswith("send_test_notification"):
            assert response["result"] == {"delivered": ["persistent_notification"], "phones_delivered": 2}
    state = (await _call(client, {"type": f"{DOMAIN}/get_state"}))["result"]
    assert state["settings"]["notifications"]["phone_count"] == 2
    for item in hass.states.async_all():
        assert "mobile_app_" not in json.dumps(dict(item.attributes), default=str)


async def test_the_household_saves_events_without_losing_or_changing_phones(hass, hass_ws_client, hass_admin_user):
    storage, _calls, client = await _member(hass, hass_ws_client, hass_admin_user)
    saved = await _call(client, {"type": f"{DOMAIN}/set_notification_settings", "notifications": {
        "events": {"unknown": True}, "phone_count": 2, "notify_services": ["mobile_app_other"]}})
    assert saved["success"]
    stored = (await storage.async_get_settings())["notifications"]
    assert stored["notify_services"] == PHONES and stored["events"]["unknown"] is True
    # The general settings command is no way around it.
    refused = await _call(client, {"type": f"{DOMAIN}/set_settings", "patch": {"notifications": {}}})
    assert refused["error"]["code"] == "invalid_payload"
    assert (await storage.async_get_settings())["notifications"] == stored


async def test_the_diagnostics_file_has_no_phone_names(hass, hass_ws_client, hass_admin_user):
    from custom_components.ha_vacuum_water_monitor.diagnostics import async_get_config_entry_diagnostics

    await _member(hass, hass_ws_client, hass_admin_user)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert "mobile_app_" not in json.dumps(await async_get_config_entry_diagnostics(hass, entry), default=str)
