"""Phase 10 Tests — Unified Admin Dashboard (Branding, Announcements, Plan Quotas, Feature Flags,
System Health/Memory/Storage/AI Overview, Security Audit Log, On-Demand FTS5 Backup Snapshot,
and Strict Server-Side Admin Authorization).
"""
from __future__ import annotations

import os
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row
from werkzeug.security import generate_password_hash

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-phase10-32-chars-min")
os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost:5432/test")
os.environ.setdefault("MEDREF_SKIP_DB_INIT", "1")

import app as medref
from clinical_fts_engine import ExternalReferenceFTSIndex

PG_TEST_URL = os.getenv(
    "MEDREF_PG_TEST_URL",
    "postgresql://medref_test:medref_test_pw@127.0.0.1:5432/medref_drill_src",
)


def _pg_available() -> bool:
    try:
        with psycopg.connect(PG_TEST_URL, connect_timeout=2) as conn:
            conn.execute("SELECT 1")
        return True
    except Exception:
        return False


@pytest.mark.skipif(not _pg_available(), reason="Local PostgreSQL 16 test DB not running")
def test_p10_admin_dashboard_platform_config_audit_health_and_rbac_real_pg(tmp_path, monkeypatch):
    """Verify server-side Admin RBAC (403 for non-admins), branding/announcements/quotas/flags, audit log, health & FTS5 snapshot."""
    fts_path = tmp_path / "p10_fts.sqlite"
    snap_path = tmp_path / "p10_snap.sqlite.gz"

    monkeypatch.setenv("DB_SSLMODE", "disable")
    monkeypatch.setenv("DATABASE_URL", PG_TEST_URL)
    monkeypatch.setattr(medref, "DB_URI", PG_TEST_URL)
    monkeypatch.setenv("ADMIN_EMAIL", "admin@medref.test")
    monkeypatch.setenv("ADMIN_PASSWORD", "AdminPass123456!")
    monkeypatch.setenv("EXTERNAL_FTS_PATH", str(fts_path))
    monkeypatch.setenv("EXTERNAL_FTS_SNAPSHOT_PATH", str(snap_path))
    ext_fts = ExternalReferenceFTSIndex(index_path=fts_path)
    ext_fts.index_book_chunks(
        book_id=505,
        scope="public",
        owner_id=None,
        title="2024 Consensus",
        filename="consensus.pdf",
        passages=[(1262, "Page 1262", "DKA criteria: glucose >= 200 mg/dL, beta-hydroxybutyrate >= 3.0 mmol/L, pH < 7.3.")],
    )
    monkeypatch.setattr(medref, "external_fts", ext_fts)

    medref.close_db_pool()
    medref.app.config["WTF_CSRF_ENABLED"] = False
    medref.app.config["TESTING"] = True
    medref.initialize_database()

    admin_email = "p10.admin@medref.test"
    doc_email = "p10.doc@medref.test"
    pw = "Phase10Secure!2026"
    with psycopg.connect(PG_TEST_URL, row_factory=dict_row) as conn:
        conn.execute("SET search_path TO medref_private")
        conn.execute("DELETE FROM app_settings WHERE key IN ('platform_branding','platform_plan_config','platform_feature_flags')")
        conn.execute("DELETE FROM admin_audit_log WHERE actor_email=%s", (admin_email,))
        conn.execute("DELETE FROM users WHERE email IN (%s, %s)", (admin_email, doc_email))
        conn.execute("INSERT INTO users(email,password,admin,paid,role) VALUES(%s,%s,1,1,'admin')", (admin_email, generate_password_hash(pw)))
        conn.execute("INSERT INTO users(email,password,admin,paid,role) VALUES(%s,%s,0,0,'doctor')", (doc_email, generate_password_hash(pw)))
        conn.commit()

    try:
        adm = medref.app.test_client()
        doc = medref.app.test_client()
        assert adm.post("/api/auth", json={"email": admin_email, "password": pw}).status_code == 200
        assert doc.post("/api/auth", json={"email": doc_email, "password": pw}).status_code == 200

        # 1. Server-side RBAC: Regular doctor gets 403 on ALL Admin Dashboard endpoints
        assert doc.get("/api/admin/platform-config").status_code == 403
        assert doc.patch("/api/admin/platform-config", json={"branding": {"platform_name": "Hacked"}}).status_code == 403
        assert doc.get("/api/admin/system-overview").status_code == 403
        assert doc.get("/api/admin/audit-log").status_code == 403
        assert doc.post("/api/admin/backup/fts-snapshot").status_code == 403

        # 2. Admin updates Platform Branding, Announcement, Plan Quotas, and Feature Flags without code edits
        r_upd = adm.patch(
            "/api/admin/platform-config",
            json={
                "branding": {
                    "platform_name": "MedReference AI Pro",
                    "announcement_active": True,
                    "announcement_ar": "تحديث معايير 2024 للحماض الكيتوني متاح الآن",
                    "announcement_en": "2024 DKA Consensus guidelines are now live",
                },
                "plans": {
                    "free_daily_quota": 12,
                    "pro_daily_quota": 250,
                },
                "feature_flags": {
                    "voice_dictation": False,
                    "abg_ecg": True,
                },
            },
        )
        assert r_upd.status_code == 200, r_upd.get_data(as_text=True)
        cfg = r_upd.get_json()
        assert cfg["branding"]["platform_name"] == "MedReference AI Pro"
        assert cfg["branding"]["announcement_active"] is True
        assert cfg["plans"]["free_daily_quota"] == 12
        assert cfg["feature_flags"]["voice_dictation"] is False

        # Public config exposes safe branding & flags ONLY (no secrets/providers)
        pub = doc.get("/api/platform/config").get_json()
        assert pub["branding"]["platform_name"] == "MedReference AI Pro"
        assert pub["feature_flags"]["voice_dictation"] is False
        assert "GEMINI_API_KEY" not in str(pub)

        # Dynamic plan_limits() immediately reflects Admin-saved quota (12/day for free user)
        lim = medref.plan_limits({"id": 999, "admin": 0, "paid": 0})
        assert lim["daily_quota"] == 12

        # 3. On-Demand $0 FTS5 Backup Snapshot + System Health Overview + Audit Log
        r_bk = adm.post("/api/admin/backup/fts-snapshot")
        assert r_bk.status_code == 200 and r_bk.get_json()["ok"] is True
        assert snap_path.is_file() and snap_path.stat().st_size > 0

        ov = adm.get("/api/admin/system-overview").get_json()
        assert ov["health"]["status"] == "ok" and ov["health"]["rss_memory_mb"] > 0
        assert ov["inventory"]["users_total"] >= 2
        assert ov["backup"]["destructive_restore_guard"] is True
        assert ov["storage"]["fts5_external"]["chunks"] == 1

        aud = adm.get("/api/admin/audit-log?limit=10").get_json()
        actions = [e["action"] for e in aud["events"]]
        assert "update_platform_config" in actions
        assert "fts5_snapshot_backup" in actions
    finally:
        with psycopg.connect(PG_TEST_URL) as conn:
            conn.execute("SET search_path TO medref_private")
            conn.execute("DELETE FROM app_settings WHERE key IN ('platform_branding','platform_plan_config','platform_feature_flags')")
            conn.execute("DELETE FROM admin_audit_log WHERE actor_email=%s", (admin_email,))
            conn.execute("DELETE FROM users WHERE email IN (%s, %s)", (admin_email, doc_email))
            conn.commit()
        medref.close_db_pool()
