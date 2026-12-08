# Yoga Kailaasa — Improvement Notes

> **Last updated:** December 3, 2026
>
> This document tracks completed hardening work and the remaining product and
> operational decisions. For the current technical reference, see
> [`Project_Documentation.md`](Project_Documentation.md).

---

## Phase 1 Booking & Payments (Completed)

### Data and availability

- [x] Added `ConsultantSlot` for staff-created one-off sessions.
- [x] Added atomic slot claiming with `select_for_update()`.
- [x] Added a partial unique constraint so one slot cannot have two active
      bookings.
- [x] Added slot statuses (`open`, `held`, `booked`) and hold expiry.
- [x] Added `release_expired_slot_holds` for hourly cleanup.
- [x] Added deposit calculation (`BOOKING_DEPOSIT_PERCENT`, default 30%).
- [x] Added free-form booking fallback with optional consultant linking.

### Payments

- [x] Added `Payment.purpose`, `method`, `booking`, `verified_by`, `admin_note`,
      and `refunded_at`.
- [x] Added `PaymentProof` with private storage outside `MEDIA_ROOT`.
- [x] Added Paystack booking checkout for deposit, full payment, and balance.
- [x] Added signed payment links with a 30-day expiry.
- [x] Added idempotent webhook fulfilment with signature and kobo amount checks.
- [x] Added bank-transfer checkout, proof upload, and staff verification.
- [x] Added staff-recorded cash/offline balance payments.
- [x] Added Payment Verification page and admin verify/reject actions.
- [x] Added private proof download restricted to staff.

### Customer lifecycle

- [x] Added signed 90-day management links.
- [x] Added customer reschedule with atomic release/reclaim.
- [x] Added customer cancellation with a 24-hour change window.
- [x] Added staff cancellation that closes open payments and releases slots.
- [x] Added confirmation, reminder, reschedule, and cancellation emails.
- [x] Added RFC 5545 `.ics` invites and cancellation events.
- [x] Added `send_booking_reminders` with idempotent reminder claiming.
- [x] Added `BOOKING_REMINDER_HOURS` configuration.

### Hardening

- [x] Rejected non-numeric reschedule slot IDs without a 500.
- [x] Capped cancellation reasons at 500 characters.
- [x] Added `Cache-Control: private, no-store` to management, `.ics`, and proof
      downloads.
- [x] Added `Referrer-Policy: no-referrer` and `X-Robots-Tag: noindex`.
- [x] Rate-limited the `.ics` endpoint.
- [x] Added a read-only `booking_readiness` management command.
- [x] Added the Phase 1 deployment runbook at
      `docs/booking_phase1_deployment.md`.

### Verification

- [x] 459 tests passing.
- [x] 84.17% coverage (70% gate enforced).
- [x] `python manage.py check` clean.
- [x] No pending model changes or migration drift.

---

## Earlier Audit Improvements (Completed)

### Security

- [x] `DEBUG` fixed to a proper boolean so production security headers apply.
- [x] `SECRET_KEY = None` raises `RuntimeError` at startup.
- [x] Hardcoded tunnel URL removed; `EXTRA_CSRF_TRUSTED_ORIGINS` is used.
- [x] Debug `print()` calls replaced with logging.
- [x] Paystack webhook signature bug fixed.
- [x] Email backend is environment-driven.
- [x] `ContentSecurityPolicyMiddleware` added.
- [x] Rate limiting applied to login, registration, comments, bookings, payment
      pages, and management downloads.

### Configuration

- [x] `STATICFILES_STORAGE` uses WhiteNoise compressed manifest storage in
      production.
- [x] `drf-spectacular` wired up at `/api/v1/docs/` and `/api/v1/redoc/`.
- [x] Structured logging configured per environment.
- [x] `.env.example` synced with current settings, including booking/payment
      variables.

### Models

- [x] `UserProfile.save()` double-save eliminated.
- [x] Recursive `post_save` signal fixed.
- [x] Image optimisation moved to Celery where appropriate.
- [x] `Course.lessons` uses `cached_property`.
- [x] `Booking.user` FK added.
- [x] Booking/payment model validation added for consultant mismatch,
      overpayment, and deposit greater than total.

### Views and business logic

- [x] `enroll_free_course_view` and `initiate_payment_view` require login.
- [x] Prev/next lesson uses ORM queries instead of loading all lessons.
- [x] Course review error context includes modules.
- [x] Free-form bookings link to `request.user` when authenticated.

### Templates

- [x] Design tokens extracted to `design_tokens.css`.
- [x] Shared `kailasa.js` added for CSRF, AJAX, likes, toasts, and comments.
- [x] `base_detail.html` intermediate template added.
- [x] Padding overrides removed from detail templates.
- [x] Back buttons added/fixed across detail pages.
- [x] `read_time` filter fixed.

### API

- [x] API versioned at `/api/v1/`.
- [x] Consultant contact details hidden from anonymous users.
- [x] Booking and contact message permissions tightened.
- [x] `DEFAULT_SCHEMA_CLASS` set to `drf_spectacular.openapi.AutoSchema`.

### Testing

- [x] Review rating validation fixed.
- [x] `test_views.py` added for views, auth, and payment integration.
- [x] `pytest.ini` enforces a 70% coverage gate.
- [x] Celery tasks tested with eager mode and mocks.
- [x] Booking tests split by concern: slots, payments, bank transfers,
      lifecycle, admin, and hardening.

### Performance

- [x] Page caching on pose, breathing, and course lists.
- [x] `UserProfileMiddleware` attaches the profile once per request.
- [x] Context processor reuses `request.user_profile`.
- [x] `select_related` / `prefetch_related` used across views and services.

### Code quality

- [x] Legacy `tests.py` cleaned up.
- [x] `yoga_app/views.py` is a thin re-export shim.
- [x] Type hints added to enrollment and progress services.
- [x] Retry logic and `DEFAULT_FROM_EMAIL` used in tasks.

### Admin

- [x] Consultant admin fixed.
- [x] Booking admin includes user, slot, payment, and reminder fields.
- [x] Contact messages support inline read/unread.
- [x] Testimonials support inline approval.
- [x] Consultant slots have a dedicated admin.
- [x] Payments support verify/reject actions.
- [x] Payment proofs show a staff-only download link and hide the raw file field.

### DevOps

- [x] Multi-stage Dockerfile with non-root user and `collectstatic`.
- [x] Docker Compose with web, db, redis, and celery health checks.
- [x] Gunicorn configuration.
- [x] GitHub Actions CI with PostgreSQL, Redis, pytest, and Codecov.
- [x] `/health/` endpoint.

---

## Remaining Before Go-Live

These are operational/product items rather than code defects:

- **Real bank details** — set `COMPANY_BANK_NAME`,
  `COMPANY_BANK_ACCOUNT_NAME`, and `COMPANY_BANK_ACCOUNT_NUMBER` in production.
- **Live Paystack keys** — switch from test keys, configure the live webhook, and
  run a low-value live transaction.
- **Gmail SMTP** — confirm the sender account, app password, and deliverability.
- **Company identity** — fill in address, public email, phone, TIN, and VAT
  number where applicable.
- **Scheduled tasks** — add hourly `release_expired_slot_holds` and
  `send_booking_reminders` tasks on PythonAnywhere.
- **Readiness gate** — run `python manage.py booking_readiness --strict` and
  complete the smoke test in the deployment runbook.
- **Backups** — back up the database and `PRIVATE_MEDIA_ROOT` before deploying.

---

## Future Work

- **Recurring availability** — templates and bulk slot creation for consultants.
- **Automated refunds** — Paystack refund initiation and reconciliation.
- **Waitlists** — notify customers when a fully booked consultant adds slots.
- **Timezone preferences** — per-user timezone display and calendar settings.
- **SMS/WhatsApp reminders** — additional reminder channels.
- **Revenue analytics** — staff dashboard for booking revenue and conversion.
- **Public availability API** — expose open slots through the REST API.
- **Database connection pooling** — PgBouncer or `django-db-geventpool` for
  high-traffic production.
- **Media storage** — migrate legacy `*_url` fields to managed image storage
  where product requirements justify it.
