# MedReference AI — Unified Development & Deployment Workflow ($0 Hosting)

## 1. Fixed Branch Architecture
All existing historical branches (`main`, `backup-before-rebuild`, `release/v2-phase12-rc`, `dev/*`, `feat/*`, `fix/*`) are preserved untouched.

| Role | Branch | Purpose |
|---|---|---|
| **Fixed Development Branch** | `develop` | All new features, bug fixes, and testing happen here first. Never deployed directly to production. |
| **Fixed Production Branch** | `rebuild-v0-2` *(GitHub default)* | Stable production code only. Updated via fast-forward or PR merge from `develop` after tests pass. |
| **Live Hosting Target** | Hugging Face Space `Bashar2584/MedReferenceAI` (`main`) | Deployed exclusively from `rebuild-v0-2` via `scripts/deploy_hf_production.sh`. |

## 2. Preserved Restore Points (Zero Data Loss)
All database schema migrations are strictly additive (`ADD COLUMN IF NOT EXISTS`, `CREATE TABLE IF NOT EXISTS`).

- **Original Production Baseline:** `c9b89ca` — tagged `checkpoint-before-phase2-p0` (rollback script: `scripts/full_rollback_to_c9b89ca.sh`).
- **v2.0.0 Release Candidate:** `4ff68f4` — tagged `v2.0.0-rc1` (merged into `rebuild-v0-2` at `7f045ff`).
- **QBank v2.1.1 Production:** `b90a275` on `rebuild-v0-2`.
- **Phase Checkpoints:** `checkpoint-before-phase2-p0` through `checkpoint-before-phase12`.

## 3. Standard Release Steps
1. Develop and test on `develop`:
   ```bash
   git checkout develop
   PYTHONPATH=. pytest -q
   ```
2. Merge `develop` into `rebuild-v0-2` and push to GitHub:
   ```bash
   git checkout rebuild-v0-2
   git merge --no-ff develop
   git push origin rebuild-v0-2
   ```
3. Dry-run and deploy to Hugging Face Space:
   ```bash
   ./scripts/deploy_hf_production.sh
   HF_TOKEN=<write_token> ./scripts/deploy_hf_production.sh --confirm-deploy
   ```
4. Never commit `.firebaserc`, `.env*`, or tokens. Error logs automatically redact credentials, URIs, and API keys.
