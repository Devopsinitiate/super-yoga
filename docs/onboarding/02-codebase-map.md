# 02 — Codebase map

Read this once, then keep it open while tracing your first request.

## Top level

```text
yoga_kailasa_project/
├── manage.py
├── conftest.py                  # shared pytest fixtures (users, courses, bookings…)
├── pytest.ini                   # Django settings, coverage gate, xdist
├── requirements.txt
├── package.json                 # Tailwind build scripts
├── docker-compose.yml           # db / redis / web / celery
├── Dockerfile
├── gunicorn.conf.py
├── .env.example                 # full environment-variable reference
├── README.md
├── CONTRIBUTING.md
├── ONBOARDING.md                # start here
├── Project_Documentation.md     # deep technical reference
├── docs/
│   ├── README.md
│   ├── booking_phase1_deployment.md
│   └── onboarding/              # this toolkit
├── yoga_kailasa/                # project package (settings, root URLs, WSGI/Celery)
├── yoga_app/                    # the application
├── templates/                   # project-level template overrides
├── media/                       # public uploads (gitignored)
├── var/payment_proofs/          # private bank-transfer proofs (gitignored)
└── staticfiles/                 # collectstatic output (gitignored)
```

## `yoga_kailasa/` — project plumbing

| File | Responsibility |
|---|---|
| `settings/__init__.py` | Chooses `development` or `production` from `DJANGO_ENV` |
| `settings/base.py` | Shared config: env vars, PostgreSQL, cache, email, static/media, CSP, DRF, CKEditor |
| `settings/development.py` | `DEBUG=True`, plain static storage, console email |
| `settings/production.py` | `DEBUG=False`, manifest static storage, SMTP, security headers, Redis probe |
| `urls.py` | Root URLconf; includes app URLs, admin, API |
| `wsgi.py` / `asgi.py` | Server entry points |
| `celery.py` | Celery app configuration |

If something behaves differently between your machine and production, start
here.

## `yoga_app/` — the application

### Routing and HTTP

```text
yoga_app/urls.py                 all page routes (public, auth, wellness, blog, booking, staff)
yoga_app/api/urls.py             /api/v1/ router
yoga_app/views/                  one module per area
  __init__.py                    re-exports the public view functions; home view
  auth_views.py                  login/logout/register/profile
  blog_views.py                  list, detail, create/edit, likes, comments
  booking_views.py               booking page, payment, manage, staff dashboard
  content_views.py               yoga poses and breathing technique lists/details
  course_views.py                course list/detail/content, reviews, free enrollment, completion
  discussion_views.py            course forums and topic posts
  feedback_views.py              feedback and newsletter
  payment_views.py               Paystack initiation/webhook, proofs
  search_views.py                global search + autocomplete
  teacher_views.py               teacher/consultant workspace
  user_views.py                  dashboards and notifications
  wellness_views.py              mudras, meditations, chakras, daily practice, kriyas
```

`yoga_app/views.py` is a **legacy duplicate** of `views/__init__.py`. Prefer
importing from `yoga_app.views` (the package). If you must edit the legacy
module, keep both in sync.

### Business logic

```text
yoga_app/services/
  blog_service.py            posts, comments, likes, permissions
  booking_service.py         slot holds, booking creation, reschedule/cancel, signed links
  discussion_service.py      topics/posts/replies
  enrollment_service.py      free/paid enrollment, lesson and course completion
  notification_service.py    in-app notifications
  payment_service.py         Paystack init/verify/webhook, amounts, idempotency
  progress_service.py        course progress and certificates
  readiness.py               deploy readiness checks used by booking_readiness
  report_service.py          staff reporting/export
  review_service.py          course reviews
  search_service.py          search queries
```

Rule: views call services; services call models and external APIs. If a change
involves money, slots, enrollment, or a multi-row transition, it belongs here.

### Data and cross-cutting code

| File | Responsibility |
|---|---|
| `models.py` | All 32 models, status constants, constraints, upload paths |
| `forms.py`, `forms_password.py` | Forms and validation |
| `middleware.py` | Per-request CSP nonce and `request.user_profile` |
| `context_processors.py` | `company` identity and `user_profile` for templates |
| `storage.py` | `PrivateMediaStorage` for payment proofs |
| `tasks.py` | Celery tasks: email, certificates, image optimisation |
| `admin.py` | Django admin registrations |
| `validators.py` | Shared validators |
| `templatetags/` | `app_filters.py`, `custom_filters.py` |

### Management commands

```text
yoga_app/management/commands/
  audit_consultants.py          data audit
  booking_readiness.py          pre-deploy / pre-payment checks (--strict)
  release_expired_slot_holds.py release stale holds (--dry-run)
  send_booking_reminders.py     email reminders for upcoming sessions (--dry-run)
```

### Templates and static

```text
yoga_app/templates/yoga_app/
  base.html                 global shell (nav, footer, CSP nonce, JS include)
  base_detail.html          detail-page shell
  index.html                home
  ...                       one template per page
  emails/                   transactional email bodies
  registration/             login/register/password templates
  teacher/                  teacher/consultant workspace

yoga_app/static/css/
  design_tokens.css         shared design system: tokens, components, .page-compact
  input.css                 Tailwind entry + @import of design tokens
  output.css                generated Tailwind build (committed)
  style.css                 legacy/global styles
yoga_app/static/yoga_app/js/kailasa.js   shared JS (event delegation, CSP-safe)
```

There is also a root `templates/yoga_app/request_report.html` override. Django
searches app templates and project templates; know which one you are editing.

## Tests

```text
yoga_app/tests/
  test_api.py
  test_bank_transfers.py
  test_booking_admin.py
  test_booking_hardening.py
  test_booking_lifecycle.py
  test_booking_payments.py
  test_booking_slots.py
  ... (models, views, services, security, search, wellness, blog)
conftest.py                 shared fixtures
```

Tests mirror the service/view split. When you add a rule, add a test at the
level where the rule lives (service tests are usually fastest and clearest).

## Trace a request: `/courses/`

1. `yoga_kailasa/urls.py` includes `yoga_app.urls`.
2. `yoga_app/urls.py` maps `courses/` → `course_list_view`.
3. `yoga_app/views/course_views.py` builds context and renders a template.
4. The template extends `base.html`, which includes `design_tokens.css`,
   `output.css`, `kailasa.js`, and the CSP nonce.
5. If enrollment or payment is involved, the view delegates to
   `enrollment_service` / `payment_service`.

Trace a booking the same way through `booking/` → `booking_views.py` →
`booking_service.py` → `models.py`.

## Where does my change go?

| Change | Start here |
|---|---|
| New page/route | `yoga_app/urls.py` + a view module + template |
| New business rule | `yoga_app/services/` (+ test) |
| New field/table | `yoga_app/models.py` + migration + admin/forms/templates |
| Styling | `design_tokens.css` for tokens/components; Tailwind classes in templates |
| Shared JS behaviour | `kailasa.js` (delegated, no inline handlers) |
| Email content | `templates/.../emails/` + `tasks.py` |
| Deploy/ops | `docs/booking_phase1_deployment.md` |
| API endpoint | `yoga_app/api/viewsets.py` + serializers + `api/urls.py` |

Next: [`03-workflows.md`](03-workflows.md)
