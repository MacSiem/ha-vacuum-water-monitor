"""The settings a running Dreame shortcut uses.

A shortcut (also one started by the Dreame schedule) runs its own stored
settings, not the ones selected in the controls. dreame_vacuum publishes them in
the vacuum attribute ``shortcuts``: every shortcut has a ``running`` flag and
``tasks``, a list of stages that run one after the other ("vacuum everything",
then "mop everything"). Between two stages the robot docks, its task ends
(``started`` is false) and the cleaned-area counter restarts.

The attributes do not name the current stage, so it is followed from the start
of the shortcut. A stage that cannot be proven is None: the caller then has no
settings for the run, as without this module. Pure functions; the tick owns the
state.
"""

from __future__ import annotations

from typing import Any

# DreameVacuumCleaningMode, DreameVacuumCleaningRoute, DreameVacuumMopTemperature,
# DreameVacuumMopPressure and DreameVacuumMopPadHumidity, as the selects show them.
CLEANING_MODES = {0: "sweeping", 1: "mopping", 2: "sweeping_and_mopping", 3: "mopping_after_sweeping"}
SETTING_FIELDS = {
    "context_cleaning_route_entity": ("cleaning_route", {1: "standard", 2: "intensive", 3: "deep", 4: "quick"}),
    "context_mop_temperature_entity": ("mop_temperature", {0: "normal", 1: "warm"}),
    "context_mop_pressure_entity": ("mop_pressure", {0: "light", 2: "normal"}),
    "context_wetness_level_entity": ("wetness_level", None),
    "mop_intensity_entity": ("water_volume", {1: "slightly_dry", 2: "moist", 3: "wet"}),
}
AREA_RESTART_M2 = 0.5


def running(attributes: Any) -> tuple[str, list] | None:
    """(id, stages) of the one running shortcut, or None."""
    shortcuts = attributes.get("shortcuts") if hasattr(attributes, "get") else None
    if not isinstance(shortcuts, dict):
        return None
    active = [(str(key), item) for key, item in shortcuts.items()
              if isinstance(item, dict) and item.get("running") is True]
    if len(active) != 1:
        return None
    stages = active[0][1].get("tasks")
    return active[0][0], stages if isinstance(stages, list) else []


def follow(previous: Any, current: tuple[str, list] | None, *, started: Any, area: float | None,
           now_ts: int, max_gap_ms: int, epoch: str) -> dict[str, Any]:
    """Track the stage. ``stage`` is None while it is not proven."""
    seen = {"id": None, "stage": None, "ts": now_ts, "epoch": epoch}
    continuous = (isinstance(previous, dict) and previous.get("epoch") == epoch
                  and 0 <= now_ts - (previous.get("ts") or 0) <= max_gap_ms)
    if current is None:
        return seen
    seen["id"] = current[0]
    if len(current[1]) == 1:
        return {**seen, "stage": 0}
    if not continuous:
        return seen
    if previous.get("id") != current[0]:
        # Only a start that was observed is known to be the first stage.
        return {**seen, "stage": 0 if previous.get("id") is None else None}
    stage, ended_area = previous.get("stage"), previous.get("ended_area")
    if stage is None:
        return seen
    if started is not True and started is not False:
        # Unavailable is not evidence that a task ended.
        return seen
    if started is False:
        # Between two stages, or a break within one: the area counter decides.
        if area is None and ended_area is None:
            return seen
        return {**seen, "stage": stage, "ended_area": area if area is not None else ended_area}
    if ended_area is not None:
        if area is None or area == ended_area:
            # The new task can be reported just before its counter restarts.
            # Without a counter that can restart, the stage stays unproven.
            if ended_area < AREA_RESTART_M2 or area is None:
                return seen
            return {**seen, "stage": stage, "ended_area": ended_area}
        if area < ended_area:
            if ended_area - area < AREA_RESTART_M2:
                # A tiny downward correction is not a proven task reset.
                return seen
            stage += 1
            return {**seen, "stage": stage if stage < len(current[1]) else None}
    return {**seen, "stage": stage}


def settings(stages: list, stage: int | None) -> dict[str, str] | None:
    """Setting values per role in a stage, or None when they are not known.

    ``cleaning_mode_entity`` is always present. The water settings are left out
    of a vacuum-only stage: no water depends on them.
    """
    if stage is None or not 0 <= stage < len(stages):
        return None
    items = stages[stage]
    if not isinstance(items, list) or not items or not all(isinstance(item, dict) for item in items):
        return None
    modes = {CLEANING_MODES.get(_code(item.get("cleaning_mode"))) for item in items}
    if len(modes) != 1 or None in modes:
        # Rooms that are vacuumed and rooms that are mopped in one stage: the
        # area counter does not say which of them grew.
        return None
    result = {"cleaning_mode_entity": modes.pop()}
    if result["cleaning_mode_entity"] == "sweeping":
        return result
    for role, (field, names) in SETTING_FIELDS.items():
        codes = {_code(item.get(field)) for item in items}
        if None in codes or (names is not None and not codes <= set(names)):
            continue  # Not reported: stays unknown for a control that is bound.
        # Rooms can differ; the combination is a setting value of its own.
        result[role] = "+".join(str(code) if names is None else names[code] for code in sorted(codes))
    return result


def _code(value: Any) -> int | None:
    # HA attributes can carry floats. Never truncate an invalid enum or let
    # NaN/Infinity raise during the tick.
    if type(value) is int or (type(value) is float and value.is_integer()):
        return int(value)
    return None
