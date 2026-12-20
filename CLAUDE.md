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
| Production images locally (:8080, arbitrary UID) | `make containers-up`, `make containers-smoke`, `make containers-down` |
| OpenShift (current `oc login`/project) | `make os-deploy`, `os-build WHICH=api\|web`, `os-owner`, `os-mail`, `os-smoke`, `os-logs`, `os-backup`, `os-destroy` |

Services: Mailpit inbox http://localhost:8025 · API docs http://localhost:8000/docs.
Container runtime on this Mac is **Colima** (`colima start`); compose file is `infra/docker-compose.yml`.

## Layout
- `backend/app/core/`: config, db, security, errors, logging, middleware (CSRF, headers,
  request IDs), rate limiting, auth deps (`deps.py`), clock, validators (`WallTime`,
  `HourlyRate`), `tz.py` (facility-local ↔ UTC), `catalog.py` (sports, amenities).
- `backend/app/modules/<name>/`: `models.py`, `schemas.py`, `service.py` (business rules),
  `router.py`. Routers stay thin; services hold logic. Modules talk via services, not each
  other's models (exception: auth/user core tables).
- `backend/app/modules/facilities/`: facility profile, photos, team/invites (`service.py`),
  review lifecycle + readiness checklist + full facility view (`lifecycle.py`), owner routes
  (`admin_router.py`), public `/media/...`.
- `backend/app/modules/courts/`: courts, weekly hours, closures, maintenance blocks;
  `schedule.py` is the pure slot generator (DST-safe) that booking will reuse.
- `backend/app/modules/pricing/`: price rules, price calendar, `quote_with()`; `engine.py` is
  the pure precedence/rounding logic.
- `backend/app/modules/bookings/`: holds, confirmation, cancellation (`service.py`); `models.py`
  (the `ex_bookings_no_double_booking` exclusion constraint); `availability.py` (pure
  `court_slots` + `load_day`: open/held/booked/blocked/past per slot, reusing `day_slots` and
  `quote_with`); `policy.py` (pure refund tiers); `queries.py` (read-only helpers other modules
  may import without a cycle, e.g. `ensure_no_bookings`); `router.py` (player `/bookings/...` and
  facility `/facilities/{id}/bookings`, `/cancellation-policy`).
- `backend/app/modules/discovery/`: public, no-sign-in search (`/public/facilities`, distance via
  `earthdistance`), facility page and availability.
- `backend/app/adapters/`: swappable integrations: email sender, `storage.py` (local disk;
  `MemoryStorage` in tests), `geocoding.py` (`NoGeocoder` default, opt-in Nominatim; tests
  use `FixedGeocoder`). Later: payments. `backend/app/jobs/`: scheduler interface
  (APScheduler in-process).
- `frontend/src/api/client.ts`: typed client (openapi-fetch). Use `unwrap(api.GET(...))`.
- `frontend/src/pages/`, `components/ui.tsx` (accessible primitives: `TextField`,
  `SelectField`, `TextAreaField`, `Checkbox`…), `auth/` (session + guards), `lib/format.ts`
  (money/time; `parseMoney` never uses floats), `lib/catalog.ts` (mirrors `core/catalog.py`).
- `frontend/src/pages/`: `Search.tsx`, `FacilityPublic.tsx` (`/f/:slug`, slot picker),
  `Checkout.tsx` (hold countdown, waiver + policy acceptance), `Bookings.tsx` (list + detail);
  `lib/booking.ts` holds the pure helpers (slot selection, policy wording, countdown);
  `components/FacilityMap.tsx` is the lazy Leaflet map (tiles: `VITE_MAP_TILE_URL`).
- `frontend/src/pages/manage/`: facility workspace (`FacilityLayout` provides the facility via
  outlet context: `useFacility()`); `pages/admin/Facilities.tsx`: owner review queue.
- Containers: `backend/Dockerfile` (API, uvicorn single process), `frontend/Dockerfile` +
  `frontend/nginx/` (built PWA on unprivileged nginx; proxies `/api`, `/docs`, `/openapi.json`
  to the API so everything is same-origin). `infra/compose.containers.yml` runs them locally the
  way OpenShift does. `infra/openshift/` (kustomize: binary Docker BuildConfigs + ImageStreams,
  Postgres, Mailpit, API, web, edge-TLS Route); `scripts/openshift.sh` drives it and creates the
  Secrets/ConfigMap (never committed). `scripts/smoke.py` (stdlib only) tests any deployment.
- `e2e/`: Playwright specs; `expectAccessible(page)` runs axe WCAG 2.1 AA.

## Conventions
- **Money**: integer minor units + ISO currency code. Never floats.
- **Time**: store UTC (`timestamptz`); convert to the facility's IANA zone for display/slots.
  Use `app.core.clock.utcnow()` (injectable) instead of `datetime.now()` in app code.
  Recurring wall-clock rules (opening hours, price windows) are stored as minutes since local
  midnight (0–1440) and exchanged as `"HH:MM"` on quarter hours (`WallTime`; `"24:00"` = end of
  day). One-off local instants (maintenance blocks) are sent as naive local datetimes, and
  times that don't exist because of DST are rejected (`wall_time_exists`).
- **Server owns prices and permissions.** Never trust client-sent prices/roles.
- **Commits**: handlers call `await session.commit()` explicitly. Don't rely on dependency
  teardown to commit (it can run after the response is sent).
- **Errors**: raise `AppError` subclasses (`NotFound`, `Forbidden`, `Conflict`, …) with a stable
  `code`; response shape is `{"error": {"code", "message", "details"}}`. Messages are user-facing.
- **Bookings**: never compute availability or prices outside `bookings/availability.py` +
  `pricing.quote_with`. The exclusion constraint is the double-booking guarantee; app checks
  exist for friendly errors, and a violation maps to 409 `slot_unavailable`. A hold past
  `hold_expires_at` counts as free everywhere; flip stale holds with `expire_stale_holds()` before
  inserting/confirming on that court (it also takes the per-court advisory lock that stops
  concurrent writers deadlocking, so every booking write path must call it first). Schedule changes (blocks, closures, archiving a court) must
  call `bookings.queries.ensure_no_bookings`. Facility visibility goes through
  `facilities.service.listed_clause()` / `is_listed()` only.
- **Authorization**: use `require_user`, `require_mfa_user`, `require_owner`,
  `require_facility_role(...)` from `app.core.deps`. Non-members get **404** for facility
  resources (no ID probing); child IDs (court, rule, photo…) from another facility are 404 too.
  Mutating facility routes use `require_facility_role(MANAGER, writable=True)` (refuses while
  suspended). Staff never see pricing or team. Every new facility-scoped endpoint needs a
  cross-tenant test: add it to `test_cross_tenant_access_is_404`.
- **Uploads**: images are re-encoded to WebP with Pillow (strips EXIF/GPS, defeats polyglots),
  size- and pixel-limited; storage keys are server-generated. Never serve user bytes as-is.
- **Enums**: `str_enum()` (VARCHAR + CHECK), not native PG enums.
- **Audit**: `app.modules.audit.service.record()` for pricing changes, refunds, approvals and
  admin actions. Table is append-only (DB trigger). No personal data in before/after.
- **Email**: `enqueue_email()` inside the business transaction (outbox); templates in
  `modules/notifications/templates/<name>.{subject.txt,txt,html}`.
- **Logs**: structlog JSON. Never log emails, tokens, IPs, DOB: the redaction processor is a
  safety net, not a licence. Request log has path only (no query string).
- **Tests**: integration tests use the real Postgres test DB inside a rolled-back transaction.
  Capture IDs (`mu.id`, `facility.id`) before requests: a failed request rolls back the shared
  session and expires loaded objects. Use `frozen_clock` for time-dependent behaviour; after
  jumping it more than 10 minutes, `login()` again (the access token expires).
  `managed_facility(ready=True)` gives a signed-in MFA manager with a submittable facility.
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

- 2026-12-17 Phase 2: a facility's sports are derived from its active courts (no separate
  field). Courts are archived, never deleted. Slot length: facility default (30/60/90) with an
  optional per-court override.
- 2026-12-17 Pricing: the rate is the one in force at the slot's **start** (no pro-rating across
  a window boundary); price = rate × minutes / 60 rounded half-up to the cent. Weekend =
  Sat–Sun. Rules are hard-deleted (audited with a before snapshot); bookings will snapshot
  prices. `price_rules.created_at` uses `clock_timestamp()` so "newest wins" works inside one
  transaction.
- 2026-12-17 Slots are generated in real time from each open interval's start, so DST days have
  true-length slots (23 h / 25 h days when open around the clock).
- 2026-12-17 Facility lifecycle: draft/rejected → pending_review (readiness checklist must
  pass: address, phone or email, description, ≥1 active court, hours, a price for every court)
  → approved | rejected (reason required, emailed). Approved ↔ suspended. Managers may keep
  editing while pending and after approval (no re-review); edits are blocked only while
  suspended. Search visibility will also need an active membership (Phase 4).
- 2026-12-17 Registering a facility requires an MFA-verified session; the registrant becomes its
  manager. Limit 10 facilities per user, 100 courts and 200 price rules per facility, 10 photos.
- 2026-12-17 Team invites: hashed single-use token, 7 days, the accepting account's email must
  match; re-inviting replaces the open invite. The last manager can't be removed.
- 2026-12-17 Geocoding defaults to `none` (offline; managers type coordinates). Nominatim is
  opt-in because it sends addresses to a third party. Cache rows hold a hash, not the address.
  Changing the street address clears stale coordinates unless new ones are given.
- 2026-12-17 Payout account details are deferred to Phase 4 (they go through the payment
  provider interface).

- 2026-12-18 Phase 3: one booking row = 1-3 back-to-back slots on one court; price = sum of each
  slot's quote at hold time, stored with per-slot `price_lines` and a snapshot of the facility's
  cancellation policy. Statuses: held → confirmed → cancelled; held → released | expired.
- 2026-12-18 Holds last `HOLD_MINUTES` (10); max `MAX_ACTIVE_HOLDS` (3) live holds per player;
  booking window `BOOKING_HORIZON_DAYS` (60) facility-local days. A sweep job expires holds every
  30 s, and stale holds are also expired on the spot when someone wants the slot.
- 2026-12-18 Payments stubbed: `POST /bookings/{id}/confirm` stands in for a successful payment.
  Confirming an expired hold succeeds if its slots are still free (the "late payment keeps the
  slot if it can still be assigned" rule), else 409 `hold_expired`. Confirm is idempotent.
- 2026-12-18 Booking needs: verified email, DOB 18+, current terms + privacy; confirming also
  needs the current waiver (409 `waiver_required` with the version; the UI accepts it inline).
- 2026-12-18 Cancellation policy: up to 5 tiers `{min_hours_before, refund_percent}` on the
  facility (default ≥24 h → 100 %), non-increasing as notice shrinks; refund rounded half-up in
  integers. Players can cancel confirmed bookings until the start; facility managers until the
  end, always 100 % and with a reason emailed to the player. `refund_due_minor` is recorded; money
  moves in Phase 4. Both cancellations are audited.
- 2026-12-18 Blocks, closures and court archiving that overlap live bookings (including holds)
  are refused with 409 `bookings_in_the_way` + references; managers cancel bookings first.
- 2026-12-18 Account deletion is refused while the user has upcoming confirmed bookings; their
  holds are released. Data export includes the user's bookings.
- 2026-12-18 Search is public and anonymous. With a date it computes real availability for up to
  200 candidate facilities (same engine as booking). The map is opt-in ("Show map") so nothing is
  fetched from OpenStreetMap unless the user asks; markers are vector (no image assets).
- 2026-12-18 Staff see the day schedule with player names but no prices or refunds.

- 2026-12-19 Containers/OpenShift: images must run as an arbitrary UID in group 0 (restricted
  SCC; the sandbox has no anyuid), so writable paths are group-0 owned, nginx listens on 8080, and
  Postgres uses the official image with PGDATA in a subdirectory of its volume. Base images come
  from `mirror.gcr.io` (avoids Docker Hub rate limits on shared clusters). Images are built in
  the cluster from the local tree (binary BuildConfigs), so no registry account and no
  cross-arch builds. The API stays at one replica (in-process rate limiter + jobs). Mailpit has
  no Route (its inbox holds reset links); use port-forward. nginx trusts X-Forwarded-For only
  from private ranges and passes the API a single verified client IP.
- 2026-12-19 The demo seed runs outside dev only with `--allow-non-dev` and a non-default
  `DEMO_PASSWORD` (`make os-seed` generates one), so public demos never use the known password.

## Known follow-ups
- `npm audit`: 4 moderate advisories in build-time `workbox-build → glob/minimatch` (via
  vite-plugin-pwa). Not shipped to browsers. Re-check in Phase 7.
- Safari may refuse `Secure` cookies on http://localhost; set `COOKIE_SECURE=false` locally if so.
- Phase 4: payout account details at onboarding; facility listing requires an active
  membership (add to `listed_clause()`/`is_listed()`); players need an active membership to book
  (add to `bookings.service.check_can_book`); `confirm` moves behind the payment provider and its
  signed webhook, and `refund_due_minor` becomes a real refund.
- Phase 5: walk-ins (staff-created, paid offline, skip the membership check) and check-in;
  booking reminders; waitlist on `held`/`booked` slots.
- OpenShift: backups cover the database only, not uploaded photos (`courtbook-media` volume).
  CI doesn't build the images yet; add a `docker build` job if image breakage becomes a risk.
- Search computes availability per candidate facility (cap 200). Fine for a city; precompute
  open-slot summaries if candidate counts grow.
- Uploaded photos aren't deleted from disk when a whole facility is deleted (no facility
  deletion yet).
