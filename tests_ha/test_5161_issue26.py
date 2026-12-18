"""5.16.1 (#26) inside a real Home Assistant core (counted as 5.17.0 does): the Ecovacs T90 in
"mop after vacuum" keeps a known balance and raises no Repair after each run;
the Repair from 5.16.0 is confirmable and does not come back; its text is in
words, in HA's time zone and language (Italian, or English for German).

Scenario matrix A1, A11, B5, C1, C3, C5, E3, E6 (versions/5.16.1/qa/SCENARIUSZE.md).
"""
from __future__ import annotations

from homeassistant.helpers import issue_registry as ir

from .test_516_audit_j2j4 import DOMAIN, VAC, _health, _issues, _remaining, _robot, _step, _vwm

# 2026-12-16 13:15:03.810 UTC, the moment in the #26 report.
REPORTED = 1797426903810

T90 = [
    ("sensor", "stats_area", "bot_area", "0", {"unit_of_measurement": "m²"}),
    ("sensor", "stats_time", "bot_time", "0", {"unit_of_measurement": "min"}),
    ("select", "water_amount", "bot_water_amount", "medium", {"options": ["low", "medium", "high", "ultrahigh"]}),
    ("select", "work_mode", "bot_work_mode", "mop_after_vacuum",
     {"options": ["vacuum", "mop", "mop_and_vacuum", "mop_after_vacuum"]}),
    ("binary_sensor", "water_mop_attached", "bot_mop", "on", None),
    ("sensor", "station_state", "bot_station", "idle", None),
    ("sensor", "error", "bot_error", "0", None),
]


async def _run(hass, freezer, minutes=5, start=0.0, reload_at=None, settle=False):
    # A new Ecovacs job starts its statistics at zero.
    hass.states.async_set("sensor.bot_area", str(start), {"unit_of_measurement": "m²"})
    hass.states.async_set("sensor.bot_time", "0", {"unit_of_measurement": "min"})
    hass.states.async_set(VAC, "cleaning", {"friendly_name": "Bot"})
    await _step(hass, freezer)
    for i in range(1, minutes + 1):
        hass.states.async_set("sensor.bot_area", str(start + 2.0 * i), {"unit_of_measurement": "m²"})
        hass.states.async_set("sensor.bot_time", str(i), {"unit_of_measurement": "min"})
        hass.states.async_set(VAC, "cleaning", {"friendly_name": "Bot", "tick": i})
        await _step(hass, freezer, 60)
        if reload_at == i:
            entry = hass.config_entries.async_entries(DOMAIN)[0]
            assert await hass.config_entries.async_reload(entry.entry_id)
            await _step(hass, freezer, 5)
    hass.states.async_set(VAC, "docked", {"friendly_name": "Bot"})
    await _step(hass, freezer)
    await _step(hass, freezer, 61)
    # 5.17.0: without a mop wash between the phases the run is settled after
    # 10 idle minutes (the one-minute heartbeat), then charged as an estimate.
    # Only where asked: the test's access token expires after 30 frozen minutes.
    for _ in range(10 if settle else 0):
        await _step(hass, freezer, 61)


async def _tank(hass):
    return (await hass.data[DOMAIN]["storage"].async_get_state())["tank_states"][VAC]


async def test_t90_mop_after_vacuum_runs_end_known_without_repair(hass, hass_ws_client, freezer):
    _robot(hass, "ecovacs", "Ecovacs", "DEEBOT T90 PRO OMNI", "k2iwaq", T90)
    await _vwm(hass)
    hass.data["_vwm_audit_ws"] = hass_ws_client
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VAC}, blocking=True)
    await _step(hass, freezer, 61)
    # A restart of the integration in the middle of the first run (A11).
    await _run(hass, freezer, reload_at=2)
    await _run(hass, freezer, start=0.0, settle=True)
    tank = await _tank(hass)
    assert not tank.get("accounting_incomplete"), tank.get("last_accounting_interruption")
    assert tank["cycle_sequential_estimate"] is True
    assert tank["used_ml"] == 200  # two runs of 10 m2 at the labelled 10 ml/m2
    report = await _health(hass, None)
    assert report["estimate_method"] == "sequential_phase_estimate"
    assert report["uncertainty_percent"] == 75
    assert "accounting_paused" not in {c["id"] for c in report["checks"]}
    assert not [i for i in _issues(hass) if i.startswith("accounting_paused")]
    remaining = _remaining(hass)
    assert remaining.state not in ("unknown", "unavailable") and float(remaining.state) < 100


async def test_upgrade_open_repair_confirmable_and_not_back(hass, hass_ws_client, freezer):
    """C1/C3/C5: what 5.16.0 stored after a T90 run, then 5.16.1 takes over."""
    from custom_components.ha_vacuum_water_monitor import repairs

    hass.config.language = "it"
    await hass.config.async_set_time_zone("Europe/Rome")
    _robot(hass, "ecovacs", "Ecovacs", "DEEBOT T90 PRO OMNI", "k2iwaq", T90)
    storage = await _vwm(hass)
    hass.data["_vwm_audit_ws"] = hass_ws_client
    await storage.async_set_tank_state(VAC, {
        "initialized": True, "used_ml": 0, "cycle_full_confirmed": True, "last_reset_ts": 1,
        "accounting_incomplete": True, "last_accounting_reason": "sequential_phase_unobserved",
        "last_accounting_interruption": {"ts": REPORTED, "reasons": ["sequential_phase_unobserved"],
                                         "source": "unknown"}})
    await _step(hass, freezer, 61)
    await _step(hass, freezer, 121)  # past the Repairs start-up grace
    # The water of that run was never counted: the Repair stays until the tank is full.
    issues = {key: issue for (domain, key), issue in ir.async_get(hass).issues.items() if domain == DOMAIN}
    key = next(k for k in issues if k.startswith("accounting_paused"))
    flow = await repairs.async_create_fix_flow(hass, key, issues[key].data)
    flow.hass = hass
    form = await flow.async_step_init()
    placeholders = form["description_placeholders"]
    assert placeholders["reason"] == ("nella modalità «prima aspira, poi lava» il robot non indica quale fase "
                                      "è in corso")
    assert placeholders["recorded"] == "Registrato il 16 dic 2026, 14:15."
    for value in placeholders.values():
        assert "unknown" not in value and "+00:00" not in value and ".810" not in value
    # German Home Assistant reads English.
    hass.config.language = "de"
    english = (await flow.async_step_init())["description_placeholders"]
    assert english["recorded"] == "Recorded on 16 Dec 2026, 14:15."
    assert english["reason"].startswith("in a vacuum-then-mop mode")
    result = await flow.async_step_confirm({})
    assert result["type"] == "create_entry"
    await _step(hass, freezer, 61)
    # Later vacuum-then-mop runs keep the balance known: the Repair does not come back.
    await _run(hass, freezer)
    await _run(hass, freezer)
    assert not [i for i in _issues(hass) if i.startswith("accounting_paused")]
    assert not (await _tank(hass)).get("accounting_incomplete")


async def test_ignored_repair_stays_ignored(hass, hass_ws_client, freezer):
    """C3: an ignored Repair is not raised again while its cause persists."""
    _robot(hass, "ecovacs", "Ecovacs", "DEEBOT T90 PRO OMNI", "k2iwaq", T90)
    storage = await _vwm(hass)
    await storage.async_set_tank_state(VAC, {
        "initialized": True, "used_ml": 0, "cycle_full_confirmed": True, "last_reset_ts": 1,
        "accounting_incomplete": True,
        "last_accounting_interruption": {"ts": REPORTED, "reasons": ["area_reset"], "source": "area"}})
    await _step(hass, freezer, 61)
    await _step(hass, freezer, 121)  # past the Repairs start-up grace
    registry = ir.async_get(hass)
    key = next(k for (d, k) in registry.issues if d == DOMAIN and k.startswith("accounting_paused"))
    ir.async_ignore_issue(hass, DOMAIN, key, True)
    for _ in range(3):
        await _step(hass, freezer, 61)
    issue = registry.async_get_issue(DOMAIN, key)
    # Home Assistant hides an issue while dismissed_version is set; VWM must not reset it.
    assert issue is not None and issue.dismissed_version is not None
