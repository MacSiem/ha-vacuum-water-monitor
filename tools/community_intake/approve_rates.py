"""Approve reviewed VWM community aggregate entries into a separate file (K4).

Maintainer CLI that reads ``community_aggregates.json`` and writes
``community_approved_rates.json`` with ONLY explicitly approved entries
(never modifies unapproved entries and never auto-approves).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

_SETTING_KEYS = (
    "adaptive_mode", "carpet_policy", "cleaning_mode", "detergent_mode", "passes",
    "route", "suction_level", "task_scope", "wash_area_threshold_m2", "wash_frequency",
    "wash_mode", "wash_temperature", "wash_time_threshold_min", "water_level",
)


def group_key(entry: dict[str, Any]) -> str:
    level = str(entry.get("level") or "")
    if level == "robot_dock_settings":
        settings = entry.get("settings") or {}
        norm = {k: settings.get(k) for k in sorted(_SETTING_KEYS)}
        s_key = json.dumps(norm, sort_keys=True, separators=(",", ":"))
        return f"robot_dock_settings:{entry.get('model_id')}:{entry.get('dock_variant')}:{s_key}"
    if level == "robot_dock_mixed":
        return f"robot_dock_mixed:{entry.get('model_id')}:{entry.get('dock_variant')}"
    if level == "robot_dock":
        return f"robot_dock:{entry.get('model_id')}:{entry.get('dock_variant')}"
    return f"family_mop:{entry.get('family')}:{entry.get('mop_system')}"


def approve_aggregates(
    aggregates_doc: dict[str, Any],
    *,
    existing_approved_doc: dict[str, Any] | None = None,
    groups: set[str] | None = None,
    approve_preliminary: bool = False,
    min_robots: int = 5,
) -> dict[str, Any]:
    existing_by_key: dict[str, dict[str, Any]] = {}
    if isinstance(existing_approved_doc, dict):
        for item in existing_approved_doc.get("approved") or []:
            if isinstance(item, dict) and item.get("status") == "approved":
                existing_by_key[group_key(item)] = dict(item)

    selected = set(groups or ())
    out_by_key: dict[str, dict[str, Any]] = dict(existing_by_key)
    candidates = [e for e in aggregates_doc.get("candidate_updates", []) if group_key(e) in selected]
    for entry in [*(aggregates_doc.get("aggregates") or []), *candidates]:
        if not isinstance(entry, dict):
            continue
        cnt = entry.get("robot_count") if entry.get("robot_count") is not None else entry.get("install_count")
        if isinstance(cnt, bool) or not isinstance(cnt, (int, float)) or int(cnt) < min_robots:
            continue
        gk = group_key(entry)
        prev = existing_by_key.get(gk)
        if prev is not None and gk not in selected:
            # M6: an approved rate stays pinned to its EXACT approved value unless
            # the maintainer explicitly re-approves this group via --group.
            out_by_key[gk] = dict(prev)
            continue
        if gk in selected or (approve_preliminary and entry.get("status") == "preliminary"):
            approved = dict(entry)
            approved["status"] = "approved"
            approved["approved_usage_ml_per_m2"] = float(entry["usage_ml_per_m2"])
            approved["robot_count"] = int(cnt)
            out_by_key[gk] = approved

    # M8: approve mixed_tank_estimates (ml/m2 + ml/wash) as robot_dock_mixed entries.
    mixed_candidates = [e for e in aggregates_doc.get("candidate_mixed_updates", []) if f"robot_dock_mixed:{e.get('model_id')}:{e.get('dock_variant')}" in selected]
    for me in [*(aggregates_doc.get("mixed_tank_estimates") or []), *mixed_candidates]:
        if not isinstance(me, dict):
            continue
        cnt = me.get("robot_count")
        params = me.get("parameters")
        if isinstance(cnt, bool) or not isinstance(cnt, (int, float)) or int(cnt) < max(20, min_robots) or not isinstance(params, dict) or not params:
            continue
        if me.get("identifiability") == "weak":
            continue
        mid = str(me.get("model_id") or "")
        dv = str(me.get("dock_variant") or "")
        gk = f"robot_dock_mixed:{mid}:{dv}"
        prev = existing_by_key.get(gk)
        if prev is not None and gk not in selected:
            out_by_key[gk] = dict(prev)
            continue
        if gk not in selected and not (approve_preliminary and int(cnt) >= 10):
            continue
        setting_rates = {k.removeprefix("ml_per_m2:"): round(float(v), 3) for k, v in params.items() if k.startswith("ml_per_m2:") and isinstance(v, (int, float)) and v > 0}
        wash_val = params.get("ml_per_wash")
        base_route = None
        if "standard:medium" in setting_rates:
            base_route, base_rate = "standard", setting_rates["standard:medium"]
        elif "standard:normal" in setting_rates:
            base_route, base_rate = "standard", setting_rates["standard:normal"]
        else:
            med_candidates = sorted(
                ((k.split(":", 1)[0], v) for k, v in setting_rates.items() if ":" in k and k.split(":", 1)[1] in {"medium", "normal", "moderate"})
            )
            if med_candidates:
                base_route, base_rate = med_candidates[0]
            elif setting_rates:
                chosen_k, base_rate = sorted(setting_rates.items(), key=lambda kv: (kv[1], kv[0]))[len(setting_rates) // 2]
                base_route = chosen_k.split(":", 1)[0] if ":" in chosen_k else None
            else:
                base_rate = None
        if base_rate is None or base_rate <= 0:
            continue
        approved_mixed: dict[str, Any] = {
            "level": "robot_dock_mixed",
            "model_id": mid,
            "dock_variant": dv,
            "usage_ml_per_m2": round(float(base_rate), 2),
            "approved_usage_ml_per_m2": round(float(base_rate), 2),
            "setting_rates": setting_rates,
            "uncertainty_percent": int(me.get("uncertainty_percent") or 35),
            "robot_count": int(cnt),
            "capacity_basis": str(me.get("capacity_basis") or "nominal_capacity"),
            "status": "approved",
        }
        if base_route:
            approved_mixed["base_route"] = base_route
        if isinstance(wash_val, (int, float)) and not isinstance(wash_val, bool) and wash_val > 0:
            approved_mixed["wash_volume_ml"] = round(float(wash_val), 1)
        out_by_key[gk] = approved_mixed

    approved_list = [out_by_key[k] for k in sorted(out_by_key)]
    return {
        "schema_version": 1,
        "licence": aggregates_doc.get("licence") or "CC-BY-4.0",
        "approved": approved_list,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write approved community rates file from aggregates.")
    parser.add_argument("aggregates_path", help="Path to community_aggregates.json")
    parser.add_argument("output_path", help="Destination path for community_approved_rates.json")
    parser.add_argument("--group", action="append", default=[], help="Canonical group key to approve (repeatable)")
    parser.add_argument("--all-preliminary", action="store_true", help="Approve all preliminary (>=10 robot) groups")
    parser.add_argument("--existing", help="Existing approved rates JSON to keep minor-drift approvals")
    args = parser.parse_args(argv)

    agg_path = Path(args.aggregates_path)
    out_path = Path(args.output_path)
    if not agg_path.is_file():
        print(f"error: aggregates file not found: {agg_path}", file=sys.stderr)
        return 2
    agg_doc = json.loads(agg_path.read_text(encoding="utf-8"))
    existing_path = Path(args.existing) if args.existing else (out_path if out_path.is_file() else None)
    existing_doc = json.loads(existing_path.read_text(encoding="utf-8")) if existing_path and existing_path.is_file() else None
    result = approve_aggregates(
        agg_doc,
        existing_approved_doc=existing_doc,
        groups=set(args.group),
        approve_preliminary=args.all_preliminary,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(out_path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp_path.replace(out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
