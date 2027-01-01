"""Public issue 26 contract, HA Core Ecovacs stable translation keys."""
from test_beta_runtime_path import _Hass, _S, discovery, effective, tick, sc
from vwmruntimepkg.health import robot_health


def test_discovery_and_tick_with_labelled_prior_and_no_buttons_as_completion():
    roles={'sensor.area':'stats_area','sensor.time':'stats_time','number.water_flow_level':'water_amount',
           'select.mode':'work_mode','number.passes':'clean_count','binary_sensor.mop':'water_mop_attached',
           'sensor.station':'station_state','button.wash':'station_action'}
    entries=[{'entity_id':'vacuum.test','platform':'ecovacs','device_id':'d','unique_id':'vac'}]
    entries += [{'entity_id':e,'platform':'ecovacs','device_id':'d','unique_id':e,'translation_key':key}
                for e,key in roles.items()]
    descriptor=discovery.discover_descriptors(entries,[{'id':'d','manufacturer':'Ecovacs',
        'model_id':'k2iwaq','sw_version':'1.103.0'}],{})[0]
    device=effective({},descriptor)
    for key, entity in [('area_sensor','sensor.area'),('duration_sensor','sensor.time'),
                        ('mop_intensity_entity','number.water_flow_level'),('cleaning_mode_entity','select.mode'),
                        ('passes_entity','number.passes'),('mop_attached_sensor','binary_sensor.mop'),
                        ('dock_status_sensor','sensor.station')]:
        assert device.get(key)==entity
    assert not device.get('wash_completed_sensor')
    values={'vacuum.test':_S('cleaning'), 'sensor.area':_S('0',{'unit_of_measurement':'m²'}),
            'sensor.time':_S('0',{'unit_of_measurement':'min'}),
            # Range as reported in issue 26 (min 0, max 50): 23 is the middle band.
            'number.water_flow_level':_S('23',{'min':0,'max':50}),
            'select.mode':_S('mop'), 'number.passes':_S('1'), 'binary_sensor.mop':_S('on'),
            'sensor.station':_S('idle'), 'button.wash':_S('unknown')}
    def step(state,ts,**changes):
        for key,value in changes.items():
            if key=='sensor.area': values[key]=_S(str(value),{'unit_of_measurement':'m²'})
            elif key=='sensor.time': values[key]=_S(str(value),{'unit_of_measurement':'min'})
            elif key=='number.water_flow_level': values[key]=_S(str(value),{'min':0,'max':50})
            else: values[key]=_S(str(value))
        return tick.tick_device(_Hass(values),device,state,now_ts=ts)[0]
    state=step({"used_ml":0},60000)
    assert state.get('session_start_ts')
    state=step(state,120000,**{'sensor.area':3,'sensor.time':2})
    # Labelled roller prior: 3 m² x 10 ml/m² x medium band (1.0).
    assert device['estimate_basis']=='class_prior'
    assert state['last_area']==3 and state['used_ml']==30
    assert state.get('missing_usage_rate_reason') is None
    assert not state.get('split_session_observation',{}).get('valid')
    state=step(state,150000,**{'vacuum.test':'docked','sensor.station':'emptying_dustbin'})
    assert not state.get('wash_sequence_active') and state['used_ml']==30
    state=step(state,180000,**{'sensor.station':'washing_mop'})
    # The station-reported wash is charged once at the labelled roller dose.
    assert state['wash_sequence_active'] and state['used_ml']==230
    assert not state.get('verified_wash_active')
    state=step(state,240000,**{'sensor.station':'drying_mop','button.wash':'pressed'})
    # Drying and a pressed button are not a second wash.
    assert state['used_ml']==230 and state.get('last_wash_charged_ml')==200
    report=robot_health(device,device,state,sc.estimate_water_state(device,state,{}))
    checks={x['id'] for x in report['checks']}
    assert {'split_wash_completion_missing','split_water_measurement_missing'} <= checks
    measured={**device, 'wash_completed_sensor':'sensor.counter', 'water_volume_sensor':'sensor.volume',
              'water_volume_reservoir':'dock_clean'}
    checks={x['id'] for x in robot_health(measured,measured,state,sc.estimate_water_state(measured,state,{}))['checks']}
    assert not {'split_wash_completion_missing','split_water_measurement_missing'} & checks
    # A selected output is not wet evidence in a dry or sequential programme.
    assert not tick._is_mop_active('vacuum',None,True,None,mop_intensity='23',require_evidence=True)
    assert not tick._is_mop_active('mop_after_vacuum',None,True,None,mop_intensity='23',require_evidence=True)
    assert tick._is_mop_active('mop',None,True,None,mop_intensity='50',require_evidence=True)
    assert tick._is_mop_active('vacuum_and_mop',None,True,None,mop_intensity='23',require_evidence=True)
    dry=step({"used_ml":0},300000,**{'vacuum.test':'cleaning','select.mode':'vacuum','sensor.area':0,'sensor.station':'idle'})
    dry=step(dry,360000,**{'sensor.area':3})
    assert dry['used_ml']==0 and dry.get('missing_usage_rate_reason') is None


def test_ecovacs_sequential_mode_is_estimated_and_never_a_measurement():
    roles = {'sensor.area': 'stats_area', 'sensor.time': 'stats_time',
             'number.flow': 'water_amount', 'select.mode': 'work_mode',
             'binary_sensor.mop': 'water_mop_attached', 'sensor.station': 'station_state'}
    entities = [{'entity_id': 'vacuum.test', 'platform': 'ecovacs', 'device_id': 'd', 'unique_id': 'vac'}]
    entities += [{'entity_id': e, 'platform': 'ecovacs', 'device_id': 'd', 'unique_id': e,
                  'translation_key': key} for e, key in roles.items()]
    desc = discovery.discover_descriptors(entities, [{'id': 'd', 'manufacturer': 'Ecovacs',
        'model_id': 'k2iwaq'}], {})[0]
    device = {**effective({}, desc), 'usage_ml_per_m2': {'default': 10}, 'calibration_scope': 'floor_only'}
    values = {'vacuum.test': _S('cleaning'), 'sensor.area': _S('0', {'unit_of_measurement': 'm²'}),
              'sensor.time': _S('0', {'unit_of_measurement': 'min'}),
              'number.flow': _S('20', {'min': 0, 'max': 50}), 'select.mode': _S('mop_after_vacuum'),
              'binary_sensor.mop': _S('on'), 'sensor.station': _S('idle')}
    initial = {'used_ml': 0, 'initialized': True, 'last_area': 0, 'last_status': 'charging',
               'last_tick_ts': 60_000, 'last_reset_ts': 60_000, 'cycle_full_confirmed': True}
    def run(mode):
        values['select.mode'] = _S(mode)
        values['sensor.area'] = _S('0', {'unit_of_measurement': 'm²'})
        state, _ = tick.tick_device(_Hass(values), device, initial, now_ts=120_000)
        values['sensor.area'] = _S('2', {'unit_of_measurement': 'm²'})
        values['sensor.time'] = _S('1', {'unit_of_measurement': 'min'})
        state = tick.tick_device(_Hass(values), device, state, now_ts=180_000)[0]
        if mode == 'mop_after_vacuum':
            # 5.17.0: held until the phase is known; the station drying the mop ends the run.
            assert state['used_ml'] == 0
            values['vacuum.test'], values['sensor.station'] = _S('docked'), _S('drying_mop')
            state = tick.tick_device(_Hass(values), device, state, now_ts=240_000)[0]
            values['vacuum.test'], values['sensor.station'] = _S('cleaning'), _S('idle')
        return state
    sequential = run('mop_after_vacuum')
    # 5.16.1 (#26): a labelled estimate, 2 m2 x 10 ml/m2; never a learning sample.
    assert sequential['used_ml'] == 20
    assert not sequential.get('accounting_incomplete')
    assert not sequential['session_accounting_valid']
    assert sequential['cycle_sequential_estimate']
    assert sc.estimate_water_state(device, sequential)['remaining_ml'] == 3980
    for mode in ('mop', 'vacuum_and_mop'):
        result = run(mode)
        assert not result.get('accounting_incomplete', False)
        assert result['used_ml'] == 20
    # A physical reservoir reading remains authoritative despite unknown floor phase.
    measured_device = {**device, 'water_volume_sensor': 'sensor.actual_volume',
                       'water_volume_reservoir': 'dock_clean', 'tracked_reservoir': 'dock_clean',
                       'tracked_capacity_ml': 4000}
    values['select.mode'] = _S('mop_after_vacuum')
    values['sensor.actual_volume'] = _S('3500', {'unit_of_measurement': 'ml'})
    measured, _ = tick.tick_device(_Hass(values), measured_device, initial, now_ts=120_000)
    assert sc.estimate_water_state(measured_device, measured)['remaining_ml'] == 3500
    # A separately observed station wash remains chargeable with an explicit dose.
    wash_device = {**device, 'wash_volume_ml': 150, 'tracked_reservoir': 'dock_clean'}
    values['sensor.station'] = _S('idle')
    wash, _ = tick.tick_device(_Hass(values), wash_device, initial, now_ts=120_000)
    values['sensor.station'] = _S('washing_mop')
    wash, _ = tick.tick_device(_Hass(values), wash_device, wash, now_ts=180_000)
    assert wash['last_wash_charged_ml'] == 150
    # 5.17.0: the wash once; the 2 m2 before it are held as the likely vacuum
    # phase (dropped if the robot returns to the floor, charged if the run ends).
    assert wash['used_ml'] == 150
    assert wash['sequential_phase']['pending_ml'] == 20
    assert wash['sequential_phase']['candidate'] is True


def test_flow_level_without_a_published_range_is_not_guessed():
    entries=[{'entity_id':'vacuum.t','platform':'ecovacs','device_id':'d','unique_id':'vac'},
             {'entity_id':'sensor.area','platform':'ecovacs','device_id':'d','unique_id':'a','translation_key':'stats_area'},
             {'entity_id':'number.flow','platform':'ecovacs','device_id':'d','unique_id':'f','translation_key':'water_amount'},
             {'entity_id':'select.mode','platform':'ecovacs','device_id':'d','unique_id':'m','translation_key':'work_mode'}]
    device=effective({},discovery.discover_descriptors(entries,[{'id':'d','manufacturer':'Ecovacs','model_id':'k2iwaq'}],{})[0])
    values={'vacuum.t':_S('cleaning'),'sensor.area':_S('0',{'unit_of_measurement':'m²'}),
            'number.flow':_S('23'),'select.mode':_S('mop')}
    state=tick.tick_device(_Hass(values),device,{"used_ml":0},now_ts=60000)[0]
    values['sensor.area']=_S('3',{'unit_of_measurement':'m²'})
    state=tick.tick_device(_Hass(values),device,state,now_ts=120000)[0]
    # Stage 2 Package C: on a labelled estimate, an unmapped flow level keeps
    # counting with multiplier 1.0, explicit diagnostics and a wider band.
    assert not state.get('accounting_incomplete', False)
    assert state['used_ml']>0
    assert state['intensity_unmapped']=='23'
    assert state['cycle_degraded_setting'] is True
