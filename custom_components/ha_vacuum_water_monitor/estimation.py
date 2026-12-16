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
        return {
            "estimate_basis": basis,
            "mop_system": mop_system or "unknown",
            "rate_signal": explicit.get("rate_signal", "mop_mode"),
            "usage_ml_per_m2": dict(explicit["usage_ml_per_m2"]),
            "intensity_factor": dict(explicit.get("intensity_factor") or _INTENSITY_FACTOR),
            "wash_volume_ml": explicit.get("wash_volume_ml"),
            "uncertainty_percent": BASIS_UNCERTAINTY_PERCENT[basis],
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
) -> tuple[list[float], float, bool, str | None, float | None]:
    """Add one tank's observed total factor.

    Returns the window, the learned factor, whether the tank was accepted, the
    reason, and the log factor now waiting for confirmation (if any).
    """
    window = [float(v) for v in log_factors][-CALIBRATION_WINDOW:]
    current = math.exp(median(window)) if window else 1.0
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
    center = median(window) if window else 0.0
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
