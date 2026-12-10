# Yoga Kailaasa

A full-stack Django platform for online yoga education, wellness practice,
consultant bookings, and community engagement.

> **Current release:** Phase 1 consultant bookings and payments
>
> **Baseline:** 459 tests passing · 84.17% coverage · 44 migrations

> **New to the project?** Start with [`ONBOARDING.md`](ONBOARDING.md). It takes
> you from a fresh clone to a safe first contribution without reading the full
> technical reference first.

## Features

- **Course platform** — structured video lessons, progress tracking, and PDF
  certificates on completion.
- **Wellness library** — yoga poses, breathing techniques (pranayama), mudras,
  guided meditations, chakra guide, and Kriya sessions.
- **Daily practice journal** — authenticated users log sessions with mood
  tracking and history.
- **Blog** — categories, tags, likes, comments, and a frontend draft editor.
- **Community** — course discussion forums, lesson comments, and reviews.
- **Course payments** — Paystack inline checkout with webhook verification and
  duplicate-enrollment prevention.
- **Consultant bookings** — staff-created slots, deposit or full payment,
  Paystack or bank transfer with private proof verification, reminders,
  calendar invites, and customer reschedule/cancel.
- **Staff portal** — booking dashboard, payment verification, and proof
  downloads.
- **Notifications** — in-app notification bell with unread count.
- **Global search** — live autocomplete across poses, breathing techniques, and
  courses.
- **REST API** — versioned at `/api/v1/` with JWT auth and OpenAPI docs.
- **Async tasks** — Celery + Redis for email, certificates, and image
  optimisation, with synchronous fallbacks.

## Tech Stack

| Layer | Technology |
|---|---|
| Backend | Django 5.2.3, Python 3.13 |
| Database | PostgreSQL 16 |
| Cache / broker | Redis 7 |
| Task queue | Celery 5.5.3 |
| Frontend | Tailwind CSS, Noto Serif + Manrope, Font Awesome |
| Rich text | CKEditor 5 |
| Payments | Paystack (inline JS + signed webhook) |
| Static files | WhiteNoise |
| API | Django REST Framework + drf-spectacular |
| PDF | ReportLab |
| Testing | pytest, pytest-django, hypothesis, factory-boy |

## Quick Start

```bash
# 1. Clone and create a virtual environment
git clone <repo>
cd yoga_kailasa_project
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure environment
cp .env.example .env
# Edit .env with SECRET_KEY, database credentials, Paystack keys,
# email settings, and bank details

# 4. Set up the database
python manage.py migrate
python manage.py createsuperuser

# 5. Run the development server
python manage.py runserver

# 6. Start Celery in a separate terminal
celery -A yoga_kailasa worker --loglevel=info
```

The development server runs with console email and `LocMemCache`, so Redis is
optional locally.

## Architecture at a Glance

```text
URL routing → views (HTTP/forms/permissions) → services (business rules)
            → models/database
            ├── Celery tasks (email, PDF, image optimisation)
            └── Paystack API / SMTP
```

Key design points:

- Business logic lives in `yoga_app/services/`, not in views.
- Slot booking is atomic (`select_for_update()` + a partial unique constraint).
- Payment and customer-management links are signed and expiring.
- Bank-transfer proofs are stored outside public media and streamed only to
  staff.
- Paystack webhooks are signature-checked, amount-checked in kobo, and
  idempotent.
- Development and production settings share `base.py` and are selected by
  `DJANGO_ENV`.

See [`Project_Documentation.md`](Project_Documentation.md) for the full
technical reference.

## Booking & Payments

The Phase 1 booking flow supports:

- Staff-created one-off slots.
- Deposit (default 30%) or full payment.
- Paystack card checkout with a 30-minute slot hold.
- Bank transfer with a 24-hour hold, private proof upload, and staff
  verification.
- Staff-recorded cash/offline balance payments.
- Confirmation, reminder, reschedule, and cancellation emails with `.ics`
  invites.
- Customer self-service via a signed 90-day management link.
- A 24-hour cancellation/reschedule window by default.

Production setup, webhook configuration, scheduled tasks, smoke tests, and
rollback steps are in
[`docs/booking_phase1_deployment.md`](docs/booking_phase1_deployment.md).

## Testing

```bash
# Full suite with coverage (same as CI)
python -m pytest -q

# Targeted tests without coverage
python -m pytest yoga_app/tests/test_booking_lifecycle.py -q --no-cov

# Static checks
python manage.py check
python manage.py makemigrations --check --dry-run
```

Coverage threshold: 70% (enforced in CI). Current baseline: 459 tests,
84.17% coverage.

## Documentation

| Document | Purpose |
|---|---|
| [`ONBOARDING.md`](ONBOARDING.md) | New-developer path: setup, code map, workflows, domain flows, first tasks, troubleshooting, checklists |
| [`docs/README.md`](docs/README.md) | Documentation index and most-used commands |
| [`Project_Documentation.md`](Project_Documentation.md) | Complete technical reference: models, routes, services, tasks, security, testing, deployment |
| [`docs/booking_phase1_deployment.md`](docs/booking_phase1_deployment.md) | Production runbook for bookings, Paystack, Gmail SMTP, private storage, scheduled tasks, smoke tests, rollback |
| [`Project_Improvements.md`](Project_Improvements.md) | Completed hardening work and remaining considerations |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | Contribution workflow, code style, migrations policy, PR checklist |

## API Documentation

- Swagger UI: `/api/v1/docs/`
- ReDoc: `/api/v1/redoc/`
- OpenAPI schema: `/api/v1/schema/`

## Environment Variables

See `.env.example` for the full list. The most important production values are:

| Variable | Notes |
|---|---|
| `SECRET_KEY` | Required — raises `RuntimeError` if missing |
| `DJANGO_ENV` | Set to `production` on the server |
| `DEBUG` | `'true'` for development, `'false'` for production |
| `ALLOWED_HOSTS` | Comma-separated production hostnames |
| `EXTRA_CSRF_TRUSTED_ORIGINS` | Include `https://` for tunnels/proxies |
| `POSTGRES_*` | Database connection |
| `REDIS_URL` | Optional in development; falls back to `LocMemCache` |
| `SITE_URL` | Used in email and payment links |
| `PAYSTACK_SECRET_KEY` / `PAYSTACK_PUBLIC_KEY` | Live keys in production |
| `PAYSTACK_WEBHOOK_URL` | `https://<domain>/payments/webhook/paystack/` |
| `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` | Gmail address and app password |
| `COMPANY_BANK_NAME` / `COMPANY_BANK_ACCOUNT_NAME` / `COMPANY_BANK_ACCOUNT_NUMBER` | Real transfer details |
| `BOOKING_*` | Deposit, hold, cancellation, and reminder policy |

## Deployment

Docker Compose is available for local/container deployments:

```bash
docker-compose up --build
```

Production on PythonAnywhere follows this order:

```bash
git pull
# update .env if needed
pip install -r requirements.txt        # only when dependencies changed
python manage.py collectstatic --noinput
python manage.py migrate               # only if migrations are pending
python manage.py booking_readiness --strict
# reload the web app
```

Never run `makemigrations` on the server. See the deployment runbook for the
full checklist.

## License

MIT — see [`LICENSE`](LICENSE).
