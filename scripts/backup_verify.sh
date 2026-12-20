#!/usr/bin/env bash
# Prove backups work: dump the app DB, restore into a scratch DB, compare row counts per table.
set -euo pipefail
source "$(dirname "$0")/lib.sh"
scratch="courtbook_restore_check"
file="$("$ROOT/scripts/backup.sh" "$ROOT/backups/verify-$(date -u +%Y%m%dT%H%M%SZ).dump")"
YES=1 "$ROOT/scripts/restore.sh" "$file" "$scratch" >/dev/null
q="SELECT string_agg(format('%s=%s', relname, n_live_tup), ',' ORDER BY relname) FROM (
     SELECT c.relname, (xpath('/row/c/text()', query_to_xml(format('select count(*) as c from %I', c.relname), false, true, '')))[1]::text::int AS n_live_tup
     FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = 'public' AND c.relkind = 'r') t"
src="$(pg psql -d "$(envval POSTGRES_DB courtbook)" -tAc "$q")"
dst="$(pg psql -d "$scratch" -tAc "$q")"
pg psql -d postgres -q -c "DROP DATABASE \"$scratch\" WITH (FORCE)"
if [ "$src" = "$dst" ]; then
  echo "Backup verified: $file"
  echo "  $(echo "$src" | tr ',' ' ')"
else
  echo "MISMATCH between source and restored database" >&2
  echo "source:   $src" >&2
  echo "restored: $dst" >&2
  exit 1
fi
