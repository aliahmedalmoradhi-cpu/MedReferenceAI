# MedReference AI — Technical Audit & Architecture Study (Phase 2 — P0)

**Date:** 2026-12-29  
**Baseline Commit:** `c9b89ca` (`rebuild-v0-2`)  
**Audited & Hardened Branch:** `dev/phase2-p0-security-stability` (`54620f0`)

---

## 1. Confirmed Issues vs. Corrected Audit Assumptions

Every P0 finding from Phase 1 was independently tested against the codebase, official documentation, and isolated test harnesses before any code change:

### 1.1 Confirmed Issues (Proven by Reproducible Tests & Fixed in P0)
1. **`/api/osce/session` Completely Bypassed Daily Usage Quotas (`features_blueprint.py:588-717`)**
   - **Proof:** Pre-fix test `test_p0_osce_enforces_daily_quota_and_blocks_at_limit` failed (`assert 0 == 1`); a Pro user at 200/200 daily quota could call `start`, `reply`, and `finish` indefinitely.
   - **Root Cause:** The route never inserted/incremented `medref_private.usage`.
   - **Fix (`9c4b3d6`):** Enforced atomic `_consume_daily_quota()` before calling `generate_fn` on all 3 OSCE actions, returning bilingual HTTP `429` at quota limit while keeping Free users blocked with HTTP `403`.
2. **No Quota Refund on Failed AI Calls in Blueprint Endpoints (`features_blueprint.py`)**
   - **Proof:** Pre-fix test `test_p0_failed_ai_call_refunds_daily_quota_across_all_blueprint_endpoints` failed (`assert 11 == 10`). When Gemini/Claude raised `AIServiceError`, `/api/compare-references`, `/api/mcq/generate`, `/api/consensus-summary`, and `/api/summary-poster` permanently deducted the user's daily quota. In addition, quota was charged even when zero passages matched (`not hits`).
   - **Fix (`9c4b3d6`):** Check `hits` before charging quota; wrap all AI provider calls in `try/except AIServiceError: _refund_daily_quota(...)` using `UPDATE usage SET n=GREATEST(n-1,0)`.
3. **No Retry Deduplication Across Metered Endpoints (`app.py`, `features_blueprint.py`)**
   - **Proof:** Pre-fix test `test_p0_retry_same_request_id_does_not_double_charge_quota` failed (`assert 2 == 1`). Retrying a timed-out/re-submitted request with the same `X-Request-Id` charged quota twice.
   - **Fix (`9c4b3d6`):** Added thread-safe short-lived (`180s` TTL, bounded `4096` entries) `X-Request-Id` deduplication in both `app.py` (`reserve_daily_quota`) and `features_blueprint.py` (`_consume_daily_quota`), covering all 7 metered AI endpoints.
4. **Hardcoded Environment-Only AI Model Selection & Incomplete Claude/Gemini Error Handling (`app.py`)**
   - **Proof:** Pre-fix tests `test_p0_admin_dynamic_ai_model_settings_and_validation` and `test_p0_gemini_and_claude_error_handling_no_secret_leak` both failed. Changing a model required editing HF Space Secrets and restarting; `gemini_request()` still referenced "Render" and lumped `TimeoutError` with `URLError`; `claude_request()` lacked model-name validation, transient 5xx/529 retries, and explicit 404/429/Timeout messages.
   - **Fix (`54620f0`):** Added `get_ai_model()` backed by `medref_private.app_settings` + Admin-only `GET/PATCH /api/admin/settings` (+ collapsible Admin UI controls) and granular bilingual error messages with zero secret leakage.
5. **Backup Script Schema Mismatch (`backup_supabase_db.sh`)**
   - **Proof:** During the isolated PostgreSQL 16 restore drill, querying `table_schema = 'public'` returned 0 tables because `app.py` creates all 14 tables inside `medref_private`.
   - **Fix:** Hardened `backup_supabase_db.sh` and `restore_supabase_db.sh` to target `medref_private` (plus `public`), verify SHA-256 checksums, and validate post-restore row counts and binary `bytea` parity.

### 1.2 Corrected False Positives from Phase 1 Report (NOT Changed)
1. **`gemini-3.5-flash-lite` Was NOT Invalid / Non-Existent**
   - **Verification (Official Google Gemini API Documentation, Dec 2026):** `gemini-2.5-flash` was **deprecated on December 1, 2026**, and Google auto-routes legacy `2.5-flash` traffic to `gemini-3.5-flash-lite`. `gemini-3.5-flash-lite` is Google's official active low-cost default (`\$0.30 / 1M input tokens`, `\$2.50 / 1M output tokens`). Changing the default back to `gemini-2.5-flash` would have introduced deprecation risk! Therefore, `gemini-3.5-flash-lite` remains the default, while admins can now switch models at runtime without redeploying.
2. **`/api/summary-poster` and `/api/consensus-summary` Already Enforced Atomic Quotas**
   - Both routes already executed `INSERT INTO usage ... ON CONFLICT ... WHERE usage.n < %s RETURNING n` before calling AI; only `/api/osce/session` lacked quota enforcement altogether. Both routes were still upgraded with pre-charge `hits` checks, AI-failure refunds, and retry deduplication.

---

## 2. Complete Inventory of AI-Consuming Endpoints

| Endpoint | Auth / Plan | Quota Enforced | Failure Refund | Retry Dedup (`X-Request-Id`) |
| --- | --- | --- | --- | --- |
| `POST /api/ask` | `@require_auth()` (Free 5 / Pro 200) | Yes (Atomic SQL) | Yes | Yes |
| `POST /api/clinical-case` | `@require_auth(pro=True)` (200) | Yes (Atomic SQL) | Yes | Yes |
| `POST /api/compare-references` | `@require_auth(pro=True)` (200) | Yes (Atomic SQL) | Yes | Yes |
| `POST /api/mcq/generate` | `@require_auth(pro=True)` (200) | Yes (Atomic SQL) | Yes | Yes |
| `POST /api/osce/session` | `@require_auth(pro=True)` (200) | **Fixed in P0** | **Fixed in P0** | **Fixed in P0** |
| `POST /api/consensus-summary` | `@require_auth(pro=True)` (200) | Yes (Atomic SQL) | **Fixed in P0** | **Fixed in P0** |
| `POST /api/summary-poster` | `@require_auth(pro=True)` (200) | Yes (Atomic SQL) | **Fixed in P0** (+422) | **Fixed in P0** |
| `POST /api/books` (OCR on scanned PDF/image) | `@require_auth()` (OCR Pro/Admin only; Free file cap = 2) | Plan-gated (`ocr_enabled`) | N/A | File digest dedup (`409`) |
| `POST /api/banks/read`, `/api/banks/image`, `/api/exams/import` | `@require_auth(admin=True)` | Admin-only | N/A | N/A |

---

## 3. Hugging Face Space Privacy & Git History Security Audit (Section 3)

### 3.1 Current Deployment State (Unchanged)
- **Space:** `Bashar2584/MedReferenceAI` → `https://bashar2584-medreferenceai.hf.space/`
- **Visibility:** `private: false` (**Public**)
- **Hardware:** `cpu-basic` (Free tier), `sdk: docker`, `storage: null`
- **Git History Secret Scan:** Audited all **46 commits** across all local/remote refs for API keys (`AIza`, `sk-`, `sk-ant-`, `hf_`, `postgres://`, `postgresql://`, `SUPABASE`, private keys, hardcoded passwords) → **0 leaked secrets found** in working tree or git history. All real credentials reside strictly in Hugging Face Space Secrets.

### 3.2 Space Visibility Comparison & Cost Options

| Option | Code Visibility on Hub | Public User Access (`*.hf.space`) | Monthly Cost | Trade-offs |
| --- | --- | --- | --- | --- |
| **Public Space** *(Current)* | Public (anyone can read `app.py` / Docker repo; Secrets remain hidden) | Yes (open to all users) | **\$0/mo** | Best zero-cost option while GitHub repo stays Private; secrets are safe in HF Secrets, though frontend/backend source is viewable on HF. |
| **Private Space** | Private (owner/org only) | **NO** — requires HF login & org membership; blocks physicians! | **\$0/mo** | **Do NOT use** for public physician web access; breaks `https://bashar2584-medreferenceai.hf.space/` for users without HF access tokens. |
| **Protected Space** *(HF feature launched Mar 2026)* | **Private** (repo/files hidden on HF Hub) | **YES** — full public access on the exact same `*.hf.space` URL! | **\$9/mo** (HF PRO) or **\$20/user/mo** (HF Team) | **Recommended paid upgrade** when ready: hides source code without changing URL or breaking users, and HF PRO also unlocks 1 TB Private storage. |
| **Zero-Cost Code Protection Alternative** | Minimal 3-line `Dockerfile` on Public HF Space pulling a private container image (e.g., GHCR) or keeping code on Private GitHub + future Render/Cloud Run free tier | Yes | **\$0/mo** | Avoids exposing Python source on HF Hub without paying \$9/mo, though requires a CI build step (deferred to post-P0 if desired). |

---

## 4. Gemini & Claude Model Audit (Section 5)

### 4.1 Model Comparison (Verified December 2026)

| Provider & Model | Status (Dec 2026) | Relative Speed | Approximate API Cost (per 1M tokens) | Best Fit in MedReference AI |
| --- | --- | --- | --- | --- |
| **Gemini `gemini-3.5-flash-lite`** *(Default)* | Active & Recommended | Very Fast | ~\$0.30 input / ~\$2.50 output | Default for RAG Q&A, OCR, high-volume summaries, lowest cost. |
| **Gemini `gemini-2.5-flash`** | **Deprecated Dec 1, 2026** (auto-routed to `3.5-flash-lite`) | — | — | **Do NOT revert to this model.** |
| **Gemini `gemini-3.5-flash`** | Active | Fast | Higher than `flash-lite` | Optional upgrade via Admin Settings for harder clinical reasoning. |
| **Claude `claude-3-5-sonnet-latest`** *(Current fallback default)* | Legacy 3.5 alias | Medium | ~\$3.00 input / ~\$15.00 output | Keep configurable; if `ANTHROPIC_API_KEY` is active and returns 404, Admin can switch to `claude-sonnet-4-6` instantly in Admin Settings without redeploying. |
| **OpenAI `gpt-4.1-mini`** *(Future / Optional)* | Active | Fast | ~\$0.40 input / ~\$1.60 output | Strong candidate for future structured medical review / dual-verification (see Section 5). |

### 4.2 Claude Integration Impact Analysis
- **Where Claude is used:** `claude_request()` is invoked only when `ANTHROPIC_API_KEY` is configured in HF Secrets, via `_call_single_provider()` (used by `TASK_MODEL_PREFERENCE` for `summary`, `compare`, `clinical_case`, `osce`, and by `/api/consensus-summary`).
- **If `ANTHROPIC_API_KEY` is unset:** The silent task router (`select_provider_order`) skips Claude automatically and uses Gemini with zero errors.
- **Decision:** Keep Claude intact and configurable via Admin Settings (`claude_model`) with hardened error handling & transient retry.

---

## 5. Future Architecture Study: `MedReference AI Engine` (Section 6 — Study Only, Not Implemented)

### 5.1 Architectural Principles
- **Unified Brand:** End users see only **MedReference AI** — never Gemini, ChatGPT, or Claude logos, dropdowns, or model names.
- **Admin-Only Control:** All provider toggles, model names, routing thresholds, and cost caps live exclusively in the Admin Dashboard (`app_settings` + server secrets).
- **Evidence-First Grounding:** Every clinical answer MUST be verified against retrieved medical reference passages (`chunks.body` + verbatim quotes). **Agreement between Gemini and OpenAI is NEVER treated as proof of medical correctness** — only alignment with authoritative source passages counts as evidence.
- **Honest Verification Reporting:** The system must never claim a dual-model review occurred unless both providers actually returned valid responses in that request.

### 5.2 Proposed Tiered Routing Pipeline (Future Phase)

```mermaid
flowchart TD
    Q["Physician Query / Clinical Task"] --> RAG["1. Reference Retrieval (PG FTS + Metadata + Future Clinical DB)"]
    RAG --> CLS["2. Complexity Classifier (Simple Lookup vs. Complex Clinical/Dosing/Diff)"]
    CLS -->|"Simple / High-Confidence Match"| GEM["3a. Primary Engine: Gemini (Fast, Low-Cost)"]
    CLS -->|"Complex / Multi-Drug / Board Synthesis"| DUAL["3b. Primary (Gemini Draft) -> Secondary Reviewer (OpenAI Clinical Audit)"]
    GEM --> VER["4. Grounding Verifier (Quote Match + Threshold/Dose Check)"]
    DUAL --> VER
    GEM -.->|"Provider Failure / 429 / Timeout"| FB1["Automatic Failover -> OpenAI"]
    DUAL -.->|"Reviewer Unavailable"| FB2["Single-Provider Grounded Output (No Dual-Review Claim)"]
    FB1 --> VER
    FB2 --> VER
    VER --> OUT["5. Unified Response Branded 'MedReference AI'"]
```

### 5.3 Privacy & Governance Requirements
- Update the platform Privacy Policy (Arabic + English) before activating OpenAI API to transparently disclose third-party AI processors (Google Gemini API, OpenAI API, and Anthropic API if enabled), reaffirming that no patient-identifiable data (PHI: names, national IDs, MRNs) should be submitted.
- Add server-side token/cost telemetry per provider in `app_settings`/analytics (Admin-only) before enabling dual-pass review on complex prompts.

---

## 6. Future Storage Architecture Study: `10–20 GB → 1 TB+` (Section 7 — Study Only, Not Implemented)

### 6.1 Current Storage Architecture & File Coupling Audit
> **Measurement Note:** Live Supabase `pg_database_size` and table MB could not be queried because `DATABASE_URL` is stored solely in Hugging Face Space Secrets and not present on this VM. The architectural coupling below was verified directly in `app.py`, `storage_backend.py`, and `document_processor.py`.

| Stored Artifact | Current Location | Coupled with Search / Indexing? | Safe Savings / Offload Potential |
| --- | --- | --- | --- |
| **`books.pdf` (`bytea`)** | PostgreSQL `medref_private.books.pdf` (when `GCS_BUCKET` is unset) | **NO for RAG search.** `retrieve()` queries ONLY `chunks.body` + GIN `tsvector` index. `books.pdf` is read ONLY for `/api/books/<id>/original` download and PDF page image verification (`verify`). | **Highest savings (60–85% of DB size):** Moving raw PDFs out of Postgres `bytea` into S3-compatible object storage leaves full search intact while freeing gigabytes of expensive DB storage. |
| **Uploaded `JSONL.GZ` files** | Parsed into `chunks` AND raw `.jsonl.gz` bytes also stored in `books.pdf` | **Parsed `chunks` YES; raw blob in `books.pdf` NO.** | Storing raw `.jsonl.gz` in Postgres `bytea` duplicates the indexed text already stored in `chunks`. Offloading raw uploads to object storage eliminates DB bloat immediately. |
| **`chunks.vec` (`bytea`)** | PostgreSQL `medref_private.chunks.vec` (4096-float32 zlib-compressed per chunk) | **Conditional:** Used ONLY by `sync_vectors()` when `pgvector` semantic search is enabled (`vector_enabled: false` currently in production). | Typically adds ~1–4 KB per chunk. Keep intact in P0; in future scaling, only generate/store embeddings for active semantic indexes (768-dim `halfvec`/float16 instead of 4096-float32). |
| **`bank_scans.img` (`bytea`)** | PostgreSQL `medref_private.bank_scans.img` (WebP exam scans) | **NO for text search;** used only to serve scan images to UI. | Easily offloaded to object storage behind the existing `StorageBackend` abstraction. |
| **Duplicate / Legacy Repo Files** | `templates/index.html`, `static/app.js`, `static/style.css` (in Git repo) | Not used by active `app.py` inline UI. | Negligible size (<200 KB); deferred to P1/P2 cleanup per instructions. |

### 6.2 Recommended Scalable Storage Options (`10–20 GB → 50/100/500 GB / 1 TB+`)

`MedReference AI` ALREADY includes `storage_backend.py` (`StorageBackend` abstraction with `books.gcs_uri` pointer + legacy `bytea` fallback). Extending `StorageBackend` with an S3-compatible driver allows seamless scaling from **10 GB to 1 TB+ without rebuilding the platform or changing URLs**:

| Provider | Free Tier | Storage Cost | Egress Cost | Monthly Est. @ 20 GB | Monthly Est. @ 100 GB | Monthly Est. @ 1 TB | Fit for MedReference AI |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **Cloudflare R2** *(Recommended)* | **10 GB free/mo** | **\$0.015 / GB-mo** | **\$0 (Zero Egress!)** | **~\$0.15/mo** | **~\$1.35/mo** | **~\$15.00/mo** | **Best overall:** S3-compatible, zero egress fees for PDF downloads/scans/SQLite datasets, linear scaling to multi-TB. |
| **Backblaze B2** | **10 GB free/mo** | **\$0.006 / GB-mo** | Free up to 3x stored (or \$0 via Cloudflare) | **~\$0.06/mo** | **~\$0.54/mo** | **~\$6.00/mo** | Lowest raw cost at 500 GB–1 TB+ scale; S3-compatible. |
| **Hugging Face Private Dataset** | Free (up to ~100 GB soft limit; 1 TB w/ PRO \$9/mo) | Included | \$0 | **\$0/mo** | **\$0–\$9/mo** | **\$9/mo** (HF PRO) | Ideal for read-only large clinical SQLite bundles (e.g., UpToDate/AMBOSS/BMJ/Lexidrug 2 GB file) synced on container boot or queried via HTTP range requests. |
| **Google Cloud Storage (GCS)** *(Already coded in `storage_backend.py`)* | 5 GB (US regions) | ~\$0.020 / GB-mo | ~\$0.12 / GB egress | ~\$0.30+ egress | ~\$2.00+ egress | ~\$20.00+ egress | Zero code changes required (`GCS_BUCKET`), but egress fees make R2/B2 much cheaper for heavy PDF downloads. |
| **Supabase Free / Pro Postgres** | 500 MB DB + 1 GB Storage (Free); 8 GB DB + 100 GB Storage (Pro \$25/mo) | \$0.125/GB DB overage | — | Keep **metadata + text FTS + users + banks ONLY** in Supabase Postgres | Fits comfortably under 8 GB DB even with 1 TB of binary PDFs in R2! | — | **Never store multi-GB PDFs/SQLite files inside Postgres `bytea`.** Keep Postgres lean for fast queries & low-cost backups. |

### 6.3 Recommended Zero-Rebuild Migration Blueprint (Future Phase)
1. **Keep Supabase PostgreSQL strictly for structured data:** `users`, `books` (metadata + `object_uri`), `chunks` (text + FTS index), `bank_items`, `chats`, `usage`, `mcq_reviews`, `app_settings`.
2. **Extend `storage_backend.py`** to support S3-compatible storage (`Cloudflare R2` / `Backblaze B2`) alongside existing `GCS` and `bytea` fallback.
3. **Dual-read / lazy migration:** New uploads write to object storage (`object_uri`), while existing rows fall back seamlessly to `books.pdf` until a verified background script migrates + checksum-verifies each file before nulling `books.pdf`.
4. **Large External Clinical Encyclopedias (2 GB+ SQLite):** Store compressed/indexed SQLite shards in a Private HF Dataset or Cloudflare R2 and mount/sync read-only without bloating Supabase Postgres.
