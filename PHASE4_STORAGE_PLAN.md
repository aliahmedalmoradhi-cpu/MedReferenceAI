# MedReference AI — Phase 4 Zero-Dollar Scalable Storage Architecture (100 GB Free → 1 TB+)

**Implemented:** 2026-12-29 (Phase 4 on `dev/phase4-storage-and-scalability` — **\$0.00/month Budget Enforced**)  
**Verified Free Capacity:** **100 GB** private storage via **Hugging Face Free Private Dataset** (5× the 20 GB target, \$0 egress, no credit card required) + **500 MB** Supabase Free PostgreSQL strictly for structured metadata & FTS search.  
**1 TB+ Expansion:** Built-in `s3` driver (`Cloudflare R2` / `Backblaze B2` / `AWS S3`) + HF PRO (`1 TB` for \$9/mo) switchable via environment variables with **zero code rewrites**.

---

## 1. Core Architecture Principle: Separate Structured Index from Binary Payloads

| Data Tier | Storage Engine | Free Capacity (\$0/mo) | Scaling Limit (Zero Rewrite) | Operational Notes |
| --- | --- | --- | --- | --- |
| **Tier 1 — Hot Structured Data & Text Search** (`users`, `books` metadata + `gcs_uri`, `chunks.body` + GIN FTS, `bank_items`, `chats`, `usage`, `mcq_reviews`, `app_settings`, `password_resets`, `quota_requests`) | **Supabase Free PostgreSQL** | **500 MB** | 8 GB+ (Supabase Pro when needed) | Zero binary PDFs in DB (`books.pdf = b""`) & `0 B` local `chunks.vec` keep Supabase Free fast and lean for thousands of references. |
| **Tier 2 — Binary References & Uploads** (PDFs, DOCX, images, `JSONL.GZ`) | **Hugging Face Free Private Dataset** (`STORAGE_BACKEND=hf_dataset`, `HF_STORAGE_REPO`, `HF_TOKEN`) | **100 GB Private** (\$0 egress!) | **1 TB** (HF PRO \$9/mo) or **Unlimited 1 TB+** via `STORAGE_BACKEND=s3` (Cloudflare R2 / Backblaze B2) | 2-level SHA-256 sharding (`blobs/<sha[:2]>/<sha><ext>`) respects HF `<10k files/folder` limit; `MREFZ1` lossless compression + cross-user binary dedup + dedup-safe delete. |
| **Tier 3 — Large External Clinical Encyclopedias** (UpToDate / AMBOSS / BMJ / Lexidrug 2 GB+ SQLite) | **HF Private Dataset** (`Bashar2584/MedReferenceAI-ClinicalDB`) | Included in **100 GB Free** | 1 TB+ | Never imported into Supabase Postgres; synced read-only. |

> **Verified Hugging Face Hub Free Private Storage Limits (Official Docs, Dec 2026):**
> - Account Private Storage Quota: **100 GB** (Free) | **1 TB** (PRO \$9/mo) | **\$18/TB/mo** overage on paid plans.
> - Per-folder recommendation: `< 10,000` entries (handled automatically by 2-level hex sharding: up to 2.56M blobs).
> - Per-repo recommendation: `< 100,000` files; max single file: `200 GB` recommended (`500 GB` hard cap).
> - Note: Deleting files on HF Hub removes pointers immediately; reclaiming LFS history space periodically uses `super_squash_history` (quota reflects within 36h).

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
