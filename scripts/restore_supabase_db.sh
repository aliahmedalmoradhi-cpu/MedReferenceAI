#!/usr/bin/env bash
# Safe PostgreSQL Restoration Script for MedReference AI (Phase 3 P1 — Production Restore Guard)
# Usage: TARGET_DATABASE_URL="postgresql://..." ./restore_supabase_db.sh path/to/medref_supabase_*.dump
set -euo pipefail

DUMP_FILE="${1:-}"
if [ -z "$DUMP_FILE" ] || [ ! -f "$DUMP_FILE" ]; then
  echo "Usage: TARGET_DATABASE_URL='postgresql://...' $0 <backup.dump>" >&2
  exit 1
fi
if [ -z "${TARGET_DATABASE_URL:-}" ]; then
  echo "ERROR: Set TARGET_DATABASE_URL to the destination PostgreSQL URI." >&2
  exit 1
fi

# --- PRODUCTION DESTRUCTIVE RESTORE GUARD (Phase 3 P1) ---
# Extract hostname from TARGET_DATABASE_URL without ever printing credentials.
TARGET_HOST="$(python3 -c '
import os
from urllib.parse import urlparse
u = urlparse(os.environ.get("TARGET_DATABASE_URL", ""))
print((u.hostname or "").strip().lower())
')"

if [ -z "$TARGET_HOST" ]; then
  echo "ERROR: Could not parse target hostname from TARGET_DATABASE_URL. Aborting." >&2
  exit 2
fi

# Block restoring directly onto the live DATABASE_URL source unless explicitly confirmed.
if [ -n "${DATABASE_URL:-}" ] && [ "$TARGET_DATABASE_URL" = "$DATABASE_URL" ]; then
  if [ "${ALLOW_DESTRUCTIVE_PROD_RESTORE:-}" != "YES_I_UNDERSTAND_DATA_LOSS" ]; then
    echo "BLOCKED: TARGET_DATABASE_URL matches active DATABASE_URL. Destructive restore aborted." >&2
    exit 3
  fi
fi

# Any non-local host (including *.supabase.co, *.supabase.com, *.pooler.supabase.com) is treated as protected production.
IS_LOCAL=0
case "$TARGET_HOST" in
  localhost|127.0.0.1|::1) IS_LOCAL=1 ;;
esac

if [ "$IS_LOCAL" -ne 1 ]; then
  if [ "${ALLOW_DESTRUCTIVE_PROD_RESTORE:-}" != "YES_I_UNDERSTAND_DATA_LOSS" ] || [ "${CONFIRM_TARGET_HOST:-}" != "$TARGET_HOST" ]; then
    echo "BLOCKED: Destructive pg_restore (--clean) onto non-local host '${TARGET_HOST}' is prohibited by default." >&2
    echo "To intentionally overwrite a remote/production database, set BOTH:" >&2
    echo "  ALLOW_DESTRUCTIVE_PROD_RESTORE=YES_I_UNDERSTAND_DATA_LOSS" >&2
    echo "  CONFIRM_TARGET_HOST=${TARGET_HOST}" >&2
    exit 4
  fi
fi
# --- END PRODUCTION GUARD ---

if [ -f "${DUMP_FILE}.sha256" ]; then
  echo "[1/3] Verifying SHA-256 checksum..."
  (cd "$(dirname "$DUMP_FILE")" && sha256sum -c "$(basename "${DUMP_FILE}.sha256")")
fi

echo "[2/3] Restoring database on '${TARGET_HOST}' (--clean --if-exists --no-owner --single-transaction)..."
pg_restore \
  --dbname="$TARGET_DATABASE_URL" \
  --clean \
  --if-exists \
  --no-owner \
  --no-privileges \
  --single-transaction \
  "$DUMP_FILE"

echo "[3/3] Verifying restored row counts across medref_private tables..."
psql "$TARGET_DATABASE_URL" -v ON_ERROR_STOP=1 -c "
SELECT table_schema,
       table_name,
       (xpath('/row/cnt/text()', query_to_xml(format('SELECT count(*) AS cnt FROM %I.%I', table_schema, table_name), false, true, '')))[1]::text::int AS row_count
FROM information_schema.tables
WHERE table_type = 'BASE TABLE'
  AND table_schema IN ('medref_private', 'public')
ORDER BY table_schema, table_name;
"
echo "RESTORE_DRILL_OK"
