"""Issue #48: identity and native phase/wash contract (synthetic, not hardware QA)."""
from test_beta_runtime_path import discovery, effective, _S
from test_issue32_task_start_sequence import IDLE, KEYS, Robot


# Same registry keys as the existing issue #32 reporter fixture. The smaller
# binding set deliberately omits optional controls; a missing bound control is
# still a different and unresolved scenario.
ROLES = {e: k for e, k in KEYS.items() if k in {
    "state", "cleaned_area", "cleaning_time", "mop_pad", "self_wash_base_status",
    "cleaning_mode", "error",
}}


def descriptor(model="dreame.vacuum.r2579h"):
    records = [dict(entity_id="vacuum.saubi", platform="dreame_vacuum", device_id="d1", unique_id="saubi")]
    records += [dict(entity_id=e, platform="dreame_vacuum", device_id="d1", translation_key=k,
                     unique_id="saubi_" + k) for e, k in ROLES.items()]
    return discovery.discover_descriptors(records, [dict(id="d1", manufacturer="Dreametech™", model=model)],
                                          {e: {"state": "on", "attributes": {}} for e in ROLES})[0]


def test_exact_ae_identity_and_existing_labelled_class_prior():
    for suffix in ("r2579a", "r2579h", "r500za", "r500zh"):
        dev = effective({}, descriptor("dreame.vacuum." + suffix))
        assert dev["profile_key"] == "dreame_l40_ultra_ae"
        assert dev["tracked_capacity_ml"] == 4500
        assert dev["reservoirs_ml"]["dock_dirty"] == 4000
        assert dev["reservoirs_ml"]["robot_clean"] is None
        assert dev["estimate_basis"] == "class_prior"
        assert dev["mop_system"] == "rotating_pads"
        assert dev["accounting_evidence"] == "labeled_estimate"
        assert dev["uncertainty_percent"] == 50
    for suffix in ("r2579c", "r2579k", "r500zc", "r500zk", "r2579", "r2579x"):
        assert descriptor("dreame.vacuum." + suffix)["profile_key"] != "dreame_l40_ultra_ae"


def robot(mode):
    dev = effective({}, descriptor())
    # Synthetic coefficient distinct from the existing documented class prior;
    # this test is about the state contract, not model accuracy.
    dev.update(usage_ml_per_m2={"default": 10}, wash_volume_ml=120,
               calibration_scope="floor_only", tracked_capacity_ml=4500)
    r = Robot(dev)
    r.values["select.saubi_cleaning_mode"] = _S(mode)
    r.values["sensor.saubi_cleaned_area"] = _S("0", IDLE["sensor.saubi_cleaned_area"][1])
    return r.refilled_at_dock()


def test_actual_sweeping_wins_over_global_mop_setting():
    r = robot("sweeping_and_mopping")
    r.tick(vacuum__saubi="cleaning", sensor__saubi_state="sweeping")
    r.clean(("1", "3", "5"))
    assert r.state["used_ml"] == 0


def test_actual_mopping_wins_over_stale_global_vacuum_setting():
    r = robot("sweeping")
    r.tick(vacuum__saubi="cleaning", sensor__saubi_state="mopping")
    r.clean(("1", "3", "5"))
    assert r.state["used_ml"] == 50
    # The selected dry mode does not describe this run. Don't train a
    # setting-specific model on it or author a label saying it does.
    assert not r.state.get("session_accounting_valid", False)
    assert r.state["last_consumption_context"]["settings"]["cleaning_mode"] == "sweeping"


def test_actual_profile_dry_reset_to_wet_and_distinct_wash_sequences():
    r = Robot(effective({}, descriptor()))
    r.values["select.saubi_cleaning_mode"] = _S("mopping_after_sweeping")
    r.values["sensor.saubi_cleaned_area"] = _S("0", IDLE["sensor.saubi_cleaned_area"][1])
    r.refilled_at_dock()
    r.tick(vacuum__saubi="cleaning", sensor__saubi_state="sweeping")
    r.clean(("1", "3", "5"))
    assert r.state["used_ml"] == 0
    # An observed wash, then refilling the robot, then the same wash must
    # count once even when the generic vacuum state still reports cleaning.
    r.tick(sensor__saubi_state="returning_to_wash", sensor__saubi_self_wash_base_status="idle")
    assert r.state["used_ml"] == 0
    r.tick(sensor__saubi_state="washing", sensor__saubi_self_wash_base_status="washing")
    first = r.state["used_ml"]
    assert first > 0
    r.tick(dt=100_000, sensor__saubi_state="clean_add_water", sensor__saubi_self_wash_base_status="clean_add_water")
    r.tick(sensor__saubi_state="washing", sensor__saubi_self_wash_base_status="washing")
    assert r.state["used_ml"] == first
    # Wet floor counter restarts and grows: only this exposure is mopped.
    r.tick(sensor__saubi_state="mopping", sensor__saubi_cleaned_area="0", sensor__saubi_self_wash_base_status="idle")
    r.clean(("1", "2", "3"))
    assert r.state["used_ml"] > first
    assert r.state["last_accounting_evidence"] == "labeled_estimate"
    before = r.state["used_ml"]
    r.tick(sensor__saubi_state="washing", sensor__saubi_self_wash_base_status="washing")
    assert r.state["used_ml"] > before


def test_phase_boundary_with_positive_area_growth_is_not_proven_wet():
    r = robot("mopping_after_sweeping")
    r.tick(vacuum__saubi="cleaning", sensor__saubi_state="sweeping")
    r.clean(("1", "3", "5"))
    r.tick(sensor__saubi_state="mopping", sensor__saubi_cleaned_area="6")
    # On LABELED_ESTIMATE, charge the ambiguous boundary interval at the higher
    # wet rate, widen the uncertainty spread, keep the level known, and exclude
    # the run from strict session accounting / calibration.
    assert r.state["used_ml"] == 10
    assert not r.state.get("accounting_incomplete", False)
    assert r.state["cycle_crossing_spread_ml"] == 10
    assert not r.state.get("session_accounting_valid", False)
    r.clean(("7", "8"))
    assert r.state["used_ml"] == 30

    # User-configured rate uses the same conservative bound without making
    # the ambiguous interval a valid calibration sample.
    strict_dev = effective({}, descriptor())
    strict_dev.update(
        usage_ml_per_m2={"default": 10},
        wash_volume_ml=120,
        calibration_scope="floor_only",
        tracked_capacity_ml=4500,
        accounting_evidence="user_calibration",
    )
    sr = Robot(strict_dev)
    sr.values["select.saubi_cleaning_mode"] = _S("mopping_after_sweeping")
    sr.values["sensor.saubi_cleaned_area"] = _S("0", IDLE["sensor.saubi_cleaned_area"][1])
    sr.refilled_at_dock()
    sr.tick(vacuum__saubi="cleaning", sensor__saubi_state="sweeping")
    sr.clean(("1", "3", "5"))
    sr.tick(sensor__saubi_state="mopping", sensor__saubi_cleaned_area="6")
    assert sr.state["used_ml"] == 10
    assert sr.state["cycle_crossing_spread_ml"] == 10
    assert not sr.state.get("accounting_incomplete", False)
    assert not sr.state.get("session_accounting_valid", False)
