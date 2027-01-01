"""Model catalog as the card shows it, served on request (5.16.0).

Until 5.15.0 this list was generated into the card file (about 440 KB). The
card now asks for the entries of the robots it shows when it loads, and for
the whole list only when the model database is opened. Model recognition
stays in profiles.resolve_profile; the card never guesses a model itself.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any, Iterable

from . import profiles

BASIS_LABELS = {
    "fleet_posterior": "Learned from calibrated devices of this model",
    "owner_device": "Owner-device estimate; physical volume not independently measured",
    "manufacturer_declared": "Manufacturer-declared quantity",
    "review_measured": "Independent review measurement",
    "family_transfer": "Transferred from a closely related model",
    "community_aggregate": "Aggregated from community-calibrated robots",
    "class_prior": "Typical for this mop system; calibrates automatically",
    "generic_prior": "Generic mopping estimate; calibrates automatically",
}

NO_ANCHOR_ESTIMATE_NOTE = (
    "Typical for this mop system (labelled estimate). No verified automatic empty-tank signal: "
    "confirm refills with Refilled and press “The tank is empty now” when it runs dry, so the "
    "estimate calibrates; or enter your measured rate.")

# Also embedded in the card, so a robot is shown before any model is known.
GENERIC = {
    "label": "Unknown model", "tank_ml": None, "robot_tank_ml": None, "water_per_m2": {},
    "mop_wash_ml": None, "estimate_basis": None, "uncertainty_percent": None,
    "notes": "Model not recognised: set the tank capacity to enable percentages.",
}

# One request names at most this many models; the card asks for a handful.
MAX_KEYS = 50


def _display_rates(rates: dict | None) -> dict:
    """Show per-mode bands; a prior with only a default is shown as 'any mode'."""
    rates = dict(rates or {})
    bands = {k: v for k, v in rates.items() if k != "default"}
    if bands:
        return bands
    return {"any mode": rates["default"]} if "default" in rates else {}


def _notes(basis: str | None, inferred_anchor: bool) -> str:
    """Card note; an estimate without an automatic empty signal says how it calibrates."""
    if not inferred_anchor:
        if basis:
            return NO_ANCHOR_ESTIMATE_NOTE
        return "No verified automatic empty-tank signal; confirm refills manually and configure a measured consumption rate."
    return ((BASIS_LABELS[basis] + ". ") if basis else "") + (
        "Unknown capacities stay unknown; the device calibrates its own scale from empty-tank signals.")


def _entry(key: str, record: dict[str, Any]) -> dict[str, Any]:
    caps = record["reservoirs_ml"]
    resolved = profiles.resolve_profile({"profile_key": key})
    basis = resolved.get("estimate_basis")
    return {
        "label": record["manufacturer"] + " " + record["model"],
        "tank_ml": resolved["tracked_capacity_ml"],
        "tracked_reservoir": resolved["tracked_reservoir"],
        "robot_tank_ml": caps["robot_clean"],
        "dock_clean_tank_ml": caps["dock_clean"],
        "dock_dirty_tank_ml": caps["dock_dirty"],
        "robot_clean_tank_ml": caps["robot_clean"],
        "robot_dirty_tank_ml": caps["robot_dirty"],
        "detergent_tank_ml": caps["detergent"],
        "mop_system": resolved.get("mop_system") or "unknown",
        # A manual model lock must use one complete resolver result, even
        # when registry discovery reports a different manufacturer/model.
        "profile_descriptor": profiles.resolve_profile({"brand_profile": key, "profile_locked": True}),
        "estimate_basis": basis,
        "estimate_label": BASIS_LABELS.get(basis),
        "uncertainty_percent": resolved.get("uncertainty_percent"),
        "water_per_m2": _display_rates(resolved.get("usage_ml_per_m2")) if basis else {},
        "mop_wash_ml": resolved.get("wash_volume_ml") if basis else None,
        "source_urls": [s["url"] for s in record["provenance"]],
        "data_quality": record["verification_status"],
        "notes": _notes(basis, record.get("allow_inferred_dock_anchor", True)),
    }


@lru_cache(maxsize=1)
def _entries() -> dict[str, dict[str, Any]]:
    return {key: _entry(key, record) for key, record in profiles.CATALOG.items()}


def build_client_catalog() -> dict[str, dict[str, Any]]:
    """Every model with its full entry, plus the generic one."""
    return {**_entries(), "generic": dict(GENERIC)}


def client_catalog(keys: Iterable[Any] | None = None) -> dict[str, Any]:
    """Entries for the named models (with their resolved descriptor), or the
    whole list without descriptors for the model database."""
    entries = _entries()
    if keys is None:
        listed = {key: {k: v for k, v in entry.items() if k != "profile_descriptor"}
                  for key, entry in entries.items()}
        return {"profiles": {**listed, "generic": dict(GENERIC)}, "aliases": {}, "complete": True}
    indexes = profiles._catalog_indexes(profiles.CATALOG)
    found: dict[str, Any] = {"generic": dict(GENERIC)}
    aliases: dict[str, str] = {}
    for raw in list(keys)[:MAX_KEYS]:
        if not isinstance(raw, str) or not raw.strip():
            continue
        key = profiles._first_profile(indexes, raw)
        if key:
            found[key] = entries[key]
            aliases[raw] = key
    return {"profiles": found, "aliases": aliases, "complete": False}
