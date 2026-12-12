"""A discarded interval must not become a complete refill-to-empty sample."""
import unittest
from test_beta_runtime_path import BASE, descriptor, effective, run

class SettingsExposureTests(unittest.TestCase):
    # 5.15.0: a setting change during a run is a segment boundary. The counter
    # interval that spans it is charged at the higher of both known rates, so
    # the balance stays known and never undercounts.
    def test_mode_change_with_area_exposure_charges_the_higher_rate(self):
        device = effective({}, descriptor())
        first = run(device, {**BASE, 'last_reset_ts': 1}, [
            dict(status='cleaning', vac='cleaning', area='0', intensity='standard'),
            dict(status='cleaning', vac='cleaning', area='5', intensity='standard')])
        standard_rate = first['used_ml'] / 5
        changed = run(device, first, [dict(status='cleaning', vac='cleaning', area='7', intensity='mild')], ts=10120000)
        self.assertAlmostEqual(changed['used_ml'], first['used_ml'] + 2 * standard_rate, places=1)
        self.assertFalse(changed.get('accounting_incomplete', False))
        self.assertEqual(changed['last_accounting_reason'], 'setting_change_upper_bound')
        crossing = changed['last_setting_crossing']
        self.assertEqual((crossing['quantity'], crossing['unit']), (2, 'area_m2'))
        self.assertGreater(crossing['rate_before'], crossing['rate_after'])
        self.assertAlmostEqual(crossing['spread_ml'], 2 * (crossing['rate_before'] - crossing['rate_after']), places=1)
        self.assertFalse(changed['session_accounting_valid'])  # two contexts: not one session sample
        mild_rate = crossing['rate_after']
        later = run(device, changed, [dict(status='cleaning', vac='cleaning', area='9', intensity='mild')], ts=10180000)
        self.assertAlmostEqual(later['used_ml'] - changed['used_ml'], 2 * mild_rate, places=1)

    def test_small_crossing_keeps_the_tank_a_calibration_sample(self):
        device = {**effective({}, descriptor()), 'full_refill_practice_confirmed': True}
        end = run(device, {**BASE, 'used_ml': 3500, 'cycle_full_confirmed': True, 'cycle_crossing_spread_ml': 20},
                  [dict(dock_err='water_empty'), dict(dock_err='ok')], ts=20_000_000)
        self.assertEqual(end['calibration_samples'], 1)
        self.assertEqual(end['cycle_crossing_spread_ml'], 0)  # the refill starts a new tank

    def test_large_crossing_share_excludes_the_tank_from_learning_but_keeps_balance(self):
        device = {**effective({}, descriptor()), 'full_refill_practice_confirmed': True}
        end = run(device, {**BASE, 'used_ml': 3500, 'cycle_full_confirmed': True, 'cycle_crossing_spread_ml': 400},
                  [dict(dock_err='water_empty')], ts=20_000_000)
        self.assertEqual(end.get('calibration_samples', 0), 0)
        self.assertEqual(end['calibration_history'][0]['reason'], 'calibration_sample_setting_crossing')
        self.assertFalse(end.get('accounting_incomplete', False))

    def test_mode_change_with_only_active_time_exposure_charges_the_higher_rate(self):
        device = {**effective({}, descriptor()), 'area_sensor': None,
                  'usage_ml_per_active_minute': {'default': 2}}
        first = run(device, dict(BASE), [dict(status='cleaning', vac='cleaning', intensity='standard'),
                                         dict(status='cleaning', vac='cleaning', intensity='standard')])
        per_minute = first['last_floor_crossing_rates']['time']  # standard: 2 ml/min x 1.0
        self.assertEqual(per_minute, 2)
        changed = run(device, first, [dict(status='cleaning', vac='cleaning', intensity='mild')], ts=10120000)
        # One minute spans the change; mild (x0.7) is lower, so standard applies.
        self.assertAlmostEqual(changed['used_ml'], first['used_ml'] + per_minute, places=1)
        self.assertFalse(changed.get('accounting_incomplete', False))
        self.assertEqual(changed['last_setting_crossing']['unit'], 'active_minutes')

    def test_mode_change_with_unknown_side_rate_stays_incomplete(self):
        device = effective({}, descriptor())
        first = run(device, {**BASE, 'last_reset_ts': 1}, [
            dict(status='cleaning', vac='cleaning', area='0', intensity='standard'),
            dict(status='cleaning', vac='cleaning', area='5', intensity='standard')])
        lost = dict(first, last_floor_crossing_rates={**first['last_floor_crossing_rates'], 'area': None})
        changed = run(device, lost, [dict(status='cleaning', vac='cleaning', area='7', intensity='mild')], ts=10120000)
        self.assertEqual(changed['used_ml'], first['used_ml'])
        self.assertTrue(changed['accounting_incomplete'])
        self.assertEqual(changed['last_accounting_reason'], 'accounting_context_changed')

    def test_mode_change_after_a_long_unobserved_interval_stays_incomplete(self):
        device = effective({}, descriptor())
        first = run(device, {**BASE, 'last_reset_ts': 1}, [
            dict(status='cleaning', vac='cleaning', area='0', intensity='standard'),
            dict(status='cleaning', vac='cleaning', area='5', intensity='standard')])
        changed = run(device, first, [dict(status='cleaning', vac='cleaning', area='7', intensity='mild', _gap=600_000)],
                      ts=10120000)
        self.assertEqual(changed['used_ml'], first['used_ml'])
        self.assertTrue(changed['accounting_incomplete'])

    def test_docked_setting_change_without_exposure_keeps_tank_complete(self):
        device = effective({}, descriptor())
        first = run(device, dict(BASE), [dict(area='45.5', intensity='standard')])
        changed = run(device, first, [dict(area='45.5', intensity='mild')], ts=10060000)
        self.assertFalse(changed.get('accounting_incomplete'))
        self.assertEqual(changed['used_ml'], first['used_ml'])

    def test_setting_change_during_vacuum_only_does_not_invalidate_water(self):
        device = effective({}, descriptor())
        first = run(device, dict(BASE), [dict(status='cleaning', vac='cleaning', area='0', intensity='off'),
                                        dict(status='cleaning', vac='cleaning', area='5', intensity='off')])
        # A route setting changes while output remains off.
        from test_beta_runtime_path import hass, tick, _S
        changed, _ = tick.tick_device(hass(status='cleaning', vac='cleaning', area='7', intensity='off',
            extra={'select.robot_mop_mode': _S('deep')}), device, first, now_ts=10180000)
        self.assertFalse(changed.get('accounting_incomplete'))
        self.assertEqual(changed['used_ml'], 0)
