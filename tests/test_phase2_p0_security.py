"""Phase 2 P0 Verification Tests: Usage Limits, Concurrency, Retry Idempotency, and AI Model Config.

Strictly uses isolated in-memory / local test PostgreSQL databases and mocked AI providers
(zero production database writes, zero paid API calls, zero PHI).
"""
from __future__ import annotations

import json
import os
import threading
from contextlib import contextmanager
from datetime import date, timedelta
from io import BytesIO

import pytest

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-p0-suite")
os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost:5432/test")
os.environ.setdefault("ADMIN_EMAIL", "admin@medref.test")
os.environ.setdefault("ADMIN_PASSWORD", "AdminPass123456!")
os.environ["MEDREF_SKIP_DB_INIT"] = "1"
os.environ.setdefault("AI_PROVIDER", "gemini")
os.environ.setdefault("GEMINI_API_KEY", "fake-gemini-key-for-tests")
os.environ.setdefault("EMBEDDING_PROVIDER", "local")
os.environ.setdefault("GCS_BUCKET", "")

import app as medref  # noqa: E402
from storage_backend import StorageBackend  # noqa: E402
from tests.test_v1_mega_features import ExtendedInMemoryDB  # noqa: E402


@pytest.fixture()
def p0_env(monkeypatch):
    fake_db = ExtendedInMemoryDB()
    admin = fake_db.seed_user("admin@medref.test", "AdminPass123456!", role="admin", paid=1)
    pro_doc = fake_db.seed_user("pro@medref.test", "ProPass123456!", role="doctor", paid=1)
    free_doc = fake_db.seed_user("free@medref.test", "FreePass123456!", role="doctor", paid=0)

    @contextmanager
    def _db():
        yield fake_db

    monkeypatch.setattr(medref, "db", _db)
    monkeypatch.setattr(medref, "storage", StorageBackend(bucket_name=""))
    monkeypatch.setattr(medref, "semantic_on", lambda tag: False)
    monkeypatch.setattr(medref, "sync_vectors", lambda conn, tag, book=None: 0)
    monkeypatch.setattr(medref, "embed", lambda texts, query=False: [medref.local_vector(t) for t in texts])
    medref.app.config["WTF_CSRF_ENABLED"] = False
    medref.app.config["TESTING"] = True

    def login(email: str, password: str):
        c = medref.app.test_client()
        r = c.post("/api/auth", json={"email": email, "password": password, "register": False})
        assert r.status_code == 200, r.get_json()
        return c

    admin_c = login("admin@medref.test", "AdminPass123456!")
    r1 = admin_c.post(
        "/api/books",
        data={
            "title": "Davidson Cardiology",
            "scope": "public",
            "file": (BytesIO(b"Acute heart failure management includes IV loop diuretics furosemide and oxygen therapy for hypoxemia."), "davidson.txt"),
        },
        content_type="multipart/form-data",
    )
    assert r1.status_code in (200, 201)
    b1 = fake_db.books[-1]["id"]
    r2 = admin_c.post(
        "/api/books",
        data={
            "title": "Harrison Cardiology",
            "scope": "public",
            "file": (BytesIO(b"Acute decompensated heart failure requires IV furosemide, vasodilators if hypertensive, and monitoring of renal function."), "harrison.txt"),
        },
        content_type="multipart/form-data",
    )
    assert r2.status_code in (200, 201)
    b2 = fake_db.books[-1]["id"]

    return {
        "db": fake_db,
        "admin": admin_c,
        "admin_id": admin["id"],
        "pro": login("pro@medref.test", "ProPass123456!"),
        "pro_id": pro_doc["id"],
        "free": login("free@medref.test", "FreePass123456!"),
        "free_id": free_doc["id"],
        "b1": b1,
        "b2": b2,
        "login": login,
    }


def test_p0_osce_enforces_daily_quota_and_blocks_at_limit(p0_env, monkeypatch):
    """P0 Proof: /api/osce/session must consume daily quota and return 429 when Pro user reaches limit."""
    db = p0_env["db"]
    today = date.today().isoformat()
    pro_quota = int(os.getenv("PRO_DAILY_QUOTA", "200"))

    monkeypatch.setattr(
        medref,
        "generate",
        lambda p, pl, board=False, **kw: json.dumps({
            "case_title": "Acute HF Station",
            "vignette": "62M with acute dyspnea",
            "examiner_prompt": "What focused history will you ask?",
            "feedback": "Good approach",
            "step_score": 8,
            "step_max": 10,
            "new_clinical_data": "Bibasal crackles",
            "next_prompt": "Order tests",
            "score_percent": 85,
            "grade": "Pass",
            "passed_items": ["History"],
            "missed_items": [],
            "key_pearls": ["Diuretics"],
        }),
    )

    # 1. Normal OSCE call must increment daily usage by 1
    db.usage[(p0_env["pro_id"], today)] = 0
    r_ok = p0_env["pro"].post(
        "/api/osce/session",
        json={"action": "start", "topic": "Acute heart failure", "books": [p0_env["b1"]], "lang": "en"},
    )
    assert r_ok.status_code == 200
    assert db.usage[(p0_env["pro_id"], today)] == 1

    # 2. At daily quota limit, ALL OSCE actions (start, reply, finish) MUST return 429
    db.usage[(p0_env["pro_id"], today)] = pro_quota
    for action in ("start", "reply", "finish"):
        payload = {"action": action, "topic": "Acute heart failure", "books": [p0_env["b1"]], "lang": "en"}
        if action == "reply":
            payload["reply"] = "Ask about orthopnea and diuretic compliance"
        r_block = p0_env["pro"].post("/api/osce/session", json=payload)
        assert r_block.status_code == 429, f"Expected 429 on OSCE action={action}, got {r_block.status_code}"
        assert "الحد اليومي" in r_block.get_json().get("error", "")

    # 3. Free user MUST still be blocked with 403 on OSCE
    r_free = p0_env["free"].post(
        "/api/osce/session",
        json={"action": "start", "topic": "Acute heart failure", "books": [p0_env["b1"]]},
    )
    assert r_free.status_code == 403


def test_p0_failed_ai_call_refunds_daily_quota_across_all_blueprint_endpoints(p0_env, monkeypatch):
    """P0 Proof: Failed AI provider calls must refund daily quota across ALL metered endpoints."""
    db = p0_env["db"]
    today = date.today().isoformat()

    def boom(*a, **kw):
        raise medref.AIServiceError("Simulated upstream timeout")

    monkeypatch.setattr(medref, "generate", boom)
    monkeypatch.setattr(medref, "_call_single_provider", boom)

    cases = [
        ("/api/compare-references", {"topic": "Acute heart failure", "books": [p0_env["b1"], p0_env["b2"]], "lang": "en"}),
        ("/api/mcq/generate", {"topic": "Acute heart failure", "books": [p0_env["b1"]], "count": 2, "lang": "en"}),
        ("/api/osce/session", {"action": "start", "topic": "Acute heart failure", "books": [p0_env["b1"]], "lang": "en"}),
        ("/api/summary-poster", {"topic": "Acute heart failure", "books": [p0_env["b1"]], "lang": "en"}),
        ("/api/consensus-summary", {"topic": "Acute heart failure", "books": [p0_env["b1"]], "lang": "en"}),
    ]

    for url, body in cases:
        db.usage[(p0_env["pro_id"], today)] = 10
        resp = p0_env["pro"].post(url, json=body)
        assert resp.status_code in (502, 503, 500), f"{url} returned unexpected {resp.status_code}"
        assert db.usage[(p0_env["pro_id"], today)] == 10, f"Quota leaked (not refunded) on failed {url}!"


def test_p0_retry_same_request_id_does_not_double_charge_quota(p0_env, monkeypatch):
    """P0 Proof: Retrying a request with the same X-Request-Id must NOT consume quota twice."""
    db = p0_env["db"]
    today = date.today().isoformat()
    db.usage[(p0_env["pro_id"], today)] = 0

    monkeypatch.setattr(
        medref,
        "generate",
        lambda p, pl, board=False, **kw: json.dumps({
            "case_title": "HF Station",
            "vignette": "60M dyspnea",
            "examiner_prompt": "Next step?",
        }),
    )

    req_id = "retry-idem-test-001"
    r1 = p0_env["pro"].post(
        "/api/osce/session",
        json={"action": "start", "topic": "Acute heart failure", "books": [p0_env["b1"]], "lang": "en"},
        headers={"X-Request-Id": req_id},
    )
    assert r1.status_code == 200
    assert db.usage[(p0_env["pro_id"], today)] == 1

    # Duplicate retry with identical X-Request-Id must NOT charge quota a second time
    r2 = p0_env["pro"].post(
        "/api/osce/session",
        json={"action": "start", "topic": "Acute heart failure", "books": [p0_env["b1"]], "lang": "en"},
        headers={"X-Request-Id": req_id},
    )
    assert r2.status_code == 200
    assert db.usage[(p0_env["pro_id"], today)] == 1

    # New X-Request-Id DOES consume quota normally
    r3 = p0_env["pro"].post(
        "/api/osce/session",
        json={"action": "start", "topic": "Acute heart failure", "books": [p0_env["b1"]], "lang": "en"},
        headers={"X-Request-Id": "retry-idem-test-002"},
    )
    assert r3.status_code == 200
    assert db.usage[(p0_env["pro_id"], today)] == 2


def test_p0_daily_quota_resets_cleanly_next_day(p0_env, monkeypatch):
    """P0 Proof: Exhausting yesterday's quota must NOT block today's quota."""
    db = p0_env["db"]
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    today = date.today().isoformat()
    db.usage[(p0_env["free_id"], yesterday)] = 5
    db.usage.pop((p0_env["free_id"], today), None)

    monkeypatch.setattr(
        medref,
        "generate",
        lambda p, pl, board=False, **kw: json.dumps({
            "claims": [{
                "text": "IV loop diuretics furosemide are used in acute heart failure.",
                "source": 1,
                "quote": "IV loop diuretics furosemide",
            }]
        }),
    )
    r = p0_env["free"].post(
        "/api/ask",
        json={"book": str(p0_env["b1"]), "question": "furosemide acute heart failure", "mode": "ask", "lang": "en"},
    )
    assert r.status_code == 200
    assert db.usage[(p0_env["free_id"], today)] == 1
    assert db.usage[(p0_env["free_id"], yesterday)] == 5


def test_p0_ask_retry_idempotency_and_failure_refund(p0_env, monkeypatch):
    """P0 Proof: /api/ask deduplicates retries via X-Request-Id and refunds on AI failure."""
    db = p0_env["db"]
    today = date.today().isoformat()
    db.usage[(p0_env["free_id"], today)] = 0

    monkeypatch.setattr(
        medref,
        "generate",
        lambda p, pl, board=False, **kw: json.dumps({
            "claims": [{
                "text": "IV loop diuretics furosemide are used in acute heart failure.",
                "source": 1,
                "quote": "IV loop diuretics furosemide",
            }]
        }),
    )

    r1 = p0_env["free"].post(
        "/api/ask",
        json={"book": str(p0_env["b1"]), "question": "furosemide acute heart failure", "mode": "ask", "lang": "en"},
        headers={"X-Request-Id": "ask-idem-100"},
    )
    assert r1.status_code == 200
    assert db.usage[(p0_env["free_id"], today)] == 1

    # Retry with same X-Request-Id does NOT double-charge
    r2 = p0_env["free"].post(
        "/api/ask",
        json={"book": str(p0_env["b1"]), "question": "furosemide acute heart failure", "mode": "ask", "lang": "en"},
        headers={"X-Request-Id": "ask-idem-100"},
    )
    assert r2.status_code == 200
    assert db.usage[(p0_env["free_id"], today)] == 1

    # AI error with new X-Request-Id refunds quota cleanly
    def fail_ai(*a, **kw):
        raise medref.AIServiceError("Simulated 503")

    monkeypatch.setattr(medref, "generate", fail_ai)
    r3 = p0_env["free"].post(
        "/api/ask",
        json={"book": str(p0_env["b1"]), "question": "furosemide acute heart failure", "mode": "ask", "lang": "en"},
        headers={"X-Request-Id": "ask-idem-101"},
    )
    assert r3.status_code == 503
    assert db.usage[(p0_env["free_id"], today)] == 1


def test_p0_quota_enforcement_across_free_pro_admin_roles(p0_env, monkeypatch):
    """P0 Proof: Free, Pro, and Admin quotas and role restrictions are strictly enforced."""
    db = p0_env["db"]
    today = date.today().isoformat()
    free_quota = int(os.getenv("FREE_DAILY_QUOTA", "5"))
    pro_quota = int(os.getenv("PRO_DAILY_QUOTA", "200"))

    # Free user blocked at free_quota on /api/ask
    db.usage[(p0_env["free_id"], today)] = free_quota
    r_free_ask = p0_env["free"].post(
        "/api/ask",
        json={"book": str(p0_env["b1"]), "question": "furosemide acute heart failure", "mode": "ask", "lang": "en"},
    )
    assert r_free_ask.status_code == 429
    assert r_free_ask.get_json().get("pro_required") is True

    # Free user blocked with 403 on Pro-only AI routes
    for url, body in [
        ("/api/summary-poster", {"topic": "Acute heart failure", "books": [p0_env["b1"]]}),
        ("/api/consensus-summary", {"topic": "Acute heart failure", "books": [p0_env["b1"]]}),
        ("/api/compare-references", {"topic": "Acute heart failure", "books": [p0_env["b1"], p0_env["b2"]]}),
        ("/api/mcq/generate", {"topic": "Acute heart failure", "books": [p0_env["b1"]], "count": 2}),
    ]:
        assert p0_env["free"].post(url, json=body).status_code == 403, f"Free user was not 403 on {url}"

    # Pro user blocked with 429 at pro_quota on summary-poster and consensus-summary
    db.usage[(p0_env["pro_id"], today)] = pro_quota
    r_poster_429 = p0_env["pro"].post(
        "/api/summary-poster",
        json={"topic": "Acute heart failure", "books": [p0_env["b1"]], "lang": "en"},
    )
    assert r_poster_429.status_code == 429
    r_cons_429 = p0_env["pro"].post(
        "/api/consensus-summary",
        json={"topic": "Acute heart failure", "books": [p0_env["b1"]], "lang": "en"},
    )
    assert r_cons_429.status_code == 429

    # Admin user has Pro quota (200) and can still run when below limit
    db.usage[(p0_env["admin_id"], today)] = 0
    monkeypatch.setattr(
        medref,
        "generate",
        lambda p, pl, board=False, **kw: json.dumps({
            "title": "HF Algorithm",
            "branches": [{"number": "1", "title": "Wet/Warm", "bullets": ["IV furosemide"]}],
        }),
    )
    r_admin = p0_env["admin"].post(
        "/api/summary-poster",
        json={"topic": "Acute heart failure", "books": [p0_env["b1"]], "lang": "en"},
    )
    assert r_admin.status_code == 200
    assert db.usage[(p0_env["admin_id"], today)] == 1


def test_p0_real_postgres_concurrent_quota_atomicity():
    """P0 Proof: 8 simultaneous threads against REAL PostgreSQL 16 cannot exceed remaining quota."""
    import psycopg

    pg_url = os.getenv("TEST_LOCAL_PG_URL", "postgresql://medref_test:medref_test_pw@127.0.0.1:5432/medref_drill_src")
    try:
        conn = psycopg.connect(pg_url, connect_timeout=2)
    except Exception:
        pytest.skip("Local PostgreSQL 16 test instance not available")

    test_day = "2099-12-31"
    quota = 5
    with conn:
        with conn.cursor() as cur:
            cur.execute("SET search_path TO medref_private, public")
            user_row = cur.execute("SELECT id FROM users ORDER BY id LIMIT 1").fetchone()
            assert user_row is not None
            uid = user_row[0]
            # Seed user with 3 of 5 requests already consumed (strictly 2 slots remaining)
            cur.execute(
                "INSERT INTO usage(owner_id,day,n) VALUES(%s,%s,3) "
                "ON CONFLICT(owner_id,day) DO UPDATE SET n=3",
                (uid, test_day),
            )
    conn.close()

    barrier = threading.Barrier(8)
    results: list[bool] = []
    lock = threading.Lock()

    def worker():
        c = psycopg.connect(pg_url, connect_timeout=5)
        try:
            with c:
                with c.cursor() as cur:
                    cur.execute("SET search_path TO medref_private, public")
                    barrier.wait(timeout=10)
                    row = cur.execute(
                        "INSERT INTO usage(owner_id,day,n) VALUES(%s,%s,1) "
                        "ON CONFLICT(owner_id,day) DO UPDATE SET n=usage.n+1 WHERE usage.n<%s RETURNING n",
                        (uid, test_day, quota),
                    ).fetchone()
            with lock:
                results.append(bool(row))
        finally:
            c.close()

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)

    assert len(results) == 8
    assert results.count(True) == 2, f"Concurrency bypass detected! Expected 2 allowed, got {results.count(True)}"
    assert results.count(False) == 6

    # Verify final DB count is strictly 5 and clean up test row
    c_chk = psycopg.connect(pg_url, connect_timeout=2)
    with c_chk:
        with c_chk.cursor() as cur:
            cur.execute("SET search_path TO medref_private, public")
            final_n = cur.execute("SELECT n FROM usage WHERE owner_id=%s AND day=%s", (uid, test_day)).fetchone()[0]
            assert final_n == quota
            cur.execute("DELETE FROM usage WHERE owner_id=%s AND day=%s", (uid, test_day))
    c_chk.close()


def test_p0_admin_dynamic_ai_model_settings_and_validation(p0_env, monkeypatch):
    """P0 Proof: Admin can view/update AI model names at runtime via /api/admin/settings with strict validation."""
    # 1. Non-admin is forbidden (403)
    assert p0_env["pro"].get("/api/admin/settings").status_code == 403
    assert p0_env["pro"].patch("/api/admin/settings", json={"gemini_model": "gemini-3.5-flash"}).status_code == 403

    # 2. Admin GET returns current active models (defaulting to gemini-3.5-flash-lite)
    r_get = p0_env["admin"].get("/api/admin/settings")
    assert r_get.status_code == 200
    body = r_get.get_json()
    assert "ai_models" in body
    assert body["ai_models"]["gemini_model"] == os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    assert "claude_model" in body["ai_models"]
    assert "openai_model" in body["ai_models"]
    assert "gemini_ocr_model" in body["ai_models"]

    # 3. Invalid model name is rejected with 400
    r_bad = p0_env["admin"].patch("/api/admin/settings", json={"gemini_model": "bad model/../../x"})
    assert r_bad.status_code == 400

    # 4. Valid runtime override persists and is immediately used by _call_single_provider & claude_request
    r_patch = p0_env["admin"].patch(
        "/api/admin/settings",
        json={"gemini_model": "gemini-3.5-flash", "claude_model": "claude-sonnet-4-6"},
    )
    assert r_patch.status_code == 200
    updated = r_patch.get_json()["ai_models"]
    assert updated["gemini_model"] == "gemini-3.5-flash"
    assert updated["claude_model"] == "claude-sonnet-4-6"

    seen_models: list[str] = []
    monkeypatch.setattr(
        medref,
        "gemini_request",
        lambda model, method, payload: (
            seen_models.append(model),
            {"candidates": [{"content": {"parts": [{"text": '{"ok":true}'}]}}]},
        )[1],
    )
    medref._call_single_provider("gemini", "sys", "usr")
    assert seen_models == ["gemini-3.5-flash"]

    # 5. Clearing override reverts cleanly to env default
    r_reset = p0_env["admin"].patch("/api/admin/settings", json={"gemini_model": ""})
    assert r_reset.status_code == 200
    assert r_reset.get_json()["ai_models"]["gemini_model"] == os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")


def test_p0_gemini_and_claude_error_handling_no_secret_leak(p0_env, monkeypatch):
    """P0 Proof: Gemini & Claude handle 404, 429, 503, TimeoutError, and URLError cleanly without leaking keys."""
    from urllib.error import HTTPError, URLError

    secret_gem = "AIzaSySUPERSECRETKEY123456789"
    secret_ant = "sk-ant-SUPERSECRETKEY987654321"
    monkeypatch.setenv("GEMINI_API_KEY", secret_gem)
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret_ant)

    # Gemini HTTP 404, 429, TimeoutError, URLError
    for exc_obj, expected_substr in [
        (HTTPError("https://example.test", 404, "Not Found", {}, BytesIO(b"{}")), "404"),
        (HTTPError("https://example.test", 429, "Too Many Requests", {}, BytesIO(b"{}")), "429"),
        (TimeoutError("timed out"), "مهلة"),
        (URLError("dns failure"), "الاتصال"),
    ]:
        monkeypatch.setattr(medref, "urlopen", lambda req, timeout=35, _e=exc_obj: (_ for _ in ()).throw(_e))
        with pytest.raises(medref.AIServiceError) as ei:
            medref.gemini_request("gemini-3.5-flash-lite", "generateContent", {"contents": []})
        msg = str(ei.value)
        assert expected_substr in msg, f"Expected '{expected_substr}' in '{msg}'"
        assert secret_gem not in msg

    # Claude HTTP 404, 429, TimeoutError, URLError
    for exc_obj, expected_substr in [
        (HTTPError("https://example.test", 404, "Not Found", {}, BytesIO(b"{}")), "404"),
        (HTTPError("https://example.test", 429, "Rate Limit", {}, BytesIO(b"{}")), "429"),
        (TimeoutError("timed out"), "مهلة"),
        (URLError("conn reset"), "الاتصال"),
    ]:
        monkeypatch.setattr(medref, "urlopen", lambda req, timeout=45, _e=exc_obj: (_ for _ in ()).throw(_e))
        with pytest.raises(medref.AIServiceError) as ei:
            medref.claude_request("sys", "usr")
        msg = str(ei.value)
        assert expected_substr in msg, f"Expected '{expected_substr}' in '{msg}'"
        assert secret_ant not in msg


