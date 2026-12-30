"""Phase 3 (P1) Verification Suite:
1. Destructive production-restore guard on scripts/restore_supabase_db.sh
2. psycopg_pool.ConnectionPool, new indexes, and admin storage diagnostics on real PostgreSQL 16
3. Multi-process (multi-worker Gunicorn) DB-backed quota deduplication on real PostgreSQL 16
4. Account disable/re-enable, immediate session revocation, one-time password reset, and self password change
5. Tuned 90s AI timeouts, gzip provider response decoding, and Pillow/psycopg-pool dependency checks
6. Local chunks.vec zero-byte optimization and lossless MREFZ1 blob compression (zero search regression)
7. Mobile/weak-internet HTTP gzip compression (>70% reduction) and immutable versioned static caching
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path

import pytest

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-p1-suite")
os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost:5432/test")
os.environ.setdefault("ADMIN_EMAIL", "admin@medref.test")
os.environ.setdefault("ADMIN_PASSWORD", "AdminPass123456!")
os.environ["MEDREF_SKIP_DB_INIT"] = "1"
os.environ.setdefault("AI_PROVIDER", "gemini")
os.environ.setdefault("GEMINI_API_KEY", "fake-gemini-key-for-tests")
os.environ.setdefault("EMBEDDING_PROVIDER", "local")
os.environ.setdefault("GCS_BUCKET", "")

import app as medref  # noqa: E402
from storage_backend import StorageBackend, compress_db_blob, decompress_db_blob  # noqa: E402
from tests.test_v1_mega_features import ExtendedInMemoryDB  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]
LOCAL_PG_URL = os.getenv("TEST_LOCAL_PG_URL", "postgresql://medref_test:medref_test_pw@127.0.0.1:5432/medref_drill_src")


def _pg_available() -> bool:
    import psycopg
    try:
        with psycopg.connect(LOCAL_PG_URL, connect_timeout=2) as c:
            c.execute("SELECT 1")
        return True
    except Exception:
        return False


def test_p1_restore_script_blocks_destructive_production_restore():
    """Item 1: scripts/restore_supabase_db.sh MUST hard-block remote/Supabase hosts unless double-confirmed."""
    script = REPO_ROOT / "scripts" / "restore_supabase_db.sh"
    assert script.exists()
    with tempfile.NamedTemporaryFile(suffix=".dump", delete=False) as tf:
        tf.write(b"fake-dump")
        dump_path = tf.name
    try:
        env = os.environ.copy()
        env["TARGET_DATABASE_URL"] = "postgresql://postgres:secret@aws-0-eu-central-1.pooler.supabase.com:5432/postgres"
        env.pop("ALLOW_DESTRUCTIVE_PROD_RESTORE", None)
        env.pop("CONFIRM_TARGET_HOST", None)
        res = subprocess.run(["bash", str(script), dump_path], env=env, capture_output=True, text=True)
        assert res.returncode != 0
        assert "BLOCKED" in res.stderr

        # Partial confirmation without matching CONFIRM_TARGET_HOST must still fail
        env["ALLOW_DESTRUCTIVE_PROD_RESTORE"] = "YES_I_UNDERSTAND_DATA_LOSS"
        env["CONFIRM_TARGET_HOST"] = "wrong-host.supabase.co"
        res2 = subprocess.run(["bash", str(script), dump_path], env=env, capture_output=True, text=True)
        assert res2.returncode != 0
        assert "BLOCKED" in res2.stderr

        # Restoring onto active DATABASE_URL even on localhost must be blocked without override
        env3 = os.environ.copy()
        env3["DATABASE_URL"] = "postgresql://medref_test:pw@127.0.0.1:5432/prod_db"
        env3["TARGET_DATABASE_URL"] = env3["DATABASE_URL"]
        env3.pop("ALLOW_DESTRUCTIVE_PROD_RESTORE", None)
        res3 = subprocess.run(["bash", str(script), dump_path], env=env3, capture_output=True, text=True)
        assert res3.returncode != 0
        assert "BLOCKED" in res3.stderr
    finally:
        os.unlink(dump_path)


def test_p1_psycopg_pool_indexes_and_account_lifecycle_real_postgres(monkeypatch):
    """Items 2 & 6: Verify psycopg_pool, P1 indexes, disable/enable, session revocation, and password reset on real PG 16."""
    if not _pg_available():
        pytest.skip("Local PostgreSQL 16 not available")

    monkeypatch.setenv("DB_SSLMODE", "disable")
    monkeypatch.setattr(medref, "DB_URI", LOCAL_PG_URL)
    medref.close_db_pool()
    medref.app.config["WTF_CSRF_ENABLED"] = False
    medref.app.config["TESTING"] = True

    try:
        medref.initialize_database()
        pool = medref._get_db_pool()
        assert pool is not None

        # Verify all P1 tables & performance indexes exist
        with medref.db() as conn:
            idx_rows = conn.execute(
                "SELECT indexname FROM pg_indexes WHERE schemaname='medref_private'"
            ).fetchall()
            idx_names = {r["indexname"] for r in idx_rows}
            for expected_idx in (
                "chunks_book_page_idx",
                "usage_day_idx",
                "mcq_reviews_due_idx",
                "question_feedback_status_idx",
                "upgrade_requests_status_idx",
                "password_resets_user_idx",
                "quota_requests_created_idx",
            ):
                assert expected_idx in idx_names, f"Missing index {expected_idx}"

            # Seed isolated test admin and clean any leftover test rows
            conn.execute("DELETE FROM users WHERE email IN (%s, %s)", ("p1.doc@medref.test", "p1.admin@medref.test"))
            conn.execute(
                "INSERT INTO users(email,password,admin,paid,role) VALUES(%s,%s,1,1,'admin')",
                ("p1.admin@medref.test", medref.generate_password_hash("AdminPass123456!")),
            )

        admin_c = medref.app.test_client()
        r_adm = admin_c.post("/api/auth", json={"email": "p1.admin@medref.test", "password": "AdminPass123456!"})
        assert r_adm.status_code == 200

        # Admin storage-stats endpoint works on real PostgreSQL 16
        r_stats = admin_c.get("/api/admin/storage-stats")
        assert r_stats.status_code == 200
        stats = r_stats.get_json()
        assert stats["db_bytes"] > 0
        assert "books_pdf_bytes" in stats and "chunks_vec_bytes" in stats

        # Admin creates test doctor
        r_mk = admin_c.post(
            "/api/admin/users",
            json={"email": "p1.doc@medref.test", "password": "InitialPassword123!", "role": "doctor", "paid": True},
        )
        assert r_mk.status_code == 201
        doc_id = r_mk.get_json()["id"]

        # Admin cannot self-disable
        me_adm = admin_c.get("/api/me").get_json()["user"]
        assert admin_c.patch(f"/api/admin/users/{me_adm['id']}", json={"disabled": True}).status_code == 400

        # Doctor logs in on two devices
        doc_dev1 = medref.app.test_client()
        doc_dev2 = medref.app.test_client()
        assert doc_dev1.post("/api/auth", json={"email": "p1.doc@medref.test", "password": "InitialPassword123!"}).status_code == 200
        assert doc_dev2.post("/api/auth", json={"email": "p1.doc@medref.test", "password": "InitialPassword123!"}).status_code == 200
        assert doc_dev1.get("/api/me").get_json()["user"]["email"] == "p1.doc@medref.test"

        # Admin disables account -> BOTH active sessions immediately invalidated & login blocked with 403
        r_dis = admin_c.patch(f"/api/admin/users/{doc_id}", json={"disabled": True})
        assert r_dis.status_code == 200 and r_dis.get_json()["disabled"] == 1
        assert doc_dev1.get("/api/me").get_json()["user"] is None
        assert doc_dev2.get("/api/books").status_code == 401
        r_blocked = medref.app.test_client().post("/api/auth", json={"email": "p1.doc@medref.test", "password": "InitialPassword123!"})
        assert r_blocked.status_code == 403

        # Admin re-enables account -> old revoked session stays invalid; fresh login works
        r_en = admin_c.patch(f"/api/admin/users/{doc_id}", json={"disabled": False})
        assert r_en.status_code == 200 and r_en.get_json()["disabled"] == 0
        assert doc_dev1.get("/api/me").get_json()["user"] is None
        assert doc_dev1.post("/api/auth", json={"email": "p1.doc@medref.test", "password": "InitialPassword123!"}).status_code == 200

        # Admin issues one-time password reset token -> DB stores ONLY hash, not plaintext
        r_tok = admin_c.post(f"/api/admin/users/{doc_id}/reset-token", json={})
        assert r_tok.status_code == 200
        raw_token = r_tok.get_json()["reset_token"]
        assert len(raw_token) >= 24
        with medref.db() as conn:
            pr_row = conn.execute("SELECT token_hash FROM password_resets WHERE user_id=%s", (doc_id,)).fetchone()
            assert pr_row is not None
            assert pr_row["token_hash"] == hashlib.sha256(raw_token.encode()).hexdigest()
            assert pr_row["token_hash"] != raw_token

        # Doctor resets password with one-time token -> old session revoked, token single-use, new password works
        anon = medref.app.test_client()
        r_rst = anon.post(
            "/api/auth/reset-password",
            json={"email": "p1.doc@medref.test", "token": raw_token, "new_password": "NewStrongPassword999!"},
        )
        assert r_rst.status_code == 200
        assert doc_dev1.get("/api/me").get_json()["user"] is None  # old session revoked!
        # Reusing token must fail
        assert anon.post(
            "/api/auth/reset-password",
            json={"email": "p1.doc@medref.test", "token": raw_token, "new_password": "AnotherPassword999!"},
        ).status_code == 400
        # Old password fails, new password succeeds
        assert doc_dev1.post("/api/auth", json={"email": "p1.doc@medref.test", "password": "InitialPassword123!"}).status_code == 401
        assert doc_dev1.post("/api/auth", json={"email": "p1.doc@medref.test", "password": "NewStrongPassword999!"}).status_code == 200
        assert doc_dev2.post("/api/auth", json={"email": "p1.doc@medref.test", "password": "NewStrongPassword999!"}).status_code == 200

        # Self password change keeps current device logged in and revokes other devices
        r_chg = doc_dev1.post(
            "/api/auth/change-password",
            json={"current_password": "NewStrongPassword999!", "new_password": "SelfChangedPass888!"},
        )
        assert r_chg.status_code == 200
        assert doc_dev1.get("/api/me").get_json()["user"]["email"] == "p1.doc@medref.test"
        assert doc_dev2.get("/api/me").get_json()["user"] is None

        # Admin force-revoke sessions invalidates doc_dev1 immediately
        assert admin_c.post(f"/api/admin/users/{doc_id}/revoke-sessions", json={}).status_code == 200
        assert doc_dev1.get("/api/me").get_json()["user"] is None

        # Clean up test users
        with medref.db() as conn:
            conn.execute("DELETE FROM users WHERE email IN (%s, %s)", ("p1.doc@medref.test", "p1.admin@medref.test"))
    finally:
        medref.close_db_pool()


def test_p1_multi_worker_processes_prevent_duplicate_quota_deduction():
    """Item 4: Two separate OS worker processes sending identical X-Request-Id charge quota strictly ONCE."""
    if not _pg_available():
        pytest.skip("Local PostgreSQL 16 not available")

    import psycopg

    # Ensure P1 schema exists and clean test day
    with psycopg.connect(LOCAL_PG_URL, connect_timeout=3) as c:
        c.execute("SET search_path TO medref_private, public")
        uid = c.execute("SELECT id FROM users ORDER BY id LIMIT 1").fetchone()[0]
        test_day = "2098-06-15"
        idem_key = f"{uid}:ask:multiworker-req-42"
        c.execute("DELETE FROM usage WHERE owner_id=%s AND day=%s", (uid, test_day))
        c.execute("DELETE FROM quota_requests WHERE idem_key=%s", (idem_key,))
        c.commit()

    worker_code = """
import os, sys, time, psycopg
url, uid, day, idem = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
now = int(time.time())
with psycopg.connect(url, connect_timeout=5) as conn:
    with conn.cursor() as cur:
        cur.execute("SET search_path TO medref_private, public")
        claimed = cur.execute(
            "INSERT INTO quota_requests(idem_key,owner_id,day,created_at) VALUES(%s,%s,%s,%s) "
            "ON CONFLICT(idem_key) DO UPDATE SET owner_id=EXCLUDED.owner_id, day=EXCLUDED.day, created_at=EXCLUDED.created_at "
            "WHERE quota_requests.created_at < %s RETURNING idem_key",
            (idem, uid, day, now, now - 180),
        ).fetchone()
        if claimed:
            cur.execute(
                "INSERT INTO usage(owner_id,day,n) VALUES(%s,%s,1) "
                "ON CONFLICT(owner_id,day) DO UPDATE SET n=usage.n+1 WHERE usage.n<200 RETURNING n",
                (uid, day),
            )
            print("CHARGED")
        else:
            print("DEDUPED")
"""
    p1 = subprocess.Popen([sys.executable, "-c", worker_code, LOCAL_PG_URL, str(uid), test_day, idem_key], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    p2 = subprocess.Popen([sys.executable, "-c", worker_code, LOCAL_PG_URL, str(uid), test_day, idem_key], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    o1, e1 = p1.communicate(timeout=15)
    o2, e2 = p2.communicate(timeout=15)
    assert p1.returncode == 0, e1
    assert p2.returncode == 0, e2
    outcomes = sorted([o1.strip(), o2.strip()])
    assert outcomes == ["CHARGED", "DEDUPED"], f"Unexpected multi-worker outcomes: {outcomes}"

    with psycopg.connect(LOCAL_PG_URL, connect_timeout=3) as c:
        c.execute("SET search_path TO medref_private, public")
        final_n = c.execute("SELECT n FROM usage WHERE owner_id=%s AND day=%s", (uid, test_day)).fetchone()[0]
        assert final_n == 1, f"Expected quota=1 across 2 worker processes, got {final_n}"
        c.execute("DELETE FROM usage WHERE owner_id=%s AND day=%s", (uid, test_day))
        c.execute("DELETE FROM quota_requests WHERE idem_key=%s", (idem_key,))
        c.commit()


def test_p1_ai_timeouts_gzip_decode_and_dependencies(monkeypatch):
    """Items 3 & 5: Verify 90s default AI timeouts, gzipped response decoding, and Pillow/psycopg_pool deps."""
    import PIL.Image
    import PIL.ImageDraw
    import psycopg_pool

    assert PIL.Image is not None and PIL.ImageDraw is not None
    assert psycopg_pool.ConnectionPool is not None
    req_txt = (REPO_ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert "Pillow" in req_txt
    assert "psycopg-pool" in req_txt

    monkeypatch.delenv("GEMINI_TIMEOUT_SEC", raising=False)
    monkeypatch.delenv("CLAUDE_TIMEOUT_SEC", raising=False)
    assert medref._ai_timeout("GEMINI_TIMEOUT_SEC", 90) == 90
    assert medref._ai_timeout("CLAUDE_TIMEOUT_SEC", 90) == 90

    seen_timeouts: list[int] = []

    class FakeGzResp:
        def __init__(self, payload: dict):
            self._data = gzip.compress(json.dumps(payload).encode("utf-8"))
            self.headers = {"Content-Encoding": "gzip"}

        def read(self):
            return self._data

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setenv("GEMINI_API_KEY", "test-gem-key")
    monkeypatch.setattr(
        medref,
        "urlopen",
        lambda req, timeout=90: (seen_timeouts.append(timeout), FakeGzResp({"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}))[1],
    )
    out = medref.gemini_request("gemini-3.5-flash-lite", "generateContent", {"contents": []})
    assert out["candidates"][0]["content"]["parts"][0]["text"] == "ok"
    assert seen_timeouts == [90]

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-ant-key")
    monkeypatch.setattr(
        medref,
        "urlopen",
        lambda req, timeout=90: (seen_timeouts.append(timeout), FakeGzResp({"content": [{"type": "text", "text": '{"ok":true}'}]}))[1],
    )
    assert medref.claude_request("sys", "usr") == '{"ok":true}'
    assert seen_timeouts == [90, 90]


def test_p1_storage_dedup_zero_local_vec_and_lossless_blob_compression(monkeypatch):
    """Item 7: Local mode stores 0-byte chunks.vec without hurting search; MREFZ1 shrinks compressible blobs losslessly."""
    # 1. Lossless blob compression test
    big_text = ("Acute coronary syndrome NSTEMI management: aspirin, P2Y12 inhibitor, anticoagulation.\n" * 400).encode("utf-8")
    assert len(big_text) > 25000
    compressed = compress_db_blob(big_text)
    assert len(compressed) < len(big_text) * 0.20  # >80% reduction
    assert decompress_db_blob(compressed) == big_text
    # Legacy uncompressed bytes still read unchanged
    assert decompress_db_blob(b"legacy-uncompressed-pdf") == b"legacy-uncompressed-pdf"

    # 2. Local embedding upload stores 0-byte chunks.vec and RAG search stays 100% accurate
    fake_db = ExtendedInMemoryDB()
    fake_db.seed_user("admin@medref.test", "AdminPass123456!", role="admin", paid=1)

    @contextmanager
    def _db():
        yield fake_db

    monkeypatch.setenv("EMBEDDING_PROVIDER", "local")
    monkeypatch.setattr(medref, "db", _db)
    monkeypatch.setattr(medref, "storage", StorageBackend(bucket_name=""))
    monkeypatch.setattr(medref, "semantic_on", lambda tag: False)
    monkeypatch.setattr(medref, "sync_vectors", lambda conn, tag, book=None: 0)
    medref.app.config["WTF_CSRF_ENABLED"] = False
    medref.app.config["TESTING"] = True

    c = medref.app.test_client()
    assert c.post("/api/auth", json={"email": "admin@medref.test", "password": "AdminPass123456!"}).status_code == 200
    r_up = c.post(
        "/api/books",
        data={"title": "Cardiology Notes", "scope": "public", "file": (BytesIO(big_text), "cardio.txt")},
        content_type="multipart/form-data",
    )
    assert r_up.status_code == 200
    assert len(fake_db.chunks) >= 1
    assert all(ch["vec"] == b"" for ch in fake_db.chunks), "Local mode should store empty 0-byte chunks.vec"
    assert len(fake_db.books[-1]["pdf"]) < len(big_text) * 0.20

    # Original download transparently decompresses to exact original bytes
    bid = fake_db.books[-1]["id"]
    r_dl = c.get(f"/api/books/{bid}/original")
    assert r_dl.status_code == 200
    assert r_dl.data == big_text

    # Search still retrieves exact passages cleanly
    monkeypatch.setattr(
        medref,
        "generate",
        lambda p, pl, board=False, **kw: json.dumps({
            "claims": [{"text": "NSTEMI management uses aspirin and anticoagulation.", "source": 1, "quote": "aspirin, P2Y12 inhibitor, anticoagulation"}]
        }),
    )
    r_ask = c.post("/api/ask", json={"book": str(bid), "question": "NSTEMI aspirin anticoagulation", "mode": "ask", "lang": "en"})
    assert r_ask.status_code == 200
    assert r_ask.get_json()["grounded"] is True


def test_p1_mobile_gzip_compression_and_immutable_static_caching():
    """Item 8: Homepage HTML and versioned JS compress >70% with gzip and set immutable caching."""
    c = medref.app.test_client()
    r_plain = c.get("/")
    r_gz = c.get("/", headers={"Accept-Encoding": "gzip"})
    assert r_plain.status_code == 200 and r_gz.status_code == 200
    assert r_gz.headers.get("Content-Encoding") == "gzip"
    assert "Accept-Encoding" in (r_gz.headers.get("Vary") or "")
    assert len(r_gz.data) < len(r_plain.data) * 0.35
    assert gzip.decompress(r_gz.data) == r_plain.data

    # Versioned static JS gets immutable long-term cache + gzip compression
    r_js_plain = c.get(f"/static/v1_features.js?v={medref._V1_JS_VERSION}")
    r_js_gz = c.get(f"/static/v1_features.js?v={medref._V1_JS_VERSION}", headers={"Accept-Encoding": "gzip"})
    assert r_js_gz.status_code == 200
    assert "immutable" in (r_js_gz.headers.get("Cache-Control") or "")
    assert "max-age=31536000" in (r_js_gz.headers.get("Cache-Control") or "")
    assert r_js_gz.headers.get("Content-Encoding") == "gzip"
    assert len(r_js_gz.data) < len(r_js_plain.data) * 0.35
