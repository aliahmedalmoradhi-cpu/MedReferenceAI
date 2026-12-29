"""Durable binary storage backend supporting Google Cloud Storage with PostgreSQL fallback.

- When GCS_BUCKET is configured, newly uploaded files are saved durably in Google Cloud Storage
  under `<GCS_PREFIX>/<scope>/<owner>/<digest><ext>` and referenced via `books.gcs_uri`.
- When GCS_BUCKET is unset, files are stored in PostgreSQL `books.pdf` (bytea) as before.
- Existing records with `gcs_uri IS NULL` continue to read transparently from PostgreSQL `books.pdf`
  so zero existing data is lost during migration.
"""
from __future__ import annotations

import os
import zlib
from typing import Any


_ZLIB_MAGIC = b"MREFZ1"
_COMPRESS_MIN_BYTES = 2048


def compress_db_blob(raw: bytes) -> bytes:
    """Losslessly compress a PostgreSQL bytea payload only when it saves >=10% space."""
    if not raw or len(raw) < _COMPRESS_MIN_BYTES or raw.startswith(_ZLIB_MAGIC):
        return raw
    # Skip already-compressed formats (gzip, png, jpeg, zip/docx)
    if raw[:2] in (b"\x1f\x8b", b"\xff\xd8", b"PK") or raw[:4] == b"\x89PNG":
        return raw
    compressed = zlib.compress(raw, level=6)
    if len(compressed) + len(_ZLIB_MAGIC) < int(len(raw) * 0.90):
        return _ZLIB_MAGIC + compressed
    return raw


def decompress_db_blob(blob: bytes) -> bytes:
    """Transparently unpack MREFZ1-compressed blobs; pass legacy raw bytes unchanged."""
    if blob.startswith(_ZLIB_MAGIC):
        return zlib.decompress(blob[len(_ZLIB_MAGIC):])
    return blob


class StorageError(RuntimeError):
    """Raised when durable cloud storage fails."""


def parse_gcs_uri(uri: str) -> tuple[str, str]:
    """Parse `gs://bucket/path/to/object` into `(bucket, blob_name)`."""
    if not isinstance(uri, str) or not uri.startswith("gs://"):
        raise StorageError("Invalid GCS URI.")
    without_scheme = uri[5:]
    bucket, sep, blob = without_scheme.partition("/")
    if not bucket or not sep or not blob:
        raise StorageError("Incomplete GCS URI.")
    return bucket, blob


class StorageBackend:
    """Unified file storage abstraction over GCS and PostgreSQL bytea."""

    def __init__(
        self,
        bucket_name: str | None = None,
        prefix: str | None = None,
        client_factory: Any = None,
    ) -> None:
        self._bucket_override = bucket_name
        self._prefix_override = prefix
        self._client_factory = client_factory
        self._client: Any = None

    @property
    def bucket_name(self) -> str:
        if self._bucket_override is not None:
            return self._bucket_override.strip()
        return os.getenv("GCS_BUCKET", "").strip()

    @property
    def prefix(self) -> str:
        raw = (
            self._prefix_override
            if self._prefix_override is not None
            else os.getenv("GCS_PREFIX", "medref-uploads")
        )
        return raw.strip().strip("/") or "medref-uploads"

    @property
    def enabled(self) -> bool:
        return bool(self.bucket_name)

    def _get_client(self):
        if self._client is not None:
            return self._client
        if self._client_factory is not None:
            self._client = self._client_factory()
            return self._client
        try:
            from google.cloud import storage
        except ImportError as exc:
            raise StorageError(
                "google-cloud-storage is required when GCS_BUCKET is configured."
            ) from exc
        self._client = storage.Client()
        return self._client

    def build_blob_name(
        self,
        *,
        scope: str,
        owner_id: int | None,
        digest: str,
        extension: str,
    ) -> str:
        ext = extension if extension.startswith(".") else f".{extension}"
        safe_ext = "".join(ch for ch in ext.lower() if ch.isalnum() or ch == ".")[:12] or ".bin"
        if scope == "private" and owner_id is not None:
            return f"{self.prefix}/private/user-{int(owner_id)}/{digest}{safe_ext}"
        return f"{self.prefix}/public/{digest}{safe_ext}"

    def save_bytes(
        self,
        raw: bytes,
        *,
        scope: str,
        owner_id: int | None,
        digest: str,
        extension: str,
        content_type: str,
    ) -> tuple[bytes, str | None]:
        """Persist file bytes and return `(db_bytes_to_store, gcs_uri_or_none)`."""
        if not self.enabled:
            return compress_db_blob(raw), None
        blob_name = self.build_blob_name(
            scope=scope, owner_id=owner_id, digest=digest, extension=extension
        )
        try:
            client = self._get_client()
            bucket = client.bucket(self.bucket_name)
            blob = bucket.blob(blob_name)
            blob.upload_from_string(raw, content_type=content_type)
        except Exception as exc:
            raise StorageError(
                "تعذّر حفظ الملف في Google Cloud Storage. / Failed to upload file to Google Cloud Storage."
            ) from exc
        return b"", f"gs://{self.bucket_name}/{blob_name}"

    def read_bytes(
        self,
        *,
        gcs_uri: str | None,
        db_blob: bytes | memoryview | None,
    ) -> bytes | None:
        """Read file bytes from GCS when present, otherwise fall back to PostgreSQL bytea."""
        if gcs_uri:
            bucket_name, blob_name = parse_gcs_uri(gcs_uri)
            try:
                client = self._get_client()
                blob = client.bucket(bucket_name).blob(blob_name)
                return blob.download_as_bytes()
            except Exception as exc:
                raise StorageError(
                    "تعذّر تحميل الملف من Google Cloud Storage. / Failed to read file from Google Cloud Storage."
                ) from exc
        if db_blob is not None:
            raw = bytes(db_blob)
            if raw:
                return decompress_db_blob(raw)
        return None

    def delete_object(self, gcs_uri: str | None) -> bool:
        """Delete an object from GCS if `gcs_uri` is set. Returns True if deleted."""
        if not gcs_uri:
            return False
        bucket_name, blob_name = parse_gcs_uri(gcs_uri)
        try:
            client = self._get_client()
            blob = client.bucket(bucket_name).blob(blob_name)
            if hasattr(blob, "exists") and not blob.exists():
                return False
            blob.delete()
            return True
        except Exception as exc:
            # Treat missing objects as already deleted; surface unexpected storage errors.
            if exc.__class__.__name__ == "NotFound":
                return False
            raise StorageError(
                "تعذّر حذف الملف من Google Cloud Storage. / Failed to delete file from Google Cloud Storage."
            ) from exc

    def status(self) -> dict[str, Any]:
        return {
            "backend": "gcs" if self.enabled else "postgres",
            "bucket": self.bucket_name or None,
        }
