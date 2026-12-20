# CourtBook: original product spec

The brief CourtBook is built from. Decisions made since (answers to open questions, library
choices) are in CLAUDE.md's decisions log; where they differ, CLAUDE.md wins.

## How to work
1. Before coding each phase, give a plan and wait for approval.
2. Build one phase at a time. After each, run tests and lint, explain how to try it, and stop for review.
3. Keep CLAUDE.md up to date with commands, conventions and decisions.
4. Never hardcode secrets. Use environment variables and keep .env.example current.
5. Check current library docs instead of relying on memory.

## Hard constraint: free and open source, runs on one laptop
Everything must be free or open source and run fully on one laptop, with no paid accounts, no cloud services and no credit card needed to develop, test or demo. If something would normally need a paid or hosted service, use a local open-source substitute and put it behind an interface so a real service can be swapped in later.

## Tech stack
- Backend: Python, FastAPI, Pydantic, SQLAlchemy 2, Alembic
- Database: PostgreSQL (needed for the double-booking constraint), via Docker Compose or native install
- Background jobs: APScheduler inside the backend (no Redis, no Celery), behind an interface
- Frontend: React + TypeScript, Vite, Tailwind CSS, TanStack Query. Mobile-first, installable PWA
- Maps and location: OpenStreetMap tiles with Leaflet; geocode with Nominatim, cached; seed data carries coordinates so the app works offline
- File storage (photos): local disk behind a storage interface
- Email in development: Mailpit
- Auth: in-house (argon2-cffi, PyJWT, pyotp). Google sign-in optional, off by default
- Payments: a `PaymentProvider` interface with
  1. `FakeProvider` (default): local simulator for memberships, charges, refunds, facility payouts, failed payments and webhooks, with a small dev page to trigger success or failure
  2. `StripeProvider`: same interface, Stripe test mode only, disabled unless keys are set in `.env`; not required to run the app
- Testing: pytest, Vitest, Playwright
- Logging: structured JSON to stdout and file; no paid error trackers
- CI: local `make check`; GitHub Actions optional
- Lint/format: Ruff, mypy, ESLint, Prettier

## Roles
- **Player:** finds facilities, books and pays for slots, manages membership
- **Facility manager:** registers a facility or academy, sets courts, hours and pricing, manages bookings
- **Facility staff:** views the schedule, checks players in, adds walk-ins; no access to pricing or payouts
- **Platform owner:** approves facilities, sets membership fees, views revenue, handles disputes, suspends accounts

## Features

### Accounts
- Email/password signup with email verification, password reset, optional Google sign-in
- Player profile: name, phone, city, sports, skill level
- Facility onboarding: business details, address, photos, sports, amenities, payout account details (collected through the payment provider interface)
- A facility is visible only after owner approval and with an active membership

### Courts, schedule and pricing
- Each facility has courts, each tagged with a sport
- Weekly opening hours, holiday closures, maintenance blocks
- Configurable slot length (30, 60 or 90 minutes)
- Manager sets pricing per court, with rules for peak/off-peak, weekday/weekend and specific dates. Define a clear precedence and preview the resulting price calendar.
- A price change never alters an existing booking

### Search and booking
- Search by sport, location, distance, date, time and price
- Calendar showing open, held, booked and blocked slots
- Selecting a slot holds it for 10 minutes during checkout, then releases it if unpaid
- Single and recurring bookings
- Waitlist with notification when a slot opens
- Cancellation and refund rules set by each facility, shown before payment
- Booking history, receipts, calendar invite, QR check-in

### Memberships and money (platform revenue)
- Recurring membership fee for facilities and, separately, for players
- Owner configures plan names, prices, billing period (monthly/annual) and free trials
- A player needs an active membership to book; a facility needs one to be listed
- Handle failed payments, grace period, cancellation and renewal reminders
- Booking payments are recorded as owed to the facility through the payment provider interface (Stripe Connect when Stripe is enabled). Optional platform commission per booking, default 0.
- Refunds, payout history, revenue reports for the owner and each facility

### Notifications
Email for verification, booking, cancellation, reminders, waitlist and billing. Sender is pluggable so SMS or WhatsApp can be added.

## Rules that must not break
- **No double booking.** Enforced in the database (PostgreSQL exclusion constraint on court and time range, covering held and confirmed bookings), not only in application code. Tested with concurrent requests.
- A payment that succeeds after its hold expired is refunded automatically unless the slot can still be assigned.
- Payment webhooks (simulated and Stripe) are signature-verified and idempotent. A browser redirect alone never confirms a payment.
- Money is stored as integer minor units with a currency code.
- Times are stored in UTC and shown in the facility's time zone, including across daylight saving changes.
- The server calculates all prices. Never trust a price from the client.

## Security and privacy
- Argon2 password hashing; short-lived access tokens and rotating refresh tokens in HttpOnly, Secure, SameSite cookies; CSRF protection
- MFA required for platform owner and facility managers
- Role-based access checked on the server; no facility can read or change another's data (with tests)
- Rate limiting and lockout on auth endpoints
- Input validation, strict CORS, security headers, safe file uploads
- Card data never touches our server or database
- Audit log for pricing changes, refunds, approvals and admin actions
- Terms, privacy policy and waiver acceptance with timestamp and version
- Account deletion and data export; no personal data in logs
- Players must be 18 or older for version 1
- Follow OWASP Top 10

## Quality and operations
- Unit, integration and end-to-end tests, prioritising booking, pricing, payments and permissions
- Structured logging to local files, health checks, database backups with a tested restore
- OpenAPI docs, seed data with demo facilities and users, README with Docker and native setup, short deploy notes
- One-command start (`make dev`) and a seed command
- Accessible UI (WCAG 2.1 AA), with clear loading, empty and error states

## Phases
1. Project setup, authentication, roles (done)
2. Facility onboarding, approval, courts, schedules, pricing
3. Search, availability, holds, booking (payments stubbed)
4. Payment provider interface, fake provider, memberships, booking payments, refunds, webhooks; then the optional Stripe test-mode provider
5. Notifications, waitlist, recurring bookings, check-in
6. Dashboards and reports
7. Security review, load test on booking (locust or k6), deployment notes

## Out of scope for version 1
Native mobile apps, coaching classes, tournaments, player matchmaking, chat. Design so these can be added later.

## Defaults
Launch in the United States, in USD, English only. Keep currency, tax and payment provider replaceable.

## Agreed answers to the Phase 1 planning questions
- Prices: each rule is an hourly rate; slot price = rate × minutes / 60. Up to 3 back-to-back slots on one court per booking.
- Online bookings paid in full upfront. Walk-ins recorded as paid offline and skip the player-membership requirement.
- Cancellations: facility-defined refund tiers (e.g. ≥24h 100%, ≥2h 50%, else 0%). Facility-initiated cancellation always refunds in full. No partial refunds of membership fees.
- Lapsed membership: player can't make new bookings; facility hidden from search; existing bookings honoured. Grace period 7 days; reminders 7 days and 1 day before renewal.
- Booking money becomes payable to the facility after the booking ends; weekly payouts.
- Recurring bookings: weekly, up to 12 occurrences, paid upfront; conflicting dates shown and skipped before payment.
- No tax in v1 (`ZeroTax`), pluggable later.
- Owner created via CLI; staff join through an emailed invite from a manager.
- Pricing precedence: specific date > time window (peak/off-peak, optionally per day) > weekday/weekend > court base > facility default; at equal tier, court-specific beats facility-wide, then higher priority, then newest.
