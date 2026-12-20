#!/usr/bin/env bash
# Write a compressed pg_dump of the app database to backups/. Usage: scripts/backup.sh [out-file]
set -euo pipefail
source "$(dirname "$0")/lib.sh"
mkdir -p "$ROOT/backups"
out="${1:-$ROOT/backups/courtbook-$(date -u +%Y%m%dT%H%M%SZ).dump}"
pg pg_dump -d "$(envval POSTGRES_DB courtbook)" --format=custom --no-owner > "$out"
chmod 600 "$out"
echo "$out"
