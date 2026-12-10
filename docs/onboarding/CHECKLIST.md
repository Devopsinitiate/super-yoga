# Checklist

Copy the relevant section into your PR description or keep it open while you
work. Tick only what you actually verified.

## Day 1

- [ ] Cloned the repo and activated the virtualenv.
- [ ] Created `.env` from `.env.example` with a real `SECRET_KEY`.
- [ ] Created the PostgreSQL database and ran `migrate`.
- [ ] Ran `createsuperuser` and can log into `/admin/`.
- [ ] Ran `npm ci && npm run build`.
- [ ] `python manage.py check` passes.
- [ ] Full suite `python -m pytest -q` passes.
- [ ] Loaded the home, course, and booking pages locally.
- [ ] Read `ONBOARDING.md`, `02-codebase-map.md`, and `03-workflows.md`.
- [ ] Know where services, views, templates, and static files live.
- [ ] Know the two hard rules: no `makemigrations` on the server; no secrets in
      git.

## Before your first PR

- [ ] Picked a small task from `05-first-tasks.md`.
- [ ] Created a branch from up-to-date `main`.
- [ ] Added or updated a test that would fail without your change.
- [ ] Ran the targeted tests with `--no-cov`.
- [ ] Rebuilt CSS if any template classes changed.
- [ ] Read the diff once for accidental debug code, secrets, or unrelated files.

## Every PR

### Code

- [ ] The change is scoped to one purpose.
- [ ] Business logic lives in a service, not a view/template.
- [ ] No new duplication of design tokens or booking/payment rules.
- [ ] Error paths return a clear result or message; no bare `except: pass`
      around money/state.
- [ ] Permissions are checked server-side (staff/customer/owner), not only in
      the UI.
- [ ] Logs do not contain emails, payment references, tokens, or proof paths.

### Tests

- [ ] New behaviour has a test at the right level (service/view/API/model).
- [ ] Negative cases are tested (unauthorized, invalid state, duplicate action).
- [ ] Full suite passes: `python -m pytest -q`.
- [ ] Coverage did not drop below the 70% gate.
- [ ] No test depends on execution order or a developer's local data.

### Static and templates

- [ ] `npm run build` run and `output.css` committed if classes changed.
- [ ] New CSS is a reusable token/component in `design_tokens.css`, not a
      per-page copy.
- [ ] Page checked at desktop and narrow widths; no horizontal overflow.
- [ ] Inline JS uses a CSP nonce or delegated `kailasa.js` handlers.
- [ ] Accessibility: labels, focus states, alt text, keyboard path.

### Data

- [ ] Model changes have a committed migration.
- [ ] `python manage.py makemigrations --check --dry-run` is clean.
- [ ] Migration inspected (`sqlmigrate`) and is reversible where practical.
- [ ] Data changes use a data migration, not manual production edits.
- [ ] No applied migration was rewritten.

### Docs

- [ ] Behaviour change reflected in `Project_Documentation.md` when relevant.
- [ ] New env var added to `.env.example` **and** documented.
- [ ] Onboarding/troubleshooting updated if a new gotcha was introduced.

## Template/CSS change

- [ ] Used existing tokens/components first.
- [ ] Rebuilt `output.css`.
- [ ] Checked the compact density pages for regressions.
- [ ] Checked mobile, tablet, and desktop.
- [ ] Confirmed no inline handler was added (CSP).
- [ ] Confirmed images have dimensions/alt text and do not shift layout.

## Booking/payment change (extra)

- [ ] Read `04-domain-and-flows.md` and the relevant service.
- [ ] Amounts come from `payment_service`, never computed in a view/template.
- [ ] Slot transitions go through `booking_service` and stay atomic.
- [ ] Fulfilment remains idempotent (no double credit).
- [ ] Signature and kobo amount checks remain in place.
- [ ] Expired holds and failed payments are handled.
- [ ] Proof files stay private (`PRIVATE_MEDIA_ROOT`, staff-only stream).
- [ ] Signed links/tokens still expire and are validated.
- [ ] Tests cover success, duplicate, expired, rejected, and unauthorized.

## Production deploy (PythonAnywhere)

Do the full procedure in
[`../booking_phase1_deployment.md`](../booking_phase1_deployment.md). Minimum:

### Before

- [ ] Saved current commit: `git rev-parse HEAD`.
- [ ] Backed up the database.
- [ ] Backed up `media/`.
- [ ] Backed up `var/payment_proofs/`.
- [ ] Confirmed a rollback target and know how to restore it.
- [ ] `DJANGO_ENV=production` is set in the WSGI/environment.

### Prepare

- [ ] `git pull --ff-only` succeeded.
- [ ] `pip install -r requirements.txt` **only if** requirements changed.
- [ ] `python manage.py collectstatic --noinput` succeeded.
- [ ] Checked pending migrations: `python manage.py showmigrations yoga_app`.
- [ ] Ran `python manage.py migrate --noinput` **only if** pending.
- [ ] Did **not** run `makemigrations`.
- [ ] `python manage.py booking_readiness --strict` passes.

### Verify and release

- [ ] Reloaded the web app.
- [ ] Home page returns 200.
- [ ] `/courses/` and `/blog/` return 200.
- [ ] `/booking/` loads and shows open slots (if any).
- [ ] `/admin/` loads for staff.
- [ ] Static CSS/JS load (no 404/manifest error).
- [ ] A test email sends (if email changed).
- [ ] A test payment/webhook works in test mode (if payments changed).
- [ ] Error log is clean after the smoke test.

### If something is wrong

- [ ] Stop and capture the error/logs.
- [ ] Restore the previous commit.
- [ ] Restore the database only if the migration/data change requires it.
- [ ] Reload and re-run the smoke test.
- [ ] Record what happened and what was restored.

## Never

- [ ] Never commit `.env`, `media/`, `var/`, proofs, exports, or customer data.
- [ ] Never run `makemigrations` on the server.
- [ ] Never disable CSP/TLS/staff checks to make a test pass.
- [ ] Never edit an applied migration.
- [ ] Never deploy without a backup and a rollback target.
