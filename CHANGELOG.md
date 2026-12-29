# Changelog — MedReference AI

All notable changes to MedReference AI are documented in this file.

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
