"""Synthetic regression and export completeness checks."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "tools/community_intake/aggregator.py"
spec = importlib.util.spec_from_file_location("o5_agg", PATH)
agg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agg)


def records(n, inverted=False):
    out = []
    for i in range(n):
        comps = []
        factor = 0.9 + (i % 7) * .035
        for j, level in enumerate(("low", "medium", "high")):
            rate = (14, 10, 7)[j] if inverted else (7, 10, 14)[j]
            comps.append({"measurement_source": "real_sensor", "measured_water_ml_rounded": (rate * 100 + 100) * factor,
                          "components": [{"area_m2_rounded": 100, "settings": {"route": "standard", "water_level": level}, "wash_count_completed": 1}]})
        # Distinguish wash coefficient from consumption.
        comps.append({"measurement_source": "real_sensor", "measured_water_ml_rounded": 1200 * factor,
                      "components": [{"area_m2_rounded": 100, "settings": {"route": "standard", "water_level": "medium"}, "wash_count_completed": 2}]})
        out.append({"contributor_id": str(i), "tank_compositions": comps})
    return out


def test_minimum_robots_and_order():
    assert agg.solve_mixed_tank_regression(records(19), min_robots=5)["status"] == "insufficient_data"
    fit = agg.solve_mixed_tank_regression(records(24))
    assert fit["status"] == "ok", fit
    assert 35 <= fit["uncertainty_percent"] <= 75
    assert agg.solve_mixed_tank_regression(records(24, True))["status"] != "ok"


def test_cluster_bootstrap_weights_one_robot_not_each_tank():
    data = records(24)
    base = agg.solve_mixed_tank_regression(data)
    data[0]["tank_compositions"] *= 10
    fit = agg.solve_mixed_tank_regression(data)
    assert fit["status"] == "ok"
    assert abs(base["parameters"]["ml_per_m2:standard:medium"] - fit["parameters"]["ml_per_m2:standard:medium"]) < .1


def test_pages_require_one_final_marker(tmp_path):
    output = tmp_path / "aggregate.json"
    output.write_text("unchanged")
    page = json.dumps({"rows": []})
    marker = json.dumps({"complete": True})
    for payload in (page, marker + "\n" + page, marker + "\n" + marker, page + "\n{" ):
        result = subprocess.run([sys.executable, str(PATH), "--pages-stdin", "--after-week", "2026-W52", "--through-week", "2027-W01", "-", str(output)], input=payload, text=True, capture_output=True)
        assert result.returncode != 0
        assert output.read_text() == "unchanged"
    output.unlink()
    result = subprocess.run([sys.executable, str(PATH), "--pages-stdin", "--after-week", "2026-W52", "--through-week", "2027-W01", "-", str(output)], input=page + "\n" + marker, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr


def batch_rows(levels):
    out = []
    for i, level in enumerate(levels):
        rec = {"schema_version": 1, "robot": {"model_id": "m", "dock_variant": "d", "family": "f", "mop_system": "pad"},
               "buckets": [{"usage_ml_per_m2": 7 + i * .3, "tank_count": 2, "settings": {"water_level": level}}]}
        out.append({"ephemeral_id": f"{i + 1:032x}", "first_received_week": "2027-W01", "payload_json": json.dumps(rec)})
    return out


def test_atom_partition_suppresses_5_plus_5_in_11():
    out = agg.aggregate_closed_batch(batch_rows(["low"] * 5 + ["high"] * 5 + ["medium"]), after_week="2026-W52", through_week="2027-W01")
    assert sum(e["level"] == "robot_dock_settings" for e in out["aggregates"]) <= 1
    assert out["dropped_below_threshold"] == 0


def test_atom_partition_accepts_disjoint_and_identical_cohorts():
    out = agg.aggregate_closed_batch(batch_rows(["low"] * 5 + ["high"] * 5), after_week="2026-W52", through_week="2027-W01")
    assert sum(e["level"] == "robot_dock_settings" for e in out["aggregates"]) == 2
    assert any(e["level"] == "robot_dock" for e in out["aggregates"])
    identical = agg.aggregate_closed_batch(batch_rows(["low"] * 5), after_week="2026-W52", through_week="2027-W01")
    assert any(e["level"] == "robot_dock_settings" for e in identical["aggregates"])
    assert any(e["level"] == "robot_dock" for e in identical["aggregates"])


def test_rejects_replayed_or_missing_first_week():
    import pytest
    rows = batch_rows(["low"] * 5)
    with pytest.raises(ValueError):
        agg.aggregate_closed_batch(rows, after_week="2027-W01", through_week="2027-W02")
    del rows[0]["first_received_week"]
    with pytest.raises(ValueError):
        agg.aggregate_closed_batch(rows, after_week="2026-W52", through_week="2027-W01")


def test_approval_is_explicit_and_next_batch_compares_approved_value():
    spec2 = importlib.util.spec_from_file_location("o6_approve", ROOT / "tools/community_intake/approve_rates.py")
    approval = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(approval)
    first = agg.aggregate_closed_batch(batch_rows(["low"] * 10), after_week="2026-W52", through_week="2027-W01")
    approved = approval.approve_aggregates(first, approve_preliminary=True)
    rows = batch_rows(["low"] * 10)
    for row in rows:
        row["first_received_week"] = "2027-W02"
        rec = json.loads(row["payload_json"])
        rec["buckets"][0]["usage_ml_per_m2"] += .5
        row["payload_json"] = json.dumps(rec)
    second = agg.aggregate_closed_batch(rows, after_week="2027-W01", through_week="2027-W02", approved_doc=approved)
    assert second["pending_approval_updates"]
    assert approval.approve_aggregates(second, existing_approved_doc=approved) == approved
    key = second["pending_approval_updates"][0]["group"]
    updated = approval.approve_aggregates(second, existing_approved_doc=approved, groups={key})
    assert next(e for e in updated["approved"] if approval.group_key(e) == key)["usage_ml_per_m2"] == next(e for e in second["candidate_updates"] if approval.group_key(e) == key)["usage_ml_per_m2"]


def test_distinct_mad_support_cannot_split_a_single_robot():
    rows = batch_rows(['low'] * 10)
    for i, row in enumerate(rows):
        rec = json.loads(row['payload_json'])
        rec['buckets'][0]['usage_ml_per_m2'] = 10 + i * .2
        rec['buckets'].append({'usage_ml_per_m2': 40 if i == 9 else 10 + i * .2,
                               'tank_count': 2, 'settings': {'water_level': 'high'}})
        row['payload_json'] = json.dumps(rec)
    out = agg.aggregate_closed_batch(rows, after_week='2026-W52', through_week='2027-W01')
    settings = [x['settings']['water_level'] for x in out['aggregates'] if x['level'] == 'robot_dock_settings']
    assert len(settings) <= 1


def test_measured_quality_cannot_reveal_single_robot():
    rows = batch_rows(['low'] * 10)
    for i, row in enumerate(rows):
        rec = json.loads(row['payload_json'])
        if i == 0:
            rec['robot']['capacity_basis'] = 'measured'
        row['payload_json'] = json.dumps(rec)
    out = agg.aggregate_closed_batch(rows, after_week='2026-W52', through_week='2027-W01')
    assert out['aggregates'] == []
    assert out['mixed_tank_estimates'] == []


def test_multiple_batches_anchor_drift_uniform_and_reapproval():
    spec2 = importlib.util.spec_from_file_location('o6_approve_rounds', ROOT / 'tools/community_intake/approve_rates.py')
    approval = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(approval)
    first = agg.aggregate_closed_batch(batch_rows(['low'] * 10), after_week='2026-W52', through_week='2027-W01')
    approved = approval.approve_aggregates(first, approve_preliminary=True)
    target = next(e for e in approved['approved'] if e['level'] == 'robot_dock')
    key = approval.group_key(target)
    anchor = target['usage_ml_per_m2']
    for week, delta in [(2, .5), (3, 1.0), (4, 1.5)]:
        rows = batch_rows(['low'] * 10)
        for row in rows:
            row['first_received_week'] = f'2027-W{week:02d}'
            rec = json.loads(row['payload_json'])
            rec['buckets'][0]['usage_ml_per_m2'] += delta
            row['payload_json'] = json.dumps(rec)
        out = agg.aggregate_closed_batch(rows, after_week=f'2027-W{week-1:02d}', through_week=f'2027-W{week:02d}', approved_doc=approved)
        assert next(e for e in out['aggregates'] if approval.group_key(e) == key)['usage_ml_per_m2'] == anchor
        if delta == 1.5:
            assert any(n['group'] == key for n in out['held_for_review'])
            assert not any(approval.group_key(e) == key for e in out['candidate_updates'])
            out = agg.aggregate_closed_batch(rows, after_week=f'2027-W{week-1:02d}', through_week=f'2027-W{week:02d}', approved_doc=approved, reviewed_groups={key})
        note = next(n for n in out['pending_approval_updates'] if n['group'] == key)
        candidate = next(e for e in out['candidate_updates'] if approval.group_key(e) == key)
        assert abs(note['drift_percent'] - 100 * abs(candidate['usage_ml_per_m2'] / anchor - 1)) < .02
        assert approval.approve_aggregates(out, existing_approved_doc=approved) == approved
    approved = approval.approve_aggregates(out, existing_approved_doc=approved, groups={key})
    assert next(e for e in approved['approved'] if approval.group_key(e) == key)['usage_ml_per_m2'] == candidate['usage_ml_per_m2']
    rows = batch_rows(['low'] * 10)
    for i, row in enumerate(rows):
        row['first_received_week'] = '2027-W05'
        rec = json.loads(row['payload_json'])
        rec['buckets'][0]['usage_ml_per_m2'] = 12 + .001 * i
        row['payload_json'] = json.dumps(rec)
    out = agg.aggregate_closed_batch(rows, after_week='2027-W04', through_week='2027-W05', approved_doc=approved)
    assert not out['candidate_updates']
    assert approval.approve_aggregates(out, existing_approved_doc=approved) == approved


def test_regression_feature_support_rejects_one_robot_difference():
    rows = batch_rows(['low'] * 24)
    synthetic = records(24)
    for i, row in enumerate(rows):
        rec = json.loads(row['payload_json'])
        rec['tank_compositions'] = synthetic[i]['tank_compositions']
        row['payload_json'] = json.dumps(rec)
    good = agg.aggregate_closed_batch(rows, after_week='2026-W52', through_week='2027-W01')
    assert good['mixed_tank_estimates']
    rec = json.loads(rows[-1]['payload_json'])
    rec['tank_compositions'].pop(2)
    rows[-1]['payload_json'] = json.dumps(rec)
    bad = agg.aggregate_closed_batch(rows, after_week='2026-W52', through_week='2027-W01')
    assert not bad['mixed_tank_estimates']


def test_public_counts_are_banded_and_quality_counts_omitted():
    for size in (9, 10):
        out = agg.aggregate_closed_batch(batch_rows(['low'] * size), after_week='2026-W52', through_week='2027-W01')
        assert out['aggregates']
        for entry in out['aggregates']:
            assert entry['robot_count'] % 5 == 0
            assert 'measured_robot_count' not in entry
            assert 'recent_count' not in entry
            assert 'install_count' not in entry


def test_mixed_anchor_holds_shift_until_explicit_review():
    spec2 = importlib.util.spec_from_file_location('o6_approve_mixed', ROOT / 'tools/community_intake/approve_rates.py')
    approval = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(approval)
    rows = batch_rows(['low'] * 24)
    for i, row in enumerate(rows):
        rec = json.loads(row['payload_json'])
        rec['tank_compositions'] = records(24)[i]['tank_compositions']
        row['payload_json'] = json.dumps(rec)
    first = agg.aggregate_closed_batch(rows, after_week='2026-W52', through_week='2027-W01')
    approved = approval.approve_aggregates(first, approve_preliminary=True)
    assert any(e['level'] == 'robot_dock_mixed' for e in approved['approved'])
    for row in rows:
        row['first_received_week'] = '2027-W02'
        rec = json.loads(row['payload_json'])
        for tank in rec['tank_compositions']:
            tank['measured_water_ml_rounded'] *= 1.3
        row['payload_json'] = json.dumps(rec)
    key = 'robot_dock_mixed:m:d'
    held = agg.aggregate_closed_batch(rows, after_week='2027-W01', through_week='2027-W02', approved_doc=approved)
    assert any(x['group'] == key for x in held['held_for_review'])
    assert not held['candidate_mixed_updates']
    assert approval.approve_aggregates(held, existing_approved_doc=approved, groups={key}) == approved
    reviewed = agg.aggregate_closed_batch(rows, after_week='2027-W01', through_week='2027-W02', approved_doc=approved, reviewed_groups={key})
    assert reviewed['candidate_mixed_updates']
    updated = approval.approve_aggregates(reviewed, existing_approved_doc=approved, groups={key})
    assert next(e for e in updated['approved'] if e['level'] == 'robot_dock_mixed')['usage_ml_per_m2'] > next(e for e in approved['approved'] if e['level'] == 'robot_dock_mixed')['usage_ml_per_m2']
