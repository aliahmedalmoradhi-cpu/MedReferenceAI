"""Phase 4 Verification Suite: Zero-Dollar Scalable Storage (10-100 GB HF Private Dataset -> 1 TB+ S3/R2),
Chunked Resumable Large-File Uploads, Content-Addressed Deduplication, Admin Storage Monitor,
and Gemini Free-Tier Guard with Staged OpenAI Readiness.
"""
from __future__ import annotations

import hashlib
import os
import tempfile
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path

import pytest

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-p4-suite")
os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost:5432/test")
os.environ.setdefault("ADMIN_EMAIL", "admin@medref.test")
os.environ.setdefault("ADMIN_PASSWORD", "AdminPass123456!")
os.environ["MEDREF_SKIP_DB_INIT"] = "1"
os.environ.setdefault("AI_PROVIDER", "gemini")
os.environ.setdefault("GEMINI_API_KEY", "fake-gemini-key-for-tests")
os.environ.setdefault("EMBEDDING_PROVIDER", "local")
os.environ.setdefault("GCS_BUCKET", "")

import app as medref  # noqa: E402
from storage_backend import StorageBackend, parse_storage_uri  # noqa: E402
from tests.test_v1_mega_features import ExtendedInMemoryDB  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]
LOCAL_PG_URL = os.getenv("TEST_LOCAL_PG_URL", "postgresql://medref_test:medref_test_pw@127.0.0.1:5432/medref_drill_src")


class FakeHfApi:
    """In-memory Hugging Face Hub Dataset API double for deterministic $0 offline tests."""

    def __init__(self):
        self.files: dict[tuple[str, str], bytes] = {}
        self.upload_calls = 0
        self.delete_calls = 0

    def file_exists(self, *, repo_id: str, filename: str, repo_type: str = "dataset") -> bool:
        return (repo_id, filename) in self.files

    def upload_file(self, *, path_or_fileobj, path_in_repo: str, repo_id: str, repo_type: str = "dataset", commit_message: str = ""):
        self.upload_calls += 1
        data = path_or_fileobj.read() if hasattr(path_or_fileobj, "read") else Path(path_or_fileobj).read_bytes()
        self.files[(repo_id, path_in_repo)] = bytes(data)

    def download_bytes(self, *, repo_id: str, filename: str, repo_type: str = "dataset") -> bytes:
        return self.files[(repo_id, filename)]

    def delete_file(self, *, path_in_repo: str, repo_id: str, repo_type: str = "dataset", commit_message: str = ""):
        self.delete_calls += 1
        self.files.pop((repo_id, path_in_repo), None)


class FakeS3Client:
    """In-memory S3/Cloudflare R2/Backblaze B2 client double for 1 TB+ scalability tests."""

    def __init__(self):
        self.objects: dict[tuple[str, str], bytes] = {}
        self.put_calls = 0

    def head_object(self, *, Bucket: str, Key: str):
        if (Bucket, Key) not in self.objects:
            raise KeyError("NotFound")
        return {"ContentLength": len(self.objects[(Bucket, Key)])}

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, ContentType: str = "application/octet-stream"):
        self.put_calls += 1
        self.objects[(Bucket, Key)] = bytes(Body)

    def get_object(self, *, Bucket: str, Key: str):
        return {"Body": BytesIO(self.objects[(Bucket, Key)])}

    def delete_object(self, *, Bucket: str, Key: str):
        self.objects.pop((Bucket, Key), None)


def test_p4_hf_private_dataset_backend_sharding_compression_and_dedup():
    """Items 1, 3 & 5: HF Private Dataset stores compressed SHA-256 sharded blobs with 0-duplicate commits."""
    fake_hf = FakeHfApi()
    backend = StorageBackend(
        backend_override="hf_dataset",
        hf_repo="Bashar2584/MedReferenceAI-Refs",
        hf_token="hf_test_token",
        hf_api_factory=lambda: fake_hf,
    )
    assert backend.active_backend == "hf_dataset"
    assert backend.enabled is True
    cap = backend.capacity_details()
    assert cap["quota_gb"] == 100.0
    assert cap["scalable_to_1tb"] is True

    raw = ("Harrison Internal Medicine: Acute decompensated heart failure loop diuretics.\n" * 300).encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()

    db_bytes, uri = backend.save_bytes(
        raw, scope="public", owner_id=None, digest=digest, extension=".txt", content_type="text/plain"
    )
    assert db_bytes == b""  # Zero binary bloat in Supabase PostgreSQL!
    assert uri == f"hf://datasets/Bashar2584/MedReferenceAI-Refs/medref-uploads/blobs/{digest[:2]}/{digest}.txt"
    assert parse_storage_uri(uri) == ("hf_dataset", "Bashar2584/MedReferenceAI-Refs", f"medref-uploads/blobs/{digest[:2]}/{digest}.txt")
    assert fake_hf.upload_calls == 1
    # Verify compressed on external storage (>80% smaller)
    stored_blob = fake_hf.files[("Bashar2584/MedReferenceAI-Refs", f"medref-uploads/blobs/{digest[:2]}/{digest}.txt")]
    assert len(stored_blob) < len(raw) * 0.20

    # Reading unpacks transparently to exact original bytes
    assert backend.read_bytes(gcs_uri=uri, db_blob=b"") == raw
    # Legacy PG rows still readable
    assert backend.read_bytes(gcs_uri=None, db_blob=b"legacy-pg-bytes") == b"legacy-pg-bytes"

    # Second save of identical digest (e.g. another doctor's private copy) reuses blob with ZERO extra commit!
    db_bytes2, uri2 = backend.save_bytes(
        raw, scope="private", owner_id=9, digest=digest, extension=".txt", content_type="text/plain"
    )
    assert db_bytes2 == b"" and uri2 == uri
    assert fake_hf.upload_calls == 1

    assert backend.delete_object(uri) is True
    assert backend.delete_object(uri) is False


def test_p4_s3_r2_backend_1tb_scalability_zero_rewrite():
    """Item 5: Switching to S3/Cloudflare R2/Backblaze B2 works seamlessly with zero code rewrites."""
    fake_s3 = FakeS3Client()
    backend = StorageBackend(
        backend_override="s3",
        s3_bucket="medref-r2-prod",
        s3_endpoint="https://acct.r2.cloudflarestorage.com",
        s3_client_factory=lambda: fake_s3,
    )
    assert backend.active_backend == "s3"
    assert backend.capacity_details()["quota_gb"] == 1024.0

    raw = ("KDIGO Chronic Kidney Disease Guidelines: SGLT2i, ACEi/ARB, blood pressure targets.\n" * 200).encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()
    db_bytes, uri = backend.save_bytes(
        raw, scope="public", owner_id=None, digest=digest, extension=".txt", content_type="text/plain"
    )
    assert db_bytes == b""
    assert uri.startswith(f"s3://medref-r2-prod/medref-uploads/blobs/{digest[:2]}/{digest}")
    assert fake_s3.put_calls == 1
    assert backend.read_bytes(gcs_uri=uri, db_blob=b"") == raw

    # Duplicate content skipped via head_object
    backend.save_bytes(raw, scope="private", owner_id=5, digest=digest, extension=".txt", content_type="text/plain")
    assert fake_s3.put_calls == 1
    assert backend.delete_object(uri) is True


def test_p4_chunked_resumable_upload_resume_and_dedup_safe_delete(monkeypatch, tmp_path):
    """Items 3 & 4: Chunked upload resumes after disconnect, verifies SHA-256, stores in HF Dataset, and protects shared blobs."""
    fake_db = ExtendedInMemoryDB()
    fake_db.seed_user("admin@medref.test", "AdminPass123456!", role="admin", paid=1)
    fake_db.seed_user("doc1@medref.test", "DocOnePass123456!", role="doctor", paid=1)
    fake_db.seed_user("doc2@medref.test", "DocTwoPass123456!", role="doctor", paid=1)

    # Support shared gcs_uri ref-counting query in ExtendedInMemoryDB for this test
    orig_exec = fake_db.execute

    def _patched_exec(query, params=()):
        q_low = " ".join(query.strip().lower().split())
        if "select count(*) as n from books where gcs_uri=%s" in q_low:
            (uri,) = params
            from tests.test_app_integration import FakeResult
            return FakeResult([{"n": sum(1 for b in fake_db.books if b.get("gcs_uri") == uri)}])
        return orig_exec(query, params)

    fake_db.execute = _patched_exec

    @contextmanager
    def _db():
        yield fake_db

    fake_hf = FakeHfApi()
    hf_storage = StorageBackend(
        backend_override="hf_dataset",
        hf_repo="Bashar2584/MedReferenceAI-Refs",
        hf_token="hf_test_token",
        hf_api_factory=lambda: fake_hf,
    )
    monkeypatch.setattr(medref, "db", _db)
    monkeypatch.setattr(medref, "storage", hf_storage)
    monkeypatch.setattr(medref, "_UPLOAD_STAGING_ROOT", tmp_path / "staging")
    monkeypatch.setattr(medref, "semantic_on", lambda tag: False)
    monkeypatch.setattr(medref, "sync_vectors", lambda conn, tag, book=None: 0)
    medref.app.config["WTF_CSRF_ENABLED"] = False
    medref.app.config["TESTING"] = True

    def login(email, pw):
        c = medref.app.test_client()
        assert c.post("/api/auth", json={"email": email, "password": pw}).status_code == 200
        return c

    c_doc1 = login("doc1@medref.test", "DocOnePass123456!")
    c_doc2 = login("doc2@medref.test", "DocTwoPass123456!")

    full_doc = ("Davidson Pulmonology: Community-acquired pneumonia CURB-65 severity assessment.\n" * 120).encode("utf-8")
    digest = hashlib.sha256(full_doc).hexdigest()
    c0, c1, c2 = full_doc[:3000], full_doc[3000:6000], full_doc[6000:]

    # 1. Init chunked upload & send first 2 chunks
    r_init = c_doc1.post(
        "/api/uploads/init",
        json={"filename": "davidson_pulm.txt", "title": "Davidson Pulm", "scope": "private", "total_size": len(full_doc), "total_chunks": 3, "sha256": digest},
    )
    assert r_init.status_code == 200
    uid = r_init.get_json()["upload_id"]
    assert r_init.get_json()["resumed"] is False
    assert c_doc1.put(f"/api/uploads/{uid}/chunk/0", data=c0).status_code == 200
    assert c_doc1.put(f"/api/uploads/{uid}/chunk/1", data=c1).status_code == 200

    # 2. Simulate mobile disconnect -> re-init with same SHA-256 resumes cleanly from chunk 2!
    r_resume = c_doc1.post(
        "/api/uploads/init",
        json={"filename": "davidson_pulm.txt", "title": "Davidson Pulm", "scope": "private", "total_size": len(full_doc), "total_chunks": 3, "sha256": digest},
    )
    assert r_resume.status_code == 200
    assert r_resume.get_json()["upload_id"] == uid
    assert r_resume.get_json()["resumed"] is True
    assert r_resume.get_json()["received_chunks"] == [0, 1]

    # 3. Premature complete fails with missing_chunks=[2]
    r_early = c_doc1.post(f"/api/uploads/{uid}/complete", json={})
    assert r_early.status_code == 400
    assert r_early.get_json()["missing_chunks"] == [2]

    # 4. Upload final chunk & complete -> stored in HF Dataset with 0 bytes in PG books.pdf
    assert c_doc1.put(f"/api/uploads/{uid}/chunk/2", data=c2).status_code == 200
    r_done = c_doc1.post(f"/api/uploads/{uid}/complete", json={})
    assert r_done.status_code == 200
    done_data = r_done.get_json()
    assert done_data["storage_backend"] == "hf_dataset"
    b1_id = done_data["book_id"]
    assert fake_db.books[-1]["pdf"] == b""
    assert fake_hf.upload_calls == 1

    # Original download works identically
    assert c_doc1.get(f"/api/books/{b1_id}/original").data == full_doc

    # 5. Re-uploading identical SHA-256 by same doctor is blocked immediately at /init (409)
    r_dup = c_doc1.post(
        "/api/uploads/init",
        json={"filename": "davidson_pulm.txt", "scope": "private", "total_size": len(full_doc), "total_chunks": 3, "sha256": digest},
    )
    assert r_dup.status_code == 409

    # 6. Doc 2 uploads same file -> shares identical HF blob (0 extra uploads), and deleting Doc 1 keeps Doc 2 intact!
    r_doc2 = c_doc2.post(
        "/api/books",
        data={"title": "Doc2 Pulm", "scope": "private", "file": (BytesIO(full_doc), "davidson_pulm.txt")},
        content_type="multipart/form-data",
    )
    assert r_doc2.status_code == 200
    b2_id = r_doc2.get_json()["book_id"]
    assert fake_hf.upload_calls == 1  # Deduplicated!

    assert c_doc1.delete(f"/api/books/{b1_id}").status_code == 200
    assert fake_hf.delete_calls == 0  # Shared blob preserved for Doc 2!
    assert c_doc2.get(f"/api/books/{b2_id}/original").data == full_doc

    # When Doc 2 also deletes, unreferenced blob is finally deleted
    assert c_doc2.delete(f"/api/books/{b2_id}").status_code == 200
    assert fake_hf.delete_calls == 1


def test_p4_gemini_free_tier_guard_and_openai_future_readiness(monkeypatch):
    """Item 7: AI_FREE_TIER_ONLY=1 restricts to Gemini Free Tier and blocks paid OpenAI/Claude calls."""
    fake_db = ExtendedInMemoryDB()
    fake_db.seed_user("admin@medref.test", "AdminPass123456!", role="admin", paid=1)

    @contextmanager
    def _db():
        yield fake_db

    monkeypatch.setattr(medref, "db", _db)
    monkeypatch.setenv("AI_FREE_TIER_ONLY", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gem")
    monkeypatch.setenv("OPENAI_API_KEY", "fake-openai")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-claude")
    medref.app.config["WTF_CSRF_ENABLED"] = False
    medref.app.config["TESTING"] = True

    provs = medref.available_ai_providers()
    assert [p["id"] for p in provs] == ["gemini"]
    assert medref.select_provider_order(task="summary") == ["gemini"]

    with pytest.raises(medref.AIServiceError):
        medref._call_single_provider("openai", "sys", "usr")
    with pytest.raises(medref.AIServiceError):
        medref._call_single_provider("claude", "sys", "usr")

    c = medref.app.test_client()
    assert c.post("/api/auth", json={"email": "admin@medref.test", "password": "AdminPass123456!"}).status_code == 200
    st = c.get("/api/admin/settings").get_json()
    assert st["ai_free_tier_only"] is True
    assert st["openai_ready"]["sdk_installed"] is True
    assert st["openai_ready"]["active"] is False
    assert st["openai_ready"]["blocked_by_free_tier_guard"] is True

    # Dockerfile enforces $0 AI_FREE_TIER_ONLY=1 by default
    dockerfile_txt = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "AI_FREE_TIER_ONLY=1" in dockerfile_txt


def test_p4_admin_storage_monitor_ui_and_postgres_stats(monkeypatch):
    """Item 4: Admin storage monitor UI is rendered and /api/admin/storage-stats returns full capacity metrics."""
    html = medref.app.test_client().get("/").get_data(as_text=True)
    for elem_id in ("adminStorageDetails", "adminStorageBox", "refreshStorageStatsBtn"):
        assert f'id="{elem_id}"' in html

    import psycopg
    try:
        with psycopg.connect(LOCAL_PG_URL, connect_timeout=2) as c:
            c.execute("SELECT 1")
    except Exception:
        pytest.skip("Local PostgreSQL 16 not available")

    monkeypatch.setenv("DB_SSLMODE", "disable")
    monkeypatch.setattr(medref, "DB_URI", LOCAL_PG_URL)
    medref.close_db_pool()
    medref.app.config["WTF_CSRF_ENABLED"] = False
    medref.app.config["TESTING"] = True
    try:
        medref.initialize_database()
        with medref.db() as conn:
            conn.execute("DELETE FROM users WHERE email=%s", ("p4.admin@medref.test",))
            conn.execute(
                "INSERT INTO users(email,password,admin,paid,role) VALUES(%s,%s,1,1,'admin')",
                ("p4.admin@medref.test", medref.generate_password_hash("AdminPass123456!")),
            )
        c = medref.app.test_client()
        assert c.post("/api/auth", json={"email": "p4.admin@medref.test", "password": "AdminPass123456!"}).status_code == 200
        resp = c.get("/api/admin/storage-stats")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["db_free_limit_bytes"] == 500 * 1024 * 1024
        assert "external_quota_gb" in data and "db_usage_percent" in data and "scalable_to_1tb" in data
        with medref.db() as conn:
            conn.execute("DELETE FROM users WHERE email=%s", ("p4.admin@medref.test",))
    finally:
        medref.close_db_pool()
