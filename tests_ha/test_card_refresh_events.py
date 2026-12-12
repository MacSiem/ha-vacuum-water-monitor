"""Cards reload only when something they show has changed (5.15.0 visual QA).

The 60 s heartbeat used to send a change event on every pass, even when it only
moved its own timestamp; every open card then fetched the state again and
rebuilt its whole view once a minute.
"""

from __future__ import annotations

from datetime import timedelta

from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from .test_ha_runtime import DOMAIN, VACUUM, _robot_states, _settle, _setup, _tank


async def test_idle_heartbeat_does_not_reload_cards_but_a_refill_does(hass: HomeAssistant) -> None:
    storage = await _setup(hass)
    await _settle(hass)
    # The first pass after setup still settles the accounting reason.
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done()
    events: list[dict] = []

    @callback
    def _seen(event) -> None:
        events.append(dict(event.data))

    hass.bus.async_listen(f"{DOMAIN}_state_changed", _seen)
    ticks = []
    for minute in range(1, 4):
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61 * (minute + 1)))
        await hass.async_block_till_done()
        ticks.append((await _tank(storage)).get("last_tick_ts"))
    assert len(set(ticks)) == 3, "the heartbeat ran on every pass"
    assert [e for e in events if e.get("state_changed")] == []

    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VACUUM}, blocking=True)
    await _settle(hass)
    assert any(e.get("state_changed") for e in events), "a refill still reaches the cards"

    events.clear()
    _robot_states(hass, status="cleaning", vacuum="cleaning", area="0")
    await _settle(hass)
    assert any(e.get("state_changed") for e in events), "a run starting still reaches the cards"


async def test_idle_dreame_at_the_dock_does_not_reload_cards(hass: HomeAssistant) -> None:
    # The X50 lock cache notes when each control was last read and when the
    # dock was last settled; that bookkeeping moves on every heartbeat.
    from .test_issue32_task_start import _setup_x50, _tank as _x50_tank

    storage = await _setup_x50(hass)
    for minute in range(1, 3):
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61 * minute))
        await hass.async_block_till_done()
    events: list[dict] = []

    @callback
    def _seen(event) -> None:
        events.append(dict(event.data))

    hass.bus.async_listen(f"{DOMAIN}_state_changed", _seen)
    caches = []
    for minute in range(3, 6):
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61 * minute))
        await hass.async_block_till_done()
        caches.append(repr((await _x50_tank(storage)).get("dreame_locked_settings")))
    assert len(set(caches)) > 1, "the lock bookkeeping moved"
    assert [e for e in events if e.get("state_changed")] == []
