"""5.16.0: Undo for the card's water actions and the Tapo-over-Matter time estimate (#10, #26)."""
from datetime import timedelta

from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

DOMAIN = "ha_vacuum_water_monitor"
VACUUM = "vacuum.rv50"


async def settle(hass):
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=3))
    await hass.async_block_till_done()


def _matter_rv50(hass, *, suffix="rv50"):
    upstream = MockConfigEntry(domain="matter", title="Synthetic Matter RV50")
    upstream.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=upstream.entry_id,
        identifiers={("matter", f"node-{suffix}")}, manufacturer="Tapo", model="RV50 Pro Omni", model_id="1797")
    registry = er.async_get(hass)
    registry.async_get_or_create("vacuum", "matter", f"{suffix}-vac", device_id=device.id,
        config_entry=upstream, suggested_object_id=suffix)
    registry.async_get_or_create("sensor", "matter", f"{suffix}-status", device_id=device.id,
        config_entry=upstream, suggested_object_id=f"{suffix}_status", translation_key="operational_state")
    registry.async_get_or_create("select", "matter", f"{suffix}-mode", device_id=device.id,
        config_entry=upstream, suggested_object_id=f"{suffix}_mode", translation_key="clean_mode")
    hass.states.async_set(f"vacuum.{suffix}", "docked")
    hass.states.async_set(f"sensor.{suffix}_status", "docked")
    hass.states.async_set(f"select.{suffix}_mode", "Vacuum and Mop")


async def _setup(hass):
    entry = MockConfigEntry(domain=DOMAIN, title="VWM", data={}, options={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await settle(hass)
    return hass.data[DOMAIN]["storage"]


async def _ws(client, payload):
    await client.send_json_auto_id(payload)
    return await client.receive_json()


async def _clean(hass, freezer, minutes, *, suffix="rv50"):
    # Real ticks are debounced and never share a timestamp; frozen time must move.
    freezer.tick(timedelta(seconds=5))
    hass.states.async_set(f"vacuum.{suffix}", "cleaning")
    hass.states.async_set(f"sensor.{suffix}_status", "running")
    await settle(hass)
    for _ in range(minutes):
        freezer.tick(timedelta(minutes=1))
        hass.states.async_set(f"vacuum.{suffix}", "cleaning", {"tick": dt_util.utcnow().isoformat()})
        await settle(hass)
    freezer.tick(timedelta(seconds=5))
    hass.states.async_set(f"vacuum.{suffix}", "docked")
    hass.states.async_set(f"sensor.{suffix}_status", "docked")
    await settle(hass)


async def _health(client, vacuum=VACUUM):
    result = await _ws(client, {"type": f"{DOMAIN}/health"})
    return next(r for r in result["result"]["robots"] if r["vacuum_entity"] == vacuum)


async def test_matter_only_rv50_balance_is_known_after_refilled_and_cleaning(hass, hass_ws_client, freezer):
    """#10: Matter reports no area; the labelled time estimate keeps the balance known."""
    _matter_rv50(hass)
    storage = await _setup(hass)
    client = await hass_ws_client(hass)
    refilled = await _ws(client, {"type": f"{DOMAIN}/reset_tank", "vacuum_entity": VACUUM})
    assert refilled["success"], refilled
    await _clean(hass, freezer, 20)
    client = await hass_ws_client(hass)  # frozen-time jumps close the old socket
    tank = (await storage.async_get_state())["tank_states"][VACUUM]
    assert tank["time_prior_active"] is True
    assert not tank.get("accounting_incomplete"), tank.get("last_accounting_reason")
    # rotating pads class prior 7 ml/m2 x 1.2 m2/min over 20 active minutes
    assert 150 <= tank["used_ml"] <= 190, tank["used_ml"]
    report = await _health(client)
    assert report["remaining_percent"] is not None
    assert report["estimate_basis"] == "class_prior"
    assert report["uncertainty_percent"] == 75
    assert "missing_usage_rate" not in [c["id"] for c in report["checks"]]


async def test_tank_empty_calibrates_and_undo_removes_the_sample(hass, hass_ws_client, freezer):
    """The tank marked empty teaches the estimate; Undo takes that sample back out."""
    from custom_components.ha_vacuum_water_monitor.robots import async_mark_empty_with_owner, async_undo_action
    _matter_rv50(hass)
    storage = await _setup(hass)
    client = await hass_ws_client(hass)
    assert (await _ws(client, {"type": f"{DOMAIN}/reset_tank", "vacuum_entity": VACUUM}))["success"]
    # Long enough for a calibration cycle (at least 30 % of the 5 L tank predicted).
    # Frozen time beyond the access token's lifetime: the card's WS path for
    # these calls is covered by the shorter tests below.
    await _clean(hass, freezer, 200)
    before = dict((await storage.async_get_state())["tank_states"][VACUUM])
    assert before["used_ml"] > 1500
    issued = storage.undo_issued
    owner, after = await async_mark_empty_with_owner(hass, VACUUM)
    assert owner == VACUUM and storage.undo_issued == issued + 1
    offer = storage.undo_offer(VACUUM)
    assert offer and offer["kind"] == "empty" and offer["seconds"] == 30
    assert after["user_empty_active"] is True
    assert len(after.get("calibration_history") or []) == len(before.get("calibration_history") or []) + 1
    kind, _ = await async_undo_action(hass, VACUUM, offer["token"])
    assert kind == "empty"
    restored = (await storage.async_get_state())["tank_states"][VACUUM]
    assert not restored.get("user_empty_active")
    for key in ("calibration_history", "calibration_log_factors", "calibration_factor", "calibration_samples",
                "calibration_pending_log_factor", "used_ml"):
        assert restored.get(key) == before.get(key), key
    # One undo per action.
    try:
        await async_undo_action(hass, VACUUM, offer["token"])
    except ValueError as err:
        assert str(err) == "undo_unavailable"
    else:
        raise AssertionError("a second undo must be refused")


async def test_undo_refilled_restores_the_previous_balance(hass, hass_ws_client, freezer):
    _matter_rv50(hass)
    storage = await _setup(hass)
    client = await hass_ws_client(hass)
    assert (await _ws(client, {"type": f"{DOMAIN}/reset_tank", "vacuum_entity": VACUUM}))["success"]
    await _clean(hass, freezer, 10)
    client = await hass_ws_client(hass)  # frozen-time jumps close the old socket
    before = dict((await storage.async_get_state())["tank_states"][VACUUM])
    assert before["used_ml"] > 0
    freezer.tick(timedelta(minutes=15))  # outside the 10-minute double-press window
    client = await hass_ws_client(hass)
    refilled = await _ws(client, {"type": f"{DOMAIN}/reset_tank", "vacuum_entity": VACUUM})
    offer = refilled["result"]["undo"]
    assert offer and offer["kind"] == "refill"
    assert (await storage.async_get_state())["tank_states"][VACUUM]["used_ml"] == 0
    # A repeated press does not record a second refill and offers no new undo.
    repeated = await _ws(client, {"type": f"{DOMAIN}/reset_tank", "vacuum_entity": VACUUM})
    assert repeated["success"] and repeated["result"]["undo"] is None
    undone = await _ws(client, {"type": f"{DOMAIN}/undo_action", "vacuum_entity": VACUUM, "token": offer["token"]})
    assert undone["success"], undone
    restored = (await storage.async_get_state())["tank_states"][VACUUM]
    assert restored["used_ml"] == before["used_ml"]
    assert restored["last_reset_ts"] == before["last_reset_ts"]
    assert len(restored.get("refill_history") or []) == len(before.get("refill_history") or [])


async def test_undo_is_refused_after_use_and_after_the_window(hass, hass_ws_client, freezer):
    _matter_rv50(hass)
    storage = await _setup(hass)
    client = await hass_ws_client(hass)
    offer = (await _ws(client, {"type": f"{DOMAIN}/reset_tank", "vacuum_entity": VACUUM}))["result"]["undo"]
    # The robot starts mopping within the 30 s: undoing would lose that water.
    freezer.tick(timedelta(seconds=5))
    hass.states.async_set(VACUUM, "cleaning")
    hass.states.async_set("sensor.rv50_status", "running")
    await settle(hass)
    freezer.tick(timedelta(seconds=15))
    await hass.data[DOMAIN]["ticker"].run({VACUUM})  # the next poll while mopping
    tank = (await storage.async_get_state())["tank_states"][VACUUM]
    assert tank["used_ml"] > 0, {k: tank.get(k) for k in ("last_accounting_reason", "last_tick_ts", "last_reset_ts", "time_prior_active")}
    refused = await _ws(client, {"type": f"{DOMAIN}/undo_action", "vacuum_entity": VACUUM, "token": offer["token"]})
    assert not refused["success"] and refused["error"]["code"] == "undo_changed"
    assert (await storage.async_get_state())["tank_states"][VACUUM]["used_ml"] > 0
    # Expired: the server keeps the offer 30 s plus a short grace period.
    freezer.tick(timedelta(minutes=11))
    client = await hass_ws_client(hass)
    hass.states.async_set(VACUUM, "docked")
    hass.states.async_set("sensor.rv50_status", "docked")
    await settle(hass)
    offer = (await _ws(client, {"type": f"{DOMAIN}/reset_tank", "vacuum_entity": VACUUM}))["result"]["undo"]
    assert offer
    freezer.tick(timedelta(seconds=40))
    expired = await _ws(client, {"type": f"{DOMAIN}/undo_action", "vacuum_entity": VACUUM, "token": offer["token"]})
    assert not expired["success"] and expired["error"]["code"] == "undo_expired"


async def test_linked_matter_and_tapovac_adv_never_use_the_time_estimate(hass, hass_ws_client, freezer):
    """#10 Link: the native TapoVac owner keeps its own counters; no prior dose is imported."""
    native = MockConfigEntry(domain="tapo_rv30", title="Synthetic TapoVac")
    native.add_to_hass(hass)
    devices, registry = dr.async_get(hass), er.async_get(hass)
    robot = devices.async_get_or_create(config_entry_id=native.entry_id,
        identifiers={("tapo_rv30", "adv")}, manufacturer="Tapo", model="RV50 Pro Omni")
    registry.async_get_or_create("vacuum", "tapo_rv30", native.entry_id + "_vacuum", device_id=robot.id,
        config_entry=native, suggested_object_id="tapo")
    registry.async_get_or_create("select", "tapo_rv30", native.entry_id + "_area_unit", device_id=robot.id,
        config_entry=native, suggested_object_id="tapo_unit")
    hass.states.async_set("select.tapo_unit", "m²")
    _matter_rv50(hass)

    def update(minutes, code=1):
        hass.states.async_set("vacuum.tapo", "cleaning", {"status_code": code, "clean_area": minutes,
            "clean_time_min": minutes, "water_level": "low", "mop_attached": True})
    update(0, code=5)
    storage = await _setup(hass)
    client = await hass_ws_client(hass)
    assert (await _ws(client, {"type": f"{DOMAIN}/set_settings", "patch": {"robot_links": {VACUUM: "vacuum.tapo"}}}))["success"]
    await settle(hass)
    assert (await _ws(client, {"type": f"{DOMAIN}/reset_tank", "vacuum_entity": "vacuum.tapo"}))["success"]
    update(0, code=5)
    await settle(hass)
    for minute in range(0, 11):
        freezer.tick(timedelta(minutes=1))
        update(minute)
        await settle(hass)
    client = await hass_ws_client(hass)
    tank = (await storage.async_get_state())["tank_states"]["vacuum.tapo"]
    assert not tank.get("time_prior_active")
    report = await _health(client, "vacuum.tapo")
    # Recorded for the report: what the linked owner shows without your own rate.
    print("LINKED", {k: report.get(k) for k in ("remaining_percent", "estimate_basis", "uncertainty_percent")},
          [c["id"] for c in report["checks"]], tank.get("last_accounting_reason"), tank.get("used_ml"))


async def test_profile_catalog_serves_the_robots_models_and_the_whole_list(hass, hass_ws_client):
    """D: the card embeds no model list; the integration resolves and serves it."""
    _matter_rv50(hass)
    await _setup(hass)
    client = await hass_ws_client(hass)
    listed = await _ws(client, {"type": f"{DOMAIN}/list_vacuums"})
    key = next(v for v in listed["result"]["vacuums"] if v["entity_id"] == VACUUM)["profile_key"]
    assert key == "tapo_rv50_pro_omni"
    named = await _ws(client, {"type": f"{DOMAIN}/profile_catalog", "keys": [key, "tapo_rv50_pro", "nonsense"]})
    assert named["success"], named
    result = named["result"]
    assert result["complete"] is False
    assert set(result["profiles"]) == {"generic", key}
    assert result["aliases"] == {key: key, "tapo_rv50_pro": key}
    assert result["profiles"][key]["profile_descriptor"]["profile_key"] == key
    everything = await _ws(client, {"type": f"{DOMAIN}/profile_catalog"})
    assert everything["result"]["complete"] is True
    assert len(everything["result"]["profiles"]) > 100
    assert all("profile_descriptor" not in entry for entry in everything["result"]["profiles"].values())
    too_many = await _ws(client, {"type": f"{DOMAIN}/profile_catalog", "keys": ["x"] * 51})
    assert not too_many["success"]


async def test_linked_matter_and_tapovac_adv_work_out_of_the_box(hass, hass_ws_client, freezer):
    """#10 Link without your own rate: TapoVac area x the labelled rotating-pad prior, one wash dose."""
    native = MockConfigEntry(domain="tapo_rv30", title="Synthetic TapoVac")
    native.add_to_hass(hass)
    devices, registry = dr.async_get(hass), er.async_get(hass)
    robot = devices.async_get_or_create(config_entry_id=native.entry_id,
        identifiers={("tapo_rv30", "adv2")}, manufacturer="Tapo", model="RV50 Pro Omni")
    registry.async_get_or_create("vacuum", "tapo_rv30", native.entry_id + "_vacuum", device_id=robot.id,
        config_entry=native, suggested_object_id="tapo")
    registry.async_get_or_create("select", "tapo_rv30", native.entry_id + "_area_unit", device_id=robot.id,
        config_entry=native, suggested_object_id="tapo_unit")
    hass.states.async_set("select.tapo_unit", "m²")
    _matter_rv50(hass)

    def update(area, code=1):
        hass.states.async_set("vacuum.tapo", "cleaning" if code in (1, 15) else "docked", {"status_code": code,
            "clean_area": area, "clean_time_min": area, "water_level": "medium", "mop_attached": True})
    update(0, code=5)
    storage = await _setup(hass)
    client = await hass_ws_client(hass)
    assert (await _ws(client, {"type": f"{DOMAIN}/set_settings", "patch": {"robot_links": {VACUUM: "vacuum.tapo"}}}))["success"]
    await settle(hass)
    listed = (await _ws(client, {"type": f"{DOMAIN}/list_vacuums"}))["result"]["vacuums"]
    native_desc = next(v for v in listed if v["entity_id"] == "vacuum.tapo")
    assert native_desc["profile_key"] == "tapo_rv50_pro_omni"
    assert native_desc.get("estimate_basis") == "class_prior", native_desc.get("estimate_basis")
    assert (await _ws(client, {"type": f"{DOMAIN}/reset_tank", "vacuum_entity": "vacuum.tapo"}))["success"]
    update(0, code=5)
    await settle(hass)
    for minute in range(0, 21):
        freezer.tick(timedelta(minutes=1))
        update(minute)
        await settle(hass)
    for _ in range(3):  # the dock washes the mop: "Washing Mop" (code 15) over several updates
        freezer.tick(timedelta(seconds=30))
        update(20, code=15)
        await settle(hass)
    freezer.tick(timedelta(seconds=30))
    update(20, code=5)
    await settle(hass)
    tank = (await storage.async_get_state())["tank_states"]["vacuum.tapo"]
    assert not tank.get("accounting_incomplete"), tank.get("last_accounting_reason")
    assert not tank.get("time_prior_active")
    usage = tank.get("usage_by_category") or {}
    floor = 20 * 7  # 20 m2 at the rotating-pad prior (medium 7 ml/m2)
    assert abs(tank["used_ml"] - (floor + 120)) < 1, (tank["used_ml"], usage, tank.get("last_accounting_reason"))
    client = await hass_ws_client(hass)
    report = await _health(client, "vacuum.tapo")
    assert report.get("remaining_percent") is not None
    assert report.get("estimate_basis") == "class_prior"
