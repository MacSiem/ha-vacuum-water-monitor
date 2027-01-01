"""Offline cursor, SQL and workflow contract tests; no Worker service is started."""
import pathlib
import sqlite3
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = ROOT / 'tools/community_intake/worker/src/index.js'
SCHEMA = ROOT / 'tools/community_intake/worker/schema.sql'
WORKFLOW = ROOT / 'tools/community_intake/github-action-daily-aggregate.yml'


class WorkerOffline(unittest.TestCase):
    def test_cursor_confidentiality_randomness_and_tamper(self):
        code = f'''import assert from "node:assert/strict";
import {{newExportState, exportCursor}} from {str(JS.as_uri())!r};
let a = newExportState("2026-W52", "2027-W01", 0, "2027-W02"), b = newExportState("2026-W52", "2027-W01", 0, "2027-W02");
assert.notEqual(a.salt,b.salt);
a.position=123456; let c=await exportCursor("x".repeat(32),a);
assert.ok(!c.includes("123456")); assert.deepEqual(await exportCursor("x".repeat(32),null,c),a);
await assert.rejects(exportCursor("x".repeat(32),null,(c[0]==="0"?"1":"0")+c.slice(1)));
await assert.rejects(exportCursor("y".repeat(32),null,c));
'''
        subprocess.run(['node', '--input-type=module', '-e', code], check=True)

    def test_atomic_tombstone_and_first_week(self):
        sql = sqlite3.connect(':memory:')
        sql.executescript(SCHEMA.read_text())
        post = ("INSERT INTO submissions (contributor_id, secret_hash, received_week, first_received_week, expires_at, payload_json) "
                "SELECT ?1, ?2, ?3, first_received_week, ?4, ?5 FROM contributor_first_seen WHERE contributor_id = ?6 AND NOT EXISTS (SELECT 1 FROM deleted_ids WHERE contributor_id IN (?6, ?1)) "
                "ON CONFLICT(contributor_id) DO UPDATE SET received_week=excluded.received_week, expires_at=excluded.expires_at, payload_json=excluded.payload_json "
                "WHERE submissions.secret_hash=excluded.secret_hash AND NOT EXISTS (SELECT 1 FROM deleted_ids WHERE contributor_id IN (?6, ?1))")
        source = JS.read_text()
        for part in ('SELECT ?1, ?2, ?3, first_received_week, ?4, ?5 FROM contributor_first_seen', 'ON CONFLICT(contributor_id) DO UPDATE', 'WHERE submissions.secret_hash=excluded.secret_hash'):
            self.assertIn(part, source)
        args = ('id', 'secret', '2027-W01', 999999, '{}', 'hash-id')
        sql.execute("INSERT INTO contributor_first_seen VALUES (?, ?)", ('hash-id', '2027-W01'))
        sql.execute(post, args)
        sql.execute(post, ('id', 'secret', '2027-W02', 999999, '{"new":1}', 'hash-id'))
        self.assertEqual(sql.execute('SELECT first_received_week FROM submissions').fetchone()[0], '2027-W01')
        sql.execute('DELETE FROM submissions WHERE contributor_id=?', ('id',))
        sql.execute(post, ('id', 'secret', '2027-W03', 999999, '{}', 'hash-id'))
        self.assertEqual(sql.execute('SELECT first_received_week FROM submissions').fetchone()[0], '2027-W01')
        sql.execute('INSERT INTO deleted_ids VALUES (?, ?)', ('hash-id', 9007199254740991))
        sql.execute('DELETE FROM submissions WHERE contributor_id=?', ('id',))
        self.assertEqual(sql.execute(post, args).rowcount, 0)
        sql.execute('INSERT INTO deleted_ids VALUES (?, ?)', ('hash-late', 9007199254740991))
        self.assertEqual(sql.execute(post, ('late', *args[1:5], 'hash-late')).rowcount, 0)
        self.assertEqual(sql.execute('UPDATE export_checkpoint SET through_week=? WHERE id=1 AND through_week=?', ('2027-W01', '1970-W01')).rowcount, 1)
        self.assertEqual(sql.execute('UPDATE export_checkpoint SET through_week=? WHERE id=1 AND through_week=?', ('2027-W01', '1970-W01')).rowcount, 0)
        sql.close()

    def test_workflow_syntax_and_gates(self):
        text = WORKFLOW.read_text()
        self.assertIn('set -euo pipefail', text)
        self.assertIn('{"complete":true}', text)
        self.assertIn('agg.wait() != 0', text)
        self.assertIn("steps.export.outputs.publish == 'true'", text)
        block = text.split('          python3 - "$EXPORT_URL" <<\'PY\'\n', 1)[1].split('\n          PY', 1)[0]
        code = '\n'.join(line[10:] for line in block.splitlines())
        compile(code, str(WORKFLOW), 'exec')

    def test_migration_from_old_and_fresh_schema(self):
        old = (ROOT / 'tests/fixtures/community_worker_schema_ae0c6ba.sql').read_text()
        migration = (ROOT / 'tools/community_intake/worker/migrations/0002_closed_cohorts.sql').read_text()
        for migrated in (False, True):
            db = sqlite3.connect(':memory:')
            if migrated:
                db.executescript(old)
                db.execute("INSERT INTO submissions VALUES ('legacy', 's', '2026-W52', 999999, '{}')")
                db.commit()
                db.executescript(migration)
                self.assertEqual(db.execute('SELECT first_received_week FROM submissions').fetchone()[0], '1970-W01')
                db.execute("DELETE FROM submissions WHERE contributor_id='legacy'")
                self.assertEqual(db.execute('SELECT contributor_id FROM legacy_contributors').fetchone()[0], 'legacy')
            else:
                db.executescript(SCHEMA.read_text())
                self.assertEqual(db.execute('SELECT count(*) FROM legacy_contributors').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT through_week FROM export_checkpoint').fetchone()[0], '1970-W01')
            db.execute('UPDATE export_revision SET revision = revision + 1')
            cas = db.execute("UPDATE export_checkpoint SET through_week='2027-W01' WHERE id=1 AND through_week='1970-W01' AND (SELECT revision FROM export_revision WHERE id=1)=0")
            self.assertEqual(cas.rowcount, 0)
            db.close()

    def test_legacy_delete_removes_clear_identifier(self):
        db = sqlite3.connect(':memory:')
        db.executescript(SCHEMA.read_text())
        db.execute("INSERT INTO submissions VALUES ('old-uuid', 's', '2026-W52', '1970-W01', 999999, '{}')")
        db.execute("INSERT INTO legacy_contributors VALUES ('old-uuid')")
        db.execute("INSERT INTO deleted_ids VALUES ('old-uuid', 42)")
        db.execute("INSERT INTO deleted_ids VALUES ('hashed-id', 9007199254740991)")
        db.execute("DELETE FROM submissions WHERE contributor_id='old-uuid'")
        db.execute("DELETE FROM legacy_contributors WHERE contributor_id='old-uuid'")
        db.execute("DELETE FROM deleted_ids WHERE contributor_id='old-uuid'")
        self.assertEqual(db.execute("SELECT count(*) FROM legacy_contributors").fetchone()[0], 0)
        self.assertEqual(db.execute("SELECT contributor_id FROM deleted_ids").fetchall(), [('hashed-id',)])
        source = JS.read_text()
        self.assertIn('DELETE FROM legacy_contributors WHERE contributor_id = ?1', source)
        self.assertIn('DELETE FROM deleted_ids WHERE contributor_id = ?1', source)
        db.close()

    def test_recovery_reuses_only_remote_branch(self):
        text = WORKFLOW.read_text()
        recovery = text.split('  recover-pr:', 1)[1]
        self.assertIn('git ls-remote --exit-code', recovery)
        self.assertIn('gh pr view "$BRANCH"', recovery)
        self.assertIn('--head "$BRANCH"', recovery)
        self.assertNotIn('git push', recovery)
        self.assertNotIn('aggregator.py', recovery)

    def test_private_review_binds_values_revision_and_anchors(self):
        import importlib.util
        import json
        spec = importlib.util.spec_from_file_location('review_held', ROOT / 'tools/community_intake/worker/review_held.py')
        review = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(review)
        anchor = {'status': 'approved', 'level': 'robot_dock', 'model_id': 'm', 'dock_variant': 'd', 'usage_ml_per_m2': 10}
        proposed = {'level': 'robot_dock', 'model_id': 'm', 'dock_variant': 'd', 'usage_ml_per_m2': 13}
        approved = {'approved': [anchor]}
        groups = {'robot_dock:m:d'}
        candidate = {'candidate_updates': [proposed]}
        details = review.evidence(candidate, approved, groups)
        self.assertEqual(details['robot_dock:m:d']['approved']['usage_ml_per_m2'], 10)
        digest = review.review_digest('synthetic', 'revision', b'code', json.dumps(approved).encode(), details)
        proposed['usage_ml_per_m2'] = 14
        changed = review.review_digest('synthetic', 'revision', b'code', json.dumps(approved).encode(), review.evidence(candidate, approved, groups))
        self.assertNotEqual(digest, changed)
        self.assertNotEqual(digest, review.review_digest('synthetic', 'other', b'code', json.dumps(approved).encode(), details))
        with self.assertRaises(ValueError):
            review.evidence(candidate, approved, {'missing'})
        mixed_anchor = {'status': 'approved', 'level': 'robot_dock_mixed', 'model_id': 'm', 'dock_variant': 'd'}
        mixed_candidate = {'model_id': 'm', 'dock_variant': 'd', 'parameters': {'ml_per_wash': 20}}
        self.assertIn('robot_dock_mixed:m:d', review.evidence({'candidate_mixed_updates': [mixed_candidate]}, {'approved': [mixed_anchor]}, {'robot_dock_mixed:m:d'}))

    def test_export_clients_use_descriptive_user_agent(self):
        workflow = WORKFLOW.read_text()
        self.assertIn('"User-Agent": "Vacuum-Water-Monitor-Aggregator/5.20.0"', workflow)
        self.assertIn('urllib.request.Request(url, headers=headers)', workflow)
        self.assertIn('urllib.request.Request(checkpoint_url, data=commit.encode("ascii"), headers=headers, method="POST")', workflow)
        review = (ROOT / 'tools/community_intake/worker/review_held.py').read_text()
        self.assertIn("'User-Agent': 'Vacuum-Water-Monitor-Review/5.20.0'", review)

    def test_export_url_is_pinned_before_requests(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('review_url_test', ROOT / 'tools/community_intake/worker/review_held.py')
        review = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(review)
        approved = 'https://vwm-intake.macsiem.dev/v1/export/page'
        self.assertEqual(review.validate_export_url(approved), approved)
        self.assertEqual(review.validate_export_url(approved + '/'), approved)
        for url in ('http://vwm-intake.macsiem.dev/v1/export/page',
                    'https://other.example/v1/export/page',
                    approved + '?x=1', approved + '#fragment',
                    'https://user:pass@vwm-intake.macsiem.dev/v1/export/page',
                    'https://vwm-intake.macsiem.dev:443/v1/export/page',
                    'https://vwm-intake.macsiem.dev.evil.example/v1/export/page'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                review.validate_export_url(url)
        source = (ROOT / 'tools/community_intake/worker/review_held.py').read_text()
        self.assertLess(source.index("base = validate_export_url(os.environ['EXPORT_URL'])"), source.index('request = urllib.request.Request(base'))
        workflow = WORKFLOW.read_text()
        self.assertIn('base_url = validate_export_url(sys.argv[1])', workflow)
        self.assertLess(workflow.index('base_url = validate_export_url(sys.argv[1])'), workflow.index('urllib.request.Request(url, headers=headers)'))
        self.assertIn('checkpoint_url = base_url[:-len("/page")] + "/checkpoint"', workflow)

    def test_review_and_workflow_opener_rejects_redirect_without_contact(self):
        import importlib.util
        import threading
        import urllib.error
        import urllib.request
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        spec = importlib.util.spec_from_file_location('review_redirect_test', ROOT / 'tools/community_intake/worker/review_held.py')
        review = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(review)
        hits = []
        class Destination(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(True)
                self.send_response(200)
                self.end_headers()
            def log_message(self, *args): pass
        target = ThreadingHTTPServer(('127.0.0.1', 0), Destination)
        class Redirect(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(307)
                self.send_header('Location', f'http://127.0.0.1:{target.server_port}/target')
                self.end_headers()
            def log_message(self, *args): pass
        origin = ThreadingHTTPServer(('127.0.0.1', 0), Redirect)
        threads = [threading.Thread(target=x.serve_forever, daemon=True) for x in (origin, target)]
        for thread in threads: thread.start()
        try:
            with self.assertRaises(urllib.error.HTTPError) as error:
                review.no_redirect_opener().open(f'http://127.0.0.1:{origin.server_port}/', timeout=2)
            self.assertEqual(error.exception.code, 307)
            self.assertEqual(hits, [])
        finally:
            for server in (origin, target): server.shutdown(); server.server_close()
            for thread in threads: thread.join()
        workflow = WORKFLOW.read_text()
        self.assertIn('opener = no_redirect_opener()', workflow)
        self.assertIn('opener.open(req, timeout=20)', workflow)
        self.assertIn('opener.open(request, timeout=20)', workflow)

    def test_workflow_failure_and_review_gates(self):
        text = WORKFLOW.read_text()
        self.assertIn('if agg.wait() != 0:', text)
        self.assertIn('if held:', text)
        self.assertIn('hmac.compare_digest(supplied, digest)', text)
        self.assertIn('requested != groups', text)
        self.assertLess(text.index('if held:'), text.index('urllib.request.Request(checkpoint_url'))
        self.assertIn('--reviewed-group', text)
        self.assertIn('review_revision', text)

if __name__ == '__main__':
    unittest.main()
