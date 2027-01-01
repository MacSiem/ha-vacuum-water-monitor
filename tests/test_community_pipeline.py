"""End-to-end tests for community intake pipeline: Worker schema, aggregator, poisoning, and 30-install simulation."""

from __future__ import annotations

import importlib.util
import json
import math
import random
import subprocess
import sys
import unittest
from pathlib import Path
from uuid import uuid4

REPO = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


cs = _load("vwm_cs_pipe", REPO / "custom_components/ha_vacuum_water_monitor/community_sharing.py")
agg = _load("vwm_agg_pipe", REPO / "tools/community_intake/aggregator.py")


class CommunityPipelineTests(unittest.TestCase):
    def _make_record(self, *, model_id="dreame_x50_ultra", family="dreame", dock="tank", mop="rotating_pads",
                     rate=10.5, tanks=6, basis="nominal_capacity", water_level="medium", cid=None,
                     measurement_source=None, run_mode="simultaneous", tank_compositions=None, recent_tanks=None):
        msrc = measurement_source or ("measured_volume" if basis == "measured" else "nominal_capacity")
        settings = {k: None for k in sorted(cs.SETTING_KEYS)}
        settings.update({
            "water_level": water_level,
            "route": "standard",
            "passes": "1",
            "cleaning_mode": "vac_and_mop",
            "wash_frequency": "by_area",
            "wash_mode": "standard",
            "wash_temperature": "normal",
        })
        return {
            "schema_version": 1,
            "licence": "CC-BY-4.0",
            "consent_version": cs.CONSENT_VERSION,
            "contributor_id": cid or str(uuid4()),
            "robot": {
                "model_id": model_id,
                "family": family,
                "dock_variant": dock,
                "dock_features": {"plumbed": dock == "plumbed", "hot_wash": True, "detergent_auto": False},
                "integration_id": "dreame_vacuum",
                "integration_version": "2.0.1",
                "firmware_version": "4.3.9",
                "app_version": "5.20.0",
                "mop_system": mop,
                "tracked_reservoir": "dock_clean",
                "capacity_ml": 4500,
                "capacity_basis": basis,
                "capacity_source": "sensor" if basis == "measured" else "catalog",
            },
            "buckets": [
                {
                    "settings": settings,
                    "mixed_settings": False,
                    "usage_ml_per_m2": rate,
                    "usage_ml_per_min": None,
                    "assumed_wash_ml_per_wash": 120.0,
                    "base_rate_ml_per_m2": 7.0,
                    "learned_factor": round(rate / 7.0, 3),
                    "tank_count": tanks,
                    "spread_percent": 6.0,
                    "post_learn_error_percent": 4.0,
                    "total_area_m2_rounded": 120,
                    "total_duration_min_rounded": 150,
                    "cleaning_run_count": tanks,
                    "tank_water_target_ml_rounded": 1200,
                    "predicted_water_ml_rounded": 1200,
                    "wash_count_completed": tanks * 2,
                    "wash_count_failed": 0,
                    "assumed_wash_water_ml_rounded": 1400,
                    "measured_water_ml_rounded": 1200 if msrc in {"real_sensor", "measured_volume"} else 0,
                    "other_dock_water_ml_rounded": 0,
                    "measurement_source": msrc,
                    "run_mode": run_mode,
                    "full_sources": {"hardware_pair": tanks},
                    "empty_sources": {"dock_alarm": 1},
                    "uncertain_cycle_share": 0.0,
                }
            ],
            "tank_compositions": list(tank_compositions or []),
            "recent_tanks": list(recent_tanks or []),
            "cumulative": {
                "tanks_total": tanks,
                "tanks_accepted": tanks,
                "tanks_unconfirmed_learned": 0,
                "tanks_unconfirmed_assumed_full": 0,
                "tanks_pre_learning": 0,
                "tanks_rejected": 0,
                "total_area_m2_rounded": 120,
                "total_duration_min_rounded": 150,
                "total_cleaning_runs": tanks,
                "wash_count_completed": tanks * 2,
                "wash_count_failed": 0,
                "tank_water_target_ml_rounded": 1200,
                "predicted_water_ml_rounded": 1200,
                "assumed_wash_water_ml_rounded": 1400,
                "measured_water_ml_rounded": 1200 if msrc in {"real_sensor", "measured_volume"} else 0,
                "other_dock_water_ml_rounded": 0,
            },
            "quality": {
                "uncertain_cycle_share": 0.0,
                "rejection_reasons": {},
                "unmapped_setting_fields": [],
                "trimmed_compositions_count": 0,
                "trimmed_recent_tanks_count": 0,
            },
        }

    def test_worker_js_rejects_bad_handles_overwrite_delete_and_kill_switch(self):
        worker_js = REPO / "tools/community_intake/worker/src/index.js"
        valid_payload = self._make_record(rate=9.8)
        ok, err = cs.validate_community_payload(valid_payload)
        self.assertTrue(ok, err)
        script = f"""
import assert from 'node:assert/strict';
import worker, {{ validatePayload }} from {json.dumps(worker_js.as_uri())};

const valid = {json.dumps(valid_payload)};
assert.deepEqual(validatePayload(valid), [true, null]);

// Unknown field rejected.
const withExtra = {{ ...valid, extra_field: 'leak' }};
assert.equal(validatePayload(withExtra)[0], false);

// Unrounded totals rejected.
const unrounded = structuredClone(valid);
unrounded.buckets[0].tank_water_target_ml_rounded = 1234;
assert.equal(validatePayload(unrounded)[0], false);

// Free-text model_id values rejected (J7).
for (const badModel of ['kuchnia-parter', 'aa.bb.cc.dd.ee.ff', 'sn123456789']) {{
  const bm = structuredClone(valid);
  bm.robot.model_id = badModel;
  assert.deepEqual(validatePayload(bm), [false, 'invalid_model_id']);
}}
for (const okModel of ['roborock.vacuum.a70', 'dreame.vacuum.r2538z', 'dreame_x50_ultra', 'unknown']) {{
  const om = structuredClone(valid);
  om.robot.model_id = okModel;
  assert.deepEqual(validatePayload(om), [true, null]);
}}

// Real SQLite-backed D1 test adapter loaded with schema.sql (K9).
const {{ DatabaseSync }} = await import('node:sqlite');
const fs = await import('node:fs');
const sql = new DatabaseSync(':memory:');
sql.exec(fs.readFileSync({json.dumps(str(REPO / "tools/community_intake/worker/schema.sql"))}, 'utf8'));
let queryCount = 0;
function makeD1(db) {{
  const stmt = (text, args = []) => ({{
    bind(...params) {{ return stmt(text, params); }},
    async first() {{ queryCount += 1; return db.prepare(text).get(...args) ?? null; }},
    async all() {{ queryCount += 1; return {{ results: db.prepare(text).all(...args) }}; }},
    async run() {{ queryCount += 1; const r = db.prepare(text).run(...args); return {{ success: true, meta: {{ changes: r.changes }} }}; }},
  }});
  return {{
    prepare(text) {{ return stmt(text); }},
    async batch(list) {{
      const out = [];
      for (const s of list) out.push(await s.run());
      return out;
    }},
  }};
}}
const rowCount = () => sql.prepare('SELECT COUNT(*) AS n FROM submissions').get().n;
const env = {{
  KILL_SWITCH: 'false',
  MAX_PAYLOAD_BYTES: '49152',
  RETENTION_SECONDS: '31536000',
  VWM_INTAKE_DB: makeD1(sql),
}};

const secret = 's'.repeat(32);
// 1. Valid POST stored.
let r = await worker.fetch(new Request('https://x/v1/summary', {{
  method: 'POST', headers: {{ 'Content-Type': 'application/json', 'X-VWM-Delete-Secret': secret }}, body: JSON.stringify(valid),
}}), env);
assert.equal(r.status, 200);
assert.equal(rowCount(), 1);

// 2. Duplicate contributor_id with same secret overwrites (1 robot = 1 vote).
const upd = structuredClone(valid);
upd.buckets[0].usage_ml_per_m2 = 10.2;
r = await worker.fetch(new Request('https://x/v1/summary', {{
  method: 'POST', headers: {{ 'Content-Type': 'application/json', 'X-VWM-Delete-Secret': secret }}, body: JSON.stringify(upd),
}}), env);
assert.equal(r.status, 200);
assert.equal(rowCount(), 1);

// 3. Wrong secret cannot overwrite or delete.
r = await worker.fetch(new Request('https://x/v1/summary/' + valid.contributor_id, {{
  method: 'DELETE', headers: {{ 'X-VWM-Delete-Secret': 'w'.repeat(32) }},
}}), env);
assert.equal(r.status, 403);
assert.equal(rowCount(), 1);

// 4. Oversized payload rejected (413).
const huge = JSON.stringify({{ ...valid, pad: 'a'.repeat(55000) }});
r = await worker.fetch(new Request('https://x/v1/summary', {{
  method: 'POST', headers: {{ 'Content-Type': 'application/json', 'X-VWM-Delete-Secret': secret }}, body: huge,
}}), env);
assert.equal(r.status, 413);

// 5. Unknown field rejected (400).
r = await worker.fetch(new Request('https://x/v1/summary', {{
  method: 'POST', headers: {{ 'Content-Type': 'application/json', 'X-VWM-Delete-Secret': secret }}, body: JSON.stringify(withExtra),
}}), env);
assert.equal(r.status, 400);

// 6. Valid DELETE removes record immediately.
r = await worker.fetch(new Request('https://x/v1/summary/' + valid.contributor_id, {{
  method: 'DELETE', headers: {{ 'X-VWM-Delete-Secret': secret }},
}}), env);
assert.equal(r.status, 200);
assert.equal(rowCount(), 0);

// 7. Kill switch returns stop on POST, while DELETE still deletes the record (J5).
// (Real HA rotates contributor_id after DELETE; use a fresh UUIDv4 here.)
const valid2 = {{ ...structuredClone(valid), contributor_id: crypto.randomUUID() }};
r = await worker.fetch(new Request('https://x/v1/summary', {{
  method: 'POST', headers: {{ 'Content-Type': 'application/json', 'X-VWM-Delete-Secret': secret }}, body: JSON.stringify(valid2),
}}), env);
assert.equal(r.status, 200);
assert.equal(rowCount(), 1);
r = await worker.fetch(new Request('https://x/v1/summary', {{ method: 'POST', body: '{{}}' }}), {{ ...env, KILL_SWITCH: 'true' }});
assert.deepEqual(await r.json(), {{ status: 'stop' }});
r = await worker.fetch(new Request('https://x/v1/summary/' + valid2.contributor_id, {{
  method: 'DELETE', headers: {{ 'X-VWM-Delete-Secret': secret }},
}}), {{ ...env, KILL_SWITCH: 'true' }});
assert.equal(r.status, 200);
assert.deepEqual(await r.json(), {{ status: 'deleted' }});
assert.equal(rowCount(), 0);

// 8. Rate limit uses CF-Connecting-IP (changing delete secret cannot bypass it, J8).
const valid3 = {{ ...structuredClone(valid), contributor_id: crypto.randomUUID() }};
const hits = new Map();
const rlEnv = {{
  ...env,
  RATE_LIMITER: {{
    async limit({{ key }}) {{
      const n = (hits.get(key) || 0) + 1;
      hits.set(key, n);
      return {{ success: n <= 2 }};
    }},
  }},
}};
for (let i = 0; i < 3; i += 1) {{
  const req = new Request('https://x/v1/summary', {{
    method: 'POST',
    headers: {{ 'Content-Type': 'application/json', 'CF-Connecting-IP': '203.0.113.10', 'X-VWM-Delete-Secret': ('x'.repeat(24) + i) }},
    body: JSON.stringify(valid3),
  }});
  const resp = await worker.fetch(req, rlEnv);
  if (i === 0) assert.equal(resp.status, 200);
  else if (i === 1) assert.equal(resp.status, 403);
  else assert.equal(resp.status, 429);
}}
const allRows = JSON.stringify(sql.prepare('SELECT * FROM submissions').all());
assert.ok(!allRows.includes('203.0.113.10'), 'IP leaked into D1');
console.log('WORKER_OK');
"""
        proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("WORKER_OK", proc.stdout)

    def test_aggregator_threshold_5_dedupe_and_poisoning_guard(self):
        # 4 installs -> below threshold, nothing published.
        four = [self._make_record(rate=10.0 + i * 0.2) for i in range(4)]
        out4 = agg.aggregate_records(four)
        self.assertEqual(out4["aggregates"], [])
        self.assertEqual(out4["raw_records_exported"], 0)
        self.assertGreater(out4["dropped_below_threshold"], 0)

        # Duplicate contributor_id still counts as 1 robot.
        dup = four + [dict(four[0])]
        self.assertEqual(agg.aggregate_records(dup)["aggregates"], [])

        # Sudden uniform poisoning burst (10 identical records shifting median sharply).
        prev = {"robot_dock:('dreame_x50_ultra', 'tank')": {"install_count": 6, "usage_ml_per_m2": 10.0}}
        poisoned = [self._make_record(rate=10.0 + i * 0.3) for i in range(6)] + [self._make_record(rate=35.0) for _ in range(10)]
        out_p = agg.aggregate_records(poisoned, previous_aggregates=prev)
        self.assertTrue(out_p["held_for_review"], out_p)

    def test_30_install_simulation_first_tank_error_improves(self):
        rng = random.Random(20261231)
        prior_rate = 7.0
        true_mean = 11.2  # 60% higher than generic class_prior!
        installs = []
        for _ in range(30):
            r = true_mean * math.exp(rng.gauss(0, 0.08))
            installs.append(self._make_record(rate=round(r, 2), tanks=6))
        result = agg.aggregate_records(installs)
        self.assertEqual(result["raw_records_exported"], 0)
        self.assertTrue(result["aggregates"])
        # Simulate maintainer approving the robot_dock aggregate.
        approved_entries = []
        for e in result["aggregates"]:
            e_app = dict(e)
            e_app["status"] = "approved"
            approved_entries.append(e_app)
        resolved = cs.resolve_hierarchical_rate(
            {"approved": approved_entries},
            model_id="dreame_x50_ultra",
            dock_variant="tank",
            mop_system="rotating_pads",
        )
        self.assertIsNotNone(resolved)
        # Measure first-tank absolute error across 20 held-out new robots.
        errs_before = []
        errs_after = []
        for _ in range(20):
            truth = true_mean * math.exp(rng.gauss(0, 0.08))
            errs_before.append(abs(prior_rate - truth) / truth * 100.0)
            errs_after.append(abs(resolved["usage_ml_per_m2"] - truth) / truth * 100.0)
        med_before = sorted(errs_before)[len(errs_before) // 2]
        med_after = sorted(errs_after)[len(errs_after) // 2]
        self.assertLess(med_after, med_before * 0.35, f"before={med_before:.1f}% after={med_after:.1f}%")
        self.assertLessEqual(med_after, 12.0)

    def test_j3_worker_export_aggregates_and_aggregator_cli(self):
        import tempfile

        worker_js = REPO / "tools/community_intake/worker/src/index.js"
        # 4 robots for small_model (must NOT be exported), 6 robots for dreame_x50_ultra (exported).
        records = [self._make_record(model_id="dreame_x50_ultra", family="dreame", rate=9.0 + i * 0.3) for i in range(6)]
        records += [self._make_record(model_id="roborock_s5_max", family="roborock", mop="pad", rate=6.0 + i * 0.2) for i in range(4)]
        records += [self._make_record(model_id="roborock_q_revo", family="roborock", mop="rotating_pads", rate=8.0 + i * 0.2) for i in range(5)]
        export_token = "tok_" + "x" * 32
        script = f"""
import assert from 'node:assert/strict';
import {{ DatabaseSync }} from 'node:sqlite';
import fs from 'node:fs';
import worker from {json.dumps(worker_js.as_uri())};

const recs = {json.dumps(records)};
const sql = new DatabaseSync(':memory:');
sql.exec(fs.readFileSync({json.dumps(str(REPO / "tools/community_intake/worker/schema.sql"))}, 'utf8'));
const nowSec = Math.floor(Date.now() / 1000);
const makeD1 = (db) => {{
  const stmt = (text, args = []) => ({{
    bind(...params) {{ return stmt(text, params); }},
    async first() {{ return db.prepare(text).get(...args) ?? null; }},
    async all() {{ return {{ results: db.prepare(text).all(...args) }}; }},
    async run() {{ const r = db.prepare(text).run(...args); return {{ success: true, meta: {{ changes: r.changes }} }}; }},
  }});
  return {{
    prepare(text) {{ return stmt(text); }},
    async batch(list) {{ const out = []; for (const s of list) out.push(await s.run()); return out; }},
  }};
}};
const env = {{
  KILL_SWITCH: 'false',
  EXPORT_TOKEN: {json.dumps(export_token)},
  VWM_INTAKE_DB: makeD1(sql),
}};

// Ingest through real POST /v1/summary
for (const r of recs) {{
  const resp = await worker.fetch(new Request('https://x/v1/summary', {{
    method: 'POST',
    headers: {{ 'Content-Type': 'application/json', 'X-VWM-Delete-Secret': 's'.repeat(32) }},
    body: JSON.stringify(r),
  }}), env);
  assert.equal(resp.status, 200, await resp.text());
}}
// Put synthetic records into a closed export week.
sql.prepare("UPDATE submissions SET first_received_week='2020-W01'").run();
// Add 1 expired row that must be excluded by /v1/export/page and purged by scheduled().
sql.prepare('INSERT INTO submissions (contributor_id, secret_hash, received_week, expires_at, payload_json) VALUES (?, ?, ?, ?, ?)')
  .run('00000000-0000-4000-8000-000000000099', 'h', '2025-W01', nowSec - 10, '{{}}');

// Auth & nonce checks on /v1/export/page
assert.equal((await worker.fetch(new Request('https://x/v1/export/page?nonce=nonce_1234567890'), env)).status, 401);
assert.equal((await worker.fetch(new Request('https://x/v1/export/page?nonce=nonce_1234567890', {{ headers: {{ Authorization: 'Bearer wrong' }} }}), env)).status, 403);
assert.equal((await worker.fetch(new Request('https://x/v1/export/page?nonce=short', {{ headers: {{ Authorization: 'Bearer ' + {json.dumps(export_token)} }} }}), env)).status, 400);

// Stream the closed cohort with opaque cursors, without contributor IDs.
const allRows = [];
let cursor = null;
let pages = 0;
while (true) {{
  const resp = await worker.fetch(new Request(`https://x/v1/export/page${{cursor ? '?cursor=' + cursor : ''}}`, {{
    headers: {{ Authorization: 'Bearer ' + {json.dumps(export_token)} }},
  }}), env);
  assert.equal(resp.status, 200);
  const text = await resp.text();
  for (const r of recs) assert.ok(!text.includes(r.contributor_id), 'leaked contributor_id in page');
  const page = JSON.parse(text);
  allRows.push(...page.rows);
  pages += 1;
  if (page.done) break;
  cursor = page.next_cursor;
}}
assert.equal(allRows.length, 15);
assert.equal(pages, 1);

// Scheduled batch purge deletes expired row.
await worker.scheduled({{}}, env);
assert.equal(sql.prepare('SELECT COUNT(*) AS n FROM submissions WHERE expires_at <= ?').get(nowSec).n, 0);
console.log(JSON.stringify(allRows));
"""
        proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        pages_rows = json.loads(proc.stdout)

        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "data" / "community_aggregates.json"
            # Stream rows into aggregator.py --pages-stdin strictly in memory (M5).
            res = subprocess.run(
                [sys.executable, str(REPO / "tools/community_intake/aggregator.py"), "--pages-stdin", "--after-week", "1970-W01", "--through-week", "2020-W52", "-", str(out_file)],
                input=json.dumps({"rows": pages_rows}) + "\n" + json.dumps({"complete": True}) + "\n",
                capture_output=True, text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertTrue(out_file.is_file())
            written = json.loads(out_file.read_text(encoding="utf-8"))
            self.assertEqual(written["raw_records_exported"], 0)
            self.assertTrue(any(a.get("model_id") == "dreame_x50_ultra" for a in written["aggregates"]))
            self.assertFalse(any(a.get("model_id") == "roborock_s5_max" for a in written["aggregates"]))

            # Missing input file exits non-zero.
            res3 = subprocess.run(
                [sys.executable, str(REPO / "tools/community_intake/aggregator.py"), str(Path(tmp) / "missing.json"), str(out_file)],
                capture_output=True, text=True,
            )
            self.assertNotEqual(res3.returncode, 0)

        # Action workflow streams via --pages-stdin (zero raw files on disk).
        yml = (REPO / "tools/community_intake/github-action-daily-aggregate.yml").read_text(encoding="utf-8")
        self.assertIn("--pages-stdin", yml)
        self.assertIn("git status --porcelain", yml)
        self.assertNotIn("raw_snapshot.json", yml)

    def test_j4_end_to_end_approved_community_rate_used_by_new_robot_only(self):
        import tempfile

        sys.path.insert(0, str(REPO / "tests"))
        from test_beta_runtime_path import BASE, discovery, run, sc
        from vwmruntimepkg import profiles as vp

        # 1. Aggregate 10 robots through lean Worker /v1/export/page -> aggregator.py aggregate_pages -> approved table.
        recs = [self._make_record(model_id="dreame_x50_ultra", family="dreame", dock="tank", mop="rotating_pads", rate=11.0 + (i % 5) * 0.2) for i in range(10)]
        rows = [{"ephemeral_id": f"{i+1:032x}", "received_week": "2027-W01", "payload_json": json.dumps(r)} for i, r in enumerate(recs)]
        table = agg.aggregate_pages(rows)
        # Unapproved table MUST NOT be applied.
        table_unapproved = {"schema_version": 1, "licence": "CC-BY-4.0", "approved": table["aggregates"]}
        # Approve entries (simulating maintainer PR merge).
        approved_entries = [{**a, "status": "approved"} for a in table["aggregates"]]
        table_approved = {"schema_version": 1, "licence": "CC-BY-4.0", "approved": approved_entries}

        ents = [
            dict(entity_id="vacuum.j4", platform="dreame_vacuum", device_id="d4", unique_id="j4"),
            dict(entity_id="sensor.j4_area", platform="dreame_vacuum", device_id="d4", translation_key="cleaned_area", unique_id="j4_a"),
            dict(entity_id="select.j4_mode", platform="dreame_vacuum", device_id="d4", translation_key="cleaning_mode", unique_id="j4_m"),
            dict(entity_id="select.j4_hum", platform="dreame_vacuum", device_id="d4", translation_key="mop_pad_humidity", unique_id="j4_h"),
        ]
        desc = discovery.discover_descriptors(
            ents,
            [dict(id="d4", manufacturer="Dreametech™", model="Dreame X50 Ultra")],
            {
                "sensor.j4_area": {"state": "0", "attributes": {"unit_of_measurement": "m²"}},
                "select.j4_mode": {"state": "sweeping_and_mopping", "attributes": {}},
                "select.j4_hum": {"state": "moist", "attributes": {}},
            },
        )[0]
        # Strip discovery-derived estimate fields so resolve_profile runs cleanly against patched table.
        raw_desc = {
            "vacuum_entity": "vacuum.j4",
            "manufacturer": "Dreametech™",
            "model": "Dreame X50 Ultra",
            "integration_adapter": "dreame_vacuum",
            "area_sensor": "sensor.j4_area",
            "cleaning_mode_entity": "select.j4_mode",
            "mop_intensity_entity": "select.j4_hum",
        }

        class _SObj:
            def __init__(self, st, attrs=None):
                self.state = str(st)
                self.attributes = dict(attrs or {})

        class _H:
            def __init__(self, area, hum="moist"):
                self.states = {
                    "vacuum.j4": _SObj("cleaning", {"status": "mopping"}),
                    "sensor.j4_area": _SObj(str(area), {"unit_of_measurement": "m²"}),
                    "select.j4_mode": _SObj("sweeping_and_mopping"),
                    "select.j4_hum": _SObj(hum),
                }

        def _drive(dev, init_state):
            st = dict(init_state)
            st, _ = tick.tick_device(_H(0), dev, st, now_ts=1000)
            st, _ = tick.tick_device(_H(10), dev, st, now_ts=61000)
            return st

        from vwmruntimepkg import tick

        saved_table = vp.COMMUNITY_APPROVED_RATES
        try:
            # Unapproved entries ignored.
            vp.COMMUNITY_APPROVED_RATES = table_unapproved
            dev_unapp = sc.apply_custom_calibration(sc.build_vacuum_devices({}, {}, [raw_desc])[0], {})
            self.assertEqual(dev_unapp["estimate_basis"], "class_prior")

            # Approved table applies to a brand-new robot through build_vacuum_devices + tick_device!
            vp.COMMUNITY_APPROVED_RATES = table_approved
            dev_new = sc.apply_custom_calibration(sc.build_vacuum_devices({}, {}, [raw_desc])[0], {})
            self.assertEqual(dev_new["estimate_basis"], "community_aggregate")
            self.assertAlmostEqual(dev_new["usage_ml_per_m2"]["default"], 11.4, places=1)

            st_new = _drive(dev_new, {**BASE, "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True})
            est_new = sc.estimate_water_state(dev_new, st_new, {})
            self.assertAlmostEqual(st_new["used_ml"], 114.0, places=1)
            self.assertEqual(est_new["estimate_basis"], "community_aggregate")
            self.assertEqual(est_new["uncertainty_percent"], 35)

            # Already-learned robot (NO prior snapshot) keeps its pre-community class_prior (7.0 ml/m2 * 1.4 = 98 ml for 10 m2).
            st_learned = _drive(
                dev_new,
                {**BASE, "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True,
                 "calibration_samples": 6, "calibration_factor": 1.4},
            )
            self.assertAlmostEqual(st_learned["used_ml"], 98.0, places=1)
            self.assertEqual(st_learned["learned_base_rates"]["estimate_basis"], "class_prior")

            # User custom rate always wins over approved community rate.
            user_settings = {"custom_calibration": {"entity:vacuum.j4": {"usage_ml_per_m2": {"default": 8.0}, "calibration_scope": "floor_only"}}}
            dev_user = sc.apply_custom_calibration(sc.build_vacuum_devices(user_settings, {}, [raw_desc])[0], user_settings)
            self.assertEqual(dev_user["usage_ml_per_m2"]["default"], 8.0)
            self.assertEqual(dev_user["accounting_evidence"], "user_calibration")
        finally:
            vp.COMMUNITY_APPROVED_RATES = saved_table

    def test_k4_real_device_dock_variant_approval_cli_and_minor_drift(self):
        import tempfile
        sys.path.insert(0, str(REPO / "tests"))
        from test_beta_runtime_path import BASE, descriptor, effective, hass, sc, tick
        from vwmruntimepkg import profiles as vp
        approve_mod = _load("vwm_approve_k4", REPO / "tools/community_intake/approve_rates.py")

        # 1. Real class_prior roborock device (dock_clean -> tank) resolves identical dock_variant in payload and lookup.
        class_pk = "roborock_q_revo"
        mid = vp.CATALOG[class_pk]["model_ids"][0].split(".")[-1]
        real_dev = effective({}, descriptor(mid))
        self.assertEqual(real_dev["estimate_basis"], "class_prior")
        self.assertEqual(cs.resolve_dock_variant(real_dev), "tank")
        payloads = []
        for i in range(10):
            st = {
                "calibration_samples": 4,
                "calibration_factor": round(1.4 + i * 0.03, 3),
                "calibration_history": [
                    {"accepted": True, "error_percent": 3.0, "predicted_ml": 1000, "target_ml": 1000,
                     "factor_before": round(1.4 + i * 0.03, 3), "area_m2": 100, "water_ml": 1000, "session_count": 2,
                     "base_rate_ml_per_m2": 7.0, "mixed_settings": False,
                     "settings_combo": {**cs._empty_settings(), "route": "standard", "water_level": "medium"}}
                    for _ in range(4)
                ],
            }
            p = cs.build_community_payload(real_dev, st, contributor_id=str(uuid4()), app_version="5.20.0")
            self.assertEqual(p["robot"]["dock_variant"], "tank")
            ok, err = cs.validate_community_payload(p)
            self.assertTrue(ok, err)
            payloads.append(p)

        rows = [{"ephemeral_id": f"{i+1:032x}", "received_week": "2027-W01", "first_received_week": "2027-W01", "payload_json": json.dumps(p)} for i, p in enumerate(payloads)]
        agg_doc = agg.aggregate_closed_batch(rows, after_week="2026-W52", through_week="2027-W01")
        with tempfile.TemporaryDirectory() as td:
            agg_p = Path(td) / "aggregates.json"
            app_p = Path(td) / "approved.json"
            agg_p.write_text(json.dumps(agg_doc), encoding="utf-8")
            self.assertEqual(approve_mod.main([str(agg_p), str(app_p), "--all-preliminary"]), 0)
            loaded = vp.load_community_approved_rates(app_p)
            self.assertTrue(loaded["approved"])
            for item in agg_doc["aggregates"]:
                item["status"] = "approved"
            agg_p.write_text(json.dumps(agg_doc), encoding="utf-8")
            self.assertTrue(vp.load_community_approved_rates(agg_p)["approved"])

            # A separate closed cohort cannot silently replace an approved anchor.
            rows2 = [{**row, "ephemeral_id": f"{i+101:032x}", "first_received_week": "2027-W02"} for i, row in enumerate(rows)]
            res2 = agg.aggregate_closed_batch(rows2, after_week="2027-W01", through_week="2027-W02", approved_doc=loaded)
            self.assertTrue(any(e["status"] == "approved" for e in res2["aggregates"]))

            saved = vp.COMMUNITY_APPROVED_RATES
            vp.COMMUNITY_APPROVED_RATES = loaded
            try:
                new_dev = effective({}, descriptor(mid))
                self.assertEqual(new_dev["estimate_basis"], "community_aggregate")
                st = {**BASE, "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True}
                st, _ = tick.tick_device(hass(area="0", status="cleaning", vac="cleaning"), new_dev, st, now_ts=10000)
                st, _ = tick.tick_device(hass(area="10", status="cleaning", vac="cleaning"), new_dev, st, now_ts=70000)
                self.assertGreater(st["used_ml"], 90.0)
                self.assertEqual(sc.estimate_water_state(new_dev, st, {})["estimate_basis"], "community_aggregate")
            finally:
                vp.COMMUNITY_APPROVED_RATES = saved

    def test_k7_poisoning_burst_with_identical_fakes_is_held(self):
        def run_worker(recs):
            rows = [{"ephemeral_id": f"{i+1:032x}", "received_week": "2027-W01", "payload_json": json.dumps(r)} for i, r in enumerate(recs)]
            return agg.aggregate_pages(rows)

        real = [self._make_record(rate=round(8.0 + i * 0.4, 2)) for i in range(10)]
        d0 = run_worker(real)
        self.assertEqual(d0["held_for_review"], [])
        self.assertTrue(d0["aggregates"])

        # 10 real + 10x12.0, 10 real + 30x12.0, 10 real + 30x30.0 MUST all be held!
        for n_fake, fake_rate in ((10, 12.0), (30, 12.0), (30, 30.0)):
            with self.subTest(n_fake=n_fake, fake_rate=fake_rate):
                d1 = agg.aggregate_pages(
                    [{"ephemeral_id": f"{i+1:032x}", "received_week": "2027-W01", "payload_json": json.dumps(r)} for i, r in enumerate(real + [self._make_record(rate=fake_rate) for _ in range(n_fake)])],
                    previous_doc=d0,
                )
                self.assertTrue(d1["held_for_review"], f"burst {n_fake}x{fake_rate} bypassed poisoning guard")
                # Published entries retain previous safe median AND are NOT empty!
                self.assertTrue(d1["aggregates"], f"burst {n_fake}x{fake_rate} wiped published aggregates")
                for a in d1["aggregates"]:
                    self.assertLess(a["usage_ml_per_m2"], 10.5)

        # 10 real + 1 normal robot (9.9) MUST NOT be held.
        d_ok = agg.aggregate_pages(
            [{"ephemeral_id": f"{i+1:032x}", "received_week": "2027-W01", "payload_json": json.dumps(r)} for i, r in enumerate(real + [self._make_record(rate=9.9)])],
            previous_doc=d0,
        )
        self.assertEqual(d_ok["held_for_review"], [])

        # M6: 10 fakes within +/-1% MUST be held.
        fakes_1pct = [self._make_record(rate=round(12.0 * (1.0 + ((i % 3) - 1) * 0.01), 2)) for i in range(10)]
        d_1p = agg.aggregate_pages(
            [{"ephemeral_id": f"{i+1:032x}", "received_week": "2027-W01", "payload_json": json.dumps(r)} for i, r in enumerate(real + fakes_1pct)],
            previous_doc=d0,
        )
        self.assertTrue(d_1p["held_for_review"], d_1p)

        # M7: differencing protection (5->6 frozen, 5 model A + 1 model B suppresses family_mop, measured<5 omitted).
        five = [self._make_record(rate=r) for r in (8.0, 9.1, 10.3, 11.2, 12.7)]
        six = five + [self._make_record(rate=10.9)]
        e5 = run_worker(five)
        e6 = agg.aggregate_pages(
            [{"ephemeral_id": f"{i+1:032x}", "received_week": "2027-W01", "payload_json": json.dumps(r)} for i, r in enumerate(six)],
            previous_doc=e5,
        )
        r5 = next(e for e in e5["aggregates"] if e["level"] == "robot_dock")
        r6 = next(e for e in e6["aggregates"] if e["level"] == "robot_dock")
        self.assertEqual(r5["robot_count"], 5)
        self.assertEqual(r5["robot_count_band"], "5-9")
        self.assertEqual(r6["usage_ml_per_m2"], r5["usage_ml_per_m2"])
        self.assertEqual(r6["robot_count"], 5)
        # 5 model A + 1 rare model B in same family -> family_mop suppressed (diff = 1 < 5)!
        cross = run_worker(five + [self._make_record(rate=10.9, model_id="dreame_w10")])
        self.assertFalse(any(e["level"] == "family_mop" for e in cross["aggregates"]), cross["aggregates"])
        # 1 measured robot out of 5 -> measured_robot_count omitted!
        mm = [self._make_record(rate=r) for r in (8.0, 9.1, 10.3, 11.2)] + [self._make_record(rate=12.7, basis="measured")]
        em = run_worker(mm)
        self.assertTrue(all("measured_robot_count" not in e for e in em["aggregates"]))

        # M6: drip attack (1 fake/day for 25 days) MUST leave approved rate pinned at EXACT starting value!
        approve_mod = _load("vwm_approve_m6", REPO / "tools/community_intake/approve_rates.py")
        prev_doc = json.loads(json.dumps(d0))
        for e in prev_doc["aggregates"]:
            e["status"] = "approved"
            e["approved_usage_ml_per_m2"] = e["usage_ml_per_m2"]
        ap_doc = approve_mod.approve_aggregates(d0, approve_preliminary=True)
        pinned_rate = next(e["usage_ml_per_m2"] for e in ap_doc["approved"] if e["level"] == "robot_dock")
        rng_m6 = random.Random(2)
        fakes_drip = []
        for _day in range(25):
            fakes_drip.append(self._make_record(rate=round(12.0 * (1.0 + rng_m6.uniform(-0.06, 0.06)), 2)))
            prev_doc = agg.aggregate_pages(
                [{"ephemeral_id": f"{i+1:032x}", "received_week": "2027-W01", "payload_json": json.dumps(r)} for i, r in enumerate(real + fakes_drip)],
                previous_doc=prev_doc,
            )
            ap_doc = approve_mod.approve_aggregates(prev_doc, existing_approved_doc=ap_doc)
            cur = next(e["usage_ml_per_m2"] for e in ap_doc["approved"] if e["level"] == "robot_dock")
            self.assertEqual(cur, pinned_rate, f"day {_day}: approved rate drifted {pinned_rate} -> {cur}")

    def test_k8_route_scaling_and_no_double_intensity_on_approved_rate(self):
        sys.path.insert(0, str(REPO / "tests"))
        from test_beta_runtime_path import BASE, descriptor, effective, hass, tick
        from vwmruntimepkg import profiles as vp

        # Approved robot_dock_settings learned at water_level="high" (1.3x) and rate 13.0 ml/m2
        # -> normalized base must be 10.0 ml/m2, and route map scaled proportionally.
        class_pk = "roborock_q_revo"
        mid = vp.CATALOG[class_pk]["model_ids"][0].split(".")[-1]
        table = {
            "schema_version": 1,
            "approved": [
                {
                    "level": "robot_dock_settings",
                    "model_id": class_pk,
                    "dock_variant": "tank",
                    "settings": {**cs._empty_settings(), "route": "standard", "water_level": "high"},
                    "usage_ml_per_m2": 13.0,
                    "uncertainty_percent": 35,
                    "robot_count": 12,
                    "capacity_basis": "nominal_capacity",
                    "status": "approved",
                }
            ],
        }
        saved = vp.COMMUNITY_APPROVED_RATES
        vp.COMMUNITY_APPROVED_RATES = table
        try:
            dev = effective({}, descriptor(mid))
            self.assertEqual(dev["estimate_basis"], "community_aggregate")
            # standard = 10.0 (NOT 13.0!), deep = 10.0 * (10/7) = 14.286, fast = 10.0 * (5/7) = 7.143.
            self.assertAlmostEqual(dev["usage_ml_per_m2"]["standard"], 10.0, places=2)
            self.assertAlmostEqual(dev["usage_ml_per_m2"]["fast"], round(5.0 * 10.0 / 7.0, 3), places=2)
            self.assertAlmostEqual(dev["usage_ml_per_m2"]["deep"], round(10.0 * 10.0 / 7.0, 3), places=2)
            # Running 10 m2 at water_level="high" must charge 130 ml (10 * 13.0), NOT 169 ml (10 * 13 * 1.3)!
            st = {**BASE, "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True}
            st, _ = tick.tick_device(hass(area="0", intensity="high", status="cleaning", vac="cleaning"), dev, st, now_ts=10000)
            st, _ = tick.tick_device(hass(area="10", intensity="high", status="cleaning", vac="cleaning"), dev, st, now_ts=70000)
            self.assertAlmostEqual(st["used_ml"], 130.0, delta=0.5)
        finally:
            vp.COMMUNITY_APPROVED_RATES = saved

        # Worker & aggregator pooling into robot_dock normalizes high (13.0) back to standard (10.0).
        recs = [self._make_record(rate=round(13.0 + (i - 2) * 0.2, 2), water_level="high") for i in range(6)]
        out_agg = agg.aggregate_records(recs)
        dock_entry = next(e for e in out_agg["aggregates"] if e["level"] == "robot_dock")
        self.assertAlmostEqual(dock_entry["usage_ml_per_m2"], 10.0, delta=0.2)

    def test_l2_40_robots_mixed_settings_regression_and_l4_source_weighting(self):
        rng = random.Random(20270101)
        truth = {
            "ml_per_m2:standard:low": 5.0,
            "ml_per_m2:standard:medium": 7.5,
            "ml_per_m2:standard:high": 10.2,
            "ml_per_m2:deep:high": 14.0,
            "ml_per_wash": 120.0,
        }
        combo_keys = [
            ("standard", "low"),
            ("standard", "medium"),
            ("standard", "high"),
            ("deep", "high"),
        ]
        recs = []
        for r_idx in range(40):
            # Mix real_sensor (higher weight), nominal_capacity, and unconfirmed_repeatability.
            if r_idx < 10:
                src = "real_sensor"
                noise_sd = 0.03
            elif r_idx < 34:
                src = "nominal_capacity"
                noise_sd = 0.06
            else:
                src = "unconfirmed_repeatability"
                noise_sd = 0.10
            tcomps = []
            for t_idx in range(4):
                picked = rng.sample(combo_keys, k=2)
                if rng.random() < 0.35:
                    picked.append(rng.choice([c for c in combo_keys if c not in picked]))
                comps = []
                total_water = 0.0
                for rt, wl in picked:
                    area = rng.randint(4, 18) * 10
                    washes = rng.randint(1, 5)
                    total_water += area * truth[f"ml_per_m2:{rt}:{wl}"] + washes * truth["ml_per_wash"]
                    s = {k: None for k in sorted(cs.SETTING_KEYS)}
                    s.update({"route": rt, "water_level": wl, "cleaning_mode": "vac_and_mop"})
                    comps.append({
                        "settings": s,
                        "area_m2_rounded": area,
                        "duration_min_rounded": max(10, int(round(area * 1.1 / 10.0) * 10)),
                        "wash_count_completed": washes,
                        "wash_count_failed": 0,
                        "session_count": 2,
                        "assumed_floor_ml_rounded": 0,
                        "assumed_wash_ml_rounded": 0,
                        "merged_other": False,
                    })
                noisy_water = total_water * (1.0 + rng.gauss(0.0, noise_sd))
                # Inject 2 outlier tanks to verify Huber robustness.
                if r_idx in (15, 29) and t_idx == 0:
                    noisy_water *= 1.8
                rounded_w = max(100, int(round(noisy_water / 100.0) * 100))
                tcomps.append({
                    "tank_water_target_ml_rounded": rounded_w,
                    "predicted_water_ml_rounded": rounded_w,
                    "measured_water_ml_rounded": rounded_w if src == "real_sensor" else 0,
                    "other_dock_water_ml_rounded": 0,
                    "tank_status": "accepted" if src != "unconfirmed_repeatability" else "unconfirmed_learned",
                    "measurement_source": src,
                    "run_mode": "simultaneous",
                    "session_count": max(2, len(comps)),
                    "components": comps,
                })
            # Inject 1 rare setting seen on ONLY 3 robots (< 5) -> MUST NOT leak from regression!
            if r_idx < 3:
                s_rare = {k: None for k in sorted(cs.SETTING_KEYS)}
                s_rare.update({"route": "deep_plus", "water_level": "extreme"})
                tcomps.append({
                    "tank_water_target_ml_rounded": 3000,
                    "predicted_water_ml_rounded": 3000,
                    "measured_water_ml_rounded": 0,
                    "other_dock_water_ml_rounded": 0,
                    "tank_status": "accepted",
                    "measurement_source": "nominal_capacity",
                    "run_mode": "simultaneous",
                    "session_count": 2,
                    "components": [
                        {"settings": s_rare, "area_m2_rounded": 100, "duration_min_rounded": 100, "wash_count_completed": 2, "wash_count_failed": 0, "session_count": 2, "assumed_floor_ml_rounded": 0, "assumed_wash_ml_rounded": 0},
                        {"settings": {**s_rare, "route": "standard", "water_level": "low"}, "area_m2_rounded": 100, "duration_min_rounded": 100, "wash_count_completed": 2, "wash_count_failed": 0, "session_count": 2, "assumed_floor_ml_rounded": 0, "assumed_wash_ml_rounded": 0},
                    ],
                })
            recs.append(self._make_record(measurement_source=src, tank_compositions=tcomps))

        fit = agg.solve_mixed_tank_regression(recs)
        self.assertEqual(fit["status"], "ok", fit)
        self.assertEqual(fit["identifiability"], "good", fit)
        self.assertEqual(fit["robot_count"], 40)
        self.assertNotIn("ml_per_m2:deep_plus:extreme", fit["parameters"])
        for name, true_val in truth.items():
            est = fit["parameters"][name]
            err_pct = abs(est - true_val) / true_val * 100.0
            self.assertLess(err_pct, 12.0, f"{name}: true={true_val} est={est} err={err_pct:.1f}%")

        # Weak / collinear system (area always strictly proportional to washes) -> wide uncertainty.
        collinear = []
        for _ in range(8):
            s = {k: None for k in sorted(cs.SETTING_KEYS)}
            s.update({"route": "standard", "water_level": "low"})
            collinear.append(self._make_record(tank_compositions=[{
                "tank_water_target_ml_rounded": 1200, "predicted_water_ml_rounded": 1200,
                "measured_water_ml_rounded": 0, "other_dock_water_ml_rounded": 0,
                "tank_status": "accepted", "measurement_source": "nominal_capacity",
                "run_mode": "simultaneous", "session_count": 2,
                "components": [
                    {"settings": s, "area_m2_rounded": 100, "duration_min_rounded": 100, "wash_count_completed": 4, "wash_count_failed": 0, "session_count": 2, "assumed_floor_ml_rounded": 0, "assumed_wash_ml_rounded": 0},
                ],
            }]))
        weak_fit = agg.solve_mixed_tank_regression(collinear)
        self.assertEqual(weak_fit["identifiability"], "weak")
        self.assertGreaterEqual(weak_fit["uncertainty_percent"], 70)

        # L4 weighting: 2 real_sensor (3.0 -> 6.0) + 5 unconfirmed_repeatability (0.5 -> 2.5) + 1 unlearned (0.0)
        # Weighted median MUST follow real_sensor (~12.0), NOT unconfirmed (~8.0)!
        w_recs = (
            [self._make_record(rate=12.0 + i * 0.1, basis="measured", measurement_source="real_sensor") for i in range(2)]
            + [self._make_record(rate=8.0 + i * 0.1, basis="nominal_capacity", measurement_source="unconfirmed_repeatability") for i in range(5)]
            + [self._make_record(rate=50.0, basis="nominal_capacity", measurement_source="unlearned")]
        )
        w_out = agg.aggregate_records(w_recs)
        rd = next(e for e in w_out["aggregates"] if e["level"] == "robot_dock")
        self.assertEqual(rd["install_count"], 7)  # unlearned excluded
        self.assertGreater(rd["usage_ml_per_m2"], 11.5)

        # Reviewer BLOKER #1 exact reproduction:
        # 1 robot x 5 tanks [low, medium] + 4 robots x 1 tank [low, medium, extreme].
        # After dropping extreme (4 robots), only 1 distinct robot remains -> MUST return insufficient_data!
        s_low = {k: None for k in sorted(cs.SETTING_KEYS)}
        s_low.update({"route": "standard", "water_level": "low"})
        s_med = {**s_low, "water_level": "medium"}
        s_ext = {**s_low, "route": "deep_plus", "water_level": "extreme"}

        def _tc(combos, tgt=2000):
            return {
                "tank_water_target_ml_rounded": tgt, "predicted_water_ml_rounded": tgt,
                "measured_water_ml_rounded": 0, "other_dock_water_ml_rounded": 0,
                "tank_status": "accepted", "measurement_source": "nominal_capacity",
                "run_mode": "simultaneous", "session_count": max(2, len(combos)),
                "components": [
                    {"settings": c, "area_m2_rounded": 50 + idx * 10, "duration_min_rounded": 50,
                     "wash_count_completed": 1 + idx, "wash_count_failed": 0, "session_count": 1,
                     "assumed_floor_ml_rounded": 0, "assumed_wash_ml_rounded": 0}
                    for idx, c in enumerate(combos)
                ],
            }

        bloker_recs = [self._make_record(tank_compositions=[_tc([s_low, s_med], 1200 + i * 200) for i in range(5)])]
        bloker_recs += [self._make_record(tank_compositions=[_tc([s_low, s_med, s_ext], 2800)]) for _ in range(4)]
        b_fit = agg.solve_mixed_tank_regression(bloker_recs)
        self.assertEqual(b_fit["status"], "insufficient_data", b_fit)
        self.assertLess(b_fit["robot_count"], 5, b_fit)
        self.assertEqual(b_fit["parameters"], {}, b_fit)

        # Reviewer POWAZNY #3: process_export preserves mixed_tank_estimates >= min_robots and drops < min_robots.
        pe = agg.process_export({
            "schema_version": 1, "raw_records_exported": 0, "aggregates": [],
            "mixed_tank_estimates": [
                {"model_id": "dreame_x50_ultra", "dock_variant": "tank", "robot_count": 8, "parameters": {"ml_per_wash": 120.0}},
                {"model_id": "roborock_s5_max", "dock_variant": "tank", "robot_count": 3, "parameters": {"ml_per_wash": 99.0}},
            ],
        })
        self.assertEqual(len(pe["mixed_tank_estimates"]), 1)
        self.assertEqual(pe["mixed_tank_estimates"][0]["model_id"], "dreame_x50_ultra")

        # Worker BLOKER #1 + tombstone #9 test against lean M5 /v1/export/page.
        worker_js = REPO / "tools/community_intake/worker/src/index.js"
        js = f"""
import assert from 'node:assert/strict';
import {{ DatabaseSync }} from 'node:sqlite';
import fs from 'node:fs';
import worker from {json.dumps(worker_js.as_uri())};
const sql = new DatabaseSync(':memory:');
sql.exec(fs.readFileSync({json.dumps(str(REPO / "tools/community_intake/worker/schema.sql"))}, 'utf8'));
const makeD1 = (db) => {{
  const stmt = (text, args = []) => ({{
    bind(...params) {{ return stmt(text, params); }},
    async first() {{ return db.prepare(text).get(...args) ?? null; }},
    async all() {{ return {{ results: db.prepare(text).all(...args) }}; }},
    async run() {{ const r = db.prepare(text).run(...args); return {{ success: true, meta: {{ changes: r.changes }} }}; }},
  }});
  return {{ prepare: stmt, async batch(list) {{ const out = []; for (const s of list) out.push(await s.run()); return out; }} }};
}};
const d1 = makeD1(sql);
const env = {{ KILL_SWITCH: 'false', MAX_PAYLOAD_BYTES: '49152', RETENTION_SECONDS: '31536000', EXPORT_TOKEN: 't'.repeat(32), VWM_INTAKE_DB: d1 }};
const lateRec = {json.dumps(self._make_record())};
const delR = await worker.fetch(new Request('https://x/v1/summary/' + lateRec.contributor_id, {{
  method: 'DELETE', headers: {{ 'X-VWM-Delete-Secret': 's'.repeat(32) }},
}}), env);
assert.equal(delR.status, 404);
const postR = await worker.fetch(new Request('https://x/v1/summary', {{
  method: 'POST', headers: {{ 'Content-Type': 'application/json', 'X-VWM-Delete-Secret': 's'.repeat(32) }}, body: JSON.stringify(lateRec),
}}), env);
assert.equal(postR.status, 409);
assert.equal(sql.prepare('SELECT COUNT(*) AS n FROM submissions WHERE contributor_id = ?').get(lateRec.contributor_id).n, 0);
console.log('REVIEW_FIXES_OK');
"""
        proc = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("REVIEW_FIXES_OK", proc.stdout)

    def test_m8_approved_mixed_regression_flows_to_new_robot_with_wash(self):
        import tempfile
        sys.path.insert(0, str(REPO / "tests"))
        from test_beta_runtime_path import BASE, descriptor, effective, hass, tick
        from vwmruntimepkg import profiles as vp
        approve_mod = _load("vwm_approve_m8", REPO / "tools/community_intake/approve_rates.py")

        # 1. Approve a mixed-tank regression estimate (ml/m2 + ml/wash) for roborock_q_revo.
        class_pk = "roborock_q_revo"
        mid = vp.CATALOG[class_pk]["model_ids"][0].split(".")[-1]
        agg_doc = {
            "schema_version": 1,
            "aggregates": [],
            "mixed_tank_estimates": [{
                "model_id": class_pk,
                "dock_variant": "tank",
                "identifiability": "good",
                "robot_count": 20,
                "uncertainty_percent": 25,
                "capacity_basis": "nominal_capacity",
                "parameters": {
                    "ml_per_m2:standard:low": 8.0,
                    "ml_per_m2:standard:medium": 12.0,
                    "ml_per_m2:standard:high": 16.0,
                    "ml_per_wash": 200.0,
                },
            }],
        }
        approved_doc = approve_mod.approve_aggregates(agg_doc, approve_preliminary=True)
        self.assertTrue(any(e["level"] == "robot_dock_mixed" and e.get("wash_volume_ml") == 200.0 for e in approved_doc["approved"]))

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "approved.json"
            p.write_text(json.dumps(approved_doc), encoding="utf-8")
            loaded = vp.load_community_approved_rates(p)
        saved = vp.COMMUNITY_APPROVED_RATES
        vp.COMMUNITY_APPROVED_RATES = loaded
        try:
            dev_new = effective({}, descriptor(mid))
            self.assertEqual(dev_new["estimate_basis"], "community_aggregate")
            self.assertEqual(dev_new["community_rate_level"], "robot_dock_mixed")
            self.assertAlmostEqual(dev_new["usage_ml_per_m2"]["standard"], 12.0, places=2)
            self.assertAlmostEqual(dev_new["wash_volume_ml"], 200.0, places=1)
            # Run 10 m2 + 1 wash on new robot -> 120 + 200 = 320 ml (NOT old prior 70 + 120 = 190 ml!).
            st = {**BASE, "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True}
            st, _ = tick.tick_device(hass(area="0", status="cleaning", vac="cleaning"), dev_new, st, now_ts=10000)
            st, _ = tick.tick_device(hass(area="10", status="cleaning", vac="cleaning"), dev_new, st, now_ts=70000)
            st, _ = tick.tick_device(hass(area="10", status="washing_the_mop", vac="returning"), dev_new, st, now_ts=130000)
            self.assertAlmostEqual(st["used_ml"], 320.0, delta=1.0)
            # Already-learned robot stays untouched on its pre_community_base_rates!
            st_l = {**BASE, "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True, "calibration_samples": 6, "calibration_factor": 1.0}
            st_l, _ = tick.tick_device(hass(area="0", status="cleaning", vac="cleaning"), dev_new, st_l, now_ts=10000)
            st_l, _ = tick.tick_device(hass(area="10", status="cleaning", vac="cleaning"), dev_new, st_l, now_ts=70000)
            self.assertLess(st_l["used_ml"], 90.0)
        finally:
            vp.COMMUNITY_APPROVED_RATES = saved

    def test_k10_worker_catalog_keys_exact_parity_and_rejects_arbitrary_brand_text(self):
        worker_js = REPO / "tools/community_intake/worker/src/index.js"
        py_keys = sorted(cs.CATALOG_MODEL_KEYS)
        js = f"""
import assert from 'node:assert/strict';
import {{ CATALOG_MODEL_KEYS, validatePayload }} from {json.dumps(worker_js.as_uri())};
const pyKeys = {json.dumps(py_keys)};
assert.deepEqual([...CATALOG_MODEL_KEYS].sort(), pyKeys);
const base = {json.dumps(self._make_record())};
for (const bad of ['xiaomi_salon_kasi', 'roborock_parter', 'dreame_kuchnia']) {{
  const p = structuredClone(base); p.robot.model_id = bad;
  assert.deepEqual(validatePayload(p), [false, 'invalid_model_id']);
}}
console.log('K10_OK');
"""
        proc = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("K10_OK", proc.stdout)

    def test_review_fixes_m6_m7_m8_m10_and_m5_worker_pagination(self):
        # 1. M6: approved cohort survives poisoning burst intact in aggregate_pages.
        real = [self._make_record(rate=round(8.0 + i * 0.4, 2)) for i in range(10)]
        rows0 = [{"ephemeral_id": f"{i+1:032x}", "received_week": "2027-W01", "payload_json": json.dumps(r)} for i, r in enumerate(real)]
        d0 = agg.aggregate_pages(rows0)
        d0_app = {**d0, "aggregates": [{**e, "status": "approved", "approved_usage_ml_per_m2": e["usage_ml_per_m2"]} for e in d0["aggregates"]]}
        fakes = [self._make_record(rate=12.0) for _ in range(15)]
        rows1 = [{"ephemeral_id": f"{i+1:032x}", "received_week": "2027-W01", "payload_json": json.dumps(r)} for i, r in enumerate(real + fakes)]
        d1 = agg.aggregate_pages(rows1, previous_doc=d0_app)
        self.assertTrue(d1["held_for_review"])
        self.assertEqual(len(d1["aggregates"]), len(d0_app["aggregates"]))
        for e in d1["aggregates"]:
            self.assertEqual(e["status"], "approved")
            self.assertLess(e["usage_ml_per_m2"], 10.5)

        # 2. M7: two-pass differencing suppresses family_mop(roborock, roller) with 5 roller A + 2 roller B + 5 pad A.
        m7_entries = [
            {"level": "robot_dock", "model_id": "roborock_qrevo_s", "dock_variant": "tank", "_family": "roborock", "_mop_system": "roller", "usage_ml_per_m2": 8.0, "robot_count": 5, "_raw_count": 5},
            {"level": "robot_dock", "model_id": "roborock_s7", "dock_variant": "tank", "_family": "roborock", "_mop_system": "pad", "usage_ml_per_m2": 7.0, "robot_count": 5, "_raw_count": 5},
            {"level": "family_mop", "family": "roborock", "mop_system": "roller", "usage_ml_per_m2": 8.1, "robot_count": 5, "_raw_count": 7},
        ]
        kept = agg._suppress_differencing(m7_entries, count_key="_raw_count", min_diff=5)
        self.assertFalse(any(e["level"] == "family_mop" for e in kept), kept)

        # 3. M7: carried-forward approved robot_dock keeps _raw_count so family_mop difference 12 - 10 = 2 is suppressed!
        rd_prev = {"level": "robot_dock", "model_id": "roborock_qrevo_s", "dock_variant": "tank", "usage_ml_per_m2": 8.0, "approved_usage_ml_per_m2": 8.0, "robot_count": 10, "robot_count_band": "10-14", "capacity_basis": "nominal_capacity", "status": "approved"}
        exp_doc = {
            "schema_version": 1, "min_robots": 5, "raw_records_exported": 0, "dropped_below_threshold": 0,
            "aggregates": [
                {"level": "robot_dock", "model_id": "roborock_qrevo_s", "dock_variant": "tank", "_family": "roborock", "_mop_system": "rotating_pads", "usage_ml_per_m2": 8.0, "robot_count": 10, "cohort_spread_percent": 5.0},
                {"level": "family_mop", "family": "roborock", "mop_system": "rotating_pads", "usage_ml_per_m2": 8.1, "robot_count": 12, "cohort_spread_percent": 5.0},
            ],
            "mixed_tank_estimates": [],
        }
        res_cf = agg.process_export(exp_doc, previous_doc={"aggregates": [rd_prev]}, min_robots=5)
        self.assertFalse(any(e["level"] == "family_mop" for e in res_cf["aggregates"]), res_cf["aggregates"])

        # 4. M10 & M8: merged_other rows excluded from regression, capacity_basis='measured' propagated, non-standard route applied.
        def _mix_rec(cid, src="real_sensor", merged=False, rt="deep"):
            return {
                "contributor_id": cid,
                "robot": {"model_id": "roborock_q_revo", "dock_variant": "tank"},
                "tank_compositions": [{
                    "tank_water_target_ml_rounded": 3000,
                    "measured_water_ml_rounded": 3000 if src == "real_sensor" else 0,
                    "tank_status": "accepted",
                    "measurement_source": src,
                    "session_count": 4,
                    "components": [
                        {"settings": {"route": rt, "water_level": "low"}, "area_m2_rounded": 100, "wash_count_completed": 2, "merged_other": False},
                        {"settings": {"route": rt, "water_level": "high"}, "area_m2_rounded": 100, "wash_count_completed": 3, "merged_other": merged},
                    ],
                }],
            }
        # Only merged_other rows -> insufficient_data (excluded).
        only_merged = [_mix_rec(f"{i+1:032x}", merged=True) for i in range(6)]
        self.assertEqual(agg.solve_mixed_tank_regression(only_merged, min_robots=5)["status"], "insufficient_data")
        # Clean measured rows -> capacity_basis='measured' propagated to approve_rates.
        clean_recs = []
        for i in range(20):
            cid = f"{i+1:032x}"
            for a1, a2, w1, w2 in ((80, 20, 1, 2), (20, 80, 2, 1), (60, 40, 3, 2), (40, 60, 1, 1)):
                target = a1 * 6.0 + a2 * 12.0 + (w1 + w2) * 180.0
                clean_recs.append({
                    "contributor_id": cid,
                    "tank_compositions": [{
                        "tank_water_target_ml_rounded": target,
                        "measured_water_ml_rounded": target,
                        "tank_status": "accepted",
                        "measurement_source": "real_sensor",
                        "session_count": 4,
                        "components": [
                            {"settings": {"route": "deep", "water_level": "low"}, "area_m2_rounded": a1, "wash_count_completed": w1, "merged_other": False},
                            {"settings": {"route": "deep", "water_level": "high"}, "area_m2_rounded": a2, "wash_count_completed": w2, "merged_other": False},
                        ],
                    }],
                })
        fit = agg.solve_mixed_tank_regression(clean_recs, min_robots=5)
        self.assertEqual(fit["status"], "ok")
        self.assertEqual(fit["capacity_basis"], "measured")
        approve_mod = _load("vwm_approve_rev", REPO / "tools/community_intake/approve_rates.py")
        app_m = approve_mod.approve_aggregates(
            {"aggregates": [], "mixed_tank_estimates": [{"model_id": "roborock_qrevo_s", "dock_variant": "tank", **fit}]},
            groups={"robot_dock_mixed:roborock_qrevo_s:tank"},
        )
        entry_m = app_m["approved"][0]
        self.assertEqual(entry_m["capacity_basis"], "measured")
        self.assertEqual(entry_m["base_route"], "deep")
        from vwmruntimepkg import profiles as vp
        from test_beta_runtime_path import descriptor, effective
        saved = vp.COMMUNITY_APPROVED_RATES
        vp.COMMUNITY_APPROVED_RATES = app_m
        try:
            dev_m = effective({}, descriptor("a104"))
            self.assertEqual(dev_m["community_rate_level"], "robot_dock_mixed")
            self.assertIn("low", dev_m["intensity_factor"])
            self.assertIn("high", dev_m["intensity_factor"])
            self.assertGreater(dev_m["intensity_factor"]["high"], dev_m["intensity_factor"]["low"])
        finally:
            vp.COMMUNITY_APPROVED_RATES = saved

        # 5. M5 Worker: authenticated export pagination > 10 pages never hits public 10/min limiter,
        # and short TTL (>= 60 s) never rounds expires_at into the past.
        worker_js = REPO / "tools/community_intake/worker/src/index.js"
        schema_sql = (REPO / "tools/community_intake/worker/schema.sql").read_text(encoding="utf-8")
        js = f"""
import assert from 'node:assert/strict';
import {{ DatabaseSync }} from 'node:sqlite';
import worker from {json.dumps(worker_js.as_uri())};
const db = new DatabaseSync(':memory:');
db.exec({json.dumps(schema_sql)});
const makeStmt = (sql) => {{
  const s = db.prepare(sql);
  return {{
    bind(...args) {{
      return {{
        async first() {{ return s.get(...args) ?? null; }},
        async all() {{ return {{ results: s.all(...args) }}; }},
        async run() {{ const r = s.run(...args); return {{ meta: {{ changes: r.changes }} }}; }},
      }};
    }},
  }};
}};
let rlCalls = 0;
const env = {{
  VWM_INTAKE_DB: {{ prepare: makeStmt, batch: async (arr) => Promise.all(arr.map(x => x.run())) }},
  EXPORT_TOKEN: 't'.repeat(32),
  RETENTION_SECONDS: '120',
  RATE_LIMITER: {{ async limit() {{ rlCalls++; return {{ success: rlCalls <= 10 }}; }} }},
}};
const sample = {json.dumps(self._make_record())};
const postRes = await worker.fetch(new Request('https://x.test/v1/summary', {{
  method: 'POST',
  headers: {{ 'Content-Type': 'application/json', 'X-VWM-Delete-Secret': 's'.repeat(32) }},
  body: JSON.stringify(sample),
}}), env);
assert.equal(postRes.status, 200);
const row = db.prepare('SELECT expires_at FROM submissions').get();
assert.ok(row.expires_at > Math.floor(Date.now() / 1000), 'short TTL must not expire in the past');
rlCalls = 0;
for (let i = 0; i < 15; i++) {{
  const r = await worker.fetch(new Request('https://x.test/v1/export/page', {{
    headers: {{ Authorization: 'Bearer ' + 't'.repeat(32) }},
  }}), env);
  assert.equal(r.status, 200, 'page ' + i + ' blocked');
}}
assert.equal(rlCalls, 0, 'authenticated export must not consume public rate limiter');
console.log('WORKER_REV_OK');
"""
        proc = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("WORKER_REV_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
