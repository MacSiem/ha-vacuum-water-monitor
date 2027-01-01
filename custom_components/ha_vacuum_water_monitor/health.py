"""One health report per robot, shared by the card and Home Assistant Repairs.

The report answers the user's questions in order: which robot is this, how big
is its tank and where that number comes from, how accurate the estimate is, how
a refill is recognised, and what (if anything) needs the user. It is computed on
the server from the same inputs the engine uses, so the card, the Repairs
dashboard and the diagnostics download never disagree.

Pure module: no Home Assistant imports.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
import time
from typing import Any

try:
    from .forecast import estimate_track_record, supply_forecast
except ImportError:  # direct-file loading in the pure tests
    _spec = importlib.util.spec_from_file_location("vwm_standalone_forecast", Path(__file__).with_name("forecast.py"))
    assert _spec and _spec.loader
    _forecast = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_forecast)
    estimate_track_record, supply_forecast = _forecast.estimate_track_record, _forecast.supply_forecast

# Checks the user can fix in one step (card button or Repairs flow).
FIX_CONFIRM_FULL = "confirm_full"
FIX_SET_CAPACITY = "set_capacity"
FIX_RESOLVE_DUPLICATE = "resolve_duplicate"
FIX_MAP_SIGNAL = "map_signal"  # card only: needs an entity picker

# Checks raised as Home Assistant Repairs issues (the rest are card-only hints).
REPAIR_CHECKS = frozenset({"awaiting_refill", "accounting_paused", "refill_unconfirmed", "unknown_capacity",
                           "possible_duplicate", "mop_signal_unbound", "refill_entity_missing"})

def _active_interruption(tank_state: dict[str, Any]) -> dict[str, Any]:
    """The recorded accounting interruption, unless a later full refill resolved it."""
    interruption = tank_state.get("last_accounting_interruption")
    if not isinstance(interruption, dict) or (interruption.get("resolved_ts") or 0) > 0:
        return {}
    return interruption


def _refill_unconfirmed_only(tank_state: dict[str, Any]) -> bool:
    """Unknown only because a dock/lid refill was not confirmed as full."""
    unconfirmed = (tank_state.get("refill_full_unconfirmed") is True
        or (tank_state.get("last_reset_source") in {"lid", "dock_cleared", "tank_reinserted"}
            and tank_state.get("cycle_full_confirmed") is not True))
    return (unconfirmed and not is_assumed_full_after_empty(tank_state)
            and not tank_state.get("water_empty_active")
            and not tank_state.get("accounting_incomplete") and not _active_interruption(tank_state))


_SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}

try:
    from .estimation import is_assumed_full_after_empty
    from .refill import anchor_scope_matches
except ImportError:  # direct-file loading in the pure tests
    _est_spec = importlib.util.spec_from_file_location("vwm_standalone_estimation", Path(__file__).with_name("estimation.py"))
    assert _est_spec and _est_spec.loader
    _est_module = importlib.util.module_from_spec(_est_spec)
    _est_spec.loader.exec_module(_est_module)
    is_assumed_full_after_empty = _est_module.is_assumed_full_after_empty
    _refill_spec = importlib.util.spec_from_file_location("vwm_standalone_refill", Path(__file__).with_name("refill.py"))
    assert _refill_spec and _refill_spec.loader
    _refill_module = importlib.util.module_from_spec(_refill_spec)
    _refill_spec.loader.exec_module(_refill_module)
    anchor_scope_matches = _refill_module.anchor_scope_matches

_EMPTY_ANCHOR_KEYS = ("dock_error_sensor", "dock_clean_water_sensor", "water_error_sensor",
                      "water_shortage_sensor", "water_volume_sensor")
# Entities that exist only on mopping robots. Attribute names an adapter maps
# (for example Roomba's water-box attributes) are evidence only when the robot's
# state actually carries them; the caller checks that (``mop_attribute_present``).
_MOP_KEYS = ("mop_attached_sensor", "mop_mode_entity", "cleaning_mode_entity", "water_box_attached_sensor",
             "water_box_detached_sensor", "mop_intensity_entity", "mop_drying_sensor", "dock_clean_water_sensor")
MOP_ATTRIBUTE_KEYS = ("water_box_attached_attribute", "mop_intensity_attribute")


def refill_method(effective: dict[str, Any]) -> str:
    """How a refill is recognised: ``measured``, ``dock_auto``, ``button``, ``lid`` or ``manual``."""
    if effective.get("water_volume_sensor"):
        return "measured"
    if effective.get("refill_on_dock_clear") is not False and supports_auto_refill(effective):
        return "dock_auto"
    if effective.get("refill_button_entity"):
        return "button"
    if effective.get("reset_door_sensor"):
        return "lid"
    return "manual"


def has_empty_signal(effective: dict[str, Any]) -> bool:
    """The robot or dock reports an empty tank itself (no Tank empty button needed)."""
    if (effective.get("water_volume_sensor") and effective.get("tracked_reservoir")
            and effective.get("water_volume_reservoir") == effective["tracked_reservoir"]):
        return True
    return any(effective.get(role) and anchor_scope_matches(effective, source)
               for role, source in (("dock_error_sensor", "dock_error"),
                                    ("dock_clean_water_sensor", "dock_clean_water"),
                                    ("water_error_sensor", "water_error"),
                                    ("water_shortage_sensor", "water_shortage")))


def supports_auto_refill(effective: dict[str, Any]) -> bool:
    """The dock can report that its clean tank was refilled."""
    return bool(effective.get("refill_on_clear")) and any(
        effective.get(role) and anchor_scope_matches(effective, source)
        for role, source in (("dock_error_sensor", "dock_error"),
                             ("dock_clean_water_sensor", "dock_clean_water"),
                             ("water_error_sensor", "water_error")))


def tracks_water(device: dict[str, Any], effective: dict[str, Any], estimate: dict[str, Any],
                 mop_attribute_present: bool = False) -> bool:
    """The robot mops (or the user said it has a tank), so water tracking applies."""
    if mop_attribute_present or device.get("capacity_option_ml"):
        return True
    if estimate.get("total_ml") or estimate.get("estimate_basis") or effective.get("tracked_reservoir"):
        return True
    if estimate.get("capability") not in (None, "", "unknown"):
        return True
    return any(effective.get(key) or device.get(key) for key in _MOP_KEYS + _EMPTY_ANCHOR_KEYS)


# 5.17.0: the robot and dock settings that change water use, by what the
# integration exposes. "read" settings enter the estimate (the water level as a
# known factor, the others as their own calibration combination with fallback
# to the robot's scale); "unavailable" ones are not reported and not guessed.
CONSUMPTION_SETTING_ROLES = (
    ("water_level", ("mop_intensity_entity", "context_wetness_level_entity")),
    ("cleaning_mode", ("cleaning_mode_entity",)),
    ("mop_route", ("mop_mode_entity", "route_entity", "context_cleaning_route_entity",
                   "context_custom_mopping_route_entity", "context_mopping_type_entity")),
    ("passes", ("passes_entity", "context_clean_passes_entity", "context_cleaning_cycles_entity")),
    ("wash_frequency", ("wash_frequency_entity", "wash_area_threshold_entity", "wash_time_threshold_entity",
                        "context_mop_wash_interval_entity")),
    ("wash_mode", ("wash_mode_entity", "wash_temperature_entity", "context_hot_washing_entity")),
    ("carpet", ("carpet_policy_entity", "context_carpet_avoidance_entity")),
    ("mop_drying", ("mop_drying_sensor",)),
    ("tank_empty_signal", ("dock_clean_water_sensor", "water_shortage_sensor", "tank_level_sensor",
                           "dock_tank_level_sensor")),
)


def consumption_settings(effective: dict[str, Any]) -> dict[str, list[str]]:
    """Which water-relevant settings this robot's integration reports."""
    read = [name for name, roles in CONSUMPTION_SETTING_ROLES if any(effective.get(role) for role in roles)]
    return {"read": read, "unavailable": [name for name, _ in CONSUMPTION_SETTING_ROLES if name not in read]}


def robot_health(
    device: dict[str, Any],
    effective: dict[str, Any],
    tank_state: dict[str, Any],
    estimate: dict[str, Any],
    *,
    capacity_source: str | None = None,
    model_capacity_ml: float | None = None,
    duplicate_of: str | None = None,
    duplicate_of_name: str | None = None,
    mop_attribute_present: bool = False,
    now_ts: int | None = None,
    missing_refill_entities: tuple[tuple[str, str], ...] | list[tuple[str, str]] = (),
    duplicate_of_adapter: str | None = None,
) -> dict[str, Any]:
    """Build one robot's report; ``checks`` is ordered most important first."""
    device = device if isinstance(device, dict) else {}
    effective = effective if isinstance(effective, dict) else {}
    tank_state = tank_state if isinstance(tank_state, dict) else {}
    estimate = estimate if isinstance(estimate, dict) else {}
    tracked = tracks_water(device, effective, estimate, mop_attribute_present)
    method = refill_method(effective)
    samples = int(estimate.get("calibration_samples") or 0)
    plumbed_supply = effective.get("dock_variant") == "plumbed" and effective.get("tracked_reservoir") in (None, "dock_clean")
    if plumbed_supply:
        method = "none"
    can_calibrate = not plumbed_supply and has_empty_signal(effective)
    checks: list[dict[str, Any]] = []

    def add(check_id: str, severity: str, fix: str | None = None, **params: Any) -> None:
        checks.append({"id": check_id, "severity": severity, "fix": fix,
                       "repair": check_id in REPAIR_CHECKS, "params": params})

    # A lid sensor or refill button chosen in Settings that no longer exists
    # (removed, or renamed before 5.16): refills would silently go unseen.
    for kind, entity in missing_refill_entities:
        add("refill_entity_missing", "warning", None, kind=kind, entity=entity)

    if duplicate_of:
        extra = {"variant": "tapo"} if duplicate_of_adapter == "tapo_rv30" else {}
        add("possible_duplicate", "warning", FIX_RESOLVE_DUPLICATE, target=duplicate_of,
            target_name=duplicate_of_name or duplicate_of, **extra)
    reason = estimate.get("state_reason")
    rate_reason = tank_state.get("missing_usage_rate_reason") or tank_state.get("last_accounting_reason")
    missing_rate = reason == "accounting_incomplete" and rate_reason in {
        "missing_area_rate", "missing_time_rate", "missing_wash_rate", "missing_intensity_factor"
    }
    if duplicate_of:
        # Until the user decides, a suspected copy raises only that question.
        pass
    elif tracked:
        if estimate.get("total_ml") is None and estimate.get("source") != "physical_event_stream" and not plumbed_supply:
            if estimate.get("remaining_percent") is not None:
                add("unknown_capacity_relative", "info", FIX_SET_CAPACITY)
            else:
                add("unknown_capacity", "error", FIX_SET_CAPACITY)
        if reason == "mop_signal_unbound":
            add("mop_signal_unbound", "warning", FIX_MAP_SIGNAL)
        if not estimate.get("initialized") and estimate.get("source") == "uninitialized":
            add("awaiting_refill", "warning", FIX_CONFIRM_FULL, auto_refill=method == "dock_auto")
        elif missing_rate:
            # A refill cannot supply a missing coefficient. Keep the balance
            # unknown and explain calibration instead of repeating a Repair.
            add("missing_usage_rate", "warning", None, reason=rate_reason)
        elif reason == "accounting_incomplete" and _refill_unconfirmed_only(tank_state):
            # A dock refill nobody confirmed as full: ask exactly that.
            add("refill_unconfirmed", "warning", FIX_CONFIRM_FULL, auto_refill=method == "dock_auto")
        elif reason == "accounting_incomplete":
            interruption = _active_interruption(tank_state)
            reasons = interruption.get("reasons") if isinstance(interruption, dict) else None
            detail = ", ".join(str(r) for r in reasons) if isinstance(reasons, list) and reasons else "reason_unavailable"
            add("accounting_paused", "warning", FIX_CONFIRM_FULL, auto_refill=method == "dock_auto", reason=detail,
                source=interruption.get("source") if isinstance(interruption, dict) else None,
                occurred_at=interruption.get("ts") if isinstance(interruption, dict) else None)
        elif reason in {"vacuum_unavailable", "status_unavailable", "area_unavailable", "duration_unavailable",
                        "real_sensor_unavailable"}:
            add("signal_unavailable", "info", None, reason=reason)
        # Exposure telemetry starts tracking by itself; split fitting needs
        # independent water quantities and a completion counter, not buttons
        # or a station phase. These are informational, not setup blockers.
        if (effective.get("tracked_reservoir") == "dock_clean" and not plumbed_supply
                and (effective.get("area_sensor") or effective.get("area_attribute"))):
            if not effective.get("wash_completed_sensor"):
                add("split_wash_completion_missing", "info", None)
            if (not effective.get("split_measurements") and not tank_state.get("split_sensor_measurements")
                    and not (effective.get("water_volume_sensor") and
                             effective.get("water_volume_reservoir") == "dock_clean")):
                add("split_water_measurement_missing", "info", None)
        if method == "manual" and not plumbed_supply:
            add("manual_refill", "info", None)
        if not can_calibrate and not missing_rate and not plumbed_supply:
            add("no_empty_signal", "info", None)
    else:
        add("not_tracked", "info", FIX_SET_CAPACITY)

    checks.sort(key=lambda check: _SEVERITY_ORDER.get(check["severity"], 3))
    blocking = [check for check in checks if check["severity"] in {"error", "warning"}]
    return {
        "vacuum_entity": device.get("vacuum_entity"),
        "name": device.get("name") or device.get("vacuum_entity"),
        "manufacturer": device.get("manufacturer"),
        "model": device.get("model") or device.get("model_id"),
        "profile_key": estimate.get("profile_key"),
        "integration": effective.get("integration_adapter") or device.get("integration_adapter"),
        "tracks_water": tracked,
        "capacity_ml": estimate.get("total_ml"),
        "capacity_source": capacity_source,
        "model_capacity_ml": model_capacity_ml,
        "estimate_basis": estimate.get("estimate_basis"),
        "uncertainty_percent": estimate.get("uncertainty_percent"),
        "uncertainty_source": estimate.get("uncertainty_source"),
        "uncertainty_refills": estimate.get("uncertainty_refills"),
        "uncertainty_last_ts": estimate.get("uncertainty_last_ts"),
        "uncertainty_mode": estimate.get("uncertainty_mode"),
        "consumption_settings": consumption_settings(effective),
        "estimate_method": estimate.get("estimate_method"),
        "calibration_samples": samples,
        "calibration_factor": estimate.get("calibration_factor"),
        "can_calibrate": can_calibrate,
        # The same rule as the robot's "The tank is empty now" button entity.
        "manual_empty_button": not has_empty_signal(effective) and not plumbed_supply,
        "refill_method": method,
        "auto_refill_supported": not plumbed_supply and supports_auto_refill(effective),
        "auto_refill": method == "dock_auto",
        "initialized": bool(estimate.get("initialized")),
        "refill_assumed_full": bool(estimate.get("refill_assumed_full")),
        "tank_empty": bool(tank_state.get("water_empty_active")) and not plumbed_supply,
        "clean_tank_advisory": tank_state.get("clean_tank_advisory"),
        "remaining_percent": estimate.get("remaining_percent"),
        "supply": supply_forecast(tank_state, estimate.get("remaining_ml"),
                                  now_ts if now_ts is not None else int(time.time() * 1000)),
        **estimate_track_record(tank_state),
        "status": "action_needed" if blocking else "ok",
        "checks": checks,
    }
