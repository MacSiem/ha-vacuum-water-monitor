"""The dock's dirty-water tank: the robot's own report, else a labelled estimate (5.18.0).

A robot that reports its dirty tank is shown as it reports it, without any
estimate. For the others the clean water counted since the user last emptied
the dirty tank is compared with the tank's size. Some of that water dries on
the floor, so the tank is never fuller than the estimate says.

Only ``tank_states[vacuum]["dirty_tank"]`` is stored, and only after the user
first pressed Emptied: ``{"emptied_ts", "used_ml", "source", "incomplete"}``.
The clean-water balance and its calibration never read it.
"""

from __future__ import annotations

import math
from typing import Any

STATE_KEY = "dirty_tank"
ACTION_SEQ_KEY = "dirty_action_seq"
STATUSES = ("ok", "nearly_full", "full", "full_or_missing", "missing")
FAULT_STATUSES = frozenset({"full", "full_or_missing", "missing"})

# Entities that report the dirty tank itself, most specific first.
STATUS_ROLES = ("dirty_water_tank_status_sensor", "dock_dirty_water_sensor")
# Error entities that name the dirty tank among many other errors.
ERROR_ROLES = ("dock_error_sensor", "water_error_sensor")

_LEVELS = {
    "off": "ok", "ok": "ok", "normal": "ok", "installed": "ok", "empty": "ok",
    "on": "full_or_missing", "not_installed_or_full": "full_or_missing", "full_or_missing": "full_or_missing",
    "full": "full", "missing": "missing", "not_installed": "missing",
}
_ERRORS = {
    # Roborock dock_error, Matter operational_error, Dreame error
    "waste_water_tank_full": "full", "dirty_water_tank_full": "full", "dirty_tank_full": "full",
    "dirty_water_tank_missing": "missing", "dirty_tank_not_installed": "missing",
    "dirty_tank_latch_open": "missing", "dirty_water_tank": "full_or_missing",
}
# Ecovacs reports a number; the meaning is from deebot-client's error table.
_ECOVACS_ERRORS = {"302": "full", "305": "full", "318": "full", "304": "missing", "323": "full_or_missing"}
_UNREADABLE = {None, "", "unknown", "unavailable", "none"}


def _normalized(raw: Any) -> str | None:
    return None if raw is None else str(raw).strip().lower().replace(" ", "_").replace("-", "_")


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _entity(device: dict[str, Any], role: str) -> str | None:
    value = device.get(role)
    return value if isinstance(value, str) and "." in value else None


def _state(hass: Any, entity_id: str) -> Any:
    return hass.states.get(entity_id)


def _plumbed(device: dict[str, Any]) -> bool:
    return device.get("dock_variant") == "plumbed" and device.get("tracked_reservoir") in (None, "dock_clean")


def _external_counter(device: dict[str, Any]) -> bool:
    return any(device.get(key) for key in ("water_used_input", "water_used_sensor", "water_sensor"))


def signal_entities(device: dict[str, Any]) -> set[str]:
    """Entities whose change can change the dirty tank's status at once."""
    return {entity for role in (*STATUS_ROLES, *ERROR_ROLES) if (entity := _entity(device, role))}


def model_capacity_ml(device: dict[str, Any]) -> float | None:
    """The dirty tank's size from the model database (every value there has a source)."""
    from .profiles import resolve_profile

    value = _number((resolve_profile(device).get("reservoirs_ml") or {}).get("dock_dirty"))
    return value if value and value > 0 else None


def capacity(device: dict[str, Any], settings: dict[str, Any] | None) -> tuple[float | None, str | None]:
    """The dirty tank's size and its source: ``user_option`` or ``model``; never a guess."""
    from .device_options import dirty_capacity_override

    chosen = dirty_capacity_override(settings, device.get("vacuum_entity"))
    if chosen is not None:
        return chosen, "user_option"
    model = model_capacity_ml(device)
    # A tank in the robot itself is tracked: this robot may be used without the dock.
    if model is None or device.get("tracked_reservoir") == "robot_clean":
        return None, None
    return model, "model"


def errors_readable(hass: Any, device: dict[str, Any]) -> bool:
    """False while an error entity is unavailable: a reported fault may still be there."""
    return all(_normalized(getattr(_state(hass, entity), "state", None)) not in {None, "", "unavailable", "unknown"}
               for role in ERROR_ROLES if (entity := _entity(device, role)))


def _robot_report(hass: Any, device: dict[str, Any], has_tank: bool) -> tuple[str | None, str, bool] | None:
    """(status, entity, continuous) as the robot reports it, or None when it does not.

    ``continuous`` means the robot also reports that the tank is fine, so no
    estimate and no Emptied button are needed.
    """
    for role in STATUS_ROLES:
        entity = _entity(device, role)
        if entity is None:
            continue
        raw = _normalized(getattr(_state(hass, entity), "state", None))
        if raw in _UNREADABLE:
            return None, entity, True
        if raw in _LEVELS:
            return _LEVELS[raw], entity, True
    adapter = device.get("integration_adapter")
    for role in ERROR_ROLES:
        entity = _entity(device, role)
        if entity is None:
            continue
        raw = _normalized(getattr(_state(hass, entity), "state", None))
        status = _ERRORS.get(raw) or (_ECOVACS_ERRORS.get(raw.split(".")[0]) if adapter == "ecovacs" and raw else None)
        # The Roborock dock error names a full dirty tank on every dock that has one.
        continuous = adapter == "roborock" and role == "dock_error_sensor" and has_tank
        if status:
            return status, entity, continuous
        if continuous:
            return (None if raw in _UNREADABLE else "ok"), entity, True
    return None


def report(hass: Any, device: dict[str, Any], tank_state: dict[str, Any] | None,
           settings: dict[str, Any] | None) -> dict[str, Any] | None:
    """The dirty tank as shown everywhere, or None when this robot has nothing to show."""
    if _plumbed(device):
        return None
    size, size_source = capacity(device, settings)
    result: dict[str, Any] = {
        "source": "robot", "status": None, "percent": None, "used_ml": None,
        "capacity_ml": size, "capacity_source": size_source, "emptied_ts": None,
        "incomplete": False, "reason": None, "can_mark_emptied": False, "since_ts": None,
    }
    reported = _robot_report(hass, device, size is not None or device.get("tracked_reservoir") == "dock_clean")
    if reported is not None:
        status, entity, continuous = reported
        changed = getattr(_state(hass, entity), "last_changed", None)
        result.update(status=status, reason=None if status else "signal_unavailable",
                      since_ts=int(changed.timestamp() * 1000) if changed is not None else None)
        if continuous:
            return result
    if size is None or _external_counter(device):
        return result if reported is not None else None
    counted = (tank_state or {}).get(STATE_KEY)
    counted = counted if isinstance(counted, dict) else {}
    emptied = _number(counted.get("emptied_ts"))
    used = _number(counted.get("used_ml"))
    result["can_mark_emptied"] = True
    if emptied and used is not None:
        result.update(emptied_ts=int(emptied), incomplete=counted.get("incomplete") is True)
    if reported is not None:
        return result
    result["source"] = "estimate"
    if not emptied or used is None:
        result["reason"] = "awaiting_emptied"
        return result
    if result["incomplete"] and used <= 0:
        # Nothing could be counted: 0 % would be a false "empty".
        result["reason"] = "usage_unknown"
        return result
    percent = min(100, max(0, int(math.floor(used / size * 100 + 1e-6))))
    warning = _number((settings or {}).get("warning_threshold"))
    limit = 100 - (warning if warning is not None and 0 < warning < 100 else 20)
    result.update(percent=percent, used_ml=round(min(used, size)),
                  status="full" if used >= size else "nearly_full" if percent >= limit else "ok")
    return result


def setup(hass: Any, device: dict[str, Any], settings: dict[str, Any] | None,
          current: dict[str, Any] | None) -> dict[str, Any] | None:
    """What the card's settings offer: the size field, only where it can be used."""
    if _plumbed(device) or _external_counter(device):
        return None
    if current is not None and current["source"] == "robot" and not current["can_mark_emptied"]:
        return None
    size, source = capacity(device, settings)
    if size is None and device.get("tracked_reservoir") not in (None, "", "dock_clean"):
        return None
    return {"capacity_ml": size, "capacity_source": source, "model_capacity_ml": model_capacity_ml(device)}


def why_not_markable(current: dict[str, Any] | None) -> str | None:
    """Translation key of the reason Emptied does nothing for this robot, or None."""
    if current is not None and current["can_mark_emptied"]:
        return None
    return "dirty_reported_by_robot" if current is not None else "dirty_capacity_unknown"


def new_count(now_ts: int, source: str) -> dict[str, Any]:
    return {"emptied_ts": int(now_ts), "used_ml": 0.0, "source": source, "incomplete": False}


def add_water(state: dict[str, Any], amount_ml: float) -> None:
    """Count clean water that ends in the dirty tank (negative: a replaced provisional dose)."""
    counted = state.get(STATE_KEY)
    if isinstance(counted, dict) and amount_ml:
        used = _number(counted.get("used_ml")) or 0.0
        state[STATE_KEY] = {**counted, "used_ml": round(max(0.0, used + amount_ml), 2)}


def phase_snapshot(tracker: Any) -> dict[str, float]:
    """Held amounts already present at an emptying, by phase bucket."""
    tracker = tracker if isinstance(tracker, dict) else {}
    return {key: max(0.0, _number(tracker.get(key + "_ml")) or 0.0)
            for key in ("pending", "candidate")}


def phase_transition(state: dict[str, Any], before: dict[str, Any], after: dict[str, Any],
                     released: float) -> None:
    """Carry emptying boundaries through candidate timeout or confirmation."""
    counted = state.get(STATE_KEY)
    if not isinstance(counted, dict):
        return
    counted = dict(counted)
    for key in ("phase_excluded", "undo_phase_excluded"):
        boundary = counted.get(key)
        if not isinstance(boundary, dict):
            continue
        boundary = dict(boundary)
        if before.get("candidate") and not after.get("candidate"):
            if after.get("source") == "wash_after_exposure":
                excluded = min(released, boundary.get("candidate", 0.0))
                if key == "phase_excluded":
                    counted["used_ml"] = round(max(0.0, (counted.get("used_ml") or 0.0) - excluded), 2)
                counted[key + "_settled"] = round(counted.get(key + "_settled", 0.0) + excluded, 2)
                boundary = {"pending": 0.0, "candidate": 0.0}
            elif after.get("phase") == "unknown":
                boundary = {"pending": round(boundary.get("pending", 0.0) + boundary.get("candidate", 0.0), 2),
                            "candidate": 0.0}
        counted[key] = boundary
    state[STATE_KEY] = counted


def phase_settled(state: dict[str, Any], share: float) -> None:
    """Exclude old held water from the dirty cycle while retaining clean consumption."""
    counted = state.get(STATE_KEY)
    if not isinstance(counted, dict):
        return
    counted = dict(counted)
    for key in ("phase_excluded", "undo_phase_excluded"):
        boundary = counted.get(key)
        if not isinstance(boundary, dict):
            continue
        excluded = round((boundary.get("pending", 0.0) + boundary.get("candidate", 0.0)) * share, 2)
        if key == "phase_excluded":
            counted["used_ml"] = round(max(0.0, (counted.get("used_ml") or 0.0) - excluded), 2)
        counted[key + "_settled"] = round(counted.get(key + "_settled", 0.0) + excluded, 2)
        counted[key] = {"pending": 0.0, "candidate": 0.0}
    state[STATE_KEY] = counted


def after_pass(state: dict[str, Any], before: Any, *, interrupted: bool, no_draw: bool) -> bool:
    """Close one accounting pass; True when the stored count changed."""
    counted = state.get(STATE_KEY)
    if not isinstance(counted, dict):
        return False
    if no_draw and isinstance(before, dict):
        counted = {**counted, "used_ml": min(_number(counted.get("used_ml")) or 0.0,
                                             _number(before.get("used_ml")) or 0.0)}
    if interrupted and counted.get("incomplete") is not True:
        counted = {**counted, "incomplete": True}
    state[STATE_KEY] = counted
    return counted != before


def action_seq(state: dict[str, Any] | None) -> int:
    """Changes with every manual action on either tank; a stale tick result is dropped."""
    state = state if isinstance(state, dict) else {}
    return int(state.get("manual_action_seq") or 0) + int(state.get(ACTION_SEQ_KEY) or 0)


def sanitize(value: Any) -> dict[str, Any] | None:
    """A stored count with usable numbers, or None (a damaged file must not stop the tick)."""
    if not isinstance(value, dict) or not _number(value.get("emptied_ts")) or _number(value.get("used_ml")) is None:
        return None
    damaged = False
    for key in ("phase_excluded", "undo_phase_excluded"):
        if key not in value:
            continue
        boundary = value[key]
        if not isinstance(boundary, dict):
            boundary = {}
            damaged = True
        normalized = {}
        for bucket in ("pending", "candidate"):
            number = _number(boundary.get(bucket))
            if number is None or number < 0:
                damaged = True
                number = 0.0
            normalized[bucket] = number
        value[key] = normalized
    for key in ("phase_excluded_settled", "undo_phase_excluded_settled"):
        if key in value:
            number = _number(value[key])
            if number is None or number < 0:
                value[key] = 0.0
                damaged = True
    if damaged:
        value["incomplete"] = True
    return value
