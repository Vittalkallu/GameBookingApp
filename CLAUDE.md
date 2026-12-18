# CourtBook: working notes for Claude

Multi-tenant court booking marketplace (pickleball, badminton, …). US/USD/English v1.
**Hard constraint:** everything free/open source and runnable on one laptop. Paid or hosted
services only ever sit behind an interface, with a local implementation as the default.

## How we work
- Build in phases (see README "Roadmap"). After each phase: `make check`, explain how to try
  it, then **stop for the user's review** before starting the next phase.
- Check current library docs/versions before using an API from memory (versions move fast:
  React Router 8, Vite 8, Tailwind 4, Pydantic 2, SQLAlchemy 2.1 are all in use).
- Never hardcode secrets. New settings go in `backend/app/core/config.py` and `.env.example`.
- Commit only when asked.

## Commands
| Task | Command |
|---|---|
| Everything up (DB, mail, API :8000, web :5173) | `make dev` |
| Native Postgres/Mailpit instead of Docker | `NATIVE=1 make dev` |
| Lint + types + tests (the CI gate) | `make check` |
| Backend tests only / one test | `make test-backend` / `cd backend && uv run pytest tests/integration/test_auth.py -k lockout` |
| Frontend unit tests | `make test-frontend` |
| E2E (Playwright + axe) | `make e2e` (one-time: `make e2e-install`) |
| New migration | `make migration m="describe change"`, then review the file |
| After changing API schemas | `make openapi` (regenerates `frontend/src/api/schema.d.ts`) |
| Demo data | `make seed` (password `courtbook-demo-pass`) |
| Platform owner | `make create-owner EMAIL=… NAME="…"` |
| Backups | `make backup`, `make restore FILE=…`, `make backup-verify` |

Services: Mailpit inbox http://localhost:8025 · API docs http://localhost:8000/docs.
Container runtime on this Mac is **Colima** (`colima start`); compose file is `infra/docker-compose.yml`.

## Layout
- `backend/app/core/`: config, db, security, errors, logging, middleware (CSRF, headers,
  request IDs), rate limiting, auth deps (`deps.py`), clock, validators.
- `backend/app/modules/<name>/`: `models.py`, `schemas.py`, `service.py` (business rules),
  `router.py`. Routers stay thin; services hold logic. Modules talk via services, not each
  other's models (exception: auth/user core tables).
- `backend/app/adapters/`: swappable integrations (email sender today; payments, storage,
  geocoding later). `backend/app/jobs/`: scheduler interface (APScheduler in-process).
- `frontend/src/api/client.ts`: typed client (openapi-fetch). Use `unwrap(api.GET(...))`.
- `frontend/src/pages/`, `components/ui.tsx` (accessible primitives), `auth/` (session + guards).
- `e2e/`: Playwright specs; `expectAccessible(page)` runs axe WCAG 2.1 AA.

## Conventions
- **Money**: integer minor units + ISO currency code. Never floats.
- **Time**: store UTC (`timestamptz`); convert to the facility's IANA zone for display/slots.
  Use `app.core.clock.utcnow()` (injectable) instead of `datetime.now()` in app code.
- **Server owns prices and permissions.** Never trust client-sent prices/roles.
- **Commits**: handlers call `await session.commit()` explicitly. Don't rely on dependency
  teardown to commit (it can run after the response is sent).
- **Errors**: raise `AppError` subclasses (`NotFound`, `Forbidden`, `Conflict`, …) with a stable
  `code`; response shape is `{"error": {"code", "message", "details"}}`. Messages are user-facing.
- **Authorization**: use `require_user`, `require_owner`, `require_facility_role(...)` from
  `app.core.deps`. Non-members get **404** for facility resources (no ID probing).
  Every new facility-scoped endpoint needs a cross-tenant test.
- **Enums**: `str_enum()` (VARCHAR + CHECK), not native PG enums.
- **Audit**: `app.modules.audit.service.record()` for pricing changes, refunds, approvals and
  admin actions. Table is append-only (DB trigger). No personal data in before/after.
- **Email**: `enqueue_email()` inside the business transaction (outbox); templates in
  `modules/notifications/templates/<name>.{subject.txt,txt,html}`.
- **Logs**: structlog JSON. Never log emails, tokens, IPs, DOB: the redaction processor is a
  safety net, not a licence. Request log has path only (no query string).
- **Tests**: integration tests use the real Postgres test DB inside a rolled-back transaction.
  Capture IDs (`mu.id`, `facility.id`) before requests: a failed request rolls back the shared
  session and expires loaded objects. Use `frozen_clock` for time-dependent behaviour.
- **Frontend**: every input via `TextField` (label + aria-invalid + described-by errors);
  every async view has loading, empty and error states; touch targets ≥ 44px (`min-h-11`).

## Decisions log
- 2026-12-17 Colima + Docker CLI (OSS) for Postgres/Mailpit; native Homebrew install documented.
- 2026-12-17 `uv` for Python deps; npm for frontend.
- 2026-12-17 Store full date of birth (18+ check), set once; Google-created accounts supply it
  at onboarding.
- 2026-12-17 Sessions: 10-min JWT access cookie (Path=/api, SameSite=Lax) + opaque rotating
  refresh token (30 days sliding, Path=/api/v1/auth, SameSite=Strict), hashed in DB. Reuse of a
  rotated token > 30 s later revokes the whole family; within 30 s returns 409 (multi-tab race).
  Logout/suspension revoke the family, and access tokens are checked against it per request.
- 2026-12-17 CSRF: signed double-submit cookie `cb_csrf` + `X-CSRF-Token` header + Origin check.
  Payment webhooks will be exempt (they're signature-verified instead).
- 2026-12-17 MFA: TOTP (pyotp), secret Fernet-encrypted at rest, ±1 step, replay-protected,
  10 one-time recovery codes (hashed). Required for owner + facility managers (enforced in deps).
- 2026-12-17 Lockout: 5 failures → 15 min (per account), plus per-IP rate limits. Limits ×10
  when APP_ENV=dev so local E2E runs don't trip them.
- 2026-12-17 Signup never reveals whether an email exists (existing users get an email instead).
- 2026-12-17 Account deletion = anonymise (financial/audit rows keep the user id, lose PII).
  The last owner and a facility's sole manager can't delete themselves.
- 2026-12-17 Distance search will use `cube` + `earthdistance` (built-in contrib), not PostGIS.
- 2026-12-17 Demo emails use example.com (email-validator rejects reserved TLDs like .test).
- 2026-12-17 TypeScript pinned to 5.9 and ESLint to 9: typescript-eslint, openapi-typescript and
  eslint-plugin-jsx-a11y don't support TS 7 / ESLint 10 yet. Revisit when they do.
- 2026-12-17 OpenAPI export strips the `/api/v1` prefix (moved to `servers`) so the generated
  client uses short paths (`api.GET("/me")`).

## Known follow-ups
- `npm audit`: 4 moderate advisories in build-time `workbox-build → glob/minimatch` (via
  vite-plugin-pwa). Not shipped to browsers. Re-check in Phase 7.
- Safari may refuse `Secure` cookies on http://localhost; set `COOKIE_SECURE=false` locally if so.
