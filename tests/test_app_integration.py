"""End-to-end Flask API tests for roles, isolated libraries, multi-format OCR uploads, High-Accuracy RAG, and GCS."""
from __future__ import annotations

import json
import os
import re
from contextlib import contextmanager
from io import BytesIO

import pymupdf as fitz
import pytest
from docx import Document
from PIL import Image
from werkzeug.security import generate_password_hash

# Ensure safe import without contacting an external database during unit tests.
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-medref-pytest-0123456789")
os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost:5432/test")
os.environ.setdefault("ADMIN_EMAIL", "admin@medref.test")
os.environ.setdefault("ADMIN_PASSWORD", "AdminPassword123!")
os.environ["MEDREF_SKIP_DB_INIT"] = "1"

import app as medref  # noqa: E402
from storage_backend import StorageBackend  # noqa: E402


class FakeUniqueViolation(Exception):
    pass


class FakeResult:
    def __init__(self, rows=None, rowcount=None):
        self._rows = list(rows or [])
        self.rowcount = len(self._rows) if rowcount is None else rowcount

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)

    def __iter__(self):
        return iter(self._rows)


class FakeCopyWriter:
    def __init__(self, store: "InMemoryDB"):
        self.store = store

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def write_row(self, row):
        book_id, page, body, vec, model, section_label = row
        self.store._seq["chunks"] += 1
        self.store.chunks.append(
            {
                "id": self.store._seq["chunks"],
                "book": book_id,
                "page": page,
                "body": body,
                "vec": vec,
                "embedding_model": model,
                "section_label": section_label,
            }
        )


class FakeCursor:
    def __init__(self, store: "InMemoryDB"):
        self.store = store

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def copy(self, sql_text):
        return FakeCopyWriter(self.store)


class InMemoryDB:
    """Minimal in-memory stand-in for PostgreSQL queries exercised by app.py."""

    def __init__(self):
        self._seq = {"users": 0, "books": 0, "chunks": 0, "chats": 0}
        self.users: list[dict] = []
        self.books: list[dict] = []
        self.chunks: list[dict] = []
        self.chats: list[dict] = []
        self.usage: dict[tuple[int, str], int] = {}
        self.auth_attempts: dict[str, dict] = {}
        self.settings: dict[str, str] = {}

    def seed_user(self, email: str, password: str, *, role: str = "doctor", paid: int = 0) -> dict:
        self._seq["users"] += 1
        row = {
            "id": self._seq["users"],
            "email": email.lower(),
            "password": generate_password_hash(password),
            "admin": 1 if role == "admin" else 0,
            "paid": paid,
            "generation": 0,
            "role": role,
        }
        self.users.append(row)
        return row

    def cursor(self):
        return FakeCursor(self)

    def execute(self, query: str, params=()):
        q = " ".join(query.split())
        q_low = q.lower()

        if q_low == "select 1":
            return FakeResult([{"?column?": 1}])
        if q_low.startswith("set local search_path"):
            return FakeResult()

        # App settings
        if "select value from app_settings where key=%s" in q_low:
            (key,) = params
            if key in self.settings:
                return FakeResult([{"value": self.settings[key]}])
            return FakeResult([])
        if q_low.startswith("insert into app_settings(key,value)"):
            key, val = params
            self.settings[key] = val
            return FakeResult()

        # Users
        if "from users where id=%s and generation=%s" in q_low:
            uid, gen = params
            rows = [u for u in self.users if u["id"] == uid and u["generation"] == gen]
            return FakeResult(rows)
        if "from users where email=%s" in q_low:
            (email,) = params
            return FakeResult([u for u in self.users if u["email"] == email])
        if "from users where id=%s" in q_low:
            (uid,) = params
            return FakeResult([u for u in self.users if u["id"] == uid])
        if "select count(*) as n from users where admin=1 or role='admin'" in q_low:
            n = sum(1 for u in self.users if u["admin"] == 1 or u["role"] == "admin")
            return FakeResult([{"n": n}])
        if "from users order by id" in q_low:
            return FakeResult(sorted(self.users, key=lambda u: u["id"]))
        if q_low.startswith("insert into users(email,password,role)"):
            email, pw_hash, role = params
            if any(u["email"] == email for u in self.users):
                raise medref.psycopg.errors.UniqueViolation("duplicate email")
            self._seq["users"] += 1
            self.users.append(
                {
                    "id": self._seq["users"],
                    "email": email,
                    "password": pw_hash,
                    "admin": 1 if role == "admin" else 0,
                    "paid": 0,
                    "generation": 0,
                    "role": role,
                }
            )
            return FakeResult([{"id": self._seq["users"]}])
        if q_low.startswith("insert into users(email,password,admin,paid,role)"):
            email, pw_hash, admin_flag, paid, role = params
            if any(u["email"] == email for u in self.users):
                raise medref.psycopg.errors.UniqueViolation("duplicate email")
            self._seq["users"] += 1
            self.users.append(
                {
                    "id": self._seq["users"],
                    "email": email,
                    "password": pw_hash,
                    "admin": admin_flag,
                    "paid": paid,
                    "generation": 0,
                    "role": role,
                }
            )
            return FakeResult([{"id": self._seq["users"]}])
        if q_low.startswith("update users set role=%s, admin=%s, paid=%s where id=%s"):
            role, admin_flag, paid, uid = params
            for u in self.users:
                if u["id"] == uid:
                    u["role"] = role
                    u["admin"] = admin_flag
                    u["paid"] = paid
            return FakeResult(rowcount=1)

        # Auth attempts
        if q_low.startswith("delete from auth_attempts where until<=%s"):
            (now,) = params
            self.auth_attempts = {k: v for k, v in self.auth_attempts.items() if v["until"] > now}
            return FakeResult()
        if q_low.startswith("select n,until from auth_attempts where bucket=%s"):
            (bucket,) = params
            row = self.auth_attempts.get(bucket)
            return FakeResult([row] if row else [])
        if q_low.startswith("insert into auth_attempts"):
            bucket, until = params
            cur = self.auth_attempts.get(bucket, {"n": 0, "until": until})
            self.auth_attempts[bucket] = {"n": cur["n"] + 1, "until": until}
            return FakeResult()
        if q_low.startswith("delete from auth_attempts where bucket=%s"):
            (bucket,) = params
            self.auth_attempts.pop(bucket, None)
            return FakeResult()

        # Books
        if "from books where scope=%s and coalesce(owner_id,0)=%s and digest=%s" in q_low:
            scope, owner_key, digest = params
            rows = [
                {"id": b["id"]}
                for b in self.books
                if b["scope"] == scope and (b["owner_id"] or 0) == owner_key and b["digest"] == digest
            ]
            return FakeResult(rows)
        if q_low.startswith("insert into books("):
            (
                title,
                digest,
                pdf,
                pages,
                owner_id,
                scope,
                filename,
                file_type,
                mime_type,
                gcs_uri,
                processing_mode,
                ocr_pages,
            ) = params
            owner_key = owner_id or 0
            if any(
                b["scope"] == scope and (b["owner_id"] or 0) == owner_key and b["digest"] == digest
                for b in self.books
            ):
                return FakeResult([])
            self._seq["books"] += 1
            self.books.append(
                {
                    "id": self._seq["books"],
                    "title": title,
                    "digest": digest,
                    "pdf": pdf,
                    "pages": pages,
                    "owner_id": owner_id,
                    "scope": scope,
                    "filename": filename,
                    "file_type": file_type,
                    "mime_type": mime_type,
                    "gcs_uri": gcs_uri,
                    "processing_mode": processing_mode,
                    "ocr_pages": ocr_pages,
                }
            )
            return FakeResult([{"id": self._seq["books"]}])
        if "from books where id=%s and ((coalesce(scope,'public')='public' and owner_id is null) or (scope='private' and owner_id=%s))" in q_low:
            bid, uid = params
            rows = [
                dict(b)
                for b in self.books
                if b["id"] == bid
                and ((b["scope"] == "public" and b["owner_id"] is None) or (b["scope"] == "private" and b["owner_id"] == uid))
            ]
            return FakeResult(rows)
        if "select count(*) as n from books where scope='private' and owner_id=%s" in q_low:
            (uid,) = params
            n = sum(1 for b in self.books if b["scope"] == "private" and b["owner_id"] == uid)
            return FakeResult([{"n": n}])
        if "from bank_items group by bank" in q_low:
            return FakeResult([])
        if "from books where coalesce(scope,'public')='public' and owner_id is null" in q_low:
            rows = [dict(b) for b in self.books if b["scope"] == "public" and b["owner_id"] is None]
            return FakeResult(sorted(rows, key=lambda r: r["title"].lower()))
        if "from books where scope='private' and owner_id=%s" in q_low:
            (uid,) = params
            rows = [dict(b) for b in self.books if b["scope"] == "private" and b["owner_id"] == uid]
            return FakeResult(sorted(rows, key=lambda r: r["title"].lower()))
        if "from books where (coalesce(scope,'public')='public' and owner_id is null) or (scope='private' and owner_id=%s)" in q_low:
            (uid,) = params
            rows = [
                dict(b)
                for b in self.books
                if (b["scope"] == "public" and b["owner_id"] is None) or (b["scope"] == "private" and b["owner_id"] == uid)
            ]
            return FakeResult(sorted(rows, key=lambda r: (r["scope"] != "private", r["title"].lower())))
        if q_low.startswith("delete from chunks where book=%s"):
            (bid,) = params
            self.chunks = [c for c in self.chunks if c["book"] != bid]
            return FakeResult()
        if q_low.startswith("delete from books where id=%s"):
            (bid,) = params
            before = len(self.books)
            self.books = [b for b in self.books if b["id"] != bid]
            return FakeResult(rowcount=before - len(self.books))

        # Chunks retrieval
        if "from chunks where book=%s and page between %s and %s" in q_low:
            if "to_tsquery" in q_low:
                ts_query, bid, lo, hi, _ = params
                tokens = set(re.findall(r"[^\W_]+", ts_query.lower()))
                matched = []
                for c in self.chunks:
                    if c["book"] == bid and lo <= c["page"] <= hi:
                        body_words = set(medref.words(c["body"]))
                        overlap = len(tokens & body_words)
                        if overlap > 0:
                            matched.append({**c, "rank": float(overlap)})
                matched.sort(key=lambda r: (-r["rank"], r["id"]))
                return FakeResult(matched)
            bid, lo, hi = params
            rows = [dict(c) for c in self.chunks if c["book"] == bid and lo <= c["page"] <= hi]
            rows.sort(key=lambda r: (r["page"], r["id"]))
            return FakeResult(rows)
        if "from chunks where book=%s and page=any(%s)" in q_low:
            bid, pages = params
            rows = [dict(c) for c in self.chunks if c["book"] == bid and c["page"] in set(pages)]
            rows.sort(key=lambda r: (r["page"], r["id"]))
            return FakeResult(rows)

        # Usage & Chats
        if q_low.startswith("insert into usage"):
            uid, day, quota = params
            cur = self.usage.get((uid, day), 0)
            if cur >= quota:
                return FakeResult([])
            self.usage[(uid, day)] = cur + 1
            return FakeResult([{"n": cur + 1}])
        if q_low.startswith("update usage set n=greatest"):
            uid, day = params
            self.usage[(uid, day)] = max(0, self.usage.get((uid, day), 0) - 1)
            return FakeResult()
        if q_low.startswith("insert into chats"):
            uid, question, answer = params
            self._seq["chats"] += 1
            self.chats.append({"id": self._seq["chats"], "owner_id": uid, "question": question, "answer": answer})
            return FakeResult([{"id": self._seq["chats"]}])
        if "from chats where id=%s and owner_id=%s" in q_low:
            cid, uid = params
            rows = [dict(c) for c in self.chats if c["id"] == cid and c["owner_id"] == uid]
            return FakeResult(rows)
        if "from chats where owner_id=%s" in q_low:
            (uid,) = params
            rows = [dict(c) for c in reversed(self.chats) if c["owner_id"] == uid]
            return FakeResult(rows)

        raise AssertionError(f"Unhandled SQL in FakeDB: {q}")


@pytest.fixture()
def env(monkeypatch):
    fake_db = InMemoryDB()
    admin = fake_db.seed_user("admin@medref.test", "AdminPassword123!", role="admin", paid=1)
    doc_a = fake_db.seed_user("doctor.a@medref.test", "DoctorAPass123!", role="doctor", paid=1)
    doc_b = fake_db.seed_user("doctor.b@medref.test", "DoctorBPass123!", role="researcher", paid=1)

    @contextmanager
    def _db():
        yield fake_db

    monkeypatch.setattr(medref, "db", _db)
    monkeypatch.setattr(medref, "storage", StorageBackend(bucket_name=""))
    medref.app.config["WTF_CSRF_ENABLED"] = False
    medref.app.config["TESTING"] = True

    def login_client(email: str, password: str):
        client = medref.app.test_client()
        resp = client.post("/api/auth", json={"email": email, "password": password, "register": False})
        assert resp.status_code == 200, resp.get_json()
        return client

    return {
        "db": fake_db,
        "admin": admin,
        "doc_a": doc_a,
        "doc_b": doc_b,
        "login": login_client,
    }


def _sample_pdf(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    raw = doc.tobytes()
    doc.close()
    return raw


def _sample_png() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (320, 180), color=(255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


def _sample_docx(text: str) -> bytes:
    doc = Document()
    doc.add_heading("Hypertension Guidelines", level=1)
    doc.add_paragraph(text)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_roles_and_admin_user_management(env, monkeypatch):
    admin_client = env["login"]("admin@medref.test", "AdminPassword123!")
    doc_client = env["login"]("doctor.a@medref.test", "DoctorAPass123!")

    # Non-admins cannot access user management
    assert doc_client.get("/api/admin/users").status_code == 403

    # /api/me returns explicit role
    assert doc_client.get("/api/me").get_json()["user"]["role"] == "doctor"
    assert admin_client.get("/api/me").get_json()["user"]["role"] == "admin"

    # Admin creates a researcher account and updates role
    created = admin_client.post(
        "/api/admin/users",
        json={"email": "new.res@medref.test", "password": "ResearchPass123!", "role": "researcher", "paid": True},
    )
    assert created.status_code == 201
    new_id = created.get_json()["id"]
    assert created.get_json()["role"] == "researcher"

    patched = admin_client.patch(f"/api/admin/users/{new_id}", json={"role": "doctor"})
    assert patched.status_code == 200
    assert patched.get_json()["role"] == "doctor"

    # Admin cannot self-demote
    self_demote = admin_client.patch(f"/api/admin/users/{env['admin']['id']}", json={"role": "doctor"})
    assert self_demote.status_code == 400

    # Registration supports doctor/researcher only (never admin)
    monkeypatch.setenv("ALLOW_REGISTRATION", "1")
    anon = medref.app.test_client()
    bad_reg = anon.post(
        "/api/auth",
        json={"email": "wannabe@medref.test", "password": "StrongPassword123!", "role": "admin", "register": True},
    )
    assert bad_reg.status_code == 400
    ok_reg = anon.post(
        "/api/auth",
        json={"email": "clinician@medref.test", "password": "StrongPassword123!", "role": "researcher", "register": True},
    )
    assert ok_reg.status_code == 200
    assert ok_reg.get_json()["role"] == "researcher"


def test_multi_format_uploads_and_strict_private_public_isolation(env, monkeypatch):
    monkeypatch.setattr(
        medref,
        "gemini_request",
        lambda model, method, payload: {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": json.dumps(
                                    {
                                        "text": "Lab Report Image: Serum creatinine is 2.4 mg/dL indicating acute kidney injury stage 2."
                                    }
                                )
                            }
                        ]
                    }
                }
            ]
        },
    )

    admin_c = env["login"]("admin@medref.test", "AdminPassword123!")
    doc_a = env["login"]("doctor.a@medref.test", "DoctorAPass123!")
    doc_b = env["login"]("doctor.b@medref.test", "DoctorBPass123!")

    # Admin uploads a public PDF textbook
    pub_resp = admin_c.post(
        "/api/books",
        data={
            "title": "Public Internal Medicine Guide",
            "scope": "public",
            "file": (
                BytesIO(_sample_pdf("Atrial fibrillation increases ischemic stroke risk and requires anticoagulation assessment using CHA2DS2-VASc.")),
                "internal_med.pdf",
            ),
        },
        content_type="multipart/form-data",
    )
    assert pub_resp.status_code == 200, pub_resp.get_json()
    pub_id = pub_resp.get_json()["book_id"]
    assert pub_resp.get_json()["scope"] == "public"

    # Doctor A cannot upload to public library
    forbidden_pub = doc_a.post(
        "/api/books",
        data={
            "title": "Not Allowed Public",
            "scope": "public",
            "file": (BytesIO(b"Clinical text note with sufficient characters for indexing."), "note.txt"),
        },
        content_type="multipart/form-data",
    )
    assert forbidden_pub.status_code == 403

    # Doctor A uploads a PNG medical report (OCR), a DOCX file, and a TXT note to private library
    png_resp = doc_a.post(
        "/api/books",
        data={"file": (BytesIO(_sample_png()), "aki_lab.png")},
        content_type="multipart/form-data",
    )
    assert png_resp.status_code == 200, png_resp.get_json()
    png_data = png_resp.get_json()
    assert png_data["scope"] == "private"
    assert png_data["file_type"] == "image"
    assert png_data["ocr_pages"] == 1
    doc_a_png_id = png_data["book_id"]

    docx_resp = doc_a.post(
        "/api/books",
        data={
            "title": "My Hypertension Protocol",
            "file": (
                BytesIO(_sample_docx("First-line antihypertensive agents include thiazide diuretics, calcium channel blockers, and ACE inhibitors.")),
                "htn_protocol.docx",
            ),
        },
        content_type="multipart/form-data",
    )
    assert docx_resp.status_code == 200
    assert docx_resp.get_json()["file_type"] == "docx"

    # Doctor B uploads the EXACT SAME TXT file as Doctor A without conflict
    same_txt = b"Iron deficiency anaemia shows microcytic hypochromic red blood cells and low serum ferritin levels."
    r_a = doc_a.post(
        "/api/books",
        data={"file": (BytesIO(same_txt), "iron_note.txt")},
        content_type="multipart/form-data",
    )
    r_b = doc_b.post(
        "/api/books",
        data={"file": (BytesIO(same_txt), "iron_note.txt")},
        content_type="multipart/form-data",
    )
    assert r_a.status_code == 200
    assert r_b.status_code == 200

    # Verify strict visibility isolation
    a_ids = {b["id"] for b in doc_a.get("/api/books").get_json()}
    b_ids = {b["id"] for b in doc_b.get("/api/books").get_json()}
    admin_ids = {b["id"] for b in admin_c.get("/api/books").get_json()}

    assert pub_id in a_ids and pub_id in b_ids and pub_id in admin_ids
    assert doc_a_png_id in a_ids
    assert doc_a_png_id not in b_ids
    assert doc_a_png_id not in admin_ids  # Even admins cannot see another user's private library!

    # Doctor B cannot download, delete, or query Doctor A's private file
    assert doc_b.get(f"/api/books/{doc_a_png_id}/original").status_code == 404
    assert doc_b.delete(f"/api/books/{doc_a_png_id}").status_code == 404
    assert doc_b.post("/api/ask", json={"question": "creatinine", "book": doc_a_png_id, "lang": "en"}).status_code == 404

    # Doctor A CAN download own private file, but CANNOT delete or download public book
    dl_own = doc_a.get(f"/api/books/{doc_a_png_id}/original")
    assert dl_own.status_code == 200
    assert dl_own.mimetype == "image/png"
    assert doc_a.get(f"/api/books/{pub_id}/original").status_code == 403
    assert doc_a.delete(f"/api/books/{pub_id}").status_code == 403

    # Doctor A can delete own private file
    assert doc_a.delete(f"/api/books/{doc_a_png_id}").status_code == 200


def test_high_accuracy_rag_citations_and_no_evidence_warning(env, monkeypatch):
    doc_a = env["login"]("doctor.a@medref.test", "DoctorAPass123!")
    quote_sentence = "Intravenous hydrocortisone 100 mg four times daily is first-line treatment for acute severe ulcerative colitis."
    up = doc_a.post(
        "/api/books",
        data={
            "title": "GI Emergency Notes",
            "file": (BytesIO(quote_sentence.encode("utf-8")), "asuc_notes.txt"),
        },
        content_type="multipart/form-data",
    )
    assert up.status_code == 200
    book_id = up.get_json()["book_id"]

    # Case 1: Grounded response with exact file name + page/section citation
    monkeypatch.setattr(
        medref,
        "generate",
        lambda prompt, payload, board=False: json.dumps(
            {
                "claims": [
                    {
                        "text": "العلاج الأولي لالتهاب القولون التقرحي الحاد الشديد هو الهيدروكورتيزون الوريدي 100 ملغ أربع مرات يومياً.",
                        "source": 1,
                        "quote": quote_sentence,
                    }
                ]
            }
        ),
    )
    grounded = doc_a.post(
        "/api/ask",
        json={"question": "ما علاج التهاب القولون التقرحي الحاد الشديد؟", "book": book_id, "lang": "ar", "mode": "ask"},
    )
    assert grounded.status_code == 200
    body = grounded.get_json()
    assert body["grounded"] is True
    assert body["evidence_status"] == "quotes-verified"
    assert body["warning"] == ""
    assert len(body["sources"]) == 1
    src = body["sources"][0]
    assert src["filename"] == "asuc_notes.txt"
    assert src["page"] == 1
    assert "Segment 1" in src["section"]
    assert "asuc_notes.txt" in body["answer"]
    assert "Segment 1" in body["answer"]

    # Case 2: Unverified / missing evidence triggers explicit warning and grounded=False
    monkeypatch.setattr(
        medref,
        "generate",
        lambda prompt, payload, board=False: json.dumps({"claims": []}),
    )
    missing = doc_a.post(
        "/api/ask",
        json={"question": "What is the treatment for Ebola virus disease?", "book": book_id, "lang": "ar", "mode": "ask"},
    )
    assert missing.status_code == 200
    mbody = missing.get_json()
    assert mbody["grounded"] is False
    assert mbody["evidence_status"] == "insufficient"
    assert mbody["sources"] == []
    assert "تنبيه:" in mbody["warning"]

    # Case 3: Hallucinated quote rejected strictly -> grounded=False + explicit warning
    monkeypatch.setattr(
        medref,
        "generate",
        lambda prompt, payload, board=False: json.dumps(
            {
                "claims": [
                    {
                        "text": "Hallucinated unsupported claim.",
                        "source": 1,
                        "quote": "This fabricated quote does not exist anywhere in the source text.",
                    }
                ]
            }
        ),
    )
    hallucinated = doc_a.post(
        "/api/ask",
        json={"question": "acute severe ulcerative colitis", "book": book_id, "lang": "en", "mode": "ask"},
    )
    hbody = hallucinated.get_json()
    assert hbody["grounded"] is False
    assert hbody["sources"] == []
    assert "Warning:" in hbody["warning"]


def test_gcs_storage_integration_and_healthz(env, monkeypatch):
    from tests.test_storage_backend import FakeGCSClient

    fake_gcs = FakeGCSClient()
    monkeypatch.setattr(
        medref,
        "storage",
        StorageBackend(bucket_name="medref-cloud-bucket", prefix="prod", client_factory=lambda: fake_gcs),
    )

    doc_a = env["login"]("doctor.a@medref.test", "DoctorAPass123!")
    payload_bytes = b"Pulmonary embolism diagnosis relies on Wells score, D-dimer testing, and CT pulmonary angiography."
    up = doc_a.post(
        "/api/books",
        data={"file": (BytesIO(payload_bytes), "pe_summary.txt")},
        content_type="multipart/form-data",
    )
    assert up.status_code == 200
    info = up.get_json()
    assert info["storage_backend"] == "gcs"
    book_id = info["book_id"]

    # Verify DB stored empty bytes and GCS holds the real object
    stored_book = next(b for b in env["db"].books if b["id"] == book_id)
    assert stored_book["pdf"] == b""
    assert stored_book["gcs_uri"].startswith("gs://medref-cloud-bucket/prod/private/user-")

    # Downloading serves exact bytes from GCS
    dl = doc_a.get(f"/api/books/{book_id}/original")
    assert dl.status_code == 200
    assert dl.data == payload_bytes

    # Healthz reports GCS enabled & v0.7.0
    health = doc_a.get("/healthz").get_json()
    assert health["status"] == "ok"
    assert health["storage"] == "gcs"
    assert health["gcs_enabled"] is True

    # Deleting removes GCS object too
    assert doc_a.delete(f"/api/books/{book_id}").status_code == 200
    assert len(fake_gcs.buckets["medref-cloud-bucket"]) == 0


def test_multi_library_search_respects_isolation_and_cites_each_file(env, monkeypatch):
    admin_c = env["login"]("admin@medref.test", "AdminPassword123!")
    doc_a = env["login"]("doctor.a@medref.test", "DoctorAPass123!")
    doc_b = env["login"]("doctor.b@medref.test", "DoctorBPass123!")

    pub_text = "Myasthenia gravis presents with fatigable weakness and positive acetylcholine receptor antibodies."
    priv_a_text = "Myasthenia gravis crisis protocol: monitor forced vital capacity and consider IVIG or plasmapheresis."
    priv_b_text = "Myasthenia gravis secret draft note belonging exclusively to researcher B."

    assert admin_c.post(
        "/api/books",
        data={"title": "Neurology Textbook", "scope": "public", "file": (BytesIO(pub_text.encode()), "neuro_book.txt")},
        content_type="multipart/form-data",
    ).status_code == 200
    assert doc_a.post(
        "/api/books",
        data={"title": "Doctor A ICU Note", "file": (BytesIO(priv_a_text.encode()), "icu_mg.txt")},
        content_type="multipart/form-data",
    ).status_code == 200
    assert doc_b.post(
        "/api/books",
        data={"title": "Researcher B Private", "file": (BytesIO(priv_b_text.encode()), "b_secret.txt")},
        content_type="multipart/form-data",
    ).status_code == 200

    seen_passages = []

    def _fake_generate(prompt, payload, board=False):
        data = json.loads(payload)
        seen_passages.clear()
        seen_passages.extend(data["passages"])
        # Return grounded claim citing the first passage
        first = data["passages"][0]
        return json.dumps(
            {
                "claims": [
                    {
                        "text": "Myasthenia gravis management note from retrieved document.",
                        "source": 1,
                        "quote": first["text"],
                    }
                ]
            }
        )

    monkeypatch.setattr(medref, "generate", _fake_generate)

    # Doctor A queries across 'all' -> sees public + own private, NEVER researcher B's private file
    resp = doc_a.post(
        "/api/ask",
        json={"question": "myasthenia gravis", "book": "all", "lang": "en", "mode": "ask"},
    )
    assert resp.status_code == 200
    files_seen = {p["file"] for p in seen_passages}
    assert "b_secret.txt" not in files_seen
    assert files_seen.issubset({"neuro_book.txt", "icu_mg.txt"})
    assert len(files_seen) == 2
    res = resp.get_json()
    assert res["grounded"] is True
    assert res["sources"][0]["filename"] in {"neuro_book.txt", "icu_mg.txt"}


def test_external_registration_admin_toggle_and_rate_limit(env, monkeypatch):
    monkeypatch.delenv("ALLOW_REGISTRATION", raising=False)
    monkeypatch.setenv("MAX_SIGNUPS_PER_IP_HOUR", "2")

    anon = medref.app.test_client()
    # Registration is enabled by default for external doctors & researchers
    assert anon.get("/api/config").get_json()["allow_registration"] is True

    # External doctor registers and immediately uploads to private library
    ext = medref.app.test_client()
    r1 = ext.post(
        "/api/auth",
        json={"email": "ext.doc1@clinic.org", "password": "ExternalPass123!", "role": "doctor", "register": True},
    )
    assert r1.status_code == 200
    assert r1.get_json()["role"] == "doctor"
    me = ext.get("/api/me").get_json()["user"]
    assert me["email"] == "ext.doc1@clinic.org"
    assert me["role"] == "doctor"
    assert me["admin"] == 0

    up = ext.post(
        "/api/books",
        data={"file": (BytesIO(b"External physician private case notes on acute coronary syndrome."), "acs.txt")},
        content_type="multipart/form-data",
    )
    assert up.status_code == 200
    assert up.get_json()["scope"] == "private"

    # Non-admin cannot access /api/admin/settings
    assert ext.get("/api/admin/settings").status_code == 403
    assert ext.patch("/api/admin/settings", json={"allow_registration": False}).status_code == 403

    # Admin toggles registration OFF -> blocks external signups immediately
    admin_c = env["login"]("admin@medref.test", "AdminPassword123!")
    off = admin_c.patch("/api/admin/settings", json={"allow_registration": False})
    assert off.status_code == 200
    assert off.get_json()["allow_registration"] is False
    assert anon.get("/api/config").get_json()["allow_registration"] is False

    blocked = medref.app.test_client().post(
        "/api/auth",
        json={"email": "blocked@clinic.org", "password": "ExternalPass123!", "role": "doctor", "register": True},
    )
    assert blocked.status_code == 403

    # Admin toggles registration back ON -> second external signup succeeds, third hits IP hourly cap (2)
    on = admin_c.patch("/api/admin/settings", json={"allow_registration": True})
    assert on.status_code == 200
    assert on.get_json()["allow_registration"] is True

    r2 = medref.app.test_client().post(
        "/api/auth",
        json={"email": "ext.res2@clinic.org", "password": "ExternalPass123!", "role": "researcher", "register": True},
    )
    assert r2.status_code == 200
    assert r2.get_json()["role"] == "researcher"

    r3 = medref.app.test_client().post(
        "/api/auth",
        json={"email": "ext.doc3@clinic.org", "password": "ExternalPass123!", "role": "doctor", "register": True},
    )
    assert r3.status_code == 429


def test_free_plan_limits_and_admin_pro_activation(env, monkeypatch):
    monkeypatch.delenv("ALLOW_REGISTRATION", raising=False)
    monkeypatch.setattr(
        medref,
        "gemini_request",
        lambda model, method, payload: {
            "candidates": [
                {"content": {"parts": [{"text": json.dumps({"text": "ECG report: Normal sinus rhythm at 72 bpm."})}]}}
            ]
        },
    )
    monkeypatch.setattr(
        medref,
        "generate",
        lambda prompt, payload, board=False: json.dumps({"claims": []}),
    )

    # 1. External visitor registers freely -> lands on Free (limited) tier
    visitor = medref.app.test_client()
    reg = visitor.post(
        "/api/auth",
        json={"email": "free.doc@clinic.org", "password": "FreeDoctorPass123!", "role": "doctor", "register": True},
    )
    assert reg.status_code == 200
    me_free = visitor.get("/api/me").get_json()["user"]
    assert me_free["plan"] == "free"
    assert me_free["is_pro"] is False
    assert me_free["limits"]["daily_quota"] == 5
    assert me_free["limits"]["max_private_files"] == 2
    free_uid = me_free["id"]

    # 2. Free user can upload up to 2 private text/docx/PDF files
    up1 = visitor.post(
        "/api/books",
        data={"file": (BytesIO(b"First free private medical note on diabetes mellitus."), "note1.txt")},
        content_type="multipart/form-data",
    )
    assert up1.status_code == 200
    b1_id = up1.get_json()["book_id"]

    up2 = visitor.post(
        "/api/books",
        data={"file": (BytesIO(b"Second free private medical note on hypertension management."), "note2.txt")},
        content_type="multipart/form-data",
    )
    assert up2.status_code == 200

    # 3. Free user is blocked (403, pro_required=True) on 3rd file, image/OCR, summary, slides, multi-library, and banks
    up3 = visitor.post(
        "/api/books",
        data={"file": (BytesIO(b"Third file should exceed the free two-file limit cleanly."), "note3.txt")},
        content_type="multipart/form-data",
    )
    assert up3.status_code == 403
    assert up3.get_json()["pro_required"] is True

    img_free = visitor.post(
        "/api/books",
        data={"file": (BytesIO(_sample_png()), "ecg.png")},
        content_type="multipart/form-data",
    )
    assert img_free.status_code == 403
    assert img_free.get_json()["pro_required"] is True

    sum_free = visitor.post(
        "/api/ask",
        json={"question": "diabetes", "book": b1_id, "lang": "en", "mode": "summary"},
    )
    assert sum_free.status_code == 403
    assert sum_free.get_json()["pro_required"] is True

    slides_free = visitor.post(
        "/api/ask",
        json={"question": "diabetes", "book": b1_id, "lang": "en", "mode": "slides", "count": 10},
    )
    assert slides_free.status_code == 403
    assert slides_free.get_json()["pro_required"] is True

    multi_free = visitor.post(
        "/api/ask",
        json={"question": "diabetes", "book": "all", "lang": "en", "mode": "ask"},
    )
    assert multi_free.status_code == 403
    assert multi_free.get_json()["pro_required"] is True

    banks_free = visitor.get("/api/banks")
    assert banks_free.status_code == 403
    assert banks_free.get_json()["pro_required"] is True

    # Free user CAN still ask single-book medical questions
    ask_free = visitor.post(
        "/api/ask",
        json={"question": "diabetes", "book": b1_id, "lang": "en", "mode": "ask"},
    )
    assert ask_free.status_code == 200

    # 4. Admin activates Pro for this user from the Admin panel
    admin_c = env["login"]("admin@medref.test", "AdminPassword123!")
    activate = admin_c.patch(f"/api/admin/users/{free_uid}", json={"paid": True})
    assert activate.status_code == 200
    assert activate.get_json()["paid"] == 1

    # 5. Immediately (without re-login), user now has Pro and all features unlock!
    me_pro = visitor.get("/api/me").get_json()["user"]
    assert me_pro["plan"] == "pro"
    assert me_pro["is_pro"] is True
    assert me_pro["limits"]["daily_quota"] == 200

    assert visitor.post(
        "/api/books",
        data={"file": (BytesIO(_sample_png()), "ecg.png")},
        content_type="multipart/form-data",
    ).status_code == 200
    assert visitor.post(
        "/api/ask",
        json={"question": "diabetes", "book": b1_id, "lang": "en", "mode": "summary"},
    ).status_code == 200
    assert visitor.post(
        "/api/ask",
        json={"question": "diabetes", "book": "all", "lang": "en", "mode": "ask"},
    ).status_code == 200
    assert visitor.get("/api/banks").status_code == 200

    # 6. Admin revokes Pro -> restrictions immediately re-apply
    revoke = admin_c.patch(f"/api/admin/users/{free_uid}", json={"paid": False})
    assert revoke.status_code == 200
    assert visitor.get("/api/banks").status_code == 403


def test_home_page_renders_with_upgrade_elements(env):
    client = medref.app.test_client()
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert 'id="authTabs"' in html
    assert 'id="planBanner"' in html
    assert 'id="userSearch"' in html
    assert 'id="quickUpload"' in html
    assert 'id="quickClinical"' in html
    assert 'id="quickAdminUsers"' in html
    assert 'id="afterUploadClinical"' in html
    assert 'id="allowRegToggle"' in html
    assert 'id="privateDocs"' in html
    assert 'id="publicDocs"' in html
    assert 'id="enableOcr"' in html
    assert 'id="createUserForm"' in html
    assert 'accept=".pdf,.png,.jpg,.jpeg' in html
    assert 'type="file" multiple' in html
    assert 'id="adminPage"' in html
    assert 'id="clinicalPage"' in html
    assert 'id="clinicalForm"' in html
    assert 'id="clinicalNotes"' in html
    assert 'id="clinicalFiles"' in html
    assert 'id="clinicalStyle"' in html
    assert 'id="clinicalLang"' in html
    assert 'id="slideRefPicker"' in html
    assert 'id="slideBooksList"' in html
    assert 'id="slideSelectAll"' in html
    assert 'id="slideClearAll"' in html
    assert 'data-ar="البريد الإلكتروني"' in html
    assert 'data-ar-placeholder="10 إلى 128 حرفاً"' in html
    assert 'id="register" type="button" class="hidden"' in html
    # Confirm Admin panel is no longer nested inside #refs
    refs_section = html.split('<div id="refs" class="hidden">', 1)[1].split('<div id="adminPage" class="hidden">', 1)[0]
    assert 'id="adminUsersBox"' not in refs_section
    assert 'id="createUserForm"' not in refs_section
    # Confirm reference dropdown picker is excluded from clinical, admin, and slides (slides uses multi-ref checkboxes)
    assert '/static/medref_core.js?v=' in html
    core_js = client.get("/static/medref_core.js").get_data(as_text=True)
    assert 'const needsPicker = ["ask", "summary", "refs"].includes(mode);' in core_js


def test_favicon_and_hf_spaces_iframe_headers(env, monkeypatch):
    client = medref.app.test_client()

    # Default non-HF environment keeps X-Frame-Options: DENY
    monkeypatch.delenv("SPACE_ID", raising=False)
    monkeypatch.delenv("ALLOW_HF_IFRAME", raising=False)
    monkeypatch.setattr(medref, "ALLOW_HF_IFRAME", False)
    r_default = client.get("/")
    assert r_default.headers.get("X-Frame-Options") == "DENY"
    assert "frame-ancestors" not in (r_default.headers.get("Content-Security-Policy") or "")

    # Hugging Face Spaces environment replaces X-Frame-Options with frame-ancestors CSP
    monkeypatch.setenv("SPACE_ID", "Bashar2584/MedReferenceAI")
    r_hf = client.get("/")
    assert r_hf.headers.get("X-Frame-Options") is None
    csp = r_hf.headers.get("Content-Security-Policy", "")
    assert "frame-ancestors" in csp
    assert "https://huggingface.co" in csp

    # /favicon.ico serves SVG icon cleanly without 404
    fav = client.get("/favicon.ico")
    assert fav.status_code == 200
    assert "image/svg+xml" in fav.content_type
    assert "public" in (fav.headers.get("Cache-Control") or "")


def test_proxyfix_uses_real_client_ip_for_signup_rate_limit(env, monkeypatch):
    monkeypatch.setenv("MAX_SIGNUPS_PER_IP_HOUR", "2")
    client = medref.app.test_client()

    # 3 different doctors behind a reverse proxy (different X-Forwarded-For IPs) must ALL succeed
    for i, ip in enumerate(["198.51.100.11", "198.51.100.22", "198.51.100.33"], start=1):
        c = medref.app.test_client()
        r = c.post(
            "/api/auth",
            json={"email": f"proxy.doc{i}@medref.test", "password": "ProxyPass1234!", "role": "doctor", "register": True},
            headers={"X-Forwarded-For": ip},
        )
        assert r.status_code == 200, r.get_json()

    # Same forwarded IP exceeding MAX_SIGNUPS_PER_IP_HOUR=2 is still blocked with 429
    r_second = client.post(
        "/api/auth",
        json={"email": "sameip.2@medref.test", "password": "ProxyPass1234!", "role": "doctor", "register": True},
        headers={"X-Forwarded-For": "198.51.100.11"},
    )
    assert r_second.status_code == 200
    r_third = client.post(
        "/api/auth",
        json={"email": "sameip.3@medref.test", "password": "ProxyPass1234!", "role": "doctor", "register": True},
        headers={"X-Forwarded-For": "198.51.100.11"},
    )
    assert r_third.status_code == 429


def _distinct_png(color: tuple[int, int, int]) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (48, 48), color=color).save(buf, format="PNG")
    return buf.getvalue()


def test_clinical_case_summary_multi_lab_images_cross_language_and_short_quotes(env, monkeypatch):
    # Verify concise lab values pass original_quote() verification
    assert medref.original_quote("CBC Report\nHb: 8.9 g/dL (Low)\nWBC: 14.2", "Hb: 8.9 g/dL") == "Hb: 8.9 g/dL"
    assert medref.original_quote("Electrolytes\nK+: 5.8 mmol/L", "K+: 5.8", min_len=6) == "K+: 5.8"

    ocr_outputs = iter([
        "Complete Blood Count (CBC)\nHb: 8.9 g/dL (Ref 13.0-17.0) L\nWBC: 14.2 x10^9/L (Ref 4.0-11.0) H\nPlatelets: 240 x10^9/L",
        "Renal Function Panel\nCreatinine: 2.1 mg/dL (Ref 0.7-1.3) H\nK+: 5.8 mmol/L (Ref 3.5-5.0) H\nNa: 138 mmol/L",
    ])
    monkeypatch.setattr(
        medref,
        "gemini_request",
        lambda model, method, payload: {
            "candidates": [{"content": {"parts": [{"text": json.dumps({"text": next(ocr_outputs)})}]}}]
        },
    )
    monkeypatch.setattr(medref, "semantic_on", lambda tag: False)

    doc_c = env["login"]("doctor.a@medref.test", "DoctorAPass123!")

    # Doctor uploads 2 lab report images into isolated private library
    up_cbc = doc_c.post(
        "/api/books",
        data={"file": (BytesIO(_distinct_png((245, 240, 240))), "cbc_lab.png"), "title": "CBC Lab"},
        content_type="multipart/form-data",
    )
    assert up_cbc.status_code == 200, up_cbc.get_json()

    up_kft = doc_c.post(
        "/api/books",
        data={"file": (BytesIO(_distinct_png((240, 245, 250))), "kft_lab.png"), "title": "Renal Panel"},
        content_type="multipart/form-data",
    )
    assert up_kft.status_code == 200, up_kft.get_json()

    captured_passages = []

    def fake_generate(prompt, payload, board=False):
        parsed = json.loads(payload)
        captured_passages.extend(parsed["passages"])
        assert "abnormal" in prompt and "synthesis" in prompt
        # Locate source ids by filename so assertion is independent of order
        by_file = {p["file"]: p["id"] for p in parsed["passages"]}
        return json.dumps({
            "claims": [
                {
                    "section": "overview",
                    "text": "تم رفع تقريري صورة دم كاملة (CBC) ووظائف كلى وشوارد.",
                    "source": by_file["cbc_lab.png"],
                    "quote": "Complete Blood Count (CBC)",
                },
                {
                    "section": "abnormal",
                    "text": "انخفاض الهيموغلوبين إلى 8.9 g/dL وارتفاع الكريات البيض إلى 14.2.",
                    "source": by_file["cbc_lab.png"],
                    "quote": "Hb: 8.9 g/dL",
                },
                {
                    "section": "abnormal",
                    "text": "ارتفاع الكرياتينين إلى 2.1 mg/dL وفرط بوتاسيوم الدم 5.8 mmol/L.",
                    "source": by_file["kft_lab.png"],
                    "quote": "K+: 5.8",
                },
                {
                    "section": "normal",
                    "text": "الصوديوم ضمن المجال الطبيعي (138 mmol/L).",
                    "source": by_file["kft_lab.png"],
                    "quote": "Na: 138 mmol/L",
                },
                {
                    "section": "synthesis",
                    "text": "اجتماع ارتفاع الكرياتينين مع فرط البوتاسيوم وفقر الدم يستدعي تقييم قصور كلوي حاد أو مزمن.",
                    "source": by_file["kft_lab.png"],
                    "quote": "Creatinine: 2.1 mg/dL",
                },
                {
                    "section": "followup",
                    "text": "مراجعة تخطيط القلب (ECG) فوراً بسبب فرط البوتاسيوم ومقارنة الكرياتينين بالقيم السابقة.",
                    "source": by_file["kft_lab.png"],
                    "quote": "K+: 5.8 mmol/L",
                },
            ]
        })

    monkeypatch.setattr(medref, "generate", fake_generate)

    # Arabic clinical summary request across ALL private uploaded lab images
    res = doc_c.post(
        "/api/ask",
        json={
            "question": "لخّص نتائج الفحوصات والحالة سريرياً بشكل منظّم",
            "book": "private",
            "lang": "ar",
            "mode": "summary",
            "depth": "clinical",
        },
    )
    assert res.status_code == 200, res.get_json()
    body = res.get_json()

    # Both English OCR lab images were retrieved despite Arabic question!
    assert {p["file"] for p in captured_passages} == {"cbc_lab.png", "kft_lab.png"}
    assert body["grounded"] is True
    assert body["board"]["kind"] == "clinical"
    assert set(body["files"]) == {"cbc_lab.png", "kft_lab.png"}
    group_keys = [g["key"] for g in body["board"]["groups"]]
    assert "abnormal" in group_keys
    assert "synthesis" in group_keys
    assert "followup" in group_keys
    quotes = [s["quote"] for s in body["sources"]]
    assert "Hb: 8.9 g/dL" in quotes
    assert "K+: 5.8" in quotes


def test_cross_language_ask_across_multiple_private_short_images(env, monkeypatch):
    ocr_outputs = iter([
        "Lab Image 1: Hb: 8.9 g/dL, MCV: 72 fL",
        "Lab Image 2: Ferritin: 6 ng/mL (Low)",
    ])
    monkeypatch.setattr(
        medref,
        "gemini_request",
        lambda model, method, payload: {
            "candidates": [{"content": {"parts": [{"text": json.dumps({"text": next(ocr_outputs)})}]}}]
        },
    )
    monkeypatch.setattr(medref, "semantic_on", lambda tag: False)

    doc_c = env["login"]("doctor.a@medref.test", "DoctorAPass123!")
    assert doc_c.post(
        "/api/books",
        data={"file": (BytesIO(_distinct_png((230, 240, 235))), "iron1.png")},
        content_type="multipart/form-data",
    ).status_code == 200
    assert doc_c.post(
        "/api/books",
        data={"file": (BytesIO(_distinct_png((235, 230, 245))), "iron2.png")},
        content_type="multipart/form-data",
    ).status_code == 200

    seen_files = set()

    def fake_generate(prompt, payload, board=False):
        parsed = json.loads(payload)
        for p in parsed["passages"]:
            seen_files.add(p["file"])
        by_file = {p["file"]: p["id"] for p in parsed["passages"]}
        return json.dumps({
            "claims": [
                {"text": "مستوى الفيريتين منخفض عند 6 ng/mL.", "source": by_file["iron2.png"], "quote": "Ferritin: 6 ng/mL"}
            ]
        })

    monkeypatch.setattr(medref, "generate", fake_generate)

    # Regular Arabic ask across multiple English OCR lab images should NOT return 0 hits!
    res = doc_c.post(
        "/api/ask",
        json={"question": "هل يوجد نقص حديد في الفحوصات؟", "book": "private", "lang": "ar", "mode": "ask"},
    )
    assert res.status_code == 200, res.get_json()
    data = res.get_json()
    assert seen_files == {"iron1.png", "iron2.png"}
    assert data["grounded"] is True
    assert data["sources"][0]["quote"] == "Ferritin: 6 ng/mL"


def test_dedicated_clinical_case_meeting_report_with_notes_and_lab_images(env, monkeypatch):
    ocr_outputs = iter([
        "CBC: Hb 8.9 g/dL (Ref 13.0-17.0) L, WBC 14.2 x10^9/L H, PLT 230",
        "Renal & Electrolytes: Creatinine 2.4 mg/dL (Ref 0.7-1.3) H, K+ 5.9 mmol/L (Ref 3.5-5.0) H, Na 136 mmol/L",
    ])
    monkeypatch.setattr(
        medref,
        "gemini_request",
        lambda model, method, payload: {
            "candidates": [{"content": {"parts": [{"text": json.dumps({"text": next(ocr_outputs)})}]}}]
        },
    )

    captured_payload = {}

    def fake_generate(prompt, payload, board=False):
        assert board is True
        assert "Morning Meeting" in prompt or "morning meeting" in prompt.lower()
        captured_payload.update(json.loads(payload))
        return json.dumps({
            "title": "تقرير حالة: ذكر 58 سنة بضيق نفس حاد وقصور كلوي وفرط بوتاسيوم",
            "problem_representation": "58-year-old male smoker with DM/HTN presenting with 3-day progressive dyspnea, volume overload, AKI (Cr 2.4 mg/dL), and hyperkalemia (K+ 5.9 mmol/L).",
            "abnormal_table": [
                {
                    "test": "Hemoglobin (Hb)",
                    "value": "8.9 g/dL",
                    "reference": "13.0–17.0 g/dL",
                    "flag": "LOW",
                    "source": "cbc.png",
                    "interpretation": "فقر دم متوسط يستدعي تقييم سببه (مزمن كلوي أو نقص حديد).",
                },
                {
                    "test": "Potassium (K+)",
                    "value": "5.9 mmol/L",
                    "reference": "3.5–5.0 mmol/L",
                    "flag": "CRITICAL",
                    "source": "renal.png",
                    "interpretation": "فرط بوتاسيوم دم يتطلب تخطيط قلب (ECG) وتقييم عاجل.",
                },
            ],
            "sections": [
                {"key": "chief_complaint", "heading": "الشكوى الرئيسية", "items": ["ضيق نفس متزايد منذ 3 أيام."]},
                {"key": "hpi", "heading": "تاريخ المرض الحالي (HPI)", "items": ["ذكر 58 سنة مدخن لديه سكري وضغط، يعاني من ضيق نفس منذ 3 أيام يزداد بالاستلقاء مع تورم بالقدمين."]},
                {"key": "examination", "heading": "الفحص السريري المنظّم", "items": ["BP 150/90، HR 104، SpO2 91%، ارتفاع JVP وخراخر ثنائية القاعدة."]},
                {"key": "lab_interpretation", "heading": "تفسير الفحوصات المختصر", "items": ["قصور كلوي مع فرط بوتاسيوم (K+ 5.9) وفقر دم (Hb 8.9)."]},
                {"key": "assessment", "heading": "التقييم السريري والتشخيص التفريقي", "items": ["قصور قلب احتقاني حاد مترافق مع متلازمة قلبية كلوية (Cardiorenal syndrome)."]},
                {"key": "plan", "heading": "الخطة المقترحة للنقاش في الميتنج", "items": ["إجراء ECG فوري، تقييم بروتوكول فرط البوتاسيوم، وإعادة تقييم الجرعة المدرّة."]},
            ],
            "ready_report_text": "تقرير حالة سريرية جاهز للميتنج\n- الشكوى: ضيق نفس منذ 3 أيام\n- الفحوصات: Hb 8.9 g/dL, Cr 2.4 mg/dL, K+ 5.9 mmol/L",
        })

    monkeypatch.setattr(medref, "generate", fake_generate)

    doc_c = env["login"]("doctor.a@medref.test", "DoctorAPass123!")
    books_before = len(env["db"].books)

    resp = doc_c.post(
        "/api/clinical-case",
        data={
            "notes": "58M smoker DM HTN sob 3 days orthopnea LL edema++ BP 150/90 HR 104 SpO2 91% raised JVP bibasal crackles",
            "style": "meeting",
            "lang": "ar",
            "files": [
                (BytesIO(_distinct_png((220, 230, 240))), "cbc.png"),
                (BytesIO(_distinct_png((240, 225, 220))), "renal.png"),
            ],
        },
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()

    # Must NOT pollute the books/references library
    assert len(env["db"].books) == books_before
    # Must include raw doctor notes AND both OCR lab files in payload sent to AI
    assert "bibasal crackles" in captured_payload["doctor_notes"]
    assert {f["filename"] for f in captured_payload["lab_files"]} == {"cbc.png", "renal.png"}
    assert body["mode"] == "clinical_case"
    assert body["style"] == "meeting"
    assert len(body["abnormal_table"]) == 2
    assert any(r["flag"] == "CRITICAL" for r in body["abnormal_table"])
    assert len(body["sections"]) == 6
    assert "ready_report_text" in body and len(body["ready_report_text"]) >= 40
    assert len(body["extracted_files"]) == 2
    assert body["ocr_pages"] == 2
    assert body["id"] >= 1


def test_dedicated_clinical_case_labs_only_and_free_gating(env, monkeypatch):
    # Free user must be blocked (403, pro_required=True)
    env["db"].seed_user("free.doc@medref.test", "FreeDoctorPass123!", role="doctor", paid=0)
    free_c = env["login"]("free.doc@medref.test", "FreeDoctorPass123!")
    r_free = free_c.post("/api/clinical-case", data={"notes": "fever x2d", "style": "labs"})
    assert r_free.status_code == 403
    assert r_free.get_json()["pro_required"] is True

    # Pro user submitting empty payload gets clean 400
    doc_c = env["login"]("doctor.a@medref.test", "DoctorAPass123!")
    r_empty = doc_c.post("/api/clinical-case", data={"notes": "   ", "style": "labs"})
    assert r_empty.status_code == 400

    # Pro user submitting labs-only (no history/exam notes) in style="labs" succeeds
    monkeypatch.setattr(
        medref,
        "gemini_request",
        lambda model, method, payload: {
            "candidates": [{"content": {"parts": [{"text": json.dumps({"text": "TSH: 14.5 mIU/L (Ref 0.4-4.0) H, Free T4: 0.5 ng/dL (Ref 0.8-1.8) L"})}]}}]
        },
    )
    monkeypatch.setattr(
        medref,
        "generate",
        lambda prompt, payload, board=False: json.dumps({
            "title": "Concise Thyroid Function Lab Report",
            "problem_representation": "Primary hypothyroidism pattern (elevated TSH 14.5 mIU/L with low Free T4 0.5 ng/dL).",
            "abnormal_table": [
                {"test": "TSH", "value": "14.5 mIU/L", "reference": "0.4–4.0", "flag": "HIGH", "source": "tft.png", "interpretation": "Elevated TSH."},
                {"test": "Free T4", "value": "0.5 ng/dL", "reference": "0.8–1.8", "flag": "LOW", "source": "tft.png", "interpretation": "Low Free T4 consistent with overt primary hypothyroidism."},
            ],
            "sections": [
                {"key": "lab_interpretation", "heading": "Concise Lab Interpretation", "items": ["Findings are consistent with overt primary hypothyroidism."]}
            ],
            "ready_report_text": "",
        }),
    )
    r_labs = doc_c.post(
        "/api/clinical-case",
        data={
            "style": "labs",
            "lang": "en",
            "files": [(BytesIO(_distinct_png((215, 235, 225))), "tft.png")],
        },
        content_type="multipart/form-data",
    )
    assert r_labs.status_code == 200, r_labs.get_json()
    res = r_labs.get_json()
    assert res["style"] == "labs"
    assert len(res["abnormal_table"]) == 2
    # Auto-built fallback ready_report_text when AI leaves it empty
    assert "TSH: 14.5 mIU/L" in res["ready_report_text"]


def test_presentation_multi_selected_references_and_editable_pptx_export(env, monkeypatch):
    from pptx import Presentation

    # Admin uploads a public textbook
    admin_c = env["login"]("admin@medref.test", "AdminPassword123!")
    pub_text = (
        "Acute Decompensated Heart Failure Pathophysiology and Diagnosis: "
        "Patients present with progressive dyspnea, orthopnea, elevated jugular venous pressure, "
        "pulmonary crackles, and elevated BNP or NT-proBNP levels."
    ).encode("utf-8")
    r_pub = admin_c.post(
        "/api/books",
        data={
            "title": "Davidson Heart Failure Chapter",
            "scope": "public",
            "file": (BytesIO(pub_text), "davidson_hf.txt"),
        },
        content_type="multipart/form-data",
    )
    assert r_pub.status_code == 200, r_pub.get_json()
    pub_id = r_pub.get_json()["book_id"]

    # Doctor A uploads a private guideline
    doc_a = env["login"]("doctor.a@medref.test", "DoctorAPass123!")
    priv_a_text = (
        "ESC Acute Heart Failure Pharmacologic Management: "
        "Intravenous loop diuretics such as furosemide are first-line therapy for rapid decongestion, "
        "and intravenous vasodilators are considered when systolic blood pressure exceeds 110 mmHg."
    ).encode("utf-8")
    r_priv_a = doc_a.post(
        "/api/books",
        data={
            "title": "ESC HF Private Guideline",
            "file": (BytesIO(priv_a_text), "esc_hf.txt"),
        },
        content_type="multipart/form-data",
    )
    assert r_priv_a.status_code == 200, r_priv_a.get_json()
    priv_a_id = r_priv_a.get_json()["book_id"]

    # Doctor B uploads a private file that Doctor A must NEVER be allowed to select
    doc_b = env["login"]("doctor.b@medref.test", "DoctorBPass123!")
    r_priv_b = doc_b.post(
        "/api/books",
        data={
            "title": "Doctor B Secret Notes",
            "file": (BytesIO(b"Confidential heart failure notes belonging exclusively to doctor B."), "docb_secret.txt"),
        },
        content_type="multipart/form-data",
    )
    assert r_priv_b.status_code == 200
    priv_b_id = r_priv_b.get_json()["book_id"]

    # Security check: Doctor A cannot pass Doctor B's private book ID in `books`
    r_forbidden = doc_a.post(
        "/api/ask",
        json={"question": "Acute Heart Failure", "books": [pub_id, priv_b_id], "lang": "ar", "mode": "slides", "count": 10},
    )
    assert r_forbidden.status_code == 404

    # Mock Gemini generate() to inspect retrieved passages from BOTH selected books and return structured slides
    captured_sources = []

    def fake_slides_generate(prompt, payload, board=False):
        assert board is True
        passages = json.loads(payload)["passages"]
        captured_sources.extend(passages)
        p_pub = next(p for p in passages if "davidson_hf.txt" in (p.get("file") or ""))
        p_priv = next(p for p in passages if "esc_hf.txt" in (p.get("file") or ""))
        return json.dumps(
            {
                "deck_title": "التعامل مع قصور القلب الحاد",
                "subtitle": "عرض تعليمي مبني على المراجع الطبية المحددة",
                "slides": [
                    {
                        "title": "الأعراض والعلامات والتشخيص",
                        "bullets": [
                            "ضيق التنفس التدريجي وضيق التنفس الاضطجاعي (Orthopnea)",
                            "ارتفاع ضغط الوريد الوداجي (JVP) وخراخر رئوية",
                            "ارتفاع مؤشرات BNP أو NT-proBNP للتأكيد التشخيصي",
                        ],
                        "speaker_notes": "ابدأ بتقييم الاحتقان السريري والارتواء قبل اختيار العلاج.",
                        "source": p_pub["id"],
                        "quote": "progressive dyspnea, orthopnea, elevated jugular venous pressure",
                    },
                    {
                        "title": "العلاج الدوائي الأولي في الطوارئ",
                        "bullets": [
                            "مدرّات العروة الوريدية (Furosemide) خط أول لإزالة الاحتقان",
                            "موسّعات الأوعية الوريدية عند تجاوز الضغط الانقباضي 110 ملم زئبق",
                        ],
                        "speaker_notes": "راقب إدرار البول وضغط الدم ووظائف الكلى باستمرار.",
                        "source": p_priv["id"],
                        "quote": "Intravenous loop diuretics such as furosemide are first-line therapy",
                    },
                ],
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(medref, "generate", fake_slides_generate)

    r_slides = doc_a.post(
        "/api/ask",
        json={
            "question": "Acute Heart Failure diagnosis and treatment",
            "books": [pub_id, priv_a_id],
            "lang": "ar",
            "mode": "slides",
            "count": 10,
        },
    )
    assert r_slides.status_code == 200, r_slides.get_json()
    res = r_slides.get_json()
    assert res["mode"] == "slides"
    assert res["grounded"] is True
    assert res["deck_title"] == "التعامل مع قصور القلب الحاد"
    assert len(res["slides"]) == 2
    assert set(res["references_used"]) == {"Davidson Heart Failure Chapter", "ESC HF Private Guideline"}
    assert res["id"] >= 1

    # Export editable PowerPoint (.pptx) and inspect its slides with python-pptx
    r_pptx = doc_a.get(f"/api/history/{res['id']}/pptx")
    assert r_pptx.status_code == 200
    assert "presentationml.presentation" in r_pptx.content_type
    assert ".pptx" in (r_pptx.headers.get("Content-Disposition") or "")

    prs = Presentation(BytesIO(r_pptx.data))
    # 1 Cover + 2 Content slides + 1 References slide = 4 editable slides
    assert len(prs.slides) == 4

    cover_text = "\n".join(sh.text for sh in prs.slides[0].shapes if sh.has_text_frame)
    assert "التعامل مع قصور القلب الحاد" in cover_text
    # Phase 9 design rule: citations/reference names appear ONLY on the final References slide
    assert "Davidson Heart Failure Chapter" not in cover_text
    assert "ESC HF Private Guideline" not in cover_text

    slide2_text = "\n".join(sh.text for sh in prs.slides[1].shapes if sh.has_text_frame)
    assert "الأعراض والعلامات والتشخيص" in slide2_text
    assert "ضيق التنفس التدريجي" in slide2_text
    # Verify RTL XML attribute is set on Arabic editable paragraphs
    assert 'rtl="1"' in prs.slides[1]._element.xml
    # No speaker notes pages (user preference: clean slides without notes)
    assert all(not s.has_notes_slide for s in prs.slides)

    refs_text = "\n".join(sh.text for sh in prs.slides[3].shapes if sh.has_text_frame)
    assert "المراجع والمصادر الموثّقة" in refs_text
    assert "davidson_hf.txt" in refs_text
    assert "esc_hf.txt" in refs_text



