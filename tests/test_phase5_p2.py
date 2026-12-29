"""Phase 5 (P2) Verification Suite:
1. Separated frontend (templates/index.html, static/medref.css, static/medref_core.js) + dead file cleanup
2. Soft Delete Trash Bin & Restore + strict private/public privacy & permission isolation on real PostgreSQL 16
3. 4 Clinical Encyclopedias (UpToDate, AMBOSS, BMJ Best Practice, Lexidrug) via SQLite FTS5 & HF Private Dataset sync
4. External SQLite FTS5 textbook indexing (zero Supabase chunk bloat, exact page & citation preservation)
"""
from __future__ import annotations

import gzip
import json
import os
import sqlite3
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path

import pytest

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-p5-suite")
os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost:5432/test")
os.environ.setdefault("ADMIN_EMAIL", "admin@medref.test")
os.environ.setdefault("ADMIN_PASSWORD", "AdminPass123456!")
os.environ["MEDREF_SKIP_DB_INIT"] = "1"
os.environ.setdefault("AI_PROVIDER", "gemini")
os.environ.setdefault("GEMINI_API_KEY", "fake-gemini-key-for-tests")
os.environ.setdefault("EMBEDDING_PROVIDER", "local")
os.environ.setdefault("GCS_BUCKET", "")

import app as medref  # noqa: E402
from clinical_fts_engine import ClinicalEncyclopediaEngine, ExternalReferenceFTSIndex  # noqa: E402
from storage_backend import StorageBackend  # noqa: E402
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


def _build_sample_clinical_fts5_db(path: Path) -> Path:
    conn = sqlite3.connect(str(path))
    conn.execute(
        """CREATE VIRTUAL TABLE articles_fts USING fts5(
            source, title, section, page UNINDEXED, body,
            tokenize='unicode61 remove_diacritics 2'
        )"""
    )
    rows = [
        ("UpToDate", "Acute Decompensated Heart Failure", "Initial Therapy", 14,
         "Intravenous loop diuretics such as IV furosemide 40 mg are first-line therapy for acute volume overload in heart failure."),
        ("AMBOSS", "Diabetic Ketoacidosis (DKA)", "Management", 22,
         "Initial DKA treatment requires isotonic 0.9% NaCl fluid resuscitation, potassium replacement if K < 5.2 mEq/L, and continuous IV regular insulin."),
        ("BMJ Best Practice", "Community-Acquired Pneumonia", "Severity Assessment", 8,
         "CURB-65 score guides inpatient vs outpatient CAP management; amoxicillin plus macrolide covers typical and atypical pathogens."),
        ("Lexy Drug", "Vancomycin Dosing Monograph", "Renal Adjustment", 105,
         "Vancomycin loading dose is 20-35 mg/kg IV for serious MRSA infections with AUC/MIC target 400-600 and close serum creatinine monitoring."),
    ]
    conn.executemany(
        "INSERT INTO articles_fts(source,title,section,page,body) VALUES(?,?,?,?,?)",
        rows,
    )
    conn.commit()
    conn.close()
    return path


def test_p5_frontend_separation_dead_file_cleanup_and_asset_caching():
    """Items 1 & 2: Frontend extracted out of app.py; dead legacy files removed; assets cached & gzipped."""
    app_lines = len((REPO_ROOT / "app.py").read_text(encoding="utf-8").splitlines())
    assert app_lines < 4600, f"Expected lean app.py after frontend separation, got {app_lines} lines"
    assert (REPO_ROOT / "templates" / "index.html").is_file()
    assert (REPO_ROOT / "static" / "medref.css").is_file()
    assert (REPO_ROOT / "static" / "medref_core.js").is_file()
    # Dead legacy files removed
    assert not (REPO_ROOT / "static" / "app.js").exists()
    assert not (REPO_ROOT / "static" / "style.css").exists()

    c = medref.app.test_client()
    r_html = c.get("/", headers={"Accept-Encoding": "gzip"})
    assert r_html.status_code == 200
    assert r_html.headers.get("Content-Encoding") == "gzip"
    html_txt = gzip.decompress(r_html.data).decode("utf-8")
    assert f"/static/medref.css?v={medref._CSS_VERSION}" in html_txt
    assert f"/static/medref_core.js?v={medref._CORE_JS_VERSION}" in html_txt
    assert 'id="trashDetails"' in html_txt

    for asset_url in (
        f"/static/medref.css?v={medref._CSS_VERSION}",
        f"/static/medref_core.js?v={medref._CORE_JS_VERSION}",
    ):
        r = c.get(asset_url, headers={"Accept-Encoding": "gzip"})
        assert r.status_code == 200
        assert "immutable" in (r.headers.get("Cache-Control") or "")
        assert r.headers.get("Content-Encoding") == "gzip"


def test_p5_soft_delete_trash_restore_purge_and_strict_privacy_real_postgres(monkeypatch):
    """Items 3 & 7: Soft Delete Trash Bin, Restore, Purge, and strict user/admin privacy isolation on real PG 16."""
    if not _pg_available():
        pytest.skip("Local PostgreSQL 16 not available")

    monkeypatch.setenv("DB_SSLMODE", "disable")
    monkeypatch.setattr(medref, "DB_URI", LOCAL_PG_URL)
    monkeypatch.setattr(medref, "storage", StorageBackend(bucket_name=""))
    monkeypatch.setattr(medref, "external_fts", ExternalReferenceFTSIndex(index_path=""))
    monkeypatch.setattr(medref, "semantic_on", lambda tag: False)
    monkeypatch.setattr(medref, "sync_vectors", lambda conn, tag, book=None: 0)
    medref.close_db_pool()
    medref.app.config["WTF_CSRF_ENABLED"] = False
    medref.app.config["TESTING"] = True

    test_emails = ("p5.admin@medref.test", "p5.doca@medref.test", "p5.docb@medref.test")
    try:
        medref.initialize_database()
        with medref.db() as conn:
            conn.execute("DELETE FROM users WHERE email = ANY(%s)", (list(test_emails),))
            conn.execute(
                "INSERT INTO users(email,password,admin,paid,role) VALUES(%s,%s,1,1,'admin')",
                ("p5.admin@medref.test", medref.generate_password_hash("AdminPass123456!")),
            )
            conn.execute(
                "INSERT INTO users(email,password,admin,paid,role) VALUES(%s,%s,0,1,'doctor')",
                ("p5.doca@medref.test", medref.generate_password_hash("DocAPass123456!")),
            )
            conn.execute(
                "INSERT INTO users(email,password,admin,paid,role) VALUES(%s,%s,0,1,'doctor')",
                ("p5.docb@medref.test", medref.generate_password_hash("DocBPass123456!")),
            )

        def login(email, pw):
            cli = medref.app.test_client()
            assert cli.post("/api/auth", json={"email": email, "password": pw}).status_code == 200
            return cli

        c_adm = login("p5.admin@medref.test", "AdminPass123456!")
        c_a = login("p5.doca@medref.test", "DocAPass123456!")
        c_b = login("p5.docb@medref.test", "DocBPass123456!")

        # Admin uploads public doc; Doctor A uploads private doc
        pub_bytes = b"Phase 5 Public Guideline: Hyperkalemia IV calcium gluconate stabilizes cardiac membrane."
        priv_bytes = b"Phase 5 Private Notes A: Refractory status epilepticus IV midazolam infusion."
        r_pub = c_adm.post("/api/books", data={"title": "P5 Public", "scope": "public", "file": (BytesIO(pub_bytes), "p5_pub.txt")}, content_type="multipart/form-data")
        assert r_pub.status_code == 200
        pub_id = r_pub.get_json()["book_id"]

        r_priv = c_a.post("/api/books", data={"title": "P5 Private A", "scope": "private", "file": (BytesIO(priv_bytes), "p5_priv_a.txt")}, content_type="multipart/form-data")
        assert r_priv.status_code == 200
        priv_id = r_priv.get_json()["book_id"]

        # Doctor A cannot delete public doc (403); Doctor B cannot access/delete Doctor A's private doc (404)
        assert c_a.delete(f"/api/books/{pub_id}").status_code == 403
        assert c_b.get(f"/api/books/{priv_id}/original").status_code == 404
        assert c_b.delete(f"/api/books/{priv_id}").status_code == 404

        # Doctor A soft-deletes their private doc -> moves to Trash, hidden from active library & download
        r_del = c_a.delete(f"/api/books/{priv_id}")
        assert r_del.status_code == 200
        assert r_del.get_json()["trashed"] is True
        assert all(b["id"] != priv_id for b in c_a.get("/api/books").get_json())
        assert c_a.get(f"/api/books/{priv_id}/original").status_code == 404

        # Strict Trash privacy: Doctor A sees it; Doctor B AND Admin do NOT see Doctor A's private trash!
        assert any(t["id"] == priv_id for t in c_a.get("/api/books/trash").get_json())
        assert all(t["id"] != priv_id for t in c_b.get("/api/books/trash").get_json())
        assert all(t["id"] != priv_id for t in c_adm.get("/api/books/trash").get_json())

        # Doctor B and Admin cannot restore or purge Doctor A's private trashed file (403)
        assert c_b.post(f"/api/books/{priv_id}/restore", json={}).status_code == 403
        assert c_b.delete(f"/api/books/trash/{priv_id}").status_code == 403
        assert c_adm.post(f"/api/books/{priv_id}/restore", json={}).status_code == 403

        # Doctor A restores their file -> back in active library and downloadable!
        r_res = c_a.post(f"/api/books/{priv_id}/restore", json={})
        assert r_res.status_code == 200 and r_res.get_json()["restored"] is True
        assert any(b["id"] == priv_id for b in c_a.get("/api/books").get_json())
        assert c_a.get(f"/api/books/{priv_id}/original").data == priv_bytes

        # Trash again & permanently purge both test docs cleanly
        assert c_a.delete(f"/api/books/{priv_id}").status_code == 200
        assert c_a.delete(f"/api/books/trash/{priv_id}").status_code == 200
        assert all(t["id"] != priv_id for t in c_a.get("/api/books/trash").get_json())

        assert c_adm.delete(f"/api/books/{pub_id}?permanent=1").status_code == 200
        with medref.db() as conn:
            conn.execute("DELETE FROM users WHERE email = ANY(%s)", (list(test_emails),))
    finally:
        medref.close_db_pool()


def test_p5_four_clinical_encyclopedias_sqlite_fts5_hf_sync_and_ai_ask(monkeypatch, tmp_path):
    """Items 4 & 6: 4 Clinical Encyclopedias (UpToDate/AMBOSS/BMJ/Lexidrug) via SQLite FTS5 + HF sync + grounded AI citations."""
    raw_sqlite = _build_sample_clinical_fts5_db(tmp_path / "clinical_src.sqlite")
    gz_sqlite = tmp_path / "clinical_encyclopedias.sqlite.gz"
    gz_sqlite.write_bytes(gzip.compress(raw_sqlite.read_bytes()))

    download_calls: list[tuple[str, str]] = []

    def fake_hf_dl(repo_id: str, filename: str) -> str:
        download_calls.append((repo_id, filename))
        return str(gz_sqlite)

    engine = ClinicalEncyclopediaEngine(
        db_path="",
        hf_repo="Bashar2584/MedReferenceAI-ClinicalDB",
        hf_filename="clinical_encyclopedias.sqlite.gz",
        hf_token="hf_test_token",
        hf_download_fn=fake_hf_dl,
    )

    fake_db = ExtendedInMemoryDB()
    fake_db.seed_user("doc@medref.test", "DocPass123456!", role="doctor", paid=1)

    @contextmanager
    def _db():
        yield fake_db

    monkeypatch.setattr(medref, "db", _db)
    monkeypatch.setattr(medref, "clinical_db", engine)
    medref.app.config["WTF_CSRF_ENABLED"] = False
    medref.app.config["TESTING"] = True

    c = medref.app.test_client()
    assert c.post("/api/auth", json={"email": "doc@medref.test", "password": "DocPass123456!"}).status_code == 200

    # 1. Status verifies lazy HF Private Dataset sync + .gz unpack + all 4 sources counted cleanly
    r_st = c.get("/api/encyclopedias/status")
    assert r_st.status_code == 200
    st = r_st.get_json()
    assert st["available"] is True
    assert st["fts5_enabled"] is True
    assert st["total_articles"] == 4
    assert {s["id"]: s["count"] for s in st["sources"]} == {"uptodate": 1, "amboss": 1, "bmj": 1, "lexidrug": 1}
    assert len(download_calls) == 1  # Downloaded once & cached locally!

    # 2. Separate source search (Lexidrug only vs AMBOSS only) + injection-safe query
    r_lex = c.get("/api/encyclopedias/search?q=vancomycin+MRSA&source=lexidrug")
    assert r_lex.status_code == 200
    lex_res = r_lex.get_json()["results"]
    assert len(lex_res) == 1
    assert lex_res[0]["source_id"] == "lexidrug"
    assert lex_res[0]["page"] == 105

    r_inj = c.get('/api/encyclopedias/search?q="DKA" OR * (insulin):^&source=amboss')
    assert r_inj.status_code == 200
    assert r_inj.get_json()["results"][0]["source_id"] == "amboss"

    # 3. Grounded AI /api/ask directly over UpToDate with verbatim quote & exact page citation
    monkeypatch.setattr(
        medref,
        "generate",
        lambda p, pl, board=False, **kw: json.dumps({
            "claims": [{
                "text": "IV furosemide 40 mg is first-line for acute volume overload in heart failure.",
                "source": 1,
                "quote": "IV furosemide 40 mg are first-line therapy",
            }]
        }),
    )
    r_ask = c.post(
        "/api/ask",
        json={"book": "enc:uptodate", "question": "furosemide acute heart failure", "mode": "ask", "lang": "en"},
    )
    assert r_ask.status_code == 200
    ans = r_ask.get_json()
    assert ans["grounded"] is True
    assert ans["sources"][0]["page"] == 14
    assert "UpToDate" in ans["sources"][0]["section"]


def test_p5_external_fts5_offload_zero_supabase_chunks_exact_page_citations(monkeypatch, tmp_path):
    """Items 5 & 6: EXTERNAL_FTS_ONLY=1 stores 0 chunks in Supabase Postgres while keeping exact page citations."""
    if not _pg_available():
        pytest.skip("Local PostgreSQL 16 not available")

    ext_index = ExternalReferenceFTSIndex(index_path=tmp_path / "external_refs.fts5.sqlite")
    monkeypatch.setenv("DB_SSLMODE", "disable")
    monkeypatch.setenv("EXTERNAL_FTS_ONLY", "1")
    monkeypatch.setattr(medref, "DB_URI", LOCAL_PG_URL)
    monkeypatch.setattr(medref, "storage", StorageBackend(bucket_name=""))
    monkeypatch.setattr(medref, "external_fts", ext_index)
    monkeypatch.setattr(medref, "semantic_on", lambda tag: False)
    monkeypatch.setattr(medref, "sync_vectors", lambda conn, tag, book=None: 0)
    medref.close_db_pool()
    medref.app.config["WTF_CSRF_ENABLED"] = False
    medref.app.config["TESTING"] = True

    try:
        medref.initialize_database()
        with medref.db() as conn:
            conn.execute("DELETE FROM users WHERE email=%s", ("p5.fts@medref.test",))
            conn.execute(
                "INSERT INTO users(email,password,admin,paid,role) VALUES(%s,%s,1,1,'admin')",
                ("p5.fts@medref.test", medref.generate_password_hash("AdminPass123456!")),
            )
        c = medref.app.test_client()
        assert c.post("/api/auth", json={"email": "p5.fts@medref.test", "password": "AdminPass123456!"}).status_code == 200

        jsonl_body = "\n".join([
            json.dumps({"page": 77, "section": "Chapter 12: Sepsis", "text": "Septic shock resuscitation mandates 30 mL/kg IV crystalloid and norepinephrine as first-line vasopressor."}),
            json.dumps({"page": 78, "section": "Chapter 12: Sepsis", "text": "Target mean arterial pressure MAP >= 65 mmHg during vasopressor titration."}),
        ]).encode("utf-8")

        r_up = c.post(
            "/api/books",
            data={"title": "External FTS5 Sepsis Guide", "scope": "public", "file": (BytesIO(jsonl_body), "sepsis.jsonl")},
            content_type="multipart/form-data",
        )
        assert r_up.status_code == 200
        up_data = r_up.get_json()
        assert up_data["fts_backend"] == "external_sqlite_fts5"
        bid = up_data["book_id"]

        # Verify ZERO chunks stored in Supabase Postgres!
        with medref.db() as conn:
            pg_cnt = conn.execute("SELECT count(*) AS n FROM chunks WHERE book=%s", (bid,)).fetchone()["n"]
            assert pg_cnt == 0
        assert ext_index.stats()["chunks"] == 2

        # Verify /api/ask retrieves exact page 77 & section label from external SQLite FTS5!
        monkeypatch.setattr(
            medref,
            "generate",
            lambda p, pl, board=False, **kw: json.dumps({
                "claims": [{
                    "text": "Norepinephrine is the first-line vasopressor in septic shock.",
                    "source": 1,
                    "quote": "norepinephrine as first-line vasopressor",
                }]
            }),
        )
        r_ask = c.post("/api/ask", json={"book": str(bid), "question": "septic shock norepinephrine vasopressor", "mode": "ask", "lang": "en"})
        assert r_ask.status_code == 200
        ans = r_ask.get_json()
        assert ans["grounded"] is True
        assert ans["sources"][0]["page"] == 77
        assert "Chapter 12: Sepsis" in ans["sources"][0]["section"]

        # Permanent delete cleans external FTS5 index too
        assert c.delete(f"/api/books/{bid}?permanent=1").status_code == 200
        assert ext_index.stats()["chunks"] == 0
        with medref.db() as conn:
            conn.execute("DELETE FROM users WHERE email=%s", ("p5.fts@medref.test",))
    finally:
        medref.close_db_pool()
