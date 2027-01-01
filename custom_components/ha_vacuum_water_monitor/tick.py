"""Server-side water accounting for Vacuum Water Monitor."""

from __future__ import annotations

from datetime import datetime, timezone
import math
from copy import deepcopy
import hashlib
import json
import re
from typing import Any
import unicodedata
import uuid

from homeassistant.core import HomeAssistant

from .sensor_calculations import apply_custom_calibration
from .integration_adapters import CONTEXT_SETTING_ROLES
from .context_identity import canonical_context
from .storage import VacuumWaterStorage
from .profiles import resolve_consumption_profile, CONSUMPTION_SETTINGS, _compatible_context, _valid_consumption_record
from . import profiles as consumption_profiles
from . import accounting_v2
from . import dirty_tank
from . import dreame_shortcut
from . import estimation
from . import nominal_time_learning, phase_detection, physical_learning, split_observation
from .const import VERSION

# Persisted lock evidence is not proof of continuity across a process restart.
_DREAME_PROCESS_EPOCH = uuid.uuid4().hex

_OBSERVED_WASH_ROLES = ("wash_mode_entity", "wash_frequency_entity", "wash_area_threshold_entity",
                        "wash_time_threshold_entity", "wash_temperature_entity")
_DREAME_MOP_CONTROLS = frozenset({"context_wetness_level_entity", "context_mop_temperature_entity",
                                  "context_mop_pressure_entity", "mop_intensity_entity"})
# The numeric threshold that belongs to each Dreame mop-wash frequency type.
_DREAME_WASH_THRESHOLDS = {"by_area": "wash_area_threshold", "by_time": "wash_time_threshold",
                           "by_room": None, "intelligent": None}
from .refill import USER_REFILL_DEDUPE_SECONDS, apply_refill, confirm_same_refill, FULL_CONFIRMATION_SOURCES, anchor_scope_matches

MOP_WASH_STATES = {
    "washing",
    "washing_the_mop",
    "washing_the_mop_2",
    "clean_mop_cleaning",
    "segment_clean_mop_cleaning",
    "zoned_clean_mop_cleaning",
    "lavage_de_la_serpillere",
    "lavage_des_serpilleres",
    "mop_washing",
    "washing_mop",
}
# Dock state vocabularies are not interchangeable with a robot's activity
# state.  In particular, generic ``cleaning`` can describe station self-care,
# dust emptying, or another maintenance task.  Count only explicit mop-wash
# states that are already part of the canonical wash contract above.
DOCK_WASH_STATES = frozenset(MOP_WASH_STATES)

AREA_MIN_DELTA = 0.1
# A mop-wash sequence can pass through non-wash transit states (docking,
# returning_home) between going_to_wash_the_mop and washing_the_mop.  It ends
# when the robot resumes cleaning or after this quiet period.
WASH_SEQUENCE_GAP_SECONDS = 240
# Area change across an observation gap below this is counter noise, not a session.
GAP_AREA_TOLERANCE_M2 = 0.5
_PASS_REASONS_KEY = "_pass_reasons"
_PASS_EXPOSURE_LOST_KEY = "_pass_exposure_lost"
_EVIDENCE_CLEAN_TANK_REMOVED = "clean_tank_removed"
# Dock tank boxes are polled (about every 30 s) while lid sensors push: a box
# change can be reported shortly before the lid opens or after it closes.
_LID_TANK_LEAD_MS = 120_000
_LID_TANK_SETTLE_MS = 150_000
# Longer than this "on" is an empty-water alarm rather than a tank refilled at the tap.
_LID_TANK_OUT_MAX_MS = 30 * 60_000
# A dock clean-water box held "on" this long with the tank in place is an empty
# tank (Roborock reports it without a dock error). With a lid sensor a removal
# is seen directly, so a short settle suffices; without one the "on" must
# outlast any refill at the tap.
_CLEAN_BOX_EMPTY_WITH_LID_MS = 5 * 60_000
_CLEAN_BOX_EMPTY_WITHOUT_LID_MS = _LID_TANK_OUT_MAX_MS
# A confirmed cycle watched by refill signals may overshoot nominal capacity by
# this much before it is treated as an unreported top-up.
OVER_CAPACITY_OBSERVED_TOLERANCE = 0.15
_PASS_FIRST_SOURCE_KEY = "_pass_first_source"
_PASS_AREA_OBSERVATION_KEY = "_pass_area_observation"
# 5.17.0 sequential phase: the mode of this pass's water and where its floor
# water goes while the vacuum/mop phase is undetermined (see phase_detection).
_PASS_RUN_MODE_KEY = "_pass_run_mode"
_PASS_SEQ_BUCKET_KEY = "_pass_sequential_bucket"
# 5.17.0: the setting features of this pass's charges and the scale applied to
# them, so each tank knows its uncalibrated water per setting value.
_PASS_FEATURES_KEY = "_pass_setting_features"
_PASS_FACTOR_KEY = "_pass_applied_factor"
_PASS_SETTINGS_KEY = "_pass_allowlisted_settings"
_PASS_BASE_RATE_KEY = "_pass_base_rate_ml_per_m2"
_FLOOR_ACTIONS = frozenset({"floor_mopping", "whole_cycle"})
# A vacuum-then-mop run is settled this long after the robot stopped cleaning
# and washing: a dock visit for the mop wash between the phases is shorter.
PHASE_RESOLVE_IDLE_SECONDS = 600
# Reasons that prove water was dispensed without an applicable rate.
_MISSING_RATE_REASONS = frozenset({"missing_area_rate", "missing_time_rate", "missing_intensity_factor"})
# Reasons that only mean an exposure baseline was lost; they make the balance
# incomplete only when water could have been dispensed in that interval.
_GAP_REASONS = frozenset({"area_gap", "active_time_gap", "area_reset", "area_anomaly"})
_DOCK_OK_STATES = frozenset({"ok", "none", "no_error", "no_error_detected"})
_SESSION_END_STATES = frozenset({"docked", "idle", "charging", "completed", "charging_complete",
                                  "charging_completed", "sleeping", "standby"})
# A task flag can stay on while the robot waits off the dock (paused, stuck,
# stopped from the app). After this long without activity the run is recorded
# as finished; a new run starts only when the robot really cleans again.
SESSION_IDLE_CLOSE_SECONDS = 20 * 60
_IDLE_OFF_DOCK_STATES = frozenset({"idle", "paused", "pause", "stopped", "error"})
# Changing any of these makes a learned device scale meaningless.
_CALIBRATION_IDENTITY_KEYS = (
    "profile_key", "model_id", "integration_adapter", "tracked_reservoir", "tracked_capacity_ml",
    "rate_signal", "usage_ml_per_m2", "usage_ml_per_active_minute", "wash_volume_ml",
    "calibration_scope",
)
DEFAULT_AREA_ANOMALY_CEILING_M2 = 25
RESET_COOLDOWN_SEC = 60
# An observation gap this short, with the same mop settings on both sides and a
# continuous cumulative area counter, is bridged instead of invalidating the tank.
BRIDGE_GAP_MAX_SECONDS = 300
AREA_COUNTER_JITTER_M2 = 0.05
# A gap longer than a mop wash sequence is bridged only when the cleaned area
# kept pace with the robot's recent cleaning rate, so a hidden wash (no area,
# 150 ml of water) is not silently skipped.
BRIDGE_UNCHECKED_SECONDS = 60
BRIDGE_MIN_AREA_PACE = 0.8
AREA_RATE_SMOOTHING = 0.3
# An empty error first seen this soon after a refill the user reported is the
# error that preceded that refill, not a tank emptied in minutes.
REFILL_ACK_WINDOW_SECONDS = 600
# A failed wash remains an uncertain dose; no measured fraction is available.
MAX_ACTIVE_INTERVAL_SECONDS = 180
# A setting change during a run splits one counter interval between two rates.
# That interval is charged at the higher rate. A tank whose crossings leave more
# than this share of its counted water unresolved is not used for calibration.
SETTING_CROSSING_CALIBRATION_FRACTION = 0.05
# These bindings measure the exposure; a crossing is bounded only if they match.
_CROSSING_BINDING_KEYS = (
    "area_sensor", "area_attribute", "duration_sensor", "duration_attribute", "mopped_distance_sensor",
    "tracked_reservoir", "profile_key", "model_id", "integration_adapter", "water_volume_sensor",
    "calibration_scope", "cleaning_mode_entity", "mop_mode_entity", "mop_intensity_entity",
    "mop_intensity_attribute", "mop_attached_sensor", "mop_attached_attribute", "water_box_attached_sensor",
    "water_box_attached_attribute", "water_box_detached_sensor", "linked_mode_source",
)
# Bound rate controls; each must have a reading on both sides of a crossing.
_CROSSING_SETTING_ROLES = (("cleaning_mode", ("cleaning_mode_entity",)),
                           ("mop_mode", ("mop_mode_entity",)),
                           ("mop_intensity", ("mop_intensity_entity", "mop_intensity_attribute")))
WATER_ANCHOR_CONFIRMATION_SECONDS = 60
DEFAULT_LOW_WATER_REMAINING_PERCENT = 10
MIN_CALIBRATION_USAGE_FRACTION = 0.05
MIN_SHORTAGE_ANCHOR_USAGE_FRACTION = 0.25
MIN_CALIBRATION_FACTOR = 0.25
MAX_CALIBRATION_FACTOR = 4.0

_ACTIVE_CLEANING_STATES = {
    "auto_cleaning",
    "cleaning",
    "clean_mop_mopping",
    "running",
    "part_cleaning",
    "robot_status_mopping",
    "segment_mopping",
    "segment_clean_mop_mopping",
    "sweeping",
    "sweeping_and_mopping",
    "mopping",
    "spot_cleaning",
    "vacuuming",
    "vacuum_and_mop",
    "auto_vacuum_and_mop",
    "segment_cleaning",
    "zone_cleaning",
    "zone_mopping",
    "zoned_cleaning",
    "zoned_mopping",
    "zoned_clean_mop_mopping",
    "room_cleaning",
    "mop_cleaning",
}
# Explicit current-phase statuses (Dreame state, Roborock status). In a
# sequential plan ("vacuum then mop") only these say which phase runs.
_MOP_PHASE_STATES = {
    "mopping",
    "zone_mopping",
    "zoned_mopping",
    "segment_mopping",
    "robot_status_mopping",
    "clean_mop_mopping",
    "segment_clean_mop_mopping",
    "zoned_clean_mop_mopping",
    "mop_cleaning",
}
_DRY_PHASE_STATES = {"sweeping", "vacuuming"}
_MOP_DISABLED_MODES = {
    "off",
    "vacuum",
    "vacuum_only",
    "auto_vacuum_only",
    "sweep",
    "sweep_only",
    "sweeping",
    "dry",
}

# Water-output levels that mean no water is dispensed.  MIoT models publish
# this as an enum ("Close" on several Xiaomi devices) or as level 0.
_MOP_INTENSITY_OFF = {
    "off",
    "0",
    "none",
    "close",
    "closed",
    "no_water",
}

# Documented level tokens that positively mean water is being dispensed.  An
# unrecognized token is never read as evidence: ``ha_xiaomi_home`` renders enum
# options from localized MIoT descriptions, so matching arbitrary text would
# turn a translated "off" into "mopping".
_MOP_INTENSITY_ON = {
    "low",
    "mild",
    "light",
    "medium",
    "moderate",
    "standard",
    "normal",
    "high",
    "intense",
    "strong",
    "max",
    "maximum",
    "ultrahigh",
    "ultra_high",
    "custom",
}


def _intensity_water_state(value: str | None) -> bool | None:
    """Return True when a level dispenses water, False for off, None if unknown.

    Numeric levels are authoritative; ``_normalized_signal`` turns ``0.0`` into
    ``0_0``, so the decimal form is restored before parsing.
    """
    if value is None or value == "":
        return None
    numeric = _float_or_none(value.replace("_", ".") if "_" in value else value)
    if numeric is not None:
        return numeric > 0
    if value in _MOP_INTENSITY_OFF:
        return False
    if value in _MOP_INTENSITY_ON:
        return True
    return None


async def async_tick_water_state(
    hass: HomeAssistant,
    storage: VacuumWaterStorage,
    *,
    vacuum_entities: set[str] | None = None,
    delay_save_seconds: float | None = None,
    on_devices: Any = None,
) -> dict[str, dict[str, Any]]:
    """Tick known vacuums (all, or the given ones) and persist changed states."""
    stored = await storage.async_get_state()
    devices = _devices_to_tick(hass, stored["settings"], stored["tank_states"], stored)
    if callable(on_devices):
        on_devices(devices)
    previous = stored["tank_states"]
    changed: dict[str, dict[str, Any]] = {}
    expected_reset_ts: dict[str, Any] = {}
    expected_action_seq: dict[str, Any] = {}
    substantive = False

    for device in devices:
        vacuum_entity = device.get("vacuum_entity")
        if not vacuum_entity:
            continue
        if vacuum_entities is not None and vacuum_entity not in vacuum_entities:
            continue
        # Respect user's pre-existing DIY automations: if the device config
        # points at a DIY counter or remaining sensor, the user owns accounting. Skip our
        # tick even when that helper is temporarily unavailable.
        if _has_user_priv_helpers(hass, device):
            continue
        state = VacuumWaterStorage.default_tank_state()
        state.update(previous.get(vacuum_entity) or {})
        expected_reset_ts[vacuum_entity] = state.get("last_reset_ts")
        expected_action_seq[vacuum_entity] = dirty_tank.action_seq(state)
        before = deepcopy(state)
        new_state, dirty = tick_device(hass, device, state)
        if dirty:
            changed[vacuum_entity] = new_state
            if not _only_tick_timestamp_changed(before, new_state):
                substantive = True

    if not changed:
        return changed
    # A refill recorded by this pass (button, lid, dock) is written at once.
    refilled = any(state.get("last_reset_ts") != expected_reset_ts.get(vacuum) for vacuum, state in changed.items())
    # Keep heartbeat and its process-local split baseline in memory instead of
    # rewriting the whole Store every minute.
    written = await storage.async_set_tank_states(
        changed, expected_reset_ts=expected_reset_ts, delay_seconds=None if refilled else delay_save_seconds,
        persist=substantive or refilled, expected_action_seq=expected_action_seq)
    return written if isinstance(written, dict) else changed


def _set_used_at_anchor(state: dict[str, Any], target: float) -> None:
    """Close the tank at its anchor without charging the correction to the run.

    The difference between the prediction and the anchor is the estimate's error
    over the whole tank, not water used by the open session, so the session's
    start offset moves by the same amount.
    """
    before = _number(state.get("used_ml"), 0)
    state["used_ml"] = round(target, 2)
    if state.get("session_start_ts"):
        state["session_start_used_ml"] = round(
            _number(state.get("session_start_used_ml"), 0) + (state["used_ml"] - before), 2)


def _record_setting_water(state, amount, scaled):
    """The tank's water by setting group for the 5.17.0 setting model.

    Water charged at the model's scale is kept uncalibrated per set of setting
    values (a change mid-tank opens a second group); everything else (a measured
    volume, a profile dose, a forced rate, the vacuum-then-mop mode) is fixed.
    """
    reset_ts = state.get("last_reset_ts") or 0
    cycle = state.get("cycle_setting_ml")
    cycle = (deepcopy(cycle) if isinstance(cycle, dict) and cycle.get("reset_ts") == reset_ts
             and isinstance(cycle.get("groups"), dict) else {"reset_ts": reset_ts, "groups": {}, "fixed": 0.0})
    features = state.get(_PASS_FEATURES_KEY)
    applied = _positive_number(state.get(_PASS_FACTOR_KEY))
    if scaled is not False and applied and isinstance(features, list) and state.get(_PASS_RUN_MODE_KEY) != "sequential":
        key = "|".join(features)
        cycle["groups"][key] = round(_number(cycle["groups"].get(key), 0) + amount / applied, 3)
    else:
        cycle["fixed"] = round(_number(cycle.get("fixed"), 0) + amount, 2)
    state["cycle_setting_ml"] = cycle


def _dock_telemetry_holder(state: dict[str, Any]) -> dict[str, Any]:
    reset_ts = state.get("last_reset_ts") or 0
    holder = state.get("cycle_dock_telemetry")
    if isinstance(holder, dict) and holder.get("reset_ts") == reset_ts:
        return holder
    return {
        "reset_ts": reset_ts,
        "wash_count_completed": 0,
        "wash_count_failed": 0,
        "assumed_wash_ml": 0.0,
        "measured_water_ml": 0.0,
        "other_dock_water_ml": 0.0,
    }


def _record_setting_bucket(state, amount, action, source, evidence, exposure, scaled):
    """Track allowlisted settings combos, washes, and measured/other water per tank (J2/L1/L3/L4)."""
    reset_ts = state.get("last_reset_ts") or 0
    tel = _dock_telemetry_holder(state)
    is_measured = source == "real_sensor" or evidence == "measured_volume"
    if action == "mop_wash":
        if is_measured:
            tel["measured_water_ml"] = round(float(tel.get("measured_water_ml") or 0.0) + float(amount), 2)
        else:
            tel["assumed_wash_ml"] = round(float(tel.get("assumed_wash_ml") or 0.0) + float(amount), 2)
        tel["wash_count_completed"] = int(tel.get("wash_count_completed") or 0) + 1
        state["cycle_dock_telemetry"] = tel
    elif is_measured:
        tel["measured_water_ml"] = round(float(tel.get("measured_water_ml") or 0.0) + float(amount), 2)
        state["cycle_dock_telemetry"] = tel
    elif action not in {"floor_mopping", "whole_cycle"}:
        tel["other_dock_water_ml"] = round(float(tel.get("other_dock_water_ml") or 0.0) + float(amount), 2)
        state["cycle_dock_telemetry"] = tel

    raw_settings = state.get(_PASS_SETTINGS_KEY)
    if not isinstance(raw_settings, dict):
        return
    if action not in {"floor_mopping", "mop_wash", "whole_cycle", "reservoir_draw"}:
        return
    holder = state.get("cycle_setting_buckets")
    holder = (deepcopy(holder) if isinstance(holder, dict) and holder.get("reset_ts") == reset_ts
              and isinstance(holder.get("combos"), dict) else {"reset_ts": reset_ts, "combos": {}})
    axes = (
        "cleaning_mode", "passes", "route", "wash_frequency", "wash_mode",
        "wash_temperature", "water_level", "suction_level", "carpet_policy",
        "task_scope", "adaptive_mode", "detergent_mode",
        "wash_area_threshold_m2", "wash_time_threshold_min",
    )
    combo = {k: (str(raw_settings[k]).strip().lower().replace(" ", "_") if raw_settings.get(k) is not None else None)
             for k in axes}
    combo_key = "|".join(f"{k}={combo[k] or ''}" for k in axes)
    # M1: attach mop washes to the last active floor-mopping combo of this tank
    # so transient wash statuses/fan speeds never split a pure tank into mixed.
    # Pre-wash before the first floor_mopping is buffered and folded into the first floor combo.
    if action == "mop_wash":
        last_floor_key = holder.get("last_floor_combo_key")
        if isinstance(last_floor_key, str) and isinstance(holder["combos"].get(last_floor_key), dict):
            combo_key = last_floor_key
        elif not is_measured:
            pw = dict(holder.get("pending_pre_wash") or {})
            pw["wash_count_completed"] = int(pw.get("wash_count_completed") or 0) + 1
            pw["assumed_wash_ml"] = round(float(pw.get("assumed_wash_ml") or 0.0) + float(amount), 2)
            holder["pending_pre_wash"] = pw
            state["cycle_setting_buckets"] = holder
            return
    rec = holder["combos"].get(combo_key)
    if not isinstance(rec, dict):
        rec = {
            "settings": combo,
            "area_m2": 0.0,
            "duration_min": 0.0,
            "water_ml": 0.0,
            "assumed_floor_ml": 0.0,
            "assumed_wash_ml": 0.0,
            "measured_water_ml": 0.0,
            "wash_count_completed": 0,
            "wash_count_failed": 0,
            "session_ids": [],
            "base_rate_ml_per_m2": None,
            "measurement_source": None,
            "run_mode": None,
        }
    if isinstance(exposure, dict):
        area_m2 = _positive_number(exposure.get("area_m2"))
        if area_m2 is not None:
            rec["area_m2"] = round(float(rec.get("area_m2") or 0.0) + area_m2, 3)
        dur_min = _positive_number(exposure.get("active_minutes"))
        if dur_min is not None:
            rec["duration_min"] = round(float(rec.get("duration_min") or 0.0) + dur_min, 3)
    sess_id = state.get("session_start_ts")
    if sess_id and isinstance(rec.get("session_ids"), list) and sess_id not in rec["session_ids"] and len(rec["session_ids"]) < 200:
        rec["session_ids"].append(sess_id)
    if is_measured:
        rec["measured_water_ml"] = round(float(rec.get("measured_water_ml") or 0.0) + float(amount), 2)
        rec["measurement_source"] = "real_sensor" if source == "real_sensor" else "measured_volume"
    elif action == "mop_wash":
        rec["assumed_wash_ml"] = round(float(rec.get("assumed_wash_ml") or 0.0) + float(amount), 2)
        rec["wash_count_completed"] = int(rec.get("wash_count_completed") or 0) + 1
    elif action == "floor_mopping":
        rec["water_ml"] = round(float(rec.get("water_ml") or 0.0) + float(amount), 2)
        rec["assumed_floor_ml"] = round(float(rec.get("assumed_floor_ml") or 0.0) + float(amount), 2)
        if not rec.get("measurement_source"):
            rec["measurement_source"] = "nominal_capacity"
    elif action == "whole_cycle":
        rec["water_ml"] = round(float(rec.get("water_ml") or 0.0) + float(amount), 2)
    run_mode = state.get(_PASS_RUN_MODE_KEY)
    if run_mode in {"simultaneous", "sequential"}:
        if rec.get("run_mode") in (None, run_mode):
            rec["run_mode"] = run_mode
        else:
            rec["run_mode"] = "mixed"
    base_rate = _positive_number(state.get(_PASS_BASE_RATE_KEY))
    if base_rate is not None and action == "floor_mopping":
        rec["base_rate_ml_per_m2"] = round(base_rate, 3)
    if action in {"floor_mopping", "whole_cycle", "reservoir_draw"}:
        pw = holder.pop("pending_pre_wash", None)
        if isinstance(pw, dict):
            rec["wash_count_completed"] = int(rec.get("wash_count_completed") or 0) + int(pw.get("wash_count_completed") or 0)
            rec["assumed_wash_ml"] = round(float(rec.get("assumed_wash_ml") or 0.0) + float(pw.get("assumed_wash_ml") or 0.0), 2)
        holder["last_floor_combo_key"] = combo_key
    holder["combos"][combo_key] = rec
    state["cycle_setting_buckets"] = holder


def _record_active_mop_duration(
    state: dict[str, Any],
    device: dict[str, Any],
    curr_duration_seconds: float | None,
    last_tick: float | None,
    now_ts: int,
) -> None:
    """M9: record active mopping duration once per active tick without double-counting."""
    if last_tick is None or now_ts <= last_tick:
        return
    has_dur_sensor = bool(device.get("duration_sensor") or device.get("duration_attribute"))
    _prev_dur_s = _float_or_none(state.get("last_duration_seconds"))
    if has_dur_sensor and curr_duration_seconds is not None and _prev_dur_s is not None:
        # Never add wall-clock time on flat ticks while a live duration_sensor is reporting.
        if curr_duration_seconds <= _prev_dur_s:
            return
        _step_min = min(MAX_ACTIVE_INTERVAL_SECONDS / 60.0, (curr_duration_seconds - _prev_dur_s) / 60.0)
    else:
        _step_min = min(MAX_ACTIVE_INTERVAL_SECONDS / 60.0, (now_ts - last_tick) / 60000.0)
    if _step_min <= 0:
        return
    _bh_d = state.get("cycle_setting_buckets")
    _reset_d = state.get("last_reset_ts") or 0
    if isinstance(_bh_d, dict) and _bh_d.get("reset_ts") == _reset_d and isinstance(_bh_d.get("combos"), dict) and _bh_d["combos"]:
        _dk = _bh_d.get("last_floor_combo_key") if _bh_d.get("last_floor_combo_key") in _bh_d["combos"] else next(reversed(_bh_d["combos"]))
        _bh_d["combos"][_dk]["duration_min"] = round(float(_bh_d["combos"][_dk].get("duration_min") or 0.0) + _step_min, 3)
        state["cycle_setting_buckets"] = _bh_d


def _charge_consumption(state, amount, action, source, evidence, now_ts, exposure=None, *, scaled=None):
    """Keep doses apart from nominal anchors and preserve their actual context.

    ``scaled=False`` marks a dose the calibration scale does not multiply.
    """
    if amount <= 0:
        return
    if (state.get("water_empty_active") and state.get("water_anchor_kind") == "empty"
            and not state.get("water_empty_acknowledged") and source != "real_sensor"):
        return
    bucket = state.get(_PASS_SEQ_BUCKET_KEY)
    if (bucket in (phase_detection.BUCKET_PENDING, phase_detection.BUCKET_CANDIDATE)
            and action in _FLOOR_ACTIONS and source != "real_sensor"
            and isinstance(state.get("sequential_phase"), dict)):
        # Vacuum-then-mop before the phase is known: hold, do not charge.
        state["sequential_phase"] = phase_detection.hold(dict(state["sequential_phase"]), bucket, amount)
        return
    amount = round(amount, 2)
    state["used_ml"] = round(_number(state.get("used_ml"), 0) + amount, 2)
    dirty_tank.add_water(state, amount)
    _record_setting_water(state, amount, False if source == "real_sensor" or evidence == "measured_volume"
                          else scaled)
    _record_setting_bucket(state, amount, action, source, evidence, exposure, scaled)
    mode = state.get(_PASS_RUN_MODE_KEY)
    if mode in estimation.MODES:
        modes = dict(state.get("cycle_mode_ml") or {"reset_ts": state.get("last_reset_ts") or 0})
        modes[mode] = round(_number(modes.get(mode), 0) + amount, 2)
        state["cycle_mode_ml"] = modes
    if bucket == "undetected" and action in _FLOOR_ACTIONS:
        state["cycle_phase_undetected_ml"] = round(_number(state.get("cycle_phase_undetected_ml"), 0) + amount, 2)
        state["cycle_sequential_estimate"] = True
    context = deepcopy(state.get("last_consumption_context") or {})
    if context:
        context["action"] = action
    event = {"ts": now_ts, "action": action, "amount_ml": amount, "unit": "ml",
             "source": source, "evidence": evidence,
             "quantity_kind": "measured" if evidence == "measured_volume" else "estimate",
             "context": context, "exposure": deepcopy(exposure or {}),
             "session_started_ts": state.get("session_start_ts"),
             "accounting_version": 3}
    state["consumption_events"] = [event, *(state.get("consumption_events") or [])][:256]
    totals = deepcopy(state.get("cycle_action_totals") or {})
    totals[action] = round(_number(totals.get(action), 0) + amount, 2)
    state["cycle_action_totals"] = totals
    if state.get("session_start_ts"):
        session = deepcopy(state.get("session_action_totals") or {})
        session[action] = round(_number(session.get(action), 0) + amount, 2)
        state["session_action_totals"] = session
        exposures = deepcopy(state.get("session_exposures") or {})
        for key, value in (exposure or {}).items():
            exposures[key] = round(_number(exposures.get(key), 0) + value, 3)
        state["session_exposures"] = exposures


def _resolve_phase_tracker(state: dict[str, Any], now_ts: int, *, keep: bool = False) -> bool:
    """Settle a vacuum-then-mop run: learn its wet share, charge what is still held.

    Held water of a run whose boundary was never confirmed is charged at the
    learned wet share, or as if all of it was mopped, and labelled as an
    undetected phase (it widens the band). With keep the run goes on (the tank
    reported empty in the middle of it) and only the held water is settled.
    """
    tracker = state.get("sequential_phase")
    if not isinstance(tracker, dict):
        return False
    held = phase_detection.unresolved_ml(tracker)
    if not keep:
        share = phase_detection.wet_share(tracker)
        if share is not None:
            estimation.add_wet_share(state, share)
            state["sequential_undetected_runs"] = 0
        elif (tracker.get("source") is None
              and float(tracker.get("pending_exposure") or 0) >= phase_detection.MIN_PHASE_EXPOSURE):
            state["sequential_undetected_runs"] = int(state.get("sequential_undetected_runs") or 0) + 1
    if held > 0:
        share = estimation.learned_wet_share(state) or 1.0
        saved = {key: state.get(key) for key in (_PASS_RUN_MODE_KEY, _PASS_SEQ_BUCKET_KEY)}
        state[_PASS_RUN_MODE_KEY] = "sequential"
        state[_PASS_SEQ_BUCKET_KEY] = "undetected"
        used_before = _number(state.get("used_ml"), 0)
        _charge_consumption(state, held * share, "floor_mopping", "sequential_phase", estimation.LABELED_ESTIMATE,
                            now_ts, {"held_ml": held, "wet_share": share})
        charged = round(_number(state.get("used_ml"), 0) - used_before, 2)
        dirty_tank.phase_settled(state, share if charged > 0 else 0.0)
        sessions = state.get("automatic_sessions")
        if (charged > 0 and not state.get("session_start_ts") and isinstance(sessions, list) and sessions
                and isinstance(sessions[0], dict) and isinstance(sessions[0].get("water"), (int, float))
                and _number(sessions[0].get("started_ts"), 0) >= _number(tracker.get("started_ts"), 0) - 60_000):
            # The run already closed in the history: its water includes what it held.
            last = deepcopy(sessions[0])
            last["water"] = round(last["water"] + charged, 2)
            totals = dict(last.get("action_totals") or {})
            totals["floor_mopping"] = round(_number(totals.get("floor_mopping"), 0) + charged, 2)
            last["action_totals"] = totals
            state["automatic_sessions"] = [last, *sessions[1:]]
        for key, value in saved.items():
            if value is None:
                state.pop(key, None)
            else:
                state[key] = value
    if held <= 0:
        dirty_tank.phase_settled(state, 0.0)
    if keep:
        state["sequential_phase"] = {**tracker, "pending_ml": 0.0, "candidate_ml": 0.0}
    else:
        state["sequential_phase"] = None
    return True


def _crossing_rates(device, *, mop_active, usage_per_m2, usage_per_minute, calibration_factor,
                    intensity_factor, whole_cycle, nominal_time):
    """Effective floor rates of one context (ml/m², ml/min); None when unknown.

    Zero means this context draws no water from the tracked tank. These are
    the rates the regular area/time doses use for the same context.
    """
    if whole_cycle is not None or device.get("water_volume_sensor"):
        return None, None
    if not mop_active or device.get("tracked_reservoir") in {"robot_dirty", "dock_dirty", "detergent"}:
        return 0.0, 0.0
    if isinstance(device.get("intensity_factor"), dict) and intensity_factor is None:
        return None, None
    factor = calibration_factor * (intensity_factor if intensity_factor is not None else 1)
    area = round(usage_per_m2 * factor, 6) if usage_per_m2 is not None else None
    minute = (round(usage_per_minute * factor, 6)
              if usage_per_minute is not None and not nominal_time else None)
    return area, minute


def _bounded_crossing(previous, current, *, area_delta, minutes):
    """Charge an interval split by a setting change at the higher of both rates.

    Returns None when either side's rate is unknown, so the caller keeps the
    balance incomplete; a bounded crossing never undercounts the water used.
    """
    if not isinstance(previous, dict) or not isinstance(current, dict):
        return None
    for key, quantity, unit in (("area", area_delta, "area_m2"), ("time", minutes, "active_minutes")):
        if quantity is None:
            continue
        old, new = previous.get(key), current.get(key)
        if not isinstance(old, (int, float)) or not isinstance(new, (int, float)) or old < 0 or new < 0:
            return None
        high, low = max(old, new), min(old, new)
        return {"source": "area" if key == "area" else "active_time", "quantity": round(quantity, 3),
                "unit": unit, "rate_before": old, "rate_after": new, "rate": high,
                "amount_ml": round(quantity * high, 2), "spread_ml": round(quantity * (high - low), 2)}
    return None


def _setting_crossing(state, device, previous_rates, old_context, binding, *, curr_area, previous_area,
                      curr_duration_seconds, previous_duration, now_ts, observed_settings,
                      hidden_before_task, whole_cycle, rate_settings, previous_rate_settings):
    """Bound the interval spanning a context change, or None when it cannot be."""
    current = state.get("last_floor_crossing_rates")
    if (not isinstance(previous_rates, dict) or previous_rates.get("context") != old_context
            or previous_rates.get("binding") != binding or not isinstance(current, dict)):
        return None
    # Unobserved controls (including a Dreame task-lock value that is still
    # unverified or was contradicted at unlock, checked by the caller), a
    # whole-cycle dose or an open gap: nothing bounds the interval.
    if any(item.get("value") is None for key, item in (observed_settings or {}).items()
           if key not in hidden_before_task):
        return None
    for key, roles in _CROSSING_SETTING_ROLES:
        if any(device.get(role) for role in roles) and (
                (rate_settings or {}).get(key) is None or (previous_rate_settings or {}).get(key) is None):
            return None
    if (whole_cycle is not None or state.get("session_whole_calibration")
            or state.get("area_time_fallback") or state.get("gap_started_ts")):
        return None
    last_tick = _positive_number(state.get("last_tick_ts"))
    if last_tick is None or not 0 < now_ts - last_tick <= MAX_ACTIVE_INTERVAL_SECONDS * 1000:
        return None
    if curr_area is not None:
        if previous_area is None or state.get("area_gap"):
            return None
        delta = curr_area - previous_area
        ceiling = _positive_number(device.get("area_anomaly_ceiling_m2")) or DEFAULT_AREA_ANOMALY_CEILING_M2
        if not 0 < delta <= ceiling:
            return None
        return _bounded_crossing(previous_rates, current, area_delta=delta, minutes=None)
    if device.get("area_sensor") or device.get("area_attribute"):
        return None
    if device.get("duration_sensor") or device.get("duration_attribute"):
        if curr_duration_seconds is None or previous_duration is None or state.get("duration_gap"):
            return None
        seconds = curr_duration_seconds - previous_duration
    else:
        seconds = (now_ts - last_tick) / 1000
    if not 0 < seconds <= MAX_ACTIVE_INTERVAL_SECONDS:
        return None
    return _bounded_crossing(previous_rates, current, area_delta=None, minutes=seconds / 60)


def _only_context_change_interruption(state):
    """The open interruption of this tank came only from a setting change."""
    interruption = state.get("last_accounting_interruption")
    if not isinstance(interruption, dict) or (interruption.get("resolved_ts") or 0) > 0:
        return False
    reasons = interruption.get("reasons")
    return isinstance(reasons, list) and bool(reasons) and set(reasons) <= {"accounting_context_changed"}


def _settings_known(device, rate_settings, observed_settings, hidden_before_task):
    """Every bound water setting reports a value now: a change, not a signal loss."""
    if any(item.get("value") is None for key, item in (observed_settings or {}).items()
           if key not in hidden_before_task):
        return False
    return not any(any(device.get(role) for role in roles) and (rate_settings or {}).get(key) is None
                   for key, roles in _CROSSING_SETTING_ROLES)


def _estimated_crossing(state, device, previous_rates, *, curr_area, previous_area, curr_duration_seconds,
                        previous_duration, now_ts):
    """Charge an interval split by a setting change the strict check refused (5.17.0).

    The strict bound (_setting_crossing) also needs both contexts' rates stored
    under the same context hash, a short tick interval and no open gap flag. A
    setting change seen late (a slow select, a coalesced tick, a mode from a
    linked Matter program) fails it although both rates and the interval's
    exposure are known. The robot kept mopping, so the tank keeps its count at
    the higher of both rates; the difference to the lower one is recorded as
    uncertain (it widens the range and keeps the tank from teaching). None when
    a rate or the interval's exposure is unknown: only then does the count stop.
    """
    current = state.get("last_floor_crossing_rates")
    sides = [rates for rates in (previous_rates, current) if isinstance(rates, dict)]
    quantity = unit = key = None
    if curr_area is not None and previous_area is not None and not state.get("area_gap"):
        delta = curr_area - previous_area
        ceiling = _positive_number(device.get("area_anomaly_ceiling_m2")) or DEFAULT_AREA_ANOMALY_CEILING_M2
        if 0 < delta <= ceiling:
            quantity, unit, key = delta, "area_m2", "area"
    if quantity is None and curr_area is None and not (device.get("area_sensor") or device.get("area_attribute")):
        seconds = None
        if curr_duration_seconds is not None and previous_duration is not None and not state.get("duration_gap"):
            seconds = curr_duration_seconds - previous_duration
        elif not (device.get("duration_sensor") or device.get("duration_attribute")):
            last_tick = _positive_number(state.get("last_tick_ts"))
            seconds = (now_ts - last_tick) / 1000 if last_tick is not None else None
        if seconds is not None and 0 < seconds <= MAX_ACTIVE_INTERVAL_SECONDS:
            quantity, unit, key = seconds / 60, "active_minutes", "time"
    if quantity is None:
        return None
    known = [float(rates[key]) for rates in sides
             if isinstance(rates.get(key), (int, float)) and not isinstance(rates.get(key), bool) and rates[key] >= 0]
    if len(known) != 2:
        # A side without a rate (a measured rate that does not cover the new
        # setting, a missing water-level factor) could be any amount.
        return None
    high, low = max(known), min(known)
    return {"source": "area" if key == "area" else "active_time", "quantity": round(quantity, 3), "unit": unit,
            "rate_before": known[0], "rate_after": known[1], "rate": high,
            "amount_ml": round(quantity * high, 2), "spread_ml": round(quantity * (high - low), 2), "estimated": True}


def _only_tick_timestamp_changed(before: dict[str, Any], after: dict[str, Any]) -> bool:
    keys = (set(before) | set(after)) - {"last_tick_ts", "split_idle_baseline", _PASS_REASONS_KEY}
    return all(before.get(key) == after.get(key) for key in keys)


def _normalize_digest_numbers(value: Any) -> Any:
    """Normalize whole floats (7.0 -> 7) so catalog JSON formatting never changes digests."""
    if isinstance(value, bool):
        return value
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {k: _normalize_digest_numbers(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize_digest_numbers(item) for item in value]
    return value


def _raw_digest(values: Any) -> str:
    return hashlib.sha256(json.dumps(canonical_context(values), sort_keys=True, default=str).encode()).hexdigest()


def _digest(values: Any) -> str:
    return hashlib.sha256(json.dumps(_normalize_digest_numbers(canonical_context(values)), sort_keys=True, default=str).encode()).hexdigest()


def _number_form_variants(value: Any) -> list[Any]:
    """Return raw, int-normalized, and float-normalized variants for v5.18.0 digest matching."""
    out: list[Any] = [value]
    if isinstance(value, dict):
        int_v = {k: (int(v) if isinstance(v, float) and not isinstance(v, bool) and v.is_integer() else v) for k, v in value.items()}
        flt_v = {k: (float(v) if isinstance(v, int) and not isinstance(v, bool) else v) for k, v in value.items()}
        for cand in (int_v, flt_v):
            if cand != value and cand not in out:
                out.append(cand)
    elif isinstance(value, float) and not isinstance(value, bool) and value.is_integer():
        out.append(int(value))
    elif isinstance(value, int) and not isinstance(value, bool):
        out.append(float(value))
    return out


def _match_catalog_upgrade_context(
    device: dict[str, Any],
    state: dict[str, Any],
    calibration_values: dict[str, Any],
    old_calibration_context: str | None,
    *,
    prev_profile_key: Any = None,
) -> dict[str, Any] | None:
    """Return the matched pre-upgrade delta dict if only the shipped catalog changed."""
    if not old_calibration_context:
        return None
    if device.get("profile_locked") or device.get("profile_source") == "locked_override":
        return None
    # Fast path: exact match modulo 7 vs 7.0 formatting.
    if _raw_digest(calibration_values) == old_calibration_context:
        return {}
    post_518 = bool(device.get("matched_via_post_518_catalog"))
    cap_added = bool(device.get("catalog_capacity_added_post_518"))
    inferred_dock = bool(device.get("inferred_dock_reservoir_post_518"))
    m12_dropped_dock = bool(
        calibration_values.get("tracked_reservoir") is None and device.get("dock_error_sensor")
    )
    n2_observed_dock = bool(state.get("dock_clean_tank_observed") is True)
    snap = state.get("learned_base_rates") if isinstance(state.get("learned_base_rates"), dict) else None
    if not (post_518 or cap_added or inferred_dock or m12_dropped_dock or n2_observed_dock or snap is not None):
        return None

    pk_opts: list[Any] = [calibration_values.get("profile_key")]
    for alt_pk in (None, snap.get("profile_key") if snap else None, prev_profile_key):
        if alt_pk not in pk_opts:
            pk_opts.append(alt_pk)

    res_opts: list[Any] = [calibration_values.get("tracked_reservoir")]
    if (post_518 or inferred_dock or n2_observed_dock) and None not in res_opts:
        res_opts.append(None)
    if (m12_dropped_dock or post_518) and "dock_clean" not in res_opts:
        res_opts.append("dock_clean")

    cap_opts: list[Any] = []
    cur_cap = calibration_values.get("tracked_capacity_ml")
    for c in _number_form_variants(cur_cap):
        if c not in cap_opts:
            cap_opts.append(c)
    if (cap_added or post_518 or not device.get("_capacity_authored")) and None not in cap_opts:
        cap_opts.append(None)

    wash_opts: list[Any] = []
    for w in _number_form_variants(calibration_values.get("wash_volume_ml")):
        if w not in wash_opts:
            wash_opts.append(w)
    if post_518 and not device.get("_wash_volume_authored"):
        for w in (120, 120.0, None):
            if w not in wash_opts:
                wash_opts.append(w)

    usage_opts: list[Any] = list(_number_form_variants(calibration_values.get("usage_ml_per_m2")))
    if post_518 and device.get("accounting_evidence") == estimation.LABELED_ESTIMATE:
        for alt_u in ({"default": 7}, {"default": 7.0}):
            if alt_u not in usage_opts:
                usage_opts.append(alt_u)

    rate_sig_opts: list[Any] = [calibration_values.get("rate_signal")]
    if post_518 and None not in rate_sig_opts:
        rate_sig_opts.append(None)

    for pk in pk_opts:
        for res in res_opts:
            for cap in cap_opts:
                for wash in wash_opts:
                    for usage in usage_opts:
                        for rsig in rate_sig_opts:
                            cand = dict(calibration_values)
                            cand["profile_key"] = pk
                            cand["tracked_reservoir"] = res
                            cand["tracked_capacity_ml"] = cap
                            cand["wash_volume_ml"] = wash
                            cand["usage_ml_per_m2"] = usage
                            cand["rate_signal"] = rsig
                            if _raw_digest(cand) == old_calibration_context or _digest(cand) == old_calibration_context:
                                return {
                                    "profile_key": pk,
                                    "tracked_reservoir": res,
                                    "tracked_capacity_ml": cap,
                                    "wash_volume_ml": wash,
                                    "usage_ml_per_m2": usage,
                                    "rate_signal": rsig,
                                }
    return None


def _physical_profile_identity(record):
    """Only valid rate/applicability changes break an accounting interval.

    Independent validation, uncertainty and provenance updates stay available
    for display, but cannot discard exposure or change an unchanged fitted dose.
    """
    if not _valid_consumption_record(record, personal=True):
        return None
    identity = {key: deepcopy(record[key]) for key in
                ("device_id", "method", "coefficient", "unit", "scope", "exposure_domain")}
    context = record["context"]
    identity["context"] = {key: deepcopy(context[key]) for key in
                           (*consumption_profiles.CONSUMPTION_AXES, "settings")}
    return identity


def _dirty_session_ml(state):
    """This run's provisional water counted into the dirty tank since it was emptied."""
    emptied = _number((state.get(dirty_tank.STATE_KEY) or {}).get("emptied_ts"), 0)
    return sum(_number(event.get("amount_ml"), 0) for event in state.get("consumption_events") or []
               if event.get("session_started_ts") == state.get("session_start_ts")
               and _number(event.get("ts"), 0) >= emptied)


def _replace_session_consumption(state, amount, now_ts, area):
    """Atomically replace this run's provisional doses, preserving their audit."""
    provisional = state.get("session_action_totals") or {}
    totals = deepcopy(state.get("cycle_action_totals") or {})
    for action, value in provisional.items():
        totals[action] = round(max(0, _number(totals.get(action), 0) - value), 2)
    state["cycle_action_totals"] = {k:v for k,v in totals.items() if v}
    state["used_ml"] = round(max(0, _number(state.get("used_ml"), 0) - sum(provisional.values())), 2)
    dirty_tank.add_water(state, -min(sum(provisional.values()), _dirty_session_ml(state)))
    events = deepcopy(state.get("consumption_events") or [])
    for event in events:
        if event.get("session_started_ts") == state.get("session_start_ts"):
            event["superseded_by"] = "qualified_whole_cycle"
    state["consumption_events"] = events
    state["session_action_totals"] = {}
    exposures = deepcopy(state.get("session_exposures") or {})
    # The replaced doses stay in the setting groups: this tank cannot teach the setting model.
    cycle = state.get("cycle_setting_ml")
    if isinstance(cycle, dict) and cycle.get("reset_ts") == (state.get("last_reset_ts") or 0):
        state["cycle_setting_ml"] = {**cycle, "void": True}
    else:
        state["cycle_setting_ml"] = {"reset_ts": state.get("last_reset_ts") or 0, "groups": {}, "fixed": 0.0,
                                     "void": True}
    _charge_consumption(state, amount, "whole_cycle", "whole_cycle", "device_calibration", now_ts, {"area_m2":area},
                        scaled=False)
    state["session_exposures"] = {**exposures, "area_m2":area}
    state["whole_cycle_fallback_reason"] = None


def tick_device(
    hass: HomeAssistant,
    device: dict[str, Any],
    state: dict[str, Any],
    *,
    now_ts: int | None = None,
) -> tuple[dict[str, Any], bool]:
    """Run one accounting pass and strip pass-local bookkeeping from the result."""
    # A dock that reported its clean tank empty cannot supply more water until a
    # refill (a user refill during the error sets water_empty_acknowledged).
    tank_empty = (not _plumbed_supply(device) and bool(state.get("water_empty_active")) and state.get("water_anchor_kind") == "empty"
                  and not state.get("water_empty_acknowledged") and not device.get("water_volume_sensor"))
    used_before = _number(state.get("used_ml"), 0)
    reset_before = state.get("last_reset_ts")
    # 5.17 estimator keys are added, never rewritten: 5.16.x keeps reading its own.
    state = dict(state)
    migrated = estimation.migrate_estimator_state(state)
    new_state, dirty = _tick_device_pass(hass, device, state, now_ts=now_ts)
    # Dreame tank enums are current advisories only, never water quantities or
    # refill/empty evidence. Recompute even when accounting returns early.
    advisory = _dreame_clean_tank_advisory(hass, device)
    if new_state.get("clean_tank_advisory") != advisory:
        new_state["clean_tank_advisory"] = advisory
        dirty = True
    if (tank_empty and new_state.get("water_empty_active") and new_state.get("last_reset_ts") == reset_before
            ):
        new_state["used_ml"] = min(used_before, _number(new_state.get("used_ml"), 0))
        _record_accounting(new_state, "low_water", None, None, "tank_empty_no_draw")
    # Retain the first interruption independently of the latest tick decision.
    # Later idle/healthy reads must not erase why this tank became incomplete.
    if not state.get("accounting_incomplete") and new_state.get("accounting_incomplete"):
        reasons = list(dict.fromkeys(new_state.get(_PASS_REASONS_KEY) or []))[:8]
        new_state["last_accounting_interruption"] = {
            "ts": now_ts or new_state.get("last_tick_ts") or 0,
            "reasons": reasons or ["reason_unavailable"],
            "source": new_state.get(_PASS_FIRST_SOURCE_KEY),
        }
        observation = new_state.get(_PASS_AREA_OBSERVATION_KEY)
        if isinstance(observation, dict):
            new_state["last_accounting_interruption"]["area_observation"] = observation
        dirty = True
    interrupted = bool(new_state.pop(_PASS_EXPOSURE_LOST_KEY, None)) or (
        not state.get("accounting_incomplete") and bool(new_state.get("accounting_incomplete")))
    dirty |= dirty_tank.after_pass(
        new_state, state.get(dirty_tank.STATE_KEY), interrupted=interrupted,
        no_draw=bool(tank_empty and new_state.get("water_empty_active")
                     and new_state.get("last_reset_ts") == reset_before))
    new_state.pop(_PASS_REASONS_KEY, None)
    new_state.pop(_PASS_FIRST_SOURCE_KEY, None)
    new_state.pop(_PASS_AREA_OBSERVATION_KEY, None)
    new_state.pop(_PASS_RUN_MODE_KEY, None)
    new_state.pop(_PASS_SEQ_BUCKET_KEY, None)
    new_state.pop(_PASS_FEATURES_KEY, None)
    new_state.pop(_PASS_FACTOR_KEY, None)
    new_state.pop(_PASS_SETTINGS_KEY, None)
    new_state.pop(_PASS_BASE_RATE_KEY, None)
    return new_state, dirty or migrated


def _dreame_clean_tank_advisory(hass: HomeAssistant, device: dict[str, Any]) -> str | None:
    """Live Dreame enum status; the legacy dock binding may be an enum alias."""
    if device.get("integration_adapter") != "dreame_vacuum" or device.get("dock_variant") == "plumbed":
        return None
    status_role = "clean_water_tank_status_sensor"
    legacy_role = "dock_clean_water_sensor"
    authored = set(device.get("_explicit_fields") or ()) | set(device.get("signal_overrides_applied") or ())
    status = device.get(status_role)
    legacy = device.get(legacy_role)
    if legacy_role in authored and status_role not in authored and isinstance(legacy, str) and legacy.startswith("sensor."):
        status = legacy
    elif not status and isinstance(legacy, str) and legacy.startswith("sensor."):
        status = legacy
    if not status:
        return None
    value = _normalized_signal(_state_value(hass, status))
    return {"installed": "ok", "not_installed": "missing", "low_water": "low_water"}.get(value, "unknown")


_DOCK_CLEAN_EMPTY_STATES = frozenset({
    "water_empty",
    "clean_water_empty",
    "clean_water_tank_empty",
    "water_tank_empty",
})


def _apply_observed_dock_clean(device: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    """Enable dock_clean tracking when a real clean-water-empty alarm was observed (N2)."""
    if state.get("dock_clean_tank_observed") is not True:
        return device
    if _plumbed_supply(device) or device.get("tracked_reservoir") is not None:
        return device
    if device.get("_capacity_authored"):
        cap = _positive_number(device.get("tracked_capacity_ml")) or _positive_number(device.get("water_total_ml"))
        if cap is not None and cap <= 800:
            return device
    out = dict(device)
    out["tracked_reservoir"] = "dock_clean"
    out["tracked_reservoir_inferred"] = True
    if out.get("water_anchor_reservoir") is None:
        out["water_anchor_reservoir"] = "dock_clean"
        out["water_anchor_reservoir_inferred"] = True
    if out.get("refill_on_clear") is None:
        out["refill_on_clear"] = True
        out["refill_on_clear_inferred"] = True
    return out


def _tick_device_pass(
    hass: HomeAssistant,
    device: dict[str, Any],
    state: dict[str, Any],
    *,
    now_ts: int | None = None,
) -> tuple[dict[str, Any], bool]:
    """Translate one v4 `_tickWaterState` pass into Python."""
    state = dict(state)
    plumbed_supply = _plumbed_supply(device)
    if not plumbed_supply and state.get("dock_clean_tank_observed") is True:
        device = _apply_observed_dock_clean(device, state)
    if plumbed_supply:
        # Old finite-tank anchors must not stop a mains-supplied balance or
        # become new full/empty learning evidence. Keep historical samples.
        state.update(water_empty_active=False, water_empty_acknowledged=False,
                     water_anchor_source=None, water_anchor_kind=None,
                     water_anchor_confidence=None, water_anchor_candidate_source=None,
                     water_anchor_candidate_since_ts=0)
    state[_PASS_REASONS_KEY] = []
    state.pop(_PASS_FIRST_SOURCE_KEY, None)
    state.pop(_PASS_AREA_OBSERVATION_KEY, None)
    state.pop(_PASS_RUN_MODE_KEY, None)
    state.pop(_PASS_SEQ_BUCKET_KEY, None)
    state.pop(_PASS_FEATURES_KEY, None)
    state.pop(_PASS_FACTOR_KEY, None)
    state.pop(_PASS_SETTINGS_KEY, None)
    state.pop(_PASS_BASE_RATE_KEY, None)
    if "cycle_full_confirmed" not in state:
        # Migration accepts the saved explicit full gesture, not initialization
        # or a lid/alarm transition. Existing quality vetoes still apply.
        state["cycle_full_confirmed"] = bool(state.get("initialized")
            and state.get("last_reset_ts") and state.get("last_reset_source") in FULL_CONFIRMATION_SOURCES)
    if now_ts is None:
        now_ts = int(datetime.now(timezone.utc).timestamp() * 1000)
    # Removing a physical source is an explicit configuration transition. A
    # subsequent confirmed full refill is required to establish a new balance.
    configured_volume = device.get("water_volume_sensor")
    last_bound = state.get("physical_sensor_last_bound")
    if configured_volume:
        if configured_volume != last_bound or state.get("physical_sensor_removed_ts"):
            if last_bound or state.get("physical_sensor_removed_ts"):
                state["last_water_volume_ml"] = None
            state["physical_sensor_last_bound"] = configured_volume
            state.pop("physical_sensor_removed_ts", None)
    elif last_bound and not state.get("physical_sensor_removed_ts"):
        state["physical_sensor_removed_ts"] = now_ts
        state["last_water_volume_ml"] = None
        state["physical_learning_resolution"] = {"status": "unavailable",
            "source": "bound_reservoir_volume_sensor", "scope": "whole_session",
            "reason": "physical_binding_removed_or_anchor_required"}
    # A refill the user reports through a bound button or tank-lid sensor is
    # independent of the robot being reachable or the dock's own signals.
    user_refill_dirty = False
    user_refill_source, user_refill_evidence = ((None, None) if plumbed_supply else
                                                 _observe_user_refill_signals(hass, device, state, now_ts))
    if user_refill_source is not None:
        user_refill_dirty = True
        # A report while the dock shows its tank empty again is a new refill even
        # inside the window (the dock cleared, emptied again, the user refilled).
        if ((now_ts - int(state.get("last_reset_ts") or 0)) / 1000 > USER_REFILL_DEDUPE_SECONDS
                or state.get("water_empty_active")):
            apply_refill(state, now_ts, user_refill_source, rebaseline=False,
                full_practice_confirmed=device.get("full_refill_practice_confirmed") is True,
                evidence=user_refill_evidence)
            _record_accounting(state, "refill", None, None, f"refill_{user_refill_source}")
        else:
            confirm_same_refill(state, user_refill_source, user_refill_evidence)
            _record_accounting(state, "refill", None, None, "refill_already_recorded")
    elif state.get("_pass_dirty_tank_serviced"):
        user_refill_dirty = True
        _record_accounting(state, "refill", None, None, "dirty_tank_serviced")
    state.pop("_pass_dirty_tank_serviced", None)
    vacuum_entity = device.get("vacuum_entity")
    vac = hass.states.get(vacuum_entity) if vacuum_entity else None
    event_sensor = device.get("accounting_event_sensor")
    if event_sensor or state.get("accounting_v2"):
        event_state = hass.states.get(event_sensor) if isinstance(event_sensor, str) and event_sensor.startswith("sensor.") else None
        stream = None
        if (vac is not None and _normalized_signal(vac.state) is not None
                and event_state is not None and _normalized_signal(event_state.state) is not None):
            stream = event_state.attributes.get("accounting_stream")
        state["accounting_v2"] = accounting_v2.consume_dataset_live(
            state.get("accounting_v2"), stream,
            contracts=accounting_v2.SOURCE_CONTRACTS,
            source_bindings=accounting_v2.SOURCE_BINDINGS,
            source_entity=event_sensor,
            now_ms=now_ts)
    if vac is None or _normalized_signal(vac.state) in {None, "unknown", "unavailable"}:
        _shortcut_state = state.get("dreame_shortcut") or {}
        _preserve_lock = bool(
            device.get("integration_adapter") == "dreame_vacuum"
            and _is_dreame_degradable_rate_path(device, device.get("accounting_evidence"))
            and state.get("last_status") != "shortcut"
            and not (_shortcut_state.get("id") is not None and _shortcut_state.get("stage") is None)
        )
        _open_observation_gap(
            state,
            int(_positive_number(state.get("last_tick_ts")) or now_ts),
            preserve_dreame_lock=_preserve_lock,
        )
        # The last area is kept so that a change observed after the gap proves
        # unobserved exposure (or bridges it) instead of silently starting a new baseline.
        state.update(last_duration_seconds=None, last_mopped_distance_m=None, last_distance_wet=False, last_tick_ts=0,
                     area_gap=True, duration_gap=True, last_water_volume_ml=None, session_exposure_complete=False,
                     verified_wash_active=False, last_completed_wash_count=None)
        state["reservoir_levels"] = {key: {"volume_ml": None, "source": "unknown", "reason": "vacuum_unavailable"}
                                     for key in ("dock_clean", "dock_dirty", "robot_clean", "robot_dirty", "detergent")}
        state["consumption_resolution"] = {"source": "unknown", "reason": "vacuum_unavailable", "profile_id": None}
        _record_accounting(state, "unknown", None, None, "vacuum_unavailable")
        return state, True

    dirty = bool(event_sensor or state.get("accounting_v2")) or user_refill_dirty
    levels = _read_reservoir_levels(hass, device)
    if state.get("reservoir_levels") != levels:
        state["reservoir_levels"] = levels
        dirty = True
    status_sensor = device.get("status_sensor")
    status_state = hass.states.get(status_sensor) if status_sensor else None
    if status_sensor:
        curr_status_raw = status_state.state if status_state is not None else None
    else:
        curr_status_raw = vac.attributes.get("status") or vac.state
    tapovac = device.get("integration_adapter") == "tapo_rv30"
    if tapovac:
        # Upstream labels mapping as cleaning and unknown codes as idle.
        # Neither is a safe accounting state; preserve gaps for unknown codes.
        raw_code = vac.attributes.get("status_code")
        if device.get("tapo_status_contract") == 2:
            label = _normalized_signal(curr_status_raw)
            curr_status_raw = {"standby": "idle", "cleaning": "cleaning", "mapping": "mapping",
                "remote_control": "mapping", "returning": "returning", "charging": "docked",
                "charged": "docked", "paused": "paused", "sleeping": "idle", "emptying_dust": "docked",
                "mapping_paused": "paused", "going_to_point": "mapping", "going_to_point_paused": "paused",
                "exploring": "mapping", "exploring_paused": "paused", "washing_mop": "washing_mop",
                "drying_mop": "docked", "attaching_mop": "docked", "removing_mop": "docked",
                "cutting_hair": "docked"}.get(label)
        else:
            curr_status_raw = ({0: "idle", 1: "cleaning", 2: "mapping", 4: "returning",
                                5: "docked", 6: "docked", 7: "paused", 8: "idle", 15: "washing_mop", 100: "error"}
                               .get(raw_code) if type(raw_code) is int else None)
    curr_status = _normalized_signal(curr_status_raw)

    if (status_sensor or tapovac) and _is_transient_status(curr_status):
        _shortcut_state = state.get("dreame_shortcut") or {}
        _preserve_lock = bool(
            device.get("integration_adapter") == "dreame_vacuum"
            and _is_dreame_degradable_rate_path(device, device.get("accounting_evidence"))
            and curr_status != "shortcut"
            and state.get("last_status") != "shortcut"
            and not (
                dreame_shortcut.running(getattr(vac, "attributes", None)) is not None
                and _shortcut_state.get("stage") is None
            )
        )
        _open_observation_gap(
            state,
            int(_positive_number(state.get("last_tick_ts")) or now_ts),
            preserve_dreame_lock=_preserve_lock,
        )
        state.update(last_duration_seconds=None, last_mopped_distance_m=None, last_distance_wet=False, area_gap=True,
                     duration_gap=True, last_tick_ts=0, last_water_volume_ml=None, session_exposure_complete=False,
                     verified_wash_active=False, last_completed_wash_count=None)
        if tapovac:
            state["last_area"] = None  # Never bridge an unknown raw activity code.
        _record_accounting(state, "unknown", None, None, "status_unavailable")
        return state, True

    if tapovac and device.get("tapo_status_contract") == 2:
        area_state = hass.states.get(device.get("area_sensor")) if device.get("area_sensor") else None
        unit = (getattr(area_state, "attributes", {}) or {}).get("unit_of_measurement") if area_state else None
        # The new sensor owns its unit; raw vacuum.clean_area has none.
        curr_area = (_area_value_square_meters(area_state.state, unit, hass)
                     if area_state is not None and unit else None)
    else:
        curr_area = _area_square_meters(hass, device.get("area_sensor"))
        if curr_area is None and device.get("area_attribute"):
            curr_area = _area_value_square_meters(vac.attributes.get(device["area_attribute"]),
                                                 device.get("area_attribute_unit"), hass)
        if tapovac and _state_value(hass, device.get("area_unit_entity")) != "m²":
            curr_area = None
    # A per-task area counter (Roborock cleaning_area) restarts at zero when the
    # robot starts a new task inside one session, for example after it resumes
    # from an error. Carry the area already covered so the session history
    # keeps the whole run instead of only the last task.
    _previous_area = _float_or_none(state.get("last_area"))
    task_restarted = False
    start_area = _float_or_none(state.get("session_start_area")) or 0.0
    # A per-task counter (Ecovacs stats_area, Roborock cleaning_area, Dreame
    # cleaned area) often still shows the previous task's area when the robot
    # already reports cleaning; its first update of the new task can then be a
    # small nonzero value instead of 0. While this session has not counted any
    # area yet, such a drop is the new task's counter, not a glitch (5.17.0).
    stale_restart = (state.get("session_start_ts") and curr_area is not None and _previous_area is not None
                     and curr_area + AREA_COUNTER_JITTER_M2 < _previous_area
                     and _previous_area <= start_area + AREA_COUNTER_JITTER_M2
                     and not _float_or_none(state.get("session_area_carry"))
                     and not (state.get("session_exposures") or {}).get("area_m2"))
    if (state.get("session_start_ts") and curr_area is not None and _previous_area is not None
            and curr_area + AREA_COUNTER_JITTER_M2 < _previous_area and (curr_area < 1.0 or stale_restart)):
        state["session_area_carry"] = round(
            (_float_or_none(state.get("session_area_carry")) or 0.0) + max(0.0, _previous_area - start_area), 2)
        state["session_start_area"] = 0.0
        task_restarted = True
    curr_dock_err = _normalized_signal(
        _state_value(hass, device.get("dock_error_sensor"))
    )
    curr_dock_status = _normalized_signal(
        _state_value(hass, device.get("dock_status_sensor"))
    )

    vac_state = curr_status if tapovac else _normalized_signal(vac.state)
    mop_mode_raw = (
        _state_value(hass, device.get("mop_mode_entity"))
        if device.get("mop_mode_entity")
        else None
    )
    mop_intensity_raw = _entity_or_vacuum_attribute(
        hass,
        device.get("mop_intensity_entity"),
        vac,
        device.get("mop_intensity_attribute"),
    )
    mop_mode = _normalized_signal(mop_mode_raw)
    mop_intensity = _normalized_signal(mop_intensity_raw)
    cleaning_mode = _normalized_signal(
        _state_value(hass, device.get("cleaning_mode_entity"))
    )
    mop_attached = _binary_active(_entity_or_vacuum_attribute(
        hass, device.get("mop_attached_sensor"), vac, device.get("mop_attached_attribute")))
    water_box_attached = _attachment_present(
        _entity_or_vacuum_attribute(
            hass,
            device.get("water_box_attached_sensor"),
            vac,
            device.get("water_box_attached_attribute"),
        )
    )
    water_box_detached = _binary_active(
        _state_value(hass, device.get("water_box_detached_sensor"))
    )
    if water_box_detached is not None:
        water_box_attached = not water_box_detached
    cleaning_active = _binary_active(
        _state_value(hass, device.get("cleaning_active_sensor"))
    )
    # Only a continuously observed docked interval is safe for ignoring a
    # missing optional setting in the water balance. In particular, a dock
    # can wash while the vacuum entity still says "docked" or "charging".
    docked_states = {"docked", "charging", "charging_complete", "charging_completed"}
    if device.get("integration_adapter") == "dreame_vacuum":
        # Dreame reports this robot state while it sits idle at the station;
        # the vacuum entity must still say "docked" (checked below).
        docked_states.add("waiting_for_task")
    previous_dock_status = state.get("last_dock_status")
    gap_start = _positive_number(state.get("gap_started_ts"))
    previous_area = _float_or_none(state.get("last_area"))
    short_idle_gap = bool(
        gap_start is not None and state.get("area_gap") and not state.get("gap_exposure_possible")
        and previous_area is not None and curr_area is not None and previous_area == curr_area
        and 0 <= now_ts - gap_start <= MAX_ACTIVE_INTERVAL_SECONDS * 1000
    )
    previous_observation = (gap_start if short_idle_gap else
        _positive_number(state.get("last_tick_ts")) or _positive_number(state.get("last_reset_ts")))
    settled_dock = bool(
        state.get("last_status") in docked_states and curr_status in docked_states
        and vac_state in docked_states and cleaning_active is not True
        and (not device.get("cleaning_active_sensor") or cleaning_active is False)
        and not state.get("session_start_ts") and not state.get("verified_wash_active")
        and not state.get("gap_exposure_possible")
        and (short_idle_gap or (not state.get("gap_started_ts") and not state.get("area_gap")))
        and previous_observation is not None and 0 <= now_ts - previous_observation <= MAX_ACTIVE_INTERVAL_SECONDS * 1000
        and curr_area is not None
        and (state.get("last_area") is None or _float_or_none(state.get("last_area")) == curr_area)
        and previous_dock_status not in DOCK_WASH_STATES and curr_dock_status not in DOCK_WASH_STATES
        # A bound station must explicitly report an idle state at both ends;
        # an unfamiliar enum cannot prove that the station is not washing.
        and (not device.get("dock_status_sensor") or (previous_dock_status == "idle" and curr_dock_status == "idle"))
    )
    # Rates calibrated for one setting must not charge the interval spanning
    # a change to another mode/route/wash configuration. Only observed canonical
    # settings enter this fingerprint; area/time counters are exposures, not settings.
    live_settings = {"cleaning_mode": cleaning_mode, "mop_mode": mop_mode,
                     "water_level": mop_intensity}
    for role in ("route_entity", "passes_entity", "wash_mode_entity",
                 "wash_frequency_entity", "wash_temperature_entity",
                 "wash_area_threshold_entity", "wash_time_threshold_entity",
                 "adaptive_mode_entity", "detergent_mode_entity",
                 "task_scope_entity", "suction_level_entity", "carpet_policy_entity"):
        if device.get(role):
            live_settings[role] = _normalized_signal(_state_value(hass, device[role]))
    # Capture every bound setting together, once per tick. A numeric control's
    # range/unit are provenance; it is not itself a volumetric measurement.
    observed_settings = {}
    # These Dreame controls are deliberately unavailable while a task is
    # started, or while its settings are locked (upstream PROPERTY_AVAILABILITY:
    # ``started`` / ``scheduled_clean``). Cache only actual readings, tied to
    # the complete binding and vacuum; a missing entity is not a lock.
    locked_roles = {"context_cleaning_route_entity", "context_auto_rewashing_entity",
                    "context_auto_recleaning_entity", "context_cleangenius_entity",
                    "context_cleangenius_mode_entity", "wash_frequency_entity", "cleaning_mode_entity",
                    "context_customized_cleaning_entity", "context_mopping_type_entity",
                    "context_wider_corner_coverage_switch_entity",
                    "context_wider_corner_coverage_select_entity"}
    dreame = device.get("integration_adapter") == "dreame_vacuum"
    # The mop controls have other reasons to be unavailable than a running task.
    # They count as locked only together with a control that a task always locks;
    # one that drops out on its own is still a lost reading.
    if dreame and any(
            device.get(role) and str(getattr(hass.states.get(device[role]), "state", "")).lower() == "unavailable"
            for role in ("context_customized_cleaning_entity", "context_cleaning_route_entity",
                         "context_cleangenius_entity", "wash_frequency_entity")):
        locked_roles |= _DREAME_MOP_CONTROLS
    vacuum_registry_id = None
    if dreame:
        try:
            from homeassistant.helpers import entity_registry as er
            vacuum_entry = er.async_get(hass).async_get(vacuum_entity)
            vacuum_registry_id = getattr(vacuum_entry, "id", None)
        except (ImportError, AttributeError, KeyError, TypeError):
            pass
    scope = (_digest({"epoch": _DREAME_PROCESS_EPOCH, "vacuum": vacuum_entity, "vacuum_registry_id": vacuum_registry_id,
                      "identity": device.get("measurement_identity"),
                      "bindings": {r: device.get(r) for r in (*CONTEXT_SETTING_ROLES, *_OBSERVED_WASH_ROLES, "cleaning_mode_entity")}})
             if dreame else None)
    cache = state.get("dreame_locked_settings") or {}
    scope_failed = bool(dreame and cache and cache.get("scope") != scope
                        and (cache.get("pending") or state.get("dreame_pending_nominal_sample")
                             or (state.get("nominal_time_learning") or {}).get("cycle")))
    if not dreame or cache.get("scope") != scope:
        cache = {"scope": scope, "values": {}}
    cached_values = cache.setdefault("values", {})
    cache_times = cache.setdefault("times", {})
    active_task = _is_cleaning(vac_state, curr_status, cleaning_active)
    end_states = {"docked", "charging", "completed", "charging_complete", "charging_completed"}
    lock_failed = scope_failed
    # A task can begin with a station phase (mop pre-wash, adding water) while
    # the vacuum entity still reports docked. Such a phase starts the lock only
    # right after a settled dock observation; the cached readings must still be
    # fresh and must match when the controls unlock.
    # A shortcut runs its own stored settings (see dreame_shortcut). An explicit
    # cleaning state means another task, whatever the flag still says.
    shortcut_settings = None
    unproven_dreame_shortcut = False
    if dreame:
        shortcut = (dreame_shortcut.running(getattr(vac, "attributes", None))
                    if curr_status not in _ACTIVE_CLEANING_STATES else None)
        state["dreame_shortcut"] = dreame_shortcut.follow(
            state.get("dreame_shortcut"), shortcut, started=(getattr(vac, "attributes", None) or {}).get("started"),
            area=curr_area, now_ts=now_ts, max_gap_ms=MAX_ACTIVE_INTERVAL_SECONDS * 1000,
            epoch=_DREAME_PROCESS_EPOCH)
        if shortcut is not None:
            shortcut_settings = dreame_shortcut.settings(shortcut[1], state["dreame_shortcut"]["stage"])
        unproven_dreame_shortcut = (
            (curr_status == "shortcut" and shortcut_settings is None)
            or (shortcut is not None and shortcut_settings is None)
            or (shortcut_settings is not None
                and shortcut_settings.get("cleaning_mode_entity") != "sweeping"
                and any(shortcut_settings.get(r) is None for r in dreame_shortcut.SETTING_FIELDS))
        )
    prerun_phase = bool(curr_status in MOP_WASH_STATES or curr_status == "clean_add_water"
                        or curr_dock_status in DOCK_WASH_STATES
                        or curr_dock_status in {"adding_water", "clean_add_water"}
                        # A task can also be announced as paused just before it runs.
                        or curr_status == "paused")
    if dreame and cache.get("started_ts"):
        if curr_status in end_states and not active_task and not prerun_phase:
            if cache.get("ended_ts") and not cache.get("pending"):
                # Every control read through the lock was read again after
                # it: the task is closed, and the next lock is a new task.
                cache.pop("started_ts", None)
                cache.pop("ended_ts", None)
            else:
                cache.setdefault("ended_ts", now_ts)
        elif active_task and cache.get("ended_ts"):
            # A second task cannot inherit the first task's locked controls.
            lock_failed = bool(cache.get("pending"))
            cache = {"scope": scope, "values": {}, "times": {},
                     "dock_unavailable": cache.get("dock_unavailable") or {}}
            cached_values, cache_times = cache["values"], cache["times"]
        if cache.get("ended_ts") and now_ts - cache["ended_ts"] > 120_000:
            lock_failed = bool(cache.get("pending"))
            cache = {"scope": scope, "values": {}, "times": {},
                     "dock_unavailable": cache.get("dock_unavailable") or {}}
            cached_values, cache_times = cache["values"], cache["times"]
    settled_ts = _positive_number(cache.get("settled_ts"))
    if dreame and (active_task or (prerun_phase and settled_ts is not None
                                   and 0 <= now_ts - settled_ts <= MAX_ACTIVE_INTERVAL_SECONDS * 1000)):
        cache.setdefault("started_ts", now_ts)
    lock_states = _ACTIVE_CLEANING_STATES | MOP_WASH_STATES | {
        "clean_add_water", "returning", "returning_home", "returning_to_drain",
        "docking", "paused", "extra_cleaning", "heading_to_extra_cleaning",
        # Back at the station the controls can unlock a moment after the state.
        "waiting_for_task", "auto_emptying", *end_states}
    if shortcut_settings is not None:
        lock_states = lock_states | {"shortcut"}
    locked_active = bool(dreame and cache.get("started_ts") and curr_status in lock_states
                         and 0 <= now_ts - cache["started_ts"] <= 12 * 3600 * 1000)
    used_locked_value = False
    pending = cache.setdefault("pending", {})
    # With CleanGenius on, Dreame also reports wetness, route and wash controls
    # as unavailable while docked. A control that was already unavailable at the
    # settled dock and stays unavailable through the task did not drop out: its
    # slot stays unknown (no learning), but it does not interrupt the balance.
    dock_unavailable = cache.setdefault("dock_unavailable", {})
    hidden_before_task = set()
    gap_open_ts = _positive_number(state.get("gap_started_ts"))
    closing_gap = bool(
        gap_open_ts is not None and 0 <= now_ts - gap_open_ts <= BRIDGE_GAP_MAX_SECONDS * 1000
    )
    lock_max_age_ms = BRIDGE_GAP_MAX_SECONDS * 1000 if closing_gap else MAX_ACTIVE_INTERVAL_SECONDS * 1000
    # Cached through the lock like the others, but not observed settings: they
    # keep their own place in the rate settings.
    rate_roles = ("cleaning_mode_entity", "mop_intensity_entity")
    for role in (*CONTEXT_SETTING_ROLES, *_OBSERVED_WASH_ROLES, *rate_roles):
        if role in rate_roles and not dreame:
            continue
        entity_id = device.get(role)
        if not entity_id:
            continue
        obj = hass.states.get(entity_id)
        attrs = getattr(obj, "attributes", {}) or {} if obj is not None else {}
        value = _normalized_signal(getattr(obj, "state", None)) if obj is not None else None
        def safe_number(key):
            n = attrs.get(key)
            return n if type(n) in (int, float) and math.isfinite(n) else None
        key = role.removeprefix("context_").removesuffix("_entity")
        registry_id = None
        try:
            from homeassistant.helpers import entity_registry as er
            entry = er.async_get(hass).async_get(entity_id)
            registry_id = getattr(entry, "id", None) if entry is not None else None
        except (ImportError, AttributeError, KeyError, TypeError):
            pass  # Standalone consumers lack the HA registry; never assume a rename.
        identity = "registry:" + registry_id if isinstance(registry_id, str) and registry_id else "entity:" + entity_id
        item = {"value": value, "unit": attrs.get("unit_of_measurement"),
                                  "min": safe_number("min"), "max": safe_number("max"),
                                  "source": hashlib.sha256(identity.encode()).hexdigest()[:16],
                                  "source_registry_id": registry_id, "source_entity": entity_id}
        shortcut_value = (shortcut_settings or {}).get(role)
        if shortcut_value is not None or (shortcut_settings is not None and role in dreame_shortcut.SETTING_FIELDS
                                          and shortcut_settings["cleaning_mode_entity"] != "sweeping"):
            # The selected value does not apply now. Keep it fresh for the
            # moment after the shortcut, when the control is still locked.
            item["value"] = shortcut_value
            if value is not None:
                cached_values[key] = {**deepcopy(item), "value": value}
            if key in cached_values and 0 <= now_ts - cache_times.get(key, now_ts) <= MAX_ACTIVE_INTERVAL_SECONDS * 1000:
                cache_times[key] = now_ts
            pending.pop(key, None)
        elif dreame and (role in locked_roles or role in _DREAME_MOP_CONTROLS):
            previous = cached_values.get(key)
            if value is not None:
                expected = pending.get(key)
                if expected is not None:
                    if expected != item:
                        lock_failed = True
                    pending.pop(key, None)
                cached_values[key] = deepcopy(item)
                cache_times[key] = now_ts
            elif (obj is not None and str(getattr(obj, "state", "")).lower() == "unavailable"
                  and role in locked_roles and locked_active and isinstance(previous, dict)
                  and previous.get("source") == item["source"]
                  and 0 <= now_ts - cache_times.get(key, 0) <= lock_max_age_ms):
                item = deepcopy(previous)
                used_locked_value = True
                pending.setdefault(key, deepcopy(previous))
                cache_times[key] = now_ts
            elif not (obj is not None and str(getattr(obj, "state", "")).lower() == "unavailable"
                      and (settled_dock or (not active_task and vac_state in docked_states))):
                # (At the dock the lock may begin before the task: keep the
                # reading; it is used only while fresh and verified at unlock.)
                # No carry-forward after a missing/unknown entity or unlocked
                # unavailable control; require a fresh observation next time.
                if key in pending:
                    lock_failed = True
                    pending.pop(key, None)
                cached_values.pop(key, None)
                cache_times.pop(key, None)
        if dreame and role not in rate_roles:
            unavailable_now = obj is not None and str(getattr(obj, "state", "")).lower() == "unavailable"
            hidden = dock_unavailable.get(key)
            if not unavailable_now or value is not None:
                dock_unavailable.pop(key, None)
            elif settled_dock or (not active_task and not cache.get("started_ts")
                                  and vac_state in docked_states):
                # Unavailable at the dock between tasks (settled or not: the
                # station may be drying, the area counter may move). A
                # lockable control keeps its cached reading for a lock that
                # starts right after this; once that reading is too old the
                # control counts as hidden before the task.
                dock_unavailable[key] = {"source": item["source"], "ts": now_ts}
            elif (isinstance(hidden, dict) and hidden.get("source") == item["source"]
                  and locked_active and item["value"] is None
                  and 0 <= now_ts - (hidden.get("ts") or 0) <= lock_max_age_ms):
                hidden_before_task.add(key)
                hidden["ts"] = now_ts
            elif not isinstance(hidden, dict) or hidden.get("source") != item["source"]:
                dock_unavailable.pop(key, None)
        if role == "cleaning_mode_entity":
            cleaning_mode = item["value"]
        elif role == "mop_intensity_entity":
            if item["value"] is not None and (mop_intensity is None or shortcut_value is not None):
                mop_intensity = mop_intensity_raw = item["value"]
        else:
            observed_settings[key] = item
    # The counter delta at the dock belongs to the last floor interval.
    # Keep the observed dock controls below, but use floor rate controls until
    # cleaning resumes, when a real change is evaluated normally.
    if curr_status in MOP_WASH_STATES or curr_dock_status in DOCK_WASH_STATES:
        floor_settings = state.get("last_floor_rate_settings")
        if isinstance(floor_settings, dict):
            cleaning_mode = floor_settings.get("cleaning_mode")
            mop_mode = floor_settings.get("mop_mode")
            mop_intensity = mop_intensity_raw = floor_settings.get("mop_intensity")
    live_settings["cleaning_mode"] = cleaning_mode
    live_settings["mop_mode"] = mop_mode
    live_settings["water_level"] = mop_intensity
    # Only CleanGenius explains controls that are unavailable while docked.
    if (observed_settings.get("cleangenius") or {}).get("value") in (None, "off"):
        hidden_before_task.clear()
    # Cleangenius mode is inapplicable when Cleangenius is explicitly off.
    mode = observed_settings.get("cleangenius_mode")
    genius = observed_settings.get("cleangenius")
    mode_obj = hass.states.get(device.get("context_cleangenius_mode_entity")) if mode else None
    if (dreame and mode and genius and genius["value"] == "off"
            and mode_obj is not None and str(mode_obj.state).lower() == "unavailable"):
        mode["value"] = "not_applicable"
    # Dreame hides the mop controls for as long as only vacuuming is selected (or
    # a shortcut only vacuums). No water depends on them then.
    if dreame and cleaning_mode == "sweeping":
        for role in _DREAME_MOP_CONTROLS - {"mop_intensity_entity"}:
            control = observed_settings.get(role.removeprefix("context_").removesuffix("_entity"))
            if control and control["value"] is None and str(getattr(
                    hass.states.get(control["source_entity"]), "state", "")).lower() == "unavailable":
                control["value"] = "not_applicable"
    # Dreame offers only the wash threshold of the selected frequency type; the
    # other one stays unavailable for as long as that type is selected.
    wash_frequency = (observed_settings.get("wash_frequency") or {}).get("value")
    if dreame and wash_frequency in _DREAME_WASH_THRESHOLDS:
        for key in ("wash_area_threshold", "wash_time_threshold"):
            threshold = observed_settings.get(key)
            if not threshold or key == _DREAME_WASH_THRESHOLDS[wash_frequency]:
                continue
            threshold_obj = hass.states.get(threshold["source_entity"])
            if threshold_obj is not None and str(threshold_obj.state).lower() == "unavailable":
                threshold["value"] = "not_applicable"
    # The same bound wash/route control can also appear in the legacy context.
    for role in tuple(live_settings):
        if not role.endswith("_entity") or not device.get(role):
            continue
        for item in observed_settings.values():
            if item["source_entity"] == device[role]:
                live_settings[role] = item["value"]
                break
    if dreame:
        reset_key = state.get("last_reset_ts") or 0
        if lock_failed:
            state["dreame_lock_failed_reset"] = reset_key
            state.pop("dreame_pending_nominal_sample", None)
            if state.get("nominal_time_learning"):
                state["nominal_time_learning"] = nominal_time_learning.invalidate(
                    state["nominal_time_learning"], "dreame_lock_unverified")
        if used_locked_value:
            state["dreame_lock_unverified_reset"] = reset_key
        elif (not pending and not lock_failed
              and state.get("dreame_lock_failed_reset") != reset_key
              and state.get("dreame_lock_unverified_reset") == reset_key):
            state.pop("dreame_lock_unverified_reset", None)
        if not used_locked_value and settled_dock:
            cache.pop("started_ts", None)
            if not cache.get("pending"):
                cache.pop("ended_ts", None)  # the previous task is closed
            cache["settled_ts"] = now_ts
        state["dreame_locked_settings"] = cache
    else:
        state.pop("dreame_locked_settings", None)
    mop_active = _is_mop_active(
        cleaning_mode,
        mop_mode,
        mop_attached,
        water_box_attached,
        mop_intensity=mop_intensity,
        intensity_is_evidence=bool(device.get("mop_intensity_is_evidence")),
        require_evidence=bool(device.get("mop_evidence_required")),
        attachment_is_evidence=device.get("mop_attachment_is_evidence") is not False,
    )
    # The native Dreame state describes the current action. Its selected mode
    # can instead describe a stale room or a CleanGenius plan (#48). A mounted
    # mop or selected wet programme never makes an explicit sweeping pass wet.
    dreame_dry_override = False
    dreame_phase_conflict = False
    if dreame and curr_status in _DRY_PHASE_STATES:
        dreame_dry_override = mop_active and not _is_sequential_plan(cleaning_mode)
        mop_active = False
    if (dreame and curr_status in _MOP_PHASE_STATES and cleaning_mode in (None, "sweeping", "vacuuming")
            and not mop_active and mop_attached is not False and water_box_attached is not False
            and _intensity_water_state(mop_intensity) is not False
            and mop_mode not in _MOP_DISABLED_MODES
            and "vacuum_only" not in (mop_mode or "")):
        # A wet state is evidence of floor activity, not of the volume or of
        # the missing selected setting. Charge only a labelled estimate or a
        # user-configured rate and preserve the incomplete context; no calibration
        # from this sample.
        dreame_phase_conflict = True
        if _is_dreame_degradable_rate_path(device, device.get("accounting_evidence")):
            mop_active = True
    # Do not assign an interval that straddles a dry/wet boundary to either
    # phase. A known counter reset or unchanged counter establishes a new
    # baseline instead. This also covers a brief sensor gap over the boundary.
    wet_states = _MOP_PHASE_STATES | {"sweeping_and_mopping"}
    previous_native_status = state.get("last_status")
    dreame_phase_boundary = bool(dreame and previous_area is not None and curr_area is not None
        and curr_area - previous_area > AREA_COUNTER_JITTER_M2
        and ((previous_native_status in _DRY_PHASE_STATES and curr_status in wet_states)
             or (previous_native_status in wet_states and curr_status in _DRY_PHASE_STATES)))
    degradable_dreame_phase = (
        dreame
        and _is_dreame_degradable_rate_path(device, device.get("accounting_evidence"))
    )
    if (dreame_phase_conflict or dreame_phase_boundary) and not device.get("water_volume_sensor"):
        if degradable_dreame_phase:
            phase_reason = "accounting_context_changed" if dreame_phase_boundary else "observed_setting_unavailable"
            _mark_cycle_degraded(state, phase_reason)
            state.update(session_accounting_valid=False, session_exposure_complete=False)
            _record_accounting(
                state, "context", None, device.get("accounting_evidence"),
                phase_reason,
            )
        else:
            state.update(accounting_incomplete=True, session_accounting_valid=False,
                         session_exposure_complete=False)
            _record_accounting(state, "context", None, None,
                               "accounting_context_changed" if dreame_phase_boundary else "observed_setting_unavailable")
    if tapovac and curr_status != "cleaning":
        # A retained mode/counter cannot turn mapping or docking into mopping.
        mop_active = False
    observed_distance_wet = bool(_is_cleaning(None, curr_status, None)
        and _is_mop_active(cleaning_mode, mop_mode, None, None, mop_intensity=mop_intensity,
            intensity_is_evidence=bool(device.get("mop_intensity_is_evidence")),
            require_evidence=True, attachment_is_evidence=False) and mop_active)
    curr_duration_seconds = _duration_seconds(
        hass, device.get("duration_sensor")
    )
    if curr_duration_seconds is None and device.get("duration_attribute"):
        curr_duration_seconds = _duration_value_seconds(
            vac.attributes.get(device["duration_attribute"]),
            device.get("duration_attribute_unit"),
        )
    # A sequential plan ("vacuum then mop", "mopping after sweeping") does not
    # say which phase is running; the selected mode, pad and water setting
    # describe the plan, not the current phase. An explicit current-phase
    # status decides: a mopping status (or a wet Matter current_phase) is
    # positive evidence counted at the usual rate, a sweeping status is dry.
    # Without one (Ecovacs "mop_after_vacuum", Matter "Vacuum then Mop" without
    # a phase list, Dreame "mopping after sweeping" without a phase) the phase
    # is detected from the mop wash between the phases (5.17.0, see
    # phase_detection): the floor water of the still-undetermined part is held
    # and dropped once the robot returns to the floor after a wash that
    # followed cleaning; a run that ends without that boundary is charged at
    # the learned wet share, or as if every m2 or minute was mopped (the 5.16.1
    # labelled estimate). Such water widens the band and a tank that has much
    # of it does not teach the sequential calibration. A robot without any
    # rate keeps the missing-rate path (the balance is unknown and the Repair
    # asks for the rate).
    sequential_plan = _is_sequential_plan(cleaning_mode)
    sequential_phase_unknown = False
    sequential_vetoed = (_intensity_water_state(mop_intensity) is False
                         or mop_mode in _MOP_DISABLED_MODES or "vacuum_only" in (mop_mode or ""))
    washing_now = curr_status in MOP_WASH_STATES or curr_dock_status in DOCK_WASH_STATES
    cleaning_now = _is_cleaning(vac_state, curr_status, cleaning_active)
    explicit_phase = ("wet" if curr_status in _MOP_PHASE_STATES and not tapovac
                      else "dry" if curr_status in _DRY_PHASE_STATES
                      else phase_detection.classify_phase(_state_value(hass, device.get("current_phase_sensor")))
                      if device.get("current_phase_sensor") else None)
    phase_tracker = state.get("sequential_phase") if isinstance(state.get("sequential_phase"), dict) else None
    phase_exposure = (curr_area if curr_area is not None
                      else curr_duration_seconds / 60 if curr_duration_seconds is not None else None)
    if phase_exposure is None and sequential_plan:
        # Neither area nor duration: count active minutes between observations.
        previous_tick = _positive_number(state.get("last_tick_ts"))
        elapsed = ((now_ts - previous_tick) / 60_000 if previous_tick and cleaning_now
                   and _is_cleaning(None, state.get("last_status"), None) else 0.0)
        phase_exposure = round(float((phase_tracker or {}).get("last_exposure") or 0.0)
                               + max(0.0, min(elapsed, 10.0)), 3)
    phase_bucket = None
    phase_release = 0.0
    previous_phase = None
    phase_detection_live = not device.get("water_volume_sensor") and not (
        int(state.get("sequential_undetected_runs") or 0) >= phase_detection.MAX_UNDETECTED_RUNS
        and estimation.learned_wet_share(state) is None)
    if (sequential_plan and (cleaning_now or washing_now or state.get("session_start_ts")) and not sequential_vetoed
            and not device.get("water_volume_sensor")):
        if phase_tracker is None:
            # Start from the previous observation, so the interval that is
            # charged on this tick also counts as exposure growth.
            previous_duration = _float_or_none(state.get("last_duration_seconds"))
            start_exposure = (_float_or_none(state.get("last_area")) if curr_area is not None
                              else previous_duration / 60 if curr_duration_seconds is not None
                              and previous_duration is not None else phase_exposure)
            phase_tracker = phase_detection.new_tracker(start_exposure, now_ts)
        previous_phase = phase_tracker
        phase_tracker, phase_bucket, phase_release = phase_detection.observe(
            phase_tracker, exposure=phase_exposure, washing=washing_now, explicit=explicit_phase, now_ts=now_ts)
    if phase_tracker is not None and phase_tracker != state.get("sequential_phase"):
        state["sequential_phase"] = phase_tracker
        dirty = True
    run_mode = "sequential" if sequential_plan else "simultaneous"
    if (sequential_plan or phase_tracker is not None) and (cleaning_now or washing_now):
        run_mode = "sequential"
    state[_PASS_RUN_MODE_KEY] = run_mode
    if (cleaning_now or washing_now) and state.get("last_run_mode") != run_mode:
        state["last_run_mode"] = run_mode
    phase_charged = 0.0
    if phase_release > 0:
        # Back on the floor after the wash: what was held since it was mopped.
        used_before_phase = _number(state.get("used_ml"), 0)
        _charge_consumption(state, phase_release, "floor_mopping", "sequential_phase",
                            state.get("last_accounting_evidence") or estimation.LABELED_ESTIMATE, now_ts,
                            {"area_m2": phase_tracker.get("wet_exposure")} if curr_area is not None else {})
        phase_charged = max(0.0, _number(state.get("used_ml"), 0) - used_before_phase)
        dirty = True
    if previous_phase is not None:
        dirty_tank.phase_transition(state, previous_phase, phase_tracker, phase_charged)
    drying_now = (curr_dock_status in phase_detection.DRYING_STATES or curr_status in phase_detection.DRYING_STATES
                  or _binary_active(_state_value(hass, device.get("mop_drying_sensor"))) is True)
    if phase_tracker is not None and drying_now and not cleaning_now and not washing_now:
        # The station dries the mop: the run is over, settle it now.
        _resolve_phase_tracker(state, now_ts)
        phase_tracker, phase_bucket = None, None
        dirty = True
    if phase_tracker is not None:
        idle_since = None if (cleaning_now or washing_now) else (phase_tracker.get("idle_since") or now_ts)
        if phase_tracker.get("idle_since") != idle_since:
            phase_tracker = {**phase_tracker, "idle_since": idle_since}
            state["sequential_phase"] = phase_tracker
            dirty = True
        if idle_since is not None and now_ts - idle_since >= PHASE_RESOLVE_IDLE_SECONDS * 1000:
            _resolve_phase_tracker(state, now_ts)
            phase_tracker, phase_bucket = None, None
            dirty = True
    if (sequential_plan and cleaning_now and not washing_now
            and mop_attached is not False and water_box_attached is not False):
        if explicit_phase == "wet":
            # Water off or a dry mop mode still vetoes the mopping status.
            mop_active = not sequential_vetoed
        elif explicit_phase == "dry":
            mop_active = False
        elif (phase_tracker or {}).get("phase") == phase_detection.PHASE_WET and phase_bucket is None:
            mop_active = not sequential_vetoed
        else:
            sequential_phase_unknown = not sequential_vetoed
            mop_active = not sequential_vetoed
    sequential_estimate = sequential_phase_unknown and not device.get("water_volume_sensor")
    if sequential_estimate:
        # The estimate is never a clean measurement: no forecast, sharing or
        # learned profile is fed from it.
        state.update(session_accounting_valid=False, session_exposure_complete=False)
    if phase_bucket is not None and phase_detection_live:
        state[_PASS_SEQ_BUCKET_KEY] = phase_bucket
    elif phase_bucket is not None or sequential_estimate:
        # Detection does not work for this robot: charge live, as an estimate.
        state[_PASS_SEQ_BUCKET_KEY] = "undetected"
    distance_sensor = device.get("mopped_distance_sensor")
    distance_state = hass.states.get(distance_sensor) if distance_sensor else None
    distance_unit = (getattr(distance_state, "attributes", {}) or {}).get("unit_of_measurement") if distance_state else None
    distance_raw = _float_or_none(distance_state.state) if distance_state else None
    distance_factor = {"m": 1, "km": 1000, "ft": 0.3048, "mi": 1609.344}.get(distance_unit)
    curr_distance_m = (distance_raw * distance_factor if distance_raw is not None
                       and distance_raw >= 0 and distance_factor is not None else None)
    distance_rate = (_positive_number(device.get("usage_ml_per_m"))
                     if not isinstance(device.get("usage_ml_per_m"), bool) else None)
    labeled_estimate_device = (
        _is_labeled_estimate_path(device, device.get("accounting_evidence"))
        and not device.get("consumption_calibration")
        and device.get("calibration_scope") != "whole_cycle"
    )
    rate_signal = str(device.get("rate_signal") or "mop_mode")
    rate_key = mop_intensity if rate_signal == "mop_intensity" else mop_mode
    if rate_signal == "mop_intensity":
        rate_key = _intensity_rate_key(
            hass,
            device.get("mop_intensity_entity"),
            mop_intensity_raw,
            mop_intensity,
        )
    if rate_signal == "cleaning_mode":
        rate_key = cleaning_mode
    device, _created_learned_guard = estimation.apply_learned_base_rate_guard(device, state)
    if _created_learned_guard:
        state["learned_base_rates"] = {
            "usage_ml_per_m2": dict(device.get("usage_ml_per_m2") or {}),
            "usage_ml_per_active_minute": dict(device.get("usage_ml_per_active_minute") or {}),
            "wash_volume_ml": device.get("wash_volume_ml"),
            "intensity_factor": dict(device.get("intensity_factor") or {}),
            "community_setting_rates": dict(device.get("community_setting_rates") or {}),
            "rate_signal": device.get("rate_signal") or "mop_mode",
            "estimate_basis": device.get("estimate_basis"),
            "uncertainty_percent": device.get("uncertainty_percent"),
            "mop_system": device.get("mop_system"),
            "profile_key": device.get("profile_key"),
        }
        dirty = True
    usage_map = device.get("usage_ml_per_m2")
    usage_per_m2 = _mapping_number(usage_map, rate_key)
    rate_entity_id = (
        device.get("mop_intensity_entity") if rate_signal == "mop_intensity"
        else device.get("cleaning_mode_entity") if rate_signal == "cleaning_mode"
        else device.get("mop_mode_entity")
    )
    rate_attr = device.get("mop_intensity_attribute") if rate_signal == "mop_intensity" else None
    rate_entity_obj = hass.states.get(rate_entity_id) if rate_entity_id else None
    multi_rate_map = isinstance(usage_map, dict) and any(k != "default" for k in usage_map)
    if rate_key is not None:
        state["rate_signal_seen"] = True
    missing_rate_signal = bool(
        (rate_entity_id or rate_attr)
        and multi_rate_map
        and rate_key is None
        and (
            rate_entity_obj is not None
            or state.get("task_last_rate_usage_per_m2") is not None
            or bool(state.get("rate_signal_seen"))
        )
    )
    intensity_map = device.get("intensity_factor")
    intensity_entity_id = device.get("mop_intensity_entity")
    intensity_attr = device.get("mop_intensity_attribute")
    intensity_entity_obj = hass.states.get(intensity_entity_id) if intensity_entity_id else None
    intensity_key = _intensity_rate_key(
        hass, intensity_entity_id, mop_intensity_raw, mop_intensity)
    # An authored exact numeric coefficient is stronger than a ranged prior.
    if intensity_key is not None and isinstance(intensity_map, dict) and _positive_number(intensity_map.get(mop_intensity)) is not None:
        intensity_key = mop_intensity
    intensity_factor = _mapping_number(intensity_map, intensity_key)
    # Regression may measure non-separable route/level combinations. Preserve
    # those exact coefficients instead of multiplying independent estimates.
    if rate_signal == "mop_mode" and mop_mode and intensity_key:
        exact = (device.get("community_setting_rates") or {}).get(f"{mop_mode}:{intensity_key}")
        exact = _positive_number(exact)
        if exact is not None:
            usage_per_m2 = exact
            intensity_factor = 1.0
    if mop_intensity is not None:
        state["intensity_signal_seen"] = True
    missing_intensity_signal = bool(
        (intensity_entity_id or intensity_attr)
        and isinstance(intensity_map, dict)
        and mop_intensity is None
        and (
            intensity_entity_obj is not None
            or state.get("task_last_intensity_factor") is not None
            or bool(state.get("intensity_signal_seen"))
        )
    )
    if missing_intensity_signal and (labeled_estimate_device or (dreame and _is_dreame_degradable_rate_path(device, device.get("accounting_evidence")))):
        intensity_factor = None
    unmapped_intensity = (
        mop_intensity
        if mop_intensity is not None
        and mop_intensity not in _MOP_INTENSITY_OFF
        and (intensity_key is None or (
            isinstance(intensity_map, dict)
            and not any(_positive_number(intensity_map.get(key)) is not None for key in _rate_key_candidates(intensity_key))))
        else None
    )
    # An explicit but unrecognized output level is not the declared default.
    # Charging it at the medium rate hides a settings mismatch as precise water.
    if unmapped_intensity is not None:
        intensity_factor = None
    if state.get("intensity_unmapped") != unmapped_intensity:
        state["intensity_unmapped"] = unmapped_intensity
    if settled_dock or (not state.get("session_start_ts") and not _is_cleaning(vac_state, curr_status, cleaning_active)):
        state.pop("task_last_observed_settings", None)
        state.pop("session_task_scope", None)
        state.pop("task_last_intensity_factor", None)
        state.pop("task_last_rate_usage_per_m2", None)
    else:
        if unmapped_intensity is None and not missing_intensity_signal and intensity_factor is not None:
            state["task_last_intensity_factor"] = intensity_factor
        if not missing_rate_signal and usage_per_m2 is not None and rate_key is not None:
            state["task_last_rate_usage_per_m2"] = usage_per_m2
    if missing_rate_signal and (labeled_estimate_device or (dreame and _is_dreame_degradable_rate_path(device, device.get("accounting_evidence")))):
        fallback_rate = _positive_number(state.get("task_last_rate_usage_per_m2"))
        if fallback_rate is not None:
            usage_per_m2 = fallback_rate
    # An older saved scalar with no context cannot be attributed to the new
    # independently observed settings. Preserve it in history, not in this bank.
    has_observed_controls = any(device.get(role) for role in (*CONTEXT_SETTING_ROLES, *_OBSERVED_WASH_ROLES))
    if has_observed_controls and not state.get("observed_setting_contract"):
        if not state.get("accounting_calibration_context") and (
                state.get("calibration_samples") or state.get("calibration_log_factors")
                or (_positive_number(state.get("calibration_factor")) or 1) != 1):
            fields = ("calibration_factor", "calibration_samples", "calibration_log_factors",
                      "calibration_basis", "calibration_pending_log_factor", "calibration_pending_context")
            old = {key: deepcopy(state.get(key)) for key in fields}
            existing = state.get("nominal_calibration_contexts")
            bank = deepcopy(existing) if isinstance(existing, dict) else {}
            bank["legacy_unsegmented:" + _digest(old)] = old
            state["nominal_calibration_contexts"] = bank
            state.update(calibration_factor=1, calibration_samples=0, calibration_log_factors=[],
                         calibration_basis="nominal_capacity", calibration_pending_log_factor=None,
                         calibration_pending_context=None)
        state["observed_setting_contract"] = device.get("signal_contract_version") or 1
    calibration_factor = _clamp(
        _positive_number(state.get("calibration_factor")) or 1,
        MIN_CALIBRATION_FACTOR,
        MAX_CALIBRATION_FACTOR,
    )
    learned_sequential = estimation.sequential_factor(state)
    if run_mode == "sequential" and learned_sequential is not None:
        # A vacuum-then-mop run uses the scale learned from detected sequential
        # tanks; until one taught it, the robot's own (simultaneous) scale.
        calibration_factor = _clamp(learned_sequential, MIN_CALIBRATION_FACTOR, MAX_CALIBRATION_FACTOR)
    if plumbed_supply:
        calibration_factor = 1
    # 5.17.0: the water-relevant settings of this run as features, and the
    # scale the setting model predicts for them (one effect per setting value,
    # learned together across combinations; see estimation.fit_setting_model).
    # A control bound twice (a legacy role and an observed setting) counts once.
    setting_values = {}
    setting_entities = {device.get(role) for role in ("mop_mode_entity", "mop_intensity_entity",
                                                      "cleaning_mode_entity")} - {None}
    for key, value in live_settings.items():
        if isinstance(value, (dict, list)):
            continue
        if key.endswith("_entity"):
            setting_entities.add(device.get(key))
        setting_values[key.removesuffix("_entity")] = value
    _task_obs_cache = state.get("task_last_observed_settings") if not settled_dock else None
    _degraded_features_ok = (
        _is_labeled_estimate_path(device, device.get("accounting_evidence"))
        and not unproven_dreame_shortcut and shortcut_settings is None and not settled_dock
    )
    for key, item in observed_settings.items():
        if isinstance(item, dict) and item.get("source_entity") not in setting_entities:
            value = item.get("value")
            if value is None and _degraded_features_ok and isinstance(_task_obs_cache, dict):
                prev_item = _task_obs_cache.get(key)
                if isinstance(prev_item, dict) and prev_item.get("value") is not None:
                    value = prev_item.get("value")
            if setting_values.get(key) is None:
                setting_values[key] = value
    run_features = estimation.setting_features(setting_values)
    state[_PASS_FEATURES_KEY] = run_features
    def _sv_on(val: Any) -> bool:
        return val in (True, "on", "true", "On", "TRUE")

    def _sv_off(val: Any) -> bool:
        return val in (False, "off", "false", "Off", "FALSE")

    _vac_attrs = getattr(vac, "attributes", None) or {}
    _task_scope = setting_values.get("task_scope")
    if _task_scope is None:
        if curr_status in {"segment_cleaning", "room_cleaning"}:
            _task_scope = "room"
            state["session_task_scope"] = _task_scope
        elif curr_status == "zone_cleaning":
            _task_scope = "zone"
            state["session_task_scope"] = _task_scope
        elif curr_status == "spot_cleaning":
            _task_scope = "spot"
            state["session_task_scope"] = _task_scope
        elif curr_status in {"cleaning", "mopping"}:
            _existing_scope = state.get("session_task_scope")
            if _existing_scope in {"room", "zone", "spot"}:
                _task_scope = _existing_scope
            else:
                _task_scope = "full"
                state["session_task_scope"] = _task_scope
        elif state.get("session_task_scope"):
            _task_scope = state["session_task_scope"]
    _carpet_policy = setting_values.get("carpet_policy")
    if _carpet_policy is None:
        _ca = setting_values.get("carpet_avoidance")
        if _sv_on(_ca):
            _carpet_policy = "avoid"
        elif _sv_off(_ca):
            _carpet_policy = "ignore"
        elif _ca is not None:
            _carpet_policy = _ca
    _det_mode = setting_values.get("detergent_mode")
    if _det_mode is None:
        _d_wash = _sv_on(setting_values.get("mop_washing_with_detergent"))
        _d_mop = _sv_on(setting_values.get("mopping_with_detergent"))
        _d_auto = setting_values.get("auto_add_detergent")
        if _d_wash and _d_mop:
            _det_mode = "both"
        elif _d_wash:
            _det_mode = "wash_only"
        elif _d_mop:
            _det_mode = "mop_only"
        elif _sv_on(_d_auto):
            _det_mode = "auto"
        elif _sv_off(_d_auto):
            _det_mode = "off"
    _wash_temp = (
        setting_values.get("wash_temperature")
        or setting_values.get("mop_temperature")
        or ("hot" if _sv_on(setting_values.get("hot_washing")) else None)
    )
    _adaptive_mode = (
        setting_values.get("adaptive_mode")
        or setting_values.get("cleangenius_mode")
        or setting_values.get("cleangenius")
        or ("smart" if _sv_on(setting_values.get("smart_mop_washing")) else None)
    )
    state[_PASS_SETTINGS_KEY] = {
        "water_level": mop_intensity,
        "route": mop_mode or setting_values.get("cleaning_route") or setting_values.get("custom_mopping_route"),
        "passes": setting_values.get("passes") or setting_values.get("cleaning_cycles") or setting_values.get("clean_passes"),
        "cleaning_mode": cleaning_mode,
        "wash_frequency": setting_values.get("wash_frequency"),
        "wash_mode": setting_values.get("wash_mode"),
        "wash_temperature": _wash_temp,
        "suction_level": setting_values.get("suction_level") or _vac_attrs.get("fan_speed"),
        "carpet_policy": _carpet_policy,
        "task_scope": _task_scope,
        "adaptive_mode": _adaptive_mode,
        "detergent_mode": _det_mode,
        "wash_area_threshold_m2": setting_values.get("wash_area_threshold") or setting_values.get("wash_area_threshold_m2"),
        "wash_time_threshold_min": (
            setting_values.get("wash_time_threshold")
            or setting_values.get("wash_time_threshold_min")
            or setting_values.get("mop_wash_interval")
        ),
    }
    # Area arriving on entry to the wash describes the preceding floor interval;
    # wash-only changes to settings must not create a new floor bucket.
    if curr_status in MOP_WASH_STATES or curr_dock_status in DOCK_WASH_STATES:
        holder = state.get("cycle_setting_buckets") or {}
        previous_combo = (holder.get("combos") or {}).get(holder.get("last_floor_combo_key"))
        if isinstance(previous_combo, dict) and isinstance(previous_combo.get("settings"), dict):
            for key in ("water_level", "route", "cleaning_mode"):
                state[_PASS_SETTINGS_KEY][key] = previous_combo["settings"].get(key)
    state["setting_model_unseen"] = False
    if run_mode != "sequential" and not plumbed_supply:
        model_log, all_seen = estimation.setting_log_factor(estimation.active_setting_model(state), run_features)
        if model_log is not None:
            calibration_factor = _clamp(math.exp(model_log), MIN_CALIBRATION_FACTOR, MAX_CALIBRATION_FACTOR)
            state["setting_model_unseen"] = not all_seen
        elif (not int(state.get("calibration_samples") or 0)
              and device.get("accounting_evidence") == estimation.LABELED_ESTIMATE):
            # G2: use the unconfirmed repeatability scale once 3 agreeing
            # empty-to-empty cycles established it (never overriding confirmed
            # calibration, robot_pooled, firmware_carried or a setting model).
            unconf = (
                estimation.unconfirmed_factor(state)
                if state.get("calibration_basis") not in {"robot_pooled", "firmware_carried"}
                else None
            )
            if unconf is not None:
                calibration_factor = _clamp(unconf, MIN_CALIBRATION_FACTOR, MAX_CALIBRATION_FACTOR)
            else:
                # Before the first tank of a labelled estimate: the structural prior
                # of the settings (two passes, a deep route) on top of the robot's
                # scale. A rate of your own, or a combination with tanks of its own,
                # already includes it.
                calibration_factor = _clamp(calibration_factor * math.exp(estimation.prior_log_factor(run_features)),
                                            MIN_CALIBRATION_FACTOR, MAX_CALIBRATION_FACTOR)
    # The scale charges are multiplied by, unless a later rule forces a rate.
    model_scale = None if plumbed_supply or run_mode == "sequential" else calibration_factor
    usage_per_minute = _mapping_number(
        device.get("usage_ml_per_active_minute"), rate_key
    )
    wash_volume_base = _positive_number(device.get("wash_volume_ml"))
    wash_volume = (
        wash_volume_base * calibration_factor
        if wash_volume_base is not None
        else None
    )
    # A whole-cycle dose already includes dock washes. Separate wash dosing is
    # permitted only when the user confirms the floor dose excludes washes.
    wash_covered_by_cycle_rate = False
    if (usage_per_m2 is not None or usage_per_minute is not None) and device.get("calibration_scope") != "floor_only":
        wash_covered_by_cycle_rate = True
        wash_volume = None

    evidence = device.get("accounting_evidence")
    time_evidence = device.get("time_accounting_evidence") or evidence
    if not plumbed_supply and int(state.get("calibration_samples") or 0) > 0:
        evidence = "device_calibrated"
        time_evidence = "device_calibrated"

    last_tick = _positive_number(state.get("last_tick_ts"))
    # First observation after a refill made at the dock, before any tick read
    # the new baseline (a task started within the heartbeat interval): the
    # cleaned-area counter still shows the previous run, not new exposure.
    reset_ts = _positive_number(state.get("last_reset_ts"))
    first_after_dock_refill = bool(
        last_tick is None and reset_ts is not None and state.get("last_area") is None
        and not state.get("area_gap") and not state.get("gap_started_ts")
        and state.get("last_status") in {"docked", "charging", "charging_complete", "charging_completed"}
        and 0 <= now_ts - reset_ts <= MAX_ACTIVE_INTERVAL_SECONDS * 1000)
    _preserve_dreame_lock = bool(
        dreame
        and _is_dreame_degradable_rate_path(device, device.get("accounting_evidence"))
        and not unproven_dreame_shortcut
    )
    if last_tick is not None and (now_ts < last_tick or now_ts - last_tick > MAX_ACTIVE_INTERVAL_SECONDS * 1000):
        _open_observation_gap(state, min(last_tick, now_ts), preserve_dreame_lock=_preserve_dreame_lock)
        state.update(last_duration_seconds=None, last_mopped_distance_m=None, last_distance_wet=False, area_gap=True,
                     duration_gap=True, last_water_volume_ml=None, session_exposure_complete=False,
                     verified_wash_active=False, last_completed_wash_count=None)
    if curr_area is None and (device.get("area_sensor") or device.get("area_attribute")):
        if not (tapovac and usage_per_m2 is None and curr_duration_seconds is not None):
            _open_observation_gap(state, int(last_tick or now_ts), preserve_dreame_lock=_preserve_dreame_lock)

    # A short gap with the same settings and a continuous area counter keeps the
    # tank complete: the cumulative counter still carries the cleaned area.
    bridge_area = False
    previous_rate_settings = state.get("last_rate_settings") or {}
    rate_settings = {"cleaning_mode": cleaning_mode, "mop_mode": mop_mode, "mop_intensity": mop_intensity}
    gap_started = _positive_number(state.get("gap_started_ts"))
    if gap_started is not None and (curr_area is not None or not (device.get("area_sensor") or device.get("area_attribute"))):
        gap_exposure = bool(state.get("gap_exposure_possible"))
        last_area_seen = _float_or_none(state.get("last_area"))
        ceiling_m2 = _positive_number(device.get("area_anomaly_ceiling_m2")) or DEFAULT_AREA_ANOMALY_CEILING_M2
        continuous = (curr_area is not None and last_area_seen is not None
                      and -AREA_COUNTER_JITTER_M2 <= curr_area - last_area_seen <= ceiling_m2)
        gap_seconds = (now_ts - gap_started) / 1000
        area_rate = _positive_number(state.get("area_rate_m2_per_s"))
        kept_pace = gap_seconds <= BRIDGE_UNCHECKED_SECONDS or (
            continuous and area_rate is not None
            and curr_area - last_area_seen > BRIDGE_MIN_AREA_PACE * area_rate * gap_seconds)
        if (gap_exposure and continuous and kept_pace and gap_seconds <= BRIDGE_GAP_MAX_SECONDS
                and state.get("last_rate_settings") == rate_settings):
            bridge_area = True

        elif gap_exposure:
            state["accounting_incomplete"] = True
            state.update(session_accounting_valid=False, session_water_broken=True)
            _record_accounting(state, "unknown", None, None, "gap_not_bridged")
        state["gap_started_ts"] = None
        state["gap_exposure_possible"] = False
        dirty = True
    if curr_area is not None or not (device.get("area_sensor") or device.get("area_attribute")):
        state["last_rate_settings"] = rate_settings

    # Registry loss must not silently erase a previously observed axis and
    # requalify the tank under a less-specific context. Keep its slot unknown.
    previous_keys = set(state.get("observed_setting_keys") or [])
    current_keys = set(observed_settings)
    for key in previous_keys - current_keys:
        observed_settings[key] = {"value": None, "unit": None, "min": None, "max": None, "source": None, "source_registry_id": None, "source_entity": None}
    # The area counter proves only exposure, not the setting in effect across
    # the gap. Dreame locked selects need a complete, matching snapshot at both
    # ends; equal unknowns are not confirmation.
    labeled_estimate_path = _is_labeled_estimate_path(device, evidence)
    dreame_degradable_rate_path = dreame and _is_dreame_degradable_rate_path(device, evidence)
    if bridge_area and dreame:
        known = all(item.get("value") is not None for item in observed_settings.values())
        prior = state.get("dreame_gap_observed_digest")
        prior_vals = state.get("dreame_gap_observed_values")
        if used_locked_value or not known or prior is None or prior != _digest(observed_settings):
            # Reject bridging if any known control actually changed compared to the
            # pre-gap snapshot, or if controls were already unknown without a lock.
            if isinstance(prior_vals, dict):
                real_change = any(
                    k in prior_vals and item.get("value") is not None and item.get("value") != prior_vals[k]
                    for k, item in observed_settings.items()
                )
            else:
                real_change = (
                    not used_locked_value
                    and known
                    and prior is not None
                    and prior != _digest(observed_settings)
                )
            can_bridge_locked = (
                dreame_degradable_rate_path
                and not unproven_dreame_shortcut
                and not real_change
                and (prior is not None or bool(prior_vals))
            )
            if can_bridge_locked:
                _mark_cycle_degraded(state, "gap_bridged_locked_settings")
                state.update(session_accounting_valid=False, session_exposure_complete=False)
            else:
                bridge_area = False
                state.update(accounting_incomplete=True, session_accounting_valid=False, session_water_broken=True)
                _record_accounting(state, "unknown", None, None, "gap_not_bridged")
    if gap_started is not None and curr_area is not None:
        state.pop("dreame_gap_observed_digest", None)
        state.pop("dreame_gap_observed_values", None)
    if bridge_area:
        state["bridged_gaps"] = int(state.get("bridged_gaps") or 0) + 1
        _record_accounting(state, "area", None, evidence, "gap_bridged")
    if observed_settings:
        state["observed_setting_keys"] = sorted(previous_keys | current_keys)

        if not settled_dock:
            task_obs = dict(state.get("task_last_observed_settings") or {})
            for key, item in observed_settings.items():
                if item.get("value") is not None:
                    task_obs[key] = deepcopy(item)
            state["task_last_observed_settings"] = task_obs

        live_settings["observed_settings"] = observed_settings
        # A bound control that disappears is not the same as "off". Until it
        # returns, a full-to-empty cycle cannot be used to learn a rate.
        missing_obs = [key for key, item in observed_settings.items()
                       if item["value"] is None and key not in hidden_before_task]
        if missing_obs:
            if settled_dock:
                # This is not a usable learning context, but no water exposure
                # was observed in this interval. Do not invalidate the balance.
                if state.get("nominal_time_start_pending"):
                    state["nominal_time_waiting_for_settings"] = True
            elif (labeled_estimate_path or dreame_degradable_rate_path) and not unproven_dreame_shortcut:
                _mark_cycle_degraded(state, "observed_setting_unavailable")
                state.update(session_accounting_valid=False, session_exposure_complete=False)
                _record_accounting(state, "context", None, evidence, "observed_setting_unavailable")
            else:
                state.update(accounting_incomplete=True, session_accounting_valid=False,
                             session_exposure_complete=False, session_water_broken=True)
                _record_accounting(state, "context", None, None, "observed_setting_unavailable")
    consumption_context = deepcopy(device.get("consumption_context") or {
        "model_id": device.get("profile_key"), "sku": device.get("sku"),
        "dock_variant": device.get("dock_variant"), "firmware": device.get("firmware"),
        "integration_id": device.get("integration_adapter"),
        "integration_version": device.get("integration_version"),
        "reservoir": device.get("tracked_reservoir"), "action": "floor_mopping",
        "settings": dict.fromkeys(CONSUMPTION_SETTINGS),
    })
    if isinstance(consumption_context, dict) and observed_settings:
        consumption_context["observed_settings"] = deepcopy(observed_settings)
        consumption_context["signal_contract_version"] = device.get("signal_contract_version")
    if isinstance(consumption_context, dict) and device.get("observed_firmware") is not None:
        consumption_context["firmware"] = device["observed_firmware"]
    field_sources = {key: "configured" if consumption_context.get(key) else "not_exposed"
                     for key in ("sku", "dock_variant", "firmware", "integration_version")}
    if device.get("observed_firmware") is not None:
        field_sources["firmware"] = "observed"
    field_sources.update({key: "configured" if consumption_context.get("settings", {}).get(key) else "not_exposed"
                          for key in CONSUMPTION_SETTINGS})
    plan = device.get("measurement_plan") or {}
    if consumption_context and plan.get("confirmed") is True:
        # Deep copies captured at collection survive subsequent plan edits.
        for key in ("sku", "dock_variant", "firmware", "integration_version"):
            if not consumption_context.get(key) and plan.get(key):
                consumption_context[key] = plan[key]
                field_sources[key] = "declared"
        for key, value in plan.get("settings", {}).items():
            if not consumption_context.setdefault("settings", {}).get(key) and value:
                consumption_context["settings"][key] = value
                field_sources[key] = "declared"
    whole_cycle_calibration = None
    split_rates = None
    split_floor_identity = None
    auto_profile = None
    closing_whole_cycle = False
    whole_cycle_fallback = False
    if isinstance(consumption_context, dict) and consumption_context:
        settings_context = consumption_context.setdefault("settings", {})
        if isinstance(settings_context, dict):
            for setting, role in (("mop_mode", "mop_mode_entity"),
                                  ("water_level", "mop_intensity_entity"),
                                  ("cleaning_mode", "cleaning_mode_entity")):
                if device.get(role):
                    settings_context[setting] = (cleaning_mode if setting == "cleaning_mode" else
                                                 mop_intensity if setting == "water_level" else
                                                 _normalized_signal(_state_value(hass, device[role])))
            if device.get("mop_intensity_attribute"):
                settings_context["water_level"] = mop_intensity
            for setting in CONSUMPTION_SETTINGS:
                if setting != "cleaning_mode" and device.get(setting + "_entity"):
                    role = setting + "_entity"
                    settings_context[setting] = live_settings.get(role, _normalized_signal(_state_value(hass, device[role])))
        # Dreame exposes frequency type and numeric thresholds separately.
        # Preserve exact observed controls in the existing frequency axis: a
        # threshold change must never reuse an earlier setting's calibration.
        thresholds = {key: _normalized_signal(_state_value(hass, device[role]))
                      for key, role in (("area_m2", "wash_area_threshold_entity"),
                                        ("time_min", "wash_time_threshold_entity"))
                      if device.get(role)}
        if thresholds and isinstance(settings_context, dict):
            settings_context["wash_frequency"] = json.dumps(
                {"type": settings_context.get("wash_frequency"), **thresholds},
                sort_keys=True, separators=(",", ":"))
        for setting in CONSUMPTION_SETTINGS:
            role = "mop_intensity_entity" if setting == "water_level" else setting + "_entity"
            if device.get(role) or (setting == "water_level" and device.get("mop_intensity_attribute")):
                field_sources[setting] = "observed" if settings_context.get(setting) is not None else "unavailable"
        consumption_context["field_sources"] = field_sources
        consumption_context["device_id"] = device.get("measurement_identity") or vacuum_entity
        previous_area = _float_or_none(state.get("last_area"))
        previous_duration = _float_or_none(state.get("last_duration_seconds"))
        reservoir_matches = not device.get("tracked_reservoir") or device["tracked_reservoir"] == consumption_context.get("reservoir")
        personal = device.get("consumption_calibration")
        records = list(personal) if isinstance(personal, list) else [personal]
        # Explicitly opting in to a named former sensor is distinct from a
        # temporary missing sample. The next full refill supplies the anchor.
        former_sensor = device.get("physical_learning_source_sensor")
        removed_ts = state.get("physical_sensor_removed_ts")
        binding = {"volume": former_sensor, "area": device.get("area_sensor") or device.get("area_attribute"),
                   "area_kind": "sensor" if device.get("area_sensor") else "attribute"}
        auto_profile = None
        if (not device.get("water_volume_sensor") and isinstance(former_sensor, str)
                and former_sensor == state.get("physical_sensor_last_bound")
                and _positive_number(removed_ts) and state.get("cycle_full_confirmed") is True
                and _number(state.get("last_reset_ts"), 0) > removed_ts
                and reservoir_matches):
            auto_profile = physical_learning.profile(state.get("physical_learning") or {},
                context=consumption_context, binding=binding, reservoir=device.get("tracked_reservoir"))
        # Existing personal records and approved public profiles take priority.
        verified = consumption_profiles.CONSUMPTION_SNAPSHOT.get("profiles") or []
        has_verified = any(consumption_profiles._valid_consumption_record(r)
            and _compatible_context(consumption_context, r["context"]) for r in verified)
        has_personal = any(_valid_consumption_record(r, personal=True)
            and r.get("device_id") == consumption_context["device_id"]
            and _compatible_context(consumption_context, r["context"]) for r in records)
        if auto_profile and not has_personal and not has_verified:
            records.append(auto_profile)
        matches = []
        for record in records:
            if (not _valid_consumption_record(record, personal=True)
                    or record.get("device_id") != consumption_context["device_id"]
                    or record.get("scope") != "whole_cycle"):
                continue
            # Physical whole-cycle measurements have their own action. Older
            # private profiles used floor_mopping; preserve their exact context.
            candidate_context = {**consumption_context, "action": record["context"]["action"]}
            if (record["context"]["action"] in {"whole_cycle", "floor_mopping"}
                    and _compatible_context(candidate_context, record["context"])):
                matches.append((record, candidate_context))
        pinned = state.get("session_whole_calibration")
        historical_context = state.get("session_context")
        if (state.get("session_start_ts") and isinstance(pinned, dict)
                and _physical_profile_identity(pinned) is not None
                and any(_physical_profile_identity(pinned) == _physical_profile_identity(record)
                        for record in records)
                and isinstance(historical_context, dict)
                and curr_status in _SESSION_END_STATES
                and not _is_cleaning(vac_state, curr_status, cleaning_active)
                and curr_area == previous_area
                and state.get("last_floor_ts")
                and 0 <= now_ts - state["last_floor_ts"] <= MAX_ACTIVE_INTERVAL_SECONDS * 1000):
            restored_context = deepcopy(consumption_context)
            restored_context["action"] = historical_context.get("action")
            for key in ("mop_mode", "water_level", "cleaning_mode"):
                restored_context["settings"][key] = historical_context["settings"].get(key)
            if _compatible_context(restored_context, historical_context):
                matches = [(pinned, restored_context)]
                closing_whole_cycle = True
        if reservoir_matches and len(matches) == 1 and not plumbed_supply:
            whole_cycle_calibration, consumption_context = matches[0]
            # Keep an available labelled predictor while a measured whole-cycle
            # profile is awaiting its complete exposure/domain check.
            whole_cycle_fallback = usage_per_m2 is not None or usage_per_minute is not None
            if not whole_cycle_fallback:
                usage_per_m2 = usage_per_minute = wash_volume = None
        resolution = resolve_consumption_profile(
            consumption_context,
            {"area_m2": curr_area - previous_area if curr_area is not None and previous_area is not None else None,
             "time_minutes": (curr_duration_seconds - previous_duration) / 60
                 if curr_duration_seconds is not None and previous_duration is not None else None},
            records,
        )
        if not reservoir_matches:
            resolution = {**resolution, "source": "unknown", "method": None, "coefficient": None,
                          "scope": None, "reason": "context_reservoir_mismatch"}
        state["consumption_resolution"] = resolution
        # Legacy authored calibration remains authoritative. Shared model rates
        # are only used when no authored coefficient is already effective.
        if usage_per_m2 is None and usage_per_minute is None and wash_volume is None:
            if resolution.get("scope") == "floor_only":
                if resolution["method"] == "area":
                    usage_per_m2 = resolution["coefficient"]
                elif resolution["method"] == "time":
                    usage_per_minute = resolution["coefficient"]
                evidence = resolution["source"]
                time_evidence = evidence
                calibration_factor = 1
                model_scale = None
            elif resolution.get("source") not in {"unknown", "manufacturer_data"} and whole_cycle_calibration is None:
                state["consumption_resolution"] = {**resolution, "source": "unknown", "reason": "action_accounting_required"}
        # Resolve against this tick's observed controls, never the previous
        # observation's cached identity. A configured volume sensor remains
        # authoritative even while its current reading is unavailable.
        samples = (device.get("split_measurements") or []) + (state.get("split_sensor_measurements") or [])
        split_identity = split_observation.identity(device, consumption_context, live_settings)
        if split_identity is not None:
            split_floor_identity = _digest({k: split_identity.get(k) for k in
                                            ("robot", "station", "reservoir", "floor_context")})
        split_allowed = bool(samples and reservoir_matches and not plumbed_supply
                and not device.get("water_volume_sensor") and whole_cycle_calibration is None
                and resolution.get("scope") != "whole_cycle"
                and not wash_covered_by_cycle_rate)
        state["split_resolution"] = {"sample_count": len(samples),
            "reason": ("no_samples" if not samples else "context_unavailable" if split_identity is None
                       else "source_or_scope_precedence" if not split_allowed else "no_compatible_rate")}
        if split_allowed:
            from . import split_learning
            split_rates = split_learning.resolve(samples, split_identity)
            if any(_positive_number((split_rates or {}).get(key)) is not None for key in
                   ("floor_ml_per_m2", "wash_ml_per_completed_action")):
                state["split_resolution"] = {"sample_count": len(samples), "reason": "qualified",
                    "floor_ml_per_m2": split_rates.get("floor_ml_per_m2"),
                    "wash_ml_per_completed_action": split_rates.get("wash_ml_per_completed_action")}
            if not isinstance(split_rates, dict):
                split_rates = None
            floor_rate = _positive_number((split_rates or {}).get("floor_ml_per_m2"))
            # The generic prior of an unknown model (audit J2 R3) yields to measurements.
            generic = device.get("estimate_basis") == "generic_prior" and evidence == estimation.LABELED_ESTIMATE
            if (floor_rate is not None and ((usage_per_m2 is None and usage_per_minute is None
                    and not device.get("usage_ml_per_m2")
                    and not device.get("usage_ml_per_active_minute")
                    and device.get("wash_volume_ml") is None) or generic)):
                usage_per_m2 = floor_rate
                calibration_factor = intensity_factor = 1
                model_scale = None
                evidence = "split_learning"
                if generic:
                    usage_per_minute = None
                    if _positive_number((split_rates or {}).get("wash_ml_per_completed_action")) is not None:
                        wash_volume = None
                state["consumption_resolution"] = {
                    "scope": "floor_only", "method": "area", "coefficient": floor_rate,
                    "source": evidence, "reason": None}
    else:
        consumption_context = None
    # Missing ml/min must not prevent learning independently observed exposure.
    # An area counter without an applicable dose does not replace this path.
    # Generic duration counters lack verified wet-only semantics. This estimates
    # whole-reservoir depletion, including unobserved dock water, not floor flow.
    nominal_time_context = None
    nominal_time_elapsed = None
    nominal_time_applied = False
    nominal_to_area_fallback = False
    nominal_identity_aliases = set(device.get("measurement_identity_aliases") or [])
    nominal_capacity = _device_capacity_ml(device)
    dreame_generic_prior = bool(
        dreame
        and device.get("estimate_basis") == "generic_prior"
        and device.get("accounting_evidence") == estimation.LABELED_ESTIMATE
        and evidence in {estimation.LABELED_ESTIMATE, "device_calibrated"}
    )
    nominal_eligible = bool(
        consumption_context and nominal_capacity and reservoir_matches
        and device.get("tracked_reservoir") not in {"robot_dirty", "dock_dirty", "detergent"}
        and (device.get("cleaning_mode_entity") or (tapovac and device.get("mop_mode_entity")))
        and not device.get("water_volume_sensor")
        and (tapovac or not any(device.get(key) for key in ("duration_sensor", "duration_attribute")))
        and not (distance_sensor and distance_rate is not None)
        and (usage_per_m2 is None or dreame_generic_prior
             or (not tapovac and not (device.get("area_sensor") or device.get("area_attribute"))))
        and usage_per_minute is None and whole_cycle_calibration is None)
    if nominal_eligible:
        nominal_time_context = deepcopy(consumption_context)
        nominal_time_context.pop("field_sources", None)
        nominal_time_context.pop("action", None)
        nominal_time_context["device_id"] = device.get("measurement_identity") or vacuum_entity
        if tapovac:
            nominal_time_context["time_observation"] = "clean_time_min"
        if dreame and not pending:
            deferred = state.pop("dreame_pending_nominal_sample", None)
            if (isinstance(deferred, dict) and not lock_failed
                    and deferred.get("reset") == (state.get("last_reset_ts") or 0)
                    and deferred.get("contexts") == (state.get("nominal_time_learning") or {}).get("contexts")
                    and all(item.get("value") is not None for item in observed_settings.values())
                    and nominal_time_learning.same_context(deferred.get("context"), nominal_time_context,
                                                           nominal_identity_aliases)):
                state["nominal_time_learning"] = deferred["result"]
        known_mode = bool(cleaning_mode and (_recognized_mop_cleaning_mode(cleaning_mode)
            or cleaning_mode in _MOP_DISABLED_MODES or "vacuum_only" in cleaning_mode))
        if tapovac and not device.get("cleaning_mode_entity") and device.get("mop_mode_entity"):
            known_mode = bool(mop_mode and (mop_mode in _MOP_DISABLED_MODES
                or _is_mop_active(None, mop_mode, None, require_evidence=True)))
        if observed_settings and any(item["value"] is None for item in observed_settings.values()):
            known_mode = False
        learning = state.get("nominal_time_learning") or {}
        waiting = bool(state.get("nominal_time_waiting_for_settings"))
        defer_start = waiting and settled_dock and not known_mode
        start_pending = bool(state.get("nominal_time_start_pending")) and not defer_start
        if start_pending:
            state.pop("nominal_time_start_pending", None)
            state.pop("nominal_time_waiting_for_settings", None)
        if start_pending and (not waiting or (settled_dock and known_mode)):
            if not dreame_generic_prior or _number(state.get("used_ml"), 0) == 0:
                learning = nominal_time_learning.start_full(learning,
                    context=nominal_time_context, capacity_ml=nominal_capacity, now_ts=now_ts,
                    residual_percent=_nominal_residual_percent(device))
                initial = nominal_time_learning.resolve(learning, context=nominal_time_context,
                    capacity_ml=nominal_capacity, residual_percent=_nominal_residual_percent(device),
                    identity_aliases=nominal_identity_aliases)
                state["nominal_time_cycle_rate"] = initial["usage_ml_per_active_minute"]
                state["nominal_time_rate_context"] = _digest(nominal_time_context)
        previous_minutes = _number((learning.get("cycle") or {}).get("active_minutes"), 0)
        learning = nominal_time_learning.observe(learning, context=nominal_time_context,
            capacity_ml=nominal_capacity, now_ts=now_ts,
            active=bool(_is_cleaning(vac_state, curr_status, None) and mop_active
                and curr_status not in MOP_WASH_STATES and curr_dock_status not in DOCK_WASH_STATES),
            available=known_mode,
            use_counter=tapovac,
            counter_minutes=curr_duration_seconds / 60 if curr_duration_seconds is not None else None,
            identity_aliases=nominal_identity_aliases)
        current_cycle = learning.get("cycle")
        nominal_time_elapsed = (max(0, current_cycle["active_minutes"] - previous_minutes) * 60
                                if current_cycle else 0)
        state["nominal_time_learning"] = learning
        state["nominal_time_resolution"] = nominal_time_learning.resolve(learning,
            context=nominal_time_context, capacity_ml=nominal_capacity,
            residual_percent=_nominal_residual_percent(device), identity_aliases=nominal_identity_aliases)
        learned_rate = _positive_number(state.get("nominal_time_cycle_rate"))
        previous_context = (learning.get("cycle") or {}).get("context")
        rate_context = state.get("nominal_time_rate_context")
        context_matches = (rate_context == _digest(nominal_time_context) or (
            nominal_time_learning.same_context(previous_context, nominal_time_context, nominal_identity_aliases)
            and rate_context == _digest(previous_context)))
        tank_reset_ts = state.get("last_reset_ts") or 0
        nominal_tank_mode = state.get("nominal_time_tank_mode")
        if not isinstance(nominal_tank_mode, dict) or nominal_tank_mode.get("reset_ts") != tank_reset_ts:
            nominal_tank_mode = None
        nominal_ready = bool(learned_rate and known_mode and context_matches
                             and state["nominal_time_resolution"]["status"] == "active")
        if dreame_generic_prior and nominal_tank_mode is None:
            if _number(state.get("used_ml"), 0) == 0 and nominal_ready:
                nominal_tank_mode = {"reset_ts": tank_reset_ts, "mode": "nominal"}
                state["nominal_time_tank_mode"] = nominal_tank_mode
            elif _number(state.get("used_ml"), 0) > 0:
                # A tank that already charged water without a recorded nominal mode
                # stays on its starting method: keep active 5.18.0 nominal tanks
                # on nominal, and area tanks on area.
                prior_nominal = (
                    (state.get("last_accounting_evidence") == "nominal_full_to_empty_time"
                     or state.get("last_accounting_source") == "active_time")
                    and learned_rate is not None
                    and state["nominal_time_resolution"]["status"] == "active"
                )
                nominal_tank_mode = {"reset_ts": tank_reset_ts, "mode": "nominal" if prior_nominal else "area"}
                state["nominal_time_tank_mode"] = nominal_tank_mode
        locked_mode = nominal_tank_mode.get("mode") if dreame_generic_prior and nominal_tank_mode else None
        if (dreame_generic_prior and locked_mode == "nominal" and not nominal_ready
                and not settled_dock and mop_active
                and (_is_cleaning(vac_state, curr_status, cleaning_active)
                     or _is_cleaning(None, state.get("last_status"), None))):
            # Mode/context changed during active mopping after starting on nominal
            # full-to-empty time: keep prior usage, fall back to area/time estimate
            # for new intervals, widen uncertainty, and refuse to teach calibration.
            nominal_tank_mode = {"reset_ts": tank_reset_ts, "mode": "area", "from_nominal": True}
            state["nominal_time_tank_mode"] = nominal_tank_mode
            locked_mode = "area"
            nominal_to_area_fallback = True
            _mark_cycle_degraded(state, "nominal_time_context_changed")
            state.update(session_accounting_valid=False, session_exposure_complete=False)
            if isinstance(state.get("nominal_time_learning"), dict) and state["nominal_time_learning"].get("cycle"):
                state["nominal_time_learning"] = nominal_time_learning.invalidate(
                    state["nominal_time_learning"], "context_changed")
        if nominal_ready and locked_mode != "area":
            usage_per_m2 = None
            usage_per_minute = learned_rate
            time_evidence = "nominal_full_to_empty_time"
            calibration_factor = 1
            model_scale = None
            # This rate was learned for this exact observed water setting;
            # applying a prior's level multiplier would scale the tank twice.
            intensity_factor = 1
            state["intensity_unmapped"] = None
            evidence = time_evidence
            wash_volume = None
            wash_covered_by_cycle_rate = True
            nominal_time_applied = True
        dirty = True
    elif (not tapovac and (device.get("duration_sensor") or device.get("duration_attribute"))
          and usage_per_minute is None and not device.get("water_volume_sensor")
          and not (distance_sensor and distance_rate is not None)
          and not ((device.get("area_sensor") or device.get("area_attribute")) and usage_per_m2 is not None)):
        # A generic duration counter may include dry travel or dock activity.
        if state.get("nominal_time_learning"):
            state["nominal_time_learning"] = nominal_time_learning.invalidate(
                state["nominal_time_learning"], "duration_counter_semantics_unverified")
        state["nominal_time_resolution"] = {"status": "unavailable", "reason": "duration_counter_semantics_unverified"}
    elif state.get("nominal_time_learning"):
        state["nominal_time_learning"] = nominal_time_learning.invalidate(
            state["nominal_time_learning"], "time_method_replaced")
        state.pop("nominal_time_start_pending", None)
        state["nominal_time_resolution"] = {"status": "unavailable", "reason": "time_method_replaced"}
    if not nominal_eligible:
        state.pop("nominal_time_start_pending", None)
        state.pop("nominal_time_waiting_for_settings", None)
    prev_consumption_context = deepcopy(state.get("last_consumption_context"))
    state["last_consumption_context"] = deepcopy(consumption_context)
    context_values = {key: device.get(key) for key in (
        "profile_key", "model_id", "integration_adapter", "tracked_reservoir", "tracked_capacity_ml",
        "firmware", "sw_version", "sku", "dock_variant", "integration_version",
        "area_sensor", "duration_sensor", "mopped_distance_sensor", "usage_ml_per_m", "water_volume_sensor", "rate_signal",
        "usage_ml_per_m2", "usage_ml_per_active_minute", "wash_volume_ml", "calibration_scope", "water_volume_reservoir"
    )}
    if device.get("community_setting_rates"):
        context_values["community_setting_rates"] = device["community_setting_rates"]
    context_values["live_settings"] = live_settings
    context_values["consumption_context"] = consumption_context
    context_values["consumption_calibration"] = device.get("consumption_calibration")
    context_values["dataset_revision"] = (consumption_profiles.CONSUMPTION_SNAPSHOT.get("dataset_version"), consumption_profiles.CONSUMPTION_SNAPSHOT.get("source_payload_sha256"))
    # The dataset revision identifies the shipped catalogue bytes. An upgrade
    # that does not change this device's rates must not break its baseline.
    interval_values = deepcopy({key: value for key, value in context_values.items() if key != "dataset_revision"})
    if interval_values.get("consumption_context"):
        interval_values["consumption_context"].pop("field_sources", None)
    # Adopt an unchanged pre-projection fingerprint on upgrade, including an
    # already open session. An actual rate/domain/eligibility change matches neither.
    legacy_context = _digest(interval_values)
    personal = device.get("consumption_calibration")
    personal_records = personal if isinstance(personal, list) else [personal]
    identities = [identity for record in personal_records
                  if (identity := _physical_profile_identity(record)) is not None]
    interval_values["consumption_calibration"] = sorted(
        identities, key=lambda item: json.dumps(item, sort_keys=True)) if identities else None
    context = _digest(interval_values)
    # Dock return can restore the next task's controls before publishing the
    # last area. Only those three controls may differ: identity, rates and all
    # other calibration settings must still match the last floor observation.
    mode_independent = deepcopy(interval_values)
    mode_independent["intensity_factor"] = device.get("intensity_factor")
    mode_independent["calibration_factor"] = calibration_factor
    for key in ("cleaning_mode", "mop_mode", "water_level"):
        mode_independent["live_settings"].pop(key, None)
        if mode_independent.get("consumption_context"):
            mode_independent["consumption_context"]["settings"].pop(key, None)
    floor_identity = _digest(mode_independent)
    floor_settings = state.get("last_floor_rate_settings") or {}
    floor_ts = _positive_number(state.get("last_floor_ts"))
    closing_floor = bool(
        state.get("session_start_ts") and floor_ts is not None
        and 0 <= now_ts - floor_ts <= MAX_ACTIVE_INTERVAL_SECONDS * 1000
        and curr_status in {"returning_home", "returning", "docking", "docked", "charging", "completed", "charging_complete", "charging_completed"}
        and not _is_cleaning(vac_state, curr_status, None)
        and state.get("last_floor_identity") == floor_identity
        and device.get("calibration_scope") == "floor_only"
        # Native Tapo cannot reuse a stale programme after unlink/control
        # loss, nor turn mounted-only telemetry into a valid final interval.
        and (device.get("integration_adapter") != "tapo_rv30" or mop_active)
        and whole_cycle_calibration is None and not device.get("water_volume_sensor")
        and curr_area is not None and _positive_number(state.get("last_floor_usage_per_m2")) is not None
        and (state.get("last_floor_evidence") != "split_learning" or
             (split_floor_identity == state.get("last_floor_split_identity") and
              _positive_number((split_rates or {}).get("floor_ml_per_m2")) == state.get("last_floor_usage_per_m2")))
    )
    if closing_floor:
        # Reuse the resolved dose, including numeric output ranges and strict
        # floor profiles. Re-resolving raw restored controls loses that dose.
        usage_per_m2 = state["last_floor_usage_per_m2"]
        intensity_factor = state.get("last_floor_intensity_factor")
        evidence = state.get("last_floor_evidence")
        mop_active = _is_mop_active(
            floor_settings.get("cleaning_mode"), floor_settings.get("mop_mode"),
            mop_attached, water_box_attached,
            mop_intensity=floor_settings.get("mop_intensity"),
            intensity_is_evidence=bool(device.get("mop_intensity_is_evidence")),
            require_evidence=bool(device.get("mop_evidence_required")),
            attachment_is_evidence=device.get("mop_attachment_is_evidence") is not False)
        if (state.get("last_floor_sequential_estimate") and _is_sequential_plan(floor_settings.get("cleaning_mode"))
                and mop_attached is not False and water_box_attached is not False):
            # The last interval of a vacuum-then-mop run keeps its labelled estimate.
            mop_active = sequential_estimate = True
    calibration_values = {key: device.get(key) for key in _CALIBRATION_IDENTITY_KEYS}
    calibration_values["intensity_factor"] = device.get("intensity_factor")
    if device.get("community_setting_rates"):
        calibration_values["community_setting_rates"] = device["community_setting_rates"]
    if consumption_context:
        calibration_values["identity"] = {key: consumption_context.get(key) for key in
            ("sku", "dock_variant", "firmware", "integration_version")}
        calibration_values["unsegmented_settings"] = {key:value for key,value in
            consumption_context.get("settings", {}).items()
            if key not in {"mop_mode", "water_level", "cleaning_mode"}}
        if observed_settings:
            calibration_values["observed_settings"] = observed_settings
            calibration_values["signal_contract_version"] = device.get("signal_contract_version")
    calibration_context = _digest(calibration_values)
    # The robot and its rates without the settings: combinations of one
    # identity may share what the robot learned (5.17.0), others never do.
    calibration_identity = _digest({key: calibration_values.get(key) for key in
                                    (*_CALIBRATION_IDENTITY_KEYS, "intensity_factor", "identity")})
    if device.get("community_setting_rates"):
        calibration_identity = _digest({"identity": calibration_identity,
                                        "community_setting_rates": device["community_setting_rates"]})
    hw_identity_values = {key: calibration_values.get(key) for key in
                          (*_CALIBRATION_IDENTITY_KEYS, "intensity_factor")}
    if isinstance(calibration_values.get("identity"), dict):
        hw_identity_values["identity"] = {
            k: v for k, v in calibration_values["identity"].items() if k != "firmware"
        }
    calibration_hardware_identity = _digest(hw_identity_values)
    old_calibration_identity = state.get("accounting_calibration_identity")
    old_calibration_hardware_identity = state.get("accounting_calibration_hardware_identity")
    if old_calibration_hardware_identity is None and old_calibration_identity is not None:
        # Upgrade from 5.18.0: reconstruct previous identity (including its old
        # firmware) and strip firmware only if the digest matches exactly, proving
        # nothing other than firmware changed since 5.18.0.
        prev_id = {key: calibration_values.get(key) for key in
                   (*_CALIBRATION_IDENTITY_KEYS, "intensity_factor")}
        if isinstance(prev_consumption_context, dict):
            prev_id["identity"] = {
                k: prev_consumption_context.get(k) for k in ("sku", "dock_variant", "firmware", "integration_version")
            }
        if _digest(prev_id) == old_calibration_identity:
            prev_hw = dict(prev_id)
            if isinstance(prev_id.get("identity"), dict):
                prev_hw["identity"] = {k: v for k, v in prev_id["identity"].items() if k != "firmware"}
            old_calibration_hardware_identity = _digest(prev_hw)
    prev_profile_key = state.get("accounting_calibration_profile_key")
    state["accounting_calibration_identity"] = calibration_identity
    state["accounting_calibration_hardware_identity"] = calibration_hardware_identity
    state["accounting_calibration_profile_key"] = calibration_values.get("profile_key")
    old_interval_context = state.get("accounting_interval_context")
    old_calibration_context = state.get("accounting_calibration_context")
    if old_calibration_context is not None and old_calibration_context != calibration_context:
        catalog_delta = _match_catalog_upgrade_context(
            device, state, calibration_values, old_calibration_context, prev_profile_key=prev_profile_key
        )
        if catalog_delta is not None:
            # K1: only the shipped catalog changed (e.g. model newly matched or 7 vs 7.0).
            # Migrate the calibration identity in place without resetting learned scale or
            # invalidating the current tank.
            bank = state.get("nominal_calibration_contexts")
            if isinstance(bank, dict):
                new_bank: dict[str, Any] = {}
                for bkey, bval in bank.items():
                    target_key = calibration_context if bkey == old_calibration_context else bkey
                    if isinstance(bval, dict) and bval.get("identity") == old_calibration_identity:
                        bval = {**bval, "identity": calibration_identity, "hardware_identity": calibration_hardware_identity}
                    new_bank[target_key] = bval
                state["nominal_calibration_contexts"] = new_bank
            for ctx_field in ("calibration_pending_context", "calibration_partial_refill_context"):
                if state.get(ctx_field) == old_calibration_context:
                    state[ctx_field] = calibration_context
            seq_cal = state.get("calibration_sequential")
            if isinstance(seq_cal, dict) and seq_cal.get("pending_context") == old_calibration_context:
                state["calibration_sequential"] = {**seq_cal, "pending_context": calibration_context}
            old_calibration_context = calibration_context
            old_calibration_identity = calibration_identity
            old_calibration_hardware_identity = calibration_hardware_identity
            # Also migrate the open interval context when only those catalog fields changed.
            if old_interval_context is not None and old_interval_context not in (context, legacy_context):
                cand_iv = deepcopy(interval_values)
                for k, v in catalog_delta.items():
                    cand_iv[k] = v
                if _raw_digest(cand_iv) == old_interval_context or _digest(cand_iv) == old_interval_context:
                    old_interval_context = context
                elif isinstance(cand_iv.get("consumption_context"), dict):
                    cand_iv_legacy = deepcopy(cand_iv)
                    if _raw_digest(cand_iv_legacy) == old_interval_context:
                        old_interval_context = context
        elif (device.get("profile_locked") or device.get("profile_source") == "locked_override") and isinstance(
            state.get("learned_base_rates"), dict
        ) and state["learned_base_rates"].get("profile_key") != device.get("profile_key"):
            # K1: user explicitly switched locked profile — drop snapshot from the old profile.
            state.pop("learned_base_rates", None)
    elif old_interval_context is not None and old_interval_context not in (context, legacy_context):
        if _raw_digest(interval_values) == old_interval_context or _raw_digest(context_values) == old_interval_context:
            old_interval_context = context
    # The rates of this context, kept so that a later setting change can bound
    # the interval it splits (see the context change below).
    previous_crossing_rates = state.get("last_floor_crossing_rates")
    state[_PASS_FACTOR_KEY] = calibration_factor if model_scale is not None and calibration_factor == model_scale else None
    crossing_binding = _digest({key: device.get(key) for key in _CROSSING_BINDING_KEYS})
    crossing_per_minute = usage_per_minute
    if (crossing_per_minute is None and usage_per_m2 is not None and not nominal_time_applied
            and device.get("estimate_basis") in estimation.ESTIMATE_BASES
            and not (device.get("area_sensor") or device.get("area_attribute"))
            and not device.get("water_volume_sensor") and not device.get("usage_ml_per_active_minute")):
        # The labelled time estimate charged further down (robots without an
        # area counter, e.g. over Matter) also bounds a setting change (5.17.0).
        crossing_per_minute = estimation.time_prior_ml_per_minute(usage_per_m2)
    crossing_intensity_factor = intensity_factor
    was_or_is_cleaning_now = (
        _is_cleaning(vac_state, curr_status, cleaning_active)
        or _is_cleaning(None, state.get("last_status"), None)
    )
    if (crossing_intensity_factor is None and (unmapped_intensity is not None or missing_intensity_signal)
            and isinstance(device.get("intensity_factor"), dict)
            and (_is_labeled_estimate_path(device, evidence, whole_cycle_calibration)
                 or (dreame and _is_dreame_degradable_rate_path(device, evidence, whole_cycle_calibration)))):
        fallback_intensity = _positive_number(state.get("task_last_intensity_factor"))
        crossing_intensity_factor = fallback_intensity if fallback_intensity is not None else 1.0
        if mop_active and was_or_is_cleaning_now:
            _mark_cycle_degraded(
                state,
                "unmapped_intensity" if unmapped_intensity is not None else "observed_setting_unavailable",
            )
            state.update(session_accounting_valid=False, session_exposure_complete=False)
    if (missing_rate_signal and (_is_labeled_estimate_path(device, evidence, whole_cycle_calibration)
                                 or (dreame and _is_dreame_degradable_rate_path(device, evidence, whole_cycle_calibration)))
            and mop_active and was_or_is_cleaning_now):
        _mark_cycle_degraded(state, "observed_setting_unavailable")
        state.update(session_accounting_valid=False, session_exposure_complete=False)
    crossing_area_rate, crossing_time_rate = _crossing_rates(
        device, mop_active=mop_active, usage_per_m2=usage_per_m2, usage_per_minute=crossing_per_minute,
        calibration_factor=calibration_factor, intensity_factor=crossing_intensity_factor,
        whole_cycle=whole_cycle_calibration, nominal_time=nominal_time_applied)
    state["last_floor_crossing_rates"] = {"context": context, "binding": crossing_binding,
                                          "area": crossing_area_rate, "time": crossing_time_rate}
    state["accounting_context"] = _digest(context_values)
    state["accounting_interval_context"] = context
    state["accounting_calibration_context"] = calibration_context
    # 5.6 state has only the legacy hash; the first 5.7 pass adopts it silently.
    if old_interval_context is not None and old_interval_context not in (context, legacy_context) and not closing_floor and not closing_whole_cycle:
        if isinstance(state.get("split_session_observation"), dict):
            state["split_session_observation"]["valid"] = False
        if isinstance(state.get("physical_learning"), dict) and state["physical_learning"].get("cycle"):
            state["physical_learning"] = {**state["physical_learning"], "cycle": None,
                                          "blocked_session_id": state.get("session_start_ts"),
                                          "reason": "physical_context_or_binding_changed"}
        # Rebaselining discards a setting-crossing interval. If that interval
        # could have used water, the tank is no longer a complete learning
        # sample, even though later intervals can continue to be recorded.
        previous_mop_active = _is_mop_active(
            previous_rate_settings.get("cleaning_mode"),
            previous_rate_settings.get("mop_mode"), None,
            mop_intensity=previous_rate_settings.get("mop_intensity"),
            intensity_is_evidence=bool(device.get("mop_intensity_is_evidence")),
            require_evidence=bool(device.get("mop_evidence_required")))
        previous_area = _float_or_none(state.get("last_area"))
        previous_duration = _float_or_none(state.get("last_duration_seconds"))
        exposure_changed = (curr_area is not None and previous_area is not None
                            and curr_area - previous_area > AREA_COUNTER_JITTER_M2)
        if curr_area is None:
            exposure_changed = (
                curr_duration_seconds is not None and previous_duration is not None
                and curr_duration_seconds > previous_duration) or (
                not (device.get("duration_sensor") or device.get("duration_attribute"))
                and now_ts > _number(state.get("last_tick_ts"), now_ts))
        was_or_is_cleaning = (_is_cleaning(None, state.get("last_status"))
                              or _is_cleaning(vac_state, curr_status, cleaning_active))
        lost_exposure = exposure_changed and was_or_is_cleaning and (mop_active or previous_mop_active)
        # A setting the robot changes during a run (a room with its own mode or
        # water level) is a segment boundary. The counter interval that spans
        # the change is charged at the higher of both rates. Only an interval
        # that cannot be bounded leaves the balance incomplete.
        crossing = None
        if lost_exposure:
            crossing = _setting_crossing(
                state, device, previous_crossing_rates, old_interval_context, crossing_binding,
                curr_area=curr_area, previous_area=previous_area,
                curr_duration_seconds=curr_duration_seconds, previous_duration=previous_duration,
                now_ts=now_ts, observed_settings=observed_settings, hidden_before_task=hidden_before_task,
                whole_cycle=whole_cycle_calibration, rate_settings=rate_settings,
                previous_rate_settings=previous_rate_settings) if not (
                    dreame and (lock_failed or used_locked_value)) else None
        if (lost_exposure and crossing is None and not (dreame and (lock_failed or used_locked_value))
                and old_calibration_identity in (None, calibration_identity)
                and isinstance(previous_crossing_rates, dict)
                and previous_crossing_rates.get("binding") == crossing_binding
                and (_settings_known(device, rate_settings, observed_settings, hidden_before_task)
                     or (labeled_estimate_path and not unproven_dreame_shortcut))):
            # 5.17.0: an ordinary setting change during a run (same robot, same
            # sensors) must not blank the level until the next refill. Estimate
            # the interval instead.
            crossing = _estimated_crossing(
                state, device, previous_crossing_rates, curr_area=curr_area, previous_area=previous_area,
                curr_duration_seconds=curr_duration_seconds, previous_duration=previous_duration, now_ts=now_ts)
        if lost_exposure and crossing is None and nominal_to_area_fallback:
            current_rates = state.get("last_floor_crossing_rates") or {}
            if curr_area is not None and previous_area is not None and not state.get("area_gap"):
                delta = curr_area - previous_area
                ceiling = _positive_number(device.get("area_anomaly_ceiling_m2")) or DEFAULT_AREA_ANOMALY_CEILING_M2
                area_rate = current_rates.get("area")
                if (0 < delta <= ceiling
                        and isinstance(area_rate, (int, float))
                        and not isinstance(area_rate, bool)
                        and area_rate >= 0):
                    crossing = {
                        "source": "area", "quantity": round(delta, 3), "unit": "area_m2",
                        "rate_before": float(area_rate), "rate_after": float(area_rate),
                        "rate": float(area_rate), "amount_ml": round(delta * float(area_rate), 2),
                        "spread_ml": 0.0, "estimated": True,
                    }
            elif curr_area is None and not (device.get("area_sensor") or device.get("area_attribute")):
                time_rate = current_rates.get("time")
                seconds = None
                if curr_duration_seconds is not None and previous_duration is not None and not state.get("duration_gap"):
                    seconds = curr_duration_seconds - previous_duration
                elif not (device.get("duration_sensor") or device.get("duration_attribute")):
                    last_tick_fb = _positive_number(state.get("last_tick_ts"))
                    seconds = (now_ts - last_tick_fb) / 1000 if last_tick_fb is not None else None
                if (seconds is not None and 0 < seconds <= MAX_ACTIVE_INTERVAL_SECONDS
                        and isinstance(time_rate, (int, float))
                        and not isinstance(time_rate, bool)
                        and time_rate >= 0):
                    minutes = seconds / 60
                    crossing = {
                        "source": "active_time", "quantity": round(minutes, 3), "unit": "active_minutes",
                        "rate_before": float(time_rate), "rate_after": float(time_rate),
                        "rate": float(time_rate), "amount_ml": round(minutes * float(time_rate), 2),
                        "spread_ml": 0.0, "estimated": True,
                    }
        if lost_exposure and crossing is None:
            state.update(accounting_incomplete=True, session_water_broken=True)
        # Keep a proven in-progress wash across a settings rebase only for
        # the same bound completion sensor and a continuous observation.
        preserve_wash = bool(
            state.get("verified_wash_active")
            and state.get("verified_wash_binding") == [device.get(key) for key in (
                "wash_completed_sensor", "tracked_reservoir", "water_volume_sensor", "calibration_scope")]
            and device.get("wash_completed_sensor")
            and isinstance(state.get("verified_wash_resolution"), dict)
            and (state.get("last_status") in MOP_WASH_STATES
                 or state.get("last_dock_status") in DOCK_WASH_STATES)
            and last_tick is not None
            and 0 <= now_ts - last_tick <= MAX_ACTIVE_INTERVAL_SECONDS * 1000
        )
        updates: dict[str, Any] = dict(
            last_area=curr_area, last_duration_seconds=curr_duration_seconds,
            last_mopped_distance_m=curr_distance_m, last_distance_wet=observed_distance_wet,
            last_tick_ts=now_ts, last_water_volume_ml=None,
            verified_wash_active=preserve_wash,
            last_completed_wash_count=state.get("last_completed_wash_count") if preserve_wash else None)
        if lost_exposure and crossing is None:
            updates.update(session_accounting_valid=False, session_exposure_complete=False)
        elif crossing is not None and crossing.get("estimated"):
            updates.update(session_accounting_valid=False, session_exposure_complete=False)
        elif crossing is not None:
            # Fully counted, but two contexts: not a single-context sample.
            updates.update(session_accounting_valid=False)
        elif (state.get("session_start_ts") and previous_area is not None
              and previous_area != state.get("session_start_area")):
            # A fully counted run may mix settings, but then it is not a single
            # context calibration sample. Docks restore the routine's default
            # settings when the run ends, before the session closes (often
            # during the final, already charged wash). Nothing was dispensed
            # under the new settings yet: invalidate only if exposure follows.
            washing = bool(curr_status in MOP_WASH_STATES or curr_dock_status in DOCK_WASH_STATES)
            settled = state.get("session_settled_context_change")
            if isinstance(settled, dict):
                if washing and not settled.get("washing"):
                    updates["session_accounting_valid"] = False
                    state.pop("session_settled_context_change", None)
                else:
                    updates["session_settled_context_change"] = {**settled, "washing": washing}
            else:
                updates["session_settled_context_change"] = {
                    "ts": now_ts, "area": previous_area, "washing": washing}
        if old_calibration_context is not None and old_calibration_context != calibration_context:
            # Keep useful nominal learning under its exact rate/settings identity.
            # A different context starts independently; history remains a shared audit.
            bank = state.get("nominal_calibration_contexts")
            bank = deepcopy(bank) if isinstance(bank, dict) else {}
            fields = ("calibration_factor", "calibration_samples", "calibration_log_factors",
                      "calibration_basis", "calibration_pending_log_factor", "calibration_pending_context")
            bank[old_calibration_context] = {**{key: deepcopy(state.get(key)) for key in fields},
                                             "identity": old_calibration_identity,
                                             "hardware_identity": old_calibration_hardware_identity}
            state["nominal_calibration_contexts"] = bank
            if old_calibration_hardware_identity != calibration_hardware_identity:
                state.pop("unconfirmed_calibration", None)
                state.pop("relative_empty_calibration", None)
            restored = bank.get(calibration_context)
            defaults = dict(calibration_factor=1, calibration_samples=0, calibration_log_factors=[],
                            calibration_basis="nominal_capacity", calibration_pending_log_factor=None,
                            calibration_pending_context=None)
            if isinstance(restored, dict):
                factor = _positive_number(restored.get("calibration_factor"))
                if factor is not None and MIN_CALIBRATION_FACTOR <= factor <= MAX_CALIBRATION_FACTOR:
                    defaults.update({key: deepcopy(restored[key]) for key in fields if key in restored})
            if not defaults.get("calibration_samples"):
                # 5.17.0: a setting combination without its own tanks falls back
                # to what this robot learned under its other combinations (the
                # median of their tanks), not to the uncalibrated prior. Its own
                # tanks replace that as soon as one is accepted.
                pooled = estimation.pooled_log_factor(
                    entry for entry in bank.values()
                    if isinstance(entry, dict) and entry.get("identity") == calibration_identity)
                if pooled is not None and MIN_CALIBRATION_FACTOR <= math.exp(pooled) <= MAX_CALIBRATION_FACTOR:
                    defaults.update(calibration_factor=round(math.exp(pooled), 4), calibration_basis="robot_pooled")
                elif _is_labeled_estimate_path(device, evidence, whole_cycle_calibration):
                    fw_pooled = estimation.pooled_log_factor(
                        entry for entry in bank.values()
                        if isinstance(entry, dict) and entry.get("hardware_identity") == calibration_hardware_identity)
                    if fw_pooled is not None and MIN_CALIBRATION_FACTOR <= math.exp(fw_pooled) <= MAX_CALIBRATION_FACTOR:
                        defaults.update(calibration_factor=round(math.exp(fw_pooled), 4),
                                        calibration_basis="firmware_carried")
            updates.update(defaults, session_accounting_valid=False, session_exposure_complete=False)
            restored_factor = _clamp(_positive_number(defaults.get("calibration_factor")) or 1,
                                     MIN_CALIBRATION_FACTOR, MAX_CALIBRATION_FACTOR)
            unforced = calibration_factor == _clamp(_positive_number(state.get("calibration_factor")) or 1,
                                                    MIN_CALIBRATION_FACTOR, MAX_CALIBRATION_FACTOR)
            if unforced and restored_factor != calibration_factor:
                # This context's own learned scale applies from now on.
                scale = restored_factor / calibration_factor
                rates = state["last_floor_crossing_rates"]
                for key in ("area", "time"):
                    if isinstance(rates.get(key), (int, float)):
                        rates[key] = round(rates[key] * scale, 6)
                if crossing is not None and not crossing.get("estimated"):
                    crossing = _bounded_crossing(
                        previous_crossing_rates, rates,
                        area_delta=crossing["quantity"] if crossing["unit"] == "area_m2" else None,
                        minutes=crossing["quantity"] if crossing["unit"] == "active_minutes" else None)
                    if crossing is None:
                        state.update(accounting_incomplete=True, session_water_broken=True)
                        updates.update(session_exposure_complete=False)
        state.update(updates)
        if crossing is not None:
            _charge_consumption(state, crossing["amount_ml"], "floor_mopping", crossing["source"], evidence,
                                now_ts, {crossing["unit"]: crossing["quantity"]})
            state["cycle_crossing_spread_ml"] = round(
                _number(state.get("cycle_crossing_spread_ml"), 0) + crossing["spread_ml"], 2)
            state["last_setting_crossing"] = {"ts": now_ts, **{key: crossing[key] for key in (
                "source", "quantity", "unit", "rate_before", "rate_after", "amount_ml", "spread_ml")}}
        # The current counter is now the explicit post-change baseline. Any
        # unresolved prior gap remains incomplete, but must not discard the
        # first new interval a second time.
        if curr_area is not None:
            state["area_gap"] = False
        if curr_duration_seconds is not None:
            state["duration_gap"] = False
        # If the change was observed at the start of a new cleaning, retain
        # that exact zero-area timestamp for the next tick's session history.
        if (curr_area == 0 and not state.get("session_start_ts") and not lost_exposure
                and not state.get("accounting_incomplete") and mop_active
                and _is_cleaning(vac_state, curr_status, cleaning_active)):
            state["session_rebase_start_ts"] = now_ts
        else:
            state.pop("session_rebase_start_ts", None)
        if not lost_exposure and curr_area == state.get("session_start_area"):
            state["session_context"] = deepcopy(consumption_context)
            state["session_resolution"] = deepcopy(state.get("consumption_resolution"))
        if crossing is not None:
            _record_accounting(state, crossing["source"], crossing["rate"], evidence,
                               "setting_change_estimated" if crossing.get("estimated") else "setting_change_upper_bound")
        else:
            _record_accounting(state, "unknown", None, None, "accounting_context_changed")
        # A new wash can start in this same sample. Its dose has not been
        # handled by floor rebaselining; process the wash transition now.
        entering_wash = (
            (curr_status in MOP_WASH_STATES or curr_dock_status in DOCK_WASH_STATES)
            and not state.get("wash_sequence_active")
            and state.get("last_status") not in MOP_WASH_STATES
            and state.get("last_dock_status") not in DOCK_WASH_STATES
        )
        if not entering_wash and not preserve_wash:
            return state, True
        dirty = True

    session_running = _is_cleaning(vac_state, curr_status, cleaning_active)
    had_open_session = bool(state.get("session_start_ts"))
    completed_wash_resolution = None
    previous_status = state.get("last_status")
    previous_dock_status = state.get("last_dock_status")
    wash_active = bool(state.get("wash_sequence_active")) or (
        previous_status in MOP_WASH_STATES
        or previous_dock_status in DOCK_WASH_STATES
    )
    wash_now = (
        curr_status in MOP_WASH_STATES
        or curr_dock_status in DOCK_WASH_STATES
    )
    settled_change = state.get("session_settled_context_change")
    if isinstance(settled_change, dict):
        changed_area = _float_or_none(settled_change.get("area"))
        if not state.get("session_start_ts"):
            state.pop("session_settled_context_change", None)
        elif ((wash_now and not settled_change.get("washing"))
              or (curr_area is not None and changed_area is not None
                  and curr_area - changed_area > AREA_COUNTER_JITTER_M2)):
            # Water flowed under the restored settings: a mixed-context run.
            state["session_accounting_valid"] = False
            state.pop("session_settled_context_change", None)
        elif not wash_now and settled_change.get("washing"):
            # The wash in progress at the change has ended; a later one is new.
            state["session_settled_context_change"] = {**settled_change, "washing": False}
    # A dock mop wash draws from the dock clean supply, not the robot's
    # clean tank. No implicit transfer volume can be inferred from this phase.
    wash_other_reservoir = device.get("tracked_reservoir") in {
        "robot_clean", "robot_dirty", "dock_dirty", "detergent"
    }
    floor_other_reservoir = device.get("tracked_reservoir") in {
        "robot_dirty", "dock_dirty", "detergent"
    }
    if auto_profile is not None and whole_cycle_calibration is auto_profile:
        area_entity = device.get("area_sensor")
        area_sample = hass.states.get(area_entity) if area_entity else None
        observed_unit = ((getattr(area_sample, "attributes", {}) or {}).get("unit_of_measurement")
                         if area_entity else device.get("area_attribute_unit"))
        if not observed_unit or curr_area is None:
            state.update(session_accounting_valid=False, session_exposure_complete=False,
                         session_water_broken=True, accounting_incomplete=True)
            _record_accounting(state, "unknown", None, None, "physical_area_unit_or_exposure_unavailable")
    if (not wash_other_reservoir and consumption_context and whole_cycle_calibration is None and wash_volume is None
            and not device.get("water_volume_sensor")
            and (not device.get("tracked_reservoir") or device["tracked_reservoir"] == consumption_context.get("reservoir"))):
        wash_context = deepcopy(consumption_context)
        wash_context["action"] = "mop_wash"
        wash_resolution = resolve_consumption_profile(wash_context, {"action_count": 1})
        if (wash_resolution.get("scope") != "wash_only" or wash_resolution.get("method") != "action"):
            split_wash = _positive_number((split_rates or {}).get("wash_ml_per_completed_action"))
            if (split_wash is not None and ((device.get("wash_volume_ml") is None
                    and not device.get("usage_ml_per_m2")
                    and not device.get("usage_ml_per_active_minute"))
                    or device.get("estimate_basis") == "generic_prior")):
                wash_resolution = {"scope": "wash_only", "method": "action",
                                   "coefficient": split_wash, "source": "split_learning"}
        current_wash_rate = (wash_resolution.get("scope") == "wash_only"
                             and wash_resolution.get("method") == "action")
        tracked_wash_rate = (state.get("verified_wash_active")
                             and isinstance(state.get("verified_wash_resolution"), dict)
                             and state.get("verified_wash_binding") == [device.get(key) for key in (
                                 "wash_completed_sensor", "tracked_reservoir", "water_volume_sensor", "calibration_scope")])
        if current_wash_rate or tracked_wash_rate:
            # A phase ending or a command does not prove completion. A bound
            # completed-action counter must advance exactly once without a gap.
            completed = _float_or_none(_state_value(hass, device.get("wash_completed_sensor")))
            before_completed = _float_or_none(state.get("last_completed_wash_count"))
            if (state.get("verified_wash_active") and state.get("verified_wash_sensor")
                    and state["verified_wash_sensor"] != device.get("wash_completed_sensor")):
                state["verified_wash_active"] = False
                before_completed = None
            state["last_completed_wash_count"] = completed
            actual_wash = wash_now and curr_status != "going_to_wash_the_mop"
            if (completed is not None and before_completed is not None
                    and completed >= 0 and completed.is_integer()
                    and completed - before_completed == 1 and state.get("verified_wash_active")):
                # The completion belongs to the settings under which the
                # verified wash started, even if those settings changed later.
                wash_resolution = state.get("verified_wash_resolution") or wash_resolution
                amount = wash_resolution["coefficient"]
                _charge_consumption(state, amount, "mop_wash", "wash", wash_resolution["source"],
                                    now_ts, {"completed_wash_count": 1}, scaled=False)
                state["last_wash_charged_ts"] = now_ts
                state["last_wash_charged_ml"] = round(amount, 2)
                state["wash_resolution"] = wash_resolution
                completed_wash_resolution = wash_resolution
                state["verified_wash_active"] = False
                dirty = True
            # A fresh entry with a valid counter is itself a baseline even
            # when a setting change just discarded the previous baseline.
            # Only a later increment can prove that this wash completed.
            entry_baseline = (before_completed is None and not wash_active
                              and previous_status is not None and completed is not None
                              and completed >= 0 and completed.is_integer())
            if (current_wash_rate and actual_wash and completed is not None
                    and (state.get("verified_wash_active") or not wash_active)
                    and (before_completed == completed or entry_baseline)):
                if not state.get("verified_wash_active"):
                    state["verified_wash_sensor"] = device.get("wash_completed_sensor")
                    state["verified_wash_binding"] = [device.get(key) for key in (
                        "wash_completed_sensor", "tracked_reservoir", "water_volume_sensor", "calibration_scope")]
                    state["verified_wash_resolution"] = deepcopy(wash_resolution)
                state["verified_wash_active"] = True
            if completed is None or (before_completed is not None and completed != before_completed):
                state["verified_wash_active"] = False
    really_cleaning = _is_cleaning(vac_state, curr_status, None)
    resumed_after_idle = bool(state.get("session_idle_closed"))
    if really_cleaning:
        state["session_idle_closed"] = False
    starts_wash = (wash_now and not wash_active and previous_status is not None)
    if (not state.get("session_start_ts") and state.get("accounting_incomplete")
            and _only_context_change_interruption(state)
            and _float_or_none(state.get("used_ml")) is not None):
        # 5.17.0: a run lost one interval at a setting change that could not
        # even be estimated (a side without a rate). Once that run has ended
        # (or at the next run's start) the count is shown again; the lost
        # interval widens the range and the tank does not teach (see
        # estimation.estimate_band). A balance an older version already dropped
        # (used_ml None) has nothing to resume from and waits for a refill.
        state.update(accounting_incomplete=False, cycle_uncounted_interval=True)
        interruption = dict(state.get("last_accounting_interruption") or {})
        state["last_accounting_interruption"] = {**interruption, "resolved_ts": now_ts,
                                                 "resolution": "resumed_after_run"}
        _record_accounting(state, "unknown", None, None, "accounting_resumed_after_context_change")
        dirty = True
    if (session_running or starts_wash) and not state.get("session_start_ts") and (really_cleaning or starts_wash or not state.get("session_idle_closed")):
        rebase_start = state.pop("session_rebase_start_ts", None)
        known_start = bool(really_cleaning and mop_active and isinstance(rebase_start, int)
                           and last_tick == rebase_start and 0 <= now_ts - rebase_start <= MAX_ACTIVE_INTERVAL_SECONDS * 1000
                           and _float_or_none(state.get("last_area")) == 0 and curr_area is not None)
        state.update(session_idle_since_ts=None)
        state.update(session_start_ts=rebase_start if known_start else now_ts, session_start_used_ml=_number(state.get("used_ml"),0),
                     # Start from the previous observed baseline, matching the
                     # first area dose. A reset to a new task's zero is handled below.
                     session_start_area=(_float_or_none(state.get("last_area"))
                                         if _float_or_none(state.get("last_area")) is not None
                                         and curr_area is not None and _float_or_none(state.get("last_area")) <= curr_area
                                         else curr_area),
                     session_accounting_valid=not bool(state.get("cycle_degraded_setting")), session_water_broken=False,
                     session_area_carry=0.0,
                     session_action_totals={}, session_exposures={}, session_forecast_interrupted=False,
                     session_context=deepcopy(consumption_context),
                     session_resolution=deepcopy(state.get("consumption_resolution")),
                     session_exposure_complete=curr_area == 0 or starts_wash or known_start, session_segments=1,
                     session_whole_calibration=deepcopy(whole_cycle_calibration))
        if (really_cleaning and mop_active and curr_area is not None and curr_area > 0
                and _float_or_none(state.get("last_area")) is None and not first_after_dock_refill):
            # Missing first exposure invalidates the tank as well as the run.
            state.update(accounting_incomplete=True, session_water_broken=True,
                         session_accounting_valid=False)
            _record_accounting(state, "area", None, evidence, "initial_area_exposure_unobserved")
    if used_locked_value and state.get("session_start_ts"):
        state["session_exposure_complete"] = False
    if (sequential_estimate or ((dreame_phase_conflict or dreame_phase_boundary)
            and not device.get("water_volume_sensor"))) and state.get("session_start_ts"):
        state.update(session_accounting_valid=False, session_exposure_complete=False)
    split_volume = split_resolution = None
    split_sensor = device.get("water_volume_sensor")
    if split_sensor:
        sample = hass.states.get(split_sensor)
        raw_volume = getattr(sample, "state", None)
        unit = (getattr(sample, "attributes", {}) or {}).get("unit_of_measurement")
        split_volume = _float_or_none(raw_volume)
        if split_volume is not None and unit in {"ml", "mL", "l", "L"}:
            scale = 1000 if unit in {"l", "L"} else 1
            split_volume *= scale
            capacity = _positive_number(device.get("tracked_capacity_ml"))
            if split_volume < 0 or (capacity is not None and split_volume > capacity):
                split_volume = None
            try:
                from decimal import Decimal
                split_resolution = float(Decimal(10) ** Decimal(str(raw_volume)).as_tuple().exponent) * scale
            except (ValueError, ArithmeticError):
                split_volume = split_resolution = None
        else:
            split_volume = None
    split_observation.observe(state, device, consumption_context, live_settings,
        now=now_ts, area=curr_area, wet=mop_active, cleaning=really_cleaning,
        washing=wash_now and curr_status != "going_to_wash_the_mop",
        completed=_float_or_none(_state_value(hass, device.get("wash_completed_sensor"))),
        status=curr_status, continuity_ok=not bool(state.get("session_forecast_interrupted")) and (
            bool(split_sensor) or not bool(state.get("area_gap"))),
        volume=split_volume, resolution=split_resolution,
        volume_binding_ok=bool(split_sensor and device.get("water_volume_reservoir") == device.get("tracked_reservoir")
                               and device.get("split_no_unmeasured_transfer") is True),
        max_interval=MAX_ACTIVE_INTERVAL_SECONDS * 1000,
        max_area=_positive_number(device.get("area_anomaly_ceiling_m2")) or DEFAULT_AREA_ANOMALY_CEILING_M2)
    # A dock return alone does not prove a normal finish. Preserve explicit
    # failures/cancellations seen during the task even if it later docks.
    if state.get("session_start_ts") and curr_status in {"error", "cancelled", "canceled", "canceling", "cancelling", "aborted", "abort", "stopped"}:
        state["session_forecast_interrupted"] = True
        _wash_in_flight = bool(
            wash_now
            or previous_status in MOP_WASH_STATES
            or (state.get("last_wash_seen_ts") is not None and last_tick is not None and state.get("last_wash_seen_ts") == last_tick)
        )
        if state.get("wash_sequence_active") and _wash_in_flight:
            tel = _dock_telemetry_holder(state)
            _fw_marker = state.get("last_wash_seen_ts") or state.get("last_wash_charged_ts") or state.get("session_start_ts") or now_ts
            if tel.get("last_failed_wash_ts") != _fw_marker:
                tel["last_failed_wash_ts"] = _fw_marker
                tel["wash_count_failed"] = int(tel.get("wash_count_failed") or 0) + 1
                # M9: if this interrupted wash was already counted as completed,
                # convert it to failed (0 completed, 1 failed) instead of 1+1.
                _lw_charged_ts = state.get("last_wash_charged_ts")
                _lw_charged_ml = float(state.get("last_wash_charged_ml") or 0.0)
                _had_completed = bool(
                    _lw_charged_ts is not None
                    and (_lw_charged_ts == _fw_marker or (tel.get("last_completed_wash_ts") == _lw_charged_ts))
                    and int(tel.get("wash_count_completed") or 0) > 0
                )
                if _had_completed:
                    tel["wash_count_completed"] = max(0, int(tel.get("wash_count_completed") or 0) - 1)
                    if not device.get("water_volume_sensor") and _lw_charged_ml > 0:
                        tel["assumed_wash_ml"] = round(max(0.0, float(tel.get("assumed_wash_ml") or 0.0) - _lw_charged_ml), 2)
                    tel["last_completed_wash_ts"] = None
                state["cycle_dock_telemetry"] = tel
                _bh = state.get("cycle_setting_buckets")
                if isinstance(_bh, dict) and _bh.get("reset_ts") == (state.get("last_reset_ts") or 0) and isinstance(_bh.get("combos"), dict) and _bh["combos"]:
                    _last_ck = _bh.get("last_floor_combo_key") if _bh.get("last_floor_combo_key") in _bh["combos"] else next(reversed(_bh["combos"]))
                    _cb = _bh["combos"][_last_ck]
                    _cb["wash_count_failed"] = int(_cb.get("wash_count_failed") or 0) + 1
                    if _had_completed:
                        _cb["wash_count_completed"] = max(0, int(_cb.get("wash_count_completed") or 0) - 1)
                        if not device.get("water_volume_sensor") and _lw_charged_ml > 0:
                            _cb["assumed_wash_ml"] = round(max(0.0, float(_cb.get("assumed_wash_ml") or 0.0) - _lw_charged_ml), 2)
                    state["cycle_setting_buckets"] = _bh
    if wash_now:
        state["last_wash_seen_ts"] = now_ts
        if wash_other_reservoir:
            dirty |= _record_accounting(state, "wash", None, evidence, "wash_other_reservoir")
        elif wash_active:
            dirty |= _record_accounting(
                state, "wash", wash_volume, evidence, "wash_already_active"
            )
        elif previous_status is None:
            dirty |= _record_accounting(
                state, "wash", wash_volume, evidence, "wash_initial_observation"
            )
        elif wash_volume is None and (wash_covered_by_cycle_rate or whole_cycle_calibration is not None):
            # A whole-cycle area/time rate already includes the dock washes.
            tel = _dock_telemetry_holder(state)
            tel["wash_count_completed"] = int(tel.get("wash_count_completed") or 0) + 1
            state["cycle_dock_telemetry"] = tel
            dirty |= _record_accounting(state, "wash", None, evidence, "wash_included_in_cycle_rate")
        elif wash_volume is None:
            if whole_cycle_calibration is None and curr_status != "going_to_wash_the_mop" and not state.get("verified_wash_active"):
                state["accounting_incomplete"] = True
            dirty |= _record_accounting(state, "wash", None, evidence, "missing_wash_rate")
        else:
            if not device.get("water_volume_sensor"):
                _charge_consumption(state, wash_volume, "mop_wash", "wash", evidence,
                                    now_ts, {"wash_attempt_count": 1})
            else:
                tel = _dock_telemetry_holder(state)
                tel["wash_count_completed"] = int(tel.get("wash_count_completed") or 0) + 1
                state["cycle_dock_telemetry"] = tel
                _bh = state.get("cycle_setting_buckets")
                if isinstance(_bh, dict) and _bh.get("reset_ts") == (state.get("last_reset_ts") or 0) and isinstance(_bh.get("combos"), dict) and _bh["combos"]:
                    _last_ck = _bh.get("last_floor_combo_key") if _bh.get("last_floor_combo_key") in _bh["combos"] else next(reversed(_bh["combos"]))
                    _bh["combos"][_last_ck]["wash_count_completed"] = int(_bh["combos"][_last_ck].get("wash_count_completed") or 0) + 1
                    state["cycle_setting_buckets"] = _bh
            state["last_wash_charged_ts"] = now_ts
            state["last_wash_charged_ml"] = round(wash_volume, 2)
            _tel_c = _dock_telemetry_holder(state)
            _tel_c["last_completed_wash_ts"] = now_ts
            state["cycle_dock_telemetry"] = _tel_c
            dirty = True
            dirty |= _record_accounting(state, "wash", wash_volume, evidence, None)
        if not state.get("wash_sequence_active"):
            state["wash_sequence_active"] = True
            dirty = True
    elif (
        not _is_transient_status(curr_status)
        and (
            not device.get("dock_status_sensor")
            or not _is_transient_status(curr_dock_status)
        )
    ):
        if state.get("wash_sequence_active"):
            # A task flag (Roborock binary_sensor.*_cleaning) stays on while the
            # robot washes, empties the bin and flickers back to a wash state at
            # the dock. With a bound status signal only the status proves that
            # floor cleaning resumed.
            resumed = _is_cleaning(vac_state, curr_status, None if status_sensor else cleaning_active)
            quiet_ms = now_ts - int(state.get("last_wash_seen_ts") or 0)
            # Dreame may report generic vacuum=cleaning throughout a single
            # washing -> clean_add_water -> washing sequence (#48). Water
            # transfer isn't a new wash or proof of a floor restart, even if
            # it outlasts the usual quiet threshold.
            dreame_water_transfer = dreame and "clean_add_water" in {curr_status, curr_dock_status}
            if not dreame_water_transfer and (resumed or quiet_ms > WASH_SEQUENCE_GAP_SECONDS * 1000):
                state["wash_sequence_active"] = False
                dirty = True

    # A configured real volume sensor is authoritative only for the explicitly
    # declared reservoir. Its missing samples never silently become estimates.
    real_sensor = bool(device.get("water_volume_sensor"))
    if not real_sensor and state.get("physical_learning"):
        physical = state["physical_learning"]
        if isinstance(physical, dict) and physical.get("cycle"):
            state["physical_learning"] = {**physical, "cycle": None,
                "blocked_session_id": state.get("session_start_ts"), "reason": "physical_binding_removed"}
        state["physical_learning_resolution"] = {"status": "active" if auto_profile and whole_cycle_calibration is auto_profile else "unavailable",
            "source": "bound_reservoir_volume_sensor", "scope": "whole_session",
            "reason": "physical_model_selected" if auto_profile and whole_cycle_calibration is auto_profile else "physical_binding_removed_or_anchor_required"}
    if real_sensor:
        volume_state = hass.states.get(device["water_volume_sensor"])
        volume = _float_or_none(volume_state.state) if volume_state else None
        unit = str(volume_state.attributes.get("unit_of_measurement", "")) if volume_state else ""
        capacity = _positive_number(device.get("tracked_capacity_ml"))
        reason = None
        if device.get("water_volume_reservoir") != device.get("tracked_reservoir") or not device.get("tracked_reservoir"):
            reason = "real_sensor_reservoir_unverified"
        elif volume is None:
            reason = "real_sensor_unavailable"
        elif unit not in {"mL", "ml", "L", "l"}:
            reason = "real_sensor_unit_unknown"
        else:
            volume *= 1000 if unit in {"L", "l"} else 1
            if volume < 0 or (capacity is not None and volume > capacity):
                reason = "real_sensor_out_of_range"
        previous_volume = _float_or_none(state.get("last_water_volume_ml"))
        if reason:
            state["last_water_volume_ml"] = None
        else:
            state["last_water_volume_ml"] = volume
            state["water_empty_active"] = volume == 0
            state["water_anchor_source"] = "real_sensor"
            state["water_anchor_kind"] = "empty" if volume == 0 else None
            state["water_anchor_confidence"] = "measured"
            state["last_dock_err"] = curr_dock_err
            if capacity is not None and volume == capacity and previous_volume is not None and previous_volume < volume:
                state["initialized"] = True
                state["last_reset_ts"] = now_ts
                state["last_reset_iso"] = datetime.fromtimestamp(now_ts / 1000, tz=timezone.utc).isoformat()
            if previous_volume is None:
                reason = "real_sensor_baseline"
            elif volume > previous_volume:
                state.update(session_accounting_valid=False, session_water_broken=True)
                reason = "real_sensor_refill_observed"
                # A rise proves added volume, not a completely full reservoir.
                state["used_ml"] = max(0, _number(state.get("used_ml"), 0) - (volume - previous_volume))
            else:
                _rs_exp: dict[str, float] = {}
                _prev_a = _float_or_none(state.get("last_area"))
                if curr_area is not None and _prev_a is not None and curr_area > _prev_a:
                    _rs_exp["area_m2"] = round(curr_area - _prev_a, 3)
                _charge_consumption(state, previous_volume - volume, "reservoir_draw",
                                    "real_sensor", "measured_volume", now_ts, _rs_exp or None)
        area_binding = device.get("area_sensor")
        area_sample = hass.states.get(area_binding) if area_binding else None
        area_unit = ((getattr(area_sample, "attributes", {}) or {}).get("unit_of_measurement")
                     if area_sample is not None else device.get("area_attribute_unit"))
        physical_context = deepcopy(consumption_context)
        binding = {"volume": device.get("water_volume_sensor"), "area": area_binding or device.get("area_attribute"),
                   "area_kind": "sensor" if area_binding else "attribute"}
        physical_reason = reason
        if (state.get("session_start_ts") == now_ts and previous_volume is not None
                and volume is not None and volume != previous_volume):
            physical_reason = physical_reason or "physical_start_draw_unobserved"
        if not area_unit:
            physical_reason = physical_reason or "physical_area_unit_unknown"
        learning = physical_learning.observe(state.get("physical_learning"),
            context=physical_context, binding=binding, reservoir=device.get("tracked_reservoir"),
            area=curr_area, volume=volume if physical_reason is None else None, now=now_ts,
            session_id=state.get("session_start_ts"),
            running=session_running or wash_now or curr_status not in _SESSION_END_STATES,
            complete=bool(state.get("session_exposure_complete")),
            valid=bool(device.get("tracked_reservoir") and state.get("session_accounting_valid")),
            reason=physical_reason,
            max_area_delta=_positive_number(device.get("area_anomaly_ceiling_m2")) or DEFAULT_AREA_ANOMALY_CEILING_M2)
        state["physical_learning"] = learning
        state["physical_learning_resolution"] = physical_learning.resolution(learning,
            context=physical_context, binding=binding, reservoir=device.get("tracked_reservoir"))
        state["consumption_resolution"] = {"source": "real_sensor", "method": "volume", "reason": reason, "profile_id": None}
        _record_accounting(state, "real_sensor", None, "measured_volume", reason)
        if really_cleaning and mop_active and not wash_now:
            _record_active_mop_duration(state, device, curr_duration_seconds, last_tick, now_ts)
        state.update(last_area=curr_area, last_duration_seconds=curr_duration_seconds,
                     last_status=curr_status, last_dock_status=curr_dock_status, last_tick_ts=now_ts)
        _finish_session(state, session_running or wash_now, curr_status, now_ts, curr_area)
        return state, True

    last_area = _float_or_none(state.get("last_area"))
    if bridge_area:
        state["area_gap"] = False
    hold_area_baseline = False
    unobserved_exposure = False
    phase_boundary_reset = False
    area_baseline: float | None = None
    if curr_area is None:
        state["session_exposure_complete"] = False
        if device.get("area_sensor") or device.get("area_attribute"):
            if not state.get("area_gap"):
                state["area_gap"] = True
                dirty = True
            dirty |= _record_accounting(state, "area", None, evidence, "area_unavailable")
    elif last_area is None:
        if state.get("area_gap"):
            state["area_gap"] = False
            dirty = True
            dirty |= _record_accounting(state, "area", None, evidence, "area_gap")
        else:
            dirty |= _record_accounting(state, "area", None, evidence, "area_baseline_initialized")
    elif state.get("area_gap") and not bridge_area:
        state["area_gap"] = False
        dirty = True
        moved = curr_area - last_area
        restarted_without_cleaning = moved < 0 and curr_area < AREA_MIN_DELTA
        if abs(moved) <= GAP_AREA_TOLERANCE_M2 or restarted_without_cleaning:
            dirty |= _record_accounting(state, "area", None, evidence, "area_gap_resumed")
        else:
            # The area changed while nothing was observed: water may have been
            # dispensed without a rate being applied.
            unobserved_exposure = True
            dirty |= _record_accounting(state, "area", None, evidence, "area_gap")
    else:
        delta = curr_area - last_area
        ceiling = _positive_number(device.get("area_anomaly_ceiling_m2")) or DEFAULT_AREA_ANOMALY_CEILING_M2
        previously_active = (_is_cleaning(None, state.get("last_status"), None)
                             or bool(state.get("wash_sequence_active")))
        # A whole-cycle dose needs the complete exposure of one task, so a
        # restart inside it stays an interruption; per-area accounting simply
        # continues from the new task's zero.
        # Roborock clears the previous task's area during the initial dock wash,
        # before a floor session exists. No floor exposure is lost at that zero.
        prewash_zero = (curr_area < AREA_MIN_DELTA
                        and (wash_now or state.get("wash_sequence_active"))
                        and not (state.get("session_exposures") or {}).get("area_m2"))
        if prewash_zero and state.get("session_start_ts"):
            state["session_start_area"] = 0
        # A counter that restarts for the mop pass of a vacuum-then-mop run
        # (right after the wash between the phases) starts from zero as well.
        sequential_restart = bool((state.get("sequential_phase") or {}).get("candidate")
                                  or ((state.get("sequential_phase") or {}).get("phase") == phase_detection.PHASE_WET
                                      and (state.get("sequential_phase") or {}).get("boundary_ts") is not None
                                      and float((state.get("sequential_phase") or {}).get("wet_exposure") or 0)
                                      <= curr_area + phase_detection.MIN_PHASE_EXPOSURE))
        if delta < 0 and ((task_restarted and whole_cycle_calibration is None)
                          or (not previously_active and not had_open_session)
                          or prewash_zero or sequential_restart):
            # Per-session counters (for example Roborock cleaning_area) restart
            # at zero when a new session starts: the area since restart is new.
            area_baseline = 0.0
            delta = curr_area
            if not had_open_session:
                # History must use the same zero as the accepted dose of this
                # new task, including its first nonzero observation.
                state["session_start_area"] = 0.0
        elif (
            delta < 0
            and dreame
            and _is_dreame_degradable_rate_path(device, evidence, whole_cycle_calibration)
            and 0 < curr_area <= ceiling
            and mop_active
            and _is_cleaning(vac_state, curr_status, cleaning_active)
            and (wash_now or wash_active or previous_native_status in _DRY_PHASE_STATES)
            and not (state.get("session_exposures") or {}).get("area_m2")
        ):
            area_baseline = 0.0
            delta = curr_area
            phase_boundary_reset = True
            state["session_start_area"] = 0.0
            state.update(session_accounting_valid=False, session_exposure_complete=False)
        last_area_ts = _positive_number(state.get("last_area_ts"))
        if delta < 0 or delta > ceiling:
            # Retain just the numeric evidence at the first interruption.
            # No entity IDs, arbitrary attributes or growing sample history.
            area_sensor = hass.states.get(device.get("area_sensor")) if device.get("area_sensor") else None
            if area_sensor is not None and _area_value_square_meters(
                area_sensor.state, area_sensor.attributes.get("unit_of_measurement"), hass
            ) is None:
                area_sensor = None
            raw_area = area_sensor.state if area_sensor is not None else vac.attributes.get(device.get("area_attribute"))
            area_unit = (area_sensor.attributes.get("unit_of_measurement") if area_sensor is not None
                         else device.get("area_attribute_unit"))
            area_unit = _resolved_area_unit(area_unit, hass)
            state[_PASS_AREA_OBSERVATION_KEY] = {
                "raw_value": _float_or_none(raw_area),
                "unit": str(area_unit)[:32] if area_unit is not None else None,
                "previous_m2": last_area, "current_m2": curr_area,
                "delta_m2": delta, "ceiling_m2": ceiling,
                "interval_seconds": (now_ts - last_area_ts) / 1000 if last_area_ts is not None else None,
                "cleaning": _is_cleaning(vac_state, curr_status, cleaning_active),
                "duration_seconds": curr_duration_seconds, "version": VERSION,
            }
        if (AREA_MIN_DELTA <= delta <= ceiling and not bridge_area and not phase_boundary_reset
                and last_area_ts is not None
                and _is_cleaning(None, state.get("last_status"), None)
                and _is_cleaning(vac_state, curr_status, cleaning_active)):
            interval_seconds = (now_ts - last_area_ts) / 1000
            if 5 <= interval_seconds <= MAX_ACTIVE_INTERVAL_SECONDS:
                sample_rate = delta / interval_seconds
                previous_rate = _positive_number(state.get("area_rate_m2_per_s"))
                state["area_rate_m2_per_s"] = round(sample_rate if previous_rate is None else
                    (1 - AREA_RATE_SMOOTHING) * previous_rate + AREA_RATE_SMOOTHING * sample_rate, 6)
        if delta < 0:
            state["session_exposure_complete"] = False
            state.update(session_accounting_valid=False, session_water_broken=True)
            dirty |= _record_accounting(state, "area", None, evidence, "area_reset")
        elif delta > ceiling:
            state["session_exposure_complete"] = False
            state.update(session_accounting_valid=False, session_water_broken=True)
            dirty |= _record_accounting(state, "area", None, evidence, "area_anomaly")
        elif delta < AREA_MIN_DELTA and not math.isclose(
            delta, AREA_MIN_DELTA, rel_tol=0, abs_tol=1e-9
        ):
            # Keep the baseline so small increments accumulate instead of
            # being silently discarded.
            hold_area_baseline = True
            dirty |= _record_accounting(state, "area", None, evidence, "area_delta_below_minimum")
        elif not (closing_floor or _is_cleaning(vac_state, curr_status, cleaning_active)
                  or _is_cleaning(None, state.get("last_status"), None)):
            # Area only grows while cleaning. A tick that already sees the robot
            # heading to wash or dock still carries the area cleaned since the
            # previous observation, so it is charged when that one was cleaning.
            dirty |= _record_accounting(state, "area", None, evidence, "not_cleaning")
        elif floor_other_reservoir:
            dirty |= _record_accounting(state, "area", None, evidence, "floor_other_reservoir")
        elif dreame_phase_boundary or phase_boundary_reset:
            if _is_dreame_degradable_rate_path(device, evidence, whole_cycle_calibration):
                prev_wet_rate = _positive_number((previous_crossing_rates or {}).get("area"))
                if curr_status in _DRY_PHASE_STATES:
                    wet_rate = prev_wet_rate
                else:
                    effective_intensity = intensity_factor
                    if isinstance(device.get("intensity_factor"), dict) and effective_intensity is None:
                        fallback_intensity = _positive_number(state.get("task_last_intensity_factor"))
                        effective_intensity = fallback_intensity if fallback_intensity is not None else 1.0
                        _mark_cycle_degraded(
                            state,
                            "unmapped_intensity" if unmapped_intensity is not None else "observed_setting_unavailable",
                        )
                        state.update(session_accounting_valid=False, session_exposure_complete=False)
                    curr_wet_rate = (
                        usage_per_m2 * calibration_factor * (effective_intensity if effective_intensity is not None else 1)
                        if usage_per_m2 is not None else None
                    )
                    wet_rate = curr_wet_rate if curr_wet_rate is not None else prev_wet_rate
                if wet_rate is not None:
                    added = delta * wet_rate
                    _charge_consumption(state, added, "floor_mopping", "area", evidence,
                                        now_ts, {"area_m2": delta})
                    state["cycle_crossing_spread_ml"] = round(
                        _number(state.get("cycle_crossing_spread_ml"), 0) + added, 2
                    )
                    state.update(session_accounting_valid=False, session_exposure_complete=False)
                    dirty = True
                    dirty |= _record_accounting(state, "area", wet_rate, evidence, "phase_boundary_upper_bound")
                else:
                    state.update(accounting_incomplete=True, session_accounting_valid=False,
                                 session_exposure_complete=False)
                    dirty |= _record_accounting(state, "area", None, evidence, "missing_area_rate")
            else:
                state.update(accounting_incomplete=True, session_accounting_valid=False,
                             session_exposure_complete=False)
                dirty |= _record_accounting(state, "area", None, None, "accounting_context_changed")
        elif not mop_active:
            dirty |= _record_accounting(state, "area", None, evidence, "mop_off")
        elif usage_per_m2 is None and whole_cycle_calibration is not None:
            dirty |= _record_accounting(state, "whole_cycle", None, "device_calibration", "whole_cycle_pending")
        elif usage_per_m2 is None:
            dirty |= _record_accounting(state, "area", None, evidence, "missing_area_rate")
        elif (isinstance(device.get("intensity_factor"), dict) and intensity_factor is None
              and not (_is_labeled_estimate_path(device, evidence, whole_cycle_calibration)
                       or (dreame and _is_dreame_degradable_rate_path(device, evidence, whole_cycle_calibration)))):
            dirty |= _record_accounting(state, "area", None, evidence, "missing_intensity_factor")
        else:
            effective_intensity = intensity_factor
            if isinstance(device.get("intensity_factor"), dict) and effective_intensity is None:
                fallback_intensity = _positive_number(state.get("task_last_intensity_factor"))
                effective_intensity = fallback_intensity if fallback_intensity is not None else 1.0
                _mark_cycle_degraded(
                    state,
                    "unmapped_intensity" if unmapped_intensity is not None else "observed_setting_unavailable",
                )
                state.update(session_accounting_valid=False, session_exposure_complete=False)
            if missing_rate_signal and (_is_labeled_estimate_path(device, evidence, whole_cycle_calibration)
                                        or (dreame and _is_dreame_degradable_rate_path(device, evidence, whole_cycle_calibration))):
                _mark_cycle_degraded(state, "observed_setting_unavailable")
                state.update(session_accounting_valid=False, session_exposure_complete=False)
            effective_area_rate = usage_per_m2 * calibration_factor
            state[_PASS_BASE_RATE_KEY] = round(
                usage_per_m2 * (effective_intensity if effective_intensity is not None else 1), 3
            )
            added = delta * effective_area_rate * (
                effective_intensity if effective_intensity is not None else 1
            )
            _area_exp: dict[str, float] = {"area_m2": delta}
            _charge_consumption(state, added, "floor_mopping", "area", evidence,
                                now_ts, _area_exp)
            dirty = True
            dirty |= _record_accounting(
                state, "area", effective_area_rate, evidence, None
            )

    # A manually bound counter must measure wet floor travel, not total travel.
    # Require observed wet activity at both ends and never bridge a gap/reset.
    distance_counted = False
    distance_wet = observed_distance_wet and not wash_now
    previous_distance = _float_or_none(state.get("last_mopped_distance_m"))
    distance_interval = (now_ts - last_tick) / 1000 if last_tick is not None else None
    use_distance = (distance_sensor and distance_rate is not None and whole_cycle_calibration is None
                    and not nominal_time_applied and not floor_other_reservoir
                    and (curr_area is None or usage_per_m2 is None or state.get("area_time_fallback")))
    if use_distance and curr_distance_m is not None and previous_distance is not None and distance_wet and state.get("last_distance_wet"):
        delta_m = curr_distance_m - previous_distance
        if distance_interval is not None and 0 < distance_interval <= MAX_ACTIVE_INTERVAL_SECONDS and 0 <= delta_m <= 3 * distance_interval:
            amount = delta_m * distance_rate
            _charge_consumption(state, amount, "floor_mopping", "mopped_distance", "explicit_user_configuration", now_ts, {"mopped_distance_m": delta_m},
                                scaled=False)
            _record_accounting(state, "mopped_distance", distance_rate, "explicit_user_configuration", None)
            state["consumption_resolution"] = {"source": "explicit_user_configuration", "method": "distance",
                                               "coefficient": distance_rate, "unit": "ml/m",
                                               "scope": "floor_only", "reason": None, "profile_id": None}
            distance_counted = True
            dirty = True
        else:
            _record_accounting(state, "mopped_distance", None, "explicit_user_configuration", "distance_reset_or_anomaly")
            state.update(accounting_incomplete=True, session_exposure_complete=False)
    elif use_distance and curr_distance_m is None:
        _record_accounting(state, "mopped_distance", None, "explicit_user_configuration", "distance_unavailable_or_unit_unknown")
    state["last_mopped_distance_m"] = curr_distance_m
    state["last_distance_wet"] = distance_wet

    # A labelled per-m2 estimate on a robot that reports no area at all (Tapo
    # over Matter): charge active mopping time at that estimate times a typical
    # mopping pace, with a wider uncertainty. A learned time rate, a measured or
    # user rate and the calibration from Tank empty all take precedence.
    time_prior = None
    if (usage_per_minute is None and not nominal_time_applied and usage_per_m2 is not None
            and device.get("estimate_basis") in estimation.ESTIMATE_BASES
            and not (device.get("area_sensor") or device.get("area_attribute"))
            and not device.get("water_volume_sensor") and not tapovac
            and not (distance_sensor and distance_rate is not None)
            and not device.get("usage_ml_per_active_minute")):
        time_prior = estimation.time_prior_ml_per_minute(usage_per_m2)
    if time_prior is not None:
        usage_per_minute = time_prior
        if time_evidence != "device_calibrated":
            time_evidence = estimation.LABELED_ESTIMATE
    if bool(state.get("time_prior_active")) != (time_prior is not None):
        state["time_prior_active"] = time_prior is not None
        dirty = True

    # Matter and some vendor integrations expose only operational state and
    # cleaning mode.  When no trustworthy area sample is available, estimate
    # consumption from bounded active time instead of leaving the counter stuck.
    previous_tick_ts = _positive_number(state.get("last_tick_ts"))
    last_duration_seconds = _float_or_none(state.get("last_duration_seconds"))
    should_use_time = not distance_counted and (curr_area is None or state.get("area_time_fallback")
                       or (usage_per_m2 is None and usage_per_minute is not None)) and not wash_now
    # With only an area rate, duration cannot account for a missing area sample.
    # Wait for the cumulative counter and its continuity checks instead of
    # treating a stationary or reset duration counter as lost water. Never
    # clear an earlier interruption or defer beyond the existing bridge limit.
    pending_area = (curr_area is None and (device.get("area_sensor") or device.get("area_attribute"))
                    and usage_per_m2 is not None and usage_per_minute is None
                    and not nominal_time_applied and last_area is not None
                    and _positive_number(state.get("gap_started_ts")) is not None
                    and 0 <= now_ts - state["gap_started_ts"] <= BRIDGE_GAP_MAX_SECONDS * 1000)
    if pending_area:
        should_use_time = False
    # Nominal observation measures the preceding interval. Entering a wash
    # closes the last floor interval; it does not make that interval a wash.
    if nominal_time_applied and nominal_time_elapsed and nominal_time_elapsed > 0:
        should_use_time = True
    elapsed_seconds: float | None = None
    time_interval_counted = False
    if should_use_time and curr_duration_seconds is not None:
        if last_duration_seconds is None or state.get("duration_gap"):
            dirty |= _record_accounting(
                state,
                "active_time",
                None,
                time_evidence,
                "duration_baseline_initialized",
            )
        else:
            elapsed_seconds = curr_duration_seconds - last_duration_seconds
    elif should_use_time and not (device.get("duration_sensor") or device.get("duration_attribute")) and previous_tick_ts is not None:
        elapsed_seconds = (now_ts - previous_tick_ts) / 1000

    if should_use_time and nominal_time_applied:
        elapsed_seconds = nominal_time_elapsed

    if should_use_time and elapsed_seconds is not None:
        if nominal_time_applied and elapsed_seconds == 0:
            dirty |= _record_accounting(state, "active_time", usage_per_minute,
                                       time_evidence, "duration_baseline_initialized")
        elif elapsed_seconds <= 0 or elapsed_seconds > MAX_ACTIVE_INTERVAL_SECONDS:
            dirty |= _record_accounting(
                state, "active_time", None, time_evidence, "active_time_gap"
            )
        elif not _is_cleaning(vac_state, curr_status, cleaning_active) and not (nominal_time_applied and nominal_time_elapsed):
            dirty |= _record_accounting(
                state, "active_time", None, time_evidence, "not_cleaning"
            )
        elif not mop_active:
            dirty |= _record_accounting(
                state, "active_time", None, time_evidence, "mop_inactive"
            )
        elif floor_other_reservoir:
            dirty |= _record_accounting(
                state, "active_time", None, time_evidence, "floor_other_reservoir"
            )
        elif (isinstance(device.get("intensity_factor"), dict) and intensity_factor is None
              and not (_is_labeled_estimate_path(device, time_evidence, whole_cycle_calibration)
                       or (dreame and _is_dreame_degradable_rate_path(device, time_evidence, whole_cycle_calibration)))):
            dirty |= _record_accounting(
                state, "active_time", None, time_evidence, "missing_intensity_factor"
            )
        elif usage_per_minute is None:
            dirty |= _record_accounting(
                state, "active_time", None, time_evidence, "missing_time_rate"
            )
        else:
            time_interval_counted = True
            effective_intensity = intensity_factor
            if isinstance(device.get("intensity_factor"), dict) and effective_intensity is None:
                fallback_intensity = _positive_number(state.get("task_last_intensity_factor"))
                effective_intensity = fallback_intensity if fallback_intensity is not None else 1.0
                _mark_cycle_degraded(
                    state,
                    "unmapped_intensity" if unmapped_intensity is not None else "observed_setting_unavailable",
                )
                state.update(session_accounting_valid=False, session_exposure_complete=False)
            if missing_rate_signal and (_is_labeled_estimate_path(device, time_evidence, whole_cycle_calibration)
                                        or (dreame and _is_dreame_degradable_rate_path(device, time_evidence, whole_cycle_calibration))):
                _mark_cycle_degraded(state, "observed_setting_unavailable")
                state.update(session_accounting_valid=False, session_exposure_complete=False)
            effective_minute_rate = usage_per_minute * calibration_factor
            added = (elapsed_seconds / 60) * effective_minute_rate * (
                effective_intensity if effective_intensity is not None else 1
            )
            _charge_consumption(state, added, "whole_cycle" if nominal_time_applied else "floor_mopping", "active_time", time_evidence,
                                now_ts, {"active_minutes": elapsed_seconds / 60})
            dirty = True
            dirty |= _record_accounting(
                state, "active_time", effective_minute_rate, time_evidence, None
            )

    # M9: record active mopping duration on EVERY active mopping tick not already
    # recorded via active_time (avoids 2x duration on active_time robots).
    if not time_interval_counted and really_cleaning and mop_active and not wash_now:
        _record_active_mop_duration(state, device, curr_duration_seconds, last_tick, now_ts)

    if (time_interval_counted or distance_counted) and curr_area is None and (device.get("area_sensor") or device.get("area_attribute")):
        # This interval was already charged by time. Drop the stale area
        # baseline so a recovered cumulative counter cannot charge it again.
        # Use time once more when area returns, then adopt that area baseline.
        state.update(last_area=None, area_gap=False, area_time_fallback=True,
                     gap_started_ts=None, gap_exposure_possible=False)
    elif curr_area is not None:
        state["area_time_fallback"] = False

    if (distance_sensor and curr_area is None and distance_wet and not distance_counted
            and not time_interval_counted and previous_tick_ts is not None
            and (curr_distance_m is None or previous_distance is None or distance_rate is None)):
        state.update(accounting_incomplete=True, session_accounting_valid=False,
                     session_exposure_complete=False)
        _record_accounting(state, "unknown", None, None, "wet_exposure_unavailable")

    if device.get("duration_sensor") or device.get("duration_attribute"):
        state["duration_gap"] = curr_duration_seconds is None
        if should_use_time and curr_duration_seconds is None:
            dirty |= _record_accounting(state, "active_time", None, time_evidence, "duration_unavailable")

    # A configured status signal that is temporarily absent/unavailable is the
    # most actionable diagnostic for this pass, even when an area baseline was
    # also initialized.  Recording this last keeps the UI from claiming ready.
    if status_sensor and _is_transient_status(curr_status):
        dirty |= _record_accounting(
            state, "wash", None, evidence, "status_unavailable"
        )

    cooldown_ok = (
        (now_ts - int(state.get("last_reset_ts") or 0)) / 1000
        > RESET_COOLDOWN_SEC
    )
    do_reset = False
    exact_empty_reset = False
    if (
        not plumbed_supply and
        state.get("last_dock_err") in _DOCK_CLEAN_EMPTY_STATES
        and curr_dock_err in _DOCK_OK_STATES
        and anchor_scope_matches(device, "dock_error")
    ):
        do_reset = True
        exact_empty_reset = True

    water_anchor_states = {} if plumbed_supply else _water_anchor_states(hass, device, curr_dock_err, state, now_ts)
    if not plumbed_supply and device.get("tracked_reservoir") is None:
        observed_empty = any(
            water_anchor_states.get(src) == (True, "empty")
            for src in ("dock_error", "water_error", "dock_clean_water")
        )
        authored_small_cap = False
        if device.get("_capacity_authored"):
            _acap = _positive_number(device.get("tracked_capacity_ml")) or _positive_number(device.get("water_total_ml"))
            authored_small_cap = _acap is not None and _acap <= 800
        if observed_empty and not authored_small_cap:
            state["dock_clean_tank_observed"] = True
            dirty = True
            device = _apply_observed_dock_clean(device, state)
    active_anchors = [
        (source, kind)
        for source, (is_empty, kind) in water_anchor_states.items()
        if is_empty is True
    ]
    active_anchor = next(
        (anchor for anchor in active_anchors if anchor[1] == "empty"),
        active_anchors[0] if active_anchors else None,
    )
    if active_anchor is not None and active_anchor[0] == "user_empty":
        # The user reported the tracked tank itself empty: no scope to verify.
        pass
    elif active_anchor is not None:
        # Robot-side errors need an explicit same-reservoir contract.
        if not anchor_scope_matches(device, active_anchor[0]):
            _record_accounting(state, "unknown", None, None, "water_anchor_reservoir_unverified")
            active_anchor = None
        elif active_anchor[1] == "shortage" and device.get("low_water_anchor_remaining_percent") is None:
            _record_accounting(state, "unknown", None, None, "shortage_volume_unmeasured")
            active_anchor = None
    water_empty_now = active_anchor is not None
    water_empty_before = bool(state.get("water_empty_active"))

    # A low-water binary signal is a threshold alert, not a direct volume
    # measurement.  Require it to survive two scheduled observations before it
    # can close a calibration cycle.  Exact machine-readable ``empty`` states
    # (Valetudo enum / Matter RVC error) are accepted immediately.
    if active_anchor is not None and active_anchor[1] == "shortage" and not water_empty_before:
        anchor_source = active_anchor[0]
        candidate_source = state.get("water_anchor_candidate_source")
        candidate_since = _positive_number(state.get("water_anchor_candidate_since_ts"))
        if candidate_source != anchor_source or candidate_since is None:
            state["water_anchor_candidate_source"] = anchor_source
            state["water_anchor_candidate_since_ts"] = now_ts
            dirty = True
            dirty |= _record_accounting(
                state,
                "low_water",
                None,
                evidence,
                "low_water_confirmation_pending",
            )
            active_anchor = None
            water_empty_now = False
        elif (now_ts - candidate_since) / 1000 < WATER_ANCHOR_CONFIRMATION_SECONDS:
            active_anchor = None
            water_empty_now = False
    elif active_anchor is None and state.get("water_anchor_candidate_source"):
        state["water_anchor_candidate_source"] = None
        state["water_anchor_candidate_since_ts"] = 0
        dirty = True

    # Vendor shortage signals are threshold alarms and can be raised by an
    # incorrectly seated tank or unsuitable water conductivity.  Even after
    # debounce, do not let an implausibly early alert rewrite a healthy
    # estimate or teach a destructive calibration factor.  Exact enum/error
    # states remain authoritative and are handled below without this guard.
    if (
        water_empty_now
        and active_anchor is not None
        and active_anchor[1] == "shortage"
    ):
        shortage_capacity = _device_capacity_ml(device)
        shortage_predicted = _positive_number(state.get("used_ml"))
        shortage_initialized = bool(
            state.get("initialized") or state.get("last_reset_iso")
        )
        if (
            shortage_capacity is not None
            and shortage_initialized
            and (
                shortage_predicted is None
                or shortage_predicted
                < shortage_capacity * MIN_SHORTAGE_ANCHOR_USAGE_FRACTION
            )
        ):
            state["water_anchor_candidate_source"] = None
            state["water_anchor_candidate_since_ts"] = 0
            state["last_low_water_ts"] = now_ts
            dirty = True
            dirty |= _record_accounting(
                state,
                "low_water",
                None,
                evidence,
                "low_water_rejected_insufficient_usage",
            )
            active_anchor = None
            water_empty_now = False

    reset_ts = int(state.get("last_reset_ts") or 0)
    late_error_after_user_refill = (
        water_empty_now and not water_empty_before
        # The user's own "Tank empty" is never the dock echoing a refilled tank.
        and active_anchor is not None and active_anchor[0] != "user_empty"
        and state.get("last_reset_source") in {"card", "service", "button", "lid"}
        and 0 <= now_ts - reset_ts <= REFILL_ACK_WINDOW_SECONDS * 1000
        # Nothing was cleaned since: the robot has not used this tank yet.
        and _number(state.get("used_ml"), 0) < (_device_capacity_ml(device) or 0) * MIN_CALIBRATION_USAGE_FRACTION
    )
    if late_error_after_user_refill:
        # The dock reported the empty tank the user has just refilled.
        state["water_empty_active"] = True
        state["water_empty_acknowledged"] = True
        state["water_anchor_source"], state["water_anchor_kind"] = active_anchor
        water_empty_before = True
        dirty = True
        dirty |= _record_accounting(state, "low_water", None, evidence, "empty_error_already_refilled")
    if water_empty_now and not water_empty_before:
        assert active_anchor is not None
        anchor_source, anchor_kind = active_anchor
        if phase_detection.unresolved_ml(state.get("sequential_phase")) > 0:
            # The tank ran dry inside a vacuum-then-mop run: settle what is held
            # so the prediction scored below includes it.
            _resolve_phase_tracker(state, now_ts, keep=True)
        refilled_since_last_anchor = int(state.get("last_empty_anchor_ts") or 0) <= reset_ts
        if nominal_time_context is not None and anchor_kind == "empty" and refilled_since_last_anchor:
            learned = nominal_time_learning.finish_empty(state.get("nominal_time_learning") or {},
                context=nominal_time_context, capacity_ml=nominal_capacity, now_ts=now_ts,
                identity_aliases=nominal_identity_aliases)
            if dreame and pending and not lock_failed:
                original = state.get("nominal_time_learning") or {}
                state["dreame_pending_nominal_sample"] = {
                    "reset": state.get("last_reset_ts") or 0, "context": deepcopy(nominal_time_context),
                    "contexts": deepcopy(original.get("contexts")), "result": learned}
                learned = nominal_time_learning.invalidate(original, "dreame_lock_confirmation_pending")
            state["nominal_time_learning"] = learned
            state["nominal_time_resolution"] = nominal_time_learning.resolve(learned,
                context=nominal_time_context, capacity_ml=nominal_capacity,
                residual_percent=_nominal_residual_percent(device), identity_aliases=nominal_identity_aliases)
        state["last_empty_anchor_ts"] = now_ts
        state["water_empty_active"] = True
        state["water_anchor_source"] = anchor_source
        state["water_anchor_kind"] = anchor_kind
        state["water_anchor_confidence"] = (
            "exact" if anchor_kind == "empty" else "estimated"
        )
        state["water_anchor_candidate_source"] = None
        state["water_anchor_candidate_since_ts"] = 0
        state["last_low_water_ts"] = now_ts
        dirty = True
        capacity = _device_capacity_ml(device)
        # Empty proves a level threshold, never the number of ml drawn. A
        # partial wash has no measured refundable fraction; keep its labelled
        # estimate and qualify it separately instead of inventing 50%.
        predicted_used = _positive_number(state.get("used_ml"))
        initialized = bool(state.get("initialized") or state.get("last_reset_iso"))
        if capacity is not None and initialized:
            state.setdefault("calibration_samples", 0)
            remaining_percent = (
                (_nominal_residual_percent(device) if nominal_eligible else _empty_residual_percent(device))
                if anchor_kind == "empty"
                else _clamp(
                    _number(
                        device.get("low_water_anchor_remaining_percent"),
                        DEFAULT_LOW_WATER_REMAINING_PERCENT,
                    ),
                    0,
                    50,
                )
            )
            calibration_target = capacity * (1 - remaining_percent / 100)
            cycle_long_enough = (
                predicted_used is not None
                and predicted_used >= capacity * max(
                    MIN_CALIBRATION_USAGE_FRACTION, estimation.MIN_CALIBRATION_CYCLE_FRACTION)
            )
            accepted = False
            unconf_accepted = False
            unconfirmed_repeatability_fed = False
            confirmed_before = int(state.get("calibration_samples") or 0)
            unconf_before = int((state.get("unconfirmed_calibration") or {}).get("samples") or 0) if isinstance(state.get("unconfirmed_calibration"), dict) else 0
            reason = "calibration_sample_full_unconfirmed"
            learn_mode = estimation.tank_mode(state)
            # The scale each mode's water was charged with in this tank.
            if (run_mode == "sequential" and learned_sequential is not None
                    and calibration_factor == _clamp(learned_sequential, MIN_CALIBRATION_FACTOR, MAX_CALIBRATION_FACTOR)):
                sim_raw = _positive_number(state.get("calibration_factor"))
                if not int(state.get("calibration_samples") or 0) and state.get("calibration_basis") not in {"robot_pooled", "firmware_carried"}:
                    unconf_sim = estimation.unconfirmed_factor(state)
                    if unconf_sim is not None:
                        sim_raw = unconf_sim
                simultaneous_factor = _clamp(sim_raw or 1, MIN_CALIBRATION_FACTOR, MAX_CALIBRATION_FACTOR)
            else:
                simultaneous_factor = calibration_factor
            sequential_applied = (_clamp(learned_sequential, MIN_CALIBRATION_FACTOR, MAX_CALIBRATION_FACTOR)
                                  if learned_sequential is not None else simultaneous_factor)
            factor_before = sequential_applied if learn_mode == "sequential" else simultaneous_factor
            # Whether this tank's prediction already used a scale learned from
            # an earlier tank of its mode (else it was the prior alone).
            calibrated_prediction = bool(estimation.sequential_window(state)["log_factors"]
                                         if learn_mode == "sequential" else
                                         estimation.seed_log_factors(state) or state.get("setting_model"))
            reset_key = state.get("last_reset_ts") or 0
            strict_incomplete = bool(
                state.get("accounting_incomplete")
                or state.get("cycle_uncounted_interval")
                or state.get("cycle_unmeasured_tray_cleaning")
                or state.get("dreame_lock_failed_reset") == reset_key
            )
            degraded_reasons = set(state.get("cycle_degraded_reasons") or [])
            only_obs_setting_unavailable = (
                not state.get("cycle_degraded_setting")
                or (bool(degraded_reasons) and degraded_reasons <= {"observed_setting_unavailable"})
            )
            auto_repeatability_eligible = bool(
                estimation.is_assumed_full_after_empty(state)
                and learn_mode == "simultaneous"
                and anchor_kind == "empty"
                and not int(state.get("calibration_samples") or 0)
                and not state.get("setting_model")
                and state.get("calibration_basis") not in {"robot_pooled", "firmware_carried"}
                and _is_labeled_estimate_path(device, evidence, whole_cycle_calibration)
            )
            degraded_blocks = bool(
                state.get("cycle_degraded_setting")
                or state.get("dreame_lock_unverified_reset") == reset_key
            )
            if not refilled_since_last_anchor:
                reason = "calibration_sample_no_refill_since_empty"
            elif strict_incomplete or (
                degraded_blocks and not (auto_repeatability_eligible and only_obs_setting_unavailable)
            ):
                reason = "calibration_sample_incomplete_cycle"
            elif state.get("cycle_sequential_estimate") and (
                    not isinstance(state.get("cycle_mode_ml"), dict)
                    or _number(state.get("cycle_phase_undetected_ml"), 0) > estimation.MAX_UNDETECTED_LEARNING_SHARE
                    * _number((state.get("cycle_mode_ml") or {}).get("sequential"), 0)):
                # Much of this vacuum-then-mop tank was charged by an assumption
                # about the phase split (no wash between the phases was seen);
                # it must not rescale the learned calibration.
                reason = "calibration_sample_sequential_estimate"
            elif learn_mode is None:
                # Neither mode used 80% of the tank: it cannot teach either scale.
                reason = "calibration_sample_mixed_modes"
            elif (predicted_used is not None and _number(state.get("cycle_crossing_spread_ml"), 0)
                  > SETTING_CROSSING_CALIBRATION_FRACTION * predicted_used):
                # Setting changes left too much of this tank between two rates;
                # the balance stays known, but the tank cannot teach a factor.
                reason = "calibration_sample_setting_crossing"
            elif not cycle_long_enough:
                reason = "low_water_detected_without_sample"
            elif state.get("cycle_full_confirmed") is True and learn_mode == "sequential":
                # A detected vacuum-then-mop tank teaches its own scale; the
                # simultaneous (legacy) calibration keys are left as they are.
                stored = estimation.sequential_window(state)
                pending = (stored["pending_log_factor"]
                           if stored["pending_context"] == calibration_context else None)
                observed_factor = sequential_applied * calibration_target / predicted_used
                window, learned, accepted, reason, pending = estimation.update_calibration(
                    stored["log_factors"], observed_factor,
                    band_fraction=estimation.band_fraction(device.get("estimate_basis"), device.get("uncertainty_percent")),
                    pending=pending, prior_log=math.log(sequential_applied))
                watched_refills = bool(device.get("reset_door_sensor") or str(
                    device.get("dock_clean_water_sensor") or "").startswith("binary_sensor.")) and not state.get(
                    "cycle_unobserved_refill_possible")
                overshoot_limit = capacity * (1 + OVER_CAPACITY_OBSERVED_TOLERANCE) if watched_refills else capacity
                if predicted_used > overshoot_limit and reason != "calibration_sample_out_of_range":
                    window, learned = stored["log_factors"], stored["factor"]
                    accepted, reason, pending = False, "calibration_sample_over_capacity", None
                state["calibration_sequential"] = {
                    "log_factors": [round(value, 6) for value in window], "factor": round(learned, 4),
                    "samples": len(window),
                    "pending_log_factor": round(pending, 6) if pending is not None else None,
                    "pending_context": calibration_context if pending is not None else None}
            elif state.get("cycle_full_confirmed") is True:
                # One confirmed full-to-empty cycle fits the effective balance
                # against nominal usable capacity. It is NOT a measured volume.
                window = estimation.seed_log_factors(state)
                basis_before = state.get("calibration_basis")
                pending = _float_or_none(state.get("calibration_pending_log_factor"))
                if state.get("calibration_pending_context") != calibration_context:
                    pending = None
                observed_factor = simultaneous_factor * calibration_target / predicted_used
                held = _float_or_none(state.get("calibration_partial_refill_log_factor"))
                if state.get("calibration_partial_refill_context") != calibration_context:
                    held = None
                # A full tank inferred from the lid and the tank taken out can
                # only overstate the start: nobody fills above full, but a top-up
                # leaves less than full. A tank that used less than predicted is
                # then as well explained by a partial refill as by a too-high
                # factor. One such tank waits for a second to confirm it; a tank
                # that used more than predicted is never explained that way.
                inferred_full = state.get("cycle_full_confirmation_source") not in FULL_CONFIRMATION_SOURCES
                lower = observed_factor < simultaneous_factor
                state["calibration_partial_refill_log_factor"] = None
                state["calibration_partial_refill_context"] = None
                if inferred_full and lower and len(window) >= 3 and (
                        held is None or abs(math.log(observed_factor) - held) > estimation.CONFIRMATION_LOG_RATIO):
                    learned, accepted, reason = simultaneous_factor, False, "calibration_sample_partial_refill_possible"
                    if MIN_CALIBRATION_FACTOR <= observed_factor <= MAX_CALIBRATION_FACTOR:
                        state["calibration_partial_refill_log_factor"] = round(math.log(observed_factor), 6)
                        state["calibration_partial_refill_context"] = calibration_context
                else:
                    if inferred_full and lower and held is not None:
                        window, _, _, _, _ = estimation.update_calibration(window, math.exp(held))
                    window, learned, accepted, reason, pending = estimation.update_calibration(
                        window, observed_factor,
                        band_fraction=estimation.band_fraction(device.get("estimate_basis"), device.get("uncertainty_percent")),
                        pending=pending,
                        # A combination without its own tanks is gated around the
                        # robot's pooled scale it was charged with (5.17.0).
                        prior_log=math.log(simultaneous_factor) if simultaneous_factor and simultaneous_factor > 0 else None)
                watched_refills = bool(device.get("reset_door_sensor") or str(
                    device.get("dock_clean_water_sensor") or "").startswith("binary_sensor.")) and not state.get(
                    "cycle_unobserved_refill_possible")
                overshoot_limit = capacity * (1 + OVER_CAPACITY_OBSERVED_TOLERANCE) if watched_refills else capacity
                over_capacity_rejected = False
                if predicted_used > overshoot_limit and reason != "calibration_sample_out_of_range":
                    # Full at the start does not prove no later unreported top-up.
                    # With a lid or dock tank signal a top-up starts a new cycle,
                    # so a small overshoot is the estimate's own error to learn.
                    window, learned = estimation.seed_log_factors(state), simultaneous_factor
                    accepted, reason, pending = False, "calibration_sample_over_capacity", None
                    over_capacity_rejected = True
                if not accepted and len(window) == 0:
                    # Never leak temporary unconfirmed scale or structural priors
                    # into confirmed calibration keys when no confirmed sample exists.
                    learned = _positive_number(state.get("calibration_factor")) or 1
                next_basis = (
                    "confirmed_full_nominal_empty"
                    if accepted or basis_before not in {"robot_pooled", "firmware_carried"}
                    else basis_before
                )
                state.update(calibration_log_factors=[round(value,6) for value in window],
                             calibration_factor=round(learned,4), calibration_samples=len(window),
                             calibration_pending_log_factor=round(pending,6) if pending is not None else None,
                             calibration_pending_context=calibration_context if pending is not None else None,
                             calibration_basis=next_basis)
                if (
                    over_capacity_rejected
                    and len(window) == 0
                    and learn_mode == "simultaneous"
                    and anchor_kind == "empty"
                    and not state.get("setting_model")
                    and basis_before not in {"robot_pooled", "firmware_carried"}
                    and _is_labeled_estimate_path(device, evidence, whole_cycle_calibration)
                ):
                    # Point 2: a confirmed tank rejected solely for over_capacity
                    # on a robot with zero accepted samples feeds the isolated
                    # repeatability learner so an overestimated prior can converge.
                    unconf_rec, _, _ = estimation.update_unconfirmed_calibration(
                        state.get("unconfirmed_calibration"),
                        observed_factor,
                        predicted_ml=predicted_used,
                        target_ml=calibration_target,
                        basis=device.get("estimate_basis"),
                        uncertainty=device.get("uncertainty_percent"),
                        ts=now_ts,
                    )
                    state["unconfirmed_calibration"] = unconf_rec
                    unconfirmed_repeatability_fed = True
            elif (
                estimation.is_assumed_full_after_empty(state)
                and learn_mode == "simultaneous"
                and anchor_kind == "empty"
                and not int(state.get("calibration_samples") or 0)
                and not state.get("setting_model")
                and state.get("calibration_basis") not in {"robot_pooled", "firmware_carried"}
                and _is_labeled_estimate_path(device, evidence, whole_cycle_calibration)
            ):
                # G2: isolated repeatability learning from unconfirmed
                # empty-to-empty cycles. Never writes to confirmed calibration keys.
                observed_factor = simultaneous_factor * calibration_target / predicted_used
                unconf_rec, unconf_accepted, unconf_reason = estimation.update_unconfirmed_calibration(
                    state.get("unconfirmed_calibration"),
                    observed_factor,
                    predicted_ml=predicted_used,
                    target_ml=calibration_target,
                    basis=device.get("estimate_basis"),
                    uncertainty=device.get("uncertainty_percent"),
                    ts=now_ts,
                )
                state["unconfirmed_calibration"] = unconf_rec
                # Keep accepted=False in calibration_history so unconfirmed cycles
                # are never treated as user-confirmed tanks.
                accepted = False
                reason = unconf_reason
            if unconf_accepted:
                state["total_accepted_tanks"] = max(int(state.get("total_accepted_tanks") or 0), unconf_before) + 1
            if predicted_used is not None and cycle_long_enough:
                if accepted:
                    state["total_accepted_tanks"] = max(int(state.get("total_accepted_tanks") or 0), confirmed_before) + 1
                if (
                    device.get("accounting_evidence") == estimation.LABELED_ESTIMATE
                    and not isinstance(state.get("learned_base_rates"), dict)
                    and estimation.has_learned_calibration(state)
                ):
                    state["learned_base_rates"] = {
                        "usage_ml_per_m2": dict(device.get("usage_ml_per_m2") or {}),
                        "usage_ml_per_active_minute": dict(device.get("usage_ml_per_active_minute") or {}),
                        "wash_volume_ml": device.get("wash_volume_ml"),
                        "intensity_factor": dict(device.get("intensity_factor") or {}),
                        "community_setting_rates": dict(device.get("community_setting_rates") or {}),
                        "rate_signal": device.get("rate_signal") or "mop_mode",
                        "estimate_basis": device.get("estimate_basis"),
                        "uncertainty_percent": device.get("uncertainty_percent"),
                        "mop_system": device.get("mop_system"),
                        "profile_key": device.get("profile_key"),
                    }
                _append_calibration_history(state, now_ts, predicted_used, calibration_target,
                                            factor_before, accepted, reason, mode=learn_mode,
                                            calibrated=calibrated_prediction,
                                            unconfirmed_repeatability=(
                                                unconfirmed_repeatability_fed
                                                or bool(reason and reason.startswith("unconfirmed_repeatability_"))
                                            ),
                                            unconfirmed_accepted=(
                                                reason in {"unconfirmed_repeatability_learned", "unconfirmed_repeatability_confirmed_shift"}
                                            ))
                if accepted and calibrated_prediction:
                    # What the estimate missed before learning from this tank
                    # sizes the band of the next ones (same mode).
                    estimation.record_residual(state, learn_mode or "simultaneous",
                                               state["calibration_history"][0]["error_percent"], now_ts)
                cycle_settings = state.get("cycle_setting_ml")
                sample = (estimation.setting_sample(calibration_target, cycle_settings, now_ts)
                          if accepted and learn_mode == "simultaneous" and isinstance(cycle_settings, dict)
                          and cycle_settings.get("reset_ts") == (state.get("last_reset_ts") or 0) else None)
                if sample is not None:
                    # One equation per tank for the setting model.
                    samples = [s for s in (state.get("setting_samples") or []) if isinstance(s, dict)]
                    samples = [*samples, sample][-estimation.SETTING_SAMPLE_WINDOW:]
                    state["setting_samples"] = samples
                    state["setting_model"] = estimation.fit_setting_model(samples)
                state["last_calibration_predicted_ml"] = round(predicted_used, 2)
                state["last_calibration_target_ml"] = round(calibration_target, 2)
            # Preserve legacy factor/windows/history for upgrade and rollback.
            # Relative anchor calibration remains separate from independently
            # measured local rates. Repetition does not confirm physical volume.
            _set_used_at_anchor(state, calibration_target)
            dirty |= _record_accounting(state, "low_water", None,
                                       "device_calibrated" if accepted else evidence,
                                       "low_water_calibrated" if accepted else reason)
        elif (
            capacity is None
            and initialized
            and anchor_kind == "empty"
            and refilled_since_last_anchor
            and predicted_used is not None
            and not (state.get("accounting_incomplete") or state.get("cycle_uncounted_interval") or
                     state.get("cycle_degraded_setting") or state.get("cycle_unmeasured_tray_cleaning"))
            and estimation.tank_mode(state) == "simultaneous"
            and (state.get("cycle_full_confirmed") is True or estimation.is_assumed_full_after_empty(state))
            and _is_labeled_estimate_path(device, evidence, whole_cycle_calibration)
        ):
            # G3: dimensionless empty-to-empty repeatability learning without guessing ml.
            rel_rec, _rel_accepted, rel_reason = estimation.update_relative_empty_calibration(
                state.get("relative_empty_calibration"),
                predicted_used,
                ts=now_ts,
            )
            state["relative_empty_calibration"] = rel_rec
            dirty |= _record_accounting(state, "low_water", None, evidence, rel_reason)
        else:
            dirty |= _record_accounting(
                state,
                "low_water",
                None,
                evidence,
                "low_water_detected",
            )
    elif water_empty_before and not water_empty_now:
        previous_anchor_source = state.get("water_anchor_source")
        cleared = False
        if previous_anchor_source in water_anchor_states:
            cleared = water_anchor_states[previous_anchor_source][0] is False
        elif previous_anchor_source is None and len(water_anchor_states) == 1:
            # Older records lack a source. The sole observed source supplies
            # both the clear signal and the reservoir scope for migration.
            previous_anchor_source, (is_empty, _) = next(iter(water_anchor_states.items()))
            cleared = is_empty is False
        if cleared and anchor_scope_matches(device, previous_anchor_source):
            do_reset = True
            exact_empty_reset = exact_empty_reset or state.get("water_anchor_kind") == "empty"
        elif cleared and not do_reset:
            # Retire a legacy or foreign alarm when its own source clears, but
            # never infer a refill without a matching reservoir contract.
            state["water_empty_active"] = False
            state["water_empty_acknowledged"] = False
            dirty = True
            dirty |= _record_accounting(state, "refill", None, evidence, "refill_volume_unmeasured")

    # Clearing an empty/shortage alarm does not by itself prove a full refill.
    # An exact empty that clears is a refill when the user keeps automatic
    # refill on (default for an inferred dock contract); a threshold alarm needs
    # an explicitly authored contract. A refill the user already reported while
    # the error was showing is not repeated when the error clears.
    if do_reset and state.get("water_empty_acknowledged"):
        do_reset = False
        state["water_empty_active"] = False
        state["water_empty_acknowledged"] = False
        dirty = True
        dirty |= _record_accounting(state, "refill", None, evidence, "refill_already_recorded")
    elif do_reset:
        auto_preference = device.get("refill_on_dock_clear")
        contract = bool(device.get("refill_on_clear", False))
        if auto_preference is False:
            refill_allowed = False
        elif exact_empty_reset:
            refill_allowed = True if auto_preference is True else contract
        else:
            refill_allowed = contract and not device.get("refill_on_clear_inferred")
        if not refill_allowed:
            do_reset = False
            if state.get("water_empty_active"):
                # The empty condition ended; the tank stays at its anchor until
                # the user reports the refill.
                state["water_empty_active"] = False
                dirty = True
            dirty |= _record_accounting(state, "refill", None, evidence, "refill_volume_unmeasured")

    if do_reset and cooldown_ok:
        apply_refill(state, now_ts, "dock_cleared", rebaseline=False,
            full_practice_confirmed=device.get("full_refill_practice_confirmed") is True)
        dirty = True
        dirty |= _record_accounting(state, "refill", None, evidence, "refill_detected")

    if state.get("last_status") != curr_status:
        state["last_status"] = curr_status
        dirty = True
    if curr_area is not None:
        next_area = curr_area
        if hold_area_baseline:
            next_area = area_baseline if area_baseline is not None else last_area
        if state.get("last_area") != next_area:
            state["last_area"] = next_area
            state["last_area_ts"] = now_ts
            dirty = True
    if (
        curr_duration_seconds is not None
        and state.get("last_duration_seconds") != curr_duration_seconds
    ):
        state["last_duration_seconds"] = curr_duration_seconds
        dirty = True
    if state.get("last_dock_err") != curr_dock_err:
        state["last_dock_err"] = curr_dock_err
        dirty = True
    if state.get("last_dock_status") != curr_dock_status:
        state["last_dock_status"] = curr_dock_status
        dirty = True
        dirty = True
    if state.get("last_tick_ts") != now_ts:
        state["last_tick_ts"] = now_ts
        dirty = True

    if whole_cycle_calibration is not None:
        _record_accounting(state, "whole_cycle", None, "device_calibration", "whole_cycle_pending")
        if (not session_running and not wash_now and curr_status in _SESSION_END_STATES
                and state.get("session_start_ts")):
            exposure = curr_area - state.get("session_start_area", 0) if curr_area is not None and state.get("session_start_area") is not None else None
            resolution = resolve_consumption_profile(consumption_context, {"area_m2": exposure}, whole_cycle_calibration)
            state["consumption_resolution"] = resolution
            if (state.get("session_exposure_complete") and state.get("session_accounting_valid")
                    and resolution.get("source") == "device_calibration" and resolution.get("method") == "area"):
                if not (state.get("water_empty_active") and not state.get("water_empty_acknowledged")):
                    _replace_session_consumption(state, exposure * resolution["coefficient"], now_ts, exposure)
                state["session_resolution"] = deepcopy(resolution)
                _record_accounting(state, "whole_cycle", resolution["coefficient"], "device_calibration", None)
            elif auto_profile is not None and whole_cycle_calibration is auto_profile and (
                    not state.get("session_exposure_complete") or not state.get("session_accounting_valid")):
                state.update(session_accounting_valid=False, session_water_broken=True, accounting_incomplete=True)
                state["consumption_resolution"] = {**resolution, "source": "unknown", "profile_id": None,
                                                   "coefficient": None, "reason": "physical_exposure_incomplete"}
                _record_accounting(state, "unknown", None, None, "physical_exposure_incomplete")
            elif whole_cycle_fallback:
                # A predictor's domain failure is not missing physical exposure.
                # Keep the recorded automatic estimate and allow new measurements
                # to extend the domain. Actual gaps remain marked separately.
                state["session_resolution"] = deepcopy(resolution)
                state["whole_cycle_fallback_reason"] = resolution.get("reason") or "incomplete_cycle"
                _record_accounting(state, "area", usage_per_m2 or usage_per_minute, evidence, "whole_cycle_estimate_fallback")
            else:
                state.update(session_accounting_valid=False, session_water_broken=True)
                state["accounting_incomplete"] = True
                _record_accounting(state, "unknown", None, None, resolution.get("reason") or "incomplete_cycle")
        dirty = True
    pass_reasons = set(state.get(_PASS_REASONS_KEY) or ())
    # A valid time rate covered this interval; lack of an area coefficient
    # did not lose water exposure. Other gaps and missing rates still apply.
    if time_interval_counted or distance_counted:
        pass_reasons.discard("missing_area_rate")
    exposure_possible = bool(session_running or wash_now or state.get("session_start_ts")
                             or state.get("verified_wash_active"))
    if (unobserved_exposure or pass_reasons & _MISSING_RATE_REASONS
            or (exposure_possible and pass_reasons & _GAP_REASONS)):
        state["accounting_incomplete"] = True
        state[_PASS_EXPOSURE_LOST_KEY] = True
    if completed_wash_resolution is not None:
        state["consumption_resolution"] = deepcopy(completed_wash_resolution)
        _record_accounting(state, "wash", completed_wash_resolution["coefficient"],
                           completed_wash_resolution["source"], None)
    # A whole-cycle calibration charges the run when it ends at the dock, so
    # such a run is never closed early.
    idle_close_ts = (_idle_close_ts(state, vac_state, curr_status, wash_now, now_ts)
                     if whole_cycle_calibration is None else None)
    if idle_close_ts is not None:
        _finish_session(state, False, "idle", idle_close_ts, curr_area)
        state.update(session_idle_closed=True, session_idle_since_ts=None)
        dirty = True
    if _is_cleaning(vac_state, curr_status, None):
        effective_floor_intensity = intensity_factor
        if (effective_floor_intensity is None
                and (missing_intensity_signal or unmapped_intensity is not None)
                and isinstance(device.get("intensity_factor"), dict)
                and _is_labeled_estimate_path(device, evidence, whole_cycle_calibration)):
            fallback_intensity = _positive_number(state.get("task_last_intensity_factor"))
            effective_floor_intensity = fallback_intensity if fallback_intensity is not None else 1.0
        state.update(last_floor_ts=now_ts, last_floor_identity=floor_identity,
                     last_floor_rate_settings=deepcopy(rate_settings),
                     last_floor_usage_per_m2=usage_per_m2,
                     last_floor_split_identity=split_floor_identity,
                     last_floor_intensity_factor=effective_floor_intensity, last_floor_evidence=evidence,
                     last_floor_sequential_estimate=sequential_estimate)
        if curr_area == state.get("session_start_area"):
            state["session_context"] = deepcopy(consumption_context)
            state["session_resolution"] = deepcopy(state.get("consumption_resolution"))
    _finish_session(state, session_running or wash_now, curr_status, now_ts, curr_area)
    # These explicit phase labels indicate activity, not a measured volume or
    # completion. No live source contract currently supplies the quantity.
    dock_activity = next((name for name in (curr_dock_status, curr_status) if name in {
        "tray_cleaning", "cleaning_tray", "washing_tray", "cleaning_wash_tray",
        "refilling_robot_tank", "robot_tank_refilling", "transferring_water_to_robot",
    }), None)
    if dock_activity:
        is_transfer = dock_activity in {"refilling_robot_tank", "robot_tank_refilling", "transferring_water_to_robot"}
        tracked = device.get("tracked_reservoir")
        has_live_volume = bool(device.get("water_volume_sensor")) or (state.get("accounting_v2") or {}).get("status") == "known"
        if is_transfer:
            if tracked == "robot_clean" and not has_live_volume and device.get("refill_on_dock_clear") is not False:
                # Never overwrite refill_revert or duplicate refill_history while
                # the tank is still at 0 ml from the same unconsumed transfer.
                already_refilled_transfer = (
                    state.get("last_reset_source") == "dock_cleared"
                    and (state.get("last_dock_transfer") or {}).get("action") == "refill"
                    and _number(state.get("used_ml"), 0) == 0
                )
                if not state.get("dock_transfer_active") and not already_refilled_transfer:
                    apply_refill(
                        state, now_ts, "dock_cleared", rebaseline=False,
                        full_practice_confirmed=device.get("full_refill_practice_confirmed") is True,
                        allow_assumed_full=False,
                    )
                    state["last_dock_transfer"] = {"status": dock_activity, "ts": now_ts,
                                                   "reservoir": "robot_clean", "action": "refill"}
                    _record_accounting(state, "refill", None, evidence, "robot_tank_refilled_by_dock")
                state["dock_transfer_active"] = True
                dirty = True
            elif tracked in {"dock_clean", None}:
                # Water moved from the dock to the robot is accounted for via floor usage;
                # never double-count or invalidate the dock balance.
                state["last_dock_transfer"] = {"status": dock_activity, "ts": now_ts,
                                               "reservoir": tracked, "action": "tracked_via_floor"}
                state["dock_transfer_active"] = True
                dirty = True
        else:
            if state.get("dock_transfer_active"):
                state["dock_transfer_active"] = False
                dirty = True
            if tracked in {"dock_clean", "dock_dirty", None}:
                state["last_unmeasured_dock_activity"] = {"status": dock_activity, "ts": now_ts,
                                                          "reason": "dock_activity_volume_unmeasured"}
                if not has_live_volume:
                    if _is_labeled_estimate_path(device, evidence, whole_cycle_calibration):
                        state["cycle_unmeasured_tray_cleaning"] = True
                        state["session_accounting_valid"] = False
                    else:
                        state.update(accounting_incomplete=True, session_accounting_valid=False)
                _record_accounting(
                    state, "dock_activity", None,
                    evidence if _is_labeled_estimate_path(device, evidence, whole_cycle_calibration) else None,
                    "dock_activity_volume_unmeasured",
                )
                dirty = True
    elif state.get("dock_transfer_active"):
        state["dock_transfer_active"] = False
        dirty = True
    return state, dirty


def _idle_close_ts(state: dict[str, Any], vac_state: str | None, status: str | None, wash_now: bool,
                   now_ts: int) -> int | None:
    """When a run that waits off the dock should be closed (its idle start), else None."""
    if not state.get("session_start_ts") or wash_now:
        state["session_idle_since_ts"] = None
        return None
    idle = (vac_state in _IDLE_OFF_DOCK_STATES and status not in _ACTIVE_CLEANING_STATES
            and status not in MOP_WASH_STATES)
    if not idle:
        state["session_idle_since_ts"] = None
        return None
    since = int(state.get("session_idle_since_ts") or now_ts)
    state["session_idle_since_ts"] = since
    return since if now_ts - since >= SESSION_IDLE_CLOSE_SECONDS * 1000 else None


_USER_RATE_EVIDENCE = frozenset({"user_calibration", "explicit_user_configuration"})


def _is_labeled_estimate_path(
    device: dict[str, Any],
    evidence: Any,
    whole_cycle_calibration: Any = None,
) -> bool:
    """True only when accounting runs on a labelled estimate (never verified/physical/user)."""
    return bool(
        device.get("estimate_basis") in estimation.ESTIMATE_BASES
        and device.get("accounting_evidence") == estimation.LABELED_ESTIMATE
        and evidence in {estimation.LABELED_ESTIMATE, "device_calibrated"}
        and not device.get("water_volume_sensor")
        and not device.get("consumption_calibration")
        and whole_cycle_calibration is None
    )


def _is_dreame_degradable_rate_path(
    device: dict[str, Any],
    evidence: Any,
    whole_cycle_calibration: Any = None,
) -> bool:
    """True for labelled estimates and user-configured rates (never physical sensors)."""
    if _is_labeled_estimate_path(device, evidence, whole_cycle_calibration):
        return True
    return bool(
        device.get("accounting_evidence") in _USER_RATE_EVIDENCE
        and evidence in (_USER_RATE_EVIDENCE | {"device_calibrated"})
        and not device.get("water_volume_sensor")
        and not device.get("consumption_calibration")
        and whole_cycle_calibration is None
    )


def _mark_cycle_degraded(state: dict[str, Any], reason: str) -> None:
    state["cycle_degraded_setting"] = True
    reasons = list(state.get("cycle_degraded_reasons") or [])
    if reason not in reasons:
        reasons.append(reason)
    state["cycle_degraded_reasons"] = reasons


def _nominal_residual_percent(device: dict[str, Any]) -> float:
    """Explicit nominal assumption; never claim an observed pump threshold."""
    value = _float_or_none(device.get("empty_residual_percent"))
    return _clamp(value, 0, 20) if value is not None else estimation.DEFAULT_EMPTY_RESIDUAL_PERCENT


def _empty_residual_percent(device: dict[str, Any]) -> float:
    """Water a dock cannot draw when it reports empty.

    Only a labelled estimate closes a tank below full capacity: the pump intake
    leaves a small unusable residual (benchmarked default 5%). An authored or
    measured contract keeps its exact empty semantics.
    """
    explicit = _float_or_none(device.get("empty_residual_percent"))
    if explicit is not None:
        return _clamp(explicit, 0, 20)
    if device.get("estimate_basis") and device.get("water_anchor_reservoir_inferred"):
        return estimation.DEFAULT_EMPTY_RESIDUAL_PERCENT
    return 0.0


def _append_calibration_history(state, now_ts, predicted, target, factor_before, accepted, reason, wash_refund=0.0,
                                mode=None, calibrated=None, unconfirmed_repeatability=False,
                                unconfirmed_accepted=False):
    """Keep a prequential record: the prediction was made before learning from this tank."""
    error = (predicted - target) / target * 100 if target else None
    record = {"ts": now_ts, "predicted_ml": round(predicted, 1), "target_ml": round(target, 1),
              "error_percent": round(error, 1) if error is not None else None,
              "factor_before": round(factor_before, 4), "accepted": bool(accepted), "reason": reason}
    if wash_refund:
        record["failed_wash_refund_ml"] = round(wash_refund, 1)
    record["basis"] = "nominal_capacity"
    record["measurement_confirmed"] = False
    if unconfirmed_repeatability:
        record["unconfirmed_repeatability"] = True
    if unconfirmed_accepted:
        record["unconfirmed_accepted"] = True
    if mode is not None:
        record["mode"] = mode
    if calibrated is not None:
        record["calibrated"] = bool(calibrated)
    # L1: attach per-tank wash counts, assumed vs measured water, and other dock uses.
    tel = state.get("cycle_dock_telemetry")
    if isinstance(tel, dict) and tel.get("reset_ts") == (state.get("last_reset_ts") or 0):
        record["wash_count_completed"] = int(tel.get("wash_count_completed") or 0)
        record["wash_count_failed"] = int(tel.get("wash_count_failed") or 0)
        record["assumed_wash_ml"] = round(float(tel.get("assumed_wash_ml") or 0.0), 1)
        record["measured_water_ml"] = round(float(tel.get("measured_water_ml") or 0.0), 1)
        record["other_dock_water_ml"] = round(float(tel.get("other_dock_water_ml") or 0.0), 1)
    if wash_refund and not (isinstance(tel, dict) and tel.get("reset_ts") == (state.get("last_reset_ts") or 0)):
        # Legacy states may have a refund but no per-wash telemetry. Newer
        # telemetry already records the failure and any successful retry.
        record["wash_count_failed"] = 1
    # J2/L2/L3/L4: attach per-tank allowlisted settings combo or full tank composition.
    reset_ts = state.get("last_reset_ts") or 0
    buckets_holder = state.get("cycle_setting_buckets")
    cycle_groups = (state.get("cycle_setting_ml") or {}).get("groups") if isinstance(state.get("cycle_setting_ml"), dict) else {}
    if isinstance(buckets_holder, dict) and buckets_holder.get("reset_ts") == reset_ts and isinstance(buckets_holder.get("combos"), dict):
        combos = list(buckets_holder["combos"].values())
        total_area = sum(float(c.get("area_m2") or 0.0) for c in combos if isinstance(c, dict))
        total_dur = sum(float(c.get("duration_min") or 0.0) for c in combos if isinstance(c, dict))
        total_water = sum(float(c.get("water_ml") or 0.0) for c in combos if isinstance(c, dict))
        all_sessions = {sid for c in combos if isinstance(c, dict) for sid in (c.get("session_ids") or [])}
        if total_area > 0:
            record["area_m2"] = round(total_area, 2)
        if total_dur > 0:
            record["duration_min"] = round(total_dur, 2)
        if total_water > 0:
            record["water_ml"] = round(total_water, 2)
        if all_sessions:
            record["session_count"] = len(all_sessions)
        active_modes = {c.get("run_mode") for c in combos if isinstance(c, dict) and c.get("run_mode")}
        if len(active_modes) == 1:
            record["run_mode"] = next(iter(active_modes))
        elif len(active_modes) > 1:
            record["run_mode"] = "mixed"
        if any(float(c.get("measured_water_ml") or 0.0) > 0 for c in combos if isinstance(c, dict)):
            record["measurement_source"] = "real_sensor"
        elif len(combos) == 1 and isinstance(combos[0], dict) and combos[0].get("measurement_source"):
            record["measurement_source"] = combos[0]["measurement_source"]
        if len(combos) == 1 and len(cycle_groups or {}) <= 1 and isinstance(combos[0], dict):
            record["settings_combo"] = deepcopy(combos[0].get("settings"))
            record["mixed_settings"] = False
            if _positive_number(combos[0].get("base_rate_ml_per_m2")) is not None:
                record["base_rate_ml_per_m2"] = round(float(combos[0]["base_rate_ml_per_m2"]), 3)
        elif len(combos) >= 2 or len(cycle_groups or {}) >= 2:
            record["settings_combo"] = None
            record["mixed_settings"] = True
            # L2: store full per-combo tank composition for mixed-tank regression.
            record["tank_composition"] = [
                {
                    "settings": deepcopy(c.get("settings")),
                    "area_m2": round(float(c.get("area_m2") or 0.0), 2),
                    "duration_min": round(float(c.get("duration_min") or 0.0), 2),
                    "wash_count_completed": int(c.get("wash_count_completed") or 0),
                    "wash_count_failed": int(c.get("wash_count_failed") or 0),
                    "session_count": len(c.get("session_ids") or []),
                    "assumed_floor_ml": round(float(c.get("assumed_floor_ml") or 0.0), 1),
                    "assumed_wash_ml": round(float(c.get("assumed_wash_ml") or 0.0), 1),
                }
                for c in combos
                if isinstance(c, dict)
            ]
    elif isinstance(cycle_groups, dict) and len(cycle_groups) >= 2:
        record["settings_combo"] = None
        record["mixed_settings"] = True
    state["calibration_history"] = [record, *(state.get("calibration_history") or [])][:12]


def _read_reservoir_levels(hass, device):
    """Read distinct physical quantities; a transfer is not system consumption."""
    bindings = device.get("reservoir_volume_sensors")
    bindings = bindings if isinstance(bindings, dict) else {}
    capacities = device.get("reservoirs_ml")
    capacities = capacities if isinstance(capacities, dict) else {}
    result = {}
    for reservoir in ("dock_clean", "dock_dirty", "robot_clean", "robot_dirty", "detergent"):
        entity = bindings.get(reservoir)
        reason, volume = "volume_sensor_unbound", None
        if isinstance(entity, str) and entity:
            if not entity.startswith("sensor."):
                reason = "volume_sensor_domain_invalid"
            elif list(bindings.values()).count(entity) > 1:
                reason = "ambiguous_reservoir_binding"
            else:
                sample = hass.states.get(entity)
                volume = _float_or_none(sample.state) if sample else None
                unit = sample.attributes.get("unit_of_measurement") if sample else None
                reason = None
                if volume is None:
                    reason = "volume_sensor_unavailable"
                elif unit not in {"ml", "mL", "l", "L"}:
                    reason = "volume_unit_unknown"
                else:
                    volume *= 1000 if unit in {"l", "L"} else 1
                    capacity = _positive_number(capacities.get(reservoir))
                    if volume < 0 or (capacity is not None and volume > capacity):
                        reason = "volume_out_of_range"
        result[reservoir] = {"volume_ml": volume if reason is None else None,
                             "source": "physical_sensor" if reason is None else "unknown", "reason": reason}
    return result


def _finish_session(state, running, status, now_ts, area):
    """Persist a bounded automatic history, keeping unknown water as null."""
    start = state.get("session_start_ts")
    if not start:
        return
    reason = str(state.get("last_accounting_reason") or "")
    if reason.startswith("missing_") or "unavailable" in reason or reason.endswith("gap"):
        state.update(session_accounting_valid=False, session_water_broken=True)
    if running or status not in _SESSION_END_STATES:
        return
    measured = state.get("last_accounting_evidence") in {"measured_volume", "user_calibration", "explicit_user_configuration", "device_calibrated", "verified_model", "device_calibration", "split_learning", estimation.LABELED_ESTIMATE}
    measured = measured or (state.get("session_resolution") or {}).get("source") in {"verified_model", "device_calibration", "split_learning"}
    # accounting_valid marks a clean measurement (one context, no refill) for
    # calibration and sharing. The history keeps the water of any run whose
    # counting was never broken, including one that changed settings or was
    # refilled midway.
    counted = state.get("session_accounting_valid") or not state.get("session_water_broken", True)
    split_estimate = ((state.get("session_resolution") or {}).get("source") == "split_learning"
                      or state.get("last_accounting_evidence") == "split_learning")
    if split_estimate and not state.get("session_exposure_complete"):
        counted = False
    water = max(0, _number(state.get("used_ml"),0)-_number(state.get("session_start_used_ml"),0)) if measured and counted else None
    first_area = _float_or_none(state.get("session_start_area"))
    record = {"ts": now_ts, "started_ts": start, "type": "automatic", "water": water,
              "area": (round(max(0, area - first_area) + (_float_or_none(state.get("session_area_carry")) or 0.0), 2)
                       if area is not None and first_area is not None else None),
              "duration": round(max(0,now_ts-start)/60000,1), "method":state.get("last_accounting_source"),
              "evidence":state.get("last_accounting_evidence"),
              "context": deepcopy(state.get("session_context")),
              "resolution": deepcopy(state.get("session_resolution")),
              "accounting_valid": bool(state.get("session_accounting_valid")),
              "exposure_complete": bool(state.get("session_exposure_complete")),
              "segments": state.get("session_segments", 1),
              "action_totals": deepcopy(state.get("session_action_totals") or {}),
              "exposures": deepcopy(state.get("session_exposures") or {}),
              "accounting_version": 3,
              "completed": status not in {"idle", "standby", "sleeping"} and not state.get("water_empty_active") and not state.get("session_forecast_interrupted")}
    split_observation.finish(state, record, status)
    state["automatic_sessions"] = [record, *(state.get("automatic_sessions") or [])][:50]
    state["session_start_ts"] = None
    state.pop("session_settled_context_change", None)
    state["session_whole_calibration"] = None
    state.pop("task_last_observed_settings", None)
    state.pop("session_task_scope", None)
    state.pop("task_last_intensity_factor", None)
    state.pop("task_last_rate_usage_per_m2", None)


def list_vacuums(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Return enriched, registry-backed vacuum descriptors for the card."""
    from .discovery import descriptors_from_hass

    return descriptors_from_hass(hass)


def _devices_to_tick(
    hass: HomeAssistant, settings: dict[str, Any], tank_states: dict[str, Any] | None = None,
    stored: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    from .sensor_calculations import build_vacuum_devices
    from .storage import measurement_identity

    devices = build_vacuum_devices(settings, tank_states or {}, list_vacuums(hass))
    result = []
    for device in devices:
        effective = apply_custom_calibration(device, settings)
        origin, proven = measurement_identity(stored or {}, effective["vacuum_entity"])
        effective["measurement_identity"] = origin
        effective["measurement_identity_aliases"] = sorted(proven)
        profiles = effective.get("consumption_calibration")
        if isinstance(profiles, (dict, list)):
            def scoped(profile):
                return ({**profile, "device_id": origin} if isinstance(profile, dict)
                        and profile.get("device_id") in proven else profile)
            effective["consumption_calibration"] = [scoped(p) for p in profiles] if isinstance(profiles, list) else scoped(profiles)
        result.append(effective)
    return result


def _has_user_priv_helpers(
    hass: HomeAssistant, device: dict[str, Any]
) -> bool:
    """Return True if the device config references a user-owned helper that
    already tracks water usage server-side (input_number / input_datetime /
    template sensor created by a DIY automation). In that case the integration
    must defer accounting to the user's existing setup and only display state.

    A configured helper remains authoritative while unavailable; readers
    project its current value without replacing the stored accounting state.
    """
    return any(device.get(key) for key in ("water_used_input", "water_used_sensor", "water_sensor"))


def _state_value(hass: HomeAssistant, entity_id: str | None) -> str | None:
    if not entity_id:
        return None
    state = hass.states.get(entity_id)
    return state.state if state is not None else None


def _entity_or_vacuum_attribute(
    hass: HomeAssistant,
    entity_id: str | None,
    vacuum_state: Any,
    attribute: str | None,
) -> Any:
    """Prefer a configured entity and fall back to a canonical vacuum attribute."""
    value = _state_value(hass, entity_id)
    if _normalized_signal(value) is not None:
        return value
    if attribute and vacuum_state is not None:
        attributes = getattr(vacuum_state, "attributes", {})
        if isinstance(attributes, dict):
            return attributes.get(attribute)
    return value


def _float_or_none(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _number(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _positive_number(value: Any) -> float | None:
    parsed = _float_or_none(value)
    return parsed if parsed is not None and parsed > 0 else None


def _normalized_signal(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = unicodedata.normalize("NFKD", value).encode(
        "ascii", "ignore"
    ).decode("ascii")
    normalized = re.sub(r"[^a-z0-9]+", "_", normalized.lower()).strip("_")
    return normalized if normalized and normalized not in {"unknown", "unavailable"} else None


def _is_transient_status(value: Any) -> bool:
    return not isinstance(value, str) or not value.strip() or value.strip().lower() in {
        "unknown",
        "unavailable",
    }


def _is_cleaning(
    vacuum_state: str | None,
    status: str | None,
    cleaning_active: bool | None = None,
) -> bool:
    return (
        cleaning_active is True
        or vacuum_state in _ACTIVE_CLEANING_STATES
        or status in _ACTIVE_CLEANING_STATES
    )


def _recognized_mop_cleaning_mode(value: str | None) -> bool:
    return bool(value and re.fullmatch(
        r"(?:auto_)?(?:vacuum_and_mop|vacuum_mop|sweep_and_mop|sweep_mop|sweeping_and_mopping|wet_mopping|mop|mop_only|mopping)"
        r"(?:_together)?(?:_(?:deep_clean|deep|standard|normal|eco|turbo))?", value))


_SEQUENTIAL_GLUED = re.compile(
    r"(?:vac|vacuum|vacuuming|sweep|sweeping|mop|mopping)(?:then|after|followedby)"
    r"(?:vac|vacuum|vacuuming|sweep|sweeping|mop|mopping)")


def _is_sequential_plan(cleaning_mode: Any) -> bool:
    """A vacuum-then-mop plan: "vacuum_then_mop" (Matter), "mop_after_vacuum"
    (Ecovacs, SmartThings), "mopping_after_sweeping" (Dreame), "sweep_then_mop"
    (MIoT), "vac_followed_by_mop" and a camel-case value read as one word."""
    if not isinstance(cleaning_mode, str) or not cleaning_mode:
        return False
    parts = cleaning_mode.split("_")
    return bool(any(part in parts for part in ("then", "after", "followed"))
                or _SEQUENTIAL_GLUED.search(cleaning_mode.replace("_", "")) and len(parts) == 1)


def _is_mop_active(
    cleaning_mode: str | None,
    mop_mode: str | None,
    mop_attached: bool | None,
    water_box_attached: bool | None = None,
    *,
    mop_intensity: str | None = None,
    intensity_is_evidence: bool = False,
    require_evidence: bool = False,
    attachment_is_evidence: bool = True,
) -> bool:
    if mop_attached is False or water_box_attached is False:
        return False
    # An explicit no-water level (for example Roborock water_box_mode "off" in
    # vacuum-only runs) means no water reaches the floor for any integration.
    if mop_intensity in _MOP_INTENSITY_OFF:
        return False
    # Only integrations whose adapter declares the level to be a genuine
    # water-output control take part in this rule.  Several adapters bind
    # ``mop_intensity`` to something else entirely — Roomba maps it to
    # ``fan_speed`` — and Ecovacs' ``water_amount`` has no "off" option at all,
    # so reading either as proof of mopping would bill plain vacuuming as water.
    water_state = (
        _intensity_water_state(mop_intensity) if intensity_is_evidence else None
    )
    # A water-output level of zero means no water reaches the floor, so it
    # ends mopping regardless of any mode label.
    if water_state is False:
        return False
    for value in (cleaning_mode, mop_mode):
        if value in _MOP_DISABLED_MODES:
            return False
        if value and "vacuum_only" in value:
            return False
    # A sequential plan does not identify the current vacuum/mop phase.
    # Manufacturer labels are not Matter mode tags; only recognized labels
    # can serve as positive evidence without another explicit water signal.
    if _is_sequential_plan(cleaning_mode):
        return False
    if _recognized_mop_cleaning_mode(cleaning_mode):
        return True
    if mop_mode is not None and (not require_evidence or mop_mode in {
            "mop", "mopping", "standard", "deep", "deep_plus", "intensive",
            "intensive_plus", "normal", "daily", "wet_mopping"}):
        return mop_mode not in _MOP_DISABLED_MODES
    if attachment_is_evidence and (mop_attached is True or water_box_attached is True):
        return True
    # Several MIoT integrations (Xiaomi H50/H50 Pro via xiaomi_home) expose a
    # water-output level but no mop-mode or attachment entity.  A recognized
    # non-zero level is a selected-output proxy, not a water-flow measurement, and
    # without it these vacuums fail the evidence gate forever and never accrue
    # usage.  An unrecognized (possibly localized) token proves nothing.
    if water_state is True:
        return True
    if require_evidence:
        return False
    return True


def _binary_active(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    normalized = _normalized_signal(value)
    if normalized in {"on", "true", "yes", "active", "1", "empty", "shortage"}:
        return True
    if normalized in {"off", "false", "no", "inactive", "0", "ok", "normal"}:
        return False
    return None


def _attachment_present(value: Any) -> bool | None:
    """Interpret binary and enum attachment signals without parsing prose."""
    if isinstance(value, bool):
        return value
    normalized = _normalized_signal(value)
    if normalized in {
        "on",
        "true",
        "yes",
        "1",
        "attached",
        "installed",
        "mop_installed",
        "present",
        "ok",
    }:
        return True
    if normalized in {
        "off",
        "false",
        "no",
        "0",
        "detached",
        "missing",
        "not_installed",
        "not_present",
    }:
        return False
    return None


def _duration_seconds(hass: HomeAssistant, entity_id: str | None) -> float | None:
    """Return a duration sensor in seconds using its HA unit metadata."""
    if not entity_id:
        return None
    state = hass.states.get(entity_id)
    if state is None:
        return None
    value = _float_or_none(state.state)
    if value is None or value < 0:
        return None
    unit = _normalized_signal(state.attributes.get("unit_of_measurement"))
    if unit is None or unit in {"s", "sec", "second", "seconds"}:
        return value
    if unit in {"min", "minute", "minutes"}:
        return value * 60
    if unit in {"h", "hr", "hour", "hours"}:
        return value * 3600
    return None


def _area_square_meters(
    hass: HomeAssistant, entity_id: str | None
) -> float | None:
    """Return an area sensor normalized to square metres.

    HA integrations do not share one native unit: Valetudo publishes cm²,
    while Roborock/Ecovacs/Dreame commonly expose m² and TP-Link can follow the
    device's m²/ft² area setting.  The entity's current HA unit is authoritative
    because users may also change its display unit.
    """
    if not entity_id:
        return None
    state = hass.states.get(entity_id)
    if state is None:
        return None
    return _area_value_square_meters(
        state.state, state.attributes.get("unit_of_measurement"), hass
    )


def _resolved_area_unit(unit_value: Any, hass: HomeAssistant | None = None) -> Any:
    """Resolve the adapter's unit-system marker at the time of observation."""
    if unit_value == "ha_unit_system":
        units = getattr(getattr(hass, "config", None), "units", None)
        length_unit = str(getattr(units, "length_unit", "")).casefold()
        return "ft²" if length_unit in {"mi", "mile", "miles"} else "m²"
    return unit_value


def _area_value_square_meters(
    value: Any, unit_value: Any, hass: HomeAssistant | None = None
) -> float | None:
    """Normalize a finite, non-negative area value to square metres."""
    parsed = _float_or_none(value)
    if parsed is None or parsed < 0:
        return None
    unit_value = _resolved_area_unit(unit_value, hass)
    if unit_value is None or str(unit_value).strip() == "":
        # Existing custom sensors historically supplied m² without metadata.
        return parsed
    unit = (
        unicodedata.normalize("NFKC", str(unit_value))
        .casefold()
        .replace("²", "2")
        .replace("^2", "2")
        .replace(" ", "")
        .replace("_", "")
    )
    if unit in {"m2", "sqm", "squaremeter", "squaremeters", "squaremetre", "squaremetres"}:
        return parsed
    if unit in {"cm2", "sqcm", "squarecentimeter", "squarecentimeters", "squarecentimetre", "squarecentimetres"}:
        return parsed / 10_000
    if unit in {"ft2", "sqft", "squarefoot", "squarefeet"}:
        return parsed * 0.09290304
    # An explicit but unknown unit must not silently become m².
    return None


def _duration_value_seconds(value: Any, unit_value: Any) -> float | None:
    """Normalize a documented vacuum duration attribute to seconds."""
    parsed = _float_or_none(value)
    if parsed is None or parsed < 0:
        return None
    unit = _normalized_signal(unit_value)
    if unit is None or unit in {"s", "sec", "second", "seconds"}:
        return parsed
    if unit in {"min", "minute", "minutes"}:
        return parsed * 60
    if unit in {"h", "hr", "hour", "hours"}:
        return parsed * 3600
    return None


def _intensity_rate_key(
    hass: HomeAssistant,
    entity_id: str | None,
    raw_value: Any,
    normalized_value: str | None,
) -> str | None:
    """Normalize select tokens and ranged number entities to rate bands.

    Ecovacs can expose ``water_amount`` as a model-specific number rather than
    a fixed select.  Home Assistant publishes the number's supported min/max
    on the entity, so the value can be placed in a low/medium/high band without
    assuming that every model uses the same numeric scale.
    """
    if not entity_id:
        return normalized_value
    state = hass.states.get(entity_id)
    if state is None:
        return normalized_value
    value = _float_or_none(raw_value)
    minimum = _float_or_none(state.attributes.get("min"))
    maximum = _float_or_none(state.attributes.get("max"))
    if (
        value is None
        or minimum is None
        or maximum is None
        or maximum <= minimum
    ):
        return normalized_value
    if value < minimum or value > maximum:
        return None
    ratio = (value - minimum) / (maximum - minimum)
    if ratio <= 1 / 3:
        return "low"
    if ratio <= 2 / 3:
        return "medium"
    return "high"


def _water_anchor_states(
    hass: HomeAssistant,
    device: dict[str, Any],
    dock_error: str | None,
    state: dict[str, Any] | None = None,
    now_ts: int | None = None,
) -> dict[str, tuple[bool | None, str]]:
    """Classify only canonical machine states suitable for calibration.

    ``missing`` is never consumption, and unavailable signals remain unknown.
    Roborock's binary clean-water box conflates out-of-water and box-not-installed
    and can pulse during an internal robot refill, so a single reading is never
    an anchor; only a sustained alarm with the tank in place is (see
    ``_clean_box_empty``).  Enum ``empty`` (for example Valetudo MQTT) is safe.
    """
    result: dict[str, tuple[bool | None, str]] = {}

    # "Tank empty" pressed by the user (robots without an empty-tank signal):
    # an exact empty anchor that lasts until the next refill.
    if state is not None and state.get("user_empty_active"):
        result["user_empty"] = (True, "empty")

    shortage_entity = device.get("water_shortage_sensor")
    if shortage_entity:
        result["water_shortage"] = (
            _binary_active(_state_value(hass, shortage_entity)),
            "shortage",
        )

    clean_tank_entity = device.get("dock_clean_water_sensor")
    if clean_tank_entity:
        clean_tank = _normalized_signal(_state_value(hass, clean_tank_entity))
        if clean_tank == "empty":
            clean_state: bool | None = True
        elif clean_tank in {"ok", "full", "normal"}:
            clean_state = False
        else:
            clean_state = None
        result["dock_clean_water"] = (clean_state, "empty")
        if state is not None and now_ts is not None and str(clean_tank_entity).startswith("binary_sensor."):
            result["dock_clean_box"] = (_clean_box_empty(device, state, now_ts), "empty")

    if device.get("water_error_sensor"):
        water_error = _normalized_signal(
            _state_value(hass, device.get("water_error_sensor"))
        )
        if water_error in {
            "clean_water_tank_empty",
            "clean_water_empty",
        }:
            water_error_state: bool | None = True
        elif water_error in {"ok", "no_error", "no_error_detected", "none"}:
            water_error_state = False
        else:
            water_error_state = None
        result["water_error"] = (water_error_state, "empty")

    if device.get("dock_error_sensor"):
        dock_error_kind = "empty"
        if dock_error == "water_shortage":
            # A shortage alarm is a low-water threshold, not proof that the
            # tracked reservoir is exactly empty.  It must use the same
            # debounce and plausibility checks as a binary shortage sensor.
            dock_error_state = True
            dock_error_kind = "shortage"
        elif dock_error in {
            "water_empty",
            "clean_water_empty",
            "clean_water_tank_empty",
            "water_tank_empty",
        }:
            dock_error_state: bool | None = True
        elif dock_error in {"ok", "none", "no_error", "no_error_detected"}:
            dock_error_state = False
        else:
            dock_error_state = None
        result["dock_error"] = (dock_error_state, dock_error_kind)

    return result


def _clean_box_empty(device: dict[str, Any], state: dict[str, Any], now_ts: int) -> bool | None:
    """A sustained dock clean-water box alarm with the tank in place.

    The binary box signal means "tank out or out of water" and pulses while the
    dock draws water, so a single reading proves nothing. Held "on" past the
    settle time, with no lid opening around its start and after real use of
    the tank, it is the empty tank: the dock refuses to draw more. A tank taken
    out for refilling opens the lid (or comes back within a refill's time) and
    is never read as empty. Once anchored, only the box clearing ends it.
    """
    if device.get("tracked_reservoir") != "dock_clean":
        return None
    box = state.get("last_clean_box")
    if box is False:
        return False
    if box is not True:
        return None
    if state.get("water_empty_active") and state.get("water_anchor_source") == "dock_clean_box":
        return True
    on_since = _positive_number(state.get("clean_box_on_ts"))
    if on_since is None:
        return None
    lid = device.get("reset_door_sensor")
    if isinstance(lid, str) and lid:
        opened = _positive_number(state.get("lid_open_ts")) or 0
        if state.get("last_door") == "on" or opened >= on_since - _LID_TANK_LEAD_MS:
            return None  # The tank was taken out, not emptied.
        settle = _CLEAN_BOX_EMPTY_WITH_LID_MS
    else:
        settle = _CLEAN_BOX_EMPTY_WITHOUT_LID_MS
    if now_ts - on_since < settle:
        return None
    capacity = _device_capacity_ml(device)
    used = _positive_number(state.get("used_ml")) or 0
    if capacity is not None and state.get("initialized") and used < capacity * MIN_SHORTAGE_ANCHOR_USAGE_FRACTION:
        return None  # A barely used tank: a box out of place, not empty.
    return True


def _open_observation_gap(
    state: dict[str, Any],
    started_ts: int,
    *,
    preserve_dreame_lock: bool = False,
) -> None:
    """Remember when observation stopped and whether water could flow meanwhile."""
    state.pop("nominal_time_waiting_for_settings", None)
    if not _positive_number(state.get("gap_started_ts")):
        context = state.get("last_consumption_context") or {}
        if context.get("integration_id") == "dreame_vacuum":
            observed = context.get("observed_settings") or {}
            known_vals = {
                k: item.get("value")
                for k, item in observed.items()
                if isinstance(item, dict) and item.get("value") is not None
            }
            if known_vals:
                state["dreame_gap_observed_values"] = known_vals
            else:
                state.pop("dreame_gap_observed_values", None)
            if all(isinstance(item, dict) and item.get("value") is not None for item in observed.values()):
                state["dreame_gap_observed_digest"] = _digest(observed)
            else:
                state.pop("dreame_gap_observed_digest", None)
    locked_cache = state.get("dreame_locked_settings")
    if isinstance(locked_cache, dict) and locked_cache.get("pending"):
        state["dreame_lock_failed_reset"] = state.get("last_reset_ts") or 0
    if not preserve_dreame_lock:
        state.pop("dreame_locked_settings", None)
    state.pop("dreame_pending_nominal_sample", None)
    if isinstance(state.get("split_session_observation"), dict):
        state["split_session_observation"]["valid"] = False
    if isinstance(state.get("physical_learning"), dict) and state["physical_learning"].get("cycle"):
        state["physical_learning"] = {**state["physical_learning"], "cycle": None,
                                      "blocked_session_id": state.get("session_start_ts"),
                                      "reason": "physical_observation_gap"}
    if state.get("nominal_time_learning") or state.get("nominal_time_start_pending"):
        state["nominal_time_start_pending"] = False
        state["nominal_time_learning"] = nominal_time_learning.invalidate(
            state.get("nominal_time_learning") or {}, "time_observation_unavailable")
    # The sequence latch can outlive a completed session while it deduplicates
    # dock transitions. A settled observation ends exposure, not deduplication.
    # An open session, explicit dock wash or unverified completion still matters.
    last_status = state.get("last_status")
    last_dock_status = state.get("last_dock_status")
    settled = (last_status in _SESSION_END_STATES
               and last_dock_status not in DOCK_WASH_STATES)
    exposure = bool(state.get("session_start_ts") or state.get("verified_wash_active")
                    or last_status in MOP_WASH_STATES
                    or last_dock_status in DOCK_WASH_STATES
                    or (state.get("wash_sequence_active") and not settled))
    if not _positive_number(state.get("gap_started_ts")):
        state["gap_started_ts"] = started_ts
    state["gap_exposure_possible"] = bool(state.get("gap_exposure_possible")) or exposure


def _observe_user_refill_signals(
    hass: HomeAssistant, device: dict[str, Any], state: dict[str, Any], now_ts: int | None = None,
) -> tuple[str | None, frozenset[str]]:
    """Return the refill source and its physical evidence seen this pass.

    ``input_button``/``button`` states are the last press time: a press is a
    newer time than the last one seen on the same entity. A lid sensor counts
    when it closes (``on`` → ``off``). Binding another entity, an unavailable
    reading, or a restored older press time never counts as a refill.

    Docks that report their tank boxes (Roborock ``dock_clean_water_box`` /
    ``dock_dirty_water_box``) tell which tank the user handled. The lid decision
    then waits briefly for the dock's next poll: the clean tank taken out with
    the lid open is a refill that proves a full tank; a lid opened only to empty
    the dirty tank is not a refill. Without a lid sensor, the clean tank taken
    out and put back while the robot is idle is a refill on its own.
    """
    source = None
    button = device.get("refill_button_entity")
    if isinstance(button, str) and button:
        raw = _state_value(hass, button)
        remembered = state.get("last_refill_button_state")
        # "unknown" after a restart (before the button restores its time) is no
        # reading: it must not replace a remembered press, or that press counts
        # again. A button never pressed is "unknown" too; its first press counts.
        if raw == "unknown" and state.get("last_refill_button_entity") == button and remembered not in (None, "unknown"):
            raw = None
        if raw is not None and raw != "unavailable":
            previous = state.get("last_refill_button_state")
            same_entity = state.get("last_refill_button_entity") == button
            if same_entity and previous is not None and raw != previous and raw != "unknown":
                newer = _press_is_newer(raw, previous)
                if newer is not False:
                    source = "button"
                if newer is False:
                    raw = previous  # keep the newest press seen
            state["last_refill_button_state"] = raw
            state["last_refill_button_entity"] = button
    if now_ts is None:
        now_ts = int(datetime.now(timezone.utc).timestamp() * 1000)
    evidence: frozenset[str] = frozenset()
    # Dock box signals and the associated dock lid describe the dock reservoir,
    # even when this device is configured to track the onboard robot tank.
    dock_boxes_bound = bool(device.get("dock_clean_water_sensor") or device.get("dock_dirty_water_sensor"))
    dock_scope = device.get("tracked_reservoir") == "dock_clean"
    boxes = _observe_dock_tank_boxes(hass, device, state, now_ts) if dock_scope else {}
    lid = device.get("reset_door_sensor") if dock_scope or not dock_boxes_bound else None
    if not dock_scope:
        state.pop("pending_lid_close_ts", None)
        state.pop("pending_lid_open_ts", None)
    lid_closed = False
    if isinstance(lid, str) and lid:
        current = _normalized_signal(_state_value(hass, lid))
        if current in {"on", "off"}:
            same_lid = state.get("last_door_entity") in {None, lid}
            if same_lid and state.get("last_door") != "on" and current == "on":
                state["lid_open_ts"] = now_ts
            if same_lid and state.get("last_door") == "on" and current == "off":
                lid_closed = True
            state["last_door"] = current
            state["last_door_entity"] = lid
    if lid_closed:
        if boxes:
            # Decide after the dock reports which tank was handled.
            opened = _positive_number(state.get("lid_open_ts"))
            # An open time from before a sensor outage is not this opening.
            state["pending_lid_open_ts"] = (int(opened) if opened and now_ts - _LID_TANK_OUT_MAX_MS <= opened <= now_ts
                                            else now_ts)
            state["pending_lid_close_ts"] = now_ts
        else:
            source = source or "lid"
    pending_close = _positive_number(state.get("pending_lid_close_ts"))
    if pending_close is not None:
        window_start = int(_positive_number(state.get("pending_lid_open_ts")) or pending_close) - _LID_TANK_LEAD_MS
        # The clean tank was handled when its box went out during the opening,
        # or came back (an empty alarm clearing) around it.
        clean_seen = ((_positive_number(state.get("clean_box_on_ts")) or 0) >= window_start
                      or (_positive_number(state.get("clean_box_off_ts")) or 0) >= window_start)
        dirty_seen = ((_positive_number(state.get("dirty_box_on_ts")) or 0) >= window_start
                      or (_positive_number(state.get("dirty_box_off_ts")) or 0) >= window_start)
        clean_now = boxes.get("clean")
        waited = now_ts - pending_close
        decided = False
        if clean_seen and clean_now is False:
            source, evidence, decided = source or "lid", frozenset({_EVIDENCE_CLEAN_TANK_REMOVED}), True
        elif clean_now is True and waited < _LID_TANK_OUT_MAX_MS:
            pass  # The clean tank is still out (or empty): wait for it to return.
        elif waited >= _LID_TANK_SETTLE_MS:
            if dirty_seen and not clean_seen:
                state["_pass_dirty_tank_serviced"] = True
                # A clean tank out for less than one dock poll is invisible:
                # this cycle can no longer prove the absence of a top-up.
                state["cycle_unobserved_refill_possible"] = True
            else:
                source = source or "lid"
            decided = True
        if decided:
            state.pop("pending_lid_close_ts", None)
            state.pop("pending_lid_open_ts", None)
            state["clean_box_cycled_ts"] = 0
    elif (_observe_robot_tank_reinserted(hass, device, state, now_ts) and not state.get("session_start_ts")
          and state.get("last_status") not in MOP_WASH_STATES
          and state.get("last_dock_status") not in DOCK_WASH_STATES):
        # Robots without a dock are refilled by taking their own tank out.
        source = source or "tank_reinserted"
    elif boxes.get("clean_cycled"):
        busy = (state.get("session_start_ts") or state.get("last_status") in MOP_WASH_STATES
                or state.get("last_dock_status") in DOCK_WASH_STATES)
        if not busy and not (isinstance(lid, str) and lid and state.get("last_door") == "on"):
            # Without a lid observation, the tank taken out and put back while
            # the robot is idle is the refill itself.
            source = source or "tank_reinserted"
        # A pulse while the robot runs or washes is the dock drawing water, not
        # a refill; it must not be replayed once the robot is idle again.
        state["clean_box_cycled_ts"] = 0
    return source, evidence


def _observe_robot_tank_reinserted(
    hass: HomeAssistant, device: dict[str, Any], state: dict[str, Any], now_ts: int
) -> bool:
    """Return True when the tracked robot tank went back in after a short absence.

    Only for a tracked ``robot_clean`` reservoir: on a dock robot the small
    onboard tank is refilled by the dock and its attachment means nothing here.
    """
    if device.get("tracked_reservoir") != "robot_clean":
        return False
    attached: bool | None = None
    detached_entity = device.get("water_box_detached_sensor")
    if isinstance(detached_entity, str) and detached_entity:
        detached = _binary_active(_state_value(hass, detached_entity))
        attached = None if detached is None else not detached
    if attached is None:
        attached_entity = device.get("water_box_attached_sensor")
        if isinstance(attached_entity, str) and attached_entity:
            attached = _attachment_present(_state_value(hass, attached_entity))
    if attached is None:
        return False
    previous = state.get("last_robot_tank_attached")
    state["last_robot_tank_attached"] = attached
    if previous is True and attached is False:
        state["robot_tank_removed_ts"] = now_ts
        return False
    removed = _positive_number(state.get("robot_tank_removed_ts"))
    if previous is False and attached is True and removed is not None:
        state["robot_tank_removed_ts"] = 0
        return now_ts - removed <= _LID_TANK_OUT_MAX_MS
    return False


def _observe_dock_tank_boxes(
    hass: HomeAssistant, device: dict[str, Any], state: dict[str, Any], now_ts: int
) -> dict[str, bool | None]:
    """Track the dock's clean/dirty tank-box binary signals (``on`` = tank out or alarm).

    Returns the current clean/dirty readings and whether the clean tank just
    went back in after a short absence that was not an empty-water alarm.
    """
    result: dict[str, Any] = {}
    for key, setting in (("clean", "dock_clean_water_sensor"), ("dirty", "dock_dirty_water_sensor")):
        entity = device.get(setting)
        if not isinstance(entity, str) or not entity.startswith("binary_sensor."):
            continue
        current = _binary_active(_state_value(hass, entity))
        if current is None:
            continue
        result[key] = current
        entity_key = f"last_{key}_box_entity"
        changed_binding = state.get(entity_key) not in (None, entity)
        state[entity_key] = entity
        if changed_binding:
            for suffix in ("on_ts", "off_ts", "cycled_ts"):
                state.pop(f"{key}_box_{suffix}", None)
            state.pop("pending_lid_close_ts", None)
            state.pop("pending_lid_open_ts", None)
        previous = current if changed_binding else state.get(f"last_{key}_box")
        if current and previous is not True:
            state[f"{key}_box_on_ts"] = now_ts
        if key == "dirty" and previous is True and current is False:
            state["dirty_box_off_ts"] = now_ts
        if key == "clean" and previous is True and current is False:
            state["clean_box_off_ts"] = now_ts
            on_since = _positive_number(state.get("clean_box_on_ts")) or now_ts
            # A long "on" is an empty-water alarm (handled by the dock-cleared
            # path), not a tank taken out and refilled at the tap.
            if now_ts - on_since <= _LID_TANK_OUT_MAX_MS:
                state["clean_box_cycled_ts"] = now_ts
        state[f"last_{key}_box"] = current
    if result.get("clean") is False and _positive_number(state.get("clean_box_cycled_ts")):
        result["clean_cycled"] = True
    return result


def _press_is_newer(raw: str, previous: str) -> bool | None:
    """Compare two press timestamps; None when either is not a timestamp."""
    try:
        current_time = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        previous_time = datetime.fromisoformat(str(previous).replace("Z", "+00:00"))
    except ValueError:
        return None
    if (current_time.tzinfo is None) != (previous_time.tzinfo is None):
        return None
    return current_time > previous_time


def _device_capacity_ml(device: dict[str, Any]) -> float | None:
    if _plumbed_supply(device):
        return None
    for key in ("tracked_capacity_ml", "water_total_ml", "tank_ml"):
        if (value := _positive_number(device.get(key))) is not None:
            return value
    return None


def _plumbed_supply(device: dict[str, Any]) -> bool:
    return device.get("dock_variant") == "plumbed" and device.get("tracked_reservoir") in (None, "dock_clean")


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _mapping_number(value: Any, key: str | None) -> float | None:
    """Read a rate only from an explicit mapping and its declared fallback."""
    if not isinstance(value, dict):
        return None
    if key is not None:
        for candidate in _rate_key_candidates(key):
            direct = _positive_number(value.get(candidate))
            if direct is not None:
                return direct
        if key in {"moderate_low", "medium_low"}:
            low = _positive_number(value.get("low"))
            medium = _positive_number(value.get("medium"))
            if low is not None and medium is not None:
                return (low + medium) / 2
        if key in {"moderate_high", "medium_high"}:
            medium = _positive_number(value.get("medium"))
            high = _positive_number(value.get("high"))
            if medium is not None and high is not None:
                return (medium + high) / 2
    return _positive_number(value.get("default"))


def _rate_key_candidates(key: str) -> tuple[str, ...]:
    """Translate documented integration option tokens to model rate bands."""
    candidates = [key]
    groups = {
        # Dreame mop_pad_humidity: slightly_dry < moist < wet (dreame_vacuum
        # DreameVacuumMopPadHumidity 1/2/3).
        "low": {"low", "light", "mild", "slight", "slightly_dry", "min", "fast", "level_1", "standard_1"},
        "medium": {
            "medium",
            "moderate",
            "balanced",
            "standard",
            "normal",
            "moist",
            "level_2",
            "standard_2",
        },
        "high": {
            "high",
            "intense",
            "extreme",
            "deep",
            "max",
            "maximum",
            "wet",
            "level_3",
            "standard_3",
        },
    }
    # Braava/Roomba exposes compound tokens such as ``Standard-2`` or
    # ``Deep-3``.  The suffix is the spray amount, while the prefix describes
    # the cleaning pattern.  Water accounting must therefore select its band
    # from the suffix regardless of the pattern name.
    spray_suffix = re.search(r"(?:^|_)([123])$", key)
    if spray_suffix:
        candidates.append({"1": "low", "2": "medium", "3": "high"}[spray_suffix.group(1)])
    for canonical, aliases in groups.items():
        if key in aliases:
            candidates.extend((canonical, *sorted(aliases)))
            break
    return tuple(dict.fromkeys(candidates))


def _record_accounting(
    state: dict[str, Any],
    source: str,
    rate: float | None,
    evidence: Any,
    reason: str | None,
) -> bool:
    """Persist the last accounting decision for diagnostics and sensor attrs."""
    payload = {
        "last_accounting_source": source,
        "last_accounting_rate_ml": rate,
        "last_accounting_evidence": evidence,
        "last_accounting_reason": reason,
    }
    missing = {"missing_area_rate", "missing_time_rate", "missing_wash_rate", "missing_intensity_factor"}
    previous = state.get("missing_usage_rate_reason")
    if reason in missing:
        payload["missing_usage_rate_reason"] = reason
    elif rate is not None and rate > 0 and reason is None:
        # Idle/docked decisions must not erase why a rate is still needed.
        # A successful dose on the affected route proves that it is supplied.
        if source == "whole_cycle" or (source == "wash" and previous == "missing_wash_rate") or (
                source in {"area", "active_time"} and previous in missing - {"missing_wash_rate"}):
            payload["missing_usage_rate_reason"] = None
    reasons = state.get(_PASS_REASONS_KEY)
    if isinstance(reasons, list) and reason:
        if not reasons:
            state[_PASS_FIRST_SOURCE_KEY] = source
        reasons.append(reason)
    changed = False
    for key, value in payload.items():
        if state.get(key) != value:
            state[key] = value
            changed = True
    return changed
