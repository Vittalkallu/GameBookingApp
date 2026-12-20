#!/usr/bin/env bash
# Deploy and operate CourtBook on OpenShift (e.g. the free Developer Sandbox) from this laptop.
# Uses the current `oc login` and `oc project`. Usage: scripts/openshift.sh <command>
#
#   deploy            Create/update everything, build both images from your working tree, roll out
#   build [api|web]   Rebuild one or both images from your working tree (Deployments follow)
#   status            Pods, builds, route
#   url               Print the app's public URL
#   seed              Load demo data (random password, stored in Secret courtbook-demo)
#   owner EMAIL NAME  Create the platform owner (prompts for a password)
#   mail              Open the Mailpit inbox at http://localhost:8025 (port-forward; Ctrl+C stops)
#   smoke             End-to-end smoke test against the public URL (scripts/smoke.py)
#   logs [api|web|db] Follow a component's logs
#   backup            pg_dump the cluster database to backups/ on this laptop
#   restore FILE      Restore a dump from backup into the cluster database (replaces data)
#   stop | start      Scale everything to 0 / back to 1 (volumes, data and secrets are kept)
#   destroy           Delete everything CourtBook created in the project, data included
set -euo pipefail
source "$(dirname "$0")/lib.sh"
cd "$ROOT"

LABEL="app.kubernetes.io/part-of=courtbook"
DEPLOYMENTS=(courtbook-db courtbook-mailpit courtbook-api courtbook-web)

die() { echo "error: $*" >&2; exit 1; }
need_login() {
  command -v oc >/dev/null || die "the OpenShift CLI (oc) is not installed: brew install openshift-cli"
  oc whoami >/dev/null 2>&1 || die "not logged in. Copy the login command from the OpenShift console (your name → Copy login command)."
  PROJECT="$(oc project -q)"
  echo "OpenShift: $(oc whoami --show-server) · project $PROJECT"
}

# Create a Secret from KEY=VALUE lines on stdin, unless it already exists (values never
# appear in process arguments or output).
ensure_secret() {
  local name="$1" tmp
  if oc get secret "$name" >/dev/null 2>&1; then cat >/dev/null; return; fi
  tmp="$(mktemp -d)"; chmod 700 "$tmp"
  cat >"$tmp/env"
  oc create secret generic "$name" --from-env-file="$tmp/env" >/dev/null
  rm -rf "$tmp"
  oc label secret "$name" "$LABEL" >/dev/null
  echo "  created Secret $name"
}

gen_secrets() {
  python3 - <<'PY' | ensure_secret courtbook-db
import secrets
print("POSTGRES_USER=courtbook")
print("POSTGRES_DB=courtbook")
print("POSTGRES_PASSWORD=" + secrets.token_urlsafe(24))
PY
  python3 - <<'PY' | ensure_secret courtbook-app
import base64, secrets
print("JWT_SECRET=" + secrets.token_urlsafe(64))
print("MFA_ENCRYPTION_KEY=" + base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())
PY
}

route_host() { oc get route courtbook -o jsonpath='{.spec.host}'; }

apply_config() {
  local host url
  host="$(route_host)"; [ -n "$host" ] || die "route has no host yet"
  url="https://$host"
  # Non-secret settings. Edit here (or `oc edit configmap courtbook-config` + restart the api).
  oc create configmap courtbook-config --dry-run=client -o yaml \
    --from-literal=APP_ENV=prod \
    --from-literal=APP_BASE_URL="$url" \
    --from-literal=CORS_ORIGINS="$url" \
    --from-literal=COOKIE_SECURE=true \
    --from-literal=LOG_LEVEL=INFO \
    --from-literal=POSTGRES_HOST=courtbook-db \
    --from-literal=POSTGRES_PORT=5432 \
    --from-literal=SMTP_HOST=courtbook-mailpit \
    --from-literal=SMTP_PORT=1025 \
    --from-literal=SMTP_STARTTLS=false \
    --from-literal=MAIL_FROM="CourtBook <no-reply@courtbook.local>" \
    --from-literal=JOBS_ENABLED=true \
    --from-literal=GEOCODER=none \
    | oc label --local -f - "$LABEL" -o yaml | oc apply -f - >/dev/null
}

build() {
  local which="${1:-all}"
  if [ "$which" = all ] || [ "$which" = api ]; then
    echo "Building courtbook-api from backend/ (uploads your working tree)…"
    oc start-build courtbook-api --from-dir=backend --follow --wait
  fi
  if [ "$which" = all ] || [ "$which" = web ]; then
    echo "Building courtbook-web from frontend/ …"
    oc start-build courtbook-web --from-dir=frontend --follow --wait
  fi
}

wait_rollout() {
  for d in "${DEPLOYMENTS[@]}"; do oc rollout status "deploy/$d" --timeout=300s; done
}

cmd_deploy() {
  need_login
  echo "Secrets…"; gen_secrets
  echo "Resources…"; oc apply -k infra/openshift
  apply_config
  build all
  echo "Waiting for rollouts…"; wait_rollout
  echo
  echo "  CourtBook is up: https://$(route_host)"
  echo "  Next: make os-owner EMAIL=you@example.com NAME=\"Your Name\"   (and optionally make os-seed)"
  echo "  Emails (verification, resets): make os-mail → http://localhost:8025"
}

cmd_seed() {
  need_login
  python3 -c 'import secrets; print("DEMO_PASSWORD=" + secrets.token_urlsafe(12))' \
    | ensure_secret courtbook-demo
  local pw
  pw="$(oc get secret courtbook-demo -o jsonpath='{.data.DEMO_PASSWORD}' | base64 -d)"
  # Password goes over stdin, not argv.
  printf '%s\n' "$pw" | oc exec -i deploy/courtbook-api -c api -- \
    sh -c 'IFS= read -r DEMO_PASSWORD; export DEMO_PASSWORD; exec python -m app.seed --allow-non-dev'
  echo
  echo "  Demo accounts: player@example.com, manager@example.com, staff@example.com"
  echo "  Password:      $pw   (also in Secret courtbook-demo)"
  echo "  Anyone with the URL can try these. Run 'make os-destroy' or delete the users when done."
}

cmd_smoke() {
  need_login
  local port=18025
  oc port-forward svc/courtbook-mailpit "$port:8025" >/dev/null 2>&1 &
  SMOKE_PF=$!
  trap 'kill "${SMOKE_PF:-}" 2>/dev/null || true' EXIT
  for _ in $(seq 1 20); do curl -s -o /dev/null "http://localhost:$port/readyz" && break; sleep 0.5; done
  # python.org's macOS Python has no root certificates; use certifi's (backend venv) if present.
  local ca=""
  [ -d backend/.venv ] && ca="$(cd backend && uv run --quiet python -c 'import certifi; print(certifi.where())' 2>/dev/null || true)"
  SSL_CERT_FILE="${SSL_CERT_FILE:-$ca}" python3 scripts/smoke.py "https://$(route_host)" --mailpit "http://localhost:$port"
}

cmd_backup() {
  need_login
  mkdir -p backups
  local out="backups/openshift-$PROJECT-$(date -u +%Y%m%dT%H%M%SZ).dump"
  oc exec deploy/courtbook-db -- sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' >"$out"
  [ -s "$out" ] || die "backup is empty"
  echo "Wrote $out ($(du -h "$out" | cut -f1))"
}

cmd_restore() {
  need_login
  local file="${1:-}"; [ -f "$file" ] || die "usage: scripts/openshift.sh restore backups/<file>.dump"
  read -r -p "Replace ALL data in project $PROJECT with $file? Type the project name: " answer
  [ "$answer" = "$PROJECT" ] || die "cancelled"
  oc scale deploy/courtbook-api --replicas=0 && oc rollout status deploy/courtbook-api --timeout=120s
  oc exec -i deploy/courtbook-db -- sh -c \
    'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' <"$file"
  oc scale deploy/courtbook-api --replicas=1 && oc rollout status deploy/courtbook-api --timeout=300s
}

cmd_destroy() {
  need_login
  read -r -p "Delete CourtBook and ALL its data from project $PROJECT? Type the project name: " answer
  [ "$answer" = "$PROJECT" ] || die "cancelled"
  oc delete -k infra/openshift --ignore-not-found
  oc delete secret,configmap -l "$LABEL" --ignore-not-found
  oc delete build -l buildconfig=courtbook-api --ignore-not-found
  oc delete build -l buildconfig=courtbook-web --ignore-not-found
}

case "${1:-}" in
  deploy) cmd_deploy ;;
  build) need_login; build "${2:-all}" ;;
  status) need_login; oc get pods,builds,pvc; echo; echo "URL: https://$(route_host)" ;;
  url) echo "https://$(route_host)" ;;
  seed) cmd_seed ;;
  owner)
    need_login
    [ -n "${2:-}" ] && [ -n "${3:-}" ] || die 'usage: make os-owner EMAIL=you@example.com NAME="Your Name"'
    oc exec -it deploy/courtbook-api -c api -- python -m app.cli create-owner --email "$2" --name "$3" ;;
  mail) need_login; echo "Mailpit → http://localhost:8025 (Ctrl+C to stop)"; oc port-forward svc/courtbook-mailpit 8025:8025 ;;
  smoke) cmd_smoke ;;
  logs) need_login; oc logs -f "deploy/courtbook-${2:-api}" --all-containers ;;
  backup) cmd_backup ;;
  restore) cmd_restore "${2:-}" ;;
  stop) need_login; for d in "${DEPLOYMENTS[@]}"; do oc scale "deploy/$d" --replicas=0; done ;;
  start) need_login; for d in "${DEPLOYMENTS[@]}"; do oc scale "deploy/$d" --replicas=1; done; wait_rollout ;;
  destroy) cmd_destroy ;;
  *) sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
