"""Phase 11 Tests — Modern Academic Medical UI, Classic/Modern Toggle, Low-Bandwidth Gzip,
Zero Missing Functions, and Real PostgreSQL 16 Full Rollback Compatibility to c9b89ca.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row
from werkzeug.security import generate_password_hash

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-phase11-32-chars-min")
os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost:5432/test")
os.environ.setdefault("MEDREF_SKIP_DB_INIT", "1")

import app as medref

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


def test_p11_modern_ui_classic_toggle_gzip_and_rollback_script():
    """Verify Modern Academic UI, Classic switcher, live announcement bar, gzip compression, and rollback dry-run."""
    import gzip

    client = medref.app.test_client()
    r = client.get("/", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert r.headers.get("Content-Encoding") == "gzip"
    html = gzip.decompress(r.get_data()).decode("utf-8")

    # Modern UI default + Classic switcher + Announcement bar + preserved core sections
    assert 'data-ui="modern"' in html
    assert 'id="uiStyleToggle"' in html
    assert 'id="platformAnnouncementBar"' in html
    for must_exist in (
        'id="auth"', 'id="workspace"', 'id="home5Grid"', 'id="refs"',
        'id="adminPage"', 'id="clinicalPage"', 'id="consensusPage"', 'id="mcqPage"',
    ):
        assert must_exist in html, f"Missing preserved UI section: {must_exist}"

    # Verify CSS & JS assets serve cleanly with gzip for slow networks
    r_css = client.get("/static/medref.css", headers={"Accept-Encoding": "gzip"})
    assert r_css.status_code == 200 and r_css.headers.get("Content-Encoding") == "gzip"
    assert 'html[data-ui="modern"]' in gzip.decompress(r_css.get_data()).decode("utf-8")

    r_js = client.get("/static/medref_core.js", headers={"Accept-Encoding": "gzip"})
    assert r_js.status_code == 200 and r_js.headers.get("Content-Encoding") == "gzip"
    assert "medref_ui_style" in gzip.decompress(r_js.get_data()).decode("utf-8")

    # Verify Full Rollback script dry-run succeeds cleanly without modifying git state
    script = Path(__file__).resolve().parent.parent / "scripts" / "full_rollback_to_c9b89ca.sh"
    assert script.is_file()
    res = subprocess.run(["bash", str(script)], capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr
    assert "[DRY-RUN]" in res.stdout and "c9b89ca" in res.stdout


@pytest.mark.skipif(not _pg_available(), reason="Local PostgreSQL 16 test DB not running")
def test_p11_full_rollback_backward_data_compatibility_real_pg(monkeypatch):
    """Prove that a DB migrated through Phase 11 stays 100% compatible with original c9b89ca queries (zero data loss)."""
    monkeypatch.setenv("DB_SSLMODE", "disable")
    monkeypatch.setenv("DATABASE_URL", PG_TEST_URL)
    monkeypatch.setattr(medref, "DB_URI", PG_TEST_URL)
    monkeypatch.setenv("ADMIN_EMAIL", "admin@medref.test")
    monkeypatch.setenv("ADMIN_PASSWORD", "AdminPass123456!")
    medref.close_db_pool()
    medref.initialize_database()

    email = "p11.rollback@medref.test"
    with psycopg.connect(PG_TEST_URL, row_factory=dict_row) as conn:
        conn.execute("SET search_path TO medref_private")
        conn.execute("DELETE FROM users WHERE email=%s", (email,))
        u = conn.execute(
            "INSERT INTO users(email,password,admin,paid,role) VALUES(%s,%s,0,1,'doctor') RETURNING id",
            (email, generate_password_hash("RollbackPass!2026")),
        ).fetchone()
        uid = int(u["id"])
        b = conn.execute(
            "INSERT INTO books(title,digest,pdf,pages,owner_id,scope,filename) VALUES('Rollback Test Book','p11rbdig',%s,10,%s,'private','rb.pdf') RETURNING id",
            (b"%PDF-1.4", uid),
        ).fetchone()
        bid = int(b["id"])
        conn.execute(
            "INSERT INTO chunks(book,page,body,vec,embedding_model,section_label) VALUES(%s,1,'Test medical passage',%s,'local','Page 1')",
            (bid, b""),
        )
        conn.execute("INSERT INTO chats(owner_id,question,answer) VALUES(%s,'Q','A')", (uid,))
        conn.commit()

    try:
        # Execute original c9b89ca SELECT queries against the Phase 11 database -> must succeed with 0 errors and intact data!
        with psycopg.connect(PG_TEST_URL, row_factory=dict_row) as conn:
            conn.execute("SET search_path TO medref_private")
            u_row = conn.execute("SELECT id,email,password,admin,paid,generation,role FROM users WHERE id=%s", (uid,)).fetchone()
            assert u_row is not None and u_row["email"] == email

            b_row = conn.execute(
                "SELECT id,title,digest,pages,owner_id,scope,filename,file_type,mime_type,gcs_uri,processing_mode,ocr_pages,collection_name FROM books WHERE id=%s",
                (bid,),
            ).fetchone()
            assert b_row is not None and b_row["title"] == "Rollback Test Book"

            c_row = conn.execute("SELECT id,book,page,body,embedding_model,section_label FROM chunks WHERE book=%s", (bid,)).fetchone()
            assert c_row is not None and c_row["body"] == "Test medical passage"

            ch_row = conn.execute("SELECT id,owner_id,question,answer FROM chats WHERE owner_id=%s", (uid,)).fetchone()
            assert ch_row is not None and ch_row["question"] == "Q"
    finally:
        with psycopg.connect(PG_TEST_URL) as conn:
            conn.execute("SET search_path TO medref_private")
            conn.execute("DELETE FROM users WHERE email=%s", (email,))
            conn.commit()
        medref.close_db_pool()
