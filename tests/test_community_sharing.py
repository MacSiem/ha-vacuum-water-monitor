"""Tests for opt-in community sharing backend, privacy allowlist, consent gates, and hierarchy."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

REPO = Path(__file__).resolve().parents[1]
MOD_PATH = REPO / "custom_components/ha_vacuum_water_monitor/community_sharing.py"
spec = importlib.util.spec_from_file_location("vwm_community_sharing", MOD_PATH)
assert spec and spec.loader
cs = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = cs
spec.loader.exec_module(cs)


class _FakeResp:
    def __init__(self, status: int, body: dict | None = None):
        self.status = status
        self._body = body or {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def json(self, content_type=None):
        return self._body


class _SpySession:
    def __init__(self, status: int = 200, body: dict | None = None):
        self.calls: list[tuple[str, str, dict]] = []
        self.status = status
        self.body = body or {"status": "ok"}

    def post(self, url, json=None, headers=None, timeout=None, allow_redirects=True):
        self.calls.append(("POST", url, {"json": json, "headers": headers, "allow_redirects": allow_redirects}))
        return _FakeResp(self.status, self.body)

    def delete(self, url, headers=None, timeout=None, allow_redirects=True):
        self.calls.append(("DELETE", url, {"headers": headers, "allow_redirects": allow_redirects}))
        return _FakeResp(self.status, self.body)


def _sample_device_and_state():
    dev = {
        "vacuum_entity": "vacuum.salon_kasia_192_168_1_44",
        "name": "Kasia Salon Robot AA:BB:CC:DD:EE:FF",
        "profile_key": "dreame_x50_ultra",
        "manufacturer": "Dreametech",
        "dock_variant": "tank",
        "integration_adapter": "dreame_vacuum",
        "integration_version": "2.0.1",
        "mop_system": "rotating_pads",
        "tracked_reservoir": "dock_clean",
        "tracked_capacity_ml": 4500,
        "usage_ml_per_m2": {"standard": 7.0, "default": 7.0},
        "usage_ml_per_active_minute": {"default": 8.4},
        "wash_volume_ml": 120.0,
    }
    state = {
        "calibration_factor": 1.15,
        "calibration_samples": 5,
        "calibration_basis": "confirmed_full_nominal_empty",
        "water_anchor_source": "dock_error",
        "last_consumption_context": {
            "settings": {
                "water_level": "medium",
                "route": "standard",
                "passes": "2",
                "cleaning_mode": "vac_and_mop",
                "wash_frequency": "by_area",
                "wash_mode": "deep",
                "wash_temperature": "hot",
            }
        },
        "calibration_history": [
            {"error_percent": -8.0, "accepted": True, "reason": None, "settings_combo": {"water_level": "medium", "route": "standard", "passes": "2", "cleaning_mode": "vac_and_mop", "wash_frequency": "by_area", "wash_mode": "deep", "wash_temperature": "hot"}},
            {"error_percent": 5.0, "accepted": True, "reason": None, "settings_combo": {"water_level": "medium", "route": "standard", "passes": "2", "cleaning_mode": "vac_and_mop", "wash_frequency": "by_area", "wash_mode": "deep", "wash_temperature": "hot"}},
            {"error_percent": 2.0, "accepted": True, "reason": None, "settings_combo": {"water_level": "medium", "route": "standard", "passes": "2", "cleaning_mode": "vac_and_mop", "wash_frequency": "by_area", "wash_mode": "deep", "wash_temperature": "hot"}},
            {"error_percent": -55.0, "accepted": False, "reason": "calibration_sample_over_capacity"},
            {"error_percent": 1.5, "accepted": False, "reason": "unconfirmed_repeatability_learned", "unconfirmed_repeatability": True},
        ],
        "refill_history": [
            {"source": "dock_cleared", "full_reason": "lid_and_clean_tank_removed"},
            {"source": "card", "full_reason": "card"},
        ],
        "automatic_sessions": [
            {"area": 33.4, "water": 412.6, "started": "2026-12-25T14:22:00Z", "room": "Sypialnia"},
            {"area": 41.2, "water": 521.8, "started": "2026-12-26T09:10:00Z", "room": "Kuchnia"},
        ],
    }
    return dev, state


class CommunitySharingTests(unittest.TestCase):
    def test_runtime_import_uses_cached_catalog_without_file_io(self):
        import test_beta_runtime_path  # Load the integration's existing profile cache.
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location("vwmruntimepkg.community_import_probe", MOD_PATH)
        module = importlib.util.module_from_spec(spec)
        with patch.object(Path, "read_text", side_effect=AssertionError("event-loop file read")):
            spec.loader.exec_module(module)
        self.assertIn("roborock_q_revo", module.CATALOG_MODEL_KEYS)

    def test_single_session_does_not_change_payload_and_multisession_remains_useful(self):
        dev, _ = _sample_device_and_state()
        cid = str(cs.uuid4())
        record = {"ts": 100, "accepted": True, "session_count": 2, "area_m2": 80,
                  "target_ml": 2000, "predicted_ml": 1900, "factor_before": 1,
                  "settings_combo": {"water_level": "low"}}
        state = {"calibration_history": [record], "calibration_samples": 1}
        before = cs.build_community_payload(dev, state, contributor_id=cid, app_version="5.20.0")
        self.assertEqual(before["buckets"][0]["cleaning_run_count"], 2)
        self.assertEqual(before["cumulative"]["total_cleaning_runs"], 2)
        after_state = {**state, "calibration_samples": 2, "calibration_factor": 2.0,
                       "automatic_sessions": [{"area": 31, "water": 900}],
                       "calibration_history": [{"ts": 200, "session_count": 1, "accepted": True,
                                                "area_m2": 31, "target_ml": 900}, record]}
        after = cs.build_community_payload(dev, after_state, contributor_id=cid, app_version="5.20.0")
        self.assertEqual(before, after)
        self.assertEqual(cs.validate_community_payload(after), (True, None))

    def test_prompt_schedule_1_and_10_skip_decline_and_grant(self):
        st = cs.default_internal_state()
        self.assertFalse(cs.is_prompt_due(st))
        st["full_panel_opens"] = 1
        self.assertTrue(cs.is_prompt_due(st))
        st["consent_decision"] = "skipped_first"
        self.assertFalse(cs.is_prompt_due(st))
        for opens in (2, 5, 9):
            st["full_panel_opens"] = opens
            self.assertFalse(cs.is_prompt_due(st))
        st["full_panel_opens"] = 10
        self.assertTrue(cs.is_prompt_due(st))
        st["full_panel_opens"] = 11
        self.assertFalse(cs.is_prompt_due(st))
        st["full_panel_opens"] = 10
        st["consent_decision"] = "declined"
        self.assertFalse(cs.is_prompt_due(st))
        st["consent_granted"] = True
        st["consent_decision"] = "granted"
        st["consent_version"] = cs.CONSENT_VERSION
        self.assertFalse(cs.is_prompt_due(st))
        # M4: stale consent version re-prompts instead of staying silent.
        st["consent_version"] = "2027-01-01.v2"
        self.assertTrue(cs.is_prompt_due(st))
        self.assertFalse(cs.should_send_now(st, "vacuum.test", accepted_tank_count=5, now_ts=10000000000))

    def test_payload_has_zero_pii_and_passes_strict_validator(self):
        dev, state = _sample_device_and_state()
        internal = cs.default_internal_state()
        creds = cs.ensure_robot_credentials(internal, dev["vacuum_entity"])
        payload = cs.build_community_payload(dev, state, contributor_id=creds["contributor_id"], app_version="5.20.0")
        ok, err = cs.validate_community_payload(payload)
        self.assertTrue(ok, err)
        raw = json.dumps(payload)
        for forbidden in ("salon", "kasia", "192.168", "aa:bb", "sypialnia", "kuchnia", "2026-12-25", "14:22", "vacuum.", creds["delete_secret"]):
            self.assertNotIn(forbidden, raw.lower())
        b = payload["buckets"][0]
        self.assertEqual(b["total_area_m2_rounded"] % 10, 0)
        self.assertEqual(b["predicted_water_ml_rounded"] % 100, 0)
        self.assertEqual(b["tank_water_target_ml_rounded"] % 100, 0)
        self.assertEqual(b["total_area_m2_rounded"], 0)
        self.assertEqual(b["predicted_water_ml_rounded"], 0)
        self.assertEqual(payload["robot"]["capacity_basis"], "nominal_capacity")
        self.assertEqual(payload["licence"], "CC-BY-4.0")

        # Unknown top-level key rejected.
        bad = dict(payload, extra="nope")
        ok2, err2 = cs.validate_community_payload(bad)
        self.assertFalse(ok2)
        self.assertEqual(err2, "invalid_top_keys")

        # Public status leaks neither contributor_id nor delete_secret (even after sending!).
        internal["last_sent_payload"] = dict(payload)
        pub = json.dumps(cs.public_status(internal))
        self.assertNotIn(creds["contributor_id"], pub)
        self.assertNotIn(creds["delete_secret"], pub)

    def test_zero_network_without_consent_legacy_or_after_withdrawal(self):
        dev, state = _sample_device_and_state()
        session = _SpySession()
        # Legacy opt-in keys never grant consent.
        internal = cs.default_internal_state()
        internal["legacy_sharing_intro_choice"] = "learn_more"
        internal["legacy_calibration_sharing"] = {"enabled": True}
        creds = cs.ensure_robot_credentials(internal, dev["vacuum_entity"])
        payload = cs.build_community_payload(dev, state, contributor_id=creds["contributor_id"], app_version="5.20.0")
        res = asyncio.run(cs.async_submit_summary(
            session, payload, delete_secret=creds["delete_secret"],
            internal=internal, vacuum_entity=dev["vacuum_entity"], accepted_tank_count=5, now_ts=1_700_000_000,
        ))
        self.assertFalse(res["sent"])
        self.assertEqual(len(session.calls), 0)

        # Grant exact current version -> sends once, then weekly gate blocks second send.
        internal["consent_granted"] = True
        internal["consent_version"] = cs.CONSENT_VERSION
        res_ok = asyncio.run(cs.async_submit_summary(
            session, payload, delete_secret=creds["delete_secret"],
            internal=internal, vacuum_entity=dev["vacuum_entity"], accepted_tank_count=5, now_ts=1_700_000_000,
        ))
        self.assertTrue(res_ok["sent"])
        self.assertEqual(len(session.calls), 1)
        self.assertFalse(session.calls[0][2]["allow_redirects"])
        self.assertEqual(session.calls[0][2]["headers"]["User-Agent"], "Vacuum-Water-Monitor-HA/5.20.0")
        res_rl = asyncio.run(cs.async_submit_summary(
            session, payload, delete_secret=creds["delete_secret"],
            internal=internal, vacuum_entity=dev["vacuum_entity"], accepted_tank_count=6, now_ts=1_700_000_000 + 3600,
        ))
        self.assertFalse(res_rl["sent"])
        self.assertEqual(len(session.calls), 1)

        # Withdrawal -> zero calls.
        internal["consent_granted"] = False
        res_off = asyncio.run(cs.async_submit_summary(
            session, payload, delete_secret=creds["delete_secret"],
            internal=internal, vacuum_entity=dev["vacuum_entity"], accepted_tank_count=7, now_ts=1_700_000_000 + cs.WEEK_SECONDS + 10,
        ))
        self.assertFalse(res_off["sent"])
        self.assertEqual(len(session.calls), 1)

    def test_server_stop_kill_switch_and_delete_rotation(self):
        dev, state = _sample_device_and_state()
        internal = cs.default_internal_state()
        internal["consent_granted"] = True
        internal["consent_version"] = cs.CONSENT_VERSION
        creds = cs.ensure_robot_credentials(internal, dev["vacuum_entity"])
        old_id, old_secret = creds["contributor_id"], creds["delete_secret"]
        payload = cs.build_community_payload(dev, state, contributor_id=old_id, app_version="5.20.0")
        stop_session = _SpySession(status=200, body={"status": "stop"})
        res = asyncio.run(cs.async_submit_summary(
            stop_session, payload, delete_secret=old_secret,
            internal=internal, vacuum_entity=dev["vacuum_entity"], accepted_tank_count=5, now_ts=1_700_000_000,
        ))
        self.assertFalse(res["sent"])
        self.assertTrue(internal["server_stopped"])
        # Subsequent attempt within the week makes zero network calls.
        res2 = asyncio.run(cs.async_submit_summary(
            stop_session, payload, delete_secret=old_secret,
            internal=internal, vacuum_entity=dev["vacuum_entity"], accepted_tank_count=6, now_ts=1_700_000_000 + 3600,
        ))
        self.assertFalse(res2["sent"])
        self.assertEqual(len(stop_session.calls), 1)
        # After 1 week, client re-probes server_stopped (J6).
        res3 = asyncio.run(cs.async_submit_summary(
            stop_session, payload, delete_secret=old_secret,
            internal=internal, vacuum_entity=dev["vacuum_entity"], accepted_tank_count=6, now_ts=1_700_000_000 + cs.WEEK_SECONDS + 10,
        ))
        self.assertFalse(res3["sent"])
        self.assertEqual(len(stop_session.calls), 2)

        # Delete sends DELETE with stored secret and rotates credentials.
        del_session = _SpySession(status=200, body={"status": "deleted"})
        dres = asyncio.run(cs.async_delete_remote_data(del_session, internal))
        self.assertTrue(dres["ok"])
        self.assertEqual(del_session.calls[0][0], "DELETE")
        self.assertTrue(del_session.calls[0][1].endswith(f"/{old_id}"))
        self.assertEqual(del_session.calls[0][2]["headers"]["X-VWM-Delete-Secret"], old_secret)
        self.assertFalse(del_session.calls[0][2]["allow_redirects"])
        self.assertEqual(del_session.calls[0][2]["headers"]["User-Agent"], "Vacuum-Water-Monitor-HA/5.20.0")
        new_creds = internal["robots"][dev["vacuum_entity"]]
        self.assertNotEqual(new_creds["contributor_id"], old_id)
        self.assertNotEqual(new_creds["delete_secret"], old_secret)

    def test_j5_failed_delete_rotates_and_preserves_retry_credentials(self):
        for status, body in ((200, {"status": "stop"}), (200, {}), (204, None), (503, {})):
            with self.subTest(status=status, body=body):
                internal = cs.default_internal_state()
                creds = cs.ensure_robot_credentials(internal, "vacuum.j5")
                creds["last_sent_ts"] = 1_700_000_000
                old_id = creds["contributor_id"]
                dres = asyncio.run(cs.async_delete_remote_data(_SpySession(status=status, body=body), internal))
                self.assertFalse(dres["ok"])
                self.assertEqual(dres["errors"], 1)
                self.assertNotEqual(internal["robots"]["vacuum.j5"]["contributor_id"], old_id)
                self.assertTrue(internal["robots"]["vacuum.j5"]["contribution_blocked"])
                self.assertIn(old_id, {r["contributor_id"] for r in internal["retired_credentials"]})
                retry = asyncio.run(cs.async_delete_remote_data(_SpySession(status=404, body={"status": "not_found"}), internal))
                self.assertTrue(retry["ok"])
                self.assertEqual(internal["retired_credentials"], [])
                self.assertTrue(internal["robots"]["vacuum.j5"]["contribution_blocked"])

    def test_j6_backoff_400_halt_weekly_stop_recheck_and_race_guard(self):
        dev, state = _sample_device_and_state()
        # 1. 503 exponential backoff: 1h -> 2h -> 4h -> capped at 24h.
        internal = cs.default_internal_state()
        internal.update(consent_granted=True, consent_version=cs.CONSENT_VERSION)
        creds = cs.ensure_robot_credentials(internal, "vacuum.j6")
        payload = cs.build_community_payload(dev, state, contributor_id=creds["contributor_id"], app_version="5.20.0")
        s503 = _SpySession(status=503, body={})
        t0 = 1_700_000_000.0
        for minute in range(60):
            asyncio.run(cs.async_submit_summary(
                s503, payload, delete_secret=creds["delete_secret"],
                internal=internal, vacuum_entity="vacuum.j6", accepted_tank_count=6, now_ts=t0 + minute * 60,
            ))
        self.assertEqual(len(s503.calls), 1)
        self.assertEqual(internal["robots"]["vacuum.j6"]["retry_after_ts"], t0 + 3600)
        # After 1h -> 2nd attempt -> backoff 2h.
        asyncio.run(cs.async_submit_summary(
            s503, payload, delete_secret=creds["delete_secret"],
            internal=internal, vacuum_entity="vacuum.j6", accepted_tank_count=6, now_ts=t0 + 3600,
        ))
        self.assertEqual(len(s503.calls), 2)
        self.assertEqual(internal["robots"]["vacuum.j6"]["retry_after_ts"], t0 + 3600 + 7200)
        # Verify cap at 24h.
        for _ in range(8):
            nxt = internal["robots"]["vacuum.j6"]["retry_after_ts"]
            asyncio.run(cs.async_submit_summary(
                s503, payload, delete_secret=creds["delete_secret"],
                internal=internal, vacuum_entity="vacuum.j6", accepted_tank_count=6, now_ts=nxt,
            ))
        last_rec = internal["robots"]["vacuum.j6"]
        self.assertLessEqual(last_rec["retry_after_ts"] - nxt, cs.BACKOFF_MAX_SECONDS)

        # 2. 400 halts until new app_version or higher accepted_tank_count.
        i400 = cs.default_internal_state()
        i400.update(consent_granted=True, consent_version=cs.CONSENT_VERSION)
        c400 = cs.ensure_robot_credentials(i400, "vacuum.j6")
        p400 = cs.build_community_payload(dev, state, contributor_id=c400["contributor_id"], app_version="5.20.0")
        s400 = _SpySession(status=400, body={"error": "bad"})
        asyncio.run(cs.async_submit_summary(
            s400, p400, delete_secret=c400["delete_secret"],
            internal=i400, vacuum_entity="vacuum.j6", accepted_tank_count=6, now_ts=t0,
        ))
        self.assertEqual(len(s400.calls), 1)
        # Same version & tank count after 30 days -> still skipped.
        asyncio.run(cs.async_submit_summary(
            s400, p400, delete_secret=c400["delete_secret"],
            internal=i400, vacuum_entity="vacuum.j6", accepted_tank_count=6, now_ts=t0 + 30 * 86400,
        ))
        self.assertEqual(len(s400.calls), 1)
        # New app version -> retries!
        p400_v2 = cs.build_community_payload(dev, state, contributor_id=c400["contributor_id"], app_version="5.20.1")
        s200 = _SpySession(status=200, body={"status": "ok"})
        res_v2 = asyncio.run(cs.async_submit_summary(
            s200, p400_v2, delete_secret=c400["delete_secret"],
            internal=i400, vacuum_entity="vacuum.j6", accepted_tank_count=6, now_ts=t0 + 30 * 86400,
        ))
        self.assertTrue(res_v2["sent"])

        # 3. server_stopped re-probes after 1 week and recovers on 200 ok.
        istop = cs.default_internal_state()
        istop.update(consent_granted=True, consent_version=cs.CONSENT_VERSION)
        cstop = cs.ensure_robot_credentials(istop, "vacuum.j6")
        pstop = cs.build_community_payload(dev, state, contributor_id=cstop["contributor_id"], app_version="5.20.0")
        asyncio.run(cs.async_submit_summary(
            _SpySession(status=200, body={"status": "stop"}), pstop, delete_secret=cstop["delete_secret"],
            internal=istop, vacuum_entity="vacuum.j6", accepted_tank_count=6, now_ts=t0,
        ))
        self.assertTrue(istop["server_stopped"])
        # Before 1 week: blocked.
        s_rec = _SpySession(status=200, body={"status": "ok"})
        asyncio.run(cs.async_submit_summary(
            s_rec, pstop, delete_secret=cstop["delete_secret"],
            internal=istop, vacuum_entity="vacuum.j6", accepted_tank_count=6, now_ts=t0 + 3600,
        ))
        self.assertEqual(len(s_rec.calls), 0)
        # After 1 week: re-probes and clears server_stopped!
        res_rec = asyncio.run(cs.async_submit_summary(
            s_rec, pstop, delete_secret=cstop["delete_secret"],
            internal=istop, vacuum_entity="vacuum.j6", accepted_tank_count=6, now_ts=t0 + cs.WEEK_SECONDS + 1,
        ))
        self.assertTrue(res_rec["sent"])
        self.assertFalse(istop["server_stopped"])

        # 4. __init__.py wires concurrency lock, jitter, and state_generation race guard.
        init_src = (REPO / "custom_components/ha_vacuum_water_monitor/__init__.py").read_text(encoding="utf-8")
        self.assertIn("_community_submit_lock", init_src)
        self.assertIn("DEFAULT_JITTER_MAX_SECONDS", init_src)
        self.assertIn("start_generation", init_src)

    def test_j7_strict_model_id_allowlist_blocks_free_text(self):
        for bad in ("Robot Ani Kowalskiej", "kuchnia-parter", "aa.bb.cc.dd.ee.ff", "SN123456789"):
            p = cs.build_community_payload({"model_id": bad}, {}, contributor_id=str(cs.uuid4()), app_version="5.20.0")
            self.assertEqual(p["robot"]["model_id"], "unknown", bad)
            self.assertEqual(p["robot"]["family"], "unknown", bad)
            ok, err = cs.validate_community_payload({**p, "robot": {**p["robot"], "model_id": bad.lower()}})
            self.assertFalse(ok, bad)
            self.assertEqual(err, "invalid_model_id")
        for good, fam in (
            ("roborock.vacuum.a70", "roborock"),
            ("dreame.vacuum.r2538z", "dreame"),
            ("dreame_x50_ultra", "dreame"),
        ):
            p = cs.build_community_payload({"model_id": good}, {}, contributor_id=str(cs.uuid4()), app_version="5.20.0")
            self.assertEqual(p["robot"]["model_id"], good)
            self.assertEqual(p["robot"]["family"], fam)
            self.assertEqual(cs.validate_community_payload(p), (True, None))

    def test_j10_review_fixes_newest_errors_unconfirmed_filter_jitter_abort_and_dotted_family(self):
        dev, state = _sample_device_and_state()
        # 1. calibration_history is newest-first: post_learn_error_percent must use [:4] (latest 4), not [-4:] (oldest 4)!
        state["calibration_history"] = (
            [{"error_percent": 2.0, "session_count": 2, "accepted": True, "settings_combo": {"water_level": "low"}}] * 4
            + [{"error_percent": 40.0, "session_count": 2, "accepted": True, "settings_combo": {"water_level": "low"}}] * 4
        )
        p = cs.build_community_payload(dev, state, contributor_id=str(cs.uuid4()), app_version="5.20.0")
        self.assertEqual(p["buckets"][0]["post_learn_error_percent"], 2.0)

        # 2. Rejected/pending unconfirmed_repeatability entries MUST NOT enter learned buckets.
        state["calibration_samples"] = 0
        state["unconfirmed_calibration"] = {"samples": 3, "factor": 1.1}
        state["calibration_history"] = [
            {"error_percent": 3.0, "session_count": 2, "accepted": False, "unconfirmed_repeatability": True, "unconfirmed_accepted": True, "reason": "unconfirmed_repeatability_learned", "settings_combo": {"water_level": "low"}},
            {"error_percent": 50.0, "session_count": 2, "accepted": False, "unconfirmed_repeatability": True, "reason": "unconfirmed_repeatability_pending", "settings_combo": {"water_level": "high"}},
            {"error_percent": 70.0, "session_count": 2, "accepted": False, "unconfirmed_repeatability": True, "reason": "unconfirmed_repeatability_outlier", "settings_combo": {"water_level": "high"}},
        ]
        p2 = cs.build_community_payload(dev, state, contributor_id=str(cs.uuid4()), app_version="5.20.0")
        self.assertEqual(len(p2["buckets"]), 1)
        self.assertEqual(p2["buckets"][0]["settings"]["water_level"], "low")
        self.assertEqual(p2["buckets"][0]["tank_count"], 1)

        # 3. Trailing newline rejected by fullmatch (J7).
        self.assertEqual(cs._clean_model_id("dreame_x50_ultra\n"), "unknown")

        # 4. Dotted model_id resolves family_mop & bad types never crash.
        table = {"approved": [
            {"status": "approved", "level": "family_mop", "family": "dreame", "mop_system": "rotating_pads", "usage_ml_per_m2": 9.1, "robot_count": "bad", "uncertainty_percent": 35},
            {"status": "approved", "level": "family_mop", "family": "dreame", "mop_system": "rotating_pads", "usage_ml_per_m2": 9.2, "robot_count": 7, "uncertainty_percent": 5},
        ]}
        res = cs.resolve_hierarchical_rate(table, model_id="dreame.vacuum.r2538z", mop_system="rotating_pads")
        self.assertIsNotNone(res)
        self.assertEqual(res["usage_ml_per_m2"], 9.2)
        self.assertEqual(res["uncertainty_percent"], 20)

        # 5. Mid-jitter is_still_allowed=False aborts BEFORE POST.
        internal = cs.default_internal_state()
        internal.update(consent_granted=True, consent_version=cs.CONSENT_VERSION)
        creds = cs.ensure_robot_credentials(internal, "vacuum.j10")
        payload = cs.build_community_payload(dev, _sample_device_and_state()[1], contributor_id=creds["contributor_id"], app_version="5.20.0")
        spy = _SpySession()

        async def _denied():
            return False

        out = asyncio.run(cs.async_submit_summary(
            spy, payload, delete_secret=creds["delete_secret"],
            internal=internal, vacuum_entity="vacuum.j10", accepted_tank_count=5,
            now_ts=1_700_000_000, jitter_max_seconds=0.001, is_still_allowed=_denied,
        ))
        self.assertFalse(out["sent"])
        self.assertEqual(out["reason"], "consent_withdrawn")
        self.assertEqual(len(spy.calls), 0)

        # 6. Legacy server_stopped=True without server_stopped_ts allows re-probe.
        leg = cs.default_internal_state()
        leg.update(consent_granted=True, consent_version=cs.CONSENT_VERSION, server_stopped=True, server_stopped_ts=0.0)
        self.assertTrue(cs.should_send_now(leg, "vacuum.j10", accepted_tank_count=5, now_ts=1_700_000_000))

    def test_hierarchical_rate_resolution_requires_approved_and_5_installs(self):
        settings = {"water_level": "medium", "route": "standard", "passes": "2", "cleaning_mode": "vac_and_mop",
                    "wash_frequency": "by_area", "wash_mode": "deep", "wash_temperature": "hot"}
        table = {
            "approved": [
                {"status": "unverified", "level": "robot_dock_settings", "model_id": "dreame_x50_ultra", "dock_variant": "tank", "settings": settings, "usage_ml_per_m2": 99.0, "install_count": 20},
                {"status": "approved", "level": "robot_dock", "model_id": "dreame_x50_ultra", "dock_variant": "tank", "usage_ml_per_m2": 8.2, "uncertainty_percent": 30, "install_count": 4},
                {"status": "approved", "level": "robot_dock", "model_id": "dreame_x50_ultra", "dock_variant": "tank", "usage_ml_per_m2": 8.5, "uncertainty_percent": 30, "install_count": 7},
                {"status": "approved", "level": "family_mop", "family": "dreame", "mop_system": "rotating_pads", "usage_ml_per_m2": 7.2, "uncertainty_percent": 40, "install_count": 15},
            ]
        }
        r = cs.resolve_hierarchical_rate(table, model_id="dreame_x50_ultra", dock_variant="tank", mop_system="rotating_pads", settings=settings)
        self.assertEqual(r["level"], "robot_dock")
        self.assertEqual(r["usage_ml_per_m2"], 8.5)
        r_fam = cs.resolve_hierarchical_rate(table, model_id="dreame_l99_new", dock_variant="tank", mop_system="rotating_pads", settings=settings)
        self.assertEqual(r_fam["level"], "family_mop")
        self.assertEqual(r_fam["usage_ml_per_m2"], 7.2)
        self.assertIsNone(cs.resolve_hierarchical_rate(table, model_id="narwal_flow", dock_variant="tank", mop_system="roller"))

    def test_l1_l3_l4_l5_l6_l7_l8_telemetry_and_real_tick_payloads(self):
        import types
        from test_beta_runtime_path import BASE, discovery, effective, tick

        # --- L5: 14 setting axes + out-of-vocab -> "other" with field name ONLY (never value!) ---
        raw_settings = {
            "water_level": "super_secret_wet_999",
            "route": "standard",
            "passes": "2",
            "cleaning_mode": "vac_and_mop",
            "wash_frequency": "by_area",
            "wash_mode": "deep",
            "wash_temperature": "60_c",
            "suction_level": "turbo",
            "carpet_policy": "lift",
            "task_scope": "room",
            "adaptive_mode": "clean_genius",
            "detergent_mode": "both",
            "wash_area_threshold_m2": "15",
            "wash_time_threshold_min": "20",
        }
        dev_l5 = {
            "profile_key": "dreame_x50_ultra",
            "manufacturer": "Dreametech",
            "dock_variant": "tank",
            "integration_adapter": "eufy_clean",
            "integration_version": "1.2.3",
            "observed_firmware": "4.3.9",
            "mop_system": "rotating_pads",
            "tracked_reservoir": "dock_clean",
            "tracked_capacity_ml": 4500,
            "capacity_source": "user",
            "context_hot_washing_entity": "switch.hot_wash",
            "context_auto_add_detergent_entity": "switch.detergent",
            "usage_ml_per_m2": {"standard": 7.0, "default": 7.0},
            "wash_volume_ml": 120.0,
        }
        st_l5 = {
            "calibration_factor": 1.1,
            "calibration_samples": 1,
            "calibration_history": [
                {
                    "ts": 100,
                    "accepted": True,
                    "error_percent": 2.0,
                    "predicted_ml": 4000.0,
                    "target_ml": 4300.0,
                    "area_m2": 120.0,
                    "duration_min": 150.0,
                    "session_count": 3,
                    "wash_count_completed": 6,
                    "wash_count_failed": 1,
                    "assumed_wash_ml": 720.0,
                    "measured_water_ml": 0.0,
                    "other_dock_water_ml": 100.0,
                    "run_mode": "sequential",
                    "measurement_source": "nominal_capacity",
                    "settings_combo": raw_settings,
                    "mixed_settings": False,
                },
            ],
        }
        p_l5 = cs.build_community_payload(dev_l5, st_l5, contributor_id=str(cs.uuid4()), app_version="5.20.0")
        ok, err = cs.validate_community_payload(p_l5)
        self.assertTrue(ok, err)
        self.assertNotIn("super_secret_wet_999", json.dumps(p_l5))
        self.assertEqual(p_l5["buckets"][0]["settings"]["water_level"], "other")
        self.assertEqual(p_l5["quality"]["unmapped_setting_fields"], ["water_level"])
        # L3: target vs predicted strictly separated, duration & run count kept.
        self.assertEqual(p_l5["buckets"][0]["tank_water_target_ml_rounded"], 4300)
        self.assertEqual(p_l5["buckets"][0]["predicted_water_ml_rounded"], 4000)
        self.assertEqual(p_l5["buckets"][0]["total_duration_min_rounded"], 150)
        self.assertEqual(p_l5["buckets"][0]["cleaning_run_count"], 3)
        self.assertEqual(p_l5["buckets"][0]["wash_count_completed"], 6)
        self.assertEqual(p_l5["buckets"][0]["wash_count_failed"], 1)
        self.assertEqual(p_l5["buckets"][0]["assumed_wash_water_ml_rounded"], 700)
        self.assertEqual(p_l5["buckets"][0]["assumed_wash_ml_per_wash"], 120.0)
        self.assertEqual(p_l5["buckets"][0]["other_dock_water_ml_rounded"], 100)
        self.assertEqual(p_l5["buckets"][0]["run_mode"], "sequential")
        # L6: dock_features, firmware_version, capacity_source, and all adapters accepted.
        self.assertEqual(p_l5["robot"]["dock_features"], {"plumbed": False, "hot_wash": True, "detergent_auto": True})
        self.assertEqual(p_l5["robot"]["firmware_version"], "4.3.9")
        self.assertEqual(p_l5["robot"]["capacity_source"], "user")
        self.assertIsNone(cs._clean_firmware_version("my-home-robot"))
        self.assertIsNone(cs._clean_firmware_version("192.168.1.5"))
        for adapter in ("eufy", "eufy_clean", "xiaomi_home", "smartthings", "tplink", "narwal_integration", "switchbot_cloud"):
            pa = cs.build_community_payload({**dev_l5, "integration_adapter": adapter}, {}, contributor_id=str(cs.uuid4()), app_version="5.20.0")
            self.assertEqual(pa["robot"]["integration_id"], adapter, adapter)
            self.assertEqual(cs.validate_community_payload(pa), (True, None), adapter)

        # M4: user-entered capacity rounded to 100 ml & single-run tank excluded from recent_tanks.
        p_cap = cs.build_community_payload(
            {**dev_l5, "capacity_source": "user", "tracked_capacity_ml": 4360},
            {"calibration_samples": 1, "calibration_history": [{"ts": 500, "accepted": True, "target_ml": 3000, "predicted_ml": 3000, "session_count": 1}]},
            contributor_id=str(cs.uuid4()), app_version="5.20.0",
        )
        self.assertEqual(p_cap["robot"]["capacity_ml"], 4400)
        self.assertEqual(p_cap["recent_tanks"], [])
        self.assertEqual(cs.validate_community_payload(p_cap), (True, None))
        # Pre-consent tanks excluded when consent_granted_ts is given.
        p_pre = cs.build_community_payload(
            dev_l5,
            {"calibration_samples": 1, "calibration_history": [
                {"ts": 2000, "accepted": True, "target_ml": 3000, "predicted_ml": 3000, "session_count": 2},
                {"ts": 500, "accepted": True, "target_ml": 3000, "predicted_ml": 3000, "session_count": 2},
            ]},
            contributor_id=str(cs.uuid4()), app_version="5.20.0", consent_granted_ts=1000,
        )
        self.assertEqual(p_pre["cumulative"]["tanks_total"], 1)
        self.assertEqual(len(p_pre["recent_tanks"]), 1)

        # L6: discovery._platform_version populates integration_version for a97 (Core & loaded integration).
        from vwmruntimepkg import discovery as rt_disc
        prev_ha = sys.modules.get("homeassistant")
        prev_ha_const = sys.modules.get("homeassistant.const")
        if prev_ha is None or not hasattr(prev_ha, "__path__"):
            ha_pkg = types.ModuleType("homeassistant")
            ha_pkg.__path__ = []
            sys.modules["homeassistant"] = ha_pkg
        ha_const = types.ModuleType("homeassistant.const")
        ha_const.__version__ = "2026.10.0"
        sys.modules["homeassistant.const"] = ha_const
        try:
            fake_hass_core = types.SimpleNamespace(data={})
            self.assertEqual(rt_disc._platform_version(fake_hass_core, "roborock"), "2026.10.0")
        finally:
            if prev_ha_const is not None:
                sys.modules["homeassistant.const"] = prev_ha_const
            else:
                sys.modules.pop("homeassistant.const", None)
            if prev_ha is not None:
                sys.modules["homeassistant"] = prev_ha
            else:
                sys.modules.pop("homeassistant", None)
        fake_hass_custom = types.SimpleNamespace(data={"integrations": {"roborock": types.SimpleNamespace(version="9.8.7")}})
        self.assertEqual(rt_disc._platform_version(fake_hass_custom, "roborock"), "9.8.7")

        # --- L7: >12 tanks monotonic cumulative ledger + pre_learning/rejected tagged ---
        ledger = cs.default_cumulative_ledger()
        for batch_start in (1, 13):
            hist = []
            for i in range(batch_start, batch_start + 12):
                is_rej = (i % 5 == 0)
                is_pre = (i == 1)
                hist.append({
                    "ts": i * 1000,
                    "accepted": not is_rej and not is_pre,
                    "reason": "calibration_sample_over_capacity" if is_rej else ("unconfirmed_repeatability_pending" if is_pre else None),
                    "target_ml": 4000.0,
                    "predicted_ml": 3800.0,
                    "area_m2": 100.0,
                    "duration_min": 90.0,
                    "session_count": 2,
                    "wash_count_completed": 4,
                    "wash_count_failed": 0,
                })
            # history is newest-first in HA storage
            ledger = cs.update_cumulative_ledger(
                ledger,
                {"calibration_samples": 0 if batch_start == 1 else 1, "calibration_history": list(reversed(hist))},
            )
        p_l7 = cs.build_community_payload(
            dev_l5,
            {"calibration_samples": 1, "calibration_history": list(reversed(hist))},
            contributor_id=str(cs.uuid4()),
            app_version="5.20.0",
            cumulative_ledger=ledger,
        )
        self.assertEqual(cs.validate_community_payload(p_l7), (True, None))
        self.assertEqual(p_l7["cumulative"]["tanks_total"], 24)
        self.assertEqual(p_l7["cumulative"]["tanks_pre_learning"], 1)
        self.assertEqual(p_l7["cumulative"]["tanks_rejected"], 4)
        self.assertEqual(p_l7["cumulative"]["tanks_accepted"], 19)
        self.assertEqual(p_l7["cumulative"]["total_area_m2_rounded"], 2400)
        self.assertEqual(p_l7["cumulative"]["total_cleaning_runs"], 48)
        self.assertTrue(any(t["tank_status"] == "rejected" and t["rejection_reason"] == "over_capacity" for t in p_l7["recent_tanks"]))
        # Legacy/synthetic entry without ts still folds once.
        l_nots = cs.update_cumulative_ledger(None, {"calibration_samples": 1, "calibration_history": [{"accepted": True, "session_count": 2, "target_ml": 3000, "predicted_ml": 2900, "area_m2": 50}]})
        self.assertEqual(l_nots["tanks_total"], 1)

        # --- L1 + L4 + L8: Real tick.tick_device runs for Roborock, Dreame, Ecovacs, unknown ---
        class _SObj:
            def __init__(self, st, attrs=None):
                self.state = str(st)
                self.attributes = dict(attrs or {})

        class _H:
            def __init__(self):
                self.states = {}

        def _drive_robot(platform, mfr, model, extra_ents, extra_states, *, with_wash=False, with_volume_sensor=False):
            ents = [
                dict(entity_id="vacuum.r", platform=platform, device_id="dr", unique_id="ur"),
                dict(entity_id="sensor.r_area", platform=platform, device_id="dr", translation_key="cleaning_area", unique_id="ua"),
                dict(entity_id="sensor.r_time", platform=platform, device_id="dr", translation_key="cleaning_time", unique_id="ut"),
                dict(entity_id="sensor.r_dock_err", platform=platform, device_id="dr", translation_key="dock_error", unique_id="ue"),
            ] + extra_ents
            init_states = {
                "vacuum.r": {"state": "docked", "attributes": {"fan_speed": "turbo"}},
                "sensor.r_area": {"state": "0", "attributes": {"unit_of_measurement": "m²"}},
                "sensor.r_time": {"state": "0", "attributes": {"unit_of_measurement": "min"}},
                "sensor.r_dock_err": {"state": "ok", "attributes": {}},
                **extra_states,
            }
            desc = discovery.discover_descriptors(ents, [dict(id="dr", manufacturer=mfr, model=model, sw_version="4.3.9")], init_states)[0]
            dev = effective({}, desc)
            if with_volume_sensor:
                dev = effective({"custom_calibration": {f"entity:{desc.get('entity_id') or 'vacuum.r'}": {
                    "water_volume_sensor": "sensor.r_vol",
                    "water_volume_reservoir": dev.get("tracked_reservoir") or "dock_clean",
                    "tracked_reservoir": dev.get("tracked_reservoir") or "dock_clean",
                    "tracked_capacity_ml": dev.get("tracked_capacity_ml") or 4000,
                }}}, desc)
                dev["water_volume_sensor"] = "sensor.r_vol"
                dev["water_volume_reservoir"] = dev.get("tracked_reservoir") or "dock_clean"
                dev["capacity_source"] = "sensor"
            h = _H()
            for eid, info in init_states.items():
                h.states[eid] = _SObj(info["state"], info.get("attributes"))
            if with_volume_sensor:
                h.states["sensor.r_vol"] = _SObj("4000", {"unit_of_measurement": "mL"})
            now = 50_000_000
            st = {
                "initialized": True, "used_ml": 0.0, "last_reset_ts": now,
                "last_reset_source": "card", "cycle_full_confirmed": True,
                "cycle_full_confirmation_source": "card",
                "calibration_basis": "confirmed_full_nominal_empty",
            }
            # Run 2 sessions to test L8 session_count >= 2 composition rule.
            for sess_idx in range(2):
                area = 0.0
                dur = 0.0
                vol = 4000.0 - sess_idx * 400.0
                for step in range(4):
                    now += 60_000
                    area += 20.0
                    dur += 10.0
                    h.states["vacuum.r"] = _SObj("cleaning", {"status": "mopping", "fan_speed": "turbo"})
                    h.states["sensor.r_area"] = _SObj(f"{area:.1f}", {"unit_of_measurement": "m²"})
                    h.states["sensor.r_time"] = _SObj(f"{dur:.1f}", {"unit_of_measurement": "min"})
                    if with_volume_sensor:
                        vol = max(0.0, vol - 100.0)
                        h.states["sensor.r_vol"] = _SObj(f"{vol:.0f}", {"unit_of_measurement": "mL"})
                    st, _ = tick.tick_device(h, dev, st, now_ts=now)
                if with_wash:
                    now += 60_000
                    h.states["vacuum.r"] = _SObj("washing_mop", {"status": "washing_mop", "fan_speed": "turbo"})
                    st, _ = tick.tick_device(h, dev, st, now_ts=now)
                    # Stay in error across 3 ticks -> must count ONLY 1 failed wash!
                    if sess_idx == 1:
                        for _ in range(3):
                            now += 60_000
                            h.states["vacuum.r"] = _SObj("error", {"status": "error"})
                            st, _ = tick.tick_device(h, dev, st, now_ts=now)
                now += 60_000
                h.states["vacuum.r"] = _SObj("docked", {"status": "charging_completed"})
                st, _ = tick.tick_device(h, dev, st, now_ts=now)
            # Trigger dock empty & refill.
            now += 60_000
            h.states["sensor.r_dock_err"] = _SObj("water_empty")
            st, _ = tick.tick_device(h, dev, st, now_ts=now)
            now += 60_000
            h.states["sensor.r_dock_err"] = _SObj("ok")
            st, _ = tick.tick_device(h, dev, st, now_ts=now)
            payload = cs.build_community_payload(dev, st, contributor_id=str(cs.uuid4()), app_version="5.20.0")
            return dev, st, payload

        # Check Roborock (with wash + 1 failed wash across 3 error ticks), Dreame, Ecovacs, unknown robot!
        cases = [
            ("roborock", "Roborock", "roborock.vacuum.a144",
             [dict(entity_id="select.r_mm", platform="roborock", device_id="dr", translation_key="mop_mode", unique_id="umm"),
              dict(entity_id="select.r_mi", platform="roborock", device_id="dr", translation_key="mop_intensity", unique_id="umi")],
             {"select.r_mm": {"state": "standard"}, "select.r_mi": {"state": "medium"}},
             True, False),
            ("dreame_vacuum", "Dreametech", "Dreame X50 Ultra",
             [dict(entity_id="select.r_cm", platform="dreame_vacuum", device_id="dr", translation_key="cleaning_mode", unique_id="ucm"),
              dict(entity_id="select.r_mi", platform="dreame_vacuum", device_id="dr", translation_key="mop_pad_humidity", unique_id="umi")],
             {"select.r_cm": {"state": "sweeping_and_mopping"}, "select.r_mi": {"state": "moist"}},
             True, False),
            ("ecovacs", "ECOVACS", "DEEBOT T30 PRO OMNI",
             [dict(entity_id="select.r_wa", platform="ecovacs", device_id="dr", translation_key="water_amount", unique_id="uwa")],
             {"select.r_wa": {"state": "medium"}},
             False, True),
            ("generic", "NoNameVendor", "mystery-bot-999",
             [], {}, False, False),
        ]
        worker_js = REPO / "tools/community_intake/worker/src/index.js"
        for plat, mfr, model, e_ents, e_states, w_wash, w_vol in cases:
            with self.subTest(platform=plat):
                dev, st, payload = _drive_robot(plat, mfr, model, e_ents, e_states, with_wash=w_wash, with_volume_sensor=w_vol)
                ok, err = cs.validate_community_payload(payload)
                self.assertTrue(ok, f"{plat}: {err}")
                raw = json.dumps(payload)
                for bad in ("mystery-bot-999", "sensor.r_", "vacuum.r"):
                    self.assertNotIn(bad, raw)
                if plat == "roborock":
                    self.assertEqual(payload["robot"]["family"], "roborock")
                    tel = st.get("cycle_dock_telemetry") or {}
                    # After refill reset, check cumulative/recent_tanks if recorded:
                    if st.get("calibration_history"):
                        rec = st["calibration_history"][0]
                        self.assertLessEqual(rec.get("wash_count_failed", 0), 1)
                if plat == "ecovacs":
                    self.assertEqual(payload["robot"]["capacity_source"], "sensor")
                    self.assertEqual(payload["robot"]["capacity_basis"], "measured")
                # Validate EVERY payload against Node Worker validatePayload!
                js = f"import assert from 'node:assert/strict'; import {{ validatePayload }} from {json.dumps(worker_js.as_uri())}; import fs from 'node:fs'; const res = validatePayload(JSON.parse(fs.readFileSync(0,'utf8'))); assert.deepEqual(res, [true, null], JSON.stringify(res));"
                proc = subprocess.run(["node", "--input-type=module", "-e", js], input=raw, capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0, f"{plat} worker rejected: {proc.stderr} {proc.stdout}")

        # L8: single-run mixed tank (session_count == 1) MUST NOT appear in tank_compositions.
        st_one_run = {
            "calibration_samples": 1,
            "calibration_history": [{
                "ts": 999999, "accepted": True, "target_ml": 2000.0, "predicted_ml": 1900.0,
                "area_m2": 50.0, "duration_min": 40.0, "session_count": 1, "mixed_settings": True,
                "tank_composition": [
                    {"settings": {"water_level": "low"}, "area_m2": 20, "duration_min": 20, "wash_count_completed": 1, "wash_count_failed": 0, "session_count": 1, "assumed_floor_ml": 150, "assumed_wash_ml": 100},
                    {"settings": {"water_level": "high"}, "area_m2": 30, "duration_min": 20, "wash_count_completed": 1, "wash_count_failed": 0, "session_count": 1, "assumed_floor_ml": 350, "assumed_wash_ml": 100},
                ],
            }],
        }
        p_one = cs.build_community_payload(dev_l5, st_one_run, contributor_id=str(cs.uuid4()), app_version="5.20.0")
        self.assertEqual(cs.validate_community_payload(p_one), (True, None))
        self.assertEqual(p_one["tank_compositions"], [])

    def test_m10_merge_over_12_combos_and_explicit_size_trimming(self):
        dev = {"profile_key": "dreame_x50_ultra", "manufacturer": "Dreametech", "dock_variant": "tank", "integration_adapter": "dreame_vacuum", "mop_system": "rotating_pads", "tracked_reservoir": "dock_clean", "tracked_capacity_ml": 4500, "usage_ml_per_m2": {"standard": 7.0, "default": 7.0}}
        # 15 combos -> top 11 + 1 merged_other component = 12 total!
        raw_15 = [
            {"settings": {"water_level": str(i + 1), "route": "standard"}, "area_m2": (i + 1) * 10, "duration_min": 10, "wash_count_completed": 1, "wash_count_failed": 0, "session_count": 2, "assumed_floor_ml": (i + 1) * 100, "assumed_wash_ml": 50}
            for i in range(15)
        ]
        hist_big = [
            {"ts": 10_000 + t * 1000, "accepted": True, "target_ml": 4000, "predicted_ml": 4000, "area_m2": 300, "duration_min": 100, "session_count": 4, "mixed_settings": True, "tank_composition": raw_15}
            for t in range(16)
        ]
        p = cs.build_community_payload(dev, {"calibration_samples": 16, "calibration_history": hist_big}, contributor_id=str(cs.uuid4()), app_version="5.20.0")
        ok, err = cs.validate_community_payload(p)
        self.assertTrue(ok, err)
        self.assertLessEqual(len(json.dumps(p, separators=(",", ":")).encode("utf-8")), cs.MAX_PAYLOAD_BYTES)
        self.assertGreater(p["quality"]["trimmed_compositions_count"], 0, "expected explicit trimming of oldest compositions")
        for tc in p["tank_compositions"]:
            self.assertEqual(len(tc["components"]), 12)
            self.assertEqual(sum(1 for c in tc["components"] if c["merged_other"]), 1)

    def test_m9_duration_counted_every_tick_and_failed_wash_is_zero_completed_one_failed(self):
        from test_beta_runtime_path import BASE, descriptor, effective, hass, tick

        dev = effective({}, descriptor("a97"))
        st = {**dict(BASE), "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True}
        ts = 10_000_000

        def t(**kw):
            nonlocal st, ts
            ts += 60_000
            st, _ = tick.tick_device(hass(**kw), dev, st, now_ts=ts)

        # 6 mopping ticks where area only grows on 2 of them (no duration_sensor bound).
        t(status="cleaning", vac="cleaning", area="0")
        t(status="cleaning", vac="cleaning", area="0")
        t(status="cleaning", vac="cleaning", area="10")
        t(status="cleaning", vac="cleaning", area="10")
        t(status="cleaning", vac="cleaning", area="10")
        t(status="cleaning", vac="cleaning", area="20")
        # Now a wash starts and gets interrupted by error -> 0 completed, 1 failed!
        t(status="washing_the_mop", vac="returning", area="20")
        t(status="error", vac="error", area="20")
        t(status="error", vac="error", area="20")

        combos = list((st.get("cycle_setting_buckets") or {}).get("combos", {}).values())
        self.assertEqual(len(combos), 1)
        self.assertGreaterEqual(combos[0]["duration_min"], 4.0)
        tel = st.get("cycle_dock_telemetry") or {}
        self.assertEqual(tel.get("wash_count_completed"), 0, tel)
        self.assertEqual(tel.get("wash_count_failed"), 1, tel)
        self.assertEqual(combos[0]["wash_count_completed"], 0)
        self.assertEqual(combos[0]["wash_count_failed"], 1)

    def test_approved_deep_high_exact_rate_and_old_calibration_guard(self):
        from test_beta_runtime_path import BASE, descriptor, effective, hass, tick, _S
        from vwmruntimepkg import profiles as vp
        key = "roborock_q_revo"
        mid = vp.CATALOG[key]["model_ids"][0].split(".")[-1]
        entry = {"status": "approved", "level": "robot_dock_mixed", "model_id": key,
                 "dock_variant": "tank", "robot_count": 20, "uncertainty_percent": 35,
                 "usage_ml_per_m2": 15, "base_route": "deep",
                 "setting_rates": {"deep:medium": 15, "deep:high": 30, "standard:high": 14}}
        old = vp.COMMUNITY_APPROVED_RATES
        vp.COMMUNITY_APPROVED_RATES = {"approved": [entry]}
        try:
            dev = effective({}, descriptor(mid))
            self.assertEqual(dev["community_setting_rates"]["deep:high"], 30)
            def run(route, level, learned=False):
                state = {**BASE, "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True}
                if learned:
                    state.update(calibration_samples=6, calibration_factor=1.0)
                for i, area in enumerate((0, 10)):
                    h = hass(area=str(area), status="cleaning", vac="cleaning", intensity=level,
                             extra={"select.robot_mop_mode": _S(route)})
                    state, _ = tick.tick_device(h, dev, state, now_ts=10000+i*60000)
                return state["used_ml"]
            self.assertAlmostEqual(run("deep", "high"), 300, delta=0.1)
            self.assertAlmostEqual(run("standard", "high"), 140, delta=0.1)
            self.assertAlmostEqual(run("deep", "medium"), 150, delta=0.1)
            self.assertLess(run("deep", "high", learned=True), 300)
        finally:
            vp.COMMUNITY_APPROVED_RATES = old

    def test_wash_entry_retains_observed_wash_mode(self):
        from test_beta_runtime_path import BASE, descriptor, effective, hass, tick, _S
        dev = {**effective({}, descriptor("a97")), "wash_mode_entity": "select.wash"}
        state = {**BASE, "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True}
        for i, (status, vac, area, wash) in enumerate((("cleaning", "cleaning", 0, "standard"),
                ("cleaning", "cleaning", 10, "standard"), ("washing_the_mop", "returning", 13, "deep"))):
            h = hass(status=status, vac=vac, area=str(area), intensity="low", extra={"select.wash": _S(wash)})
            state, _ = tick.tick_device(h, dev, state, now_ts=10000+i*60000)
        observed = state["last_consumption_context"]["observed_settings"]["wash_mode"]["value"]
        self.assertEqual(observed, "deep")
        self.assertEqual(sum(v["area_m2"] for v in state["cycle_setting_buckets"]["combos"].values()), 13)

    def test_wash_entry_area_keeps_floor_setting(self):
        from test_beta_runtime_path import BASE, descriptor, effective, hass, tick
        dev = effective({}, descriptor("a97"))
        state = {**dict(BASE), "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True}
        ts = 10_000_000
        for status, vac, area, intensity in (("cleaning", "cleaning", "0", "low"),
                ("cleaning", "cleaning", "10", "low"),
                ("washing_the_mop", "returning", "13", "high"),
                ("washing_the_mop", "returning", "13", "high"),
                ("cleaning", "cleaning", "16", "low")):
            ts += 60_000
            state, _ = tick.tick_device(hass(status=status, vac=vac, area=area, intensity=intensity), dev, state, now_ts=ts)
        combos = list(state["cycle_setting_buckets"]["combos"].values())
        self.assertEqual(len(combos), 1, combos)
        self.assertEqual(combos[0]["settings"]["water_level"], "low")
        self.assertEqual(combos[0]["area_m2"], 16)

        # A change coinciding with wash entry cannot change the prior interval.
        def run(wash_level, resumed_level):
            s = {**dict(BASE), "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True}
            for i, (status, vac, area, intensity) in enumerate((
                    ("cleaning", "cleaning", "0", "low"),
                    ("cleaning", "cleaning", "10", "low"),
                    ("washing_the_mop", "returning", "13", wash_level),
                    ("washing_the_mop", "returning", "13", wash_level),
                    ("cleaning", "cleaning", "13", resumed_level),
                    ("cleaning", "cleaning", "16", resumed_level))):
                s, _ = tick.tick_device(hass(status=status, vac=vac, area=area, intensity=intensity),
                                        dev, s, now_ts=10_060_000 + i * 60_000)
            return s
        reference = run("low", "low")
        temporary = run("high", "low")
        self.assertAlmostEqual(reference["used_ml"], temporary["used_ml"])
        persisted = run("high", "high")
        self.assertGreater(persisted["used_ml"], reference["used_ml"])
        levels = {v["settings"]["water_level"] for v in persisted["cycle_setting_buckets"]["combos"].values()}
        self.assertEqual(levels, {"low", "high"})

    def test_m1_continuous_tick_with_washes_preserves_low_high_and_mixed_buckets(self):
        from test_beta_runtime_path import BASE, descriptor, effective, hass, tick

        dev = effective({}, descriptor("a97"))
        st = {**dict(BASE), "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True}
        ts = 10_000_000

        def t(**kw):
            nonlocal st, ts
            ts += 60_000
            st, _ = tick.tick_device(hass(**kw), dev, st, now_ts=ts)

        for tank in range(6):
            lv = ["low", "high", "mix"][tank % 3]
            for run_idx in range(12):
                i = lv if lv != "mix" else ("low" if run_idx % 2 else "high")
                t(area="0", intensity=i)
                for a in range(0, 46, 3):
                    t(status="cleaning", vac="cleaning", area=str(a), intensity=i)
                    if a in (15, 30):
                        for _ in range(3):
                            t(status="washing_the_mop", vac="returning", area=str(a), intensity=i)
                t(area="45", intensity=i)
                if (st.get("used_ml") or 0) > 3600:
                    break
            for _ in range(3):
                t(area="45", dock_err="water_empty", intensity=i)
            for _ in range(4):
                t(area="45", dock_err="ok", intensity=i)

        hist = st["calibration_history"]
        self.assertEqual(len(hist), 6)
        pure_lvls = {(h.get("settings_combo") or {}).get("water_level") for h in hist if not h.get("mixed_settings")}
        self.assertEqual(pure_lvls, {"low", "high"}, hist)
        mixed_comps = [len(h.get("tank_composition") or []) for h in hist if h.get("mixed_settings")]
        self.assertEqual(mixed_comps, [2, 2], hist)
        # Pure tank 0 (low) is confirmed; tanks 1-5 (high, mix, ...) are unconfirmed_assumed_full (M3)
        # so buckets now contain BOTH pure low and pure high AND tank_compositions!
        p = cs.build_community_payload(dev, st, contributor_id=str(cs.uuid4()), app_version="5.20.0")
        ok, err = cs.validate_community_payload(p)
        self.assertTrue(ok, err)
        bucket_lvls = {b["settings"]["water_level"] for b in p["buckets"] if not b["mixed_settings"]}
        self.assertEqual(bucket_lvls, {"low", "high"}, p["buckets"])
        self.assertEqual(len(p["tank_compositions"]), 2, p["tank_compositions"])
        self.assertTrue(all(tc["tank_status"] == "unconfirmed_assumed_full" and tc["measurement_source"] == "unconfirmed_repeatability" for tc in p["tank_compositions"]))
        self.assertEqual(p["cumulative"]["tanks_rejected"], 0)
        self.assertEqual(p["cumulative"]["tanks_unconfirmed_assumed_full"], 5)
        self.assertTrue(any(not b["mixed_settings"] and b["settings"]["water_level"] == "low" and b["wash_count_completed"] == 32 for b in p["buckets"]))

    def test_j2_separate_buckets_per_setting_combo_and_mixed_tank_via_tick_device(self):
        sys.path.insert(0, str(REPO / "tests"))
        from test_beta_runtime_path import _S, discovery, effective, tick

        ents = [
            dict(entity_id="vacuum.j2", platform="roborock", device_id="d2", unique_id="j2"),
            dict(entity_id="sensor.j2_area", platform="roborock", device_id="d2", translation_key="cleaning_area", unique_id="j2_a"),
            dict(entity_id="sensor.j2_dock_error", platform="roborock", device_id="d2", translation_key="dock_error", unique_id="j2_d"),
            dict(entity_id="select.j2_mop_mode", platform="roborock", device_id="d2", translation_key="mop_mode", unique_id="j2_mm"),
            dict(entity_id="select.j2_mop_intensity", platform="roborock", device_id="d2", translation_key="mop_intensity", unique_id="j2_mi"),
        ]
        desc = discovery.discover_descriptors(
            ents,
            [dict(id="d2", manufacturer="Roborock", model="roborock.vacuum.a144")],
            {
                "sensor.j2_area": {"state": "0", "attributes": {"unit_of_measurement": "m²"}},
                "sensor.j2_dock_error": {"state": "ok", "attributes": {}},
                "select.j2_mop_mode": {"state": "standard", "attributes": {}},
                "select.j2_mop_intensity": {"state": "low", "attributes": {}},
            },
        )[0]
        dev = effective({}, desc)

        class _SObj:
            def __init__(self, st, attrs=None):
                self.state = str(st)
                self.attributes = dict(attrs or {})

        class _H:
            def __init__(self):
                self.states = {}

        hass = _H()
        now = 10_000_000
        state = {
            "initialized": True,
            "used_ml": 0.0,
            "last_reset_ts": now,
            "last_reset_source": "card",
            "cycle_full_confirmed": True,
            "calibration_basis": "confirmed_full_nominal_empty",
        }
        # 2 pure low tanks, 2 pure high tanks, 1 mixed (low -> high) tank.
        # Use enough area per tank (~3800 ml predicted) and real confirmed refills.
        plan = [("low",), ("low",), ("high",), ("high",), ("low", "high")]
        for idx, levels in enumerate(plan):
            state["used_ml"] = 0.0
            state["last_reset_ts"] = now
            state["last_reset_source"] = "card"
            state["cycle_full_confirmed"] = True
            state["cycle_full_confirmation_source"] = "card"
            state["water_empty_active"] = False
            state["last_area"] = 0.0
            state.pop("cycle_setting_buckets", None)
            state.pop("cycle_setting_ml", None)
            area = 0.0
            for seg_i, lvl in enumerate(levels):
                hass.states = {
                    "vacuum.j2": _SObj("cleaning", {"status": "mopping"}),
                    "sensor.j2_area": _SObj(f"{area:.1f}", {"unit_of_measurement": "m²"}),
                    "sensor.j2_dock_error": _SObj("ok"),
                    "select.j2_mop_mode": _SObj("standard"),
                    "select.j2_mop_intensity": _SObj(lvl),
                }
                now += 60_000
                state, _ = tick.tick_device(hass, dev, state, now_ts=now)
                target_area = 760.0 if lvl == "low" else 420.0
                seg_target = target_area if len(levels) == 1 else target_area / 2.0
                n_steps = max(1, int(round(seg_target / 20.0)))
                step_area = seg_target / n_steps
                for _ in range(n_steps):
                    area += step_area
                    now += 60_000
                    hass.states["sensor.j2_area"] = _SObj(f"{area:.1f}", {"unit_of_measurement": "m²"})
                    state, _ = tick.tick_device(hass, dev, state, now_ts=now)
            now += 60_000
            hass.states["sensor.j2_dock_error"] = _SObj("water_empty")
            state, _ = tick.tick_device(hass, dev, state, now_ts=now)
            now += 60_000
            hass.states["vacuum.j2"] = _SObj("docked", {"status": "charging_completed"})
            hass.states["sensor.j2_dock_error"] = _SObj("ok")
            state, _ = tick.tick_device(hass, dev, state, now_ts=now)
            now += 60_000

        # Force latest context to something unrelated ("extreme") to verify it is NOT leaked.
        state["last_consumption_context"] = {"settings": {"water_level": "extreme"}}
        payload = cs.build_community_payload(dev, state, contributor_id=str(cs.uuid4()), app_version="5.20.0")
        ok, err = cs.validate_community_payload(payload)
        self.assertTrue(ok, err)
        buckets = payload["buckets"]
        by_lvl = {(b["mixed_settings"], b["settings"]["water_level"]): b for b in buckets}
        self.assertEqual(set(by_lvl), {(True, None)})
        self.assertEqual(by_lvl[(True, None)]["cleaning_run_count"], 0)

    def test_j2_spread_percent_is_real_dispersion_not_median_error(self):
        dev, state = _sample_device_and_state()
        # All identical errors -> true spread MUST be 0.0 (not 5.0!).
        state["calibration_history"] = [
            {"error_percent": 5.0, "accepted": True, "session_count": 2, "settings_combo": {"water_level": "low"}},
            {"error_percent": 5.0, "accepted": True, "session_count": 2, "settings_combo": {"water_level": "low"}},
            {"error_percent": 5.0, "accepted": True, "session_count": 2, "settings_combo": {"water_level": "low"}},
        ]
        p1 = cs.build_community_payload(dev, state, contributor_id=str(cs.uuid4()), app_version="5.20.0")
        self.assertEqual(p1["buckets"][0]["spread_percent"], 0.0)
        # Mixed signed errors -> positive dispersion P90 - P10.
        state["calibration_history"] = [
            {"error_percent": -10.0, "accepted": True, "session_count": 2, "settings_combo": {"water_level": "low"}},
            {"error_percent": 0.0, "accepted": True, "session_count": 2, "settings_combo": {"water_level": "low"}},
            {"error_percent": 10.0, "accepted": True, "session_count": 2, "settings_combo": {"water_level": "low"}},
        ]
        p2 = cs.build_community_payload(dev, state, contributor_id=str(cs.uuid4()), app_version="5.20.0")
        self.assertGreater(p2["buckets"][0]["spread_percent"], 15.0)

    def test_filtered_result_scopes_community_sharing_to_admins(self):
        import ast
        import types

        ws_path = REPO / "custom_components/ha_vacuum_water_monitor/websocket_api.py"
        tree = ast.parse(ws_path.read_text(encoding="utf-8"))
        fn_node = next(
            n for n in tree.body
            if isinstance(n, ast.AsyncFunctionDef) and n.name == "_filtered_result"
        )
        # Provide minimal module namespace for relative imports inside _filtered_result.
        pkg_name = "_vwm_ws_filter_test"
        pkg = types.ModuleType(pkg_name)
        pkg.__path__ = []
        fa = types.ModuleType(f"{pkg_name}.feature_access")

        async def _check_access(hass, user_id, feature, action, entities=(), policy=None):
            return True

        fa.check_access = _check_access
        fa.check_native_read = _check_access
        ec = types.ModuleType(f"{pkg_name}.external_counter")
        ec.source_entities = lambda dev: []
        sys.modules[pkg_name] = pkg
        sys.modules[f"{pkg_name}.feature_access"] = fa
        sys.modules[f"{pkg_name}.external_counter"] = ec
        added_mods = []
        for name in (
            "homeassistant",
            "homeassistant.auth",
            "homeassistant.auth.permissions",
            "homeassistant.auth.permissions.const",
        ):
            if name not in sys.modules:
                mod = types.ModuleType(name)
                if name.endswith(".const"):
                    mod.POLICY_READ = "read"
                sys.modules[name] = mod
                added_mods.append(name)
        try:
            class _FakeStorage:
                async def async_get_state(self):
                    return {"settings": {"community_sharing": {"consent_granted": False}}, "tank_states": {}}

            ns = {
                "__package__": pkg_name,
                "_storage": lambda hass: _FakeStorage(),
                "list_vacuums": lambda hass: [],
                "_shared_tank": lambda t: t,
                "build_vacuum_devices": lambda *a: [],
                "_redact_observed_sources": lambda v, fn: v,
                "_observed_source_locator": lambda hass, obs: None,
            }
            mod_ast = ast.Module(body=[fn_node], type_ignores=[])
            exec(compile(mod_ast, str(ws_path), "exec"), ns)
            _filtered_result = ns["_filtered_result"]

            class _FakeAuth:
                def __init__(self, users):
                    self._users = users

                async def async_get_user(self, uid):
                    return self._users.get(uid)

            class _FakeHass:
                def __init__(self, users):
                    self.auth = _FakeAuth(users)

            perms = types.SimpleNamespace(check_entity=lambda item, policy: True)
            users = {
                "u_admin": types.SimpleNamespace(id="u_admin", is_admin=True, permissions=perms),
                "u_member": types.SimpleNamespace(id="u_member", is_admin=False, permissions=perms),
            }
            hass = _FakeHass(users)
            payload = {
                "community_sharing": {"consent_granted": True},
                "settings": {"community_sharing": {"consent_granted": True}, "feature_access": {"schema": 1}},
            }

            admin_out = asyncio.run(_filtered_result(hass, "u_admin", payload))
            self.assertIn("community_sharing", admin_out)
            self.assertIn("community_sharing", admin_out["settings"])
            self.assertNotIn("feature_access", admin_out["settings"])

            member_out = asyncio.run(_filtered_result(hass, "u_member", payload))
            self.assertNotIn("community_sharing", member_out)
            self.assertNotIn("community_sharing", member_out["settings"])
            self.assertNotIn("feature_access", member_out["settings"])
        finally:
            for name in reversed(added_mods):
                sys.modules.pop(name, None)
            sys.modules.pop(f"{pkg_name}.external_counter", None)
            sys.modules.pop(f"{pkg_name}.feature_access", None)
            sys.modules.pop(pkg_name, None)

    def test_contribution_marker_legacy_evidence_and_unattempted_rotation(self):
        vac = "vacuum.robot"
        for evidence in ("ever_attempted", "last_sent_ts", "last_accepted_count", "last_sent_payload", "last_sent_payloads", "legacy_payload"):
            with self.subTest(evidence=evidence):
                internal = cs.default_internal_state()
                rec = cs.ensure_robot_credentials(internal, vac)
                if evidence == "last_sent_payloads":
                    internal[evidence][vac] = {"sent": True}
                elif evidence == "legacy_payload":
                    internal["last_sent_payload"] = {"sent": True}
                else:
                    rec[evidence] = {"sent": True} if evidence == "last_sent_payload" else 1
                cs.rotate_robot_credentials(internal, vac)
                self.assertTrue(internal["robots"][vac]["contribution_blocked"])
                internal["last_sent_payloads"] = {}
                internal["last_sent_payload"] = None
                cs.rotate_robot_credentials(internal, vac)
                self.assertTrue(internal["robots"][vac]["contribution_blocked"])
        fresh = cs.default_internal_state()
        cs.ensure_robot_credentials(fresh, vac)
        cs.rotate_robot_credentials(fresh, vac)
        self.assertFalse(fresh["robots"][vac]["contribution_blocked"])

    def test_k2_credentials_persisted_before_post_and_delete_cancels_inflight(self):
        import ast
        import copy
        import logging
        import sys
        import types
        from test_beta_runtime_path import descriptor

        def extract(rel, fn_name, ns):
            src = (REPO / "custom_components/ha_vacuum_water_monitor" / rel).read_text(encoding="utf-8")
            tree = ast.parse(src)
            node = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == fn_name)
            node.decorator_list = []
            mod = ast.Module(body=[node], type_ignores=[])
            exec(compile(mod, rel, "exec"), ns)
            return ns[fn_name]

        import test_beta_runtime_path  # noqa: F401
        import vwmruntimepkg.storage as sm
        import vwmruntimepkg.community_sharing as runtime_cs
        ac_mod_name = "homeassistant.helpers.aiohttp_client"
        prev_ac_mod = sys.modules.get(ac_mod_name)
        ac = types.ModuleType(ac_mod_name)
        ac.async_get_clientsession = lambda h: None
        sys.modules[ac_mod_name] = ac
        helpers_mod = sys.modules.get("homeassistant.helpers")
        if helpers_mod is not None:
            setattr(helpers_mod, "aiohttp_client", ac)
        old_ac = None

        def _fake_store_cls():
            class _FakeStore:
                def __init__(self, hass, version, key):
                    self._data = None

                async def async_load(self):
                    return copy.deepcopy(self._data)

                async def async_save(self, data):
                    self._data = copy.deepcopy(data)

            return _FakeStore

        old_store = getattr(sm, "Store", None)
        sm.Store = _fake_store_cls()
        old_jitter = runtime_cs.DEFAULT_JITTER_MAX_SECONDS
        runtime_cs.DEFAULT_JITTER_MAX_SECONDS = 0.0
        sys.modules["vwmruntimepkg.tick"].list_vacuums = lambda h: [descriptor("a97")]
        try:
            g = {
                "__package__": "vwmruntimepkg",
                "__name__": "vwmruntimepkg",
                "asyncio": asyncio,
                "DOMAIN": "ha_vacuum_water_monitor",
                "VERSION": "5.20.0",
                "HomeAssistant": object,
                "VacuumWaterStorage": object,
                "Any": object,
                "_LOGGER": logging.getLogger("k2"),
            }
            sub = extract("__init__.py", "_async_maybe_submit_community", dict(g))
            holder = {}

            class _WS:
                ActiveConnection = object

            dele = extract(
                "websocket_api.py",
                "_ws_delete_community_data",
                dict(g, websocket_api=_WS, _storage=lambda h: holder["s"]),
            )
            server = {}

            class _Resp:
                def __init__(self, status, body, hang=None):
                    self.status = status
                    self._body = body
                    self._hang = hang

                async def json(self, content_type=None):
                    if self._hang is not None:
                        await self._hang.wait()
                    return self._body

            class _Ctx:
                def __init__(self, fn):
                    self._fn = fn

                async def __aenter__(self):
                    return await self._fn()

                async def __aexit__(self, *args):
                    return False

            class _Sess:
                def __init__(self, hang_json=None):
                    self.started = asyncio.Event()
                    self.go = asyncio.Event()
                    self.hang_json = hang_json

                def post(self, url, json=None, headers=None, timeout=None, allow_redirects=True):
                    async def f():
                        self.started.set()
                        await self.go.wait()
                        server[json["contributor_id"]] = headers["X-VWM-Delete-Secret"]
                        return _Resp(200, {"status": "ok"}, hang=self.hang_json)

                    return _Ctx(f)

                def delete(self, url, headers=None, timeout=None, allow_redirects=True):
                    async def f():
                        cid = url.rsplit("/", 1)[1]
                        popped = server.pop(cid, None)
                        return _Resp(200, {"status": "deleted"}) if popped else _Resp(404, {})

                    return _Ctx(f)

            class _Conn:
                user = types.SimpleNamespace(is_active=True, is_admin=True)

                def send_result(self, mid, result):
                    self.result = result

            class _H:
                def __init__(self):
                    self.data = {}

            async def _run_cases():
                vac = "vacuum.robot"
                for prev in (False, True):
                    for action in ("delete", "withdraw", "restart"):
                        server.clear()
                        h = _H()
                        st = sm.VacuumWaterStorage(h)
                        await st.async_load()
                        h.data.setdefault("ha_vacuum_water_monitor", {})["_active_storage"] = st
                        st._data["tank_states"][vac] = {
                            "calibration_samples": 3,
                            "calibration_factor": 1.2,
                            "total_accepted_tanks": 3,
                            "initialized": True,
                        }
                        await st.async_set_community_consent("granted")
                        if prev:
                            def _seed(i):
                                r = cs.ensure_robot_credentials(i, vac)
                                r["last_sent_ts"] = 1.0
                                r["last_accepted_count"] = 1
                                server[r["contributor_id"]] = r["delete_secret"]
                                i["last_sent_payload"] = {"x": 1}
                            await st.async_update_community_internal(_seed)
                        holder["s"] = st
                        sess = _Sess()
                        ac.async_get_clientsession = lambda _h, _s=sess: _s
                        task = asyncio.create_task(sub(h, st, {vac: st._data["tank_states"][vac]}))
                        await asyncio.wait_for(sess.started.wait(), 5)
                        if action == "delete":
                            conn = _Conn()
                            await dele(h, conn, {"id": 1})
                            self.assertTrue(conn.result["delete_result"]["ok"])
                            self.assertEqual(len(server), 0, f"prev={prev} delete left record on server")
                            self.assertTrue((await st.async_get_community_internal())["robots"][vac]["contribution_blocked"])
                        elif action == "withdraw":
                            await st.async_set_community_consent("declined")
                        sess.go.set()
                        if action == "restart":
                            while not server:
                                await asyncio.sleep(0)
                            task.cancel()
                        try:
                            await task
                        except asyncio.CancelledError:
                            pass
                        known = {
                            r["contributor_id"]
                            for r in list(st._data[cs.COMMUNITY_INTERNAL_KEY]["robots"].values())
                            + list(st._data[cs.COMMUNITY_INTERNAL_KEY].get("retired_credentials") or [])
                        }
                        if action in ("withdraw", "restart"):
                            self.assertTrue(set(server).issubset(known), f"prev={prev} action={action} lost creds")
                            pub = (await st.async_get_state())["community_sharing"]
                            self.assertTrue(pub["has_submitted_data"], f"prev={prev} action={action} lost has_submitted_data")

                # An uncertain POST is persisted before I/O, retried with the same
                # identity, and blocked after withdrawal, restart and rename.
                server.clear()
                h = _H()
                st = sm.VacuumWaterStorage(h)
                await st.async_load()
                h.data.setdefault("ha_vacuum_water_monitor", {})["_active_storage"] = st
                st._data["tank_states"][vac] = {
                    "calibration_samples": 3, "calibration_factor": 1.2,
                    "total_accepted_tanks": 3, "initialized": True,
                }
                await st.async_set_community_consent("granted")
                class _Uncertain(_Sess):
                    def __init__(self):
                        super().__init__()
                        self.ids = []
                    def post(self, url, json=None, headers=None, timeout=None, allow_redirects=True):
                        async def f():
                            self.ids.append(json["contributor_id"])
                            self.started.set()
                            await self.go.wait()
                            server[json["contributor_id"]] = headers["X-VWM-Delete-Secret"]
                            raise TimeoutError("response lost")
                        return _Ctx(f)
                sess = _Uncertain()
                ac.async_get_clientsession = lambda _h: sess
                task = asyncio.create_task(sub(h, st, {vac: st._data["tank_states"][vac]}))
                await asyncio.wait_for(sess.started.wait(), 5)
                first = (await st.async_get_community_internal())["robots"][vac]
                self.assertTrue(first["contribution_attempted"])
                sess.go.set()
                await task
                await st.async_update_community_internal(lambda i: i["robots"][vac].update(retry_after_ts=0))
                await sub(h, st, {vac: st._data["tank_states"][vac]})
                self.assertEqual(sess.ids, [first["contributor_id"]] * 2)
                await st.async_set_community_consent("declined")
                await st.async_set_community_consent("granted")
                rotated = (await st.async_get_community_internal())["robots"][vac]
                self.assertNotEqual(first["contributor_id"], rotated["contributor_id"])
                self.assertTrue(rotated["contribution_blocked"])
                self.assertTrue(await st.async_rename_vacuum(vac, "vacuum.renamed"))
                restarted = sm.VacuumWaterStorage(h)
                restarted._store = st._store
                await restarted.async_load()
                h.data["ha_vacuum_water_monitor"]["_active_storage"] = restarted
                self.assertTrue((await restarted.async_get_community_internal())["robots"]["vacuum.renamed"]["contribution_blocked"])
                await sub(h, restarted, {"vacuum.renamed": restarted._data["tank_states"]["vacuum.renamed"]})
                self.assertEqual(len(sess.ids), 2)

                # A concurrent withdrawal must block the next identity even when
                # the original HTTP outcome is still unknown.
                server.clear()
                h = _H()
                st = sm.VacuumWaterStorage(h)
                await st.async_load()
                h.data.setdefault("ha_vacuum_water_monitor", {})["_active_storage"] = st
                st._data["tank_states"][vac] = {"calibration_samples": 3, "calibration_factor": 1.2, "total_accepted_tanks": 3, "initialized": True}
                await st.async_set_community_consent("granted")
                sess = _Uncertain()
                ac.async_get_clientsession = lambda _h: sess
                task = asyncio.create_task(sub(h, st, {vac: st._data["tank_states"][vac]}))
                await asyncio.wait_for(sess.started.wait(), 5)
                await st.async_set_community_consent("declined")
                await st.async_set_community_consent("granted")
                self.assertTrue((await st.async_get_community_internal())["robots"][vac]["contribution_blocked"])
                sess.go.set()
                await task
                await sub(h, st, {vac: st._data["tank_states"][vac]})
                self.assertEqual(len(sess.ids), 1)

                # Rename while a real client POST is pending must not recreate
                # the old entry or lose the attempt marker and sent state.
                server.clear()
                h = _H()
                st = sm.VacuumWaterStorage(h)
                await st.async_load()
                h.data.setdefault("ha_vacuum_water_monitor", {})["_active_storage"] = st
                st._data["tank_states"][vac] = {"calibration_samples": 3, "calibration_factor": 1.2, "total_accepted_tanks": 3, "initialized": True}
                await st.async_set_community_consent("granted")
                sess = _Sess()
                ac.async_get_clientsession = lambda _h: sess
                task = asyncio.create_task(sub(h, st, {vac: st._data["tank_states"][vac]}))
                await asyncio.wait_for(sess.started.wait(), 5)
                cid = (await st.async_get_community_internal())["robots"][vac]["contributor_id"]
                self.assertTrue(await st.async_rename_vacuum(vac, "vacuum.renamed"))
                sess.go.set()
                await task
                records = (await st.async_get_community_internal())["robots"]
                self.assertNotIn(vac, records)
                self.assertEqual(records["vacuum.renamed"]["contributor_id"], cid)
                self.assertTrue(records["vacuum.renamed"]["contribution_attempted"])
                self.assertGreater(records["vacuum.renamed"]["last_sent_ts"], 0)
                await st.async_set_community_consent("declined")
                self.assertTrue((await st.async_get_community_internal())["robots"]["vacuum.renamed"]["contribution_blocked"])

                # r4: restart after server stored, before resp.json()/post-POST persist.
                server.clear()
                h = _H()
                st = sm.VacuumWaterStorage(h)
                await st.async_load()
                st._data["tank_states"][vac] = {
                    "calibration_samples": 3,
                    "calibration_factor": 1.2,
                    "total_accepted_tanks": 3,
                    "initialized": True,
                }
                await st.async_set_community_consent("granted")
                holder["s"] = st
                hang = asyncio.Event()
                sess = _Sess(hang_json=hang)
                ac.async_get_clientsession = lambda _h, _s=sess: _s
                sess.go.set()
                task = asyncio.create_task(sub(h, st, {vac: st._data["tank_states"][vac]}))
                while not server:
                    await asyncio.sleep(0)
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
                known = {
                    r["contributor_id"]
                    for r in st._data[cs.COMMUNITY_INTERNAL_KEY]["robots"].values()
                }
                self.assertEqual(len(server), 1)
                self.assertEqual(len(set(server) & known), 1)

                # K3 reload_case: new storage withdraws consent & writes used_ml=777
                # while old task sleeps in jitter -> 0 on server, disk keeps False & 777.
                server.clear()
                h = _H()
                st = sm.VacuumWaterStorage(h)
                await st.async_load()
                st._data["tank_states"][vac] = {
                    "calibration_samples": 3,
                    "calibration_factor": 1.2,
                    "total_accepted_tanks": 3,
                    "initialized": True,
                }
                await st.async_set_community_consent("granted")
                sess = _Sess()
                sess.go.set()
                ac.async_get_clientsession = lambda _h, _s=sess: _s
                old_u = runtime_cs.random.uniform
                runtime_cs.DEFAULT_JITTER_MAX_SECONDS = 0.25
                runtime_cs.random.uniform = lambda a, b: b
                try:
                    task = asyncio.create_task(sub(h, st, {vac: st._data["tank_states"][vac]}))
                    await asyncio.sleep(0.05)
                    new_st = sm.VacuumWaterStorage(h)
                    new_st._store = st._store
                    await new_st.async_load()
                    await new_st.async_set_community_consent("declined")
                    new_st._data["tank_states"][vac]["used_ml"] = 777
                    await new_st._store.async_save(copy.deepcopy(new_st._data))
                    await task
                finally:
                    runtime_cs.random.uniform = old_u
                    runtime_cs.DEFAULT_JITTER_MAX_SECONDS = 0.0
                disk = st._store._data
                self.assertEqual(len(server), 0)
                self.assertFalse(disk[cs.COMMUNITY_INTERNAL_KEY]["consent_granted"])
                self.assertEqual(disk["tank_states"][vac]["used_ml"], 777)

                # M11: late publish after unload (missing _active_storage) sends ZERO requests!
                server.clear()
                h_late = _H()
                st_late = sm.VacuumWaterStorage(h_late)
                await st_late.async_load()
                st_late._data["tank_states"][vac] = {"calibration_samples": 3, "calibration_factor": 1.2, "total_accepted_tanks": 3, "initialized": True}
                await st_late.async_set_community_consent("granted")
                h_late.data.setdefault("ha_vacuum_water_monitor", {}).pop("_active_storage", None)
                s_late = _Sess()
                s_late.go.set()
                ac.async_get_clientsession = lambda _h, _s=s_late: _s
                await sub(h_late, st_late, {vac: st_late._data["tank_states"][vac]})
                self.assertEqual(len(server), 0, "late publish after unload must not send")

                # M11: rename preserves contributor_id and cumulative ledger instead of creating a second robot.
                h_rn = _H()
                st_rn = sm.VacuumWaterStorage(h_rn)
                await st_rn.async_load()
                st_rn._data["tank_states"][vac] = {"calibration_samples": 3, "calibration_factor": 1.2, "total_accepted_tanks": 3, "initialized": True}
                await st_rn.async_set_community_consent("granted")
                def _seed_rn(i):
                    r = cs.ensure_robot_credentials(i, vac)
                    r["cumulative"] = {"tanks_total": 7, "seen_tank_ts": [1]}
                    i.setdefault("last_sent_payloads", {})[vac] = {"ok": True}
                await st_rn.async_update_community_internal(_seed_rn)
                old_rn_cid = st_rn._data[cs.COMMUNITY_INTERNAL_KEY]["robots"][vac]["contributor_id"]
                self.assertTrue(await st_rn.async_rename_vacuum(vac, "vacuum.renamed"))
                robots_after = st_rn._data[cs.COMMUNITY_INTERNAL_KEY]["robots"]
                self.assertNotIn(vac, robots_after)
                self.assertEqual(robots_after["vacuum.renamed"]["contributor_id"], old_rn_cid)
                self.assertEqual(robots_after["vacuum.renamed"]["cumulative"]["tanks_total"], 7)
                self.assertIn("vacuum.renamed", st_rn._data[cs.COMMUNITY_INTERNAL_KEY]["last_sent_payloads"])

                # K3 _async_teardown cancels pending community submit task & clears _active_storage.
                td_ns = dict(
                    g,
                    DATA_STORAGE="storage",
                    DATA_TICK_UNSUB="tick_unsub",
                    DATA_TICKER="ticker",
                    async_run_cleanups=lambda _h: None,
                    async_unregister_card=lambda _h: asyncio.sleep(0),
                    async_clear_issues=lambda _h: None,
                    untrack_panel=lambda _h: None,
                )
                teardown = extract("__init__.py", "_async_teardown", td_ns)
                cancelled = asyncio.Event()
                async def _hang():
                    try:
                        await asyncio.sleep(10)
                    except asyncio.CancelledError:
                        cancelled.set()
                        raise
                ht = _H()
                ht.data["ha_vacuum_water_monitor"] = {
                    "_community_submit_tasks": {asyncio.create_task(_hang())},
                    "_active_storage": st,
                }
                await teardown(ht)
                self.assertTrue(cancelled.is_set())
                self.assertNotIn("_active_storage", ht.data["ha_vacuum_water_monitor"])

            asyncio.run(_run_cases())
        finally:
            runtime_cs.DEFAULT_JITTER_MAX_SECONDS = old_jitter
            if old_store is not None:
                sm.Store = old_store
            if prev_ac_mod is not None:
                sys.modules[ac_mod_name] = prev_ac_mod
            else:
                sys.modules.pop(ac_mod_name, None)

    def test_k6_total_accepted_tanks_seeded_on_upgrade_at_8_samples(self):
        import math
        from test_beta_runtime_path import BASE, descriptor, effective, hass, tick

        dev = effective({}, descriptor("a97"))
        st = {
            **dict(BASE),
            "last_area": 0.0,
            "last_reset_ts": 1_000_000,
            "cycle_full_confirmed": True,
            "cycle_full_confirmation_source": "card",
            "calibration_factor": 1.0,
            "calibration_samples": 8,
            "calibration_log_factors": [0.0] * 8,
            "calibration_basis": "confirmed_full_nominal_empty",
            "used_ml": 3800.0,
        }
        # First empty tank after upgrade from v5.18.0 (no total_accepted_tanks yet).
        st, _ = tick.tick_device(hass(area="0", status="cleaning", vac="cleaning", dock_err="water_empty"), dev, st, now_ts=2_000_000)
        self.assertEqual(st.get("total_accepted_tanks"), 9)
        internal = cs.default_internal_state()
        internal.update(consent_granted=True, consent_version=cs.CONSENT_VERSION)
        internal["robots"]["vacuum.robot"] = {"contributor_id": str(cs.uuid4()), "delete_secret": "s" * 32, "last_sent_ts": 1.0, "last_accepted_count": 8}
        self.assertTrue(cs.should_send_now(internal, "vacuum.robot", accepted_tank_count=st["total_accepted_tanks"], now_ts=1.0 + cs.WEEK_SECONDS + 10, app_version="5.20.0"))

    def test_k10_strict_catalog_keys_and_version_fullmatch(self):
        for fake in ("xiaomi_salon_kasi", "roborock_parter", "dreame_kuchnia", "eufy_moja_sypialnia"):
            self.assertEqual(cs._clean_model_id(fake), "unknown", fake)
        self.assertEqual(cs._clean_model_id("dreame_x50_ultra"), "dreame_x50_ultra")
        self.assertEqual(cs._clean_model_id("roborock.vacuum.a70"), "roborock.vacuum.a70")
        self.assertIsNone(cs._clean_version("5.20.0\n"))
        self.assertEqual(cs._clean_version("5.20.0"), "5.20.0")

    def test_k11_skips_state_copy_and_device_build_when_no_robot_is_due(self):
        import ast
        import logging
        import sys
        import types

        src = (REPO / "custom_components/ha_vacuum_water_monitor/__init__.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        node = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "_async_maybe_submit_community")
        ns = {
            "__package__": "vwmruntimepkg",
            "__name__": "vwmruntimepkg",
            "asyncio": asyncio,
            "DOMAIN": "ha_vacuum_water_monitor",
            "VERSION": "5.20.0",
            "HomeAssistant": object,
            "VacuumWaterStorage": object,
            "Any": object,
            "_LOGGER": logging.getLogger("k11"),
        }
        exec(compile(ast.Module(body=[node], type_ignores=[]), "__init__.py", "exec"), ns)
        sub = ns["_async_maybe_submit_community"]

        calls = {"get_state": 0, "list_vacuums": 0}
        import vwmruntimepkg.tick as rt_tick
        old_lv = rt_tick.list_vacuums
        rt_tick.list_vacuums = lambda h: (calls.__setitem__("list_vacuums", calls["list_vacuums"] + 1) or [])
        ac_mod_name = "homeassistant.helpers.aiohttp_client"
        prev_ac = sys.modules.get(ac_mod_name)
        ac = types.ModuleType(ac_mod_name)
        ac.async_get_clientsession = lambda h: (_ for _ in ()).throw(AssertionError("should not fetch session"))
        sys.modules[ac_mod_name] = ac
        try:
            class _SpyStorage:
                async def async_get_community_internal(self):
                    return {
                        **cs.default_internal_state(),
                        "consent_granted": True,
                        "consent_version": cs.CONSENT_VERSION,
                        "consent_granted_ts": 1000,
                        "robots": {"vacuum.a": {"contributor_id": str(cs.uuid4()), "delete_secret": "s" * 32, "last_sent_ts": 10**12, "last_accepted_count": 5}},
                    }

                async def async_get_state(self):
                    calls["get_state"] += 1
                    raise AssertionError("async_get_state must not be called when not due")

            storage = _SpyStorage()
            storage.async_update_community_internal = AsyncMock(side_effect=AssertionError("pre-consent tank must not cause a write"))
            h = types.SimpleNamespace(data={"ha_vacuum_water_monitor": {"_active_storage": storage}})
            asyncio.run(sub(h, storage, {"vacuum.a": {"calibration_samples": 5, "total_accepted_tanks": 5,
                        "calibration_history": [{"ts": 500, "session_count": 2, "accepted": True}]}}))
            storage.async_update_community_internal.assert_not_awaited()
            self.assertEqual(calls, {"get_state": 0, "list_vacuums": 0})
        finally:
            rt_tick.list_vacuums = old_lv
            if prev_ac is not None:
                sys.modules[ac_mod_name] = prev_ac
            else:
                sys.modules.pop(ac_mod_name, None)

    def test_review_fixes_retired_delete_v1_v2_consent_cutoff_and_privacy_sample(self):
        import ast
        import copy
        import logging
        import re
        import sys
        import types

        # 1. PRIVACY.md sample JSON MUST pass Python strict validator.
        md = (REPO / "PRIVACY.md").read_text(encoding="utf-8")
        m = re.search(r"## Sample packet\s+```json\s*(\{.*?\})\s*```", md, re.S)
        self.assertIsNotNone(m)
        sample = json.loads(m.group(1))
        ok, err = cs.validate_community_payload(sample)
        self.assertTrue(ok, f"PRIVACY.md sample invalid: {err}")

        # 2. community_group_key supports robot_dock_mixed.
        self.assertEqual(
            cs.community_group_key({"level": "robot_dock_mixed", "model_id": "a97", "dock_variant": "tank"}),
            "robot_dock_mixed:a97:tank",
        )

        # 3. Deleting after withdrawal with ONLY retired_credentials (empty last_sent_payload)
        # MUST send DELETE, persist cleared retired_credentials, and set has_submitted_data=False.
        import test_beta_runtime_path  # noqa: F401
        import vwmruntimepkg.storage as sm
        ac_mod_name = "homeassistant.helpers.aiohttp_client"
        prev_ac_mod = sys.modules.get(ac_mod_name)
        ac = types.ModuleType(ac_mod_name)
        deleted_ids: list[str] = []

        class _Resp:
            def __init__(self, status, body):
                self.status = status
                self._body = body

            async def json(self, content_type=None):
                return self._body

        class _Ctx:
            def __init__(self, fn):
                self._fn = fn

            async def __aenter__(self):
                return await self._fn()

            async def __aexit__(self, *args):
                return False

        class _DelSess:
            def delete(self, url, headers=None, timeout=None, allow_redirects=True):
                async def _go():
                    deleted_ids.append(url.rsplit("/", 1)[1])
                    return _Resp(200, {"status": "deleted"})
                return _Ctx(_go)

        ac.async_get_clientsession = lambda _h: _DelSess()
        sys.modules[ac_mod_name] = ac
        helpers_mod = sys.modules.get("homeassistant.helpers")
        if helpers_mod is not None:
            setattr(helpers_mod, "aiohttp_client", ac)

        class _FakeStore:
            def __init__(self, hass, version, key, **kwargs):
                self._data = None

            async def async_load(self):
                return copy.deepcopy(self._data)

            async def async_save(self, data):
                self._data = copy.deepcopy(data)

        old_store = getattr(sm, "Store", None)
        sm.Store = _FakeStore
        try:
            src = (REPO / "custom_components/ha_vacuum_water_monitor/websocket_api.py").read_text(encoding="utf-8")
            tree = ast.parse(src)
            node = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "_ws_delete_community_data")
            node.decorator_list = []
            holder = {}

            class _WS:
                ActiveConnection = object

            ns = {
                "__package__": "vwmruntimepkg",
                "__name__": "vwmruntimepkg",
                "asyncio": asyncio,
                "DOMAIN": "ha_vacuum_water_monitor",
                "HomeAssistant": object,
                "Any": object,
                "websocket_api": _WS,
                "_storage": lambda _h: holder["s"],
                "_LOGGER": logging.getLogger("rev1"),
            }
            exec(compile(ast.Module(body=[node], type_ignores=[]), "websocket_api.py", "exec"), ns)
            dele = ns["_ws_delete_community_data"]

            class _Conn:
                user = types.SimpleNamespace(is_active=True, is_admin=True)

                def send_result(self, mid, result):
                    self.result = result

            class _H:
                def __init__(self):
                    self.data = {}

            async def _run():
                h = _H()
                st = sm.VacuumWaterStorage(h)
                await st.async_load()
                holder["s"] = st
                # Simulate v1 consent WITHOUT consent_granted_ts upgrading to v2.
                def _seed_v1(i):
                    i["consent_granted"] = True
                    i["consent_decision"] = "granted"
                    i["consent_version"] = "2026-12-31.v1"
                    i["consent_granted_ts"] = 1000
                    r = cs.ensure_robot_credentials(i, "vacuum.robot")
                    r["ever_attempted"] = True
                    r["cumulative"] = cs.update_cumulative_ledger(None, {"calibration_history": [
                        {"ts": 2000, "session_count": 2, "accepted": True, "area_m2": 100}]})
                await st.async_update_community_internal(_seed_v1)
                old_cid = st._data[cs.COMMUNITY_INTERNAL_KEY]["robots"]["vacuum.robot"]["contributor_id"]
                await st.async_set_community_consent("granted")
                renewed = st._data[cs.COMMUNITY_INTERNAL_KEY]
                self.assertGreater(renewed["consent_granted_ts"], 2000)
                self.assertNotEqual(renewed["robots"]["vacuum.robot"]["contributor_id"], old_cid)
                self.assertNotIn("cumulative", renewed["robots"]["vacuum.robot"])
                self.assertIn(old_cid, {r["contributor_id"] for r in renewed["retired_credentials"]})
                payload = cs.build_community_payload({}, {"calibration_history": [
                    {"ts": 2000, "session_count": 2, "accepted": True, "area_m2": 100}]},
                    contributor_id=str(cs.uuid4()), app_version="5.20.0",
                    consent_granted_ts=renewed["consent_granted_ts"])
                self.assertEqual(payload["cumulative"]["total_cleaning_runs"], 0)

                # Now withdraw (rotates credentials into retired_credentials) with empty last_sent_payload.
                await st.async_set_community_consent("declined")
                def _clear_last(i):
                    i["last_sent_payload"] = None
                    i["last_sent_payloads"] = {}
                await st.async_update_community_internal(_clear_last)
                self.assertEqual(len(st._data[cs.COMMUNITY_INTERNAL_KEY]["retired_credentials"]), 1)

                conn = _Conn()
                await dele(h, conn, {"id": 1})
                self.assertTrue(conn.result["delete_result"]["ok"])
                self.assertIn(old_cid, deleted_ids)
                self.assertEqual(st._data[cs.COMMUNITY_INTERNAL_KEY]["retired_credentials"], [])
                self.assertFalse(conn.result["community_sharing"]["has_submitted_data"])

                # More than 50 inherited credentials survive renewal, restart,
                # failed DELETE and concurrent withdrawal, then a confirmed retry.
                h = _H()
                st = sm.VacuumWaterStorage(h)
                await st.async_load()
                holder["s"] = st
                def seed_many(i):
                    i.update(consent_granted=True, consent_decision="granted", consent_version="old")
                    for n in range(60):
                        cs.ensure_robot_credentials(i, f"vacuum.robot_{n}")["ever_attempted"] = True
                await st.async_update_community_internal(seed_many)
                await st.async_set_community_consent("granted")
                before = {r["contributor_id"] for r in (await st.async_get_community_internal())["retired_credentials"]}
                self.assertEqual(len(before), 60)
                restarted = sm.VacuumWaterStorage(h)
                restarted._store = st._store
                await restarted.async_load()
                holder["s"] = restarted
                started, go = asyncio.Event(), asyncio.Event()
                class _Failing:
                    def delete(self, url, headers=None, timeout=None, allow_redirects=True):
                        async def response():
                            started.set()
                            await go.wait()
                            return _Resp(503, {})
                        return _Ctx(response)
                ac.async_get_clientsession = lambda _h: _Failing()
                conn = _Conn()
                task = asyncio.create_task(dele(h, conn, {"id": 2}))
                await asyncio.wait_for(started.wait(), 5)
                await restarted.async_set_community_consent("granted")
                def seed_concurrent(i):
                    cs.ensure_robot_credentials(i, "vacuum.concurrent")["ever_attempted"] = True
                await restarted.async_update_community_internal(seed_concurrent)
                concurrent_id = (await restarted.async_get_community_internal())["robots"]["vacuum.concurrent"]["contributor_id"]
                await restarted.async_set_community_consent("declined")
                go.set()
                await task
                self.assertFalse(conn.result["delete_result"]["ok"])
                retained = {r["contributor_id"] for r in (await restarted.async_get_community_internal())["retired_credentials"]}
                self.assertTrue(before | {concurrent_id} <= retained)
                again = sm.VacuumWaterStorage(h)
                again._store = restarted._store
                await again.async_load()
                holder["s"] = again
                ac.async_get_clientsession = lambda _h: _DelSess()
                conn = _Conn()
                await dele(h, conn, {"id": 3})
                self.assertTrue(conn.result["delete_result"]["ok"])
                self.assertTrue(before | {concurrent_id} <= set(deleted_ids))
                self.assertEqual((await again.async_get_community_internal())["retired_credentials"], [])
                await dele(h, _Conn(), {"id": 4})  # idempotent retry
                await again.async_set_community_consent("granted")
                await again.async_update_community_internal(seed_concurrent)
                started, go = asyncio.Event(), asyncio.Event()
                ac.async_get_clientsession = lambda _h: _Failing()
                task = asyncio.create_task(dele(h, _Conn(), {"id": 5}))
                await asyncio.wait_for(started.wait(), 5)
                await again.async_set_community_consent("granted")
                go.set()
                await task
                self.assertTrue((await again.async_get_community_internal())["consent_granted"])

            asyncio.run(_run())
        finally:
            sm.Store = old_store
            if prev_ac_mod is not None:
                sys.modules[ac_mod_name] = prev_ac_mod
            else:
                sys.modules.pop(ac_mod_name, None)

    def test_review_fixes_m1_m2_m3_m9_m12_runtime_regressions(self):
        from test_beta_runtime_path import BASE, SIGNALS, _S, descriptor, effective, hass, tick

        # 1. M1: room task_scope is NOT overwritten to 'full', and pre-wash does NOT make a pure tank mixed.
        dev = effective({}, descriptor("a97"))
        st = {**dict(BASE), "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True}
        ts = 10_000_000

        def t(s_obj, **kw):
            nonlocal ts
            ts += 60_000
            s_obj, _ = tick.tick_device(hass(**kw), dev, s_obj, now_ts=ts)
            return s_obj

        st = t(st, status="washing_the_mop", vac="returning", area="0", intensity="low")
        st = t(st, status="room_cleaning", vac="cleaning", area="0", intensity="low")
        st = t(st, status="cleaning", vac="cleaning", area="10", intensity="low")
        st = t(st, status="cleaning", vac="cleaning", area="20", intensity="low")
        self.assertEqual(st.get("session_task_scope"), "room")
        combos = (st.get("cycle_setting_buckets") or {}).get("combos") or {}
        self.assertEqual(len(combos), 1, combos)
        only_c = next(iter(combos.values()))
        self.assertEqual(only_c["settings"]["task_scope"], "room")
        self.assertEqual(only_c["wash_count_completed"], 1)

        # 2. M2: setting_model predicting accurately must NOT trigger false drift;
        # and M9: unrelated error 2 min after completed wash must NOT revert wash to 0+1.
        st2 = {**dict(BASE), "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True}
        ts = 20_000_000

        def t2(s_obj, **kw):
            nonlocal ts
            ts += 60_000
            s_obj, _ = tick.tick_device(hass(**kw), dev, s_obj, now_ts=ts)
            return s_obj

        st2 = t2(st2, status="cleaning", vac="cleaning", area="0", intensity="medium")
        st2 = t2(st2, status="cleaning", vac="cleaning", area="10", intensity="medium")
        st2 = t2(st2, status="washing_the_mop", vac="returning", area="10", intensity="medium")
        st2 = t2(st2, status="cleaning", vac="cleaning", area="12", intensity="medium")
        st2 = t2(st2, status="cleaning", vac="cleaning", area="14", intensity="medium")
        st2 = t2(st2, status="error", vac="error", area="14", intensity="medium")
        tel2 = st2.get("cycle_dock_telemetry") or {}
        self.assertEqual(tel2.get("wash_count_completed"), 1, tel2)
        self.assertEqual(int(tel2.get("wash_count_failed") or 0), 0, tel2)

        # N1: M2 drift learning is reverted. Partial refills (80% full) on a confirmed
        # robot never alter calibration_factor/samples or create unconfirmed_drift, and
        # any legacy unconfirmed_drift left in state by test builds is ignored harmlessly.
        from test_beta_runtime_path import sc as _rt_sc
        pr_state = {
            **dict(BASE),
            "last_area": 0,
            "last_reset_ts": 1000,
            "cycle_full_confirmed": True,
            "calibration_samples": 2,
            "calibration_factor": 1.0,
        }
        ts = 30_000_000
        for _cyc in range(5):
            pr_state = t2(pr_state, status="cleaning", vac="cleaning", area="0", intensity="medium")
            for a in range(20, 520, 20):
                pr_state = t2(pr_state, status="cleaning", vac="cleaning", area=str(a), intensity="medium")
                if (pr_state.get("used_ml") or 0) >= 3040:
                    break
            for _ in range(3):
                pr_state = t2(pr_state, status="charging", vac="docked", area=str(int(pr_state["last_area"])), dock_err="water_empty")
            for _ in range(3):
                pr_state = t2(pr_state, status="charging", vac="docked", area=str(int(pr_state["last_area"])), dock_err="ok")
        self.assertEqual(pr_state["calibration_samples"], 2)
        self.assertEqual(pr_state["calibration_factor"], 1.0)
        self.assertNotIn("unconfirmed_drift", pr_state)
        self.assertEqual(pr_state["calibration_history"][0]["reason"], "calibration_sample_full_unconfirmed")

        legacy_drift = {"active": True, "factor": 1.35, "confirmed_anchor": 1.0, "samples": 4, "streak": [0.3] * 4}
        st_clean = {**dict(BASE), "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True, "calibration_samples": 2, "calibration_factor": 1.0}
        st_dirty = {**st_clean, "unconfirmed_drift": legacy_drift}
        ts = 35_000_000
        st_clean, _ = tick.tick_device(hass(status="cleaning", vac="cleaning", area="0", intensity="medium"), dev, st_clean, now_ts=ts)
        st_clean, _ = tick.tick_device(hass(status="cleaning", vac="cleaning", area="20", intensity="medium"), dev, st_clean, now_ts=ts + 60_000)
        st_dirty, _ = tick.tick_device(hass(status="cleaning", vac="cleaning", area="0", intensity="medium"), dev, st_dirty, now_ts=ts)
        st_dirty, _ = tick.tick_device(hass(status="cleaning", vac="cleaning", area="20", intensity="medium"), dev, st_dirty, now_ts=ts + 60_000)
        self.assertEqual(st_dirty["used_ml"], st_clean["used_ml"])
        self.assertEqual(
            _rt_sc.estimate_water_state(dev, st_dirty, {})["uncertainty_percent"],
            _rt_sc.estimate_water_state(dev, st_clean, {})["uncertainty_percent"],
        )

        # 3. M3: unconfirmed_repeatability_confirmed_shift is classified as unconfirmed_learned,
        # and outlier calibration_sample_full_unconfirmed does NOT pollute buckets[].
        self.assertEqual(
            cs._classify_tank_status({"accepted": False, "reason": "unconfirmed_repeatability_confirmed_shift"}, confirmed_n=0, unconf_n=5),
            "unconfirmed_learned",
        )
        t_pollute = {
            "calibration_samples": 1,
            "calibration_factor": 1.0,
            "calibration_history": [
                {"ts": 1000, "accepted": False, "reason": "calibration_sample_full_unconfirmed", "target_ml": 3800, "predicted_ml": 2500, "error_percent": -34.0, "settings": {"water_level": "medium", "route": "standard"}},
            ],
        }
        p_pollute = cs.build_community_payload(dev, t_pollute, contributor_id=str(cs.uuid4()), app_version="5.20.0")
        # Neither outlier tank enters grouped buckets; only the unpolluted fallback summary bucket (factor 1.0, spread None) is emitted.
        self.assertEqual(len(p_pollute["buckets"]), 1)
        self.assertTrue(p_pollute["buckets"][0]["mixed_settings"])
        self.assertEqual(p_pollute["buckets"][0]["learned_factor"], 1.0)
        self.assertIsNone(p_pollute["buckets"][0]["spread_percent"])

        # 4. M9: flat duration_sensor ticks do NOT add wall-clock time.
        dur_sigs = dict(SIGNALS)
        dur_sigs["sensor.robot_duration"] = "cleaning_time"
        dev_dur = effective({}, descriptor("a97", signals=dur_sigs))
        st_dur = {**dict(BASE), "last_area": 0, "last_reset_ts": 1000, "cycle_full_confirmed": True, "last_duration_seconds": 0}
        ts = 40_000_000
        for step_i, (a, dsec) in enumerate(((0, 0), (10, 60), (10, 60), (10, 60), (20, 120))):
            ts += 60_000
            st_dur, _ = tick.tick_device(
                hass(status="cleaning", vac="cleaning", area=str(a), extra={"sensor.robot_duration": _S(str(dsec), {"unit_of_measurement": "s"})}),
                dev_dur, st_dur, now_ts=ts,
            )
        dur_total = sum(c["duration_min"] for c in (st_dur.get("cycle_setting_buckets") or {}).get("combos", {}).values())
        self.assertAlmostEqual(dur_total, 2.0, places=2)

        # 5. M12: water_total_ml <= 800 clears inferred dock_clean; plumbed clears tracked_reservoir_inferred.
        wt_cfg = {"configured_devices": [{"vacuum_entity": "vacuum.robot", "water_total_ml": 250, "config_provenance": {"authored_fields": ["vacuum_entity", "water_total_ml"]}}]}
        d_wt = effective(wt_cfg, descriptor("a08"))
        self.assertIsNone(d_wt.get("tracked_reservoir"))
        self.assertIsNone(d_wt.get("refill_on_clear"))
        pl_cfg = {"configured_devices": [{"vacuum_entity": "vacuum.robot", "dock_variant": "plumbed", "config_provenance": {"authored_fields": ["vacuum_entity", "dock_variant"]}}]}
        d_pl = effective(pl_cfg, descriptor("a08"))
        self.assertIsNone(d_pl.get("tracked_reservoir"))
        self.assertIsNone(d_pl.get("refill_on_clear"))


if __name__ == "__main__":
    unittest.main()
