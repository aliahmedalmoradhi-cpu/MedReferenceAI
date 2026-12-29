# Changelog — MedReference AI

All notable changes to MedReference AI are documented in this file.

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
