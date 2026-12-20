# Shared helpers for scripts. Source from repo root scripts.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE=(docker compose -f "$ROOT/infra/docker-compose.yml" --env-file "$ROOT/.env")

# Read KEY from .env without executing it.
envval() {
  local v
  v="$(grep -E "^$1=" "$ROOT/.env" 2>/dev/null | head -1 | cut -d= -f2-)"
  v="${v%\"}"; v="${v#\"}"
  printf '%s' "${v:-$2}"
}

native() { [ "${NATIVE:-0}" = "1" ]; }

ensure_env() {
  [ -f "$ROOT/.env" ] || python3 "$ROOT/scripts/init_env.py"
}

ensure_services() {
  if native; then
    echo "NATIVE=1: expecting PostgreSQL on $(envval POSTGRES_HOST localhost):$(envval POSTGRES_PORT 5432) and Mailpit on :1025/:8025"
    return
  fi
  if ! docker info >/dev/null 2>&1; then
    if command -v colima >/dev/null 2>&1; then
      echo "Starting Colima…"; colima start
    else
      echo "Docker is not running. Start Docker/Colima, or use NATIVE=1 (see infra/native-setup.md)." >&2
      exit 1
    fi
  fi
  "${COMPOSE[@]}" up -d --wait
}

# Run a Postgres client tool (psql, pg_dump, pg_restore) against the app database.
pg() {
  local tool="$1"; shift
  if native; then
    PGPASSWORD="$(envval POSTGRES_PASSWORD)" "$tool" -h "$(envval POSTGRES_HOST localhost)" \
      -p "$(envval POSTGRES_PORT 5432)" -U "$(envval POSTGRES_USER courtbook)" "$@"
  else
    "${COMPOSE[@]}" exec -T db "$tool" -U "$(envval POSTGRES_USER courtbook)" "$@"
  fi
}
