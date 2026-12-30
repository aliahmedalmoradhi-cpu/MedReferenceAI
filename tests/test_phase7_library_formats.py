"""Phase 7 Tests — Universal 19+ Format Ingestion, Security Validation, Auto-Classification,
Library Search/Favorites/Chapters/Source Viewer, and Compressed External FTS5 Snapshot Persistence (EXTERNAL_FTS_ONLY=1).
"""
from __future__ import annotations

import gzip
import io
import json
import os
import sqlite3
import zipfile
from pathlib import Path

import docx as py_docx
import psycopg
import pymupdf as fitz
import pytest
from PIL import Image
from pptx import Presentation
from psycopg.rows import dict_row
from werkzeug.security import generate_password_hash

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-phase7-32-chars-min")
os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost:5432/test")
os.environ.setdefault("MEDREF_SKIP_DB_INIT", "1")

import app as medref
from clinical_fts_engine import ExternalReferenceFTSIndex
from document_processor import DocumentProcessingError, process_uploaded_file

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


def _make_pdf_bytes(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    out = doc.tobytes()
    doc.close()
    return out


def _make_docx_bytes(text: str) -> bytes:
    d = py_docx.Document()
    d.add_heading("Chapter 1: Cardiology", level=1)
    d.add_paragraph(text)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _make_pptx_bytes(title: str, body: str, note: str) -> bytes:
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = title
    slide.placeholders[1].text = body
    slide.notes_slide.notes_text_frame.text = note
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def _make_xlsx_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "xl/sharedStrings.xml",
            '<?xml version="1.0" encoding="UTF-8"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<si><t>Drug</t></si><si><t>Dose</t></si><si><t>Metformin</t></si><si><t>500 mg twice daily in T2DM</t></si></sst>",
        )
        zf.writestr(
            "xl/worksheets/sheet1.xml",
            '<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetData><row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
            '<row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2" t="s"><v>3</v></c></row></sheetData></worksheet>',
        )
    return buf.getvalue()


def _make_epub_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr(
            "OEBPS/ch01.xhtml",
            "<html><body><h1>Chapter 1: Hypertension</h1><script>evil()</script>"
            "<p>First-line therapy in CKD with albuminuria is an ACE inhibitor or ARB targeting BP below 130/80 mmHg.</p></body></html>",
        )
        zf.writestr(
            "OEBPS/ch02.xhtml",
            "<html><body><h1>Chapter 2: Heart Failure</h1>"
            "<p>HFrEF guideline-directed medical therapy includes ARNI/ACEi, beta-blocker, MRA, and SGLT2 inhibitor.</p></body></html>",
        )
    return buf.getvalue()


def _make_sqlite_bytes(tmp_path: Path, filename: str = "sample.sqlite") -> bytes:
    p = tmp_path / filename
    conn = sqlite3.connect(str(p))
    conn.execute("CREATE TABLE articles(id INTEGER PRIMARY KEY, source TEXT, title TEXT, content TEXT, page INTEGER)")
    conn.execute(
        "INSERT INTO articles(source, title, content, page) VALUES(?,?,?,?)",
        ("UpToDate", "Diabetic Ketoacidosis Management", "<p>DKA criteria include pH &lt; 7.3, HCO3 &lt; 18 mEq/L, and anion gap &gt; 12.</p>", 14),
    )
    conn.commit()
    conn.close()
    raw = p.read_bytes()
    p.unlink()
    return raw


def _make_image_bytes(fmt: str) -> bytes:
    img = Image.new("RGB", (64, 64), color=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def test_p7_all_19_native_formats_and_auto_classification(tmp_path):
    """Verify native processing, auto-classification, JSON MCQ preservation, and OCR-only-when-needed across all 19 formats."""
    ocr_calls = {"n": 0}

    def _mock_ocr(model, method, payload):
        ocr_calls["n"] += 1
        return {"candidates": [{"content": {"parts": [{"text": '{"text": "HbA1c: 8.4% (High). Fasting glucose 188 mg/dL."}'}]}}]}

    # 1. PDF (native text -> OCR NOT called!)
    pdf_doc = process_uploaded_file(
        _make_pdf_bytes("Harrison Internal Medicine: Hypertension management in chronic kidney disease requires ACE inhibitor."),
        "harrison_cardio.pdf",
        gemini_request=_mock_ocr,
        enable_ocr=True,
    )
    assert pdf_doc.file_type == "pdf" and pdf_doc.ocr_pages == 0 and ocr_calls["n"] == 0
    assert pdf_doc.content_kind == "reference"

    # 2. DOCX
    docx_doc = process_uploaded_file(
        _make_docx_bytes("Atrial fibrillation anticoagulation is guided by CHA2DS2-VASc score."),
        "cardiology_notes.docx",
    )
    assert docx_doc.file_type == "docx" and docx_doc.specialty == "Cardiology"

    # 3. DOC (legacy binary UTF-16LE, safe zero-macro extraction)
    doc_raw = b"\xd0\xcf\x11\xe0" + "Pulmonary embolism diagnosis uses Wells score and CT pulmonary angiography.".encode("utf-16le")
    doc_legacy = process_uploaded_file(doc_raw, "pulmo_legacy.doc")
    assert doc_legacy.file_type == "doc" and doc_legacy.specialty == "Pulmonology"

    # 4. JSON (Arab Board Question Bank -> preserves answers, explanations, sources!)
    mcq_json = json.dumps({
        "questions": [
            {
                "stem": "A 58-year-old man with T2DM and albuminuria has BP 152/94 mmHg. Best first-line drug?",
                "choices": ["Amlodipine", "Lisinopril", "Hydrochlorothiazide", "Atenolol"],
                "correct": 1,
                "explanation": "ACE inhibitors reduce intraglomerular pressure and slow diabetic nephropathy.",
                "source": "Harrison 21st ed, p.248",
                "page": 248,
            }
        ]
    }).encode("utf-8")
    json_doc = process_uploaded_file(mcq_json, "arab_board_nephro.json")
    assert json_doc.content_kind == "question_bank"
    assert len(json_doc.structured_questions) == 1
    assert json_doc.structured_questions[0]["correct"] == 1
    assert "Harrison" in json_doc.structured_questions[0]["source"]

    # 5 & 6. JSONL & JSONL.GZ
    jsonl_raw = (
        json.dumps({"title": "Sepsis Bundle", "text": "Administer broad-spectrum antibiotics within 1 hour of sepsis recognition.", "page": 11}) + "\n"
        + json.dumps({"title": "Septic Shock", "text": "Norepinephrine is the first-line vasopressor for septic shock.", "page": 12}) + "\n"
    ).encode("utf-8")
    assert process_uploaded_file(jsonl_raw, "sepsis.jsonl").pages >= 2
    assert process_uploaded_file(gzip.compress(jsonl_raw), "sepsis.jsonl.gz").pages >= 2

    # 7 & 8. SQLite & DB (auto-detected as encyclopedia, temp file cleaned)
    sq_raw = _make_sqlite_bytes(tmp_path)
    sq_doc = process_uploaded_file(sq_raw, "uptodate_sample.sqlite")
    db_doc = process_uploaded_file(sq_raw, "clinical_subset.db")
    assert sq_doc.content_kind == "encyclopedia" and sq_doc.specialty == "Endocrinology"
    assert db_doc.file_type == "sqlite" and "pH < 7.3" in db_doc.passages[0][2]

    # 9. TXT & 10. CSV
    txt_doc = process_uploaded_file(b"Acute kidney injury staging follows KDIGO serum creatinine and urine output criteria.", "nephro_aki.txt")
    assert txt_doc.specialty == "Nephrology"
    csv_raw = b"question,A,B,C,D,correct,explanation,source\nBest initial test for PE in unstable patient?,D-dimer,Bedside echo,V/Q scan,Spirometry,B,Unstable PE uses bedside echocardiography,UpToDate\n"
    csv_doc = process_uploaded_file(csv_raw, "mrcp_qbank.csv")
    assert csv_doc.content_kind == "question_bank" and len(csv_doc.structured_questions) == 1

    # 11. XLSX
    xlsx_doc = process_uploaded_file(_make_xlsx_bytes(), "pharma_doses.xlsx")
    assert xlsx_doc.file_type == "xlsx" and "Metformin" in xlsx_doc.passages[0][2]

    # 12. EPUB (chapters extracted & <script> stripped)
    epub_doc = process_uploaded_file(_make_epub_bytes(), "cardiology_textbook.epub")
    assert epub_doc.file_type == "epub" and len(epub_doc.chapters) == 2
    assert "evil()" not in " ".join(p[2] for p in epub_doc.passages)

    # 13. HTML (<script> stripped completely)
    html_raw = b"<html><body><h1>Stroke Protocol</h1><script>alert('xss')</script><p>Alteplase window is within 4.5 hours of ischemic stroke onset.</p></body></html>"
    html_doc = process_uploaded_file(html_raw, "neuro_stroke.html")
    assert html_doc.specialty == "Neurology" and "alert" not in html_doc.passages[0][2]

    # 14. XML
    xml_raw = b"<book><chapter><title>Cirrhosis</title><bodytext>Ascites SAAG >= 1.1 g/dL indicates portal hypertension in cirrhosis.</bodytext></chapter></book>"
    xml_doc = process_uploaded_file(xml_raw, "gi_cirrhosis.xml")
    assert xml_doc.file_type == "xml" and xml_doc.specialty == "Gastroenterology"

    # 15. PPTX
    pptx_doc = process_uploaded_file(
        _make_pptx_bytes("Acute Asthma", "First-line therapy: inhaled SABA and systemic corticosteroids.", "Check peak expiratory flow."),
        "asthma_lecture.pptx",
    )
    assert pptx_doc.file_type == "pptx" and "peak expiratory flow" in pptx_doc.passages[0][2]

    # 16 & 17. JPG & PNG (OCR called ONLY for images!)
    jpg_doc = process_uploaded_file(_make_image_bytes("JPEG"), "lab_report.jpg", gemini_request=_mock_ocr, enable_ocr=True)
    png_doc = process_uploaded_file(_make_image_bytes("PNG"), "lab_report.png", gemini_request=_mock_ocr, enable_ocr=True)
    assert jpg_doc.ocr_pages == 1 and png_doc.ocr_pages == 1 and ocr_calls["n"] == 2

    # 18. ZIP (multi-file archive)
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("notes.txt", "Warfarin reversal in major bleeding requires 4-factor PCC and IV vitamin K.")
    zip_doc = process_uploaded_file(zbuf.getvalue(), "hematology_pack.zip")
    assert zip_doc.file_type == "zip" and zip_doc.specialty == "Hematology"

    # 19. GZ (generic gzipped text & gzipped sqlite)
    gz_txt = process_uploaded_file(gzip.compress(b"Tuberculosis RIPE therapy includes rifampin, isoniazid, pyrazinamide, and ethambutol."), "tb_notes.txt.gz")
    assert gz_txt.specialty == "Infectious Disease"
    gz_sq = process_uploaded_file(gzip.compress(sq_raw), "clinical_backup.sqlite.gz")
    assert gz_sq.content_kind == "encyclopedia"


def test_p7_security_rejects_xxe_executables_path_traversal_and_corrupt_sqlite():
    """Verify strict integrity & security validation before importing any file (zero code execution)."""
    # 1. XML XXE / DTD rejection
    xxe = b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><doc>&xxe;</doc>'
    with pytest.raises(DocumentProcessingError):
        process_uploaded_file(xxe, "malicious.xml")

    # 2. ZIP path traversal rejection
    z_trav = io.BytesIO()
    with zipfile.ZipFile(z_trav, "w") as zf:
        zf.writestr("../escape.txt", "malicious")
    with pytest.raises(DocumentProcessingError):
        process_uploaded_file(z_trav.getvalue(), "traversal.zip")

    # 3. ZIP executable/script rejection
    z_exe = io.BytesIO()
    with zipfile.ZipFile(z_exe, "w") as zf:
        zf.writestr("run_me.sh", "#!/bin/sh\nrm -rf /")
    with pytest.raises(DocumentProcessingError):
        process_uploaded_file(z_exe.getvalue(), "script_inside.zip")

    # 4. Corrupt SQLite rejection
    with pytest.raises(DocumentProcessingError):
        process_uploaded_file(b"NOT_A_VALID_SQLITE_FILE_HEADER_0000", "broken.sqlite")


@pytest.mark.skipif(not _pg_available(), reason="Local PostgreSQL 16 test DB not running")
def test_p7_external_fts_only_restart_persistence_favorites_chapters_and_privacy_real_pg(tmp_path, monkeypatch):
    """Verify EXTERNAL_FTS_ONLY=1 survives restart via compressed snapshot + Library filters/favorites/chapters/source viewer & privacy."""
    fts_path = tmp_path / "ext_fts.sqlite"
    snap_path = tmp_path / "ext_fts_snapshot.sqlite.gz"

    monkeypatch.setenv("DB_SSLMODE", "disable")
    monkeypatch.setenv("DATABASE_URL", PG_TEST_URL)
    monkeypatch.setattr(medref, "DB_URI", PG_TEST_URL)
    monkeypatch.setenv("ADMIN_EMAIL", "admin@medref.test")
    monkeypatch.setenv("ADMIN_PASSWORD", "AdminPass123456!")
    monkeypatch.setenv("EXTERNAL_FTS_PATH", str(fts_path))
    monkeypatch.setenv("EXTERNAL_FTS_SNAPSHOT_PATH", str(snap_path))
    monkeypatch.setenv("EXTERNAL_FTS_ONLY", "1")
    monkeypatch.setattr(medref, "external_fts", ExternalReferenceFTSIndex(index_path=fts_path))
    monkeypatch.setattr(medref, "semantic_on", lambda tag: False)
    medref.close_db_pool()
    medref.app.config["WTF_CSRF_ENABLED"] = False
    medref.app.config["TESTING"] = True
    medref.initialize_database()

    doc_a = "p7.doca@medref.test"
    doc_b = "p7.docb@medref.test"
    pw = "Phase7Secure!2026"
    with psycopg.connect(PG_TEST_URL, row_factory=dict_row) as conn:
        conn.execute("SET search_path TO medref_private")
        conn.execute("DELETE FROM users WHERE email IN (%s, %s)", (doc_a, doc_b))
        conn.execute("INSERT INTO users(email,password,admin,paid,role) VALUES(%s,%s,0,1,'doctor')", (doc_a, generate_password_hash(pw)))
        conn.execute("INSERT INTO users(email,password,admin,paid,role) VALUES(%s,%s,0,1,'doctor')", (doc_b, generate_password_hash(pw)))
        conn.commit()

    try:
        ca = medref.app.test_client()
        cb = medref.app.test_client()
        assert ca.post("/api/auth", json={"email": doc_a, "password": pw}).status_code == 200
        assert cb.post("/api/auth", json={"email": doc_b, "password": pw}).status_code == 200

        # 1. Upload EPUB into Doctor A's private library with EXTERNAL_FTS_ONLY=1
        epub_bytes = _make_epub_bytes()
        r_up = ca.post(
            "/api/books",
            data={"file": (io.BytesIO(epub_bytes), "cardio_guide.epub"), "title": "Cardio Guide EPUB", "scope": "private"},
            content_type="multipart/form-data",
        )
        assert r_up.status_code == 200, r_up.get_data(as_text=True)
        up = r_up.get_json()
        book_id = up["book_id"]
        assert up["file_type"] == "epub"
        assert up["specialty"] == "Cardiology"
        assert up["chapters_count"] == 2

        # Duplicate upload rejected (409)
        r_dup = ca.post(
            "/api/books",
            data={"file": (io.BytesIO(epub_bytes), "cardio_guide.epub"), "title": "Cardio Guide EPUB", "scope": "private"},
            content_type="multipart/form-data",
        )
        assert r_dup.status_code == 409

        # Confirm 0 rows stored in Postgres `chunks` AND compressed .sqlite.gz snapshot exists
        with psycopg.connect(PG_TEST_URL, row_factory=dict_row) as conn:
            conn.execute("SET search_path TO medref_private")
            pg_chunks = conn.execute("SELECT count(*) AS n FROM chunks WHERE book=%s", (book_id,)).fetchone()["n"]
            assert pg_chunks == 0
        assert snap_path.is_file() and snap_path.stat().st_size > 0

        # 2. Simulate full container restart on ephemeral disk: wipe local SQLite FTS5 completely!
        fts_path.unlink()
        for side in (Path(f"{fts_path}-wal"), Path(f"{fts_path}-shm")):
            side.unlink(missing_ok=True)
        assert not fts_path.exists()

        # 3. Chapters & Source Viewer & Search self-hydrate automatically from compressed snapshot!
        ch_resp = ca.get(f"/api/books/{book_id}/chapters")
        assert ch_resp.status_code == 200
        chapters = ch_resp.get_json()["chapters"]
        assert len(chapters) == 2
        assert "Hypertension" in chapters[0]["label"]

        pass_resp = ca.get(f"/api/books/{book_id}/passage?page=1")
        assert pass_resp.status_code == 200
        passages = pass_resp.get_json()["passages"]
        assert len(passages) >= 1 and "ACE inhibitor" in passages[0]["body"]

        # 4. Favorites & Library Search/Filter + strict Privacy Isolation (Doctor B blocked -> 404)
        assert ca.post(f"/api/books/{book_id}/favorite").status_code == 200
        fav_list = ca.get("/api/books?favorites=1&specialty=Cardiology&q=Cardio").get_json()
        assert len(fav_list) == 1 and fav_list[0]["id"] == book_id and fav_list[0]["is_favorite"] is True

        assert cb.get(f"/api/books/{book_id}/chapters").status_code == 404
        assert cb.get(f"/api/books/{book_id}/passage?page=1").status_code == 404
        assert cb.post(f"/api/books/{book_id}/favorite").status_code == 404
    finally:
        with psycopg.connect(PG_TEST_URL) as conn:
            conn.execute("SET search_path TO medref_private")
            conn.execute("DELETE FROM users WHERE email IN (%s, %s)", (doc_a, doc_b))
            conn.commit()
        medref.close_db_pool()
