#!/usr/bin/env bash
# Restore a dump made by backup.sh.
#   scripts/restore.sh FILE [TARGET_DB]
# TARGET_DB defaults to the app database (destructive: asks for confirmation).
set -euo pipefail
source "$(dirname "$0")/lib.sh"
file="${1:?usage: restore.sh FILE [TARGET_DB]}"
target="${2:-$(envval POSTGRES_DB courtbook)}"
if [ "$target" = "$(envval POSTGRES_DB courtbook)" ] && [ "${YES:-0}" != "1" ]; then
  read -r -p "This replaces all data in '$target'. Type the database name to continue: " ans
  [ "$ans" = "$target" ] || { echo "Aborted."; exit 1; }
fi
pg psql -d postgres -v ON_ERROR_STOP=1 -q -c "SET client_min_messages TO warning" -c "DROP DATABASE IF EXISTS \"$target\" WITH (FORCE)" \
  -c "CREATE DATABASE \"$target\""
pg pg_restore -d "$target" --no-owner --exit-on-error < "$file"
echo "Restored $file into $target"
