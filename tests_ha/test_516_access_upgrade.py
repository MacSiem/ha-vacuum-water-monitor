"""5.16.0 made changing settings and measurements admin-only by default.
An upgraded install keeps the access it had; only a fresh install starts admin-only."""
from copy import deepcopy

from homeassistant.auth.const import GROUP_ID_USER

from .test_ha_runtime import DOMAIN, VACUUM, _setup

WRITE = {"type": f"{DOMAIN}/set_settings", "partial": True, "patch": {"intro_dismissed": {VACUUM: True}}}


def _legacy_store(features):
    return {"version": 1, "minor_version": 1, "key": DOMAIN,
            "data": {"settings": {"feature_access": {"schema": 1, "features": features}}, "tank_states": {}}}


async def _call(client, payload):
    await client.send_json_auto_id(payload)
    return await client.receive_json()


async def _member(hass, hass_ws_client, hass_admin_user):
    hass_admin_user.groups = [await hass.auth.async_get_group(GROUP_ID_USER)]
    assert not hass_admin_user.is_admin
    return await hass_ws_client(hass)


async def _restart(hass):
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return hass.data[DOMAIN]["storage"]


async def test_515_inherit_rules_keep_household_writes(hass, hass_ws_client, hass_admin_user, hass_storage):
    """(a) A 5.15 policy saved with "Default" still lets household members change settings and measurements."""
    hass_storage[DOMAIN] = _legacy_store({
        "water": {"execute": {"mode": "admin"}},
        "settings": {"visible": {"mode": "inherit"}, "execute": {"mode": "inherit"}},
        "measurements": {"execute": {"mode": "inherit", "entity_ids": []}},
    })
    storage = await _setup(hass)
    client = await _member(hass, hass_ws_client, hass_admin_user)
    caps = (await _call(client, {"type": f"{DOMAIN}/get_feature_access"}))["result"]["capabilities"]
    assert caps["settings"]["execute"] is True
    assert caps["water"]["execute"] is False  # other rules unchanged
    assert (await _call(client, WRITE))["success"]
    stored = hass_storage[DOMAIN]
    assert stored["minor_version"] == 2
    features = stored["data"]["settings"]["feature_access"]["features"]
    assert features["settings"] == {"visible": {"mode": "household"}, "execute": {"mode": "household"}}
    assert features["measurements"]["execute"] == {"mode": "household", "entity_ids": []}
    assert features["water"] == {"execute": {"mode": "admin"}}
    assert (await storage.async_get_access_policy())["features"]["settings"]["execute"] == {"mode": "household"}


async def test_515_without_rules_keeps_household_and_automation_access(hass, hass_ws_client, hass_admin_user, hass_storage):
    """An upgraded install that never configured access behaves as before, automations included."""
    from custom_components.ha_vacuum_water_monitor.feature_access import check_access
    hass_storage[DOMAIN] = {"version": 1, "minor_version": 1, "key": DOMAIN, "data": {"settings": {}, "tank_states": {}}}
    await _setup(hass)
    client = await _member(hass, hass_ws_client, hass_admin_user)
    caps = (await _call(client, {"type": f"{DOMAIN}/get_feature_access"}))["result"]["capabilities"]
    assert caps["settings"]["execute"] is True and caps["measurements"]["execute"] is True
    assert (await _call(client, WRITE))["success"]
    assert await check_access(hass, None, "settings", "execute")
    assert await check_access(hass, None, "water", "execute")
    assert "access_policy_unconfigured" not in (await _call(client, {"type": f"{DOMAIN}/get_state"}))["result"]


async def test_migration_runs_once_and_second_start_changes_nothing(hass, hass_ws_client, hass_admin_user, hass_storage):
    """(b) Idempotent: a restart after the upgrade leaves the stored rules as they are."""
    hass_storage[DOMAIN] = _legacy_store({"settings": {"execute": {"mode": "inherit"}}})
    await _setup(hass)
    first = deepcopy(hass_storage[DOMAIN])
    assert first["minor_version"] == 2
    await _restart(hass)
    assert hass_storage[DOMAIN]["data"]["settings"]["feature_access"] == first["data"]["settings"]["feature_access"]
    assert hass_storage[DOMAIN]["minor_version"] == 2
    client = await _member(hass, hass_ws_client, hass_admin_user)
    assert (await _call(client, WRITE))["success"]


async def test_admin_choosing_default_after_upgrade_means_admin_only(hass, hass_ws_client, hass_admin_user, hass_storage):
    """After the upgrade an explicit "Default" saved by an administrator follows the 5.16 default."""
    hass_storage[DOMAIN] = {"version": 1, "minor_version": 1, "key": DOMAIN, "data": {"settings": {}, "tank_states": {}}}
    await _setup(hass)
    admin = await hass_ws_client(hass)
    assert (await _call(admin, {"type": f"{DOMAIN}/set_feature_access", "policy": {
        "schema": 1, "features": {"settings": {"execute": {"mode": "inherit"}}}}}))["success"]
    await _restart(hass)
    client = await _member(hass, hass_ws_client, hass_admin_user)
    response = await _call(client, WRITE)
    assert not response["success"] and response["error"]["code"] == "unauthorized"


async def test_fresh_install_is_admin_only_and_stays_so(hass, hass_ws_client, hass_admin_user, hass_storage):
    """(c) A fresh 5.16.0 install: household members cannot change settings, also after a restart."""
    assert DOMAIN not in hass_storage
    await _setup(hass)
    client = await _member(hass, hass_ws_client, hass_admin_user)
    response = await _call(client, WRITE)
    assert not response["success"] and response["error"]["code"] == "unauthorized"
    await _restart(hass)
    client = await hass_ws_client(hass)
    response = await _call(client, WRITE)
    assert not response["success"] and response["error"]["code"] == "unauthorized"
    stored = hass_storage.get(DOMAIN)
    if stored is not None:
        assert stored["minor_version"] == 2
        assert "access_policy_unconfigured" not in stored["data"]
