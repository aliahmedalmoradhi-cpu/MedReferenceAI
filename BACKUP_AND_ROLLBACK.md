# MedReference AI — Backup, Restore Drill & Rollback Plan

**Date:** 2026-12-29  
**Pre-Phase-2 Git Checkpoint Tag:** `checkpoint-before-phase2-p0` (`c9b89ca`)  
**Pre-Phase-3 Git Checkpoint Tag:** `checkpoint-before-phase3-p1` (`003aa87`)  
**Production Branch (Untouched):** `rebuild-v0-2` (`c9b89ca`)  
**Phase 3 Development Branch:** `dev/phase3-p1-performance-accounts`  
**Production Restore Guard (`scripts/restore_supabase_db.sh`):** Hard-blocks destructive `pg_restore --clean` against any non-local / Supabase host (or matching `DATABASE_URL`) unless both `ALLOW_DESTRUCTIVE_PROD_RESTORE=YES_I_UNDERSTAND_DATA_LOSS` and `CONFIRM_TARGET_HOST=<exact_host>` are explicitly provided.

---

## 1. Private Backup Artifacts Inventory

Stored outside the public repository in the private conversation artifact vault (`backups/2026-12-29/`):

| Artifact | Size | SHA-256 (Prefix…Suffix) | Purpose |
| --- | --- | --- | --- |
| `medreferenceai-full-2026-12-29.bundle` | 354 KB | `8ae75025…7dbc8455` | Complete Git repository mirror (25 refs, all branches/tags/history); verified with `git bundle verify`. |
| `medreferenceai-source-c9b89ca.tar.gz` | 211 KB | `7fe44392…114ef395` | Clean compressed source snapshot at exact production baseline `c9b89ca`. |
| `backup_supabase_db.sh` | Hardened | `2faa5fbc…5242bf5e` | Full Supabase PostgreSQL dump script (`--format=custom`, covers `medref_private` + `public`, logs pre-backup row counts & table sizes, generates `.sha256`). |
| `restore_supabase_db.sh` | Hardened | `e4b5820b…d3b21ffe` | Safe restore script (verifies `.sha256`, restores with `--single-transaction --no-owner --no-privileges`, prints post-restore row counts). |
| `SHA256SUMS.txt` | — | — | Master integrity manifest for all backup artifacts. |

> **Important Scope Note (What `backup_supabase_db.sh` Covers vs. Separate Backups):**
> - **Covered by `pg_dump` (`medref_private` schema — all 14 tables):** `users`, `books` (metadata + `pdf` binary `bytea`), `chunks` (indexed text + `vec`), `bank_items` (Arab Board / Yemen Board / Banks), `bank_scans` (WebP images), `chats`, `usage`, `mcq_reviews`, `question_feedback`, `support_messages`, `upgrade_requests`, `app_settings`, `auth_attempts`, `admin_resets`.
> - **NOT inside PostgreSQL (must be backed up separately):**
>   1. **Hugging Face Space Secrets** (`DATABASE_URL`, `SECRET_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `ADMIN_EMAIL`, `ADMIN_PASSWORD`, etc.) — store securely in a private password manager (never in Git).
>   2. **GCS / External Object Storage Bucket** (if `GCS_BUCKET` is ever enabled) — back up via `gsutil rsync` / bucket versioning.
>   3. **Private HF Dataset (`Bashar2584/MedReferenceAI-ClinicalDB`)** — back up the original clinical SQLite archive independently (e.g., encrypted Google Drive / offline disk).

---

## 2. Isolated PostgreSQL 16 Restore Drill Results

Because live Supabase `DATABASE_URL` is stored exclusively in Hugging Face Space Secrets (not on this VM), a real **PostgreSQL 16.16** instance was provisioned locally to verify the exact `app.py` schema and backup/restore scripts end-to-end:

1. **Critical Bug Caught & Fixed During Audit:** The original `backup_supabase_db.sh` queried `table_schema = 'public'`, which missed all 14 application tables because `app.py` stores them in `medref_private`. Both scripts were fixed to target `medref_private` (plus `public`).
2. **Drill Execution:**
   - Seeded `medref_drill_src` with the exact `medref_private` schema (14 tables) including binary PDF (`books.pdf`) and WebP (`bank_scans.img`) payloads.
   - Executed `backup_supabase_db.sh` → produced `37 KB` custom-format archive (`116` schema/data objects) + `.sha256`.
   - Executed `restore_supabase_db.sh` into a brand-new empty database `medref_drill_dst`.
3. **Post-Restore Verification (100% Parity):**
   - **All 14 tables matched exact row counts:** `users=2`, `books=1`, `chunks=1`, `bank_items=1`, `bank_scans=1`, `chats=1`, `usage=1`, `mcq_reviews=1`, `question_feedback=1`, `support_messages=1`, `upgrade_requests=1`, `app_settings=1`, `auth_attempts=0`, `admin_resets=0`.
   - **Binary `bytea` Integrity Verified:**
     - `medref_private.books.pdf` MD5 matched identically (`27ee51021943f09e3a235d84efcfb430`).
     - `medref_private.bank_scans.img` MD5 matched identically (`31ed12db89dfb67c2356c903c7afb6e8`).

---

## 3. Running a Live Supabase Backup (Before Any Future Production Deployment)

When ready to capture a live pre-deployment Supabase snapshot from a trusted machine with `DATABASE_URL` set (never paste credentials in chat):

```bash
export DATABASE_URL="postgresql://..."
bash backup_supabase_db.sh /secure/private/backups
```

Always verify the generated `.dump` and `.sha256` files and record the printed table row counts before merging or deploying to Production.

---

## 4. Rollback Plan

### 4.1 Code Rollback (Git — Zero Downtime / < 2 Minutes)
1. **If still on `dev/phase2-p0-security-stability` (Current State):** Production (`rebuild-v0-2` @ `c9b89ca`) has NOT been modified; simply switch back via:
   ```bash
   git checkout rebuild-v0-2
   ```
2. **If Phase 2 commits were later merged to `rebuild-v0-2` and deployed to HF Space:**
   ```bash
   git checkout rebuild-v0-2
   git revert --no-commit c9b89ca..HEAD
   git commit -m "rollback: revert Phase 2 P0 changes back to c9b89ca"
   git push origin rebuild-v0-2
   # Push revert to Hugging Face Space remote if configured
   ```
   *(Alternatively, for emergency full restoration from the offline bundle: `git clone medreferenceai-full-2026-12-29.bundle restored-repo && cd restored-repo && git checkout checkpoint-before-phase2-p0`.)*

### 4.2 Database Rollback (Supabase PostgreSQL)
- **Note:** Phase 2 P0 introduced **ZERO schema migrations or destructive DB writes** (it reuses existing `medref_private.usage` and `medref_private.app_settings` tables).
- If any admin AI model override in `app_settings` causes an issue, clear it immediately without touching the database dump:
  - Via Admin Dashboard → clear the model field & click **Save AI Model Names**, OR
  - Via SQL: `DELETE FROM medref_private.app_settings WHERE key IN ('gemini_model','gemini_ocr_model','claude_model','openai_model');`
- For full disaster recovery from a `.dump` snapshot:
  ```bash
  export TARGET_DATABASE_URL="postgresql://..."
  bash restore_supabase_db.sh /secure/private/backups/medref_YYYYMMDD_HHMMSS.dump
  ```

## Phase 11 — Full Rollback to Original Production (`c9b89ca`) Even After Deployment
- **Script:** `scripts/full_rollback_to_c9b89ca.sh` (dry-run by default; `--execute --confirm-rollback` creates a safety tag + clean rollback branch from `c9b89ca`).
- **Database Compatibility Verified on Real PostgreSQL 16:** Because every Phase 2–11 schema change is strictly additive (`ADD COLUMN IF NOT EXISTS` with defaults + new tables), rolling application code back to `c9b89ca` preserves 100% of users, books, chunks, chats, usage, and bank_items with zero data loss and zero SQL errors (`tests/test_phase11_ui_rollback.py`).
