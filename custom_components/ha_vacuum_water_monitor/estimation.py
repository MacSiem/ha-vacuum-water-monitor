"""Labelled consumption estimates and the empty-tank calibrator.

Policy (decision 2026-09-15): a recognised mopping robot always gets a usage
estimate. Every number carries the basis it came from and a deterministic
uncertainty, and the device learns a correction scale from the tracked
reservoir's own empty-tank signal. Physical sensors and user calibration keep
precedence over any estimate.

The calibrator was selected on an independent physics benchmark
(tests/test_estimation_benchmark.py): the median of recent per-tank factors
converges fastest when refills are full, and a wide outlier gate keeps a
single abnormal tank from dominating.
"""

from __future__ import annotations

import math
import re
from statistics import median
from typing import Any

LABELED_ESTIMATE = "labeled_estimate"

# Ordered from most to least specific. The uncertainty is a documented,
# deterministic property of the basis, never a per-record invented percentage.
BASIS_UNCERTAINTY_PERCENT: dict[str, int] = {
    "fleet_posterior": 15,
    "owner_device": 20,
    "manufacturer_declared": 20,
    "review_measured": 25,
    "family_transfer": 35,
    "community_aggregate": 35,
    "class_prior": 50,
    "generic_prior": 65,
}
ESTIMATE_BASES = frozenset(BASIS_UNCERTAINTY_PERCENT)
MOP_SYSTEMS = frozenset({"pad", "rotating_pads", "roller", "unknown"})

# ``extreme`` (Roborock's highest pad flow) is extrapolated one step above high.
_INTENSITY_FACTOR = {"low": 0.7, "medium": 1.0, "high": 1.3, "extreme": 1.5, "default": 1.0}

# Class priors. The pad prior is the owner-validated Roborock S8 MaxV Ultra DIY
# accounting (ml/m2 by route x water-level factor, 150 ml per dock wash); other
# classes scale it by their mopping mechanism and are labelled class_prior.
CLASS_PRIORS: dict[str, dict[str, Any]] = {
    "pad": {
        "rate_signal": "mop_mode",
        "usage_ml_per_m2": {"fast": 4, "standard": 6, "deep": 9, "deep_plus": 11, "default": 6},
        "intensity_factor": dict(_INTENSITY_FACTOR),
        "wash_volume_ml": 150,
    },
    "rotating_pads": {
        "rate_signal": "mop_mode",
        "usage_ml_per_m2": {"fast": 5, "standard": 7, "deep": 10, "deep_plus": 12, "default": 7},
        "intensity_factor": dict(_INTENSITY_FACTOR),
        "wash_volume_ml": 120,
    },
    "roller": {
        "rate_signal": "mop_mode",
        "usage_ml_per_m2": {"fast": 7, "standard": 10, "deep": 13, "deep_plus": 15, "default": 10},
        "intensity_factor": dict(_INTENSITY_FACTOR),
        "wash_volume_ml": 200,
    },
    "unknown": {
        "rate_signal": "mop_mode",
        "usage_ml_per_m2": {"default": 7},
        "intensity_factor": dict(_INTENSITY_FACTOR),
        "wash_volume_ml": 120,
    },
}

# Robots that report no cleaned area (for example Tapo over Matter) are charged
# by active mopping time: the class prior per m2 times a typical mopping pace.
# The pace is an engineering assumption (about 70 m2 of floor in an hour of
# mopping), so the band is wider than the class prior's. It is a labelled
# estimate: a learned time rate, your own rate and the calibration from
# "The tank is empty now" take precedence.
TYPICAL_M2_PER_ACTIVE_MINUTE = 1.2
TIME_PRIOR_UNCERTAINTY_PERCENT = 75

# A vacuum-then-mop run whose integration does not report the current phase
# (Ecovacs "mop_after_vacuum", Matter "Vacuum then Mop") is charged as if every
# reported m2 or active minute was mopped. The real wet share is unknown
# (about half to all of it), so the estimate errs toward using water sooner and
# carries at least this band. Calibration never learns from such a tank.
SEQUENTIAL_PHASE_UNCERTAINTY_PERCENT = 75


def time_prior_ml_per_minute(usage_ml_per_m2: Any) -> float | None:
    """Whole-minute mopping rate derived from a per-m2 estimate."""
    if not _positive(usage_ml_per_m2):
        return None
    return round(float(usage_ml_per_m2) * TYPICAL_M2_PER_ACTIVE_MINUTE, 3)


CALIBRATION_WINDOW = 8
# Unusable water left in a dock tank when it reports empty (pump intake height).
DEFAULT_EMPTY_RESIDUAL_PERCENT = 5.0
MIN_CALIBRATION_CYCLE_FRACTION = 0.3
OUTLIER_LOG_RATIO = math.log(2.0)
# Before a device has three accepted tanks, a tank outside the plausible band
# of its current estimate (the basis uncertainty) is held until the next tank
# confirms it. A tank lifted mid-cycle or a refill nobody reported produces one
# such sample; a genuinely different robot produces two consistent ones.
CONFIRMATION_LOG_RATIO = math.log(1.25)
MIN_FACTOR = 0.25
MAX_FACTOR = 4.0


def estimate_for_record(record: dict[str, Any]) -> dict[str, Any] | None:
    """Return the labelled estimate a catalogue record supports, if any."""
    mop_system = record.get("mop_system")
    if mop_system == "none":
        return None
    explicit = record.get("estimate")
    if isinstance(explicit, dict):
        basis = explicit["basis"]
        uncertainty = explicit.get("uncertainty_percent")
        if not (isinstance(uncertainty, int) and not isinstance(uncertainty, bool) and 20 <= uncertainty <= 100):
            uncertainty = BASIS_UNCERTAINTY_PERCENT[basis]
        return {
            "estimate_basis": basis,
            "mop_system": mop_system or "unknown",
            "rate_signal": explicit.get("rate_signal", "mop_mode"),
            "usage_ml_per_m2": dict(explicit["usage_ml_per_m2"]),
            "intensity_factor": dict(explicit.get("intensity_factor") or _INTENSITY_FACTOR),
            "wash_volume_ml": explicit.get("wash_volume_ml"),
            "uncertainty_percent": uncertainty,
            "estimate_sources": list(explicit.get("sources") or []),
        }
    system = mop_system if mop_system in CLASS_PRIORS else "unknown"
    prior = CLASS_PRIORS[system]
    basis = "class_prior" if system != "unknown" else "generic_prior"
    return {
        "estimate_basis": basis,
        "mop_system": system,
        "rate_signal": prior["rate_signal"],
        "usage_ml_per_m2": dict(prior["usage_ml_per_m2"]),
        "intensity_factor": dict(prior["intensity_factor"]),
        "wash_volume_ml": prior["wash_volume_ml"],
        "uncertainty_percent": BASIS_UNCERTAINTY_PERCENT[basis],
        "estimate_sources": [
            f"Engineering {basis} for {system}: based on owner-device accounting "
            "and structural assumptions; not a measurement for this model."
        ],
    }


def validate_estimate(key: str, estimate: Any) -> str | None:
    """Return an error message for an invalid explicit estimate block."""
    if not isinstance(estimate, dict):
        return f"Profile {key!r} estimate must be an object"
    if estimate.get("basis") not in ESTIMATE_BASES:
        return f"Profile {key!r} estimate has invalid basis"
    rates = estimate.get("usage_ml_per_m2")
    if not isinstance(rates, dict) or not rates or not all(_positive(v) for v in rates.values()):
        return f"Profile {key!r} estimate requires positive usage_ml_per_m2"
    factors = estimate.get("intensity_factor", {})
    if not isinstance(factors, dict) or not all(_positive(v) for v in factors.values()):
        return f"Profile {key!r} estimate has invalid intensity_factor"
    wash = estimate.get("wash_volume_ml")
    if wash is not None and not _positive(wash):
        return f"Profile {key!r} estimate has invalid wash_volume_ml"
    if "uncertainty_percent" in estimate:
        unc = estimate["uncertainty_percent"]
        if not isinstance(unc, int) or isinstance(unc, bool) or not 20 <= unc <= 100:
            return f"Profile {key!r} estimate has invalid uncertainty_percent"
    if estimate.get("rate_signal", "mop_mode") not in {"mop_mode", "mop_intensity", "cleaning_mode"}:
        return f"Profile {key!r} estimate has invalid rate_signal"
    sources = estimate.get("sources")
    if not isinstance(sources, list) or not sources or not all(isinstance(s, str) and s for s in sources):
        return f"Profile {key!r} estimate requires sources"
    return None


def _stored_window(state: dict[str, Any]) -> list[float] | None:
    """The stored window, or None when absent or written over by an older version.

    5.7 always stores ``calibration_samples == len(window)``. A mismatch means an
    older release reset or relearned the factor without touching the window.
    """
    stored = state.get("calibration_log_factors")
    if not isinstance(stored, list) or not all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in stored):
        return None
    window = [float(v) for v in stored][-CALIBRATION_WINDOW:]
    samples = state.get("calibration_samples")
    if isinstance(samples, int) and not isinstance(samples, bool) and samples != len(window):
        return None
    return window


def seed_log_factors(state: dict[str, Any]) -> list[float]:
    """Return the stored factor window, migrating 5.x mean-based state."""
    window = _stored_window(state)
    if window is not None:
        return window
    samples = int(state.get("calibration_samples") or 0)
    factor = state.get("calibration_factor")
    if samples > 0 and _positive(factor):
        return [math.log(float(factor))] * min(samples, 3)
    return []


def uncertainty_log_factors(state: dict[str, Any]) -> list[float]:
    """Factors that describe spread: the real window, or one migrated 5.x factor."""
    window = _stored_window(state)
    if window is not None:
        return window
    samples = int(state.get("calibration_samples") or 0)
    factor = state.get("calibration_factor")
    if samples > 0 and _positive(factor):
        return [math.log(float(factor))]
    return []


def update_calibration(
    log_factors: list[float],
    observed_factor: float,
    *,
    band_fraction: float | None = None,
    pending: float | None = None,
    prior_log: float | None = None,
) -> tuple[list[float], float, bool, str | None, float | None]:
    """Add one tank's observed total factor.

    Returns the window, the learned factor, whether the tank was accepted, the
    reason, and the log factor now waiting for confirmation (if any).
    """
    window = [float(v) for v in log_factors][-CALIBRATION_WINDOW:]
    # An empty window is gated around the scale already applied (prior_log),
    # for example the simultaneous scale a first sequential tank was charged with.
    prior = prior_log if prior_log is not None and math.isfinite(prior_log) else 0.0
    current = math.exp(median(window)) if window else math.exp(prior)
    # Clipping would turn an impossible observation into an apparently valid
    # learning sample, including a pending sample that could be confirmed later.
    if not _positive(observed_factor) or not MIN_FACTOR <= observed_factor <= MAX_FACTOR:
        return window, current, False, "calibration_sample_out_of_range", None
    value = math.log(observed_factor)
    if len(window) >= 3:
        if abs(value - median(window)) >= OUTLIER_LOG_RATIO:
            return window, current, False, "calibration_sample_outlier", None
        window = (window + [value])[-CALIBRATION_WINDOW:]
        return window, math.exp(median(window)), True, None, None
    center = median(window) if window else prior
    if band_fraction is None or abs(value - center) <= math.log(1 + max(band_fraction, 0.0)):
        window = (window + [value])[-CALIBRATION_WINDOW:]
        return window, math.exp(median(window)), True, None, None
    if pending is not None and math.isfinite(pending) and abs(value - pending) <= CONFIRMATION_LOG_RATIO:
        window = (window + [pending, value])[-CALIBRATION_WINDOW:]
        return window, math.exp(median(window)), True, "calibration_sample_confirmed", None
    return window, current, False, "calibration_sample_unconfirmed", value


def band_fraction(basis: Any, uncertainty: Any = None) -> float:
    """Plausible relative error of an uncalibrated estimate for confirmation."""
    percent = BASIS_UNCERTAINTY_PERCENT.get(str(basis)) if basis else None
    if percent is None and _positive(uncertainty):
        percent = float(uncertainty)
    return (percent if percent is not None else 50) / 100


def uncertainty_percent(basis: Any, log_factors: Any) -> int | None:
    """Prior band until three tanks, then repeatability (not physical accuracy)."""
    base = BASIS_UNCERTAINTY_PERCENT.get(str(basis)) if basis else None
    factors = [float(v) for v in log_factors] if isinstance(log_factors, list) else []
    if not factors:
        return base
    n = len(factors)
    if n < 3:
        start = base if base is not None else 50
        return start
    center = median(factors)
    mad = median(abs(v - center) for v in factors) * 1.4826
    return max(5, min(50, round((math.exp(mad * 1.25) - 1) * 100 + 3)))


def _positive(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and value > 0)


# --- 5.17.0: per-mode calibration, refill residuals and the honest band -------
#
# Each robot learns one scale per mode: "simultaneous" (vacuum and mop
# together, mop only; the legacy top-level calibration keys, unchanged so that
# 5.16.x can still read them) and "sequential" (vacuum then mop, learned only
# from tanks whose mopping phase was detected). The band shown with the level
# comes from what the estimate really missed at the last full-to-empty tanks of
# that mode (the prequential error recorded before the tank was learned):
#   n = 0  the cold-start band from BASIS_UNCERTAINTY_PERCENT (up to 75 %, narrower for a measured basis)
#   n = 1  max(15 %, 2 x |error|)
#   n >= 2 p90 of |errors| over the last 8 tanks x an inflation (1.9 .. 1.45)
# plus a share for water charged while the vacuum/mop phase was not detected.
# tests/test_estimation_benchmark.py checks that the band covers at least 85 %
# of tanks at every tank number, in both modes.

ESTIMATOR_VERSION = 2
MODES = ("simultaneous", "sequential")
RESIDUAL_WINDOW = 8
COLD_BAND_PERCENT = 40
MIN_BAND_PERCENT = 5
MAX_BAND_PERCENT = 40
ONE_TANK_MIN_BAND_PERCENT = 15
MAX_TOTAL_BAND_PERCENT = 75
# Selected on the benchmark so that the band covers >= 85 % of tanks at every
# tank number in both modes and with setting changes, seeds 7, 11 and 23
# (minimum seen: 85 %; 1.8/1.6/1.45/1.25 left 81 %).
_SMALL_SAMPLE_INFLATION = {2: 1.9, 3: 1.75, 4: 1.6}
_LARGE_SAMPLE_INFLATION = 1.45
# Share of a tank's water charged while the phase was not detected: without a
# learned wet share it is charged as if all of it was mopped (up to twice the
# real amount); with a learned share the remaining error is the share's spread.
UNDETECTED_PHASE_BAND_PERCENT = 100
UNDETECTED_PHASE_LEARNED_BAND_PERCENT = 30
# A tank teaches the sequential scale when at most this share of its sequential
# water was charged with an undetected phase, and teaches a mode at all only
# when that mode used at least DOMINANT_MODE_SHARE of the tank.
MAX_UNDETECTED_LEARNING_SHARE = 0.2
DOMINANT_MODE_SHARE = 0.8
WET_SHARE_WINDOW = 8


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def percentile(values: list[float], q: float) -> float:
    """Linear-interpolation percentile (the benchmark uses the same one)."""
    ordered = sorted(values)
    if not ordered:
        raise ValueError("percentile of an empty list")
    k = (len(ordered) - 1) * q
    low, high = math.floor(k), math.ceil(k)
    return ordered[low] if low == high else ordered[low] + (ordered[high] - ordered[low]) * (k - low)


def residual_band_percent(residuals: Any, cold_percent: Any = COLD_BAND_PERCENT) -> int:
    """The band from the last refills' errors (percent of the water used)."""
    values = [abs(float(v)) for v in residuals if _finite(v)][-RESIDUAL_WINDOW:] if isinstance(residuals, list) else []
    n = len(values)
    if n == 0:
        cold = float(cold_percent) if _finite(cold_percent) and cold_percent > 0 else COLD_BAND_PERCENT
        return int(round(min(cold, MAX_TOTAL_BAND_PERCENT)))
    if n == 1:
        return int(round(min(MAX_BAND_PERCENT, max(ONE_TANK_MIN_BAND_PERCENT, 2 * values[0]))))
    spread = percentile(values, 0.9) * _SMALL_SAMPLE_INFLATION.get(n, _LARGE_SAMPLE_INFLATION)
    return int(round(min(MAX_BAND_PERCENT, max(MIN_BAND_PERCENT, spread))))


def phase_band_percent(undetected_ml: Any, used_ml: Any, share_learned: bool) -> int:
    """Extra band for the part of the tank charged without a detected phase."""
    if not _finite(undetected_ml) or not _finite(used_ml) or undetected_ml <= 0 or used_ml <= 0:
        return 0
    share = min(1.0, float(undetected_ml) / float(used_ml))
    weight = UNDETECTED_PHASE_LEARNED_BAND_PERCENT if share_learned else UNDETECTED_PHASE_BAND_PERCENT
    return int(math.ceil(share * weight))


UNCOUNTED_INTERVAL_BAND_PERCENT = 10
# Engineering assumptions (not physical measurements) for extra uncertainty
# when a labelled estimate continues through a degraded setting/unmapped water
# level during the current tank cycle.
DEGRADED_SETTING_BAND_PERCENT = 15
TRAY_CLEANING_BAND_PERCENT = 10


def crossing_band_percent(spread_ml: Any, used_ml: Any) -> int:
    """Extra band for water charged across setting changes without a known rate."""
    if not _finite(spread_ml) or not _finite(used_ml) or spread_ml <= 0 or used_ml <= 0:
        return 0
    return int(round(100 * min(1.0, float(spread_ml) / float(used_ml))))


def empty_calibration_window() -> dict[str, Any]:
    return {"log_factors": [], "factor": 1.0, "samples": 0, "pending_log_factor": None, "pending_context": None}


def sequential_window(state: dict[str, Any]) -> dict[str, Any]:
    """The stored sequential calibration, normalised (never the legacy keys)."""
    stored = state.get("calibration_sequential")
    window = empty_calibration_window()
    if not isinstance(stored, dict):
        return window
    factors = stored.get("log_factors")
    if isinstance(factors, list) and all(_finite(v) for v in factors):
        window["log_factors"] = [float(v) for v in factors][-CALIBRATION_WINDOW:]
    window["samples"] = len(window["log_factors"])
    window["factor"] = (math.exp(median(window["log_factors"])) if window["log_factors"] else 1.0)
    pending = stored.get("pending_log_factor")
    window["pending_log_factor"] = float(pending) if _finite(pending) else None
    window["pending_context"] = stored.get("pending_context") if window["pending_log_factor"] is not None else None
    return window


def sequential_factor(state: dict[str, Any]) -> float | None:
    """The learned sequential scale, or None until a sequential tank taught it."""
    window = sequential_window(state)
    if not window["log_factors"]:
        return None
    return min(MAX_FACTOR, max(MIN_FACTOR, window["factor"]))


def learned_wet_share(state: dict[str, Any]) -> float | None:
    """Median share of a vacuum-then-mop run that was mopped, where the boundary was seen."""
    values = state.get("sequential_wet_share")
    values = [float(v) for v in values if _finite(v) and 0 < v <= 1] if isinstance(values, list) else []
    return round(median(values[-WET_SHARE_WINDOW:]), 4) if values else None


def add_wet_share(state: dict[str, Any], share: float) -> None:
    values = state.get("sequential_wet_share")
    values = [float(v) for v in values if _finite(v)] if isinstance(values, list) else []
    state["sequential_wet_share"] = (values + [round(min(1.0, max(0.05, share)), 4)])[-WET_SHARE_WINDOW:]


def _history_residuals(state: dict[str, Any], since_ts: Any = None) -> dict[str, list[tuple[int, float]]]:
    """Accepted tanks of the calibration history, oldest first, by mode.

    A record without "mode" was written by 5.16.x or earlier, which learned only
    simultaneous tanks (vacuum-then-mop tanks were never accepted there). The
    first accepted tank of a mode was predicted by the prior alone, before
    anything was learned; its error says nothing about the calibrated estimate
    and is left out (the cold-start band covers that tank).
    """
    out: dict[str, list[tuple[int, float]]] = {mode: [] for mode in MODES}
    history = state.get("calibration_history")
    seen: set[str] = set()
    for record in reversed(history if isinstance(history, list) else []):
        if not isinstance(record, dict) or record.get("accepted") is not True:
            continue
        error = record.get("error_percent")
        ts = record.get("ts")
        if not _finite(error) or not isinstance(ts, (int, float)):
            continue
        mode = record.get("mode") if record.get("mode") in MODES else "simultaneous"
        # 5.17 records say whether the prediction was calibrated; for older ones
        # the oldest accepted tank in the history is taken as the prior-only one.
        prior_only = (record.get("calibrated") is False if "calibrated" in record else mode not in seen)
        seen.add(mode)
        if prior_only:
            continue
        if since_ts is not None and ("mode" in record or ts <= since_ts):
            continue
        out[mode].append((int(ts), float(error)))
    return out


def estimator_residuals(state: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Residuals per mode as 5.17 sees them, without changing the state.

    The stored lists plus any accepted tank that an older version (a rollback)
    recorded after the last sync, so a re-upgrade never loses a tank.
    """
    stored = state.get("estimator_residuals")
    stored_ts = state.get("estimator_residual_ts")
    synced = state.get("estimator_history_synced_ts")
    migrated = state.get("estimator_version") == ESTIMATOR_VERSION and isinstance(stored, dict)
    result: dict[str, dict[str, Any]] = {}
    extra = _history_residuals(state, since_ts=synced if migrated else None)
    for mode in MODES:
        values = [float(v) for v in (stored.get(mode) or []) if _finite(v)] if migrated else []
        last = (stored_ts or {}).get(mode) if migrated and isinstance(stored_ts, dict) else None
        for ts, error in extra[mode]:
            values.append(error)
            last = max(ts, last or 0)
        result[mode] = {"residuals": values[-RESIDUAL_WINDOW:], "last_ts": last}
    return result


def migrate_estimator_state(state: dict[str, Any]) -> bool:
    """Bring a tank state to the 5.17 estimator; idempotent, additive only.

    The legacy keys (calibration_factor, calibration_log_factors, ...) stay the
    simultaneous calibration and are never rewritten here, so 5.16.x reads the
    same values after a rollback. Returns True when the state changed.
    """
    if not isinstance(state, dict):
        return False
    view = estimator_residuals(state)
    history = state.get("calibration_history")
    newest = max((int(r["ts"]) for r in history if isinstance(r, dict) and isinstance(r.get("ts"), (int, float))),
                 default=None) if isinstance(history, list) else None
    updates: dict[str, Any] = {
        "estimator_version": ESTIMATOR_VERSION,
        "estimator_residuals": {mode: [round(v, 2) for v in view[mode]["residuals"]] for mode in MODES},
        "estimator_residual_ts": {mode: view[mode]["last_ts"] for mode in MODES},
        "estimator_history_synced_ts": max(newest or 0, state.get("estimator_history_synced_ts") or 0) or None,
    }
    if not isinstance(state.get("calibration_sequential"), dict):
        updates["calibration_sequential"] = empty_calibration_window()
    reset_ts = state.get("last_reset_ts") or 0
    modes = state.get("cycle_mode_ml")
    if not isinstance(modes, dict) or modes.get("reset_ts") != reset_ts:
        # The water of this tank by mode, for a tank started before 5.17 (or
        # refilled while rolled back): what it used so far, in the mode that
        # version charged it as (an undetected phase when it was an estimate).
        used = float(state.get("used_ml")) if _finite(state.get("used_ml")) and state.get("used_ml") > 0 else 0.0
        sequential = bool(state.get("cycle_sequential_estimate"))
        seeded: dict[str, Any] = {"reset_ts": reset_ts}
        if used:
            seeded["sequential" if sequential else "simultaneous"] = round(used, 2)
        updates["cycle_mode_ml"] = seeded
        updates["cycle_phase_undetected_ml"] = round(used, 2) if sequential else 0
    if not isinstance(state.get("sequential_wet_share"), list):
        updates["sequential_wet_share"] = []
    # K6: seed monotonic total_accepted_tanks from existing sample counts on upgrade
    # so community sharing resumes immediately on the 9th tank instead of waiting 8 more.
    existing_samples = max(
        int(state.get("calibration_samples") or 0),
        int((state.get("unconfirmed_calibration") or {}).get("samples") or 0)
        if isinstance(state.get("unconfirmed_calibration"), dict)
        else 0,
    )
    if existing_samples > int(state.get("total_accepted_tanks") or 0):
        updates["total_accepted_tanks"] = existing_samples
    if "setting_legacy_tanks" not in state:
        # Set once, when a tank state first meets 5.17: how many tanks the
        # robot's scale was already learned from. The setting model replaces
        # that scale only once it has as many tanks of its own (at most
        # SETTING_UPGRADE_TANKS); 0 for a robot that starts on 5.17.
        updates["setting_legacy_tanks"] = (0 if state.get("setting_samples")
                                           else min(SETTING_UPGRADE_TANKS, len(seed_log_factors(state))))
    changed = any(state.get(key) != value for key, value in updates.items())
    if changed:
        state.update(updates)
    return changed


def record_residual(state: dict[str, Any], mode: str, error_percent: float, ts: int) -> None:
    """Add one accepted, calibrated tank's prequential error to its mode."""
    migrate_estimator_state(state)
    residuals = {key: list(value) for key, value in (state.get("estimator_residuals") or {}).items()}
    residuals[mode] = (residuals.get(mode, []) + [round(float(error_percent), 2)])[-RESIDUAL_WINDOW:]
    stamps = dict(state.get("estimator_residual_ts") or {})
    stamps[mode] = int(ts)
    state["estimator_residuals"] = residuals
    state["estimator_residual_ts"] = stamps
    state["estimator_history_synced_ts"] = max(int(ts), state.get("estimator_history_synced_ts") or 0)


def tank_mode(state: dict[str, Any]) -> str | None:
    """The mode a tank can teach: one mode used at least 80 % of its water."""
    totals = state.get("cycle_mode_ml")
    if not isinstance(totals, dict):
        return None if state.get("cycle_sequential_estimate") else "simultaneous"
    seq = float(totals.get("sequential") or 0)
    sim = float(totals.get("simultaneous") or 0)
    total = seq + sim
    if total <= 0:
        return "simultaneous"
    if seq / total >= DOMINANT_MODE_SHARE:
        return "sequential"
    if sim / total >= DOMINANT_MODE_SHARE:
        return "simultaneous"
    return None


def current_mode(state: dict[str, Any]) -> str:
    """The mode whose band describes the tank now: its dominant water, else the last run."""
    totals = state.get("cycle_mode_ml")
    if isinstance(totals, dict):
        seq = float(totals.get("sequential") or 0)
        sim = float(totals.get("simultaneous") or 0)
        if seq or sim:
            return "sequential" if seq > sim else "simultaneous"
    return state.get("last_run_mode") if state.get("last_run_mode") in MODES else "simultaneous"


def estimate_band(state: dict[str, Any], basis: Any, *, time_prior: bool = False) -> dict[str, Any]:
    """The band of the labelled estimate now, with where it comes from."""
    mode = current_mode(state)
    view = estimator_residuals(state)[mode]
    n = len(view["residuals"])
    cold = BASIS_UNCERTAINTY_PERCENT.get(str(basis)) if basis else None
    calibrated_samples = (
        int(sequential_window(state).get("samples") or 0)
        if mode == "sequential"
        else int(state.get("calibration_samples") or 0)
    )
    if n == 0 and calibrated_samples >= 1:
        cold = min(cold, COLD_BAND_PERCENT) if cold is not None else COLD_BAND_PERCENT
    assumed_full = is_assumed_full_after_empty(state)
    unconf_active = (
        mode == "simultaneous"
        and not calibrated_samples
        and active_setting_model(state) is None
        and state.get("calibration_basis") not in {"robot_pooled", "firmware_carried"}
        and unconfirmed_factor(state) is not None
    )
    percent = residual_band_percent(view["residuals"], cold if cold is not None else COLD_BAND_PERCENT)
    band_source = "refills" if n else "prior"
    band_n = n
    band_last_ts = view["last_ts"]
    band_calibration: str | None = None
    if unconf_active:
        unconf_rec = state.get("unconfirmed_calibration") or {}
        unconf_res = unconf_rec.get("residuals") if isinstance(unconf_rec, dict) else []
        unconf_res = unconf_res if isinstance(unconf_res, list) else []
        base_b = residual_band_percent(unconf_res, cold if cold is not None else COLD_BAND_PERCENT)
        extra_assumed = ASSUMED_FULL_EXTRA_BAND_PERCENT if assumed_full else 0
        percent = min(MAX_TOTAL_BAND_PERCENT, max(UNCONFIRMED_LEARNED_MIN_BAND_PERCENT, base_b + extra_assumed))
        band_source = "unconfirmed_repeatability"
        band_n = len([v for v in unconf_res if _finite(v)])
        band_last_ts = unconf_rec.get("last_ts") if isinstance(unconf_rec, dict) else None
        band_calibration = "unconfirmed_repeatability"
    elif assumed_full:
        if n == 0 and calibrated_samples == 0:
            percent = min(MAX_TOTAL_BAND_PERCENT,
                          max(ASSUMED_FULL_COLD_FLOOR_PERCENT, percent + ASSUMED_FULL_COLD_EXTRA_BAND_PERCENT))
        else:
            percent = min(MAX_TOTAL_BAND_PERCENT,
                          max(UNCONFIRMED_LEARNED_MIN_BAND_PERCENT, percent + ASSUMED_FULL_EXTRA_BAND_PERCENT))
    if n == 0 and time_prior:
        # Charged by active time at a typical pace: wider until a tank is measured.
        percent = max(percent, TIME_PRIOR_UNCERTAINTY_PERCENT)
    pooled = mode == "simultaneous" and (
        bool(state.get("setting_model_unseen")) if active_setting_model(state) is not None
        else state.get("calibration_basis") == "robot_pooled" and not state.get("calibration_samples"))
    if pooled:
        # A setting combination without tanks of its own, charged at the
        # robot's scale from its other combinations (benchmark: 25 % keeps the
        # coverage at least 82 % at every tank number with setting changes).
        percent = max(percent, POOLED_COMBINATION_BAND_PERCENT)
    firmware_carried = (
        mode == "simultaneous"
        and state.get("calibration_basis") == "firmware_carried"
        and not state.get("calibration_samples")
    )
    if firmware_carried:
        cap = MAX_TOTAL_BAND_PERCENT if not n else max(percent, MAX_BAND_PERCENT)
        percent = min(cap, max(percent + FIRMWARE_CARRY_EXTRA_BAND_PERCENT, POOLED_COMBINATION_BAND_PERCENT))
    used = state.get("used_ml")
    phase = phase_band_percent(state.get("cycle_phase_undetected_ml"), used,
                               learned_wet_share(state) is not None)
    if state.get("cycle_sequential_estimate") and not phase and not isinstance(state.get("cycle_mode_ml"), dict):
        # A tank started by 5.16.x with an undetected phase and nothing to size it.
        phase = UNDETECTED_PHASE_BAND_PERCENT // 2
    # Intervals at a setting change charged between two rates, or estimated
    # at the known one (5.17.0): their share of the water is uncertain, and a
    # lost interval that could not be estimated adds a fixed margin.
    crossing = crossing_band_percent(state.get("cycle_crossing_spread_ml"), used)
    if state.get("cycle_uncounted_interval"):
        crossing += UNCOUNTED_INTERVAL_BAND_PERCENT
    degraded = DEGRADED_SETTING_BAND_PERCENT if state.get("cycle_degraded_setting") else 0
    tray = TRAY_CLEANING_BAND_PERCENT if state.get("cycle_unmeasured_tray_cleaning") else 0
    extra = phase + crossing + degraded + tray
    total = min(MAX_TOTAL_BAND_PERCENT, percent + extra) if extra else percent
    return {"percent": int(total), "n": band_n, "mode": mode, "last_ts": band_last_ts,
            "source": band_source, "phase_percent": phase,
            "calibration": "robot_pooled" if pooled else band_calibration}


POOLED_COMBINATION_BAND_PERCENT = 25
# Engineering assumption (not a physical measurement): extra band added when a
# learned scale is carried across a routine firmware update until the next tank.
FIRMWARE_CARRY_EXTRA_BAND_PERCENT = 10


def pooled_log_factor(entries: Any) -> float | None:
    """The robot's scale across its setting combinations (5.17.0).

    The median of the accepted tanks' log factors of every banked combination;
    a combination stored with only a learned scalar counts once. Used for a
    combination that has no tanks of its own yet (hierarchy: combination ->
    robot -> class prior).
    """
    values: list[float] = []
    for entry in entries or ():
        if not isinstance(entry, dict):
            continue
        window = entry.get("calibration_log_factors")
        logs = [float(v) for v in window if _finite(v)] if isinstance(window, list) else []
        if logs:
            values.extend(logs[-CALIBRATION_WINDOW:])
        elif _positive(entry.get("calibration_factor")) and (entry.get("calibration_samples") or 0) > 0:
            values.append(math.log(float(entry["calibration_factor"])))
    return median(values) if values else None


# --- 5.17.0: one effect per setting value, shared by all combinations ---
#
# The scale of a run is exp(base + sum of the effects of the setting values it
# used). Each tank emptied after a full refill is one equation:
#
#   target ml = fixed ml + sum over groups g of raw_g x exp(base + sum effects of g)
#
# where a group is the uncalibrated water charged under one set of setting
# values (a change in the middle of a tank makes a second group) and fixed is
# water the scale never touches (a measured volume, a profile dose, the other
# mode's water). The model is fitted by Gauss-Newton with a ridge penalty: the
# base almost free, each effect pulled towards its structural prior (0 for most
# settings, see effect_prior). A new combination of known values is therefore
# predicted from the robot's own tanks, and an unseen value starts at the
# robot's scale times its structural prior instead of the uncalibrated prior.
# Selected on tests/test_estimation_benchmark.py (factor variant, seeds 7, 11
# and 23): ridge 0.5 / 0.05, six iterations, sixteen tanks.

SETTING_SAMPLE_WINDOW = 16
SETTING_EFFECT_RIDGE = 0.5
SETTING_BASE_RIDGE = 0.05
SETTING_FIT_ITERATIONS = 6
MAX_SETTING_FEATURES = 24
MAX_SETTING_GROUPS = 12
# A robot upgraded from 5.16.x keeps the scale it learned from its earlier
# tanks until the model has this many tanks of its own: a model of one new tank
# would otherwise replace the median of up to eight. On the owner's Roborock
# S8 MaxV Ultra (five real tanks, upgrade replayed before each of them) the
# first tank after the upgrade missed by 12.8 % on average with the model of
# one tank and 9.4 % with the learned scale.
SETTING_UPGRADE_TANKS = 3
_LOG_MIN_FACTOR = math.log(MIN_FACTOR)
_LOG_MAX_FACTOR = math.log(MAX_FACTOR)
_IGNORED_VALUES = frozenset({"unknown", "unavailable", "none", "null", ""})

# Structural priors for settings that are not already part of the rate. The
# scale multiplies the whole run (floor and dock washes), so a prior is the
# floor effect diluted by the washes' share: each extra mopping pass about
# +30 % (a second pass over the same floor; the dock washes do not double), a
# deep/intensive route about 1.2x and a quick route about 0.9x (half, in log
# terms, of the catalogue's per-route rate ratios 9/6 and 4/6 ml/m2 measured on
# the owner's Roborock S8 MaxV Ultra). The mop route as the rate signal
# (mop_mode) is already in the rate and has no prior here. Tanks with that value
# replace the prior as soon as they are measured; larger priors made the
# benchmark worse because the floor share differs between robots.
_PASSES_SETTINGS = frozenset({"passes", "clean_passes", "cleaning_cycles", "clean_count"})
_ROUTE_SETTINGS = frozenset({"route", "cleaning_route", "custom_mopping_route"})
PASSES_EXTRA_PER_PASS = 0.3
ROUTE_PRIORS = (("deep_plus", 1.3), ("deep+", 1.3), ("intensive", 1.2), ("deep", 1.2),
                ("quick", 0.9), ("fast", 0.9))


def setting_features(settings: dict[str, Any] | None) -> list[str]:
    """Stable "name=value" features of the water-relevant settings of a run.

    A setting the integration does not report (None, unknown, unavailable) is
    left out, never guessed.
    """
    out = []
    for name, value in sorted((settings or {}).items()):
        if value is None or isinstance(value, (dict, list)):
            continue
        text = (str(value).strip().lower() if not isinstance(value, bool) else ("on" if value else "off"))
        if text not in _IGNORED_VALUES:
            out.append(f"{name}={text}"[:80])
    return out[:MAX_SETTING_FEATURES]


def effect_prior(feature: str) -> float:
    """The structural prior of one setting value's effect, as a log scale."""
    name, _, value = str(feature).partition("=")
    if name in _PASSES_SETTINGS:
        match = re.search(r"\d+(?:\.\d+)?", value)
        passes = float(match.group()) if match else None
        if passes is not None and passes.is_integer() and 1 <= passes <= 9:
            return round(math.log(1 + PASSES_EXTRA_PER_PASS * (min(int(passes), 3) - 1)), 6)
        return 0.0
    if name in _ROUTE_SETTINGS:
        for word, factor in ROUTE_PRIORS:
            if word in value:
                return round(math.log(factor), 6)
    return 0.0


def prior_log_factor(features: list[str]) -> float:
    """The structural prior of a run's settings together (log scale)."""
    return sum(effect_prior(feature) for feature in features or [])


def _solve(matrix: list[list[float]], vector: list[float]) -> list[float]:
    n = len(vector)
    rows = [row[:] + [vector[i]] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(rows[r][col]))
        rows[col], rows[pivot] = rows[pivot], rows[col]
        if abs(rows[col][col]) < 1e-12:
            continue
        for r in range(n):
            if r != col:
                f = rows[r][col] / rows[col][col]
                for k in range(col, n + 1):
                    rows[r][k] -= f * rows[col][k]
    return [rows[i][n] / rows[i][i] if abs(rows[i][i]) > 1e-12 else 0.0 for i in range(n)]


def _usable_sample(sample: Any) -> dict[str, Any] | None:
    """A stored tank in the model's form, or None when it is malformed."""
    if not isinstance(sample, dict) or not _finite(sample.get("target")) or sample["target"] <= 0:
        return None
    groups = []
    for group in sample.get("groups") or []:
        if (isinstance(group, (list, tuple)) and len(group) == 2 and isinstance(group[0], (list, tuple))
                and _finite(group[1]) and group[1] > 0):
            groups.append(([str(f) for f in group[0]][:MAX_SETTING_FEATURES], float(group[1])))
    fixed = float(sample["fixed"]) if _finite(sample.get("fixed")) and sample["fixed"] > 0 else 0.0
    if not groups or fixed >= float(sample["target"]):
        return None
    return {"target": float(sample["target"]), "fixed": fixed, "groups": groups[:MAX_SETTING_GROUPS]}


def setting_sample(target_ml: Any, cycle: Any, ts: Any = None) -> dict[str, Any] | None:
    """One tank's equation from its water by setting group (cycle_setting_ml)."""
    if not isinstance(cycle, dict) or cycle.get("void") or not _finite(target_ml) or target_ml <= 0:
        return None
    groups = []
    for key, raw in sorted((cycle.get("groups") or {}).items(), key=lambda item: -float(item[1] or 0)):
        if _finite(raw) and raw > 0:
            groups.append([[f for f in str(key).split("|") if f], round(float(raw), 3)])
    fixed = float(cycle["fixed"]) if _finite(cycle.get("fixed")) and cycle["fixed"] > 0 else 0.0
    # More combinations than the model keeps per tank: the smallest ones count
    # at the uncalibrated scale.
    fixed += sum(raw for _, raw in groups[MAX_SETTING_GROUPS:])
    sample = {"ts": ts, "target": round(float(target_ml), 2), "fixed": round(fixed, 2),
              "groups": groups[:MAX_SETTING_GROUPS]}
    usable = _usable_sample(sample)
    if usable is None:
        return None
    raw_total = sum(raw for _, raw in usable["groups"])
    scale = (usable["target"] - usable["fixed"]) / raw_total
    # A tank that needs a scale outside the calibration's limits is not this
    # robot's water use (a refill nobody reported, a tank lifted mid-run).
    if not MIN_FACTOR <= scale <= MAX_FACTOR:
        return None
    return sample


def fit_setting_model(samples: Any) -> dict[str, Any] | None:
    """Fit the base and per-setting-value effects; None without a usable tank."""
    usable = [s for s in (_usable_sample(item) for item in (samples or [])[-SETTING_SAMPLE_WINDOW:]) if s]
    if not usable:
        return None
    keys = sorted({f for s in usable for group, _ in s["groups"] for f in group})[:MAX_SETTING_FEATURES]
    index = {key: i + 1 for i, key in enumerate(keys)}
    size = len(keys) + 1
    prior = [0.0] + [effect_prior(key) for key in keys]
    theta = list(prior)
    for _ in range(SETTING_FIT_ITERATIONS):
        matrix = [[0.0] * size for _ in range(size)]
        vector = [0.0] * size
        for sample in usable:
            parts = []
            for group, raw in sample["groups"]:
                log_scale = theta[0] + sum(theta[index[f]] for f in group if f in index)
                parts.append((group, raw * math.exp(min(_LOG_MAX_FACTOR, max(_LOG_MIN_FACTOR, log_scale)))))
            predicted = sample["fixed"] + sum(value for _, value in parts)
            x = [0.0] * size
            for group, value in parts:
                x[0] += value / predicted
                for f in group:
                    if f in index:
                        x[index[f]] += value / predicted
            residual = math.log(sample["target"]) - math.log(predicted)
            for i in range(size):
                if x[i]:
                    vector[i] += x[i] * residual
                    for j in range(size):
                        matrix[i][j] += x[i] * x[j]
        for i in range(size):
            ridge = SETTING_BASE_RIDGE if i == 0 else SETTING_EFFECT_RIDGE
            matrix[i][i] += ridge
            vector[i] -= ridge * (theta[i] - prior[i])
        step = _solve(matrix, vector)
        theta = [min(_LOG_MAX_FACTOR, max(_LOG_MIN_FACTOR, t + d)) for t, d in zip(theta, step)]
        if max(abs(d) for d in step) < 1e-6:
            break
    return {"base": round(theta[0], 6), "effects": {key: round(theta[index[key]], 6) for key in keys},
            "samples": len(usable)}


def active_setting_model(state: dict[str, Any]) -> dict[str, Any] | None:
    """The setting model once it may replace the scale learned before 5.17."""
    model = state.get("setting_model") if isinstance(state, dict) else None
    if not isinstance(model, dict):
        return None
    legacy = state.get("setting_legacy_tanks")
    legacy = int(legacy) if isinstance(legacy, int) and not isinstance(legacy, bool) and legacy > 0 else 0
    samples = model.get("samples")
    samples = int(samples) if isinstance(samples, int) and not isinstance(samples, bool) else 0
    return model if samples >= legacy else None


def setting_log_factor(model: dict[str, Any] | None, features: list[str]) -> tuple[float | None, bool]:
    """The log scale for a run with these settings, and whether all were seen.

    A setting value no tank has measured yet counts with its structural prior.
    """
    if not isinstance(model, dict) or not _finite(model.get("base")):
        return None, False
    effects = model.get("effects") if isinstance(model.get("effects"), dict) else {}
    value = float(model["base"])
    seen = True
    for feature in features or []:
        if _finite(effects.get(feature)):
            value += float(effects[feature])
        else:
            value += effect_prior(feature)
            seen = False
    return min(_LOG_MAX_FACTOR, max(_LOG_MIN_FACTOR, value)), seen


def has_learned_calibration(state: dict[str, Any]) -> bool:
    """True when a robot already learned a correction factor (confirmed, automatic,
    setting model, or sequential). Used to freeze base rates across catalog updates."""
    if not isinstance(state, dict):
        return False
    if int(state.get("calibration_samples") or 0) > 0:
        return True
    if state.get("calibration_basis") in {"robot_pooled", "firmware_carried"} and _positive(state.get("calibration_factor")):
        return True
    if unconfirmed_factor(state) is not None:
        return True
    if active_setting_model(state) is not None:
        return True
    if sequential_factor(state) is not None:
        return True
    return False


def _legacy_518_base_snapshot(device: dict[str, Any]) -> dict[str, Any]:
    """The 5.18.0 class/generic prior rates used before catalog web rates existed."""
    system = device.get("mop_system")
    system = system if system in CLASS_PRIORS else "unknown"
    prior = CLASS_PRIORS[system]
    basis = "class_prior" if system != "unknown" else "generic_prior"
    return {
        "usage_ml_per_m2": dict(prior["usage_ml_per_m2"]),
        "wash_volume_ml": prior["wash_volume_ml"],
        "intensity_factor": dict(prior["intensity_factor"]),
        "rate_signal": prior["rate_signal"],
        "estimate_basis": basis,
        "uncertainty_percent": BASIS_UNCERTAINTY_PERCENT[basis],
        "profile_key": device.get("profile_key"),
    }


def _legacy_518_generic_prior_snapshot(device: dict[str, Any]) -> dict[str, Any]:
    """Exact v5.18.0 generic_prior rates for robots that matched no profile in v5.18.0."""
    prior = CLASS_PRIORS["unknown"]
    return {
        "usage_ml_per_m2": {k: float(v) for k, v in prior["usage_ml_per_m2"].items()},
        "usage_ml_per_active_minute": {},
        "wash_volume_ml": float(prior["wash_volume_ml"]),
        "intensity_factor": dict(prior["intensity_factor"]),
        "rate_signal": prior["rate_signal"],
        "estimate_basis": "generic_prior",
        "uncertainty_percent": BASIS_UNCERTAINTY_PERCENT["generic_prior"],
        "mop_system": "unknown",
        "profile_key": device.get("profile_key"),
    }


def apply_learned_base_rate_guard(device: dict[str, Any], state: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Preserve a learned robot's base rates across catalog rate updates.

    Returns ``(effective_device, snapshot_created)``. Never touches user rates,
    physical sensors, or ``consumption_calibration``. Never recalculates twice:
    once ``state['learned_base_rates']`` is stored, subsequent updates reuse it
    even if ``profile_key`` changes across catalog updates.
    """
    if (
        not isinstance(device, dict)
        or not isinstance(state, dict)
        or device.get("water_volume_sensor")
        or device.get("consumption_calibration")
    ):
        return device, False
    snapshot = state.get("learned_base_rates")
    # K1: a deliberate user profile lock change must take effect like in v5.18.0
    # instead of being blocked by a snapshot from the previous profile.
    if device.get("profile_locked") or device.get("profile_source") == "locked_override":
        if isinstance(snapshot, dict) and snapshot.get("profile_key") != device.get("profile_key"):
            return device, False
        if not isinstance(snapshot, dict) and state.get("accounting_calibration_context"):
            return device, False
    evidence = device.get("accounting_evidence")
    # K1: when a user configured a custom floor rate (not wash_volume_ml) on a
    # robot that matched no profile in v5.18.0, preserve the v5.18.0 generic
    # wash volume (120 ml) across post-5.18 catalog additions.
    if evidence in {"user_calibration", "explicit_user_configuration"}:
        if (
            device.get("matched_via_post_518_catalog") is True
            and not device.get("_wash_volume_authored")
            and has_learned_calibration(state)
        ):
            guarded = dict(device)
            if isinstance(snapshot, dict) and "wash_volume_ml" in snapshot:
                prior_wash = snapshot.get("wash_volume_ml")
            elif device.get("integration_adapter") == "dreame_vacuum":
                prior_wash = None
            else:
                prior_wash = float(CLASS_PRIORS["unknown"]["wash_volume_ml"])
            guarded["wash_volume_ml"] = float(prior_wash) if prior_wash is not None else None
            return guarded, False
        return device, False
    if evidence != LABELED_ESTIMATE:
        return device, False
    created = False
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("usage_ml_per_m2"), dict):
        if not has_learned_calibration(state):
            return device, False
        if device.get("matched_via_post_518_catalog") is True:
            # Robot matched no catalog profile in v5.18.0, so its calibration_factor
            # was learned on generic_prior (7.0 ml/m2, wash 120 ml, band 65%).
            snapshot = _legacy_518_generic_prior_snapshot(device)
        elif isinstance(device.get("pre_community_base_rates"), dict):
            # Preserve the pre-community rate so a robot learned before an approved
            # community aggregate shipped never shifts its base rate on upgrade.
            pre = device["pre_community_base_rates"]
            snapshot = {
                "usage_ml_per_m2": {k: float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v
                                    for k, v in (pre.get("usage_ml_per_m2") or {}).items()},
                "usage_ml_per_active_minute": dict(pre.get("usage_ml_per_active_minute") or {}),
                "wash_volume_ml": float(pre["wash_volume_ml"]) if isinstance(pre.get("wash_volume_ml"), (int, float)) and not isinstance(pre.get("wash_volume_ml"), bool) else pre.get("wash_volume_ml"),
                "intensity_factor": dict(pre.get("intensity_factor") or _INTENSITY_FACTOR),
                "rate_signal": pre.get("rate_signal") or "mop_mode",
                "estimate_basis": pre.get("estimate_basis"),
                "uncertainty_percent": pre.get("uncertainty_percent"),
                "mop_system": pre.get("mop_system"),
                "profile_key": pre.get("profile_key"),
            }
        else:
            basis = device.get("estimate_basis")
            # Always preserve the device's current rates on first snapshot so existing
            # explicit estimates (e.g. owner_device on S8 MaxV Ultra) are never downgraded
            # to class_prior during an upgrade.
            snapshot = {
                "usage_ml_per_m2": {k: float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v
                                    for k, v in (device.get("usage_ml_per_m2") or {}).items()},
                "usage_ml_per_active_minute": dict(device.get("usage_ml_per_active_minute") or {}),
                "wash_volume_ml": float(device["wash_volume_ml"]) if isinstance(device.get("wash_volume_ml"), (int, float)) and not isinstance(device.get("wash_volume_ml"), bool) else device.get("wash_volume_ml"),
                "intensity_factor": dict(device.get("intensity_factor") or _INTENSITY_FACTOR),
                "community_setting_rates": dict(device.get("community_setting_rates") or {}),
                "rate_signal": device.get("rate_signal") or "mop_mode",
                "estimate_basis": basis,
                "uncertainty_percent": device.get("uncertainty_percent") or (BASIS_UNCERTAINTY_PERCENT[basis] if basis in BASIS_UNCERTAINTY_PERCENT else None),
                "mop_system": device.get("mop_system"),
                "profile_key": device.get("profile_key"),
            }
        created = True
    guarded = dict(device)
    guarded["usage_ml_per_m2"] = dict(snapshot["usage_ml_per_m2"])
    guarded["community_setting_rates"] = dict(snapshot.get("community_setting_rates") or {})
    if isinstance(snapshot.get("usage_ml_per_active_minute"), dict) and snapshot["usage_ml_per_active_minute"]:
        guarded["usage_ml_per_active_minute"] = dict(snapshot["usage_ml_per_active_minute"])
    if snapshot.get("wash_volume_ml") is not None:
        guarded["wash_volume_ml"] = snapshot["wash_volume_ml"]
    elif "wash_volume_ml" in snapshot:
        guarded["wash_volume_ml"] = None
    if isinstance(snapshot.get("intensity_factor"), dict):
        guarded["intensity_factor"] = dict(snapshot["intensity_factor"])
    if snapshot.get("rate_signal"):
        guarded["rate_signal"] = snapshot["rate_signal"]
    if snapshot.get("estimate_basis") in ESTIMATE_BASES:
        guarded["estimate_basis"] = snapshot["estimate_basis"]
    if snapshot.get("uncertainty_percent") is not None:
        guarded["uncertainty_percent"] = snapshot["uncertainty_percent"]
    if snapshot.get("mop_system") is not None:
        guarded["mop_system"] = snapshot["mop_system"]
    return guarded, created


# --- Package G (5.19.0): assumed-full continuation & repeatability learning ---
#
# When a dock clears a confirmed exact empty-tank alarm (dock_cleared) without
# user confirmation, counting continues as an explicit assumption with a wider
# band. Unconfirmed empty-to-empty cycles stay strictly separate from confirmed
# user calibration keys and teach a scale after 3 consecutive agreeing cycles
# within the starting basis plausibility range. Cycles outside that starting
# range (or shifting by >= OUTLIER_LOG_RATIO after learning) still inside
# MIN_FACTOR..MAX_FACTOR require 5 consecutive agreeing cycles instead of being
# blocked forever.

UNCONFIRMED_MIN_AGREEING_CYCLES = 3
UNCONFIRMED_OUT_OF_BAND_MIN_AGREEING_CYCLES = 5
UNCONFIRMED_AGREE_LOG_RATIO = math.log(1.25)
# A single partial refill produces a larger observed factor (less water drawn
# than nominal capacity); a single unreported mid-cycle top-up produces a
# smaller observed factor (more water drawn). Hold either single shift until a
# second consecutive cycle agrees so neither corrupts a learned scale.
UNCONFIRMED_UPWARD_HOLD_LOG_RATIO = math.log(1.15)
UNCONFIRMED_SHIFT_HOLD_LOG_RATIO = UNCONFIRMED_UPWARD_HOLD_LOG_RATIO
UNCONFIRMED_PLAUSIBLE_MARGIN = 1.25
ASSUMED_FULL_EXTRA_BAND_PERCENT = 15
ASSUMED_FULL_COLD_EXTRA_BAND_PERCENT = 25
ASSUMED_FULL_COLD_FLOOR_PERCENT = 55
UNCONFIRMED_LEARNED_MIN_BAND_PERCENT = 25
RELATIVE_EMPTY_MIN_USED = 50.0


def is_assumed_full_after_empty(state: Any) -> bool:
    """True when the current cycle assumed full after a cleared exact empty alarm."""
    return bool(
        isinstance(state, dict)
        and state.get("cycle_assumed_full_after_empty") is True
        and state.get("cycle_full_confirmed") is not True
        and state.get("last_reset_source") == "dock_cleared"
    )


def unconfirmed_plausible_bounds(basis: Any, uncertainty: Any = None) -> tuple[float, float]:
    """Plausible factor range relative to the starting basis band.

    Floored at 1.75x so genuinely miscalibrated robots across 0.65x..1.5x (plus
    normal cycle noise) can still converge even on tighter owner_device bases.
    """
    ratio = max(1.75, (1.0 + band_fraction(basis, uncertainty)) * UNCONFIRMED_PLAUSIBLE_MARGIN)
    return max(MIN_FACTOR, 1.0 / ratio), min(MAX_FACTOR, ratio)


def unconfirmed_factor(state: Any) -> float | None:
    """Learned repeatability factor from unconfirmed empty-to-empty cycles, if ready."""
    rec = state.get("unconfirmed_calibration") if isinstance(state, dict) else None
    if not isinstance(rec, dict):
        return None
    logs = rec.get("log_factors")
    if not isinstance(logs, list):
        return None
    valid = [float(v) for v in logs if _finite(v)]
    if len(valid) < UNCONFIRMED_MIN_AGREEING_CYCLES:
        return None
    factor = math.exp(median(valid[-CALIBRATION_WINDOW:]))
    return round(min(MAX_FACTOR, max(MIN_FACTOR, factor)), 4)


def _append_agreeing(seq: list[float], log_obs: float) -> list[float]:
    """Append log_obs and keep the longest agreeing trailing suffix."""
    cand = [*seq, log_obs]
    while len(cand) > 1 and max(cand) - min(cand) > UNCONFIRMED_AGREE_LOG_RATIO:
        cand = cand[1:]
    return cand


def update_unconfirmed_calibration(
    record: Any,
    observed_factor: float,
    *,
    predicted_ml: float,
    target_ml: float,
    basis: Any,
    uncertainty: Any = None,
    ts: int = 0,
) -> tuple[dict[str, Any], bool, str]:
    """Update isolated repeatability calibration from one empty-to-empty cycle.

    Overshoot above nominal capacity is NOT rejected on its own: consecutive
    agreeing cycles distinguish a genuinely overestimated rate from a single
    unreported mid-cycle top-up. Factors outside the starting plausible range
    (or shifting by >= OUTLIER_LOG_RATIO after learning) still inside
    MIN_FACTOR..MAX_FACTOR are collected separately and accepted after
    UNCONFIRMED_OUT_OF_BAND_MIN_AGREEING_CYCLES consecutive agreeing cycles.
    Never touches user-confirmed calibration keys.
    Returns (updated_record, accepted, reason).
    """
    src = record if isinstance(record, dict) else {}
    candidates = [float(v) for v in (src.get("candidates") or []) if _finite(v)]
    oob_candidates = [float(v) for v in (src.get("out_of_band_candidates") or []) if _finite(v)]
    log_factors = [float(v) for v in (src.get("log_factors") or []) if _finite(v)][-CALIBRATION_WINDOW:]
    residuals = [float(v) for v in (src.get("residuals") or []) if _finite(v)][-RESIDUAL_WINDOW:]
    held_high = float(src["held_high"]) if _finite(src.get("held_high")) else None
    held_low = float(src["held_low"]) if _finite(src.get("held_low")) else None
    last_ts = int(ts) if ts else src.get("last_ts")

    def _pack(accepted_val: bool, reason_val: str) -> tuple[dict[str, Any], bool, str]:
        factor_val = round(math.exp(median(log_factors)), 4) if len(log_factors) >= UNCONFIRMED_MIN_AGREEING_CYCLES else None
        out = {
            "candidates": [round(v, 6) for v in candidates[-UNCONFIRMED_MIN_AGREEING_CYCLES:]],
            "out_of_band_candidates": [round(v, 6) for v in oob_candidates[-UNCONFIRMED_OUT_OF_BAND_MIN_AGREEING_CYCLES:]],
            "log_factors": [round(v, 6) for v in log_factors[-CALIBRATION_WINDOW:]],
            "residuals": [round(v, 2) for v in residuals[-RESIDUAL_WINDOW:]],
            "held_high": round(held_high, 6) if held_high is not None else None,
            "held_low": round(held_low, 6) if held_low is not None else None,
            "last_ts": last_ts,
            "factor": factor_val,
            "samples": len(log_factors),
        }
        return out, accepted_val, reason_val

    if not _positive(observed_factor) or not MIN_FACTOR <= observed_factor <= MAX_FACTOR:
        if len(log_factors) >= UNCONFIRMED_MIN_AGREEING_CYCLES and _positive(predicted_ml) and _positive(target_ml):
            residuals = (residuals + [(predicted_ml - target_ml) / target_ml * 100.0])[-RESIDUAL_WINDOW:]
        candidates = []
        oob_candidates = []
        held_high = None
        held_low = None
        return _pack(False, "unconfirmed_repeatability_out_of_band")

    lo_f, hi_f = unconfirmed_plausible_bounds(basis, uncertainty)
    in_band = lo_f <= observed_factor <= hi_f
    log_obs = math.log(observed_factor)

    if len(log_factors) < UNCONFIRMED_MIN_AGREEING_CYCLES:
        if in_band:
            candidates = _append_agreeing(candidates, log_obs)
            if len(candidates) >= UNCONFIRMED_MIN_AGREEING_CYCLES:
                log_factors = list(candidates)[-CALIBRATION_WINDOW:]
                candidates = []
                oob_candidates = []
                return _pack(True, "unconfirmed_repeatability_learned")
            if oob_candidates:
                oob_candidates = _append_agreeing(oob_candidates, log_obs)
                if not any(not (lo_f <= math.exp(v) <= hi_f) for v in oob_candidates):
                    oob_candidates = []
                elif len(oob_candidates) >= UNCONFIRMED_OUT_OF_BAND_MIN_AGREEING_CYCLES:
                    log_factors = list(oob_candidates)[-CALIBRATION_WINDOW:]
                    candidates = []
                    oob_candidates = []
                    return _pack(True, "unconfirmed_repeatability_learned")
            return _pack(False, "unconfirmed_repeatability_pending")
        seed = oob_candidates if oob_candidates else candidates
        oob_candidates = _append_agreeing(seed, log_obs)
        candidates = []
        if len(oob_candidates) >= UNCONFIRMED_OUT_OF_BAND_MIN_AGREEING_CYCLES:
            log_factors = list(oob_candidates)[-CALIBRATION_WINDOW:]
            oob_candidates = []
            return _pack(True, "unconfirmed_repeatability_learned")
        return _pack(False, "unconfirmed_repeatability_out_of_band")

    # Already learned: record prequential error even if a shift is held
    # so the displayed band widens honestly whenever partial refills or top-ups occur.
    if _positive(predicted_ml) and _positive(target_ml):
        residuals = (residuals + [(predicted_ml - target_ml) / target_ml * 100.0])[-RESIDUAL_WINDOW:]

    cur_med = median(log_factors)
    diff = log_obs - cur_med

    def _needs_extra_evidence(v: float) -> bool:
        return not (lo_f <= math.exp(v) <= hi_f) or abs(v - cur_med) >= OUTLIER_LOG_RATIO

    if abs(diff) >= OUTLIER_LOG_RATIO:
        seed = (
            oob_candidates
            if oob_candidates
            else ([held_high] if diff > 0 and held_high is not None else ([held_low] if diff < 0 and held_low is not None else []))
        )
        oob_candidates = _append_agreeing(seed, log_obs)
        held_high = None
        held_low = None
        if len(oob_candidates) >= UNCONFIRMED_OUT_OF_BAND_MIN_AGREEING_CYCLES:
            log_factors = list(oob_candidates)[-CALIBRATION_WINDOW:]
            oob_candidates = []
            return _pack(True, "unconfirmed_repeatability_confirmed_shift")
        return _pack(False, "unconfirmed_repeatability_outlier")
    if diff > UNCONFIRMED_SHIFT_HOLD_LOG_RATIO:
        held_low = None
        if not in_band:
            seed = oob_candidates if oob_candidates else ([held_high] if held_high is not None else [])
            oob_candidates = _append_agreeing(seed, log_obs)
            held_high = None
            if len(oob_candidates) >= UNCONFIRMED_OUT_OF_BAND_MIN_AGREEING_CYCLES:
                log_factors = list(oob_candidates)[-CALIBRATION_WINDOW:]
                oob_candidates = []
                return _pack(True, "unconfirmed_repeatability_confirmed_shift")
            return _pack(False, "unconfirmed_repeatability_out_of_band")
        if oob_candidates:
            oob_candidates = _append_agreeing(oob_candidates, log_obs)
            if not any(_needs_extra_evidence(v) for v in oob_candidates):
                oob_candidates = []
            elif len(oob_candidates) >= UNCONFIRMED_OUT_OF_BAND_MIN_AGREEING_CYCLES:
                log_factors = list(oob_candidates)[-CALIBRATION_WINDOW:]
                held_high = None
                oob_candidates = []
                return _pack(True, "unconfirmed_repeatability_confirmed_shift")
            else:
                held_high = log_obs
                return _pack(False, "unconfirmed_repeatability_held_partial")
        if held_high is not None and abs(log_obs - held_high) <= UNCONFIRMED_AGREE_LOG_RATIO:
            log_factors = (log_factors + [held_high, log_obs])[-CALIBRATION_WINDOW:]
            held_high = None
            return _pack(True, "unconfirmed_repeatability_confirmed_shift")
        held_high = log_obs
        return _pack(False, "unconfirmed_repeatability_held_partial")
    if diff < -UNCONFIRMED_SHIFT_HOLD_LOG_RATIO:
        held_high = None
        if not in_band:
            seed = oob_candidates if oob_candidates else ([held_low] if held_low is not None else [])
            oob_candidates = _append_agreeing(seed, log_obs)
            held_low = None
            if len(oob_candidates) >= UNCONFIRMED_OUT_OF_BAND_MIN_AGREEING_CYCLES:
                log_factors = list(oob_candidates)[-CALIBRATION_WINDOW:]
                oob_candidates = []
                return _pack(True, "unconfirmed_repeatability_confirmed_shift")
            return _pack(False, "unconfirmed_repeatability_out_of_band")
        if oob_candidates:
            oob_candidates = _append_agreeing(oob_candidates, log_obs)
            if not any(_needs_extra_evidence(v) for v in oob_candidates):
                oob_candidates = []
            elif len(oob_candidates) >= UNCONFIRMED_OUT_OF_BAND_MIN_AGREEING_CYCLES:
                log_factors = list(oob_candidates)[-CALIBRATION_WINDOW:]
                held_low = None
                oob_candidates = []
                return _pack(True, "unconfirmed_repeatability_confirmed_shift")
            else:
                held_low = log_obs
                return _pack(False, "unconfirmed_repeatability_held_topup")
        if held_low is not None and abs(log_obs - held_low) <= UNCONFIRMED_AGREE_LOG_RATIO:
            log_factors = (log_factors + [held_low, log_obs])[-CALIBRATION_WINDOW:]
            held_low = None
            return _pack(True, "unconfirmed_repeatability_confirmed_shift")
        held_low = log_obs
        return _pack(False, "unconfirmed_repeatability_held_topup")

    held_high = None
    held_low = None
    oob_candidates = []
    log_factors = (log_factors + [log_obs])[-CALIBRATION_WINDOW:]
    return _pack(True, "unconfirmed_repeatability_learned")


def relative_empty_target(state: Any) -> float | None:
    """Dimensionless median empty-to-empty usage for unknown-capacity robots (never guesses ml)."""
    rec = state.get("relative_empty_calibration") if isinstance(state, dict) else None
    if not isinstance(rec, dict):
        return None
    logs = rec.get("log_targets")
    if not isinstance(logs, list):
        return None
    valid = [float(v) for v in logs if _finite(v)]
    if len(valid) < UNCONFIRMED_MIN_AGREEING_CYCLES:
        return None
    target = math.exp(median(valid[-CALIBRATION_WINDOW:]))
    return round(target, 2) if _positive(target) else None


def relative_empty_band_percent(state: Any, *, assumed_full: bool = False) -> int:
    """Uncertainty band (%) for dimensionless percentage-only mode."""
    rec = state.get("relative_empty_calibration") if isinstance(state, dict) else None
    residuals = rec.get("residuals") if isinstance(rec, dict) and isinstance(rec.get("residuals"), list) else []
    base = residual_band_percent(residuals, COLD_BAND_PERCENT)
    extra = ASSUMED_FULL_EXTRA_BAND_PERCENT if assumed_full else 0
    return int(min(MAX_TOTAL_BAND_PERCENT, max(UNCONFIRMED_LEARNED_MIN_BAND_PERCENT, base + extra)))


def update_relative_empty_calibration(
    record: Any,
    used_units: float,
    *,
    ts: int = 0,
) -> tuple[dict[str, Any], bool, str]:
    """Track agreeing empty-to-empty cycle totals to show % without guessing ml capacity."""
    src = record if isinstance(record, dict) else {}
    candidates = [float(v) for v in (src.get("candidates") or []) if _finite(v)]
    log_targets = [float(v) for v in (src.get("log_targets") or []) if _finite(v)][-CALIBRATION_WINDOW:]
    residuals = [float(v) for v in (src.get("residuals") or []) if _finite(v)][-RESIDUAL_WINDOW:]
    held_low = float(src["held_low"]) if _finite(src.get("held_low")) else None
    last_ts = int(ts) if ts else src.get("last_ts")

    def _pack(accepted_val: bool, reason_val: str) -> tuple[dict[str, Any], bool, str]:
        target_val = round(math.exp(median(log_targets)), 2) if len(log_targets) >= UNCONFIRMED_MIN_AGREEING_CYCLES else None
        out = {
            "candidates": [round(v, 6) for v in candidates[-UNCONFIRMED_MIN_AGREEING_CYCLES:]],
            "log_targets": [round(v, 6) for v in log_targets[-CALIBRATION_WINDOW:]],
            "residuals": [round(v, 2) for v in residuals[-RESIDUAL_WINDOW:]],
            "held_low": round(held_low, 6) if held_low is not None else None,
            "last_ts": last_ts,
            "target_units": target_val,
            "samples": len(log_targets),
        }
        return out, accepted_val, reason_val

    if not _positive(used_units) or used_units < RELATIVE_EMPTY_MIN_USED:
        return _pack(False, "relative_empty_too_small")

    log_u = math.log(used_units)
    if len(log_targets) < UNCONFIRMED_MIN_AGREEING_CYCLES:
        cand = candidates + [log_u]
        if max(cand) - min(cand) <= UNCONFIRMED_AGREE_LOG_RATIO:
            candidates = cand
        else:
            candidates = [log_u]
        if len(candidates) >= UNCONFIRMED_MIN_AGREEING_CYCLES:
            log_targets = list(candidates)[-CALIBRATION_WINDOW:]
            candidates = []
            return _pack(True, "relative_empty_learned")
        return _pack(False, "relative_empty_pending")

    cur_med = median(log_targets)
    cur_target = math.exp(cur_med)
    residuals = (residuals + [(cur_target - used_units) / used_units * 100.0])[-RESIDUAL_WINDOW:]
    diff = log_u - cur_med
    if abs(diff) >= OUTLIER_LOG_RATIO:
        held_low = None
        return _pack(False, "relative_empty_outlier")
    # Single partial refill gives SMALLER used_units: hold until confirmed by a second cycle.
    if diff < -UNCONFIRMED_UPWARD_HOLD_LOG_RATIO:
        if held_low is not None and abs(log_u - held_low) <= UNCONFIRMED_AGREE_LOG_RATIO:
            log_targets = (log_targets + [held_low, log_u])[-CALIBRATION_WINDOW:]
            held_low = None
            return _pack(True, "relative_empty_confirmed_shift")
        held_low = log_u
        return _pack(False, "relative_empty_held_partial")

    held_low = None
    log_targets = (log_targets + [log_u])[-CALIBRATION_WINDOW:]
    return _pack(True, "relative_empty_learned")
