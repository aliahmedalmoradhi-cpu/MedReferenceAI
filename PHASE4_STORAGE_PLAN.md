# MedReference AI — Phase 4 Storage Scaling Plan (10–20 GB → 1 TB+)

**Prepared:** 2026-12-29 (Phase 3 / P1 Deliverable — Design & Preparation Only; Zero Paid Services Activated)  
**Target Capacity:** Initial **10–20 GB**, scaling seamlessly to **50 GB → 100 GB → 500 GB → 1 TB+** without rebuilding the platform or changing URLs.

---

## 1. Core Architecture Principle: Separate Structured Index from Binary Payloads

| Data Tier | Storage Engine | Target Size (Even at 1 TB Total) | Why |
| --- | --- | --- | --- |
| **Tier 1 — Hot Structured Data & Text Search** (`users`, `books` metadata + `object_uri`, `chunks.body` + GIN FTS, `bank_items`, `chats`, `usage`, `mcq_reviews`, `app_settings`, `password_resets`, `quota_requests`) | **Supabase PostgreSQL** (unchanged) | **0.5 GB – 6 GB** | Fast ACID queries, instant backups, zero `bytea` bloat; stays within low-cost Postgres tiers even when binary references exceed 1 TB. |
| **Tier 2 — Binary References & Exam Scans** (raw PDFs, DOCX, medical images, `JSONL.GZ` archives, `bank_scans` WebP) | **Cloudflare R2** (Primary recommendation) or **Backblaze B2** via `StorageBackend` | **10 GB → 1 TB+** | S3-compatible object storage with **\$0 egress** (R2), linear pay-as-you-go cost, and zero Postgres vacuum/bloat penalty. |
| **Tier 3 — Read-Only Large Clinical Encyclopedias** (e.g., 2 GB+ SQLite dataset: UpToDate, AMBOSS, BMJ, Lexidrug) | **Hugging Face Private Dataset** (`Bashar2584/MedReferenceAI-ClinicalDB`) or **Cloudflare R2** | **2 GB – 50 GB** | Downloaded/synced read-only onto container `/tmp` or queried via chunked shards without ever importing 2 GB of raw blobs into Supabase Postgres. |

---

## 2. Exact Cost Scaling Projection (Zero Vendor Lock-In)

| Total Binary Storage | Cloudflare R2 (10 GB Free + \$0.015/GB, **\$0 Egress**) | Backblaze B2 (10 GB Free + \$0.006/GB) | HF Private Dataset (Free ~100 GB / PRO \$9/mo for 1 TB) |
| --- | --- | --- | --- |
| **10 GB** | **\$0.00 / mo** | **\$0.00 / mo** | **\$0.00 / mo** |
| **20 GB** | **\$0.15 / mo** | **\$0.06 / mo** | **\$0.00 / mo** |
| **50 GB** | **\$0.60 / mo** | **\$0.24 / mo** | **\$0.00 / mo** |
| **100 GB** | **\$1.35 / mo** | **\$0.54 / mo** | **\$0.00 – \$9.00 / mo** |
| **500 GB** | **\$7.35 / mo** | **\$2.94 / mo** | **\$9.00 / mo** (HF PRO) |
| **1 TB (1,024 GB)** | **\$15.21 / mo** | **\$6.08 / mo** | **\$9.00 / mo** (HF PRO) |

*(Supabase PostgreSQL stays on Free 500 MB initially thanks to P1 `chunks.vec` zero-byte savings + `MREFZ1` compression, upgrading to Supabase Pro \$25/mo only when text `chunks.body` + indexes exceed 500 MB.)*

---

## 3. Phase 4 Implementation Steps (Zero-Downtime Migration Blueprint)

1. **Extend [`StorageBackend`](file:///home/antigravity/aliahmedalmoradhi-cpu/MedReferenceAI/storage_backend.py) with an S3/R2 Driver (`boto3`):**
   - Reuse existing `books.gcs_uri` column (storing `s3://<bucket>/<key>` or `r2://<bucket>/<key>` alongside existing `gs://...` support — **zero schema change required!**).
   - Environment variables (set only in Phase 4 when approved): `STORAGE_BACKEND=r2`, `S3_ENDPOINT_URL`, `S3_BUCKET`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`.
2. **Pre-Migration Baseline Audit:**
   - Call the newly added P1 endpoint `GET /api/admin/storage-stats` to capture exact `books_pdf_bytes`, `chunks_body_bytes`, `chunks_vec_bytes`, `scans_img_bytes`, and `duplicate_digest_groups`.
   - Take a verified live Supabase backup via `scripts/backup_supabase_db.sh`.
3. **Dual-Read, New-Write-External Cutover:**
   - All **new** uploads write binary payloads directly to R2 (`books.pdf = b""`, `books.gcs_uri = "r2://..."`), while existing rows with `gcs_uri IS NULL` continue reading seamlessly from PostgreSQL `books.pdf` (including P1 `MREFZ1`-compressed blobs).
4. **Checksum-Verified Background Offload Script (`scripts/migrate_blobs_to_r2.py` — Phase 4):**
   - Streams existing `books` rows in batches of 20:
     1. Unpacks `books.pdf` via `decompress_db_blob()`.
     2. Uploads to R2 keyed by content digest (`<prefix>/blobs/<sha256><ext>` → **automatic cross-user binary deduplication!**).
     3. Re-reads SHA-256 / ETag from R2 to confirm 100% integrity.
     4. Updates `books SET gcs_uri = %s, pdf = ''::bytea WHERE id = %s`.
   - Optionally runs the same verified offload for `bank_scans.img` (storing URI pointer while keeping `bank_scans` backward-compatible).
5. **Post-Migration Reclaim & Verification:**
   - Verify 100% of `/api/books/<id>/original` downloads and search results before running non-blocking `VACUUM` to reclaim PostgreSQL space.
   - Keep the pre-migration backup snapshot archived for 30 days.
