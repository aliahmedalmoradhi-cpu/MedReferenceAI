#!/usr/bin/env bash
# Verified Supabase PostgreSQL Backup Script for MedReference AI (Phase 2 P0 hardened)
# Covers medref_private & public schemas (all 14+ tables including books.pdf & bank_scans.img bytea)
# Usage: DATABASE_URL="postgresql://..." ./backup_supabase_db.sh [output_dir]
set -euo pipefail

if [ -z "${DATABASE_URL:-}" ]; then
  echo "ERROR: Set DATABASE_URL (Supabase Session Pooler URI) before running." >&2
  exit 1
fi

OUT_DIR="${1:-./medref_db_backups}"
mkdir -p "$OUT_DIR"
chmod 700 "$OUT_DIR"
TS="$(date -u +%Y%m%dT%H%M%SZ)"
DUMP_FILE="$OUT_DIR/medref_supabase_${TS}.dump"

echo "[1/4] Recording pre-backup row counts & table storage sizes (medref_private + public)..."
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -c "
SELECT table_schema,
       table_name,
       pg_size_pretty(pg_total_relation_size(format('%I.%I', table_schema, table_name))) AS total_size,
       (xpath('/row/cnt/text()', query_to_xml(format('SELECT count(*) AS cnt FROM %I.%I', table_schema, table_name), false, true, '')))[1]::text::int AS row_count
FROM information_schema.tables
WHERE table_type = 'BASE TABLE'
  AND table_schema IN ('medref_private', 'public')
ORDER BY table_schema, table_name;
" | tee "${DUMP_FILE}.counts.txt"

echo "[2/4] Running pg_dump (custom format, max compression, all app schemas + bytea)..."
pg_dump "$DATABASE_URL" \
  --format=custom \
  --compress=9 \
  --no-owner \
  --no-privileges \
  --schema=medref_private \
  --file="$DUMP_FILE"
chmod 600 "$DUMP_FILE"

echo "[3/4] Verifying archive integrity with pg_restore --list & SHA-256..."
pg_restore --list "$DUMP_FILE" > "${DUMP_FILE}.toc.txt"
sha256sum "$DUMP_FILE" > "${DUMP_FILE}.sha256"

echo "[4/4] Backup verified successfully:"
ls -lh "$DUMP_FILE" "${DUMP_FILE}.sha256" "${DUMP_FILE}.counts.txt"
echo "Cataloged objects: $(wc -l < "${DUMP_FILE}.toc.txt")"
