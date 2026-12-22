"""5.16.0: a household member (non-admin) cannot write settings or measurements by default;
without the water permission they cannot press any water action either. Reads stay read-only."""
from homeassistant.auth.const import GROUP_ID_USER
from .test_ha_runtime import DOMAIN, VACUUM, _setup

SETTINGS_WRITES = [
    {"type": f"{DOMAIN}/set_settings", "patch": {"intro_dismissed": {VACUUM: True}}},
    {"type": f"{DOMAIN}/set_settings", "partial": True, "import_missing": True,
     "patch": {"configured_devices": [{"vacuum_entity": VACUUM, "water_used_input": "input_number.x"}]}},
    {"type": f"{DOMAIN}/refresh_bindings"},
    {"type": f"{DOMAIN}/remove_user_device", "vacuum_entity": VACUUM},
    {"type": f"{DOMAIN}/reprofile", "vacuum_entity": VACUUM},
    {"type": f"{DOMAIN}/dismiss_intro", "tag": "intro"},
    {"type": f"{DOMAIN}/set_refill_settings", "vacuum_entity": VACUUM, "auto_refill": True},
    {"type": f"{DOMAIN}/confirm_full_refill_practice", "vacuum_entity": VACUUM},
    {"type": f"{DOMAIN}/set_notification_settings", "notifications": {"events": {"warning": False}}},
    {"type": f"{DOMAIN}/send_test_notification"},
    {"type": f"{DOMAIN}/set_device_options", "vacuum_entity": VACUUM, "options": {}},
    {"type": f"{DOMAIN}/set_robot_link", "vacuum_entity": VACUUM, "target": "distinct"},
    {"type": f"{DOMAIN}/set_measurement_plan", "vacuum_entity": VACUUM, "plan": {}},
    {"type": f"{DOMAIN}/save_measurement", "vacuum_entity": VACUUM, "session_index": 0, "session_ts": 1, "measurement": {}},
    {"type": f"{DOMAIN}/set_feature_access", "policy": {"schema": 1, "features": {}}},
]
WATER_WRITES = [
    {"type": f"{DOMAIN}/reset_tank", "vacuum_entity": VACUUM},
    {"type": f"{DOMAIN}/mark_empty", "vacuum_entity": VACUUM},
    {"type": f"{DOMAIN}/not_a_refill", "vacuum_entity": VACUUM},
    {"type": f"{DOMAIN}/mark_dirty_emptied", "vacuum_entity": VACUUM},
    {"type": f"{DOMAIN}/undo_action", "vacuum_entity": VACUUM, "token": "x"},
]
READS = [
    {"type": f"{DOMAIN}/get_state"}, {"type": f"{DOMAIN}/list_vacuums"},
    {"type": f"{DOMAIN}/health"}, {"type": f"{DOMAIN}/profile_catalog"},
    {"type": f"{DOMAIN}/profile_catalog", "keys": ["roborock_s8_maxv_ultra"]},
]


async def _call(client, payload):
    await client.send_json_auto_id(payload)
    return await client.receive_json()


async def test_household_cannot_write_settings_and_reads_change_nothing(hass, hass_ws_client, hass_admin_user):
    storage = await _setup(hass)
    admin = await hass_ws_client(hass)
    # Water actions only for administrators: the household member has no permission at all.
    assert (await _call(admin, {"type": f"{DOMAIN}/set_feature_access", "policy": {
        "schema": 1, "features": {"water": {"execute": {"mode": "admin"}}}}}))["success"]
    hass_admin_user.groups = [await hass.auth.async_get_group(GROUP_ID_USER)]
    assert not hass_admin_user.is_admin
    client = await hass_ws_client(hass)
    before = await storage.async_get_state()
    access = (await _call(client, {"type": f"{DOMAIN}/get_feature_access"}))["result"]
    assert access["capabilities"]["settings"]["execute"] is False
    assert access["capabilities"]["measurements"]["execute"] is False
    assert access["capabilities"]["water"]["execute"] is False
    assert access["capabilities"]["settings"]["read"] is True
    for payload in SETTINGS_WRITES + WATER_WRITES:
        response = await _call(client, payload)
        assert not response["success"], payload["type"]
        assert response["error"]["code"] == "unauthorized", (payload["type"], response["error"])
    for payload in READS:
        response = await _call(client, payload)
        assert response["success"], (payload, response)
    assert await storage.async_get_state() == before


async def test_household_default_keeps_water_actions_but_no_settings(hass, hass_ws_client, hass_admin_user):
    storage = await _setup(hass)
    hass_admin_user.groups = [await hass.auth.async_get_group(GROUP_ID_USER)]
    client = await hass_ws_client(hass)
    access = (await _call(client, {"type": f"{DOMAIN}/get_feature_access"}))["result"]
    assert access["capabilities"]["water"]["execute"] is True
    assert access["capabilities"]["settings"]["execute"] is False
    before = (await storage.async_get_state())["settings"]
    for payload in SETTINGS_WRITES:
        response = await _call(client, payload)
        assert not response["success"] and response["error"]["code"] == "unauthorized", payload["type"]
    assert (await storage.async_get_state())["settings"] == before
    assert (await _call(client, {"type": f"{DOMAIN}/reset_tank", "vacuum_entity": VACUUM}))["success"]


async def test_explicit_household_grant_from_515_survives_the_update(hass, hass_ws_client, hass_admin_user, hass_storage):
    """A 5.15 install whose administrator explicitly let household members change settings
    and measurements keeps that grant: only the unconfigured default became admin-only."""
    member = await hass.auth.async_create_user("Member", group_ids=[GROUP_ID_USER])
    hass_storage[DOMAIN] = {"version": 1, "minor_version": 1, "key": DOMAIN, "data": {"settings": {"feature_access": {
        "schema": 1, "features": {
            "settings": {"execute": {"mode": "household"}},
            "measurements": {"execute": {"mode": "selected_users", "user_ids": [member.id]}},
        }}}}}
    storage = await _setup(hass)
    hass_admin_user.groups = [await hass.auth.async_get_group(GROUP_ID_USER)]
    assert not hass_admin_user.is_admin
    client = await hass_ws_client(hass)
    access = (await _call(client, {"type": f"{DOMAIN}/get_feature_access"}))["result"]
    assert access["capabilities"]["settings"]["execute"] is True
    assert access["capabilities"]["measurements"]["execute"] is False
    response = await _call(client, {"type": f"{DOMAIN}/set_settings", "partial": True,
                                    "patch": {"intro_dismissed": {VACUUM: True}}})
    assert response["success"], response
    assert (await storage.async_get_settings())["intro_dismissed"] == {VACUUM: True}
    policy = await storage.async_get_access_policy()
    assert policy["features"]["settings"]["execute"] == {"mode": "household"}
    assert policy["features"]["measurements"]["execute"]["user_ids"] == [member.id]
    refresh = await hass.auth.async_create_refresh_token(member, client_id="https://member.invalid/")
    selected = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    access = (await _call(selected, {"type": f"{DOMAIN}/get_feature_access"}))["result"]
    assert access["capabilities"]["measurements"]["execute"] is True
    assert access["capabilities"]["settings"]["execute"] is True


async def test_admin_always_full_confirms_the_dock_refill(hass, hass_ws_client):
    """Audit J3-1: "I always refill to full" from the water card confirms the current dock refill."""
    storage = await _setup(hass)
    await storage.async_set_tank_state(VACUUM, {"used_ml": 50, "initialized": True, "last_reset_ts": 1,
        "last_reset_source": "dock_cleared", "refill_full_unconfirmed": True, "cycle_full_confirmed": False})
    admin = await hass_ws_client(hass)
    result = (await _call(admin, {"type": f"{DOMAIN}/confirm_full_refill_practice", "vacuum_entity": VACUUM}))["result"]
    assert result["refill_confirmed"] is True
    state = await storage.async_get_state()
    assert state["settings"]["refill_settings"][VACUUM]["full_refill_practice_confirmed"] is True
    assert state["tank_states"][VACUUM]["cycle_full_confirmed"] is True
    assert state["tank_states"][VACUUM]["used_ml"] == 50
