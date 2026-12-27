"""5.18.0: actions and commands exist without a loaded entry; a failed setup leaves nothing behind."""
from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.auth.const import GROUP_ID_READ_ONLY
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.helpers import translation
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from .test_ha_runtime import DOMAIN, VACUUM, _setup

ACTIONS = ("mark_refilled", "mark_dirty_tank_emptied")
MODULE = "custom_components.ha_vacuum_water_monitor"


async def _call(client, payload):
    await client.send_json_auto_id(payload)
    return await client.receive_json()


@pytest.mark.parametrize("action", ACTIONS)
async def test_without_an_entry_the_action_says_not_loaded(hass, action):
    assert await async_setup_component(hass, DOMAIN, {})
    hass.states.async_set(VACUUM, "docked")
    with pytest.raises(ServiceValidationError) as error:
        await hass.services.async_call(DOMAIN, action, {"entity_id": VACUUM}, blocking=True)
    assert (error.value.translation_domain, error.value.translation_key) == (DOMAIN, "not_loaded")
    for language, word in (("en", "not loaded"), ("pl", "nie jest załadowany"), ("it", "non è caricato")):
        texts = await translation.async_get_translations(hass, language, "exceptions", {DOMAIN})
        assert word in texts[f"component.{DOMAIN}.exceptions.not_loaded.message"]
    # Translation setup can schedule Home Assistant Store writes; flush them.
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=60))
    await hass.async_block_till_done()


async def test_permissions_come_before_not_loaded(hass, hass_ws_client, hass_admin_user):
    assert await async_setup_component(hass, DOMAIN, {})
    hass.states.async_set(VACUUM, "docked")
    client = await hass_ws_client(hass)
    for payload in ({"type": f"{DOMAIN}/get_state"}, {"type": f"{DOMAIN}/health"}, {"type": f"{DOMAIN}/subscribe"},
                    {"type": f"{DOMAIN}/get_feature_access"},
                    {"type": f"{DOMAIN}/reset_tank", "vacuum_entity": VACUUM},
                    {"type": f"{DOMAIN}/set_settings", "patch": {}}):
        error = (await _call(client, payload))["error"]
        assert error["code"] == "not_loaded" and error["translation_key"] == "not_loaded", payload
        assert error["translation_domain"] == DOMAIN
    hass_admin_user.groups = [await hass.auth.async_get_group(GROUP_ID_READ_ONLY)]
    client = await hass_ws_client(hass)
    for payload in ({"type": f"{DOMAIN}/reset_tank", "vacuum_entity": VACUUM},
                    {"type": f"{DOMAIN}/set_settings", "patch": {}},
                    {"type": f"{DOMAIN}/set_feature_access", "policy": {"schema": 1, "features": {}}}):
        assert (await _call(client, payload))["error"]["code"] == "unauthorized", payload
    assert (await _call(client, {"type": f"{DOMAIN}/get_state"}))["error"]["code"] == "not_loaded"
    with pytest.raises(Unauthorized):
        await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VACUUM}, blocking=True,
                                       context=Context(user_id=hass_admin_user.id))


async def test_after_an_unload_commands_answer_not_loaded_and_come_back(hass, hass_ws_client):
    await _setup(hass)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    client = await hass_ws_client(hass)
    assert (await _call(client, {"type": f"{DOMAIN}/get_state"}))["success"]
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert (await _call(client, {"type": f"{DOMAIN}/get_state"}))["error"]["code"] == "not_loaded"
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert (await _call(client, {"type": f"{DOMAIN}/get_state"}))["success"]


def _listeners(hass):
    """Bus listeners and this integration's dispatcher targets, by number."""
    dispatcher = hass.data.get("dispatcher") or {}
    return (dict(hass.bus.async_listeners()),
            sum(len(targets) for signal, targets in dispatcher.items() if DOMAIN in str(signal)))


@pytest.mark.parametrize("failing", [
    f"{MODULE}._async_register_frontend",
    f"{MODULE}._async_notify_first_setup",
    f"{MODULE}._async_start_tick",
    f"{MODULE}.notifications.async_setup_notifications",
    "homeassistant.config_entries.ConfigEntry.add_update_listener",
])
async def test_a_failed_setup_leaves_nothing_and_a_retry_works(hass, failing):
    from homeassistant.components import frontend

    await _setup(hass)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    before = _listeners(hass)
    with patch(failing, side_effect=RuntimeError("synthetic")):
        assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert _listeners(hass) == before
    bucket = hass.data[DOMAIN]
    assert not {"storage", "ticker", "tick_unsub", "notifier", "_registry_listener",
                "_standalone_panel_registered"} & set(bucket)
    assert "vacuum-water-monitor" not in hass.data[frontend.DATA_PANELS]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VACUUM}, blocking=True)


