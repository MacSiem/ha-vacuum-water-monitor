"""Refill bookkeeping shared by the card, the HA service and the server tick.

Every way a user can report a refill (card button, service call, a bound
``input_button``, a tank-lid sensor) and the automatic dock-cleared signal end
in :func:`apply_refill`, so they record the same state, source and history.
"""

from __future__ import annotations

from copy import deepcopy

from datetime import datetime, timezone
from typing import Any

from . import dirty_tank

REFILL_HISTORY_LIMIT = 20
# Two refill reports this close together describe one physical refill (a lid
# closed after the dock already cleared, a button pressed twice or as confirmation).
USER_REFILL_DEDUPE_SECONDS = 600
# "entity": the Refilled button entity of the robot; "repair": confirmed in Settings > Repairs.
FULL_CONFIRMATION_SOURCES = frozenset({"card", "service", "button", "entity", "repair"})
# Refills observed from hardware signals rather than reported by the user.
# "tank_reinserted": the dock reported its clean-water tank removed and back.
AUTOMATIC_REFILL_SOURCES = frozenset({"lid", "dock_cleared", "tank_reinserted"})
REFILL_SOURCES = frozenset({"card", "service", "button", "lid", "dock_cleared", "tank_reinserted",
                            "legacy", "entity", "repair"})
# Physical evidence a refill observation can carry (see ``full_refill_decision``).
EVIDENCE_LID = "lid"
EVIDENCE_CLEAN_TANK_REMOVED = "clean_tank_removed"

# Only dock-specific signals can inherit a dock reservoir automatically.
_INFERRED_ANCHOR_SCOPE = {"dock_error": "dock_clean", "dock_clean_water": "dock_clean", "dock_clean_box": "dock_clean"}


def anchor_scope_matches(device: dict[str, Any], source: str) -> bool:
    """Use the same reservoir contract for health readiness and accounting."""
    if source == "user_empty":
        return True
    reservoir = device.get("tracked_reservoir")
    return bool(reservoir and device.get("water_anchor_reservoir") == reservoir
                and (not device.get("water_anchor_reservoir_inferred")
                     or _INFERRED_ANCHOR_SCOPE.get(source) == reservoir))


# What an unconfirmed automatic refill changed, kept so "That was not a refill"
# can put the balance back (audit J3 P1-4). Calibration is never touched.
REVERT_FIELDS = (
    "used_ml", "cycle_action_totals", "accounting_incomplete", "refill_full_unconfirmed",
    "missing_usage_rate_reason", "initialized", "last_reset_ts", "last_reset_iso", "last_reset_source",
    "cycle_full_confirmed", "cycle_unobserved_refill_possible", "cycle_crossing_spread_ml", "cycle_uncounted_interval",
    "cycle_degraded_setting", "cycle_degraded_reasons", "cycle_unmeasured_tray_cleaning",
    "last_dock_transfer", "dock_transfer_active",
    "task_last_observed_settings", "task_last_intensity_factor", "task_last_rate_usage_per_m2",
    "cycle_sequential_estimate", "cycle_mode_ml", "cycle_phase_undetected_ml", "cycle_full_confirmation_source",
    "cycle_setting_buckets", "cycle_setting_ml", "cycle_dock_telemetry",
    "cycle_assumed_full_after_empty", "water_empty_active", "water_empty_acknowledged", "user_empty_active",
    "last_accounting_interruption",
)

# Fields that restart exposure accounting from the next observation.
_REBASELINE_FIELDS = {
    "last_area": None,
    "last_duration_seconds": None,
    "last_tick_ts": 0,
    "last_water_volume_ml": None,
    "area_gap": False,
    "area_time_fallback": False,
    "duration_gap": False,
    "session_exposure_complete": False,
    "verified_wash_active": False,
    "last_completed_wash_count": None,
    "gap_started_ts": None,
    "gap_exposure_possible": False,
}


def refill_evidence(source: str, evidence: Any = ()) -> frozenset[str]:
    """Physical evidence implied by the source plus the observed extras."""
    result = frozenset(evidence or ())
    if source == "lid":
        result |= {EVIDENCE_LID}
    elif source == "tank_reinserted":
        result |= {EVIDENCE_CLEAN_TANK_REMOVED}
    return result


def full_refill_decision(
    state: dict[str, Any],
    source: str,
    evidence: frozenset[str] | set[str] | tuple[str, ...] = (),
    *,
    full_practice_confirmed: bool = False,
) -> tuple[bool, str | None]:
    """Decide whether one refill observation proves a full tank.

    A user gesture confirms it directly. Hardware signals confirm it when they
    show the user physically refilled the tracked tank: the clean-water tank was
    taken out while the lid was open, or the tank was refilled while its empty
    alarm was active. A single lid or alarm transition alone stays unconfirmed:
    it may be a top-up or unrelated maintenance.
    """
    if source in FULL_CONFIRMATION_SOURCES:
        return True, source
    if source not in AUTOMATIC_REFILL_SOURCES:
        return False, None
    if full_practice_confirmed is True:
        return True, "declared_full_refill_practice"
    evidence = refill_evidence(source, evidence)
    if {EVIDENCE_LID, EVIDENCE_CLEAN_TANK_REMOVED} <= evidence:
        return True, "lid_and_clean_tank_removed"
    gesture = evidence & {EVIDENCE_LID, EVIDENCE_CLEAN_TANK_REMOVED}
    if gesture and state.get("water_empty_active") and state.get("water_anchor_kind", "empty") == "empty":
        return True, "refill_after_empty"
    return False, None


def apply_refill(
    state: dict[str, Any],
    now_ts: int,
    source: str,
    *,
    rebaseline: bool,
    full_practice_confirmed: bool = False,
    evidence: frozenset[str] | set[str] | tuple[str, ...] = (),
    allow_assumed_full: bool = True,
) -> dict[str, Any]:
    """Mark the tracked reservoir full and return the history record.

    A refill reported by the user while the dock still shows its empty-water
    error acknowledges that error: the persisting error must not become a new
    empty anchor, and its later clearing must not reset the tank a second time.
    """
    interruption = state.get("last_accounting_interruption")
    if isinstance(interruption, dict) and not interruption.get("resolved_ts"):
        state["last_accounting_interruption"] = {
            **interruption, "resolved_ts": now_ts, "refill_source": source,
        }
    physical = state.get("physical_learning")
    if isinstance(physical, dict) and physical.get("cycle"):
        state["physical_learning"] = {**physical, "cycle": None, "blocked_session_id": state.get("session_start_ts"),
                                      "reason": "physical_refill_during_session"}
    learning = state.get("nominal_time_learning")
    if isinstance(learning, dict):
        state["nominal_time_learning"] = {**learning, "cycle": None,
            "last_reason": "refill_during_cycle" if learning.get("cycle") else learning.get("last_reason")}
    state.pop("nominal_time_cycle_rate", None)
    state.pop("nominal_time_rate_context", None)
    used_before = state.get("used_ml")
    # Decided before the state below is reset: an active empty alarm is evidence.
    full_confirmed, full_reason = full_refill_decision(
        state, source, evidence, full_practice_confirmed=full_practice_confirmed)
    if source in AUTOMATIC_REFILL_SOURCES and not full_confirmed:
        state["refill_revert"] = {"ts": now_ts, "fields": {key: deepcopy(state.get(key)) for key in REVERT_FIELDS}}
    else:
        state.pop("refill_revert", None)
    empty_active = bool(state.get("water_empty_active"))
    # G1: an automatic dock-cleared refill right after a confirmed exact empty
    # alarm continues counting as an explicit assumed-full tank (wider band).
    # Without a prior exact empty alarm (lid-only, transfer, shortage clear),
    # the level stays unknown.
    assumed_full_after_empty = (
        allow_assumed_full
        and source == "dock_cleared"
        and not full_confirmed
        and empty_active
        and state.get("water_anchor_kind") == "empty"
    )
    # A "Tank empty" the user pressed ends with the refill; only a dock error
    # can still be showing afterwards.
    acknowledged = empty_active and source != "dock_cleared" and state.get("water_anchor_source") != "user_empty"
    # A refill during a run ends the clean measurement but not the session: the
    # water already counted moves into the start offset so the history keeps
    # the whole run.
    session_open = bool(state.get("session_start_ts")) and isinstance(used_before, (int, float))
    if session_open:
        start_used = state.get("session_start_used_ml")
        start_used = float(start_used) if isinstance(start_used, (int, float)) else 0.0
        state["session_start_used_ml"] = round(start_used - float(used_before), 2)
    if rebaseline:
        state.update(_REBASELINE_FIELDS)
    state.update(
        used_ml=0,
        cycle_action_totals={},
        accounting_incomplete=False,
        refill_full_unconfirmed=(source in AUTOMATIC_REFILL_SOURCES and not full_confirmed),
        missing_usage_rate_reason=None,
        session_accounting_valid=False,
        initialized=True,
        last_reset_ts=now_ts,
        last_reset_iso=datetime.fromtimestamp(now_ts / 1000, tz=timezone.utc).isoformat(),
        last_reset_source=source,
        # Alarm clearing and opening the lid prove a change, not a full tank.
        # A user-facing full confirmation qualifies a relative balance cycle.
        cycle_full_confirmed=full_confirmed,
        cycle_unobserved_refill_possible=False,
        cycle_crossing_spread_ml=0,
        cycle_uncounted_interval=False,
        cycle_degraded_setting=False,
        cycle_degraded_reasons=[],
        cycle_unmeasured_tray_cleaning=False,
        task_last_observed_settings={},
        task_last_intensity_factor=None,
        task_last_rate_usage_per_m2=None,
        cycle_sequential_estimate=False,
        cycle_mode_ml={"reset_ts": now_ts},
        cycle_phase_undetected_ml=0,
        cycle_full_confirmation_source=full_reason if full_confirmed else None,
        cycle_assumed_full_after_empty=assumed_full_after_empty,
        water_empty_active=acknowledged,
        water_empty_acknowledged=acknowledged,
        user_empty_active=False,
        water_anchor_candidate_source=None,
        water_anchor_candidate_since_ts=0,
        last_wash_charged_ts=0,
        last_wash_charged_ml=0,
    )
    if isinstance(state.get("sequential_phase"), dict):
        # Water a vacuum-then-mop run still holds was drawn from the tank that
        # was just refilled; the phase detection itself goes on.
        state["sequential_phase"] = {**state["sequential_phase"], "pending_ml": 0.0, "candidate_ml": 0.0}
        dirty_tank.phase_settled(state, 0.0)
    state["nominal_time_start_pending"] = state["cycle_full_confirmed"]
    state.pop("nominal_time_waiting_for_settings", None)
    record = {
        "ts": now_ts,
        "source": source,
        "used_before_ml": round(float(used_before), 1) if isinstance(used_before, (int, float)) else None,
        "empty_acknowledged": acknowledged,
        "evidence": sorted(refill_evidence(source, evidence)),
        "full_confirmed": full_confirmed,
        "full_reason": full_reason,
    }
    if assumed_full_after_empty:
        record["assumed_full_after_empty"] = True
    state["refill_history"] = [record, *(state.get("refill_history") or [])][:REFILL_HISTORY_LIMIT]
    return record


def confirm_by_declared_practice(state: dict[str, Any]) -> bool:
    """The user declares they always refill to full: confirm the current automatic refill.

    Water counted since that refill is kept; only its "full" status changes.
    """
    if state.get("cycle_full_confirmed") or state.get("last_reset_source") not in AUTOMATIC_REFILL_SOURCES:
        return False
    history = list(state.get("refill_history") or [])
    state.pop("refill_revert", None)
    state["cycle_full_confirmed"] = True
    state["refill_full_unconfirmed"] = False
    state["cycle_assumed_full_after_empty"] = False
    state["nominal_time_start_pending"] = (state.get("used_ml") == 0
        and not state.get("session_start_ts") and not state.get("accounting_incomplete"))
    state["cycle_full_confirmation_source"] = "declared_full_refill_practice"
    if history and isinstance(history[0], dict):
        updated = {**history[0], "full_confirmed": True,
                   "full_reason": "declared_full_refill_practice"}
        updated.pop("assumed_full_after_empty", None)
        state["refill_history"] = [updated, *history[1:]]
    return True


def refill_revertable(state: dict[str, Any]) -> bool:
    """The current refill is an unconfirmed automatic one that can still be taken back."""
    revert = state.get("refill_revert")
    return bool(isinstance(revert, dict) and isinstance(revert.get("fields"), dict)
                and revert.get("ts") == state.get("last_reset_ts")
                and state.get("refill_full_unconfirmed") is True)


def revert_unconfirmed_refill(state: dict[str, Any]) -> bool:
    """"That was not a refill": the balance before it, plus the water used since."""
    if not refill_revertable(state):
        return False
    revert = state.pop("refill_revert")
    used_since = state.get("used_ml") if isinstance(state.get("used_ml"), (int, float)) else 0
    fields = deepcopy(revert["fields"])
    before = fields.get("used_ml") if isinstance(fields.get("used_ml"), (int, float)) else 0
    state.update(fields)
    state["used_ml"] = round(float(before) + float(used_since), 2)
    history = list(state.get("refill_history") or [])
    if history and isinstance(history[0], dict) and history[0].get("ts") == revert["ts"]:
        history = history[1:]
    state["refill_history"] = history
    return True


def confirm_same_refill(
    state: dict[str, Any],
    source: str,
    evidence: frozenset[str] | set[str] | tuple[str, ...] = (),
) -> bool:
    """Confirm the existing automatic refill without erasing later usage.

    A user gesture confirms it. A second hardware observation of the same
    physical refill confirms it when, together with the evidence already
    recorded for that refill, it proves a full tank (lid and tank removal).
    """
    if state.get("cycle_full_confirmed"):
        return False
    history = list(state.get("refill_history") or [])
    latest = dict(history[0]) if history and isinstance(history[0], dict) else None
    if source in FULL_CONFIRMATION_SOURCES:
        reason = source
    else:
        if latest is None:
            return False
        merged = refill_evidence(latest.get("source", ""), latest.get("evidence")) | refill_evidence(source, evidence)
        # Records are replaced, never mutated: the previous state may be shared.
        latest["evidence"] = sorted(merged)
        state["refill_history"] = [latest, *history[1:]]
        gesture = merged & {EVIDENCE_LID, EVIDENCE_CLEAN_TANK_REMOVED}
        if {EVIDENCE_LID, EVIDENCE_CLEAN_TANK_REMOVED} <= merged:
            reason = "lid_and_clean_tank_removed"
        elif latest.get("source") == "dock_cleared" and gesture:
            # The dock cleared its empty alarm first; the user's gesture for the
            # same refill arrives a poll later. Same as a refill after empty.
            reason = "refill_after_empty"
        else:
            return False
    automatic = (state.get("refill_full_unconfirmed") is True or
                 state.get("last_reset_source") in AUTOMATIC_REFILL_SOURCES)
    if not automatic and (state.get("used_ml") != 0 or state.get("accounting_incomplete")
                          or state.get("session_start_ts")):
        return False
    state.pop("refill_revert", None)
    state["cycle_full_confirmed"] = True
    state["refill_full_unconfirmed"] = False
    state["cycle_assumed_full_after_empty"] = False
    # Time learning cannot reconstruct already elapsed exposure retroactively.
    state["nominal_time_start_pending"] = (state.get("used_ml") == 0
        and not state.get("session_start_ts") and not state.get("accounting_incomplete"))
    state["cycle_full_confirmation_source"] = reason
    if latest is not None:
        updated = {**latest, "full_confirmed": True, "full_reason": reason}
        updated.pop("assumed_full_after_empty", None)
        state["refill_history"] = [updated, *history[1:]]
    return True
