"""Synthetic issue 32 task lock through discovery and the event coordinator."""
import asyncio
import importlib

from test_beta_runtime_path import BASE, _S
from test_dreame_locked_settings import device, sample
from test_beta_runtime_path import tick, sc


def test_discovered_mode_lock_through_state_events_and_ticker():
    async def scenario():
        scheduler = importlib.import_module('vwmruntimepkg.scheduler')
        dev = {**device(), 'tracked_capacity_ml': 4500}  # Synthetic capacity.
        assert dev['cleaning_mode_entity'] == 'select.robot_mode'
        state = {**BASE, 'last_area': 0, 'cycle_full_confirmed': True}
        clock = 10_000_000
        current = sample()
        callbacks = []

        async def run(vacuums):
            nonlocal state
            assert vacuums == {'vacuum.robot'}
            state, _ = tick.tick_device(current, dev, state, now_ts=clock)

        ticker = scheduler.EventTicker(run, lambda _, cb: callbacks.append(cb) or (lambda: None), asyncio.create_task)
        ticker.update_bindings([dev])
        await ticker.run({'vacuum.robot'})
        clock += 60_000
        current = sample(status='cleaning', vacuum='cleaning', cleaning_mode='unavailable')
        assert ticker.handle_change('select.robot_mode', _S('mopping'), _S('unavailable'))
        callbacks.pop()(None)
        await asyncio.sleep(0)
        clock += 60_000
        current = sample(status='cleaning', vacuum='cleaning', area=2, cleaning_mode='unavailable')
        assert ticker.handle_change('sensor.robot_area', _S('0'), _S('2'))
        callbacks.pop()(None)
        await asyncio.sleep(0)
        assert not state.get('accounting_incomplete', False)
        assert state['used_ml'] == 20
        assert sc.estimate_water_state(dev, state, {})['remaining_ml'] is not None

    asyncio.run(scenario())
