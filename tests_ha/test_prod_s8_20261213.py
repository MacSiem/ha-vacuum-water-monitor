"""PROD 13.12.2026 inside Home Assistant: one day of an S8 MaxV Ultra with a lid sensor.

Roborock-shaped registry (native roborock, model a97) with the dock's clean-water
box, a cleaning_mode select and a lid contact sensor bound for refills, as on the
PROD robot. States are synthetic and follow the PROD record of 13.12 (UTC):

- 01:25 the balance is unknown (carried over from an interrupted cycle);
- 11:27:44 lid open, 11:28:05 clean box "on" for 30 s (tank lifted out), lid closed,
  11:28:35 box "off": refill, 100 %;
- 11:33 mop-only run (intense): wash before leaving, 8 min of mopping, the robot is
  lifted (wheels_suspended -> error -> paused), sent home by hand, washed at the dock;
- 11:50-12:23 run A: rooms change the mop intensity standard/intense nine times, the
  robot is lifted again (error, paused, resumed), one wash mid-run, one at the end,
  the bin is emptied and the dock finishes the wash for one second;
- 12:24-12:39 run B: kitchen, wash at the end with the same bin interruption;
- 13:47-13:56 run C (mild): wash before and after.

Each of the seven washes must be charged exactly once, the balance must stay known
and never increase, and the 30 s tank removal must not read as an empty tank.
Every state change goes through the integration's event ticker; the tick clock
advances like the PROD timestamps.
"""
from __future__ import annotations

import time

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .test_ha_runtime import DOMAIN, VACUUM, _settle, _setup

MODE = "select.robot_cleaning_mode"
BOX = "binary_sensor.robot_dock_clean_water_box"
LID = "binary_sensor.robot_dock_lid"
WASH_ML = 150  # S8 owner estimate used by the PROD-shaped tests


async def _setup_day(hass: HomeAssistant):
    from custom_components.ha_vacuum_water_monitor import tick

    clock = {"now": int(time.time() * 1000)}
    real_tick = tick.tick_device

    def at_clock(hass_, device, state, *, now_ts=None):
        return real_tick(hass_, device, state, now_ts=clock["now"])

    await _setup(hass)
    roborock = hass.config_entries.async_entries("roborock")[0]
    registry = er.async_get(hass)
    device_id = registry.async_get(VACUUM).device_id
    registry.async_get_or_create("select", "roborock", "robot_cleaning_mode", device_id=device_id,
                                 suggested_object_id="robot_cleaning_mode", translation_key="cleaning_mode",
                                 config_entry=roborock)
    registry.async_get_or_create("binary_sensor", "roborock", "robot_dock_clean_water_box", device_id=device_id,
                                 suggested_object_id="robot_dock_clean_water_box", translation_key="clean_box_empty",
                                 config_entry=roborock)
    hass.states.async_set(MODE, "vacuum")
    hass.states.async_set(BOX, "off")
    hass.states.async_set(LID, "off", {"device_class": "door"})
    storage = hass.data[DOMAIN]["storage"]
    await storage.async_set_settings({"refill_settings": {VACUUM: {"lid_entity": LID}}})
    await hass.config_entries.async_reload(hass.config_entries.async_entries(DOMAIN)[0].entry_id)
    await hass.async_block_till_done()
    tick.tick_device = at_clock
    return clock, real_tick


class Day:
    def __init__(self, hass, clock):
        self.hass, self.clock = hass, clock
        self.mode, self.intensity, self.area = "vacuum", "off", 0.0
        self.trail = []

    @property
    def storage(self):
        return self.hass.data[DOMAIN]["storage"]

    async def tank(self):
        return (await self.storage.async_get_state())["tank_states"][VACUUM]

    async def set(self, seconds, status=None, vacuum=None, *, area=None, mode=None, intensity=None,
                  box=None, lid=None, check=True):
        hass = self.hass
        # Home Assistant's 60 s heartbeat keeps ticking while nothing changes.
        while seconds > 30:
            self.clock["now"] += 30_000
            seconds -= 30
            await _settle(hass, 61)
        self.clock["now"] += int(seconds * 1000)
        if mode is not None:
            self.mode = mode
        if intensity is not None:
            self.intensity = intensity
        if area is not None:
            self.area = area
        if status is not None:
            hass.states.async_set(VACUUM, vacuum, {"status": status, "friendly_name": "Robot"})
            hass.states.async_set("sensor.robot_status", status)
        hass.states.async_set("sensor.robot_cleaning_area", str(round(self.area, 1)), {"unit_of_measurement": "m²"})
        hass.states.async_set("select.robot_mop_intensity", self.intensity)
        hass.states.async_set(MODE, self.mode)
        if box is not None:
            hass.states.async_set(BOX, box)
        if lid is not None:
            hass.states.async_set(LID, lid, {"device_class": "door"})
        await _settle(hass)
        tank = await self.tank()
        if check:
            assert not tank.get("accounting_incomplete"), (status, self.area, self.mode, self.intensity, len(self.trail), tank.get("last_accounting_interruption"))
            assert not tank.get("water_empty_active"), tank.get("water_anchor_source")
            self.trail.append(tank["used_ml"])
        return tank

    async def clean(self, seconds, to_area, *, every=16, status="segment_cleaning"):
        steps = max(1, int(seconds // every))
        start = self.area
        for i in range(1, steps + 1):
            await self.set(every, status, "cleaning", area=start + (to_area - start) * i / steps)

    async def wash(self, seconds, *, bin_break=False):
        await self.set(0, "washing_the_mop", "docked")
        await self.set(seconds, "washing_the_mop", "docked")
        if bin_break:
            await self.set(1, "emptying_the_bin", "docked")
            await self.set(24, "washing_the_mop", "docked")
        await self.set(1, "charging", "docked")


def _washes(tank, since_ms):
    return [c for c in tank.get("consumption_events") or [] if c.get("action") == "mop_wash" and c["ts"] >= since_ms]


async def test_prod_13_12_day_counts_each_wash_once_and_keeps_a_known_balance(hass: HomeAssistant) -> None:
    from custom_components.ha_vacuum_water_monitor import tick

    clock, real_tick = await _setup_day(hass)
    day = Day(hass, clock)
    try:
        # 01:25 carried over: the balance is unknown until the next real refill.
        await day.storage.async_set_tank_state(VACUUM, {
            **(await day.tank()), "initialized": True, "used_ml": None, "accounting_incomplete": True,
            "last_accounting_interruption": {"ts": clock["now"], "reasons": ["accounting_context_changed"]}})
        await day.set(60, "charging", "docked", check=False)
        assert (await day.tank()).get("accounting_incomplete")

        # 11:27:44 lid open, 11:28:05 tank out for 30 s, 11:28:06 lid closed, 11:28:35 box off.
        await day.set(600, lid="on", check=False)
        await day.set(21, box="on", check=False)
        removed = await day.set(1, lid="off", check=False)
        assert not removed.get("water_empty_active")
        await day.set(29, box="off", check=False)
        tank = await day.set(120)
        refill_ms = tank["last_reset_ts"]
        assert tank["used_ml"] == 0 and tank["last_reset_source"] == "lid"
        assert tank["cycle_full_confirmed"]
        assert not tank.get("water_empty_active")

        # 11:32:55 mop-only run, intense; wash before leaving.
        await day.set(260, mode="mop", intensity="standard")
        await day.set(4, intensity="intense")
        await day.wash(110)
        assert len(_washes(await day.tank(), refill_ms)) == 1
        await day.set(0, "segment_cleaning", "cleaning")
        await day.clean(470, 1.6)
        # 11:43:14 lifted: error, paused; 11:44:29 sent home by hand (dock restores its settings).
        await day.set(1, "error", "error")
        await day.set(2, "paused", "paused")
        await day.set(72, "returning_home", "returning", mode="vac_and_mop", intensity="standard")
        await day.wash(248)
        assert len(_washes(await day.tank(), refill_ms)) == 2

        # 11:50 run A: nine intensity changes at room changes, lifted once, wash mid-run and at the end.
        await day.set(28, intensity="intense")
        await day.set(7, "segment_cleaning", "cleaning")
        for room, intensity in enumerate(("standard", "intense", "standard", "intense", "standard",
                                          "intense", "standard", "intense", "standard")):
            await day.clean(64, day.area + 0.7)
            await day.set(2, intensity=intensity)
            if room == 5:
                await day.set(1, "error", "error")
                await day.set(4, "paused", "paused")
                await day.set(49, "segment_cleaning", "cleaning")
            if room == 6:
                await day.set(10, "going_to_wash_the_mop", "returning")
                await day.wash(251)
                await day.set(0, "segment_cleaning", "cleaning")
        await day.set(10, "returning_home", "returning")
        await day.wash(240, bin_break=True)
        assert len(_washes(await day.tank(), refill_ms)) == 4

        # 12:24 run B (kitchen) with the same end-of-run bin break.
        await day.set(8, intensity="intense")
        await day.set(6, "segment_cleaning", "cleaning")
        await day.clean(560, day.area + 2.6)
        await day.set(10, "returning_home", "returning")
        await day.wash(240, bin_break=True)
        assert len(_washes(await day.tank(), refill_ms)) == 5

        # 13:47 run C (mild): wash before and after.
        await day.set(4080, intensity="mild")
        await day.wash(150)
        await day.set(0, "segment_cleaning", "cleaning")
        await day.clean(320, day.area + 1.4)
        await day.set(10, "returning_home", "returning")
        await day.wash(240, bin_break=True)

        tank = await day.tank()
        washes = _washes(tank, refill_ms)
        assert len(washes) == 7
        assert sum(c["amount_ml"] for c in washes) == pytest.approx(7 * WASH_ML)
        assert day.trail == sorted(day.trail), "the used water never decreases between refills"
        assert tank["last_reset_ts"] == refill_ms, "no second refill was invented"
        assert "last_accounting_interruption" not in tank or tank["last_accounting_interruption"]["ts"] < refill_ms
        entity = next(e.entity_id for e in er.async_get(hass).entities.values()
                      if e.platform == DOMAIN and e.unique_id.endswith("_vacuum_robot_water_remaining"))
        state = hass.states.get(entity)
        assert state.state not in ("unknown", "unavailable")
        assert float(state.state) == pytest.approx(100 * (4000 - tank["used_ml"]) / 4000, abs=0.1)
    finally:
        tick.tick_device = real_tick


ROBOT_ENTITIES = (VACUUM, "sensor.robot_status", "sensor.robot_cleaning_area", "select.robot_mop_intensity", MODE, BOX,
                  "select.robot_mop_mode", "sensor.robot_dock_error", "binary_sensor.robot_mop_attached")


async def _restart(day: Day, gap_s: float, *, unavailable_after: bool = True) -> None:
    """Home Assistant restart as PROD records it: VWM unloads, the robot's entities are
    restored as unavailable at boot, VWM loads again, then the robot integration
    publishes its states (``gap_s`` after the stop)."""
    from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE

    hass = day.hass
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    snapshot = {e: hass.states.get(e) for e in ROBOT_ENTITIES}
    # Core's last stop stage writes every pending (delayed) store.
    hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    day.clock["now"] += int(gap_s * 1000)
    if unavailable_after:
        for e in ROBOT_ENTITIES:
            hass.states.async_set(e, "unavailable")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    day.clock["now"] += 15_000
    for e, s in snapshot.items():
        if s is not None:
            hass.states.async_set(e, s.state, s.attributes)
    await _settle(hass)


async def _day_after_refill(hass):
    clock, real_tick = await _setup_day(hass)
    day = Day(hass, clock)
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VACUUM}, blocking=True)
    await day.set(60, "charging", "docked")
    return day, real_tick


async def test_restarts_at_the_dock_keep_the_balance_exactly(hass: HomeAssistant) -> None:
    """Single and double restart, an integration reload and robot entities unavailable for
    minutes and for hours while the robot is docked: the used water does not move."""
    from custom_components.ha_vacuum_water_monitor import tick

    day, real_tick = await _day_after_refill(hass)
    try:
        await day.set(0, mode="vac_and_mop", intensity="standard")
        await day.wash(120)
        used = (await day.tank())["used_ml"]
        assert used == pytest.approx(WASH_ML)
        await day.set(15 * 60)  # PROD: every restart came long after the run had settled
        await _restart(day, 90)
        assert (await day.set(30))["used_ml"] == used
        await _restart(day, 40)
        await _restart(day, 35)  # second restart right after the first
        assert (await day.set(30))["used_ml"] == used
        await hass.config_entries.async_reload(hass.config_entries.async_entries(DOMAIN)[0].entry_id)
        await hass.async_block_till_done()
        assert (await day.set(30))["used_ml"] == used
        for outage in (5 * 60, 3 * 3600):
            for e in ROBOT_ENTITIES:
                hass.states.async_set(e, "unavailable")
            await _settle(hass)
            day.clock["now"] += outage * 1000
            await day.set(0, "charging", "docked", box="off")
            assert (await day.set(60))["used_ml"] == used
    finally:
        tick.tick_device = real_tick


@pytest.mark.parametrize("boot_unavailable", [False, True], ids=["states_kept", "unavailable_at_boot"])
async def test_restart_during_a_dock_wash_counts_the_wash_once(hass: HomeAssistant, boot_unavailable) -> None:
    from custom_components.ha_vacuum_water_monitor import tick

    day, real_tick = await _day_after_refill(hass)
    try:
        await day.set(0, mode="vac_and_mop", intensity="standard")
        await day.set(0, "washing_the_mop", "docked")
        await day.set(40, "washing_the_mop", "docked")
        assert len(_washes(await day.tank(), 0)) == 1
        await _restart(day, 60, unavailable_after=boot_unavailable)
        await day.set(30, "washing_the_mop", "docked", check=False)
        await day.set(60, "charging", "docked", check=False)
        tank = await day.tank()
        # The wash in progress is charged once.
        assert len(_washes(tank, 0)) == 1
        if boot_unavailable:
            # The robot's states were unknown for the whole restart while a wash ran:
            # whether the dock started another one cannot be observed. Unknown, with
            # the restart gap as the recorded reason (never a silent guess).
            assert tank.get("accounting_incomplete")
            assert "gap_not_bridged" in tank["last_accounting_interruption"]["reasons"]
        else:
            assert not tank.get("accounting_incomplete")
            assert tank["used_ml"] == pytest.approx(WASH_ML)
    finally:
        tick.tick_device = real_tick


async def test_restart_while_cleaning_is_bridged_when_the_area_kept_pace(hass: HomeAssistant) -> None:
    """A restart mid-run (90 s): the area counter continued at the same pace and the
    settings did not change, so the run is bridged and the balance stays known."""
    from custom_components.ha_vacuum_water_monitor import tick

    day, real_tick = await _day_after_refill(hass)
    try:
        await day.set(0, mode="vac_and_mop", intensity="standard")
        await day.set(0, "segment_cleaning", "cleaning")
        await day.clean(320, 3.0)
        before = (await day.tank())["used_ml"]
        await _restart(day, 75, unavailable_after=False)
        tank = await day.set(16, "segment_cleaning", "cleaning", area=3.6)
        assert tank["used_ml"] > before
        await day.clean(160, 5.0)
        assert (await day.tank())["used_ml"] > tank["used_ml"]
    finally:
        tick.tick_device = real_tick


async def test_refill_across_a_restart_is_detected(hass: HomeAssistant) -> None:
    """The lid opens and the tank leaves the dock, Home Assistant restarts, the tank is
    back after the restart: one refill, no empty tank."""
    from custom_components.ha_vacuum_water_monitor import tick

    day, real_tick = await _day_after_refill(hass)
    try:
        await day.set(0, mode="vac_and_mop", intensity="standard")
        await day.wash(120)
        await day.set(600, lid="on", check=False)
        await day.set(20, box="on", check=False)
        await _restart(day, 60)
        await day.set(20, lid="off", check=False)
        await day.set(20, box="off", check=False)
        tank = await day.set(120, check=False)
        assert not tank.get("water_empty_active")
        assert not tank.get("accounting_incomplete")
        assert tank["used_ml"] == 0 and tank["last_reset_source"] == "lid"
        assert len(tank["refill_history"]) == 2  # Refilled at the start, then this one
    finally:
        tick.tick_device = real_tick


async def test_integration_reload_right_after_a_wash_keeps_what_was_counted(hass: HomeAssistant) -> None:
    """Reloading the integration (Reload in Settings, an options change) within the
    30 s event save delay must not fall back to the older saved balance: the wash just
    charged stays charged once and a run in progress continues with a known balance."""
    from custom_components.ha_vacuum_water_monitor import tick

    day, real_tick = await _day_after_refill(hass)
    try:
        await day.set(0, mode="vac_and_mop", intensity="standard")
        await day.set(0, "washing_the_mop", "docked")
        await day.set(60, "segment_cleaning", "cleaning")
        await day.clean(96, 1.0)
        before = await day.tank()
        assert len(_washes(before, 0)) == 1
        await hass.config_entries.async_reload(hass.config_entries.async_entries(DOMAIN)[0].entry_id)
        await hass.async_block_till_done()
        after = await day.tank()
        assert after["used_ml"] == before["used_ml"]
        assert after["last_tick_ts"] == before["last_tick_ts"]
        await day.clean(96, 2.0)
        tank = await day.tank()
        assert len(_washes(tank, 0)) == 1
        assert tank["used_ml"] > before["used_ml"]
    finally:
        tick.tick_device = real_tick


@pytest.mark.parametrize("carried", ["known", "unknown"])
async def test_update_from_5_14_4_carries_the_balance_state(hass: HomeAssistant, hass_storage, carried) -> None:
    """PROD 13.12 01:25: 5.15.0 replaced 5.14.4 with a restart. A known balance keeps
    its used water exactly; an unknown one (5.14.4's interrupted cycle of 12.12) stays
    unknown until the next real refill, then reads 100 % (no guess in between)."""
    from custom_components.ha_vacuum_water_monitor import tick

    now = int(time.time() * 1000)
    tank = {"initialized": True, "used_ml": 1234.5, "last_reset_ts": now - 3_600_000,
            "last_reset_iso": "2026-12-12T13:44:40+00:00", "last_reset_source": "lid",
            "cycle_full_confirmed": True, "last_status": "charging", "last_tick_ts": now - 60_000,
            "refill_history": [{"ts": now - 3_600_000, "source": "lid", "used_before_ml": 3800}]}
    if carried == "unknown":
        tank.update(used_ml=None, accounting_incomplete=True,
                    last_accounting_interruption={"ts": now - 1_800_000, "reasons": ["accounting_context_changed"],
                                                  "source": "unknown"})
    hass_storage[DOMAIN] = {"version": 1, "minor_version": 1, "key": DOMAIN,
                            "data": {"settings": {}, "tank_states": {VACUUM: tank}}}
    clock, real_tick = await _setup_day(hass)
    day = Day(hass, clock)
    try:
        await day.set(60, "charging", "docked", check=False)
        after = await day.tank()
        if carried == "known":
            assert not after.get("accounting_incomplete")
            assert after["used_ml"] == pytest.approx(1234.5)
            assert after["last_reset_ts"] == tank["last_reset_ts"]
        else:
            assert after.get("accounting_incomplete")
            assert after["last_accounting_interruption"]["reasons"] == ["accounting_context_changed"]
            await day.set(3600, check=False)
            assert (await day.tank()).get("accounting_incomplete"), "no guess before the refill"
            await day.set(20, lid="on", check=False)
            await day.set(20, box="on", check=False)
            await day.set(20, lid="off", check=False)
            await day.set(20, box="off", check=False)
            refilled = await day.set(120)
            assert refilled["used_ml"] == 0 and refilled["last_reset_source"] == "lid"
    finally:
        tick.tick_device = real_tick


async def test_dock_clean_water_box_alarm_is_an_empty_tank_once(hass: HomeAssistant) -> None:
    """PROD 11.12 15:27: the dock reports its clean-water box empty (lid closed, robot
    charging) and keeps reporting it. That is the real end of the tank: anchored as
    empty once, without a refill or a negative step."""
    from custom_components.ha_vacuum_water_monitor import tick

    day, real_tick = await _day_after_refill(hass)
    try:
        await day.set(0, mode="vac_and_mop", intensity="standard")
        await day.wash(120)
        # 11.12: 3377 ml counted since the refill of 05.12 (a box alarm on a barely used
        # tank is a box out of place, not an empty tank).
        await day.storage.async_set_tank_state(VACUUM, {**(await day.tank()), "used_ml": 3377.13})
        used = 3377.13
        await day.set(3600, box="on", check=False)
        for _ in range(40):
            tank = await day.set(60, check=False)
        assert tank["water_empty_active"]
        assert tank["water_anchor_kind"] == "empty"
        assert tank["used_ml"] >= used
        assert len(tank["refill_history"]) == 1
    finally:
        tick.tick_device = real_tick


async def test_issue_5_qrevo_5ae_has_a_capacity_and_a_refill_out_of_the_box(hass: HomeAssistant) -> None:
    """Issue #5: a Qrevo 5AE (roborock.vacuum.a170) showed unknown_capacity, total_ml null
    and no Refilled button. Out of the box it now tracks the 4 l dock tank and Refilled
    gives a full, numeric balance."""
    await _setup(hass, model="roborock.vacuum.a170", model_id="a170")
    await _settle(hass)
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VACUUM}, blocking=True)
    await _settle(hass)
    entity = next(e.entity_id for e in er.async_get(hass).entities.values()
                  if e.platform == DOMAIN and e.unique_id.endswith("_vacuum_robot_water_remaining"))
    state = hass.states.get(entity)
    assert state.attributes["total_ml"] == 4000
    assert state.attributes.get("source") != "unknown_capacity"
    assert state.attributes.get("profile_key") in (None, "roborock_qrevo_5ae")
    assert float(state.state) == 100
