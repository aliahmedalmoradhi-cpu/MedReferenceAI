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
    assert 'id="quickAdminUsers"' in html
    assert 'id="allowRegToggle"' in html
    assert 'id="privateDocs"' in html
    assert 'id="publicDocs"' in html
    assert 'id="enableOcr"' in html
    assert 'id="createUserForm"' in html
    assert 'accept=".pdf,.png,.jpg,.jpeg' in html
