#!/usr/bin/env bash
# ==============================================================================
# MedReference AI — Full Rollback Procedure to Original Production (c9b89ca)
# Safe dry-run by default. Preserves ALL user/library/QBank data because every
# Phase 2–11 database migration is strictly additive (no columns dropped/renamed).
# ==============================================================================
set -euo pipefail

TARGET_COMMIT="c9b89ca"
EXECUTE="0"
CONFIRM="0"

for arg in "$@"; do
  case "$arg" in
    --execute) EXECUTE="1" ;;
    --confirm-rollback) CONFIRM="1" ;;
    *) echo "Unknown option: $arg"; exit 2 ;;
  esac
done

echo "[MedReference AI Rollback] Target original commit: ${TARGET_COMMIT}"
git cat-file -e "${TARGET_COMMIT}^{commit}" || {
  echo "ERROR: Target commit ${TARGET_COMMIT} not found in local git history."
  exit 1
}

CURRENT_BRANCH="$(git rev-parse --abbrev-ref HEAD)"
CURRENT_COMMIT="$(git rev-parse --short HEAD)"
echo "[MedReference AI Rollback] Current branch: ${CURRENT_BRANCH} (${CURRENT_COMMIT})"
echo "[MedReference AI Rollback] Data safety: All Phase 2-11 schema changes are strictly additive."
echo "[MedReference AI Rollback] Rolling back application code to ${TARGET_COMMIT} keeps ALL users, books, chunks, chats, usage, and bank_items intact."

if [[ "$EXECUTE" != "1" || "$CONFIRM" != "1" ]]; then
  echo ""
  echo "[DRY-RUN] No changes were made."
  echo "To create a verified rollback branch from ${TARGET_COMMIT} without touching Production:"
  echo "  bash scripts/full_rollback_to_c9b89ca.sh --execute --confirm-rollback"
  echo ""
  echo "Pre-rollback checklist:"
  echo "  1. Take a live DB backup first: bash scripts/backup_supabase_db.sh"
  echo "  2. Verify target commit: git show --stat ${TARGET_COMMIT}"
  echo "  3. Deploy the rollback branch only with explicit owner approval."
  exit 0
fi

STAMP="$(date -u +%Y%m%d-%H%M%S)"
SAFETY_TAG="safety-before-rollback-${STAMP}"
ROLLBACK_BRANCH="rollback/c9b89ca-${STAMP}"

git tag -f "${SAFETY_TAG}" HEAD
git branch "${ROLLBACK_BRANCH}" "${TARGET_COMMIT}"
echo "[MedReference AI Rollback] Created safety tag: ${SAFETY_TAG} -> ${CURRENT_COMMIT}"
echo "[MedReference AI Rollback] Created rollback branch: ${ROLLBACK_BRANCH} -> ${TARGET_COMMIT}"
echo "[MedReference AI Rollback] Next step (only when authorized): git checkout ${ROLLBACK_BRANCH}"
