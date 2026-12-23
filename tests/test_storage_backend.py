"""Unit tests for Google Cloud Storage backend and PostgreSQL bytea fallback."""
from __future__ import annotations

import pytest

from storage_backend import StorageBackend, StorageError, parse_gcs_uri


class FakeBlob:
    def __init__(self, store: dict[str, tuple[bytes, str]], name: str):
        self._store = store
        self.name = name

    def upload_from_string(self, data: bytes, content_type: str = "application/octet-stream"):
        self._store[self.name] = (bytes(data), content_type)

    def download_as_bytes(self) -> bytes:
        if self.name not in self._store:
            raise KeyError(self.name)
        return self._store[self.name][0]

    def exists(self) -> bool:
        return self.name in self._store

    def delete(self):
        self._store.pop(self.name, None)


class FakeBucket:
    def __init__(self, store: dict[str, tuple[bytes, str]]):
        self._store = store

    def blob(self, name: str) -> FakeBlob:
        return FakeBlob(self._store, name)


class FakeGCSClient:
    def __init__(self):
        self.buckets: dict[str, dict[str, tuple[bytes, str]]] = {}

    def bucket(self, name: str) -> FakeBucket:
        return FakeBucket(self.buckets.setdefault(name, {}))


def test_parse_gcs_uri():
    assert parse_gcs_uri("gs://my-bucket/medref/public/abc.pdf") == ("my-bucket", "medref/public/abc.pdf")
    with pytest.raises(StorageError):
        parse_gcs_uri("https://storage.googleapis.com/bucket/key")
    with pytest.raises(StorageError):
        parse_gcs_uri("gs://only-bucket")


def test_postgres_fallback_when_gcs_unconfigured():
    backend = StorageBackend(bucket_name="")
    assert backend.enabled is False
    assert backend.status() == {"backend": "postgres", "bucket": None}

    db_bytes, gcs_uri = backend.save_bytes(
        b"%PDF-1.7 sample",
        scope="public",
        owner_id=None,
        digest="deadbeef",
        extension=".pdf",
        content_type="application/pdf",
    )
    assert db_bytes == b"%PDF-1.7 sample"
    assert gcs_uri is None
    assert backend.read_bytes(gcs_uri=None, db_blob=db_bytes) == b"%PDF-1.7 sample"
    assert backend.delete_object(None) is False


def test_gcs_upload_download_delete_and_legacy_fallback():
    fake_client = FakeGCSClient()
    backend = StorageBackend(
        bucket_name="medref-prod-bucket",
        prefix="uploads",
        client_factory=lambda: fake_client,
    )
    assert backend.enabled is True
    assert backend.status() == {"backend": "gcs", "bucket": "medref-prod-bucket"}

    db_bytes, gcs_uri = backend.save_bytes(
        b"PNG-BINARY-DATA",
        scope="private",
        owner_id=7,
        digest="abc123",
        extension=".png",
        content_type="image/png",
    )
    assert db_bytes == b""
    assert gcs_uri == "gs://medref-prod-bucket/uploads/private/user-7/abc123.png"
    assert backend.read_bytes(gcs_uri=gcs_uri, db_blob=b"") == b"PNG-BINARY-DATA"

    # Legacy records stored in PostgreSQL before GCS migration remain readable.
    assert backend.read_bytes(gcs_uri=None, db_blob=b"LEGACY-PDF") == b"LEGACY-PDF"

    assert backend.delete_object(gcs_uri) is True
    assert backend.delete_object(gcs_uri) is False
