"""A dock restoring its defaults must not erase the completed mop run."""
import unittest
from unittest.mock import patch
from test_profile_selection import context, profile
from test_beta_runtime_path import BASE, descriptor, effective, hass, tick, sc, _S


class RestoredModeSessionTests(unittest.TestCase):
    def test_docked_default_restore_keeps_final_area_and_session_water(self):
        device=effective({},descriptor())
        device['cleaning_mode_entity']='select.cleaning_mode'
        state={**BASE,'last_area':0,'last_status':'charging'}
        steps=[('washing_the_mop','docked',0,'deep','intense','mop'),
               ('cleaning','cleaning',0,'deep','intense','mop'),
               ('cleaning','cleaning',10,'deep','intense','mop'),
               ('washing_the_mop','docked',10,'deep','intense','mop'),
               ('cleaning','cleaning',15.4,'deep','intense','mop'),
               ('charging','docked',15.5,'standard','extreme','vac_and_mop')]
        for index,(status,vac,area,mode,intensity,clean_mode) in enumerate(steps):
            h=hass(status=status,vac=vac,area=str(area),intensity=intensity,
                   extra={'select.robot_mop_mode':_S(mode),'select.cleaning_mode':_S(clean_mode)})
            state=tick.tick_device(h,device,state,now_ts=10_060_000+index*60_000)[0]
        self.assertFalse(state.get('accounting_incomplete'))
        self.assertAlmostEqual(state['used_ml'],300+15.5*9*1.3,places=2)
        self.assertIsNotNone(state['automatic_sessions'][0]['water'])
        self.assertEqual(state['automatic_sessions'][0]['context']['settings']['mop_mode'],'deep')

    def _run_steps(self, steps, step_ms=60_000):
        device=effective({},descriptor())
        device['cleaning_mode_entity']='select.cleaning_mode'
        state={**BASE,'last_area':0,'last_status':'charging'}
        for index,(status,vac,area,mode,intensity,clean_mode) in enumerate(steps):
            h=hass(status=status,vac=vac,area=str(area),intensity=intensity,
                   extra={'select.robot_mop_mode':_S(mode),'select.cleaning_mode':_S(clean_mode)})
            state=tick.tick_device(h,device,state,now_ts=10_060_000+index*step_ms)[0]
        return state

    # Roborock S8 MaxV Ultra 19.11.2026: the routine restores "standard" when the
    # robot reaches the dock, a few seconds before the session closes.
    RUN = [('washing_the_mop','docked',0,'deep_plus','intense','mop'),
           ('cleaning','cleaning',0,'deep_plus','intense','mop'),
           ('cleaning','cleaning',12,'deep_plus','intense','mop'),
           ('washing_the_mop','docked',12,'deep_plus','intense','mop'),
           ('cleaning','cleaning',20,'deep_plus','intense','mop'),
           ('washing_the_mop','docked',20,'deep_plus','intense','mop')]

    def test_settings_restored_at_the_dock_keep_a_valid_session(self):
        state=self._run_steps(self.RUN+[('charging','docked',20,'standard','standard','vac_and_mop'),
                                        ('charging','docked',20,'standard','standard','vac_and_mop')])
        session=state['automatic_sessions'][0]
        self.assertTrue(session['accounting_valid'])
        self.assertEqual(session['context']['settings']['mop_mode'],'deep_plus')
        self.assertNotIn('session_settled_context_change',state)

    def test_settings_restored_while_the_dock_still_reports_washing_stay_valid(self):
        state=self._run_steps(self.RUN+[('washing_the_mop','docked',20,'standard','standard','vac_and_mop'),
                                        ('charging','docked',20,'standard','standard','vac_and_mop')])
        # The final wash was charged when it started; nothing was dispensed later.
        self.assertTrue(state['automatic_sessions'][0]['accounting_valid'])

    def test_a_new_wash_after_the_change_makes_a_mixed_run(self):
        state=self._run_steps(self.RUN+[('washing_the_mop','docked',20,'standard','standard','mop'),
                                        ('cleaning','cleaning',20,'standard','standard','mop'),
                                        ('washing_the_mop','docked',20,'standard','standard','mop')], step_ms=20_000)
        self.assertFalse(state['session_accounting_valid'])

    def test_new_wash_on_setting_change_is_charged_once(self):
        # Two changes with no floor exposure; the next sample starts a wash.
        # Repeated wash state must not count twice, and the mixed run cannot teach.
        prefix=self.RUN[:5]+[('cleaning','cleaning',20,'standard','standard','mop'),
                              ('cleaning','cleaning',20,'deep','standard','mop')]
        wash=('washing_the_mop','docked',20,'deep','standard','mop')
        finish=('charging','docked',20,'deep','standard','mop')
        for extra in ([wash,finish,finish], [wash,wash,finish,finish]):
            with self.subTest(wash_samples=len(extra)-2):
                state=self._run_steps(prefix+extra, step_ms=20_000)
                session=state['automatic_sessions'][0]
                self.assertEqual(state['used_ml'],736)
                self.assertEqual(session['action_totals']['mop_wash'],450)
                self.assertEqual(session['exposures']['wash_attempt_count'],3)
                self.assertFalse(session['accounting_valid'])

    def test_completed_wash_counter_after_setting_change_and_restart(self):
        import json
        from test_user_device_removal import storage
        device=effective({},descriptor())
        device.update(cleaning_mode_entity='select.cleaning_mode', wash_volume_ml=None,
                      wash_completed_sensor='sensor.completed')
        original=tick.resolve_consumption_profile
        def resolve(ctx,*args,**kwargs):
            if ctx.get('action')=='mop_wash':
                return {'scope':'wash_only','method':'action','coefficient':30,'source':'verified_model'}
            return original(ctx,*args,**kwargs)
        steps=self.RUN[:5]+[('cleaning','cleaning',20,'standard','standard','mop'),
                           ('washing_the_mop','docked',20,'deep','standard','mop'),
                           ('charging','docked',20,'deep','standard','mop'),
                           ('charging','docked',20,'deep','standard','mop')]
        for restart in (False,True):
            with self.subTest(restart=restart), patch.object(tick,'resolve_consumption_profile',side_effect=resolve):
                state={**BASE,'last_area':0,'last_status':'charging'}
                for i,(status,vac,area,mode,intensity,clean_mode) in enumerate(steps):
                    if restart and i==7:
                        state=json.loads(json.dumps(state))
                        self.assertEqual(storage._sanitize_tank_state(state),0)
                    h=hass(status=status,vac=vac,area=str(area),intensity=intensity,extra={
                        'select.robot_mop_mode':_S(mode),'select.cleaning_mode':_S(clean_mode),
                        'sensor.completed':_S('1' if i>=7 else '0')})
                    state=tick.tick_device(h,device,state,now_ts=10_060_000+i*20_000)[0]
                self.assertEqual(state['used_ml'],316)
                self.assertEqual(state['automatic_sessions'][0]['action_totals']['mop_wash'],30)
                self.assertFalse(state['automatic_sessions'][0]['accounting_valid'])

    def test_completed_wash_counter_setting_change_during_wash(self):
        import json
        from test_user_device_removal import storage
        device=effective({},descriptor())
        device.update(cleaning_mode_entity='select.cleaning_mode', wash_volume_ml=None,
                      wash_completed_sensor='sensor.completed')
        original=tick.resolve_consumption_profile
        def resolve(ctx,*args,**kwargs):
            if ctx.get('action')=='mop_wash':
                return {'scope':'wash_only','method':'action','coefficient':30,'source':'verified_model'}
            return original(ctx,*args,**kwargs)
        for change_at_completion in (False,True):
            for restart in (False,True):
                with self.subTest(change_at_completion=change_at_completion,restart=restart), patch.object(tick,'resolve_consumption_profile',side_effect=resolve):
                    state={**BASE,'last_area':0,'last_status':'charging'}
                    steps=self.RUN[:5]+[('cleaning','cleaning',20,'standard','standard','mop'),
                        ('washing_the_mop','docked',20,'standard','standard','mop'),
                        ('washing_the_mop','docked',20,'standard' if change_at_completion else 'deep','standard','mop'),
                        ('charging','docked',20,'deep','standard','mop'),
                        ('charging','docked',20,'deep','standard','mop')]
                    for i,(status,vac,area,mode,intensity,clean_mode) in enumerate(steps):
                        if restart and i==8:
                            state=json.loads(json.dumps(state))
                            self.assertEqual(storage._sanitize_tank_state(state),0)
                        h=hass(status=status,vac=vac,area=str(area),intensity=intensity,extra={
                            'select.robot_mop_mode':_S(mode),'select.cleaning_mode':_S(clean_mode),
                            'sensor.completed':_S('1' if i>=8 else '0')})
                        state=tick.tick_device(h,device,state,now_ts=10_060_000+i*20_000)[0]
                    self.assertEqual(state['used_ml'],316)
                    self.assertEqual(state['automatic_sessions'][0]['action_totals']['mop_wash'],30)
                    self.assertFalse(state['automatic_sessions'][0]['accounting_valid'])

    def test_tracked_wash_keeps_its_start_rate_across_context_changes(self):
        import json
        from test_user_device_removal import storage
        device=effective({},descriptor())
        device.update(cleaning_mode_entity='select.cleaning_mode', wash_volume_ml=None,
                      wash_completed_sensor='sensor.completed')
        original=tick.resolve_consumption_profile
        for standard,deep in ((30,None),(None,30),(30,60),(60,30)):
            for change in ('start','during','end'):
                for restart in (False,True):
                    def resolve(ctx,*args,**kwargs):
                        if ctx.get('action')=='mop_wash':
                            rate={'standard':standard,'deep':deep}.get(ctx['settings']['mop_mode'])
                            return ({'scope':'wash_only','method':'action','coefficient':rate,'source':'verified_model'}
                                    if rate is not None else {})
                        return original(ctx,*args,**kwargs)
                    with self.subTest(standard=standard,deep=deep,change=change,restart=restart), patch.object(tick,'resolve_consumption_profile',side_effect=resolve):
                        state={**BASE,'last_area':0,'last_status':'charging'}
                        steps=self.RUN[:5]+[('cleaning','cleaning',20,'standard','standard','mop'),
                            ('washing_the_mop','docked',20,'deep' if change=='start' else 'standard','standard','mop'),
                            ('washing_the_mop','docked',20,'standard' if change=='end' else 'deep','standard','mop'),
                            ('charging','docked',20,'deep','standard','mop'),
                            ('charging','docked',20,'deep','standard','mop'),
                            ('cleaning','cleaning',20,'deep','standard','mop'),
                            ('washing_the_mop','docked',20,'deep','standard','mop'),
                            ('charging','docked',20,'deep','standard','mop'),
                            ('charging','docked',20,'deep','standard','mop')]
                        for i,(status,vac,area,mode,intensity,clean_mode) in enumerate(steps):
                            if restart and i==8:
                                state=json.loads(json.dumps(state))
                                self.assertEqual(storage._sanitize_tank_state(state),0)
                            h=hass(status=status,vac=vac,area=str(area),intensity=intensity,extra={
                                'select.robot_mop_mode':_S(mode),'select.cleaning_mode':_S(clean_mode),
                                'sensor.completed':_S('2' if i>=12 else ('1' if i>=8 else '0'))})
                            state=tick.tick_device(h,device,state,now_ts=10_060_000+i*20_000)[0]
                            if i==9:
                                self.assertFalse(state['automatic_sessions'][0]['accounting_valid'])
                        rate=deep if change=='start' else standard
                        self.assertEqual(state['used_ml'],286+(rate or 0)+(deep or 0))

    def test_resuming_under_the_restored_settings_starts_a_separate_session(self):
        state=self._run_steps(self.RUN+[('charging','docked',20,'standard','standard','mop'),
                                        ('cleaning','cleaning',20,'standard','standard','mop'),
                                        ('cleaning','cleaning',26,'standard','standard','mop')], step_ms=30_000)
        first=state['automatic_sessions'][0]
        self.assertTrue(first['accounting_valid'])
        self.assertEqual(first['context']['settings']['mop_mode'],'deep_plus')
        self.assertEqual(state['session_context']['settings']['mop_mode'],'standard')

    def test_empty_is_visible_even_when_prior_consumption_was_incomplete(self):
        device=effective({},descriptor())
        result=sc.estimate_water_state(device,{**BASE,'accounting_incomplete':True,
            'water_empty_active':True,'water_anchor_kind':'empty','used_ml':3800},{})
        self.assertEqual(result['remaining_percent'],0)
        self.assertEqual(result['remaining_ml'],0)
        self.assertIsNone(result['used_ml'])
        self.assertEqual(result['state_reason'],'water_empty')

    def test_returning_restore_and_late_area_use_last_floor_rate(self):
        device=effective({},descriptor())
        device['cleaning_mode_entity']='select.cleaning_mode'
        state={**BASE,'last_area':0,'last_status':'charging'}
        steps=[('cleaning','cleaning',0,'deep','intense','mop'),
               ('cleaning','cleaning',10,'deep','intense','mop'),
               ('returning_home','returning',10,'deep','extreme','vac_and_mop'),
               ('returning_home','returning',10.2,'standard','extreme','vac_and_mop'),
               ('charging','docked',10.2,'standard','extreme','vac_and_mop')]
        for i,(status,vac,area,mode,intensity,clean_mode) in enumerate(steps):
            h=hass(status=status,vac=vac,area=area,intensity=intensity,
                   extra={'select.robot_mop_mode':_S(mode),'select.cleaning_mode':_S(clean_mode)})
            state=tick.tick_device(h,device,state,now_ts=10_060_000+i*15_000)[0]
        self.assertFalse(state.get('accounting_incomplete'))
        self.assertAlmostEqual(state['used_ml'],10.2*9*1.3,places=2)
        self.assertTrue(state['automatic_sessions'][0]['accounting_valid'])
        self.assertEqual(state['automatic_sessions'][0]['context']['settings']['water_level'],'intense')

    def test_mode_change_during_floor_exposure_is_charged_at_the_higher_rate(self):
        device=effective({},descriptor())
        state={**BASE,'last_area':0,'last_status':'charging'}
        used=[]
        for i,(area,mode) in enumerate([(0,'deep'),(10,'deep'),(11,'standard')]):
            state=tick.tick_device(hass(status='cleaning',vac='cleaning',area=area,intensity='intense',
                extra={'select.robot_mop_mode':_S(mode)}),device,state,now_ts=10_060_000+i*60_000)[0]
            used.append(state['used_ml'])
        deep_rate=used[1]/10
        self.assertFalse(state.get('accounting_incomplete',False))
        self.assertAlmostEqual(used[2]-used[1],deep_rate,places=1)  # deep > standard
        self.assertEqual(state['last_accounting_reason'],'setting_change_upper_bound')
        self.assertFalse(state['session_accounting_valid'])

    def test_shortage_does_not_manufacture_empty_from_incomplete(self):
        result=sc.estimate_water_state(effective({},descriptor()),{**BASE,
            'accounting_incomplete':True,'water_empty_active':True,
            'water_anchor_kind':'shortage','used_ml':3800},{})
        self.assertIsNone(result['remaining_percent'])
        self.assertEqual(result['state_reason'],'accounting_incomplete')

    def test_numeric_output_range_keeps_its_resolved_factor_at_dock(self):
        device=effective({},descriptor())
        device['mop_intensity_entity']='number.output'
        state={**BASE,'last_area':0,'last_status':'charging'}
        for i,(status,vac,area) in enumerate([('cleaning','cleaning',0),('cleaning','cleaning',1),('returning_home','returning',2)]):
            h=hass(status=status,vac=vac,area=area,extra={
                'select.robot_mop_mode':_S('deep'),
                'number.output':_S('10',{'min':1,'max':10,'step':1})})
            state=tick.tick_device(h,device,state,now_ts=10_060_000+i*60_000)[0]
        self.assertAlmostEqual(state['used_ml'],2*9*1.3,places=2)
        self.assertFalse(state.get('accounting_incomplete'))

    def test_verified_floor_profile_keeps_last_dose_after_default_restore(self):
        ctx=context()
        device={'vacuum_entity':'vacuum.robot','area_sensor':'sensor.robot_area',
            'mop_mode_entity':'select.robot_mop_mode','status_sensor':'sensor.robot_status',
            'consumption_context':ctx,'tracked_reservoir':'dock_clean',
            'calibration_scope':'floor_only','rate_signal':'mop_mode'}
        state={**BASE,'last_area':0,'last_status':'charging'}
        with patch.object(tick.consumption_profiles,'CONSUMPTION_SNAPSHOT',
                {'schema_version':2,'profiles':[profile()],'dataset_version':'test'}):
            for i,(status,vac,area,mode) in enumerate([('cleaning','cleaning',0,'confirmed'),
                    ('cleaning','cleaning',1,'confirmed'),('returning_home','returning',2,'standard')]):
                h=hass(status=status,vac=vac,area=area,extra={'select.robot_mop_mode':_S(mode)})
                state=tick.tick_device(h,device,state,now_ts=10_060_000+i*60_000)[0]
        self.assertEqual(state['used_ml'],20)
        self.assertFalse(state.get('accounting_incomplete'))
        self.assertEqual(state['last_accounting_evidence'],'verified_model')

    def test_closing_floor_dose_works_for_each_supported_rate_signal(self):
        for signal,rates in [('mop_mode',{'deep':9,'standard':6}),
                ('mop_intensity',{'high':9,'extreme':6}),
                ('cleaning_mode',{'mop':9,'vac_and_mop':6})]:
            with self.subTest(signal=signal):
                device=effective({},descriptor())
                device.update(rate_signal=signal,usage_ml_per_m2=rates,cleaning_mode_entity='select.cleaning_mode')
                state={**BASE,'last_area':0,'last_status':'charging'}
                for i,(status,vac,area,mode,intensity,clean_mode) in enumerate([
                        ('cleaning','cleaning',0,'deep','intense','mop'),
                        ('cleaning','cleaning',1,'deep','intense','mop'),
                        ('returning_home','returning',2,'standard','extreme','vac_and_mop')]):
                    h=hass(status=status,vac=vac,area=area,intensity=intensity,
                        extra={'select.robot_mop_mode':_S(mode),'select.cleaning_mode':_S(clean_mode)})
                    state=tick.tick_device(h,device,state,now_ts=10_060_000+i*60_000)[0]
                self.assertAlmostEqual(state['used_ml'],2*9*1.3,places=2)
                self.assertFalse(state.get('accounting_incomplete'))
