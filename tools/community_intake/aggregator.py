"""Privacy-safe community consumption aggregator (VWM 5.20.0).

Properties:
- Publishes ONLY aggregates; raw contributor records never leave storage.
- Minimum anonymity cohort: MIN_INSTALLS = 5 distinct robots. Smaller groups
  roll up hierarchically (robot+dock+settings -> robot+dock -> family+mop).
- One robot = one vote (deduplicated by contributor_id).
- Median with MAD outlier trimming and honest uncertainty band.
- Nominal-capacity learning is explicitly tagged ``capacity_basis=nominal_capacity``.
- Poisoning guard: flags and holds an update when a sudden surge of highly
  similar records arrives or shifts a mature median sharply.
- Status markers: ``unverified``, ``preliminary``, ``approved`` (only maintainer
  PR approval sets ``approved``; runtime loads only ``approved``).
"""

from __future__ import annotations

import argparse
import json
import math
import random
from datetime import date
from pathlib import Path
from statistics import median
import sys
from typing import Any

MIN_INSTALLS = 5
MAD_TRIM_K = 2.5
POISON_SURGE_RATIO = 0.5
POISON_SIMILARITY_SPREAD = 0.03
POISON_MEDIAN_SHIFT = 0.25


def _mad_trim_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(items) < 4:
        return list(items)
    med = _weighted_median(items)
    dev_items = [{"rate": abs(it["rate"] - med), "weight": it["weight"]} for it in items]
    mad = _weighted_median(dev_items)
    if mad <= 1e-6:
        return list(items)
    scale = 1.4826 * mad
    kept = [it for it in items if abs(it["rate"] - med) <= MAD_TRIM_K * scale]
    return kept if len(kept) >= MIN_INSTALLS else list(items)


def _mad_trim(values: list[float]) -> list[float]:
    if len(values) < 4:
        return list(values)
    med = median(values)
    abs_devs = [abs(v - med) for v in values]
    mad = median(abs_devs)
    if mad <= 1e-6:
        return list(values)
    scale = 1.4826 * mad
    kept = [v for v in values if abs(v - med) <= MAD_TRIM_K * scale]
    return kept if len(kept) >= MIN_INSTALLS else list(values)


def _weighted_quantile(items: list[dict[str, Any]], q: float) -> float:
    ordered = sorted(items, key=lambda x: x["rate"])
    total_w = sum(x["weight"] for x in ordered)
    if total_w <= 0:
        return float(ordered[min(len(ordered) - 1, int(len(ordered) * q))]["rate"])
    cum = 0.0
    for x in ordered:
        cum += x["weight"]
        if cum >= total_w * q:
            return float(x["rate"])
    return float(ordered[-1]["rate"])


def _uncertainty_percent(values: list[float] | list[dict[str, Any]], capacity_basis: str) -> int:
    if values and isinstance(values[0], dict):
        items: list[dict[str, Any]] = list(values)  # type: ignore[arg-type]
    else:
        items = [{"rate": float(v), "weight": 1.0} for v in values]
    med = _weighted_median(items)
    if med <= 0:
        return 65
    p_low = _weighted_quantile(items, 0.1)
    p_high = _weighted_quantile(items, 0.9)
    spread = max(abs(p_high - med), abs(med - p_low)) / med * 100.0
    floor = 25 if capacity_basis == "measured" else 35
    return int(min(75, max(floor, round(spread))))


def _dominant_cluster(values: list[float]) -> tuple[int, float]:
    if not values:
        return 0, 0.0
    s = sorted(values)
    best = 1
    left = 0
    for right in range(len(s)):
        # M6: +/-3% tolerance catches tight fake bursts (+/-1%) as well as identical fakes.
        tol = max(0.10, s[right] * 0.03)
        while left < right and s[right] - s[left] > tol:
            left += 1
        best = max(best, right - left + 1)
    return best, round(best / len(s), 4)


def _robot_count_band(count: int) -> str:
    if count >= 100:
        return "100+"
    if count >= 50:
        return "50-99"
    if count >= 25:
        return "25-49"
    if count >= 10:
        return "10-24"
    return "5-9"


def _step_count(count: int, step: int = 5) -> int:
    return max(step, (int(count) // step) * step)


def _suppress_differencing(entries: list[dict[str, Any]], *, count_key: str = "robot_count", min_diff: int = 5) -> list[dict[str, Any]]:
    """M7: two-pass suppression — broader group kept only if extra robots over surviving children is 0 or >= 5."""
    rd_by_rds: dict[tuple[str, str], list[int]] = {}
    for e in entries:
        if e.get("level") == "robot_dock_settings":
            c = int(e.get(count_key) or 0)
            rd_by_rds.setdefault((str(e.get("model_id")), str(e.get("dock_variant"))), []).append(c)

    # Pass 1: filter robot_dock against robot_dock_settings children.
    after_pass1: list[dict[str, Any]] = []
    fm_by_rd: dict[tuple[str, str], list[int]] = {}
    for e in entries:
        lv = e.get("level")
        c = int(e.get(count_key) or 0)
        if lv == "robot_dock":
            children = rd_by_rds.get((str(e.get("model_id")), str(e.get("dock_variant"))), [])
            if children:
                diff = c - max(children)
                if 0 < diff < min_diff:
                    continue
            fam = str(e.get("_family") or e.get("family") or "").strip()
            mop = str(e.get("_mop_system") or e.get("mop_system") or "").strip()
            if not fam:
                fam = str(e.get("model_id") or "").split("_", 1)[0].split(".", 1)[0]
            if fam and mop:
                fm_by_rd.setdefault((fam, mop), []).append(c)
        after_pass1.append(e)

    # Pass 2: filter family_mop strictly against surviving robot_dock entries sharing (family, mop_system).
    out: list[dict[str, Any]] = []
    for e in after_pass1:
        if e.get("level") == "family_mop":
            c = int(e.get(count_key) or 0)
            children = fm_by_rd.get((str(e.get("family") or "").strip(), str(e.get("mop_system") or "").strip()), [])
            if children:
                diff = c - sum(children)
                if 0 < diff < min_diff:
                    continue
        out.append(e)
    return out


def _detect_poisoning(
    new_records: list[dict[str, Any]],
    previous_group: dict[str, Any] | None,
) -> tuple[bool, str | None]:
    rates = [r["rate"] for r in new_records]
    if len(rates) < MIN_INSTALLS:
        return False, None
    med = median(rates)
    cluster_n, cluster_share = _dominant_cluster(rates)
    if previous_group and (previous_group.get("install_count", 0) >= MIN_INSTALLS or previous_group.get("robot_count", 0) >= MIN_INSTALLS):
        old_n = int(previous_group.get("robot_count") if previous_group.get("robot_count") is not None else previous_group["install_count"])
        old_med = float(previous_group["usage_ml_per_m2"])
        delta_n = len(rates) - old_n
        shift = abs(med - old_med) / max(old_med, 1e-6)
        # Hold sudden median jump OR burst of identical/near-identical new records (K7).
        if delta_n >= 2 and shift > POISON_MEDIAN_SHIFT:
            return True, "poisoning_surge_suspected"
        if delta_n >= 4 and shift > 0.15:
            return True, "poisoning_surge_suspected"
        if delta_n >= 3 and cluster_n >= max(5, int(old_n * POISON_SURGE_RATIO)) and cluster_share >= 0.40:
            return True, "poisoning_surge_suspected"
    # Even without history, a cohort of >=5 with implausibly zero variance or huge identical cluster is held.
    rel_spread = (max(rates) - min(rates)) / max(med, 1e-6)
    if rel_spread < 0.005 or (len(rates) >= 10 and cluster_share >= 0.45):
        return True, "poisoning_uniform_burst"
    return False, None


_INTENSITY_MULT = {"low": 0.7, "mild": 0.7, "light": 0.7, "medium": 1.0, "moderate": 1.0, "standard": 1.0, "normal": 1.0, "high": 1.3, "intense": 1.3, "strong": 1.3, "extreme": 1.5, "max": 1.5}
_SETTING_KEYS = (
    "adaptive_mode", "carpet_policy", "cleaning_mode", "detergent_mode", "passes",
    "route", "suction_level", "task_scope", "wash_area_threshold_m2", "wash_frequency",
    "wash_mode", "wash_temperature", "wash_time_threshold_min", "water_level",
)


def _source_weight(src: str | None) -> float:
    s = str(src or "").strip().lower()
    if s in {"real_sensor", "measured_volume"}:
        return 3.0
    if s == "nominal_capacity":
        return 1.0
    if s == "unconfirmed_repeatability":
        return 0.5
    return 0.0


def _weighted_median(items: list[dict[str, Any]]) -> float:
    ordered = sorted(items, key=lambda x: x["rate"])
    total_w = sum(x["weight"] for x in ordered)
    if total_w <= 0:
        return float(median([x["rate"] for x in ordered]))
    cum = 0.0
    for idx, x in enumerate(ordered):
        cum += x["weight"]
        if abs(cum - total_w / 2.0) < 1e-9 and idx + 1 < len(ordered):
            return float((x["rate"] + ordered[idx + 1]["rate"]) / 2.0)
        if cum >= total_w / 2.0:
            return float(x["rate"])
    return float(ordered[-1]["rate"])


def _solve_linear_system(a: list[list[float]], b: list[float]) -> tuple[list[float] | None, float]:
    """Gaussian elimination with partial pivoting; returns (solution, cond_estimate)."""
    n = len(b)
    if n == 0:
        return [], 1.0
    mat = [list(row) + [b[i]] for i, row in enumerate(a)]
    max_diag = max(abs(mat[i][i]) for i in range(n)) or 1.0
    min_piv = max_diag
    for col in range(n):
        piv_row = max(range(col, n), key=lambda r: abs(mat[r][col]))
        piv_val = abs(mat[piv_row][col])
        if piv_val < 1e-9:
            return None, float("inf")
        min_piv = min(min_piv, piv_val)
        if piv_row != col:
            mat[col], mat[piv_row] = mat[piv_row], mat[col]
        diag = mat[col][col]
        for r in range(col + 1, n):
            factor = mat[r][col] / diag
            if factor == 0.0:
                continue
            for c in range(col, n + 1):
                mat[r][c] -= factor * mat[col][c]
    sol = [0.0] * n
    for r in range(n - 1, -1, -1):
        val = mat[r][n] - sum(mat[r][c] * sol[c] for c in range(r + 1, n))
        sol[r] = val / mat[r][r]
    return sol, max_diag / max(min_piv, 1e-12)


def solve_mixed_tank_regression(
    records: list[dict[str, Any]],
    *,
    min_robots: int = MIN_INSTALLS,
    ridge: float = 1e-3,
    huber_k: float = 1.345,
    max_iter: int = 12,
    _bootstrap: bool = True,
) -> dict[str, Any]:
    """Robust IRLS/Huber linear regression recovering per-setting ml/m2 and ml/wash (L2).

    Each tank equation is:
        sum(area_k * rate_k) + total_washes * wash_ml = target_ml
    Weighted by L4 measurement source (real_sensor/measured_volume=3.0,
    nominal_capacity=1.0, unconfirmed_repeatability=0.5; pre_learning/rejected=0.0).
    """
    min_robots = max(20, min_robots)
    rows: list[tuple[dict[str, float], float, float, str, str]] = []
    for rec in records:
        if not isinstance(rec, dict):
            continue
        cid = str(rec.get("contributor_id") or "")
        for tc in rec.get("tank_compositions") or []:
            if not isinstance(tc, dict):
                continue
            if tc.get("tank_status") in {"pre_learning", "rejected"}:
                continue
            comps = tc.get("components") or []
            # M10: exclude tanks with merged_other tail entries so unknown tail water
            # never pollutes regression parameters.
            if any(isinstance(c, dict) and c.get("merged_other") is True for c in comps):
                continue
            src_name = str(tc.get("measurement_source") or "")
            w_src = _source_weight(src_name)
            if w_src <= 0:
                continue
            target = tc.get("measured_water_ml_rounded") or tc.get("tank_water_target_ml_rounded") or 0
            if not isinstance(target, (int, float)) or target <= 0:
                continue
            feats: dict[str, float] = {}
            total_washes = 0.0
            for c in comps:
                if not isinstance(c, dict):
                    continue
                area = float(c.get("area_m2_rounded") or 0.0)
                if area > 0:
                    s = c.get("settings") or {}
                    wl = s.get("water_level") or "unknown"
                    rt = s.get("route") or "unknown"
                    fname = f"ml_per_m2:{rt}:{wl}"
                    feats[fname] = feats.get(fname, 0.0) + area
                total_washes += float(c.get("wash_count_completed") or 0)
            if total_washes > 0:
                feats["ml_per_wash"] = total_washes
            if feats and cid:
                rows.append((feats, float(target), w_src, cid, src_name))

    # L8: iteratively prune rare features (< min_robots distinct robots) AND any row
    # containing a dropped feature until fixed point (zero < 5 leakage!).
    while True:
        feature_robots: dict[str, set[str]] = {}
        for feats, _t, _w, cid, _src in rows:
            for fn in feats:
                feature_robots.setdefault(fn, set()).add(cid)
        cols = sorted(fn for fn, rset in feature_robots.items() if len(rset) >= min_robots)
        col_set = set(cols)
        next_rows = [r for r in rows if all(fn in col_set for fn in r[0])]
        if len(next_rows) == len(rows):
            break
        rows = next_rows
    robots = {r[3] for r in rows}
    p = len(cols)
    if len(robots) < min_robots or len(rows) < max(min_robots, p) or p == 0:
        return {
            "status": "insufficient_data",
            "identifiability": "weak",
            "robot_count": len(robots),
            "tank_count": len(rows),
            "uncertainty_percent": 75,
            "parameters": {},
        }

    # Equal per-robot total weight: 1 robot with 24 tanks does not outweigh 24 robots with 1 tank.
    robot_tank_counts: dict[str, int] = {}
    for r in rows:
        robot_tank_counts[r[3]] = robot_tank_counts.get(r[3], 0) + 1
    x_mat = [[r[0].get(col, 0.0) for col in cols] for r in rows]
    y_vec = [r[1] for r in rows]
    base_w = [r[2] / float(robot_tank_counts.get(r[3], 1)) for r in rows]
    # Normalize columns so Gram matrix conditioning is meaningful across m2 vs wash counts.
    col_scales = [math.sqrt(sum(row[j] * row[j] for row in x_mat) / len(x_mat)) or 1.0 for j in range(p)]
    xn = [[row[j] / col_scales[j] for j in range(p)] for row in x_mat]

    weights = list(base_w)
    beta_n = [0.0] * p
    cond = float("inf")
    for _ in range(max_iter):
        gram = [[0.0] * p for _ in range(p)]
        rhs = [0.0] * p
        for i, row in enumerate(xn):
            wi = weights[i]
            for j in range(p):
                if row[j] == 0.0:
                    continue
                rhs[j] += wi * row[j] * y_vec[i]
                for k in range(p):
                    if row[k] != 0.0:
                        gram[j][k] += wi * row[j] * row[k]
        for j in range(p):
            gram[j][j] += ridge
        sol, cond = _solve_linear_system(gram, rhs)
        if sol is None:
            return {
                "status": "singular",
                "identifiability": "weak",
                "robot_count": len(robots),
                "tank_count": len(rows),
                "uncertainty_percent": 75,
                "parameters": {},
            }
        beta_n = sol
        resids = [y_vec[i] - sum(xn[i][j] * beta_n[j] for j in range(p)) for i in range(len(rows))]
        abs_r = [abs(r) for r in resids]
        mad = median(abs_r) if abs_r else 0.0
        scale = max(1.4826 * mad, 50.0)
        for i, r in enumerate(resids):
            u = abs(r) / scale
            huber = 1.0 if u <= huber_k else huber_k / u
            weights[i] = base_w[i] * huber

    params = {cols[j]: round(beta_n[j] / col_scales[j], 3) for j in range(p)}
    # Check physical validity and conditioning.
    invalid = any(not math.isfinite(v) or v <= 0 for v in params.values())
    weak = invalid or cond > 80.0
    rel_resids = [
        abs(y_vec[i] - sum(xn[i][j] * beta_n[j] for j in range(p))) / max(y_vec[i], 1.0) * 100.0
        for i in range(len(rows))
    ]
    med_err = float(median(rel_resids)) if rel_resids else 50.0
    # A physically implausible ordering cannot be made safe by a wider interval.
    routes = {k.split(":")[1] for k in params if k.startswith("ml_per_m2:")}
    for route in routes:
        ordered = [params.get(f"ml_per_m2:{route}:{level}") for level in ("low", "medium", "high")]
        present = [v for v in ordered if v is not None]
        if any(a >= b for a, b in zip(present, present[1:])):
            weak = True
    unc = 75 if weak else 35
    if _bootstrap and not weak:
        # Sample whole robots, not tanks: repeated tanks from one robot are correlated.
        clusters: dict[str, list[dict[str, Any]]] = {}
        for rec in records:
            cid = str(rec.get("contributor_id") or "")
            if cid in robots:
                clusters.setdefault(cid, []).append(rec)
        ids = sorted(clusters)
        rng = random.Random(5200)
        deviations = []
        for _ in range(120):
            sample = []
            for i, cid in enumerate(rng.choices(ids, k=len(ids))):
                sample.extend({**rec, "contributor_id": f"bootstrap-{i}"} for rec in clusters[cid])
            fit = solve_mixed_tank_regression(sample, min_robots=min_robots, ridge=ridge,
                                              huber_k=huber_k, max_iter=max_iter, _bootstrap=False)
            fitted = fit.get("parameters") or {}
            if fit.get("status") == "ok" and all(k in fitted for k in params):
                deviations.append(max(abs(fitted[k] / v - 1) * 100 for k, v in params.items()))
        # Reject unstable fits rather than reporting a truncated, misleading band.
        if len(deviations) < 96:
            weak = True
        else:
            deviations.sort()
            bound = deviations[math.ceil(0.9 * len(deviations)) - 1]
            if bound > 75:
                weak = True
            else:
                unc = max(35, math.ceil(bound))
    if weak:
        unc = 75
    all_measured = bool(rows) and all(r[4] in {"real_sensor", "measured_volume"} for r in rows)
    return {
        "status": "ok" if not weak else "weak_conditioning",
        "identifiability": "weak" if weak else "good",
        "condition_number": round(cond, 2) if math.isfinite(cond) else None,
        "robot_count": len(robots),
        "tank_count": len(rows),
        "capacity_basis": "measured" if all_measured else "nominal_capacity",
        "median_residual_percent": round(med_err, 2),
        "uncertainty_percent": unc,
        "parameters": {} if invalid else params,
    }
_ROUTE_MULT = {
    "pad": {"fast": 4 / 6, "quick": 4 / 6, "standard": 1.0, "normal": 1.0, "deep": 9 / 6, "deep_plus": 11 / 6},
    "rotating_pads": {"fast": 5 / 7, "quick": 5 / 7, "standard": 1.0, "normal": 1.0, "deep": 10 / 7, "deep_plus": 12 / 7},
    "roller": {"fast": 7 / 10, "quick": 7 / 10, "standard": 1.0, "normal": 1.0, "deep": 13 / 10, "deep_plus": 15 / 10},
    "unknown": {"fast": 5 / 7, "quick": 5 / 7, "standard": 1.0, "normal": 1.0, "deep": 10 / 7, "deep_plus": 12 / 7},
}


def _normalize_pool_rate(rate: float, mop_system: str, settings: dict[str, Any] | None, mixed: bool) -> float:
    if mixed or not isinstance(settings, dict):
        return rate
    out = rate
    wl = settings.get("water_level")
    if isinstance(wl, str) and wl in _INTENSITY_MULT:
        out /= _INTENSITY_MULT[wl]
    rt = settings.get("route")
    rmap = _ROUTE_MULT.get(mop_system, _ROUTE_MULT["unknown"])
    if isinstance(rt, str) and rt in rmap:
        out /= rmap[rt]
    return out


def _is_valid_contributor_id(value: Any) -> bool:
    import re
    if not isinstance(value, str):
        return False
    return bool(
        re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", value)
        or re.fullmatch(r"[0-9a-f]{32}", value)
    )


def _is_valid_uuid4(value: Any) -> bool:
    return _is_valid_contributor_id(value)


def aggregate_records(
    raw_records: list[dict[str, Any]],
    *,
    previous_aggregates: dict[str, dict[str, Any]] | None = None,
    min_installs: int = MIN_INSTALLS,
    _members: dict[str, list[set[str]]] | None = None,
) -> dict[str, Any]:
    """Aggregate deduplicated contributor payloads without emitting any raw records."""
    # One robot = one vote (keep latest entry per contributor_id).
    by_id: dict[str, dict[str, Any]] = {}
    for rec in raw_records:
        if not isinstance(rec, dict):
            continue
        if rec.get("schema_version") != 1:
            continue
        cid = rec.get("contributor_id")
        if _is_valid_uuid4(cid):
            by_id[cid] = rec

    prev = previous_aggregates or {}
    groups: dict[tuple[str, tuple[Any, ...]], list[dict[str, Any]]] = {}

    def _add(level: str, key: tuple[Any, ...], item: dict[str, Any]) -> None:
        groups.setdefault((level, key), []).append(item)

    for rec in by_id.values():
        robot = rec.get("robot") or {}
        model_id = str(robot.get("model_id") or "unknown")
        family = str(robot.get("family") or "unknown")
        dock = str(robot.get("dock_variant") or "unknown")
        mop = str(robot.get("mop_system") or "unknown")
        basis = str(robot.get("capacity_basis") or "nominal_capacity")
        cid = rec["contributor_id"]
        for b in rec.get("buckets") or []:
            rate = b.get("usage_ml_per_m2")
            tanks = int(b.get("tank_count") or 0)
            src = b.get("measurement_source") or (basis if basis == "measured" else "nominal_capacity")
            if _source_weight(src) <= 0:
                continue
            if not isinstance(rate, (int, float)) or isinstance(rate, bool) or not math.isfinite(rate) or rate <= 0:
                continue
            if tanks < 1:
                continue
            settings = b.get("settings") or {}
            settings_key = tuple((k, settings.get(k)) for k in sorted(settings))
            item = {"cid": cid, "rate": float(rate), "capacity_basis": basis, "src": src, "tanks": tanks, "family": family, "mop_system": mop}
            pool_rate = _normalize_pool_rate(float(rate), mop, settings, bool(b.get("mixed_settings")))
            pool_item = {**item, "rate": pool_rate}
            if not b.get("mixed_settings") and any(v is not None for _, v in settings_key):
                _add("robot_dock_settings", (model_id, dock, settings_key), item)
            _add("robot_dock", (model_id, dock), pool_item)
            _add("family_mop", (family, mop), pool_item)

    published: list[dict[str, Any]] = []
    held_poisoning: list[dict[str, Any]] = []
    dropped_small = 0

    for (level, key), items in sorted(groups.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
        # Enforce 1 robot = 1 vote deterministically (prefer measured source, highest tank_count, then rate).
        chosen_by_cid: dict[str, dict[str, Any]] = {}
        for it in sorted(items, key=lambda x: (x["cid"], -_source_weight(x.get("src")), -x["tanks"], x["rate"])):
            chosen_by_cid.setdefault(it["cid"], it)
        dedup = list(chosen_by_cid.values())
        if len(dedup) < min_installs:
            dropped_small += 1
            continue
        key_entry: dict[str, Any] = {"level": level}
        if level == "robot_dock_settings":
            key_entry["model_id"], key_entry["dock_variant"], s_items = key
            key_entry["settings"] = dict(s_items)
        elif level == "robot_dock":
            key_entry["model_id"], key_entry["dock_variant"] = key
        else:
            key_entry["family"], key_entry["mop_system"] = key
        group_id = _group_id_for_entry(key_entry)
        prev_entry = prev.get(group_id) or prev.get(f"{level}:{key}")
        poisoned, p_reason = _detect_poisoning(dedup, prev_entry)
        rd_fam = next((it.get("family") for it in dedup if it.get("family")), None) if level == "robot_dock" else None
        rd_mop = next((it.get("mop_system") for it in dedup if it.get("mop_system")), None) if level == "robot_dock" else None
        if poisoned:
            held_poisoning.append({"group": group_id, "install_count": len(dedup), "reason": p_reason})
            if prev_entry is not None:
                carried = dict(prev_entry)
                carried["_raw_count"] = len(dedup)
                carried["_held_poisoned"] = True
                if rd_fam:
                    carried["_family"] = rd_fam
                if rd_mop:
                    carried["_mop_system"] = rd_mop
                published.append(carried)
            continue
        raw_w_items = [{"rate": it["rate"], "weight": _source_weight(it.get("src")), "cid": it["cid"]} for it in dedup]
        kept_w_items = _mad_trim_items(raw_w_items)
        if _members is not None:
            measured = {it["cid"] for it in dedup if it["capacity_basis"] == "measured"}
            _members[group_id] = [{it["cid"] for it in dedup}, {it["cid"] for it in kept_w_items}]
            if measured:
                _members[group_id].append(measured)
        rates = [it["rate"] for it in kept_w_items]
        est_rate = _weighted_median(kept_w_items) if len(kept_w_items) >= min_installs else float(median(rates))
        bases = {it["capacity_basis"] for it in dedup}
        cap_basis = "measured" if bases == {"measured"} else "nominal_capacity"
        entry: dict[str, Any] = {
            **key_entry,
            "usage_ml_per_m2": round(est_rate, 2),
            "uncertainty_percent": _uncertainty_percent(kept_w_items, cap_basis),
            "install_count": len(dedup),
            "capacity_basis": cap_basis,
            # Automated aggregation NEVER auto-approves runtime rates.
            "status": "preliminary" if len(dedup) >= 10 else "unverified",
        }
        if rd_fam:
            entry["_family"] = rd_fam
        if rd_mop:
            entry["_mop_system"] = rd_mop
        published.append(entry)

    return {
        "schema_version": 1,
        "min_installs": min_installs,
        "aggregates": published,
        "held_for_review": held_poisoning,
        "dropped_below_threshold": dropped_small,
        "raw_records_exported": 0,
    }


def _group_id_for_entry(entry: dict[str, Any]) -> str:
    level = str(entry.get("level") or "")
    if level == "robot_dock_settings":
        settings = entry.get("settings") or {}
        norm = {k: settings.get(k) for k in sorted(_SETTING_KEYS)}
        s_key = json.dumps(norm, sort_keys=True, separators=(",", ":"))
        return f"robot_dock_settings:{entry.get('model_id')}:{entry.get('dock_variant')}:{s_key}"
    if level == "robot_dock":
        return f"robot_dock:{entry.get('model_id')}:{entry.get('dock_variant')}"
    return f"family_mop:{entry.get('family')}:{entry.get('mop_system')}"


def process_export(
    export_doc: dict[str, Any],
    *,
    previous_doc: dict[str, Any] | None = None,
    min_robots: int = MIN_INSTALLS,
) -> dict[str, Any]:
    """Validate a Worker aggregate-only export against previous aggregates.

    Accepts ONLY aggregate payloads (never raw contributor records when
    ``aggregates`` is present). Checks poisoning thresholds, preserves
    ``approved`` status only for unchanged entries, and never auto-approves.
    """
    if not isinstance(export_doc, dict):
        raise ValueError("Input document must be a JSON object")
    if isinstance(export_doc.get("records"), list) and "aggregates" not in export_doc:
        prev_map: dict[str, dict[str, Any]] = {}
        if isinstance(previous_doc, dict):
            for pe in previous_doc.get("aggregates") or []:
                if isinstance(pe, dict):
                    prev_map[_group_id_for_entry(pe)] = pe
        return aggregate_records(export_doc["records"], previous_aggregates=prev_map, min_installs=min_robots)
    if export_doc.get("raw_records_exported", 0) != 0:
        raise ValueError("Refusing export containing raw contributor records")
    aggregates = export_doc.get("aggregates")
    if not isinstance(aggregates, list):
        raise ValueError("Input JSON must contain an 'aggregates' list")

    prev_by_id: dict[str, dict[str, Any]] = {}
    if isinstance(previous_doc, dict):
        for pe in previous_doc.get("aggregates") or []:
            if isinstance(pe, dict):
                prev_by_id[_group_id_for_entry(pe)] = pe

    published: list[dict[str, Any]] = []
    held_poisoning: list[dict[str, Any]] = []
    pending_approval_updates: list[dict[str, Any]] = []
    dropped_small = int(export_doc.get("dropped_below_threshold") or 0)

    for raw in aggregates:
        if not isinstance(raw, dict):
            continue
        # Strip any accidental raw identifiers.
        if any(k in raw for k in ("contributor_id", "delete_secret", "secret_hash")):
            raise ValueError("Refusing aggregate entry with raw identifier field")
        raw_count = raw.get("robot_count") if raw.get("robot_count") is not None else raw.get("install_count")
        if isinstance(raw_count, bool) or not isinstance(raw_count, (int, float)):
            dropped_small += 1
            continue
        count = int(raw_count)
        rate = raw.get("usage_ml_per_m2")
        level = raw.get("level")
        if level not in {"robot_dock_settings", "robot_dock", "family_mop"}:
            dropped_small += 1
            continue
        if count < min_robots or not isinstance(rate, (int, float)) or isinstance(rate, bool) or not math.isfinite(rate) or rate <= 0:
            dropped_small += 1
            continue
        gid = _group_id_for_entry(raw)
        spread_pct = raw.get("cohort_spread_percent")
        if isinstance(spread_pct, bool) or not isinstance(spread_pct, (int, float)) or not math.isfinite(float(spread_pct)):
            spread_pct = None
        prev_entry = prev_by_id.get(gid)
        poisoned_reason: str | None = None
        dom_count = raw.get("dominant_bin_count")
        dom_share = raw.get("dominant_bin_share")
        rec_count = raw.get("recent_count")
        rec_spread = raw.get("recent_spread_percent")
        dom_ok = not isinstance(dom_count, bool) and isinstance(dom_count, (int, float))
        dom_s_ok = not isinstance(dom_share, bool) and isinstance(dom_share, (int, float)) and math.isfinite(float(dom_share))
        rec_ok = not isinstance(rec_count, bool) and isinstance(rec_count, (int, float))
        rec_s_ok = not isinstance(rec_spread, bool) and isinstance(rec_spread, (int, float)) and math.isfinite(float(rec_spread))
        if raw.get("_held_poisoned") is True and prev_entry is not None:
            frozen = dict(prev_entry)
            frozen["_raw_count"] = count
            if raw.get("_family"):
                frozen["_family"] = raw["_family"]
            if raw.get("_mop_system"):
                frozen["_mop_system"] = raw["_mop_system"]
            published.append(frozen)
            continue
        if prev_entry is not None:
            old_n = int(prev_entry.get("robot_count") if prev_entry.get("robot_count") is not None else (prev_entry.get("install_count") or 0))
            old_n_upper = old_n + 4 if prev_entry.get("robot_count_band") else old_n
            old_rate = float(prev_entry.get("approved_usage_ml_per_m2") if prev_entry.get("status") == "approved" and prev_entry.get("approved_usage_ml_per_m2") is not None else (prev_entry.get("usage_ml_per_m2") or 0.0))
            delta_n = count - old_n
            delta_n_lb = max(0, count - old_n_upper)
            shift = abs(float(rate) - old_rate) / max(old_rate, 1e-6)
            if delta_n_lb >= 2 and shift > POISON_MEDIAN_SHIFT:
                poisoned_reason = "poisoning_surge_suspected"
            elif delta_n_lb >= 4 and shift > 0.15:
                poisoned_reason = "poisoning_surge_suspected"
            elif delta_n_lb >= 3 and dom_ok and dom_s_ok and int(dom_count) >= max(5, int(old_n * POISON_SURGE_RATIO)) and float(dom_share) >= 0.40:
                poisoned_reason = "poisoning_surge_suspected"
            elif delta_n_lb >= 3 and rec_ok and rec_s_ok and int(rec_count) >= max(5, int(old_n * POISON_SURGE_RATIO)) and float(rec_spread) < POISON_SIMILARITY_SPREAD * 100.0:
                poisoned_reason = "poisoning_surge_suspected"
            elif delta_n >= max(3, int(old_n * POISON_SURGE_RATIO)) and isinstance(spread_pct, (int, float)) and spread_pct < POISON_SIMILARITY_SPREAD * 100.0:
                poisoned_reason = "poisoning_surge_suspected"
        if poisoned_reason is None and (
            (isinstance(spread_pct, (int, float)) and spread_pct < 0.5)
            or (count >= 10 and dom_s_ok and float(dom_share) >= 0.45)
        ):
            poisoned_reason = "poisoning_uniform_burst"
        if poisoned_reason is not None:
            held_poisoning.append({"group": gid, "robot_count": count, "reason": poisoned_reason})
            if prev_entry is not None:
                frozen = dict(prev_entry)
                frozen["_raw_count"] = count
                if raw.get("_family"):
                    frozen["_family"] = raw["_family"]
                if raw.get("_mop_system"):
                    frozen["_mop_system"] = raw["_mop_system"]
                published.append(frozen)
            continue

        cap_basis = "measured" if raw.get("capacity_basis") == "measured" else "nominal_capacity"
        unc = int(raw.get("uncertainty_percent") or (25 if cap_basis == "measured" else 35))
        status = "preliminary" if count >= 10 else "unverified"
        if prev_entry is not None and prev_entry.get("status") == "approved":
            # M6: approval binds strictly to the exact approved value. Any change
            # waits for explicit maintainer re-approval (never auto-drifts!).
            approved_val = float(prev_entry.get("approved_usage_ml_per_m2") if prev_entry.get("approved_usage_ml_per_m2") is not None else (prev_entry.get("usage_ml_per_m2") or 0.0))
            if abs(float(rate) - approved_val) > 0.01 or prev_entry.get("capacity_basis") != cap_basis:
                pending_approval_updates.append({
                    "group": gid,
                    "approved_usage_ml_per_m2": round(approved_val, 2),
                    "candidate_usage_ml_per_m2": round(float(rate), 2),
                    "robot_count": count,
                    "drift_percent": round(abs(float(rate) - approved_val) / max(approved_val, 1e-6) * 100.0, 2),
                })
                frozen = dict(prev_entry)
                frozen["approved_usage_ml_per_m2"] = round(approved_val, 2)
                frozen["usage_ml_per_m2"] = round(approved_val, 2)
                frozen["_raw_count"] = count
                if raw.get("_family"):
                    frozen["_family"] = raw["_family"]
                if raw.get("_mop_system"):
                    frozen["_mop_system"] = raw["_mop_system"]
                published.append(frozen)
                continue
            status = "approved"
        # M7: time-series step publication — freeze output until cohort changes by >= 5 robots.
        if prev_entry is not None:
            prev_step = _step_count(int(prev_entry.get("robot_count") if prev_entry.get("robot_count") is not None else (prev_entry.get("install_count") or 0)))
            if count < prev_step + 5 and count > prev_step - 5:
                frozen = dict(prev_entry)
                frozen["_raw_count"] = count
                if raw.get("_family"):
                    frozen["_family"] = raw["_family"]
                if raw.get("_mop_system"):
                    frozen["_mop_system"] = raw["_mop_system"]
                published.append(frozen)
                continue

        entry: dict[str, Any] = {
            "level": str(raw.get("level")),
            "usage_ml_per_m2": round(float(rate), 2),
            "uncertainty_percent": unc,
            "robot_count": _step_count(count),
            "robot_count_band": _robot_count_band(count),
            "_raw_count": count,
            "capacity_basis": cap_basis,
            "status": status,
        }
        # M7: threshold 5 (and complementary threshold 5) for measured_robot_count & recent_count.
        mc = raw.get("measured_robot_count")
        if not isinstance(mc, bool) and isinstance(mc, (int, float)):
            m_int = int(mc)
            if m_int >= min_robots and (count - m_int == 0 or count - m_int >= min_robots):
                entry["measured_robot_count"] = _step_count(m_int)
        rc_pub = raw.get("recent_count")
        if not isinstance(rc_pub, bool) and isinstance(rc_pub, (int, float)):
            r_int = int(rc_pub)
            if r_int >= min_robots and (count - r_int == 0 or count - r_int >= min_robots):
                entry["recent_count"] = _step_count(r_int)
                if isinstance(raw.get("recent_spread_percent"), (int, float)) and not isinstance(raw.get("recent_spread_percent"), bool):
                    entry["recent_spread_percent"] = round(float(raw["recent_spread_percent"]), 2)
        if isinstance(spread_pct, (int, float)) and math.isfinite(float(spread_pct)):
            entry["cohort_spread_percent"] = round(float(spread_pct), 2)
        if entry["level"] == "robot_dock_settings":
            entry["model_id"] = str(raw.get("model_id"))
            entry["dock_variant"] = str(raw.get("dock_variant"))
            entry["settings"] = dict(raw.get("settings") or {})
        elif entry["level"] == "robot_dock":
            entry["model_id"] = str(raw.get("model_id"))
            entry["dock_variant"] = str(raw.get("dock_variant"))
            if raw.get("_family"):
                entry["_family"] = str(raw["_family"])
            if raw.get("_mop_system"):
                entry["_mop_system"] = str(raw["_mop_system"])
        else:
            entry["family"] = str(raw.get("family"))
            entry["mop_system"] = str(raw.get("mop_system"))
        published.append(entry)

    prev_mixed_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    if isinstance(previous_doc, dict):
        for pm in previous_doc.get("mixed_tank_estimates") or []:
            if isinstance(pm, dict):
                prev_mixed_by_key[(str(pm.get("model_id")), str(pm.get("dock_variant")))] = pm
    mixed_out: list[dict[str, Any]] = []
    for me in export_doc.get("mixed_tank_estimates") or []:
        if not isinstance(me, dict):
            continue
        if any(k in me for k in ("contributor_id", "delete_secret", "secret_hash")):
            raise ValueError("Refusing mixed_tank_estimates entry with raw identifier field")
        rc = me.get("robot_count")
        if isinstance(rc, bool) or not isinstance(rc, (int, float)) or int(rc) < min_robots:
            continue
        mkey = (str(me.get("model_id")), str(me.get("dock_variant")))
        pm = prev_mixed_by_key.get(mkey)
        if pm is not None:
            # M6: freeze approved mixed-tank estimates and hold sharp parameter shifts.
            if pm.get("status") == "approved" and pm.get("parameters") != me.get("parameters"):
                pending_approval_updates.append({"group": f"mixed:{mkey[0]}:{mkey[1]}", "status": "pending_reapproval", "robot_count": int(rc)})
                mixed_out.append(dict(pm))
                continue
            p_params = pm.get("parameters") or {}
            n_params = me.get("parameters") or {}
            dropped_keys = any(k not in n_params for k in p_params)
            sharp_shift = any(
                k in p_params and float(p_params[k]) > 0 and abs(float(n_params[k]) - float(p_params[k])) / float(p_params[k]) > 0.15
                for k in n_params
                if isinstance(n_params[k], (int, float)) and isinstance(p_params.get(k), (int, float))
            )
            if dropped_keys or sharp_shift:
                held_poisoning.append({"group": f"mixed:{mkey[0]}:{mkey[1]}", "robot_count": int(rc), "reason": "poisoning_surge_suspected"})
                mixed_out.append(dict(pm))
                continue
        mixed_out.append(dict(me))

    published = _suppress_differencing(published, count_key="_raw_count", min_diff=min_robots)
    for e in published:
        e.pop("_raw_count", None)
        e.pop("_family", None)
        e.pop("_mop_system", None)
        e.pop("_held_poisoned", None)

    return {
        "schema_version": 1,
        "min_robots": min_robots,
        "aggregates": published,
        "mixed_tank_estimates": mixed_out,
        "held_for_review": held_poisoning,
        "pending_approval_updates": pending_approval_updates,
        "dropped_below_threshold": dropped_small,
        "raw_records_exported": 0,
    }


def aggregate_pages(
    rows: list[dict[str, Any]],
    *,
    previous_doc: dict[str, Any] | None = None,
    min_robots: int = MIN_INSTALLS,
    _members: dict[str, list[set[str]]] | None = None,
) -> dict[str, Any]:
    """M5: aggregate paginated Worker export rows strictly in memory (zero raw persistence).

    Each row carries ``ephemeral_id`` (per-export SHA-256 pseudonym), ``received_week``,
    and ``payload_json``. Runs full aggregation, mixed-tank regression, M6 poisoning
    checks, and M7 differencing protection.
    """
    records: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        eid = row.get("ephemeral_id") or row.get("contributor_id")
        if not _is_valid_contributor_id(eid):
            continue
        raw_p = row.get("payload_json")
        if isinstance(raw_p, str):
            try:
                rec = json.loads(raw_p)
            except json.JSONDecodeError:
                continue
        elif isinstance(row.get("payload"), dict):
            rec = dict(row["payload"])
        else:
            rec = dict(row)
        if not isinstance(rec, dict):
            continue
        rec["contributor_id"] = str(eid)
        if isinstance(row.get("received_week"), str):
            rec["received_week"] = row["received_week"]
        records.append(rec)

    prev_map: dict[str, dict[str, Any]] = {}
    if isinstance(previous_doc, dict):
        for pe in previous_doc.get("aggregates") or []:
            if isinstance(pe, dict):
                prev_map[_group_id_for_entry(pe)] = pe

    base_agg = aggregate_records(records, previous_aggregates=prev_map, min_installs=min_robots, _members=_members)
    # Compute mixed-tank regression per (model_id, dock_variant) cohort in memory.
    by_cohort: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for rec in records:
        rob = rec.get("robot") or {}
        if rec.get("tank_compositions"):
            by_cohort.setdefault((str(rob.get("model_id") or "unknown"), str(rob.get("dock_variant") or "unknown")), []).append(rec)
    mixed_est: list[dict[str, Any]] = []
    for (mid, dv), crecs in sorted(by_cohort.items()):
        if len({r["contributor_id"] for r in crecs}) < min_robots:
            continue
        fit = solve_mixed_tank_regression(crecs, min_robots=min_robots)
        if fit.get("status") == "ok" and fit.get("parameters"):
            mixed_est.append({"model_id": mid, "dock_variant": dv, **fit})

    # Reformat aggregates for process_export (M6 frozen anchor + M7 differencing/banding).
    export_doc = {
        "schema_version": 1,
        "min_robots": min_robots,
        "raw_records_exported": 0,
        "dropped_below_threshold": base_agg["dropped_below_threshold"],
        "aggregates": [
            {
                **{k: v for k, v in e.items() if k != "install_count"},
                "robot_count": (
                    e.get("_raw_count")
                    if e.get("_raw_count") is not None
                    else (e.get("install_count") if e.get("install_count") is not None else e.get("robot_count", 0))
                ),
                "dominant_bin_count": e.get("dominant_bin_count"),
                "dominant_bin_share": e.get("dominant_bin_share"),
                "cohort_spread_percent": e.get("cohort_spread_percent"),
            }
            for e in base_agg["aggregates"]
        ],
        "mixed_tank_estimates": mixed_est,
    }
    res = process_export(export_doc, previous_doc=previous_doc, min_robots=min_robots)
    # Also carry forward any poisoning holds discovered during raw aggregate_records.
    if base_agg.get("held_for_review"):
        res["held_for_review"] = list(base_agg["held_for_review"]) + list(res.get("held_for_review") or [])
    return res


def aggregate_closed_batch(rows: list[dict[str, Any]], *, after_week: str, through_week: str,
                           approved_doc: dict[str, Any] | None = None,
                           reviewed_groups: set[str] | None = None) -> dict[str, Any]:
    """Publish one reserved, immutable cohort; caller must reserve its weeks atomically.

    This function cannot verify the external reservation and must only be invoked
    after a successful durable CAS. It never writes contributor identifiers.
    """
    def valid_week(value: str) -> bool:
        try:
            year, week = value.split("-W")
            if len(year) != 4 or len(week) != 2:
                return False
            date.fromisocalendar(int(year), int(week), 1)
            return True
        except (ValueError, AttributeError):
            return False

    if not valid_week(after_week) or not valid_week(through_week) or after_week >= through_week:
        raise ValueError("invalid closed week range")
    membership: dict[str, set[str]] = {}
    features: dict[tuple[str, str], dict[str, set[str]]] = {}
    measured_features: dict[tuple[str, str], set[str]] = {}
    universe: set[str] = set()
    seen: set[str] = set()
    for row in rows:
        week, cid = row.get("first_received_week"), row.get("ephemeral_id")
        if not isinstance(week, str) or not valid_week(week) or not after_week < week <= through_week:
            raise ValueError("row outside reserved range or missing first_received_week")
        if not _is_valid_contributor_id(cid) or cid in seen:
            raise ValueError("missing or duplicate ephemeral identifier")
        seen.add(cid)
        try:
            rec = json.loads(row["payload_json"]) if isinstance(row.get("payload_json"), str) else row["payload"]
        except (KeyError, ValueError, TypeError):
            raise ValueError("invalid row payload") from None
        if not isinstance(rec, dict):
            raise ValueError("invalid row payload")
        universe.add(cid)
        robot = rec.get("robot") or {}
        model, dock = str(robot.get("model_id") or "unknown"), str(robot.get("dock_variant") or "unknown")
        family, mop = str(robot.get("family") or "unknown"), str(robot.get("mop_system") or "unknown")
        for b in rec.get("buckets") or []:
            rate, tanks = b.get("usage_ml_per_m2"), int(b.get("tank_count") or 0)
            basis = str(robot.get("capacity_basis") or "nominal_capacity")
            src = b.get("measurement_source") or (basis if basis == "measured" else "nominal_capacity")
            if (_source_weight(src) <= 0 or tanks < 1 or isinstance(rate, bool)
                    or not isinstance(rate, (int, float)) or not math.isfinite(rate) or rate <= 0):
                continue
            entries = [{"level": "robot_dock", "model_id": model, "dock_variant": dock},
                       {"level": "family_mop", "family": family, "mop_system": mop}]
            settings = b.get("settings") or {}
            if not b.get("mixed_settings") and any(v is not None for v in settings.values()):
                entries.append({"level": "robot_dock_settings", "model_id": model, "dock_variant": dock, "settings": settings})
            for entry in entries:
                membership.setdefault(_group_id_for_entry(entry), set()).add(cid)
        for tc in rec.get("tank_compositions") or []:
            if not isinstance(tc, dict) or tc.get("tank_status") in {"pre_learning", "rejected"}:
                continue
            comps = tc.get("components") or []
            if any(isinstance(c, dict) and c.get("merged_other") is True for c in comps):
                continue
            if _source_weight(tc.get("measurement_source")) <= 0:
                continue
            target = tc.get("measured_water_ml_rounded") or tc.get("tank_water_target_ml_rounded") or 0
            if not isinstance(target, (int, float)) or target <= 0:
                continue
            if (tc.get("measurement_source") in {"real_sensor", "measured_volume"}
                    and any(isinstance(c, dict) and (float(c.get("area_m2_rounded") or 0) > 0
                            or float(c.get("wash_count_completed") or 0) > 0) for c in comps)):
                measured_features.setdefault((model, dock), set()).add(cid)
            for c in comps:
                if not isinstance(c, dict):
                    continue
                if float(c.get("area_m2_rounded") or 0) > 0:
                    settings = c.get("settings") or {}
                    key = f"ml_per_m2:{settings.get('route') or 'unknown'}:{settings.get('water_level') or 'unknown'}"
                    features.setdefault((model, dock), {}).setdefault(key, set()).add(cid)
                if float(c.get("wash_count_completed") or 0) > 0:
                    features.setdefault((model, dock), {}).setdefault("ml_per_wash", set()).add(cid)
    used_members: dict[str, list[set[str]]] = {}
    result = aggregate_pages(rows, _members=used_members)
    # Counts and rejected-group diagnostics can reveal cohorts of fewer than five.
    result["held_for_review"] = []
    result["pending_approval_updates"] = []
    result["dropped_below_threshold"] = 0
    parts = [universe] if universe else []
    def admit(sets: list[set[str]]) -> bool:
        nonlocal parts
        trial = parts
        for members in sets:
            if not members:
                return False
            next_parts = []
            for atom in trial:
                for fragment in (atom & members, atom - members):
                    if fragment:
                        if len(fragment) < MIN_INSTALLS:
                            return False
                        next_parts.append(fragment)
            trial = next_parts
        parts = trial
        return True
    rank = {"robot_dock_settings": 0, "robot_dock": 1, "family_mop": 2}
    accepted = []
    for entry in sorted(result["aggregates"], key=lambda e: (rank[e["level"]], _group_id_for_entry(e))):
        members = membership.get(_group_id_for_entry(entry), set())
        used = used_members.get(_group_id_for_entry(entry), [])
        if len(members) >= MIN_INSTALLS and used and admit([members, *used]):
            accepted.append(entry)
    result["aggregates"] = accepted
    mixed = []
    for entry in sorted(result["mixed_tank_estimates"], key=lambda e: (e["model_id"], e["dock_variant"])):
        fs = features.get((entry["model_id"], entry["dock_variant"]), {})
        sets = [fs.get(k, set()) for k in sorted(entry.get("parameters") or {})]
        # A feature subset based on tanks that the solver pruned cannot be
        # recovered reliably here; publish only identical feature cohorts.
        measured = measured_features.get((entry["model_id"], entry["dock_variant"]), set())
        support_sets = sets + ([measured & sets[0]] if sets and measured & sets[0] else [])
        # With mixed measurement sources, pruning may change which source
        # contributed; do not infer its support from unpruned tanks.
        source_support_known = not measured or entry.get("capacity_basis") == "measured"
        if (sets and source_support_known and len(sets[0]) == entry.get("robot_count")
                and all(len(x) >= 20 and x == sets[0] for x in sets) and admit(support_sets)):
            entry["robot_count"] = _step_count(int(entry["robot_count"]))
            entry.pop("tank_count", None)
            mixed.append(entry)
    result["mixed_tank_estimates"] = mixed
    anchors = {}
    if isinstance(approved_doc, dict):
        for entry in approved_doc.get("approved") or []:
            if entry.get("status") == "approved":
                anchors[_group_id_for_entry(entry)] = entry
    # Approved values are immutable anchors. New estimates are explicitly
    # separate proposals, never substituted into the active aggregate.
    result["candidate_updates"] = []
    reviewed_groups = reviewed_groups or set()
    active = []
    for entry in accepted:
        gid = _group_id_for_entry(entry)
        old = anchors.get(gid)
        if old is None:
            active.append(entry)
            continue
        active.append(dict(old))
        if old.get("usage_ml_per_m2") != entry.get("usage_ml_per_m2") or old.get("capacity_basis") != entry.get("capacity_basis"):
            shift = abs(entry["usage_ml_per_m2"] / old["usage_ml_per_m2"] - 1)
            if shift > .15 and gid not in reviewed_groups:
                result["held_for_review"].append({"group": gid, "reason": "anchor_shift"})
                continue
            result["candidate_updates"].append(entry)
            result["pending_approval_updates"].append({"group": gid, "drift_percent": round(100 * shift, 2), "reason": "reviewed_anchor_shift" if shift > .15 else "reapproval_required"})
    result["aggregates"] = active
    # Regression anchors remain exclusively in the approved table; candidates
    # require the same explicit --group approval as scalar rates.
    result["candidate_mixed_updates"] = []
    if isinstance(approved_doc, dict):
        kept = []
        for entry in mixed:
            old = next((x for x in approved_doc.get("approved", []) if x.get("status") == "approved" and x.get("level") == "robot_dock_mixed" and x.get("model_id") == entry.get("model_id") and x.get("dock_variant") == entry.get("dock_variant")), None)
            if old is None:
                kept.append(entry)
                continue
            params = entry.get("parameters") or {}
            old_params = {f"ml_per_m2:{k}": v for k, v in (old.get("setting_rates") or {}).items()}
            if old.get("wash_volume_ml") is not None:
                old_params["ml_per_wash"] = old["wash_volume_ml"]
            if params != old_params or old.get("capacity_basis") != entry.get("capacity_basis"):
                shift = max((abs(v / old_params[k] - 1) for k, v in params.items() if old_params.get(k)), default=0)
                gid = f"robot_dock_mixed:{entry['model_id']}:{entry['dock_variant']}"
                suspicious = shift > .15 or any(k not in params for k in old_params)
                if suspicious and gid not in reviewed_groups:
                    result["held_for_review"].append({"group": gid, "reason": "anchor_shift"})
                    continue
                result["candidate_mixed_updates"].append(entry)
                result["pending_approval_updates"].append({"group": gid, "drift_percent": round(100 * shift, 2), "reason": "reviewed_anchor_shift" if suspicious else "reapproval_required"})
        result["mixed_tank_estimates"] = kept
    result["batch"] = {"after_week": after_week, "through_week": through_week}
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate and write VWM community aggregate JSON.")
    parser.add_argument("input_path", help="Path to export JSON, or '-' with --pages-stdin")
    parser.add_argument("output_path", help="Destination path for community_aggregates.json")
    parser.add_argument("--previous", help="Optional path to previous aggregates JSON for poisoning checks")
    parser.add_argument("--min-robots", type=int, default=MIN_INSTALLS)
    parser.add_argument("--pages-stdin", action="store_true", help="Read a complete reserved export from stdin")
    parser.add_argument("--after-week", help="Exclusive start of atomically reserved closed weeks")
    parser.add_argument("--through-week", help="Inclusive end of atomically reserved closed weeks")
    parser.add_argument("--approved", help="Existing explicitly approved rates")
    parser.add_argument("--reviewed-group", action="append", default=[], help="Explicitly release a privately reviewed held group for approval")
    args = parser.parse_args(argv)

    out_path = Path(args.output_path)
    previous_doc = None
    prev_path = Path(args.previous) if args.previous else (out_path if out_path.is_file() else None)
    if prev_path and prev_path.is_file():
        previous_doc = json.loads(prev_path.read_text(encoding="utf-8"))

    if args.pages_stdin:
        raw_text = sys.stdin.read().strip()
        if not raw_text:
            print("error: empty stdin for --pages-stdin", file=sys.stderr)
            return 2
        rows = []
        complete = False
        for line in raw_text.splitlines():
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                print("error: invalid page JSON", file=sys.stderr)
                return 2
            if complete:
                print("error: data after completion marker", file=sys.stderr)
                return 2
            if obj == {"complete": True}:
                complete = True
            elif isinstance(obj, dict) and isinstance(obj.get("rows"), list):
                rows.extend(obj["rows"])
            else:
                print("error: invalid export page", file=sys.stderr)
                return 2
        if not complete:
            print("error: missing completion marker", file=sys.stderr)
            return 2
        if not args.after_week or not args.through_week:
            print("error: a reserved closed week range is required", file=sys.stderr)
            return 2
        try:
            approved_doc = json.loads(Path(args.approved).read_text(encoding="utf-8")) if args.approved else None
            result = aggregate_closed_batch(rows, after_week=args.after_week, through_week=args.through_week, approved_doc=approved_doc, reviewed_groups=set(args.reviewed_group))
        except (ValueError, OSError, TypeError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    else:
        print("error: public aggregation requires --pages-stdin and a reserved closed batch", file=sys.stderr)
        return 2
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(out_path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp_path.replace(out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
