"""Phase 8 Tests — Board Question Banks (PDF/JSON/SQLite/CSV/ZIP Import, Classification,
Study & Exam Mode with Timer & Locking, English Explanation + Remember Box + Distractor Reasons,
Zero-AI Reference Verification, Flag/Favorites/Similar/Mistakes/SM-2/Stats, and Admin Editing).
"""
from __future__ import annotations

import gzip
import io
import json
import os
import sqlite3
import zipfile
from pathlib import Path

import psycopg
import pymupdf as fitz
import pytest
from psycopg.rows import dict_row
from werkzeug.security import generate_password_hash

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-phase8-32-chars-min")
os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost:5432/test")
os.environ.setdefault("MEDREF_SKIP_DB_INIT", "1")

import app as medref
from clinical_fts_engine import ExternalReferenceFTSIndex
from qbank_engine import parse_qbank_file, sm2_update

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


def _make_qbank_pdf() -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    text = (
        "1. A 64-year-old man with atrial fibrillation and CHA2DS2-VASc score of 4 needs stroke prevention. Best therapy?\n"
        "A. Aspirin monotherapy\n"
        "B. Direct oral anticoagulant (Apixaban)\n"
        "C. Clopidogrel alone\n"
        "D. No anticoagulation\n"
        "Answer: B\n"
        "Explanation: DOACs such as apixaban are first-line for non-valvular AF with CHA2DS2-VASc >= 2 in men.\n"
        "Remember: Aspirin is no longer recommended for stroke prevention in atrial fibrillation.\n"
    )
    page.insert_text((50, 60), text)
    raw = doc.tobytes()
    doc.close()
    return raw


def _make_qbank_sqlite(tmp_path: Path) -> bytes:
    p = tmp_path / "yemen_board.sqlite"
    conn = sqlite3.connect(str(p))
    conn.execute(
        "CREATE TABLE mcqs(id INTEGER PRIMARY KEY, stem TEXT, choices TEXT, correct TEXT, explanation TEXT, "
        "remember_box TEXT, wrong_reasons TEXT, subject TEXT, chapter TEXT, exam_year INTEGER, source TEXT)"
    )
    conn.execute(
        "INSERT INTO mcqs VALUES(1,?,?,?,?,?,?,?,?,?,?)",
        (
            "A 24-year-old woman with type 1 diabetes presents with pH 7.12, HCO3 10 mEq/L, and K+ 3.0 mEq/L. First step before insulin?",
            json.dumps(["Start IV regular insulin immediately", "IV potassium chloride replacement", "IV sodium bicarbonate", "Oral metformin"]),
            "B",
            "When serum potassium is <3.3 mEq/L in DKA, hold insulin and replete IV potassium first to prevent fatal hypokalemia.",
            "Hold insulin in DKA if K+ < 3.3 mEq/L until potassium is replaced.",
            json.dumps({"A": "Insulin shifts K+ intracellularly and worsens hypokalemia.", "C": "Bicarbonate is only considered if pH < 6.9.", "D": "Metformin is contraindicated in DKA."}),
            "Endocrinology",
            "Diabetic Emergencies",
            2024,
            "Yemen Board 2024",
        ),
    )
    conn.commit()
    conn.close()
    raw = p.read_bytes()
    p.unlink()
    return raw


def test_p8_multi_format_qbank_parsers_pdf_json_sqlite_csv_zip_zero_ai(tmp_path):
    """Verify native QBank parsing across PDF, JSON, JSONL.GZ, SQLite, CSV, ZIP and SM-2 scheduling with zero AI calls."""
    # 1. PDF
    pdf_items = parse_qbank_file(_make_qbank_pdf(), "mrcp_cardio_2025.pdf", bank_name="MRCP Cardio", board_category="mrcp", default_year=2025, default_source="MRCP 2025")
    assert len(pdf_items) == 1
    assert pdf_items[0]["correct"] == 1
    assert "apixaban" in pdf_items[0]["note"].lower()
    assert "Aspirin is no longer recommended" in pdf_items[0]["remember_box"]

    # 2. SQLite
    sq_items = parse_qbank_file(_make_qbank_sqlite(tmp_path), "yemen_2024.sqlite", bank_name="Yemen Board", board_category="yemen_board")
    assert len(sq_items) == 1
    assert sq_items[0]["correct"] == 1
    assert sq_items[0]["subject"] == "Endocrinology"
    assert sq_items[0]["chapter"] == "Diabetic Emergencies"
    assert "0" in sq_items[0]["wrong_reasons"]

    # 3. JSONL.GZ + CSV + ZIP
    jl = (json.dumps({"stem": "Which antihypertensive is first-line in diabetic nephropathy with albuminuria?", "choices": ["ACE inhibitor", "Beta blocker", "Hydralazine", "Clonidine"], "correct": "A", "explanation": "ACEi/ARB reduces intraglomerular pressure.", "subject": "Nephrology", "chapter": "CKD", "year": 2023, "source": "Arab Board 2023"}) + "\n").encode()
    gz_items = parse_qbank_file(gzip.compress(jl), "arab_2023.jsonl.gz", bank_name="Arab Board", board_category="arab_board")
    assert len(gz_items) == 1 and gz_items[0]["correct"] == 0 and gz_items[0]["exam_year"] == 2023

    csv_raw = b"stem,A,B,C,D,correct,explanation,subject,chapter,year,source\nMost sensitive initial test for suspected pulmonary embolism in low-risk patient?,D-dimer,CTPA,ECG,CXR,A,High sensitivity D-dimer rules out PE in low pretest probability.,Pulmonology,VTE,2024,Arab Board 2024\n"
    csv_items = parse_qbank_file(csv_raw, "pulmo.csv", bank_name="Arab Pulmo", board_category="arab_board")
    assert len(csv_items) == 1 and csv_items[0]["correct"] == 0

    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("q.csv", csv_raw)
    zip_items = parse_qbank_file(zbuf.getvalue(), "bundle.zip", bank_name="Bundle", board_category="arab_board")
    assert len(zip_items) == 1

    # 4. SM-2 Spaced Repetition math
    s1 = sm2_update(ease_factor=2.5, interval_days=1, repetitions=0, is_correct=True, now_ts=1000)
    assert s1["interval_days"] == 1 and s1["repetitions"] == 1
    s2 = sm2_update(ease_factor=s1["ease_factor"], interval_days=s1["interval_days"], repetitions=s1["repetitions"], is_correct=True, now_ts=2000)
    assert s2["interval_days"] == 6 and s2["repetitions"] == 2
    s_wrong = sm2_update(ease_factor=s2["ease_factor"], interval_days=s2["interval_days"], repetitions=s2["repetitions"], is_correct=False, now_ts=3000)
    assert s_wrong["repetitions"] == 0 and s_wrong["interval_days"] == 1


@pytest.mark.skipif(not _pg_available(), reason="Local PostgreSQL 16 test DB not running")
def test_p8_full_board_qbank_workflow_study_exam_verify_admin_and_stats_real_pg(tmp_path, monkeypatch):
    """End-to-end Phase 8 verification on real PostgreSQL 16 with ZERO AI calls."""
    fts_path = tmp_path / "p8_fts.sqlite"
    archive_dir = tmp_path / "qbank_archives"

    monkeypatch.setenv("DB_SSLMODE", "disable")
    monkeypatch.setenv("DATABASE_URL", PG_TEST_URL)
    monkeypatch.setattr(medref, "DB_URI", PG_TEST_URL)
    monkeypatch.setenv("ADMIN_EMAIL", "admin@medref.test")
    monkeypatch.setenv("ADMIN_PASSWORD", "AdminPass123456!")
    monkeypatch.setenv("QBANK_ARCHIVE_DIR", str(archive_dir))
    monkeypatch.setenv("EXTERNAL_FTS_PATH", str(fts_path))
    ext_fts = ExternalReferenceFTSIndex(index_path=fts_path)
    monkeypatch.setattr(medref, "external_fts", ext_fts)

    # HARD GUARD: Fail test immediately if ANY AI call is triggered during QBank operations!
    def _no_ai(*args, **kwargs):
        raise AssertionError("Phase 8 QBank must NEVER call AI automatically per question!")

    monkeypatch.setattr(medref, "generate", _no_ai)
    monkeypatch.setattr(medref, "gemini_request", _no_ai)

    medref.close_db_pool()
    medref.app.config["WTF_CSRF_ENABLED"] = False
    medref.app.config["TESTING"] = True
    medref.initialize_database()

    admin_email = "p8.admin@medref.test"
    doc_a = "p8.doca@medref.test"
    doc_b = "p8.docb@medref.test"
    pw = "Phase8Secure!2026"
    test_banks = ("P8 Arab Cardio", "P8 Yemen Endo", "P8 MRCP PDF")

    with psycopg.connect(PG_TEST_URL, row_factory=dict_row) as conn:
        conn.execute("SET search_path TO medref_private")
        conn.execute("DELETE FROM bank_items WHERE bank = ANY(%s)", (list(test_banks),))
        conn.execute("DELETE FROM users WHERE email = ANY(%s)", ([admin_email, doc_a, doc_b],))
        conn.execute("INSERT INTO users(email,password,admin,paid,role) VALUES(%s,%s,1,1,'admin')", (admin_email, generate_password_hash(pw)))
        conn.execute("INSERT INTO users(email,password,admin,paid,role) VALUES(%s,%s,0,1,'doctor')", (doc_a, generate_password_hash(pw)))
        conn.execute("INSERT INTO users(email,password,admin,paid,role) VALUES(%s,%s,0,1,'doctor')", (doc_b, generate_password_hash(pw)))
        conn.commit()

    try:
        adm = medref.app.test_client()
        ca = medref.app.test_client()
        cb = medref.app.test_client()
        assert adm.post("/api/auth", json={"email": admin_email, "password": pw}).status_code == 200
        assert ca.post("/api/auth", json={"email": doc_a, "password": pw}).status_code == 200
        assert cb.post("/api/auth", json={"email": doc_b, "password": pw}).status_code == 200

        # 1. Non-admin cannot import or edit bank questions
        json_bank = json.dumps({
            "questions": [
                {
                    "stem": "A 60-year-old diabetic man with albuminuria has BP 154/92 mmHg. Best first-line antihypertensive?",
                    "choices": ["Amlodipine", "Lisinopril (ACE inhibitor)", "Doxazosin", "Clonidine"],
                    "correct": "B",
                    "explanation": "ACE inhibitors reduce intraglomerular pressure and proteinuria in diabetic CKD.",
                    "remember_box": "ACEi or ARB is first-line for hypertension with albuminuria.",
                    "wrong_reasons": {"A": "CCB does not reduce proteinuria as effectively as ACEi.", "C": "Alpha-blockers are not first-line.", "D": "Central agonists are reserved for resistant HTN."},
                    "subject": "Cardiology",
                    "chapter": "Hypertension",
                    "year": 2025,
                    "source": "Harrison 21st ed",
                },
                {
                    "stem": "Which antihypertensive class is strictly contraindicated in pregnancy due to fetal renal dysplasia?",
                    "choices": ["Methyldopa", "Labetalol", "ACE inhibitors", "Nifedipine"],
                    "correct": "C",
                    "explanation": "ACE inhibitors and ARBs cause fetal renal dysplasia and oligohydramnios.",
                    "remember_box": "Avoid ACEi/ARB in pregnancy; use labetalol, nifedipine, or methyldopa.",
                    "wrong_reasons": {"A": "Methyldopa is safe in pregnancy.", "B": "Labetalol is first-line in pregnancy."},
                    "subject": "Cardiology",
                    "chapter": "Hypertension",
                    "year": 2025,
                    "source": "Arab Board 2025",
                },
            ]
        }).encode("utf-8")

        assert ca.post("/api/admin/qbank/import", data={"file": (io.BytesIO(json_bank), "ab.json")}, content_type="multipart/form-data").status_code == 403

        # 2. Admin imports JSON + SQLite + PDF banks; verifies compressed external archive & duplicate prevention
        r_imp = adm.post(
            "/api/admin/qbank/import",
            data={"file": (io.BytesIO(json_bank), "ab_cardio.json"), "bank_name": "P8 Arab Cardio", "board": "arab_board"},
            content_type="multipart/form-data",
        )
        assert r_imp.status_code == 200, r_imp.get_data(as_text=True)
        imp = r_imp.get_json()
        assert imp["imported"] == 2 and imp["duplicates_skipped"] == 0
        assert imp["archive"]["saved"] is True and Path(imp["archive"]["uri"]).is_file()

        # Re-importing exact same bank skips all duplicates
        r_dup = adm.post(
            "/api/admin/qbank/import",
            data={"file": (io.BytesIO(json_bank), "ab_cardio.json"), "bank_name": "P8 Arab Cardio", "board": "arab_board"},
            content_type="multipart/form-data",
        )
        assert r_dup.status_code == 200 and r_dup.get_json()["imported"] == 0 and r_dup.get_json()["duplicates_skipped"] == 2

        # Import SQLite (Yemen Board) and PDF (MRCP)
        r_sq = adm.post(
            "/api/admin/qbank/import",
            data={"file": (io.BytesIO(_make_qbank_sqlite(tmp_path)), "yb.sqlite"), "bank_name": "P8 Yemen Endo", "board": "yemen_board"},
            content_type="multipart/form-data",
        )
        assert r_sq.status_code == 200 and r_sq.get_json()["imported"] == 1
        r_pdf = adm.post(
            "/api/admin/qbank/import",
            data={"file": (io.BytesIO(_make_qbank_pdf()), "mrcp.pdf"), "bank_name": "P8 MRCP PDF", "board": "mrcp", "year": "2025"},
            content_type="multipart/form-data",
        )
        assert r_pdf.status_code == 200 and r_pdf.get_json()["imported"] == 1

        # 3. Filters & Classification
        flt = ca.get("/api/qbank/filters").get_json()
        assert "arab_board" in flt["boards"] and "yemen_board" in flt["boards"] and "mrcp" in flt["boards"]
        assert "Cardiology" in flt["specialties"] and "Hypertension" in flt["chapters"]

        q_list = ca.get("/api/qbank/questions?board=arab_board&specialty=Cardiology&chapter=Hypertension&year=2025").get_json()["questions"]
        assert len(q_list) == 2
        q1_id, q2_id = q_list[0]["id"], q_list[1]["id"]

        # 4. Study Mode: answer + lock + English explanation + Remember Box + wrong_reasons
        r_ans = ca.post("/api/qbank/answer", json={"question_id": q1_id, "choice": 1, "lock": True})
        assert r_ans.status_code == 200
        ans = r_ans.get_json()
        assert ans["is_correct"] is True and ans["locked"] is True
        assert "ACE inhibitors reduce" in ans["explanation"]
        assert "first-line for hypertension" in ans["remember_box"]
        assert "0" in ans["wrong_reasons"]
        assert ans["verification_status"] == "unverified" and ans["unconfirmed_notice"] != ""

        # Locked answer cannot be changed -> 409
        assert ca.post("/api/qbank/answer", json={"question_id": q1_id, "choice": 0, "lock": True}).status_code == 409

        # 5. Exam Mode: hidden answers, answer locking, timer, submit & score breakdown
        ex_qs = ca.get("/api/qbank/questions?board=arab_board&mode=exam").get_json()["questions"]
        assert "correct" not in ex_qs[0] and "explanation" not in ex_qs[0]

        ex_start = ca.post("/api/qbank/exam/start", json={"title": "Arab Board Mock", "question_ids": [q1_id, q2_id], "duration_sec": 600}).get_json()
        sid = ex_start["session_id"]
        assert ca.post(f"/api/qbank/exam/{sid}/answer", json={"question_id": q1_id, "choice": 1, "lock": True}).status_code == 200
        assert ca.post(f"/api/qbank/exam/{sid}/answer", json={"question_id": q1_id, "choice": 0}).status_code == 409  # Locked!
        assert ca.post(f"/api/qbank/exam/{sid}/answer", json={"question_id": q2_id, "choice": 0, "lock": False}).status_code == 200  # Wrong on purpose -> recorded as mistake
        ex_sub = ca.post(f"/api/qbank/exam/{sid}/submit").get_json()
        assert ex_sub["correct_n"] == 1 and ex_sub["total_n"] == 2 and ex_sub["score_pct"] == 50.0
        assert "Cardiology" in ex_sub["by_specialty"]

        # 6. Zero-AI Reference Verification: verify q1 against indexed public book -> verified_by_reference; unrelated -> unverified
        with psycopg.connect(PG_TEST_URL, row_factory=dict_row) as conn:
            conn.execute("SET search_path TO medref_private")
            b_row = conn.execute(
                "INSERT INTO books(title,digest,pdf,pages,scope,filename) VALUES('Harrison Cardio Ref','p8dig1',%s,300,'public','harrison.pdf') "
                "ON CONFLICT(scope, COALESCE(owner_id, 0), digest) WHERE deleted_at = 0 DO UPDATE SET title=EXCLUDED.title RETURNING id",
                (b"",),
            ).fetchone()
            ref_book_id = int(b_row["id"])
            conn.commit()
        ext_fts.index_book_chunks(
            book_id=ref_book_id,
            scope="public",
            owner_id=None,
            title="Harrison Cardio Ref",
            filename="harrison.pdf",
            passages=[(248, "Page 248 · Hypertension", "In diabetic patients with albuminuria and hypertension, Lisinopril ACE inhibitor is first-line antihypertensive therapy.")],
        )
        ver1 = ca.post(f"/api/qbank/questions/{q1_id}/verify").get_json()
        assert ver1["verification_status"] == "verified_by_reference" and "Harrison Cardio Ref" in ver1["verified_citation"]

        yemen_q = ca.get("/api/qbank/questions?board=yemen_board").get_json()["questions"][0]
        ver_unconf = ca.post(f"/api/qbank/questions/{yemen_q['id']}/verify").get_json()
        assert ver_unconf["verification_status"] == "unverified" and ver_unconf["grounded"] is False

        # 7. Flag, Favorites, Similar Questions, Admin Correction & User-Isolated Stats
        assert ca.post(f"/api/qbank/questions/{q2_id}/mark", json={"flagged": True, "favorite": True}).status_code == 200
        assert len(ca.get("/api/qbank/questions?flagged=1").get_json()["questions"]) == 1
        assert len(ca.get("/api/qbank/questions?favorites=1").get_json()["questions"]) == 1
        assert len(ca.get("/api/qbank/questions?mistakes=1").get_json()["questions"]) >= 1

        sim = ca.get(f"/api/qbank/questions/{q1_id}/similar").get_json()["similar"]
        assert any(s["id"] == q2_id for s in sim)

        # Admin edits question cleanly
        r_ed = adm.patch(
            f"/api/admin/qbank/questions/{q2_id}",
            json={"verification_status": "admin_verified", "verified_citation": "Harrison 21st ed · p.252"},
        )
        assert r_ed.status_code == 200 and r_ed.get_json()["verification_status"] == "admin_verified"

        # Performance Stats isolated per user (Doctor A has attempts/flags/mistakes; Doctor B has 0)
        st_a = ca.get("/api/qbank/stats").get_json()
        st_b = cb.get("/api/qbank/stats").get_json()
        assert st_a["total_attempts"] >= 3 and st_a["flagged_count"] == 1 and st_a["favorites_count"] == 1 and st_a["mistakes_count"] >= 1
        assert st_b["total_attempts"] == 0 and st_b["flagged_count"] == 0
    finally:
        with psycopg.connect(PG_TEST_URL) as conn:
            conn.execute("SET search_path TO medref_private")
            conn.execute("DELETE FROM books WHERE digest='p8dig1'")
            conn.execute("DELETE FROM bank_items WHERE bank = ANY(%s)", (list(test_banks),))
            conn.execute("DELETE FROM users WHERE email = ANY(%s)", ([admin_email, doc_a, doc_b],))
            conn.commit()
        medref.close_db_pool()
