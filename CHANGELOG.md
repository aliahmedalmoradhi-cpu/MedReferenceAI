# Changelog — MedReference AI

All notable changes to MedReference AI are documented in this file.

---

## [Unreleased — Phase 5 P2 Architecture, Soft Delete & SQLite FTS5] (`dev/phase5-p2-architecture-fts5`) — 2026-12-29
> **Status:** Tested in isolated environment & local PostgreSQL 16 only. **NOT merged to `rebuild-v0-2` and NOT deployed to Production; zero paid services; zero live data deleted.**

### Code Organization & Cleanup
- **Separated Frontend from `app.py` (`templates/index.html`, `static/medref.css`, `static/medref_core.js`):** Extracted ~3,467 lines of inline HTML/CSS/JS out of `app.py` (reducing `app.py` from `7,420` to `~4,180` lines) with content-hashed `?v=...` URLs, immutable 1-year browser caching, and gzip compression — zero design or feature changes.
- **Removed Dead Legacy Files:** Verified zero references across the entire codebase and deleted obsolete `static/app.js` and `static/style.css` stubs (and replaced the old `templates/index.html` stub).

### Data Protection & Trash Bin
- **Reference Soft Delete Trash & Restore (`app.py`, `templates/index.html`, `static/medref_core.js`):** Added non-destructive `books.deleted_at` / `deleted_by` columns and partial active unique index (`WHERE deleted_at = 0`). `DELETE /api/books/<id>` moves references to Trash by default; added `GET /api/books/trash`, `POST /api/books/<id>/restore`, and `DELETE /api/books/trash/<id>` (plus `?permanent=1`) with strict private/public ownership isolation and collapsible Library Trash UI.

### SQLite FTS5 Clinical Encyclopedias & External Indexing (\$0 Supabase Savings)
- **4 Clinical Encyclopedias Engine (`clinical_fts_engine.py`, `app.py`, `Dockerfile`):** Added `ClinicalEncyclopediaEngine` (UpToDate, AMBOSS, BMJ Best Practice, Lexidrug) using built-in SQLite FTS5 BM25 + lazy read-only sync from HF Private Dataset (`CLINICAL_DB_HF_REPO`, `.sqlite`/`.sqlite.gz`), exposing `GET /api/encyclopedias/status`, `GET /api/encyclopedias/search`, and grounded AI `/api/ask` integration (`book="encyclopedias"`, `enc:<source>`, or `include_encyclopedias=true`) with exact source/title/page citations and verbatim quotes.
- **External SQLite FTS5 Textbook Offloader (`clinical_fts_engine.py`, `app.py`):** Added `ExternalReferenceFTSIndex` (`EXTERNAL_FTS_PATH`, optional `EXTERNAL_FTS_ONLY=1`) storing 0 chunks in Supabase Postgres while keeping exact `book_id`, `page`, and `section_label` citations.

---

## [Unreleased — Phase 4 Zero-Dollar Scalable Storage] (`dev/phase4-storage-and-scalability`) — 2026-12-29
> **Status:** Tested in isolated environment & local PostgreSQL 16 only. **NOT merged to `rebuild-v0-2` and NOT deployed to Production; zero live data migrated; \$0 budget strictly enforced.**

### Scalable Zero-Dollar Storage (`100 GB Free → 1 TB+`)
- **Pluggable Multi-Backend `StorageBackend` (`storage_backend.py`, `requirements.txt`):** Added **Hugging Face Free Private Dataset** driver (`hf://datasets/<repo>/<path>`, **100 GB free private storage**, \$0 egress, 2-level SHA-256 sharding `blobs/<sha[:2]>/<sha><ext>`, lossless `MREFZ1` compression, content-addressed deduplication) and **S3-compatible** driver (`s3://<bucket>/<key>` for Cloudflare R2 / Backblaze B2 / AWS S3, ready for **1 TB+** with zero code rewrite), while preserving GCS & legacy PostgreSQL `books.pdf` readability.
- **Dedup-Safe External Deletion (`app.py`):** Added `_safe_delete_unreferenced_blob()` so deleting a book never deletes a shared content-addressed external blob still referenced by another user/scope.
- **Chunked Resumable Large-File Uploads (`app.py`):** Added `POST /api/uploads/init`, `PUT /api/uploads/<id>/chunk/<idx>`, `GET /api/uploads/<id>/status`, `POST /api/uploads/<id>/complete`, and `DELETE /api/uploads/<id>` (up to `200 MB` for Pro/Admin, instant SHA-256 duplicate block `409`, automatic resume after disconnects, integrity verification, and client-side automatic chunking for files `> 8 MB`).
- **Admin Storage & Capacity Monitor (`app.py`):** Enhanced `GET /api/admin/storage-stats` and added a collapsible Admin-only capacity monitor widget in `#adminUsersBox` tracking Supabase Free (`500 MB`) usage %, external quota (`100 GB` / `1 TB+`), `books.pdf`, `chunks`, `bank_scans`, and duplicate digests.
- **Gemini Free-Tier Enforcement & Future OpenAI Staging (`app.py`, `Dockerfile`):** Added `AI_FREE_TIER_ONLY=1` default in `Dockerfile` and `is_free_tier_ai_only()` + `openai_ready_status()` guards so paid OpenAI/Claude API calls are blocked until explicitly enabled while OpenAI remains staged and ready in `/api/admin/settings`.

---

## [Unreleased — Phase 3 P1] (`dev/phase3-p1-performance-accounts`) — 2026-12-29
> **Status:** Tested in isolated environment & local PostgreSQL 16 only. **NOT merged to `rebuild-v0-2` and NOT deployed to Production.**

### Database, Performance & Concurrency
- **Connection Pooling (`app.py`, `requirements.txt`):** Added fork-safe per-process `psycopg_pool.ConnectionPool` (`min_size=1`, `max_size=8`, `check_connection`) — **36.2x faster** on 50-query PostgreSQL 16 benchmark (`968.1 ms → 26.7 ms`).
- **Performance Indexes (`app.py`):** Added 7 non-destructive `CREATE INDEX IF NOT EXISTS` indexes across `chunks(book, page)`, `usage(day)`, `mcq_reviews`, `question_feedback`, `upgrade_requests`, `password_resets`, and `quota_requests`.
- **Multi-Worker DB-Backed Quota Deduplication (`app.py`, `features_blueprint.py`):** Persisted `X-Request-Id` deduplication in `medref_private.quota_requests` so retries across multiple Gunicorn workers never double-charge daily quotas.
- **AI Timeouts, Gzip & Gunicorn Tuning (`app.py`, `Dockerfile`):** Raised configurable `GEMINI_TIMEOUT_SEC` and `CLAUDE_TIMEOUT_SEC` defaults to `90s`, enabled `Accept-Encoding: gzip` + `Connection: keep-alive` + short `429` retry, and tuned Gunicorn defaults to `2 workers × 4 threads`, `180s` timeout, `keep-alive 5s`.
- **Dependency Hygiene (`requirements.txt`):** Explicitly declared `Pillow>=10.4,<14` (required by `pptx_builder.py`) and `psycopg-pool>=3.2,<4`; verified `pip check` clean.

### Accounts, Security & Restore Safety
- **Account Disable / Re-enable & Immediate Session Revocation (`app.py`):** Added `users.disabled` / `disabled_at`, immediate revocation of all sessions via `generation=generation+1`, `POST /api/admin/users/<id>/revoke-sessions`, self-disable/last-admin protection, and Admin UI toggle.
- **Secure Password Reset & Self Password Change (`app.py`):** Added `password_resets` (SHA-256 hashed 60-min single-use tokens), `POST /api/admin/users/<id>/reset-token`, rate-limited `POST /api/auth/reset-password`, `POST /api/auth/change-password`, and collapsible login reset UI.
- **Destructive Production Restore Guard (`scripts/restore_supabase_db.sh`):** Hard-blocks `pg_restore --clean` against any non-local / Supabase host (or matching `DATABASE_URL`) unless both `ALLOW_DESTRUCTIVE_PROD_RESTORE=YES_I_UNDERSTAND_DATA_LOSS` and `CONFIRM_TARGET_HOST=<host>` are explicitly set.

### Storage Efficiency & Mobile Speed
- **Zero-Regression Storage Optimization (`app.py`, `storage_backend.py`):** Eliminated unused 4096-float32 `chunks.vec` bytea in non-semantic `local` mode (`100%` vector bloat reduction, zero search impact), added transparent lossless `MREFZ1` zlib compression in `StorageBackend` (when saving `>=10%`), and added read-only `GET /api/admin/storage-stats`.
- **Mobile & Weak-Internet Acceleration (`app.py`):** Enabled built-in HTTP gzip compression for HTML/JS/CSS/JSON (`>73%` smaller payloads), immutable 1-year caching for versioned `/static/...?v=...` assets, mobile `touch-action: manipulation`, and automatic frontend `X-Request-Id` headers.
- **Phase 4 Preparation:** Authored `PHASE4_STORAGE_PLAN.md` (`10–20 GB → 1 TB+` Cloudflare R2 / Backblaze B2 blueprint).

---

## [Unreleased — Phase 2 P0] (`dev/phase2-p0-security-stability`) — 2026-12-29
> **Status:** Tested in isolated environment only. **NOT merged to `rebuild-v0-2` and NOT deployed to Production.**

### Security & Stability (P0 Only)
- **Fixed `/api/osce/session` Daily Quota Bypass (`features_blueprint.py`):** Enforced atomic daily usage reservation (`_consume_daily_quota`) across all 3 OSCE actions (`start`, `reply`, `finish`) prior to calling AI providers, returning clear bilingual HTTP `429` at daily limits while preserving Free-tier HTTP `403` gating.
- **Added Automatic Quota Refund on AI Provider Errors (`features_blueprint.py`, `app.py`):** Wrapped AI generation calls across `/api/compare-references`, `/api/mcq/generate`, `/api/osce/session`, `/api/consensus-summary`, and `/api/summary-poster` (matching `/api/ask` and `/api/clinical-case`) to atomically refund quota (`UPDATE usage SET n=GREATEST(n-1,0)`) whenever an upstream AI error occurs (or when poster synthesis fails with `422`), and moved retrieval `hits` checks before quota deduction so empty searches never waste daily quota.
- **Added `X-Request-Id` Retry Deduplication (`app.py`, `features_blueprint.py`):** Prevented duplicate quota charges when clients retry the same request within 180 seconds across all 7 metered AI endpoints.
- **Verified Concurrency Atomicity:** Proved with an 8-thread concurrent test against real PostgreSQL 16 that atomic `INSERT ... ON CONFLICT ... WHERE usage.n < %s` strictly prevents quota overruns under parallel load.
- **Added Admin-Only Dynamic AI Model Configuration (`app.py`):** Added `get_ai_model()` backed by `medref_private.app_settings` (with env-var and stable defaults fallback: `gemini-3.5-flash-lite`, `claude-3-5-sonnet-latest`, `gpt-4.1-mini`), extended `GET/PATCH /api/admin/settings` with strict identifier validation (`[A-Za-z0-9._-]+`), routed Gemini/Claude/OpenAI/OCR calls through it, and added a collapsible Admin-only AI model settings section in `#adminUsersBox`.
- **Hardened Gemini & Claude Error Handling (`app.py`):** Replaced stale Render reference; separated `TimeoutError`, `URLError`/`OSError`, `ValueError`, and HTTP `400/401/403/404/429/5xx` into clear bilingual messages; added bounded transient retries (`500/502/503/504/529`) for Claude; verified zero API key leakage in error responses.

### Backup & Documentation
- Hardened `backup_supabase_db.sh` and `restore_supabase_db.sh` to cover `medref_private` (all 14 tables) + `public`, log row counts/sizes, verify SHA-256 checksums, and execute transactional restores (`--single-transaction`).
- Added `tests/test_phase2_p0_security.py` (9 dedicated P0 verification tests).
- Created `DEVELOPMENT_PROGRESS.md`, `TECHNICAL_AUDIT.md`, `CHANGELOG.md`, `TEST_RESULTS.md`, and `BACKUP_AND_ROLLBACK.md`.

---

## [Deployed Production Baseline] (`rebuild-v0-2` @ `c9b89ca`) — 2026-12-29
- **PR #11 (`c9b89ca`):** Removed visible Consensus AI tab; introduced silent task-based multi-model router (`TASK_MODEL_PREFERENCE`, `select_provider_order`, `_generate_for_task`); upgraded `pptx_builder.py` to NotebookLM-style 5-layout illustrated decks with 11 high-resolution medical vector motifs.
- **PR #10 (`8925f01`):** Removed PowerPoint speaker notes; resolved frontend DOM, admin modal, library collection grouping, poster CSS, and static asset cache-busting issues.
- **PR #9 (`fix/square-hub-nav-and-poster`):** Redesigned 5-tab square home hub, persistent bottom navigation bar, section sub-hub icons, and clinical algorithm flowchart poster.
- **PR #8 (`feat/multi-agent-consensus-summary`):** Added `/api/consensus-summary` backend endpoint.
- **PR #7 (`feat/medref-v1-mega-upgrade`):** Added deterministic calculators, renal/hepatic dosing alerts, reference comparator, Board MCQ generator + SM-2 spaced repetition + Anki export, OSCE examiner, 3-tab Board Exams (Arab/Yemen/Banks), and Admin analytics/feedback/support.

## Phase 6 — Unified MedReference AI Engine ($0 Free-Tier), Arab Board/MRCP RAG & FTS5 Multi-Worker Persistence (2026-12-29)
- **Unified MedReference AI Engine (`medref_ai_engine.py`, `Dockerfile`):**
  - Built `MedReference AI` unified engine operating strictly on Gemini Free Tier (`AI_FREE_TIER_ONLY=1`, default `GEMINI_FREE_DAILY_LIMIT=1200`).
  - Added multi-worker PostgreSQL `ai_usage_daily` table and atomic Free-Tier Circuit Breaker (`FreeTierExhaustedError` → HTTP `429`, `free_tier_exhausted=True`) that halts outbound calls immediately when daily free-tier cap or upstream 429 quota is hit with **$0 paid fallback** (zero calls to OpenAI/Claude).
  - Prepared OpenAI dual-review architecture (`classify_query_complexity`, `is_dual_review_enabled`, honest `dual_review_executed` flag) strictly disabled at `$0` (`400` if enabled while `ai_free_tier_only=1`).
- **Hidden Provider Identity for End Users (`templates/index.html`, `static/v1_features.js`, `features_blueprint.py`):**
  - Removed all user-facing mentions and selectors of Gemini, ChatGPT, OpenAI, and Claude; end users see only `MedReference AI`.
- **Arab Board / MRCP Clinical RAG & Anti-Hallucination Verifier (`medref_ai_engine.py`, `app.py`):**
  - Upgraded `/api/ask` to `build_board_level_ask_prompt` with structured `evidence_levels` and `reference_discrepancies`.
  - Added `verify_claim_citations_and_pages` rejecting fabricated inline page numbers (`p.999`) and unretrieved major sources (`NEJM`, etc.), plus medical abbreviation expansion (`DKA`, `HTN`, `CKD`, `STEMI`, `AF`, `PE`, etc.).
- **Admin-Only AI Usage Monitor (`app.py`, `templates/index.html`, `static/medref_core.js`):**
  - Added Admin-only `GET /api/admin/ai-engine` and extended `GET/PATCH /api/admin/settings` + `#adminAiUsageBox` UI to monitor daily requests, remaining free quota, blocked calls, and `gemini_free_daily_limit`.
- **FTS5 Restart Persistence & Multi-Worker Concurrency (`clinical_fts_engine.py`, `app.py`):**
  - Added SQLite WAL + `busy_timeout=15000` + POSIX `fcntl.flock` inter-process write locks and `ensure_hydrated_from_db()` auto-rebuild after ephemeral disk restarts.

## Phase 7 — Medical Library Upgrade, 19+ Native Format Ingestion & Compressed External FTS5 Snapshot Persistence (2026-12-30)
- **Universal Multi-Format Ingestion (`document_processor.py`):**
  - Expanded direct native format support (no unnecessary PDF conversion) to all 19+ requested formats: `PDF`, `DOCX`, `DOC`, `JSON`, `JSONL`, `JSONL.GZ`, `SQLite`, `DB`, `TXT`, `CSV`, `XLSX`, `EPUB`, `HTML`, `XML`, `PPTX`, `JPG`, `PNG`, `ZIP`, `GZ` (+ `WEBP`, `TIFF`, `BMP`, `MD`, `JSON.GZ`).
  - Auto-detection of `content_kind` (`reference` | `question_bank` | `encyclopedia`), medical `specialty`, structured chapter outline (`chapters`), and preserved MCQ JSON structure (`structured_questions`: stem, choices, correct, explanation, source).
  - Strict pre-import integrity & security validation with zero code execution: XXE/DTD rejection on XML, Zip-Bomb & path-traversal & executable rejection on ZIP, `<script>`/`<iframe>` stripping on HTML/EPUB, safe UTF-16LE/ASCII text extraction on legacy `.doc`, and `SQLite format 3\x00` + `PRAGMA quick_check` + read-only streaming + guaranteed temp file cleanup on `.sqlite`/`.db`.
- **Medical Library Classification, Search, Favorites, Chapters & Source Viewer (`app.py`, `templates/index.html`, `static/medref_core.js`):**
  - Added `books.content_kind`, `books.specialty`, and per-user isolated `book_favorites` table.
  - Added `POST/DELETE /api/books/<id>/favorite`, `GET /api/books/<id>/chapters`, `GET /api/books/<id>/passage?page=N`, and `?q=&content_kind=&specialty=&favorites=1` filtering on `GET /api/books` + Library UI filter bar and favorite star toggle.
- **Compressed Persistent External FTS5 Snapshot (`clinical_fts_engine.py`, `app.py`):**
  - Added `save_compressed_snapshot()`, `restore_compressed_snapshot()`, and `ensure_hydrated()` storing a gzip-compressed `.sqlite.gz` snapshot in `$0` `StorageBackend` / snapshot path so indexing survives container restarts even with `EXTERNAL_FTS_ONLY=1` (`0` rows in Supabase `chunks`).

## Phase 8 — Board Question Banks Engine (Arab Board / Yemen Board / MRCP · $0 Zero-Auto-AI) (2026-12-30)
- **Multi-Format QBank Importer & Engine (`qbank_engine.py`, `Dockerfile`):**
  - Supports native batched import of `PDF`, `JSON`, `JSONL`, `JSONL.GZ`, `SQLite`, `DB`, `CSV`, and `ZIP` question banks with strict deduplication (`fingerprint`), original source preservation, security/integrity checks (`PRAGMA quick_check`, zip-bomb/traversal/executable blocking), and compressed `.jsonl.gz` external archive storage (`save_compressed_qbank_archive`).
  - Classifies questions by Board (`arab_board`, `yemen_board`, `mrcp`, `bank`), Specialty, Chapter, Year, and Source (`bank_items` migration + `GET /api/qbank/filters` & `GET /api/qbank/questions`).
- **Study Mode & Timed Exam Mode (`qbank_engine.py`, `app.py`, `templates/index.html`):**
  - Added `qbank_user_state` and `qbank_exam_sessions` tables (user progress persisted in Supabase, strictly isolated per user).
  - Study Mode (`POST /api/qbank/answer`) and Exam Mode (`POST /api/qbank/exam/{start,answer,submit}`) with countdown timer, answer locking (`409` on locked edits), English explanations, Remember Box, and per-distractor `wrong_reasons` using **0 automatic AI calls**.
- **Zero-AI Reference Verification, Flag/Favorites, Similar Questions, SM-2 & Admin Correction:**
  - `POST /api/qbank/questions/<id>/verify` cross-checks against indexed references & 4 clinical encyclopedias via FTS5, explicitly flagging unconfirmed answers (`unverified`) without fabricating explanations.
  - Added Flag & Favorite (`POST /api/qbank/questions/<id>/mark`), Similar Questions (`GET /api/qbank/questions/<id>/similar`), Mistakes Review, SM-2 Spaced Repetition (`sm2_update`), Performance Stats (`GET /api/qbank/stats`), and Admin-only import & editing (`POST /api/admin/qbank/import`, `PATCH /api/admin/qbank/questions/<id>`).

## Phase 9 — Deterministic Clinical Tools & NotebookLM-Style Academic PowerPoint Engine (2026-12-30)
- **Deterministic Zero-AI Clinical Tools & Patient Privacy Guard (`clinical_tools.py`, `features_blueprint.py`):**
  - Expanded existing calculators without duplication (`qtc` Bazett/Fridericia, `has_bled`, `pediatric_dose` weight-based dosing with max-daily cap).
  - Added 100% deterministic zero-AI endpoints:
    - `POST /api/clinical/abg` (`interpret_abg`: primary acid-base disorder, Winter's formula, albumin-corrected Anion Gap, Delta-Delta ratio, A-a gradient & P/F ARDS grading).
    - `POST /api/clinical/ecg` (`interpret_ecg_metrics`: rate/rhythm, QTc, AV block, QRS/BBB, axis deviation, STEMI territory localization & red flags).
    - `POST /api/clinical/serial-labs` (`analyze_serial_labs`: serial deltas, KDIGO AKI staging, rapid Na+ ODS safety guard, critical K+/Hb alerts).
    - `POST /api/clinical/notes` (`build_clinical_note_template` + `scrub_patient_identifiers`: automatic patient PII redaction for names, MRNs, phones, emails + renal/hepatic drug dosing alerts).
- **NotebookLM-Style Academic PowerPoint Engine (`pptx_builder.py`, `app.py`):**
  - Added 6th editorial layout (`algorithm` therapeutic/diagnostic decision flowchart with directional arrows), selectable `design_style` (`notebook_editorial`, `mrcp_navy`, `academic_ivory`, `clinical_dark`), and `detail_level` (`concise`, `board`, `comprehensive`) anti-crowding caps.
  - Enforced strict citation hygiene via `_strip_inline_citations()`: zero inline citations, reference names, or page numbers on cover or content slides — all verified references, editions, and exact page numbers consolidated exclusively on the Final Verified References slide.
  - Added on-demand non-saved `POST /api/slides/pptx` streaming endpoint (zero automatic disk/DB storage).

## Phase 10 — Unified Admin Dashboard, Platform Control, Audit Log & 2024 Clinical Audit (2026-12-30)
- **Unified Admin Dashboard Engine (`admin_engine.py`, `app.py`, `Dockerfile`):**
  - Added Admin-only `GET/PATCH /api/admin/platform-config` for live control of Platform Name/Branding, bilingual Announcement Banners, Free/Pro Plan Quotas & Upload Caps (dynamically read by `plan_limits()`), and 12 dynamic Feature Flags without code edits; exposed safe read-only subset via `GET /api/platform/config`.
  - Added Admin-only `GET /api/admin/system-overview` (process RSS memory, worker config, DB Free 500 MB usage, HF Private Dataset capacity, FTS5 stats, AI free-tier budget, library/QBank/moderation counts, and backup readiness).
  - Added immutable Security Audit Log (`admin_audit_log` table + `GET /api/admin/audit-log`) and on-demand `$0` FTS5 snapshot backup (`POST /api/admin/backup/fts-snapshot`).
  - Added mobile/tablet touch-friendly Admin Platform Control UI (`templates/index.html`, `static/medref.css`, `static/medref_core.js`).
- **Clinical Accuracy Audit (2024 ADA/EASD/JBDS/AACE/DTS Joint Consensus):**
  - Corrected DKA sample deck & tests to exact 2024 guidelines (*Diabetes Care* 2024;47(8):1257–1275, PMC11272983): glucose ≥ 200 mg/dL (or known diabetes), K+ hold-insulin threshold `< 3.5 mmol/L`, bicarbonate threshold `pH < 7.0`, resolution `BHB < 0.6 mmol/L AND (venous pH ≥ 7.3 OR HCO3 ≥ 18 mmol/L)` (anion gap removed), HHS effective osmolality `> 300` / total `> 320 mOsm/kg`, and verified journal citations/pages (zero fabricated textbook page numbers).

## Phase 11 — Modern Academic Medical UI, Classic/Modern Toggle & Full Rollback to `c9b89ca` (2026-12-30)
- **Modern Academic Medical UI (`templates/index.html`, `static/medref.css`, `static/medref_core.js`):**
  - Added zero-dependency Modern Academic Medical theme (`data-ui="modern"`, default) with refined Light & Dark (`body.dark`) palettes, RTL Arabic / LTR English layout support, polished 5-hub Home grid, enhanced clinical tables/cards, mobile/tablet touch optimization, gzip compression for low-bandwidth networks, and live Admin Announcement Banner (`#platformAnnouncementBar`).
  - Added instant 1-click **Modern / Classic UI switcher (`#uiStyleToggle`)** persisted in `localStorage` without duplicating the app or database.
- **Full Rollback to Original Production (`c9b89ca`):**
  - Added `scripts/full_rollback_to_c9b89ca.sh` (safe dry-run by default) and verified on real PostgreSQL 16 that all Phase 2–11 additive migrations remain 100% backward-compatible with `c9b89ca` queries.
- **Visual & Interactive Browser Verification:** Verified Desktop (`1280x800`) Light/Dark + Arabic RTL/English LTR, Classic/Modern toggle, and Mobile (`390x844`) zero-overflow responsiveness with `0` JS console errors.

## [Phase 12 — Release Candidate v2.0.0-rc1] - 2026-12-30
### Added
- `tests/test_phase12_release_readiness.py`: End-to-end release readiness test suite (git secrets scan, `$0` defaults, CSRF & RBAC enforcement, 500-question SQLite QBank import + deduplication, ZIP multi-format upload, and `EXTERNAL_FTS_ONLY=1` cold-restart snapshot survival).
### Fixed
- `static/medref.css`: Prevented mid-word wrapping on mobile (`<=640px`) QBank action button bars.
- `tests/test_app_integration.py` & `tests/test_phase5_p2.py`: Reconciled 2 legacy assertions with Phase 9 PPTX citation rules and Phases 6–10 API additions (`79/79` cumulative tests passing).

## QBank v2.1.1
- Admin-only "+ ملفات / Add files" buttons at every level: Parts page (Part 1/2), detail header, each year and topic card, each bank card, and "Add bank".
- The Smart Import panel is pre-filled with the section context (category, part, year, system, bank) and the back button returns to the originating page.
- Fixed admin detection (`MedRefApp.getUser`), which had hidden admin-only controls.
