"""Phase 6 Tests — Unified MedReference AI Engine ($0 Free-Tier), Arab Board/MRCP RAG Accuracy,
Citation/Page Anti-Hallucination Verifier, Admin-Only Usage Monitor, and FTS5 Restart/Multi-Worker Safety.
"""
from __future__ import annotations

import json
import multiprocessing
import os
import sqlite3
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row
from werkzeug.security import generate_password_hash

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-phase6-32-chars-min")
os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost:5432/test")
os.environ.setdefault("MEDREF_SKIP_DB_INIT", "1")

import app as medref
from clinical_fts_engine import ClinicalEncyclopediaEngine, ExternalReferenceFTSIndex
from medref_ai_engine import (
    ENGINE_PUBLIC_NAME,
    FreeTierExhaustedError,
    classify_query_complexity,
    expand_medical_query_terms,
    verify_claim_citations_and_pages,
)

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


def _login(client, email: str, password: str) -> str:
    r = client.post("/api/auth", json={"email": email, "password": password})
    assert r.status_code == 200, r.get_data(as_text=True)
    return (client.get("/api/me").get_json() or {}).get("csrf", "")


def _fts_worker_task(args):
    """Run in a separate OS process to prove multi-worker SQLite FTS5 WAL + flock safety."""
    db_path, worker_idx = args
    idx = ExternalReferenceFTSIndex(index_path=db_path)
    book_id = 9000 + worker_idx
    idx.index_book_chunks(
        book_id=book_id,
        scope="public",
        owner_id=None,
        title=f"WorkerRef-{worker_idx}",
        filename=f"worker_{worker_idx}.pdf",
        passages=[
            (10 + worker_idx, f"Page {10 + worker_idx}", f"Worker {worker_idx}: First-line therapy for DKA is IV isotonic saline and regular insulin infusion."),
            (20 + worker_idx, f"Page {20 + worker_idx}", f"Worker {worker_idx}: Target potassium 4.0-5.0 mEq/L before insulin if K < 3.3 mEq/L."),
        ],
    )
    hits = idx.search("DKA insulin", book_ids=[book_id], limit=5)
    return len(hits)


def test_p6_no_provider_names_exposed_to_regular_users():
    """Requirement #3: Regular users see only MedReference AI, never Gemini/OpenAI/ChatGPT/Claude."""
    client = medref.app.test_client()
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    # Strip #adminPage block (provider config is strictly Admin-only)
    before_admin, rest = html.split('<div id="adminPage" class="hidden">', 1)
    _, after_admin = rest.split('<div id="clinicalPage" class="hidden">', 1)
    user_visible_html = before_admin + after_admin
    for forbidden in ("Gemini", "ChatGPT", "OpenAI", "Claude"):
        assert forbidden not in user_visible_html, f"Found user-visible provider name: {forbidden}"

    # Verify v1_features.js consensus UI shows unified MedReference AI badge only
    v1_js = client.get("/static/v1_features.js").get_data(as_text=True)
    assert "MedReference AI Unified Engine" in v1_js
    assert '["openai", "ChatGPT (OpenAI)"]' not in v1_js
    assert '["claude", "Claude (Anthropic)"]' not in v1_js


def test_p6_medical_accuracy_benchmark_board_level_citations_and_anti_hallucination(tmp_path, monkeypatch):
    """Requirements #4, #5, #6, #8: Gold-standard Arab Board / MRCP Q&A benchmark + anti-hallucination verifier."""
    # 1. Medical abbreviation expansion improves RAG recall
    dka_exp = expand_medical_query_terms("What is the management of DKA and HTN?")
    assert "diabetic" in dka_exp or "ketoacidosis" in dka_exp
    assert classify_query_complexity("Compare Harrison vs UpToDate first-line HTN therapy in CKD") == "complex"
    assert classify_query_complexity("Normal serum potassium") == "simple"

    # 2. Gold-standard clinical benchmark passages (Harrison + UpToDate + Davidson)
    hits_htn = [
        {
            "id": 1,
            "book_id": 101,
            "title": "Harrison Internal Medicine",
            "filename": "Harrison.pdf",
            "scope": "public",
            "page": 248,
            "section_label": "Page 248 · Hypertension",
            "body": "In patients with chronic kidney disease and albuminuria, an ACE inhibitor or ARB is first-line therapy (Class I, Level A). ACC/AHA guidelines recommend a blood pressure target of <130/80 mmHg.",
        },
        {
            "id": 2,
            "book_id": 0,
            "title": "UpToDate: Goal blood pressure in adults with hypertension",
            "filename": "UpToDate",
            "scope": "encyclopedia",
            "page": 12,
            "section_label": "UpToDate · Goal BP (Page 12)",
            "body": "While ACC/AHA targets <130/80 mmHg, ESC/ESH guidelines advise a systolic target of 130-139 mmHg in older adults aged >=65 years if tolerated (Grade 1A).",
        },
    ]

    # Direct verifier unit checks: valid claim passes; fabricated page or unretrieved source fails
    ok, reason = verify_claim_citations_and_pages(
        "ACE inhibitor or ARB is first-line in CKD with albuminuria (page 248).",
        hits_htn[0],
        hits_htn,
    )
    assert ok is True and reason == "verified"

    bad_page_ok, bad_page_reason = verify_claim_citations_and_pages(
        "Start nifedipine first-line as stated on page 999.",
        hits_htn[0],
        hits_htn,
    )
    assert bad_page_ok is False and bad_page_reason == "fabricated_page:999"

    bad_src_ok, bad_src_reason = verify_claim_citations_and_pages(
        "According to NEJM 2025, beta-blockers are mandatory first-line.",
        hits_htn[0],
        hits_htn,
    )
    assert bad_src_ok is False and bad_src_reason == "fabricated_source:nejm"

    # 3. Full answer_from_reference benchmark: Board-level grounded answer with evidence_levels & discrepancy_note
    def _mock_grounded_board_answer(prompt, payload, board=False, **kwargs):
        assert "Arab Board and MRCP" in prompt
        return json.dumps({
            "claims": [
                {
                    "text": "In CKD with albuminuria, an ACE inhibitor or ARB is first-line therapy with an ACC/AHA BP target <130/80 mmHg.",
                    "source": 1,
                    "quote": "an ACE inhibitor or ARB is first-line therapy (Class I, Level A). ACC/AHA guidelines recommend a blood pressure target of <130/80 mmHg.",
                    "evidence_level": "Class I, Level A",
                    "discrepancy_note": "",
                },
                {
                    "text": "For older adults aged >=65 years, ESC/ESH guidelines advise a systolic target of 130-139 mmHg rather than <130 mmHg.",
                    "source": 2,
                    "quote": "ESC/ESH guidelines advise a systolic target of 130-139 mmHg in older adults aged >=65 years if tolerated (Grade 1A).",
                    "evidence_level": "Grade 1A",
                    "discrepancy_note": "ACC/AHA targets <130/80 mmHg whereas ESC/ESH advises 130-139 mmHg systolic in adults >=65 years.",
                },
            ]
        })

    from contextlib import contextmanager

    class _NoopDB:
        def execute(self, *args, **kwargs):
            class _R:
                def fetchone(self): return {"id": 1}
                def fetchall(self): return []
            return _R()

    @contextmanager
    def _noop_db():
        yield _NoopDB()

    monkeypatch.setattr(medref, "db", _noop_db)
    monkeypatch.setattr(medref, "generate", _mock_grounded_board_answer)
    book_meta = {"id": 0, "title": "Harrison + UpToDate", "filename": "Harrison + UpToDate", "pages": 260, "scope": "public"}
    with medref.app.app_context():
        res_obj = medref.answer_from_reference(
            {"id": 1, "admin": 0},
            hits_htn,
            book_meta,
            "What is the first-line antihypertensive and BP target in CKD and elderly?",
            "English",
            "No evidence",
            "ask",
            20,
            False,
            False,
        )
    data = res_obj.get_json()
    assert data["grounded"] is True
    assert data["engine"] == ENGINE_PUBLIC_NAME
    assert data["dual_review_executed"] is False
    assert "Class I, Level A" in data["evidence_levels"]
    assert "Grade 1A" in data["evidence_levels"]
    assert any("ESC/ESH" in d for d in data["reference_discrepancies"])
    assert data["sources"][0]["page"] == 248
    assert data["sources"][1]["page"] == 12

    # 4. Anti-hallucination rejection: if LLM injects fabricated page 999 inside claim text, answer MUST be rejected
    def _mock_hallucinated_page(prompt, payload, board=False, **kwargs):
        return json.dumps({
            "claims": [
                {
                    "text": "As detailed on page 999, ACE inhibitors are first-line in CKD.",
                    "source": 1,
                    "quote": "an ACE inhibitor or ARB is first-line therapy (Class I, Level A).",
                    "evidence_level": "Class I, Level A",
                    "discrepancy_note": "",
                }
            ]
        })

    monkeypatch.setattr(medref, "generate", _mock_hallucinated_page)
    with medref.app.app_context():
        bad_obj = medref.answer_from_reference(
            {"id": 1, "admin": 0},
            hits_htn,
            book_meta,
            "First-line HTN in CKD?",
            "English",
            "No evidence",
            "ask",
            20,
            False,
            False,
        )
    bad_data = bad_obj.get_json()
    assert bad_data["grounded"] is False
    assert bad_data["evidence_status"] == "insufficient"
    assert bad_data["sources"] == []


@pytest.mark.skipif(not _pg_available(), reason="Local PostgreSQL 16 test DB not running")
def test_p6_free_tier_circuit_breaker_halts_at_cap_with_zero_paid_fallback_real_pg(monkeypatch):
    """Requirements #1, #2, #7, #10: $0 Free-Tier cap halts Gemini calls with HTTP 429 & zero paid fallback."""
    monkeypatch.setenv("DB_SSLMODE", "disable")
    monkeypatch.setenv("DATABASE_URL", PG_TEST_URL)
    monkeypatch.setattr(medref, "DB_URI", PG_TEST_URL)
    monkeypatch.setenv("ADMIN_EMAIL", "admin@medref.test")
    monkeypatch.setenv("ADMIN_PASSWORD", "AdminPass123456!")
    monkeypatch.setenv("AI_FREE_TIER_ONLY", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key-only")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-should-never-be-called")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-should-never-be-called")
    medref.close_db_pool()
    medref.app.config["WTF_CSRF_ENABLED"] = False
    medref.app.config["TESTING"] = True
    medref.initialize_database()

    admin_email = "p6.admin@medref.test"
    doc_email = "p6.doc@medref.test"
    pw = "Phase6Secure!2026"
    with psycopg.connect(PG_TEST_URL, row_factory=dict_row) as conn:
        conn.execute("SET search_path TO medref_private")
        conn.execute("DELETE FROM ai_usage_daily WHERE day = CURRENT_DATE")
        conn.execute("DELETE FROM app_settings WHERE key IN ('ai_free_tier_only','gemini_free_daily_limit','ai_dual_review_enabled')")
        conn.execute("DELETE FROM users WHERE email IN (%s, %s)", (admin_email, doc_email))
        conn.execute(
            "INSERT INTO users(email,password,admin,paid,role) VALUES(%s,%s,1,1,'admin')",
            (admin_email, generate_password_hash(pw)),
        )
        conn.execute(
            "INSERT INTO users(email,password,admin,paid,role) VALUES(%s,%s,0,1,'doctor')",
            (doc_email, generate_password_hash(pw)),
        )
        conn.commit()

    paid_calls = []

    def _forbidden_openai():
        paid_calls.append("openai")
        raise AssertionError("Paid OpenAI must NEVER be called when AI_FREE_TIER_ONLY=1!")

    def _forbidden_claude(*args, **kwargs):
        paid_calls.append("claude")
        raise AssertionError("Paid Claude must NEVER be called when AI_FREE_TIER_ONLY=1!")

    gemini_calls = {"n": 0}

    def _mock_gemini(model, method, payload):
        gemini_calls["n"] += 1
        return {"candidates": [{"content": {"parts": [{"text": '{"claims": []}'}]}}]}

    monkeypatch.setattr(medref, "openai_client", _forbidden_openai)
    monkeypatch.setattr(medref, "claude_request", _forbidden_claude)
    monkeypatch.setattr(medref, "gemini_request", _mock_gemini)

    try:
        # 1. Non-admin CANNOT access /api/admin/ai-engine
        doc_client = medref.app.test_client()
        _login(doc_client, doc_email, pw)
        assert doc_client.get("/api/admin/ai-engine").status_code == 403

        # 2. Admin sets daily free cap = 2 and verifies dual-review is blocked at $0
        adm_client = medref.app.test_client()
        csrf = _login(adm_client, admin_email, pw)
        r_dual = adm_client.patch(
            "/api/admin/settings",
            json={"ai_dual_review_enabled": True},
            headers={"X-CSRFToken": csrf},
        )
        assert r_dual.status_code == 400

        r_cap = adm_client.patch(
            "/api/admin/settings",
            json={"gemini_free_daily_limit": 2, "ai_free_tier_only": True},
            headers={"X-CSRFToken": csrf},
        )
        assert r_cap.status_code == 200
        assert r_cap.get_json()["gemini_free_daily_limit"] == 2

        # 3. First 2 Gemini calls succeed; 3rd halts immediately with FreeTierExhaustedError and 0 paid calls
        assert medref.generate("sys", "q1", task="ask") == '{"claims": []}'
        assert medref.generate("sys", "q2", task="ask") == '{"claims": []}'
        with pytest.raises(FreeTierExhaustedError):
            medref.generate("sys", "q3", task="ask")

        assert gemini_calls["n"] == 2
        assert paid_calls == []

        # 4. Admin AI Engine monitor reflects exact consumption & blocked count
        st = adm_client.get("/api/admin/ai-engine").get_json()
        assert st["engine_name"] == ENGINE_PUBLIC_NAME
        assert st["free_tier_only"] is True
        assert st["dual_review_enabled"] is False
        assert st["openai_ready"]["blocked_by_free_tier_guard"] is True
        assert st["usage"]["today_requests"] == 2
        assert st["usage"]["today_remaining"] == 0
        assert st["usage"]["today_blocked"] >= 1
    finally:
        with psycopg.connect(PG_TEST_URL) as conn:
            conn.execute("SET search_path TO medref_private")
            conn.execute("DELETE FROM ai_usage_daily WHERE day = CURRENT_DATE")
            conn.execute("DELETE FROM app_settings WHERE key IN ('ai_free_tier_only','gemini_free_daily_limit','ai_dual_review_enabled')")
            conn.execute("DELETE FROM users WHERE email IN (%s, %s)", (admin_email, doc_email))
            conn.commit()
        medref.close_db_pool()


def test_p6_fts5_restart_persistence_self_hydration_and_multiworker_concurrency(tmp_path):
    """Requirement #9: FTS5 survives restarts, supports 4 concurrent OS workers without lock errors, and self-hydrates."""
    fts_file = tmp_path / "persistent_fts5.sqlite"

    # 1. Multi-worker concurrency test across 4 real OS processes (WAL + fcntl.flock)
    ctx = multiprocessing.get_context("spawn")
    with ctx.Pool(processes=4) as pool:
        counts = pool.map(_fts_worker_task, [(str(fts_file), i) for i in range(4)])
    assert all(c >= 1 for c in counts)

    # 2. Simulate restart: fresh ExternalReferenceFTSIndex instance reads persisted WAL SQLite file
    restarted_idx = ExternalReferenceFTSIndex(index_path=fts_file)
    st = restarted_idx.stats()
    assert st["enabled"] is True
    assert st["books"] == 4
    assert st["chunks"] == 8
    assert st["wal_enabled"] is True
    assert st["multi_worker_safe"] is True
    hits = restarted_idx.search("DKA insulin", book_ids=[9000, 9001, 9002, 9003], limit=10)
    assert len(hits) >= 4
    assert {h["book_id"] for h in hits} == {9000, 9001, 9002, 9003}

    # 3. Simulate ephemeral-disk wipe after restart + automatic self-hydration from DB rows
    fts_file.unlink()
    for suffix in ("-wal", "-shm"):
        side = Path(f"{fts_file}{suffix}")
        if side.exists():
            side.unlink()

    class _MockPgConn:
        def execute(self, _sql):
            class _Res:
                def fetchall(self_inner):
                    return [
                        {
                            "book_id": 77,
                            "scope": "public",
                            "owner_id": 0,
                            "title": "Davidson Medicine",
                            "filename": "davidson.pdf",
                            "page": 412,
                            "section_label": "Page 412",
                            "body": "Diabetic ketoacidosis diagnostic criteria include pH < 7.3, bicarbonate < 18 mEq/L, and elevated anion gap.",
                        }
                    ]
            return _Res()

    rebuilt = restarted_idx.ensure_hydrated_from_db(_MockPgConn())
    assert rebuilt == 1
    post_hits = restarted_idx.search("DKA bicarbonate", book_ids=[77], limit=5)
    assert len(post_hits) == 1
    assert post_hits[0]["page"] == 412
