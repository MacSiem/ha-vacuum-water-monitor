"""Vacuum-then-mop phase detection from signals the integrations already push.

A sequential plan (Ecovacs "mop_after_vacuum", Roborock "vac_followed_by_mop",
Dreame "mopping after sweeping", Matter "Vacuum then Mop") vacuums first and
mops afterwards. Most integrations do not say which phase runs, but the robot
washes its mop at the dock before it starts mopping. The rule:

* the first mop wash that follows exposure growth (cleaned area, or active
  minutes without an area counter) is a candidate boundary; a wash before any
  growth is the pre-wash before vacuuming and is ignored;
* the candidate is confirmed when exposure grows again after it: the robot went
  back to the floor with a wet mop. The exposure before the candidate was dry;
  a wash at the end of the run (nothing grows after it) is not a boundary;
* an explicit phase (a "mopping"/"sweeping" status, Matter current_phase)
  decides directly.

Floor water of the still-undetermined part of the run is held, not charged:
it is dropped when the boundary is confirmed (it was vacuuming) and charged at
the learned wet share (or as if all of it was mopped) when the run ends
without a confirmed boundary. Pure functions; the tick owns the state.
"""

from __future__ import annotations

import math
import re
from typing import Any

# Exposure growth that makes a later wash a boundary and confirms it: 1 m2 of
# area or 1 active minute, above counter rounding (Ecovacs reports whole m2).
MIN_PHASE_EXPOSURE = 1.0
# A wash that nothing follows within this time after it ended was the final
# wash of the run, not the boundary (a mid-run robot is back on the floor in a
# few minutes). The station drying the mop ends the run at once.
CANDIDATE_TIMEOUT_SECONDS = 480
DRYING_STATES = frozenset({"drying", "drying_mop", "drying_mops", "mop_drying", "drying_the_mop",
                           "drying_the_mops", "air_drying", "hot_air_drying", "mop_air_drying"})
# After this many runs in a row without a confirmed boundary (and no learned
# wet share) the robot evidently does not wash between the phases: its floor
# water is charged live again, as an estimate, instead of at the end of a run.
MAX_UNDETECTED_RUNS = 2

PHASE_UNKNOWN = "unknown"
PHASE_WET = "wet"
PHASE_DRY = "dry"

BUCKET_PENDING = "pending"
BUCKET_CANDIDATE = "candidate"

_WET_TOKENS = {"mop", "mopping", "wet", "scrub", "scrubbing", "wiping"}
_DRY_TOKENS = {"vacuum", "vacuuming", "sweep", "sweeping", "suction", "dust", "dusting"}
_SPLIT = re.compile(r"[^a-z0-9]+")


def classify_phase(value: Any) -> str | None:
    """Wet/dry from a Matter current_phase (or similar) text, None when unclear."""
    if not isinstance(value, str):
        return None
    tokens = set(_SPLIT.split(value.strip().lower())) - {""}
    wet = bool(tokens & _WET_TOKENS)
    dry = bool(tokens & _DRY_TOKENS)
    if wet == dry:
        return None
    return PHASE_WET if wet else PHASE_DRY


def new_tracker(exposure: float | None, now_ts: int) -> dict[str, Any]:
    return {"phase": PHASE_UNKNOWN, "source": None, "started_ts": now_ts,
            "last_exposure": exposure, "pending_exposure": 0.0, "candidate_exposure": 0.0,
            "dry_exposure": 0.0, "wet_exposure": 0.0, "pending_ml": 0.0, "candidate_ml": 0.0,
            "candidate": False, "boundary_ts": None, "prewash_ignored": 0, "was_washing": False}


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def observe(tracker: dict[str, Any], *, exposure: float | None, washing: bool,
            explicit: str | None, now_ts: int) -> tuple[dict[str, Any], str | None, float]:
    """One observation. Returns the tracker, the bucket for this tick's floor
    water (pending/candidate: hold it; None: charge it) and held ml to charge
    now because the boundary was confirmed by this observation."""
    tracker = dict(tracker)
    release = 0.0
    growth = 0.0
    if tracker.get("candidate"):
        if tracker.get("was_washing") and not washing:
            tracker["wash_end_ts"] = now_ts
        ended = tracker.get("wash_end_ts")
        if (not washing and isinstance(ended, (int, float))
                and now_ts - ended >= CANDIDATE_TIMEOUT_SECONDS * 1000):
            # Nothing followed the wash: it ended the run. What it held stays undetermined.
            tracker.update(candidate=False, wash_end_ts=None, boundary_ts=None,
                           pending_exposure=round(tracker.get("pending_exposure", 0.0)
                                                  + tracker.get("candidate_exposure", 0.0), 3),
                           pending_ml=round(tracker.get("pending_ml", 0.0) + tracker.get("candidate_ml", 0.0), 2),
                           candidate_exposure=0.0, candidate_ml=0.0)
    last = tracker.get("last_exposure")
    if _finite(exposure):
        if _finite(last):
            # A counter that restarts (a new task or the mop pass) grows from zero.
            growth = exposure - last if exposure >= last else exposure
        tracker["last_exposure"] = exposure
    phase = tracker.get("phase")
    bucket: str | None = None
    if phase == PHASE_WET:
        tracker["wet_exposure"] = round(tracker.get("wet_exposure", 0.0) + growth, 3)
    elif phase == PHASE_UNKNOWN:
        if tracker.get("candidate"):
            tracker["candidate_exposure"] = round(tracker.get("candidate_exposure", 0.0) + growth, 3)
            bucket = BUCKET_CANDIDATE
            if tracker["candidate_exposure"] >= MIN_PHASE_EXPOSURE and not washing:
                # Back on the floor after the wash: it was the boundary.
                tracker.update(phase=PHASE_WET, source="wash_after_exposure", candidate=False,
                               dry_exposure=tracker.get("pending_exposure", 0.0),
                               wet_exposure=tracker["candidate_exposure"])
                release = tracker.get("candidate_ml", 0.0)
                tracker.update(pending_ml=0.0, candidate_ml=0.0)
                bucket = None
        else:
            tracker["pending_exposure"] = round(tracker.get("pending_exposure", 0.0) + growth, 3)
            bucket = BUCKET_PENDING
    if explicit == PHASE_WET and tracker.get("phase") != PHASE_WET:
        # The robot says it mops now. What was held before is not known to be
        # dry: it is released for the end-of-run estimate, not dropped.
        tracker.update(phase=PHASE_WET, source="explicit_phase", candidate=False,
                       dry_exposure=tracker.get("pending_exposure", 0.0) + tracker.get("candidate_exposure", 0.0))
        bucket = None
    elif explicit == PHASE_DRY and tracker.get("phase") == PHASE_UNKNOWN and not tracker.get("candidate"):
        tracker["source"] = "explicit_phase"
    starts_wash = washing and not tracker.get("was_washing")
    if starts_wash and tracker.get("phase") == PHASE_UNKNOWN and not tracker.get("candidate"):
        if tracker.get("pending_exposure", 0.0) >= MIN_PHASE_EXPOSURE:
            tracker.update(candidate=True, boundary_ts=now_ts, candidate_exposure=0.0, wash_end_ts=None)
        else:
            # A wash before anything was cleaned: the pre-wash before vacuuming.
            tracker["prewash_ignored"] = int(tracker.get("prewash_ignored", 0)) + 1
    tracker["was_washing"] = bool(washing)
    return tracker, bucket, release


def hold(tracker: dict[str, Any], bucket: str, amount: float, exposure: dict[str, Any] | None = None) -> dict[str, Any]:
    """Keep floor water of the undetermined phase instead of charging it."""
    key = "candidate_ml" if bucket == BUCKET_CANDIDATE else "pending_ml"
    tracker[key] = round(tracker.get(key, 0.0) + amount, 2)
    return tracker


def unresolved_ml(tracker: dict[str, Any] | None) -> float:
    """Held water that the end of the run charges as an estimate."""
    if not isinstance(tracker, dict):
        return 0.0
    if tracker.get("phase") == PHASE_WET and tracker.get("source") == "wash_after_exposure":
        return 0.0
    return round(float(tracker.get("pending_ml") or 0.0) + float(tracker.get("candidate_ml") or 0.0), 2)


def wet_share(tracker: dict[str, Any] | None) -> float | None:
    """The mopped share of a run whose boundary was confirmed."""
    if not isinstance(tracker, dict) or tracker.get("source") != "wash_after_exposure":
        return None
    dry = float(tracker.get("dry_exposure") or 0.0)
    wet = float(tracker.get("wet_exposure") or 0.0)
    if dry + wet < 2 * MIN_PHASE_EXPOSURE or wet <= 0:
        return None
    return wet / (dry + wet)
