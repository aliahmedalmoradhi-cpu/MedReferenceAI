"""Pluggable durable binary storage backend for MedReference AI (Phase 4 — $0 to 1 TB+ scalable).

Supported backends behind a single zero-rewrite interface (persisted in `books.gcs_uri`):
- `hf_dataset` (`hf://datasets/<owner>/<repo>/<path>`):
    PRIMARY $0/month backend using Hugging Face Free Private Dataset (100 GB free private storage,
    $0 egress, 2-level SHA-256 sharding `<prefix>/blobs/<sha[:2]>/<sha><ext>` respecting HF's
    <10k files/folder limit, and automatic content-addressed deduplication).
- `s3` (`s3://<bucket>/<key>`):
    S3-compatible object storage (Cloudflare R2, Backblaze B2, AWS S3, MinIO) for seamless
    100 GB -> 1 TB+ scaling with zero code changes.
- `gcs` (`gs://<bucket>/<blob>`):
    Google Cloud Storage (legacy / optional cloud backend).
- `postgres` (`books.pdf` bytea with lossless `MREFZ1` zlib compression):
    Zero-config fallback when no external storage backend is configured.

Legacy records stored in PostgreSQL `books.pdf` (with `gcs_uri IS NULL`) always remain transparently
readable regardless of the active backend.
"""
from __future__ import annotations

import os
import zlib
from io import BytesIO
from typing import Any


_ZLIB_MAGIC = b"MREFZ1"
_COMPRESS_MIN_BYTES = 2048


def compress_db_blob(raw: bytes) -> bytes:
    """Losslessly compress a payload only when it saves >=10% space."""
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
    """Raised when durable external storage fails."""


def parse_gcs_uri(uri: str) -> tuple[str, str]:
    """Parse `gs://bucket/path/to/object` into `(bucket, blob_name)`."""
    if not isinstance(uri, str) or not uri.startswith("gs://"):
        raise StorageError("Invalid GCS URI.")
    without_scheme = uri[5:]
    bucket, sep, blob = without_scheme.partition("/")
    if not bucket or not sep or not blob:
        raise StorageError("Incomplete GCS URI.")
    return bucket, blob


def parse_storage_uri(uri: str) -> tuple[str, str, str]:
    """Parse a storage URI into `(backend, target, key)`.

    Supports:
    - `hf://datasets/<owner>/<repo>/<path/in/repo>` -> `('hf_dataset', '<owner>/<repo>', '<path/in/repo>')`
    - `s3://<bucket>/<key>`                         -> `('s3', '<bucket>', '<key>')`
    - `gs://<bucket>/<blob>`                        -> `('gcs', '<bucket>', '<blob>')`
    """
    if not isinstance(uri, str) or not uri.strip():
        raise StorageError("Empty storage URI.")
    if uri.startswith("gs://"):
        b, k = parse_gcs_uri(uri)
        return "gcs", b, k
    if uri.startswith("s3://"):
        rest = uri[5:]
        bucket, sep, key = rest.partition("/")
        if not bucket or not sep or not key:
            raise StorageError("Incomplete S3 URI.")
        return "s3", bucket, key
    if uri.startswith("hf://datasets/"):
        rest = uri[len("hf://datasets/"):]
        parts = rest.split("/", 2)
        if len(parts) != 3 or not all(p.strip() for p in parts):
            raise StorageError("Incomplete Hugging Face Dataset URI.")
        return "hf_dataset", f"{parts[0]}/{parts[1]}", parts[2]
    raise StorageError("Unsupported storage URI scheme.")


class StorageBackend:
    """Unified pluggable storage abstraction over HF Private Dataset, S3/R2/B2, GCS, and PostgreSQL."""

    def __init__(
        self,
        bucket_name: str | None = None,
        prefix: str | None = None,
        client_factory: Any = None,
        *,
        backend_override: str | None = None,
        hf_repo: str | None = None,
        hf_token: str | None = None,
        hf_api_factory: Any = None,
        s3_bucket: str | None = None,
        s3_endpoint: str | None = None,
        s3_client_factory: Any = None,
    ) -> None:
        self._bucket_override = bucket_name
        self._prefix_override = prefix
        self._client_factory = client_factory
        self._client: Any = None

        self._backend_override = backend_override
        self._hf_repo_override = hf_repo
        self._hf_token_override = hf_token
        self._hf_api_factory = hf_api_factory
        self._hf_api: Any = None

        self._s3_bucket_override = s3_bucket
        self._s3_endpoint_override = s3_endpoint
        self._s3_client_factory = s3_client_factory
        self._s3_client: Any = None

    @property
    def bucket_name(self) -> str:
        if self._bucket_override is not None:
            return self._bucket_override.strip()
        return os.getenv("GCS_BUCKET", "").strip()

    @property
    def hf_repo(self) -> str:
        if self._hf_repo_override is not None:
            return self._hf_repo_override.strip()
        return os.getenv("HF_STORAGE_REPO", "").strip()

    @property
    def hf_token(self) -> str:
        if self._hf_token_override is not None:
            return self._hf_token_override.strip()
        return (os.getenv("HF_STORAGE_TOKEN") or os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_HUB_TOKEN") or "").strip()

    @property
    def s3_bucket(self) -> str:
        if self._s3_bucket_override is not None:
            return self._s3_bucket_override.strip()
        return os.getenv("S3_BUCKET", "").strip()

    @property
    def s3_endpoint(self) -> str:
        if self._s3_endpoint_override is not None:
            return self._s3_endpoint_override.strip()
        return os.getenv("S3_ENDPOINT_URL", "").strip()

    @property
    def prefix(self) -> str:
        raw = (
            self._prefix_override
            if self._prefix_override is not None
            else os.getenv("STORAGE_PREFIX") or os.getenv("GCS_PREFIX", "medref-uploads")
        )
        return raw.strip().strip("/") or "medref-uploads"

    @property
    def active_backend(self) -> str:
        mode = (
            self._backend_override
            if self._backend_override is not None
            else os.getenv("STORAGE_BACKEND", "auto")
        ).strip().lower()
        if mode == "hf_dataset" and self.hf_repo and (self.hf_token or self._hf_api_factory is not None):
            return "hf_dataset"
        if mode == "s3" and self.s3_bucket:
            return "s3"
        if mode == "gcs" and self.bucket_name:
            return "gcs"
        if mode == "postgres":
            return "postgres"
        # Auto-detect priority: HF Private Dataset ($0 / 100 GB) -> S3/R2/B2 -> GCS -> Postgres
        if self.hf_repo and (self.hf_token or self._hf_api_factory is not None):
            return "hf_dataset"
        if self.s3_bucket:
            return "s3"
        if self.bucket_name:
            return "gcs"
        return "postgres"

    @property
    def enabled(self) -> bool:
        return self.active_backend != "postgres"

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

    def _get_hf_api(self):
        if self._hf_api is not None:
            return self._hf_api
        if self._hf_api_factory is not None:
            self._hf_api = self._hf_api_factory()
            return self._hf_api
        try:
            from huggingface_hub import HfApi
        except ImportError as exc:
            raise StorageError(
                "huggingface-hub is required when HF_STORAGE_REPO is configured."
            ) from exc
        if not self.hf_token:
            raise StorageError("HF_TOKEN / HF_STORAGE_TOKEN is required for HF Private Dataset storage.")
        self._hf_api = HfApi(token=self.hf_token)
        return self._hf_api

    def _get_s3_client(self):
        if self._s3_client is not None:
            return self._s3_client
        if self._s3_client_factory is not None:
            self._s3_client = self._s3_client_factory()
            return self._s3_client
        try:
            import boto3
        except ImportError as exc:
            raise StorageError(
                "boto3 is required when S3_BUCKET / Cloudflare R2 / Backblaze B2 is configured."
            ) from exc
        kwargs: dict[str, Any] = {
            "region_name": os.getenv("S3_REGION", "auto").strip() or "auto",
        }
        if self.s3_endpoint:
            kwargs["endpoint_url"] = self.s3_endpoint
        ak = os.getenv("S3_ACCESS_KEY_ID", "").strip()
        sk = os.getenv("S3_SECRET_ACCESS_KEY", "").strip()
        if ak and sk:
            kwargs["aws_access_key_id"] = ak
            kwargs["aws_secret_access_key"] = sk
        self._s3_client = boto3.client("s3", **kwargs)
        return self._s3_client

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

    def build_content_key(self, *, digest: str, extension: str) -> str:
        """2-level SHA-256 sharded path (`<prefix>/blobs/<sha[:2]>/<sha><ext>`).

        Deduplicates identical files across users/scopes and keeps every directory well
        under Hugging Face Hub's 10,000 entries/folder recommendation.
        """
        clean_digest = "".join(ch for ch in str(digest).lower() if ch in "0123456789abcdef")[:64] or "00"
        shard = clean_digest[:2].ljust(2, "0")
        ext = extension if extension.startswith(".") else f".{extension}"
        safe_ext = "".join(ch for ch in ext.lower() if ch.isalnum() or ch == ".")[:12] or ".bin"
        return f"{self.prefix}/blobs/{shard}/{clean_digest}{safe_ext}"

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
        """Persist file bytes and return `(db_bytes_to_store, storage_uri_or_none)`."""
        backend = self.active_backend
        if backend == "postgres":
            return compress_db_blob(raw), None

        if backend == "hf_dataset":
            payload = compress_db_blob(raw)
            rel_path = self.build_content_key(digest=digest, extension=extension)
            uri = f"hf://datasets/{self.hf_repo}/{rel_path}"
            try:
                api = self._get_hf_api()
                exists = False
                if hasattr(api, "file_exists"):
                    exists = bool(api.file_exists(repo_id=self.hf_repo, filename=rel_path, repo_type="dataset"))
                if not exists:
                    api.upload_file(
                        path_or_fileobj=BytesIO(payload),
                        path_in_repo=rel_path,
                        repo_id=self.hf_repo,
                        repo_type="dataset",
                        commit_message=f"store blob {digest[:12]}",
                    )
            except StorageError:
                raise
            except Exception as exc:
                raise StorageError(
                    "تعذّر حفظ الملف في Hugging Face Private Dataset. / Failed to upload file to HF Private Dataset."
                ) from exc
            return b"", uri

        if backend == "s3":
            payload = compress_db_blob(raw)
            key = self.build_content_key(digest=digest, extension=extension)
            uri = f"s3://{self.s3_bucket}/{key}"
            try:
                s3 = self._get_s3_client()
                exists = False
                if hasattr(s3, "head_object"):
                    try:
                        s3.head_object(Bucket=self.s3_bucket, Key=key)
                        exists = True
                    except Exception:
                        exists = False
                if not exists:
                    s3.put_object(
                        Bucket=self.s3_bucket,
                        Key=key,
                        Body=payload,
                        ContentType=content_type,
                    )
            except StorageError:
                raise
            except Exception as exc:
                raise StorageError(
                    "تعذّر حفظ الملف في التخزين السحابي (S3/R2/B2). / Failed to upload file to S3-compatible storage."
                ) from exc
            return b"", uri

        # GCS backend (legacy & preserved)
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
        """Read file bytes from external URI (HF/S3/GCS) when present, else PostgreSQL bytea."""
        if gcs_uri:
            scheme, target, key = parse_storage_uri(gcs_uri)
            if scheme == "hf_dataset":
                try:
                    api = self._get_hf_api()
                    if hasattr(api, "download_bytes"):
                        data = api.download_bytes(repo_id=target, filename=key, repo_type="dataset")
                    else:
                        from huggingface_hub import hf_hub_download
                        local_path = hf_hub_download(
                            repo_id=target,
                            filename=key,
                            repo_type="dataset",
                            token=self.hf_token or None,
                        )
                        with open(local_path, "rb") as fh:
                            data = fh.read()
                    return decompress_db_blob(bytes(data))
                except StorageError:
                    raise
                except Exception as exc:
                    raise StorageError(
                        "تعذّر تحميل الملف من Hugging Face Private Dataset. / Failed to read file from HF Private Dataset."
                    ) from exc

            if scheme == "s3":
                try:
                    s3 = self._get_s3_client()
                    resp = s3.get_object(Bucket=target, Key=key)
                    body = resp["Body"].read() if hasattr(resp["Body"], "read") else bytes(resp["Body"])
                    return decompress_db_blob(bytes(body))
                except StorageError:
                    raise
                except Exception as exc:
                    raise StorageError(
                        "تعذّر تحميل الملف من التخزين السحابي (S3/R2/B2). / Failed to read file from S3-compatible storage."
                    ) from exc

            # GCS
            try:
                client = self._get_client()
                blob = client.bucket(target).blob(key)
                return decompress_db_blob(blob.download_as_bytes())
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
        """Delete an external object (HF/S3/GCS) if `gcs_uri` is set. Returns True if deleted."""
        if not gcs_uri:
            return False
        scheme, target, key = parse_storage_uri(gcs_uri)
        if scheme == "hf_dataset":
            try:
                api = self._get_hf_api()
                if hasattr(api, "file_exists") and not api.file_exists(repo_id=target, filename=key, repo_type="dataset"):
                    return False
                api.delete_file(
                    path_in_repo=key,
                    repo_id=target,
                    repo_type="dataset",
                    commit_message=f"delete blob {os.path.basename(key)[:16]}",
                )
                return True
            except Exception as exc:
                if "404" in str(exc) or exc.__class__.__name__ in {"EntryNotFoundError", "NotFound"}:
                    return False
                raise StorageError(
                    "تعذّر حذف الملف من Hugging Face Private Dataset. / Failed to delete file from HF Private Dataset."
                ) from exc

        if scheme == "s3":
            try:
                s3 = self._get_s3_client()
                s3.delete_object(Bucket=target, Key=key)
                return True
            except Exception as exc:
                raise StorageError(
                    "تعذّر حذف الملف من التخزين السحابي (S3/R2/B2). / Failed to delete file from S3-compatible storage."
                ) from exc

        # GCS
        try:
            client = self._get_client()
            blob = client.bucket(target).blob(key)
            if hasattr(blob, "exists") and not blob.exists():
                return False
            blob.delete()
            return True
        except Exception as exc:
            if exc.__class__.__name__ == "NotFound":
                return False
            raise StorageError(
                "تعذّر حذف الملف من Google Cloud Storage. / Failed to delete file from Google Cloud Storage."
            ) from exc

    def status(self) -> dict[str, Any]:
        backend = self.active_backend
        if backend == "hf_dataset":
            return {"backend": "hf_dataset", "bucket": self.hf_repo}
        if backend == "s3":
            return {"backend": "s3", "bucket": self.s3_bucket}
        if backend == "gcs":
            return {"backend": "gcs", "bucket": self.bucket_name}
        return {"backend": "postgres", "bucket": None}

    def capacity_details(self) -> dict[str, Any]:
        """Return capacity & scaling metadata without exposing secrets."""
        backend = self.active_backend
        override_gb = os.getenv("STORAGE_QUOTA_GB", "").strip()
        if override_gb:
            try:
                quota_gb = max(0.5, float(override_gb))
            except ValueError:
                quota_gb = 100.0
        elif backend == "hf_dataset":
            quota_gb = 100.0  # HF Hub Free Private Storage verified limit (2026)
        elif backend == "s3":
            quota_gb = 1024.0  # R2/B2/S3 scalable to 1 TB+
        elif backend == "gcs":
            quota_gb = 5.0
        else:
            quota_gb = 0.5  # Supabase Free PostgreSQL 500 MB
        return {
            "backend": backend,
            "target": self.status()["bucket"],
            "external": backend != "postgres",
            "quota_gb": quota_gb,
            "quota_bytes": int(quota_gb * 1024 * 1024 * 1024),
            "scalable_to_1tb": backend in ("hf_dataset", "s3", "gcs"),
        }
