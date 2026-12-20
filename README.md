# CourtBook

A court booking marketplace for pickleball, badminton, tennis and more. Players find and
book courts; facilities manage courts, schedules and pricing; the platform owner approves
facilities and earns membership revenue.

Everything is free and open source and runs on one laptop: no paid accounts, no cloud
services, no credit card.

| Layer | Tech |
|---|---|
| API | Python 3.13, FastAPI, Pydantic 2, SQLAlchemy 2.1 (async), Alembic |
| Database | PostgreSQL 17 |
| Jobs | APScheduler (in-process, behind an interface) |
| Web app | React 19, TypeScript, Vite 8, Tailwind CSS 4, TanStack Query, React Router 8, PWA |
| Email (dev) | Mailpit (local inbox) |
| Auth | Built in: Argon2id, JWT + rotating refresh tokens in HttpOnly cookies, TOTP MFA |
| Tests | pytest, Vitest, Playwright + axe (accessibility) |

## Quick start (macOS, Docker via Colima)

Prerequisites: [Homebrew](https://brew.sh), Python 3.13+, Node 22.22+, `make`.

```bash
brew install colima docker docker-compose uv
mkdir -p ~/.docker && echo '{"cliPluginsExtraDirs":["/opt/homebrew/lib/docker/cli-plugins"]}' > ~/.docker/config.json
colima start

make install      # creates .env with random secrets, installs dependencies
make dev          # Postgres + Mailpit + migrations + API + web app
```

In a second terminal:

```bash
make seed                                                   # demo accounts
make create-owner EMAIL=you@example.com NAME="Your Name"    # your platform-owner account
```

Open:

- Web app: http://localhost:5173
- Mail inbox (verification and reset emails land here): http://localhost:8025
- API docs (OpenAPI): http://localhost:8000/docs

Demo accounts (password `courtbook-demo-pass`): `player@example.com`, `owner@example.com`,
`manager@example.com`, `staff@example.com`. The owner and the manager must set up two-step
verification before admin and facility pages unlock (use any authenticator app: Aegis, 2FAS,
Google Authenticator, 1Password…).

Demo facilities (all in Austin, TX, managed by `manager@example.com`): **Riverside Pickleball
Club** (approved, six courts, peak/weekend/holiday pricing, a two-tier refund policy;
`staff@example.com` is on its team; `player@example.com` has two upcoming bookings there),
**Eastside Badminton Academy** (awaiting review, so the owner has something to approve) and
**Hill Country Tennis** (a bare draft).

Using Docker Desktop instead of Colima works too; just skip the Colima steps.

## Native setup (no Docker)

See [infra/native-setup.md](infra/native-setup.md), then run everything with `NATIVE=1`,
e.g. `NATIVE=1 make dev`.

## Everyday commands

Run `make help` for the full list.

```bash
make check          # lint + type check + all tests (the CI gate)
make test-backend   # pytest against the local Postgres test database
make test-frontend  # Vitest
make e2e-install    # one-time: Playwright + Chromium
make e2e            # end-to-end tests incl. WCAG 2.1 AA checks (needs `make up` or `make dev`)
make migration m="add courts"   # new Alembic migration (autogenerate, then review it)
make openapi        # regenerate the frontend's typed API client after API changes
make backup         # pg_dump to backups/
make backup-verify  # dump → restore into a scratch DB → compare row counts
make restore FILE=backups/<file>.dump
```

Logs: structured JSON on stdout and in `logs/app.log` (rotated). Health checks:
`/api/v1/health/live` and `/api/v1/health/ready`.

## Configuration

All settings come from environment variables; `.env.example` documents each one, and
`make env` creates `.env` with generated secrets. Optional integrations are off by default:

- **Google sign-in**: set `GOOGLE_OAUTH_ENABLED=true`, `GOOGLE_CLIENT_ID`,
  `GOOGLE_CLIENT_SECRET` (redirect URI: `http://localhost:5173/api/v1/auth/google/callback`).
- **Geocoding**: `GEOCODER=nominatim` looks up facility coordinates from their address using
  OpenStreetMap's public Nominatim service (sends the address to it; 1 request/second; results
  cached). Default `none` works offline: managers type coordinates, and seed data has them.

Uploaded facility photos are stored on local disk in `var/media/` (`STORAGE_DIR`).

Booking settings: `HOLD_MINUTES` (10), `BOOKING_HORIZON_DAYS` (60), `MAX_ACTIVE_HOLDS` (3).

The search page's map is optional and loads OpenStreetMap tiles only when a user clicks **Show
map**. To use another tile server, set `VITE_MAP_TILE_URL` (e.g. in `frontend/.env.local`).

## Project layout

```
backend/    FastAPI app (app/core, app/modules/*, app/adapters, app/jobs), migrations, tests
frontend/   React PWA (src/api, src/auth, src/components, src/pages)
e2e/        Playwright end-to-end tests
infra/      docker-compose.yml, Postgres init, native setup guide
scripts/    dev, backup/restore, env and icon generators
```

Engineering conventions and the decisions log live in [CLAUDE.md](CLAUDE.md).

## Roadmap

1. ✅ Project setup, authentication, roles
2. ✅ Facility onboarding, approval, courts, schedules, pricing
3. ✅ Search, availability, holds, booking (payments stubbed)
4. Payment provider interface, fake provider, memberships, booking payments, refunds,
   webhooks; optional Stripe test-mode provider
5. Notifications, waitlist, recurring bookings, check-in
6. Dashboards and reports
7. Security review, load test, deployment notes

## Facilities in a nutshell

1. A signed-in user with two-step verification registers a facility at **List your facility**
   (`/manage`) and becomes its manager. It starts as a private **draft**.
2. The manager fills in details and photos, adds courts, weekly hours, closures and maintenance
   blocks, and sets prices. The **Overview** tab shows a checklist of what's missing.
3. **Submit for review** sends it to the platform owner (**Admin → Facilities**), who approves
   it or requests changes with a reason. Managers get an email either way. Owners can later
   suspend and reinstate a facility; while it's suspended its settings are read-only.
4. Managers invite staff or co-managers by email from the **Team** tab. Staff can see courts
   and the schedule but not pricing.

Pricing: every rule is an hourly rate; a slot costs rate × minutes ÷ 60 (rounded to the cent),
using the rule in force at the slot's start. Precedence: specific date > time of day >
weekday/weekend > court rate > facility standard rate; at equal level a court-specific rule beats
an all-courts rule, then higher priority, then newest. **Pricing → Price preview** shows the
result for every slot of the coming week.

## Booking in a nutshell

1. Anyone can **Find a court** (`/search`): filter by sport, city/ZIP/name or "use my location"
   (with a distance), and a date, time window and maximum price. With a date, only places with a
   matching open slot are shown, with their cheapest price and next open times.
2. A facility's page (`/f/<slug>`) shows every court's slots for a day: available (with the
   server's price), being booked, booked, unavailable or past. Pick up to 3 back-to-back slots on
   one court.
3. **Continue** holds the slots for 10 minutes (the database itself guarantees no double
   booking). Checkout shows the price breakdown and the facility's cancellation policy; the
   player accepts it (and the liability waiver, the first time) and confirms. **Payments are
   simulated until Phase 4**: confirming books the court without charging. Unconfirmed holds
   expire and the slot frees up.
4. Players get a confirmation email and see bookings under **My bookings**, with an
   add-to-calendar (.ics) file. They can cancel until the start; the refund follows the policy
   they agreed to.
5. Managers and staff see each day under **Manage → Bookings** (staff without prices). Managers
   can cancel a booking with a reason (always a full refund, emailed to the player) and set
   refund tiers under **Pricing → Cancellations and refunds**. Blocks, closures and archiving a
   court are refused while they would affect existing bookings.

## Running the production images

`make containers-up` builds the two production images and runs the whole stack from them at
http://localhost:8080 (Mailpit at http://localhost:8026), with every container on an arbitrary
non-root UID, as OpenShift runs them. `make containers-smoke` tests it end to end;
`make containers-down` stops it (`V=1` also deletes its data). It uses its own database volume,
separate from `make dev`.

- `backend/Dockerfile`: the API (uvicorn, one process) on port 8000.
- `frontend/Dockerfile`: the built web app on unprivileged nginx (port 8080), which also
  proxies `/api`, `/docs` and `/openapi.json` to the API, so the browser sees one origin (cookies
  and CSRF depend on that).

## Deploying to OpenShift (Developer Sandbox)

Everything runs inside your OpenShift project: PostgreSQL 17, Mailpit, the API and the web app.
Images are built **in the cluster** from your working tree (`oc start-build --from-dir`), so you
need no registry account, and an Apple-silicon laptop doesn't have to build x86 images.

1. Start a free sandbox at https://developers.redhat.com/developer-sandbox, open the console,
   click your name → **Copy login command**, and run the `oc login …` it shows
   (`brew install openshift-cli` if you don't have `oc`).
2. `make os-deploy`. This creates random secrets (stored only in the cluster), applies
   `infra/openshift/`, builds both images and waits for them to start. It prints the public
   `https://courtbook-<project>.apps.<cluster>` URL. Run it again after code changes (or
   `make os-build WHICH=api|web` to rebuild one image).
3. `make os-owner EMAIL=you@example.com NAME="Your Name"` creates the platform owner.
4. Emails (sign-up verification, password resets, bookings) go to the in-cluster Mailpit, which
   is deliberately not public: `make os-mail` and open http://localhost:8025.
5. Optional: `make os-seed` loads the demo facilities and users with a **random** password
   (printed once, kept in Secret `courtbook-demo`). Anyone with the URL can use those accounts.
6. `make os-smoke` signs up a throwaway user through the public URL and checks the whole path.

Other commands: `make os-status`, `os-logs C=api|web|db|mailpit`, `os-backup` /
`os-restore FILE=…` (the database, to and from `backups/` on your laptop), `os-stop` /
`os-start`, and `os-destroy` (deletes everything, data included, after asking).

What to know about the sandbox:

- It lasts **30 days**; take an `make os-backup` before it ends and `make os-restore` into the
  next one. Uploaded photos live on a volume that backups don't include.
- The sandbox **deletes pods after 12 hours**; they restart on their own, and data on the volumes
  survives. Emails in Mailpit don't (it keeps them in memory).
- The API runs as exactly **one** pod: the login rate limiter and the scheduled jobs (hold
  expiry, email outbox) run in-process. Don't scale it up until they move to shared storage.
- The sandbox's own network policies let any pod in the project reach any other, so the
  database's protection is its password and the absence of a route; only the web app is public.
- For real email, set `SMTP_*` in `scripts/openshift.sh` (ConfigMap `courtbook-config`) and
  add `SMTP_PASSWORD` to Secret `courtbook-app`, then re-run `make os-deploy`.

## Deploying elsewhere (short version)

The app runs anywhere Python, Node and PostgreSQL run. To go live you would:

- Serve the built frontend (`npm run build` → `frontend/dist`) and the API behind one HTTPS
  reverse proxy (e.g. Caddy or nginx) on the same domain, so cookies and CSRF keep working.
- Set `APP_ENV=prod`, a real `APP_BASE_URL`, `CORS_ORIGINS`, fresh secrets, and run uvicorn
  with `--proxy-headers --forwarded-allow-ips=<proxy IP>`.
- Point SMTP settings at a real mail provider; use managed or self-hosted PostgreSQL with
  scheduled `make backup`.
- If you run more than one API process: move the rate limiter to a shared store (Redis
  implementation of `RateLimiter`) and run scheduled jobs in a single worker.

Full deployment notes arrive in Phase 7.
