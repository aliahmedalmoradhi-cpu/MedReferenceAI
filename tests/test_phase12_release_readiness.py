"""Phase 12: Final Release Readiness End-to-End Verification Suite.

Verifies on real PostgreSQL 16 + real disk/external storage:
1. Security, RBAC, Privacy & Zero-Cost guardrails (no hardcoded secrets, 401/403 isolation, $0 defaults).
2. Large multi-format ingestion (500-question SQLite QBank + ZIP containing JSON & CSV) & deduplication.
3. External FTS5 persistence across cold restart (compressed snapshot -> wipe local index -> restore -> exact search).
4. Performance & low-bandwidth delivery (Gzip HTML < 25KB).
"""
from __future__ import annotations

import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import zipfile
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row
from werkzeug.security import generate_password_hash

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-phase12-32-chars-min")
os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost:5432/test")
os.environ.setdefault("MEDREF_SKIP_DB_INIT", "1")

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import app as medref
import clinical_fts_engine
import medref_ai_engine
import storage_backend

PG_TEST_URL = os.getenv(
    "MEDREF_PG_TEST_URL",
    "postgresql://medref_test:medref_test_pw@127.0.0.1:5432/medref_drill_src",
)


def _build_large_sqlite_qbank(tmp_path: Path, count: int = 500) -> bytes:
    db_file = tmp_path / "large_board_500.sqlite"
    conn = sqlite3.connect(str(db_file))
    conn.execute(
        "CREATE TABLE questions (id INTEGER PRIMARY KEY, stem TEXT, choices TEXT, "
        "answer_index INTEGER, explanation TEXT, specialty TEXT, year INTEGER)"
    )
    rows = []
    for i in range(1, count + 1):
        spec = ["Cardiology", "Endocrinology", "Nephrology", "Pulmonology"][i % 4]
        choices = json.dumps([f"Option A {i}", f"Option B {i}", f"Option C {i}", f"Option D {i}"])
        rows.append((
            i,
            f"Arab Board Q{i}: 55-year-old patient presents with {spec} case #{i} requiring first-line management.",
            choices,
            i % 4,
            f"Guideline-based explanation for {spec} question #{i}.",
            spec,
            2024,
        ))
    conn.executemany("INSERT INTO questions VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    conn.commit()
    conn.close()
    return db_file.read_bytes()


def test_p12_security_secrets_scan_and_zero_cost_defaults():
    """Verify zero hardcoded secrets in tracked files, hidden provider branding, and $0-budget defaults."""
    tracked = subprocess.check_output(
        ["git", "ls-files"], cwd=str(REPO_ROOT), text=True
    ).splitlines()
    secret_patterns = [
        re.compile(r"AIzaSy[0-9A-Za-z_-]{30,}"),
        re.compile(r"sk-[A-Za-z0-9]{20,}"),
        re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}"),
        re.compile(r"hf_[A-Za-z0-9]{20,}"),
        re.compile(r"postgresql://[^:\s]+:[^@\s]+@[^1][^\s]+"),
    ]
    leaks = []
    for rel in tracked:
        if rel == ".env.example" or rel.startswith("tests/") or rel.endswith((".md", ".png", ".pptx")):
            continue
        fp = REPO_ROOT / rel
        if not fp.is_file() or fp.stat().st_size > 2_000_000:
            continue
        txt = fp.read_text(encoding="utf-8", errors="ignore")
        for pat in secret_patterns:
            if pat.search(txt):
                leaks.append((rel, pat.pattern))
    assert not leaks, f"Potential secret leaks found in tracked files: {leaks}"

    # Verify $0 defaults: OpenAI dual review disabled in free tier; provider names hidden from users
    assert medref_ai_engine.is_dual_review_enabled(free_tier_only=True) is False
    assert medref_ai_engine.sanitize_public_engine_label("gemini-2.5-flash") == "MedReference AI"
    assert medref_ai_engine.sanitize_public_engine_label("gpt-4o") == "MedReference AI"


def test_p12_large_qbank_multi_format_external_fts_restart_and_rbac(tmp_path, monkeypatch):
    """End-to-end verification on real PostgreSQL 16 + external FTS5 cold-restart survival + RBAC."""
    monkeypatch.setenv("DB_SSLMODE", "disable")
    monkeypatch.setenv("DATABASE_URL", PG_TEST_URL)
    monkeypatch.setattr(medref, "DB_URI", PG_TEST_URL)
    monkeypatch.setenv("EXTERNAL_FTS_ONLY", "1")
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("LOCAL_STORAGE_DIR", str(tmp_path / "ext_storage"))
    monkeypatch.setenv("ADMIN_EMAIL", "admin.p12@medref.test")
    monkeypatch.setenv("ADMIN_PASSWORD", "AdminP12Pass!123")

    medref.close_db_pool()
    medref.storage = storage_backend.StorageBackend(backend_override="local")
    medref.initialize_database()

    # Seed admin + doctor users directly in medref_private
    with psycopg.connect(PG_TEST_URL, row_factory=dict_row, autocommit=True) as conn:
        conn.execute("SET search_path TO medref_private")
        conn.execute("DELETE FROM users WHERE email IN ('admin.p12@medref.test', 'doc.p12@medref.test')")
        conn.execute(
            "INSERT INTO users(email, password, admin, paid, role) VALUES(%s,%s,1,1,'admin')",
            ("admin.p12@medref.test", generate_password_hash("AdminP12Pass!123")),
        )
        conn.execute(
            "INSERT INTO users(email, password, admin, paid, role) VALUES(%s,%s,0,0,'doctor')",
            ("doc.p12@medref.test", generate_password_hash("DocP12Password!1")),
        )

    c_anon = medref.app.test_client()
    # 1. RBAC & CSRF: Unauthenticated blocked from admin endpoints; POST without CSRF blocked
    assert c_anon.get("/api/admin/settings").status_code in (401, 403)
    assert c_anon.get("/api/admin/users").status_code in (401, 403)
    assert c_anon.get("/api/admin/storage-stats").status_code in (401, 403)
    assert c_anon.post("/api/auth", json={"action": "login", "email": "x", "password": "y"}).status_code == 400

    def _login(email: str, password: str):
        c = medref.app.test_client()
        html = c.get("/").get_data(as_text=True)
        m = re.search(r'name="csrf-token"\s+content="([^"]+)"', html)
        assert m, "Missing csrf-token meta tag on /"
        csrf = m.group(1)
        r = c.post(
            "/api/auth",
            json={"action": "login", "email": email, "password": password},
            headers={"X-CSRFToken": csrf},
        )
        assert r.status_code == 200, r.get_json()
        html2 = c.get("/").get_data(as_text=True)
        m2 = re.search(r'name="csrf-token"\s+content="([^"]+)"', html2)
        return c, {"X-CSRFToken": m2.group(1) if m2 else csrf}

    # Regular doctor MUST be blocked from admin endpoints
    c_doc, h_doc = _login("doc.p12@medref.test", "DocP12Password!1")
    assert c_doc.get("/api/admin/settings").status_code == 403
    assert c_doc.get("/api/admin/users").status_code == 403
    assert c_doc.patch("/api/admin/settings", json={"platform_name": "Hacked"}, headers=h_doc).status_code == 403

    # Admin login
    c_admin, h_admin = _login("admin.p12@medref.test", "AdminP12Pass!123")
    assert c_admin.get("/api/admin/settings").status_code == 200

    # 2. Large 500-question SQLite QBank import + deduplication check
    with psycopg.connect(PG_TEST_URL, autocommit=True) as conn:
        conn.execute("SET search_path TO medref_private")
        conn.execute("DELETE FROM bank_items WHERE stem LIKE 'Arab Board Q%%'")
        conn.execute("DELETE FROM books WHERE title = 'ADA 2024 DKA Reference Pack'")

    qbank_bytes = _build_large_sqlite_qbank(tmp_path, count=500)
    r_qb = c_admin.post(
        "/api/admin/qbank/import",
        data={
            "board": "arab_board",
            "title": "Arab Board 2024 Mega Bank",
            "file": (io.BytesIO(qbank_bytes), "arab_board_500.sqlite"),
        },
        content_type="multipart/form-data",
        headers=h_admin,
    )
    assert r_qb.status_code == 200, r_qb.get_json()
    qb_res = r_qb.get_json()
    assert qb_res.get("imported", 0) == 500

    # Re-upload same 500-question SQLite bank -> deduplication MUST skip all 500
    r_qb_dup = c_admin.post(
        "/api/admin/qbank/import",
        data={
            "board": "arab_board",
            "title": "Arab Board 2024 Mega Bank",
            "file": (io.BytesIO(qbank_bytes), "arab_board_500.sqlite"),
        },
        content_type="multipart/form-data",
        headers=h_admin,
    )
    assert r_qb_dup.status_code == 200
    assert r_qb_dup.get_json().get("duplicates_skipped") == 500

    # 3. Multi-format reference upload (ZIP containing JSON + CSV) & External FTS5 cold-restart survival
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "dka_protocol_2024.json",
            json.dumps({
                "title": "ADA 2024 DKA Protocol",
                "page": 1260,
                "content": "Hold intravenous insulin if serum potassium is below 3.5 mmol/L and administer KCl first.",
            }),
        )
        zf.writestr(
            "electrolytes.csv",
            "parameter,threshold,action\npotassium,<3.5 mmol/L,Hold insulin and replete KCl\n",
        )
    r_book = c_admin.post(
        "/api/books",
        data={
            "title": "ADA 2024 DKA Reference Pack",
            "scope": "public",
            "file": (io.BytesIO(zbuf.getvalue()), "ada_2024_pack.zip"),
        },
        content_type="multipart/form-data",
        headers=h_admin,
    )
    assert r_book.status_code == 200, r_book.get_json()
    book_id = r_book.get_json()["book_id"]

    # External FTS5 snapshot -> wipe local SQLite -> cold-restart restore -> search
    fts_file = tmp_path / "ext_fts.sqlite"
    snap_file = tmp_path / "ext_storage" / "fts_snapshot.sqlite.gz"
    fts = clinical_fts_engine.ExternalReferenceFTSIndex(fts_file)
    indexed = fts.index_book_chunks(
        book_id=book_id,
        scope="public",
        owner_id=None,
        title="ADA 2024 DKA Reference Pack",
        filename="ada_2024_pack.zip",
        passages=[(1260, "ADA 2024 DKA Protocol", "Hold intravenous insulin if serum potassium is below 3.5 mmol/L and administer KCl first.")],
    )
    assert indexed == 1
    snap_info = fts.save_compressed_snapshot(snapshot_path=snap_file)
    assert snap_info and snap_info.get("saved") is True
    assert snap_file.is_file()

    # Simulate cold container restart by wiping local FTS5 file + WAL/SHM
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(fts_file) + suffix)
        if p.exists():
            p.unlink()
    assert not fts_file.exists()

    # Cold-restart restore from external storage
    fts_restarted = clinical_fts_engine.ExternalReferenceFTSIndex(fts_file)
    restored = fts_restarted.restore_compressed_snapshot(snapshot_path=snap_file)
    assert restored is True
    assert fts_file.exists()

    hits = fts_restarted.search("potassium 3.5 insulin", book_ids=[book_id], limit=5)
    assert len(hits) >= 1
    assert any("3.5" in (h.get("body") or h.get("text") or "") for h in hits)

    # 4. Performance & low-bandwidth check
    r_home = c_anon.get("/", headers={"Accept-Encoding": "gzip"})
    assert r_home.status_code == 200
    assert r_home.headers.get("Content-Encoding") == "gzip"
    assert len(r_home.data) < 25_000, f"Gzipped HTML too large: {len(r_home.data)} bytes"

    # Clean up test fixtures so subsequent suites see an isolated PG16 database
    with psycopg.connect(PG_TEST_URL, autocommit=True) as conn:
        conn.execute("SET search_path TO medref_private")
        conn.execute("DELETE FROM bank_items WHERE stem LIKE 'Arab Board Q%%'")
        conn.execute("DELETE FROM books WHERE title = 'ADA 2024 DKA Reference Pack'")
        conn.execute("DELETE FROM users WHERE email IN ('admin.p12@medref.test', 'doc.p12@medref.test')")


def test_p12_board_parts_summary_and_arab_board_migration(monkeypatch):
    """Verify Arab/Yemeni Board Part 1 & Part 2 split, /api/exams/summary, and auto-migration of Arab Board bank -> Part 2 by year."""
    monkeypatch.setenv("DB_SSLMODE", "disable")
    monkeypatch.setenv("DATABASE_URL", PG_TEST_URL)
    monkeypatch.setattr(medref, "DB_URI", PG_TEST_URL)
    monkeypatch.setenv("ADMIN_EMAIL", "admin.parts@medref.test")
    monkeypatch.setenv("ADMIN_PASSWORD", "AdminParts!123")
    medref.close_db_pool()
    medref.initialize_database()

    # Seed an Arab Board bank inside category='bank' and reset migration flag to test real migration
    with psycopg.connect(PG_TEST_URL, row_factory=dict_row, autocommit=True) as conn:
        conn.execute("SET search_path TO medref_private")
        conn.execute("DELETE FROM app_settings WHERE key='migrated_arab_board_bank_p2_v1'")
        conn.execute("DELETE FROM bank_items WHERE bank IN ('البورد العربي 2024', 'Yemen P1 2025', 'UWorld Internal')")
        conn.execute("DELETE FROM users WHERE email='admin.parts@medref.test'")
        conn.execute(
            "INSERT INTO users(email, password, admin, paid, role) VALUES(%s,%s,1,1,'admin')",
            ("admin.parts@medref.test", generate_password_hash("AdminParts!123")),
        )
        conn.execute(
            "INSERT INTO bank_items(bank,page,stem,choices,correct,note,norm,fingerprint,category,exam_part,exam_year,system_name) "
            "VALUES('البورد العربي 2024',1,'Arab Board 2024 DKA question','[\"A\",\"B\"]'::jsonb,0,'Note','norm1','fp_ab_2024','bank','',NULL,'Endocrinology')"
        )
        conn.execute(
            "INSERT INTO bank_items(bank,page,stem,choices,correct,note,norm,fingerprint,category,exam_part,exam_year,system_name) "
            "VALUES('Yemen P1 2025',1,'Yemeni Part 1 Physiology','[\"A\",\"B\"]'::jsonb,1,'Note','norm2','fp_yp1_2025','yemeni_board','part1',2025,'Cardiology')"
        )
        conn.execute(
            "INSERT INTO bank_items(bank,page,stem,choices,correct,note,norm,fingerprint,category,exam_part,exam_year,system_name) "
            "VALUES('UWorld Internal',1,'UWorld Cardiology Q','[\"A\",\"B\"]'::jsonb,0,'Note','norm3','fp_uw_1','bank','',NULL,'Cardiology')"
        )

    # Trigger startup migration
    medref.initialize_database()

    # Login as admin
    c = medref.app.test_client()
    html = c.get("/").get_data(as_text=True)
    # Verify Step-by-Step UI containers exist in rendered HTML
    for elem_id in ("qbankStepRoot", "qbankStepParts", "qbankStepBoardDetail", "qbankStepBanksGrid", "qbBtnPart1", "qbBtnPart2"):
        assert f'id="{elem_id}"' in html, f"Missing {elem_id} in index.html"
    m = re.search(r'name="csrf-token"\s+content="([^"]+)"', html)
    csrf = m.group(1)
    assert c.post(
        "/api/auth",
        json={"action": "login", "email": "admin.parts@medref.test", "password": "AdminParts!123"},
        headers={"X-CSRFToken": csrf},
    ).status_code == 200

    # Verify /api/exams/summary reflects migrated Arab Board Part 2 (2024), Yemeni Part 1, and UWorld in Question Banks
    r_sum = c.get("/api/exams/summary")
    assert r_sum.status_code == 200
    s = r_sum.get_json()
    assert s["arab_board"]["part2"] >= 1
    assert s["yemeni_board"]["part1"] >= 1
    assert any(b["bank"] == "UWorld Internal" for b in s["bank"]["banks"])
    assert not any(b["bank"] == "البورد العربي 2024" for b in s["bank"]["banks"])

    # Verify Arab Board Part 2 catalog lists year 2024 automatically extracted
    r_cat = c.get("/api/exams/catalog?category=arab_board&part=part2")
    assert r_cat.status_code == 200
    cat = r_cat.get_json()
    assert any(y["year"] == 2024 for y in cat["years"])

    # Cleanup
    with psycopg.connect(PG_TEST_URL, autocommit=True) as conn:
        conn.execute("SET search_path TO medref_private")
        conn.execute("DELETE FROM bank_items WHERE bank IN ('البورد العربي 2024', 'Yemen P1 2025', 'UWorld Internal')")
        conn.execute("DELETE FROM users WHERE email='admin.parts@medref.test'")


def test_p12_safe_error_logging_and_db_runtime_resilience(monkeypatch, caplog):
    """Verify safe secret redaction in error logs, 503 on DB unavailable, and non-masking of SQL errors."""
    import logging
    import psycopg
    import app as medref

    # 1. Secret redaction in _sanitize_error_text
    monkeypatch.setenv("DB_PASSWORD", "SuperSecretDbPass99!")
    raw_msg = (
        "connect failed postgresql://user:MyPass123@db.host:5432/postgres "
        "token=abc12345 hf_abcdefghijklmnopqrstuvwxyz123456 "
        "Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig DB=SuperSecretDbPass99!"
    )
    sanitized = medref._sanitize_error_text(raw_msg)
    assert "MyPass123" not in sanitized
    assert "SuperSecretDbPass99!" not in sanitized
    assert "hf_abcdefghijklmnopqrstuvwxyz123456" not in sanitized
    assert "eyJhbGciOiJIUzI1NiJ9" not in sanitized
    assert "postgresql://[REDACTED]@db.host:5432/postgres" in sanitized
    assert "[REDACTED_TOKEN]" in sanitized
    assert "Bearer [REDACTED]" in sanitized

    # 2. DatabaseUnavailableError returns 503 with error_id and safe log
    assert issubclass(medref.DatabaseUnavailableError, RuntimeError)
    with medref.app.test_request_context("/api/test-db-down", method="GET"):
        with caplog.at_level(logging.ERROR, logger=medref.app.logger.name):
            resp, code = medref.handle_db_unavailable_error(
                medref.DatabaseUnavailableError("Database unavailable. Check the pooler URI and password.")
            )
    assert code == 503
    body = resp.get_json()
    assert body.get("error_id")
    assert "temporarily unavailable" in body["error"].lower()

    # 3. handle_unexpected_error logs error_id, method, path, type, origin without leaking secrets
    caplog.clear()
    with medref.app.test_request_context("/api/test-boom", method="POST"):
        with caplog.at_level(logging.ERROR, logger=medref.app.logger.name):
            try:
                raise RuntimeError("boom postgresql://admin:TopSecret99@host/db")
            except RuntimeError as exc:
                resp, code = medref.handle_unexpected_error(exc)
    assert code == 500
    body = resp.get_json()
    assert body.get("error_id")
    assert body["error"] == "Unexpected server error. Check application logs."
    log_text = "\n".join(r.getMessage() for r in caplog.records)
    assert body["error_id"] in log_text
    assert "POST /api/test-boom" in log_text
    assert "RuntimeError" in log_text
    assert "TopSecret99" not in log_text
    assert "postgresql://[REDACTED]@host/db" in log_text

    # 4. db() must NOT disguise route-level psycopg.Error as DatabaseUnavailableError
    class _FakeConn:
        def execute(self, sql, *args, **kwargs):
            return None
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    class _FakePool:
        def connection(self, timeout=15.0):
            return _FakeConn()

    monkeypatch.setattr(medref, "_get_db_pool", lambda: _FakePool())
    with pytest.raises(psycopg.DataError):
        with medref.db() as _conn:
            raise psycopg.DataError("invalid input syntax for type integer")


def test_p12_exam_import_handles_duplicate_uid_across_pages(monkeypatch):
    """Real PG16 regression test: duplicate questions on different pages or re-uploads must not raise bank_uid UniqueViolation."""
    import io
    import json
    import re
    import psycopg
    import app as medref

    PG_TEST_URL = "postgresql://medref_test:medref_test_pw@127.0.0.1:5432/medref_drill_src"
    monkeypatch.setenv("DB_SSLMODE", "disable")
    monkeypatch.setenv("ADMIN_EMAIL", "admin.dup@medref.test")
    monkeypatch.setenv("ADMIN_PASSWORD", "AdminDupPass!123")
    medref.close_db_pool()
    monkeypatch.setattr(medref, "DB_URI", PG_TEST_URL)
    medref.initialize_database()

    c = medref.app.test_client()
    html = c.get("/").get_data(as_text=True)
    csrf = re.search(r'name="csrf-token"\s+content="([^"]+)"', html).group(1)
    assert c.post(
        "/api/auth",
        json={"action": "login", "email": "admin.dup@medref.test", "password": "AdminDupPass!123"},
        headers={"X-CSRFToken": csrf},
    ).status_code == 200
    html2 = c.get("/").get_data(as_text=True)
    csrf2 = re.search(r'name="csrf-token"\s+content="([^"]+)"', html2).group(1)

    bank_label = "Arab Board DupTest 2016"
    # Upload 1: same stem/choices repeated on page 1 and page 2 inside one JSON file
    payload1 = json.dumps([
        {"page": 1, "stem": "A 55yo man with acute chest pain and ST elevation in V1-V4.", "choices": ["PCI", "Discharge"], "answer": "A", "note": "v1"},
        {"page": 2, "stem": "A 55yo man with acute chest pain and ST elevation in V1-V4.", "choices": ["PCI", "Discharge"], "answer": "A", "note": "v1-dup"},
    ]).encode("utf-8")
    r1 = c.post(
        "/api/exams/import",
        data={
            "category": "arab_board",
            "exam_part": "part2",
            "exam_year": "2016",
            "system_name": "auto",
            "bank": bank_label,
            "files": [(io.BytesIO(payload1), "Arab_Board_2016_reviewed.json")],
        },
        content_type="multipart/form-data",
        headers={"X-CSRFToken": csrf2},
    )
    assert r1.status_code == 200, r1.get_json()
    b1 = r1.get_json()
    assert b1["imported"] == 1
    assert b1["skipped"] == 1

    # Upload 2: re-upload same question on a different page (page 9) -> triggers bank_uid conflict fallback update
    payload2 = json.dumps([
        {"page": 9, "stem": "A 55yo man with acute chest pain and ST elevation in V1-V4.", "choices": ["PCI", "Discharge"], "answer": "A", "note": "v2-updated"},
    ]).encode("utf-8")
    r2 = c.post(
        "/api/exams/import",
        data={
            "category": "arab_board",
            "exam_part": "part2",
            "exam_year": "2016",
            "system_name": "auto",
            "bank": bank_label,
            "files": [(io.BytesIO(payload2), "Arab_Board_2016_reviewed.json")],
        },
        content_type="multipart/form-data",
        headers={"X-CSRFToken": csrf2},
    )
    assert r2.status_code == 200, r2.get_json()
    assert r2.get_json()["imported"] == 1

    # Cleanup
    with psycopg.connect(PG_TEST_URL, autocommit=True) as conn:
        conn.execute("SET search_path TO medref_private")
        conn.execute("DELETE FROM bank_items WHERE bank=%s", (bank_label,))
        conn.execute("DELETE FROM users WHERE email='admin.dup@medref.test'")


def test_p12_admin_delete_bank_and_year_with_rbac(monkeypatch):
    """Verify admin-only /api/admin/exams/delete-bank deletes banks and board years safely and blocks non-admins."""
    import io
    import json
    import re
    import psycopg
    from werkzeug.security import generate_password_hash
    import app as medref

    PG_TEST_URL = "postgresql://medref_test:medref_test_pw@127.0.0.1:5432/medref_drill_src"
    monkeypatch.setenv("DB_SSLMODE", "disable")
    monkeypatch.setenv("ADMIN_EMAIL", "admin.del@medref.test")
    monkeypatch.setenv("ADMIN_PASSWORD", "AdminDelPass!123")
    medref.close_db_pool()
    monkeypatch.setattr(medref, "DB_URI", PG_TEST_URL)
    medref.initialize_database()

    with psycopg.connect(PG_TEST_URL, autocommit=True) as conn:
        conn.execute("SET search_path TO medref_private")
        conn.execute(
            "INSERT INTO users(email,password,admin,paid) VALUES(%s,%s,0,1) ON CONFLICT(email) DO NOTHING",
            ("user.del@medref.test", generate_password_hash("UserDelPass!123")),
        )

    def _login(email, pw):
        cl = medref.app.test_client()
        h1 = cl.get("/").get_data(as_text=True)
        c1 = re.search(r'name="csrf-token"\s+content="([^"]+)"', h1).group(1)
        assert cl.post("/api/auth", json={"action": "login", "email": email, "password": pw}, headers={"X-CSRFToken": c1}).status_code == 200
        h2 = cl.get("/").get_data(as_text=True)
        c2 = re.search(r'name="csrf-token"\s+content="([^"]+)"', h2).group(1)
        return cl, {"X-CSRFToken": c2}

    c_admin, h_admin = _login("admin.del@medref.test", "AdminDelPass!123")
    c_user, h_user = _login("user.del@medref.test", "UserDelPass!123")

    # Seed one Question Bank and one Arab Board Part 2 year
    q_payload = json.dumps([
        {"stem": "Delete test Q1 hypertension first-line drug?", "choices": ["ACEi", "Digoxin"], "answer": "A"},
    ]).encode("utf-8")
    assert c_admin.post(
        "/api/exams/import",
        data={"category": "bank", "bank": "TempBankToDelete", "files": [(io.BytesIO(q_payload), "b.json")]},
        content_type="multipart/form-data",
        headers=h_admin,
    ).status_code == 200
    assert c_admin.post(
        "/api/exams/import",
        data={"category": "arab_board", "exam_part": "part2", "exam_year": "2015", "bank": "TempArab2015", "files": [(io.BytesIO(q_payload), "a.json")]},
        content_type="multipart/form-data",
        headers=h_admin,
    ).status_code == 200

    # Non-admin must be blocked (403)
    assert c_user.post("/api/admin/exams/delete-bank", json={"category": "bank", "bank": "TempBankToDelete"}, headers=h_user).status_code == 403

    # Empty target must be rejected (400)
    assert c_admin.post("/api/admin/exams/delete-bank", json={"category": "bank"}, headers=h_admin).status_code == 400

    # Admin deletes Question Bank
    r_del_bank = c_admin.post("/api/admin/exams/delete-bank", json={"category": "bank", "bank": "TempBankToDelete"}, headers=h_admin)
    assert r_del_bank.status_code == 200, r_del_bank.get_json()
    assert r_del_bank.get_json()["deleted"] == 1

    # Admin deletes Arab Board Part 2 year 2015
    r_del_yr = c_admin.post("/api/admin/exams/delete-bank", json={"category": "arab_board", "exam_part": "part2", "exam_year": 2015}, headers=h_admin)
    assert r_del_yr.status_code == 200, r_del_yr.get_json()
    assert r_del_yr.get_json()["deleted"] == 1

    # Cleanup test users
    with psycopg.connect(PG_TEST_URL, autocommit=True) as conn:
        conn.execute("SET search_path TO medref_private")
        conn.execute("DELETE FROM users WHERE email IN ('admin.del@medref.test', 'user.del@medref.test')")


def test_p12_board_two_sessions_and_bank_chapters_flow(monkeypatch):
    """Verify two sessions per year in Board catalog/questions and auto-distributed Question Bank chapters."""
    import io
    import json
    import re
    import psycopg
    import app as medref

    PG_TEST_URL = "postgresql://medref_test:medref_test_pw@127.0.0.1:5432/medref_drill_src"
    monkeypatch.setenv("DB_SSLMODE", "disable")
    monkeypatch.setenv("ADMIN_EMAIL", "admin.sess@medref.test")
    monkeypatch.setenv("ADMIN_PASSWORD", "AdminSessPass!123")
    medref.close_db_pool()
    monkeypatch.setattr(medref, "DB_URI", PG_TEST_URL)
    medref.initialize_database()

    c = medref.app.test_client()
    h1 = c.get("/").get_data(as_text=True)
    for elem_id in ("qbankStepBankChapters", "qbBackFromChapters", "qbInlineSession", "impSession"):
        assert f'id="{elem_id}"' in h1, f"Missing {elem_id}"
    c1 = re.search(r'name="csrf-token"\s+content="([^"]+)"', h1).group(1)
    assert c.post("/api/auth", json={"action": "login", "email": "admin.sess@medref.test", "password": "AdminSessPass!123"}, headers={"X-CSRFToken": c1}).status_code == 200
    h2 = c.get("/").get_data(as_text=True)
    hdr = {"X-CSRFToken": re.search(r'name="csrf-token"\s+content="([^"]+)"', h2).group(1)}

    # 1. Upload Arab Board 2025 Session 1 and Session 2
    s1_json = json.dumps([{"stem": "2025 Session 1 STEMI ECG management?", "choices": ["PCI", "Wait"], "answer": "A"}]).encode("utf-8")
    s2_json = json.dumps([{"stem": "2025 Session 2 Nephrotic syndrome proteinuria?", "choices": ["Biopsy", "NSAIDs"], "answer": "A"}]).encode("utf-8")
    assert c.post("/api/exams/import", data={"category": "arab_board", "exam_part": "part2", "exam_year": "2025", "exam_session": "session1", "bank": "Arab2025S1Test", "files": [(io.BytesIO(s1_json), "s1.json")]}, content_type="multipart/form-data", headers=hdr).status_code == 200
    assert c.post("/api/exams/import", data={"category": "arab_board", "exam_part": "part2", "exam_year": "2025", "exam_session": "session2", "bank": "Arab2025S2Test", "files": [(io.BytesIO(s2_json), "s2.json")]}, content_type="multipart/form-data", headers=hdr).status_code == 200

    cat = c.get("/api/exams/catalog?category=arab_board&part=part2").get_json()
    yrs_2025 = [y for y in cat["years"] if y["year"] == 2025]
    sessions_2025 = {y.get("session", "") for y in yrs_2025}
    assert "session1" in sessions_2025 and "session2" in sessions_2025

    q_s1 = c.get("/api/exams/questions?category=arab_board&part=part2&year=2025&session=session1").get_json()
    q_s2 = c.get("/api/exams/questions?category=arab_board&part=part2&year=2025&session=session2").get_json()
    assert len(q_s1) >= 1 and len(q_s2) >= 1
    assert set(q_s1).isdisjoint(set(q_s2))

    # 2. Upload a full Question Bank file -> auto-distributes across chapters
    full_bank = json.dumps([
        {"stem": "Acute myocardial infarction with ST elevation troponin?", "choices": ["PCI", "Discharge"], "answer": "A"},
        {"stem": "Nephrotic syndrome heavy proteinuria low eGFR?", "choices": ["Biopsy", "NSAIDs"], "answer": "A"},
    ]).encode("utf-8")
    assert c.post("/api/exams/import", data={"category": "bank", "bank": "MKSAP_Full_Test", "system_name": "auto", "files": [(io.BytesIO(full_bank), "mksap.json")]}, content_type="multipart/form-data", headers=hdr).status_code == 200

    ch_resp = c.get("/api/exams/bank-chapters?category=bank&bank=MKSAP_Full_Test")
    assert ch_resp.status_code == 200
    ch_data = ch_resp.get_json()
    assert ch_data["total"] == 2
    chap_names = {ch["chapter"] for ch in ch_data["chapters"]}
    assert "Cardiology" in chap_names and "Nephrology" in chap_names

    cardio_ids = c.get("/api/exams/questions?category=bank&bank=MKSAP_Full_Test&chapter=Cardiology").get_json()
    assert len(cardio_ids) == 1

    # Cleanup
    with psycopg.connect(PG_TEST_URL, autocommit=True) as conn:
        conn.execute("SET search_path TO medref_private")
        conn.execute("DELETE FROM bank_items WHERE bank IN ('Arab2025S1Test', 'Arab2025S2Test', 'MKSAP_Full_Test')")
        conn.execute("DELETE FROM users WHERE email='admin.sess@medref.test'")


def test_p12_answer_key_variants_csv_and_harrison_auto_split(monkeypatch):
    """Verify Arab Board answer-key variants, CSV import, and on-the-fly auto-splitting of un-chaptered Harrison bank."""
    import io
    import json
    import re
    import psycopg
    import app as medref

    PG_TEST_URL = "postgresql://medref_test:medref_test_pw@127.0.0.1:5432/medref_drill_src"
    monkeypatch.setenv("DB_SSLMODE", "disable")
    monkeypatch.setenv("ADMIN_EMAIL", "admin.ans@medref.test")
    monkeypatch.setenv("ADMIN_PASSWORD", "AdminAnsPass!123")
    medref.close_db_pool()
    monkeypatch.setattr(medref, "DB_URI", PG_TEST_URL)
    medref.initialize_database()

    c = medref.app.test_client()
    h1 = c.get("/").get_data(as_text=True)
    assert "أبريل / مايو" not in h1 and "أكتوبر / نوفمبر" not in h1
    c1 = re.search(r'name="csrf-token"\s+content="([^"]+)"', h1).group(1)
    assert c.post("/api/auth", json={"action": "login", "email": "admin.ans@medref.test", "password": "AdminAnsPass!123"}, headers={"X-CSRFToken": c1}).status_code == 200
    h2 = c.get("/").get_data(as_text=True)
    hdr = {"X-CSRFToken": re.search(r'name="csrf-token"\s+content="([^"]+)"', h2).group(1)}

    # 1. Arab Board JSON with diverse answer key formats
    ans_json = json.dumps([
        {"stem": "Q1 STEMI treatment?", "choices": ["Aspirin", "Primary PCI", "Discharge"], "correct_answer": "B"},
        {"stem": "Q2 Atrial fibrillation rate control?", "choices": ["Beta blocker", "Atropine"], "answer": "Beta blocker"},
        {"stem": "Q3 DKA potassium < 3.5?", "choices": ["Insulin", "KCl first", "Bicarb"], "correct_option": "ب"},
        {"stem": "Q4 Dict choices test?", "options": [{"text": "Wrong", "is_correct": False}, {"text": "Right", "is_correct": True}]},
        {"stem": "Q5 Note fallback test?", "choices": ["Opt A", "Opt B", "Opt C"], "note": "Correct answer: C because of guidelines."},
    ]).encode("utf-8")
    r_imp = c.post(
        "/api/exams/import",
        data={"category": "arab_board", "exam_part": "part2", "exam_year": "2016", "bank": "ArabAnsTest2016", "files": [(io.BytesIO(ans_json), "arab.json")]},
        content_type="multipart/form-data",
        headers=hdr,
    )
    assert r_imp.status_code == 200, r_imp.get_json()
    assert r_imp.get_json()["imported"] == 5

    qids = c.get("/api/exams/questions?category=arab_board&part=part2&bank=ArabAnsTest2016").get_json()
    assert len(qids) == 5
    expected_correct = [1, 0, 1, 1, 2]
    for qid, exp in zip(qids, expected_correct):
        ans = c.post(f"/api/banks/item/{qid}", json={"index": exp}, headers=hdr).get_json()
        assert ans["correct"] == exp and ans["right"] is True

    # 2. CSV Question Bank upload -> auto-distributes across chapters
    csv_bytes = (
        "stem,choice_a,choice_b,correct,note\n"
        "Acute STEMI chest pain troponin elevated?,Primary PCI,Discharge,A,Cardio\n"
        "Nephrotic syndrome heavy proteinuria low eGFR?,Renal biopsy,NSAIDs,A,Nephro\n"
    ).encode("utf-8")
    r_csv = c.post(
        "/api/exams/import",
        data={"category": "bank", "bank": "HarrisonCSVTest", "files": [(io.BytesIO(csv_bytes), "harrison.csv")]},
        content_type="multipart/form-data",
        headers=hdr,
    )
    assert r_csv.status_code == 200, r_csv.get_json()
    ch_csv = c.get("/api/exams/bank-chapters?category=bank&bank=HarrisonCSVTest").get_json()
    assert {x["chapter"] for x in ch_csv["chapters"]} >= {"Cardiology", "Nephrology"}

    # 3. Already-uploaded un-chaptered Harrison bank (4 rows lumped in generic chapter "Harrison") auto-splits on GET
    with psycopg.connect(PG_TEST_URL, autocommit=True) as conn:
        conn.execute("SET search_path TO medref_private")
        rows = [
            (1, "Acute STEMI with elevated troponin ECG ST elevation", '["PCI","Wait"]', 0, "fp_h1"),
            (2, "Nephrotic syndrome proteinuria low eGFR glomerulonephritis", '["Biopsy","NSAID"]', 0, "fp_h2"),
            (3, "Asthma exacerbation wheezing bronchodilator COPD", '["Albuterol","None"]', 0, "fp_h3"),
            (4, "Diabetic ketoacidosis DKA hyperglycemia insulin thyroid", '["Fluids","Wait"]', 0, "fp_h4"),
        ]
        for pg, st, ch, corr, fp in rows:
            conn.execute(
                "INSERT INTO bank_items(bank,page,stem,choices,correct,note,norm,fingerprint,category,chapter,system_name,subject) "
                "VALUES('HarrisonLegacyTest',%s,%s,%s::jsonb,%s,'',%s,%s,'bank','Harrison','','Harrison') ON CONFLICT DO NOTHING",
                (pg, st, ch, corr, st.lower(), fp),
            )
    ch_leg = c.get("/api/exams/bank-chapters?category=bank&bank=HarrisonLegacyTest").get_json()
    assert ch_leg["total"] == 4
    assert len(ch_leg["chapters"]) >= 3

    # Cleanup
    with psycopg.connect(PG_TEST_URL, autocommit=True) as conn:
        conn.execute("SET search_path TO medref_private")
        conn.execute("DELETE FROM bank_items WHERE bank IN ('ArabAnsTest2016', 'HarrisonCSVTest', 'HarrisonLegacyTest')")
        conn.execute("DELETE FROM users WHERE email='admin.ans@medref.test'")





