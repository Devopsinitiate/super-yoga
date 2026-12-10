# Onboarding: Yoga Kailaasa

Welcome. This is the fast path from "I just cloned the repo" to "I can change
this safely and ship it."

You do **not** need to read the whole `Project_Documentation.md` first. Work
through this file and the modules in [`docs/onboarding/`](docs/onboarding/README.md).
That reference is there for depth when you need it.

## First day at a glance

| Time | Do this | Outcome |
|---|---|---|
| 15 min | Read this page | You know the moving parts and the rules |
| 30 min | [Setup](docs/onboarding/01-setup.md) | App runs locally, tests pass |
| 30 min | [Codebase map](docs/onboarding/02-codebase-map.md) | You know where things live |
| 20 min | [Workflows](docs/onboarding/03-workflows.md) | You can make a change correctly |
| 30 min | [Domain and flows](docs/onboarding/04-domain-and-flows.md) | You understand bookings/payments |
| 1–2 h | [First tasks](docs/onboarding/05-first-tasks.md) | First real contribution |

Keep [`CHECKLIST.md`](docs/onboarding/CHECKLIST.md) open while you work.

## The mental model

```text
request
  -> yoga_kailasa/urls.py + yoga_app/urls.py   (routing)
  -> yoga_app/views/<area>_views.py            (HTTP, forms, permissions)
  -> yoga_app/services/<area>_service.py       (business rules, transactions)
  -> yoga_app/models.py                        (data, constraints, statuses)
  -> templates/yoga_app/*.html + static/       (presentation)

side effects
  -> yoga_app/tasks.py (Celery)  -> email / PDF / image work
  -> Paystack API + signed webhooks
  -> database (PostgreSQL), cache (Redis or LocMemCache)
```

Three ideas explain most of the codebase:

1. **Views stay thin.** Anything with money, slots, enrollment, or status
   transitions belongs in a service.
2. **State is explicit.** Slots are `open` / `held` / `booked`; bookings move
   through a documented status set; payments are derived from `Payment` rows.
3. **Money and access links are signed, expiring, and verified.** Do not invent
   a shortcut around `payment_service` or `booking_service`.

## Rules of the road

These are non-negotiable in this project:

1. **Never run `makemigrations` on PythonAnywhere.** Generate migrations
   locally, commit them, and only run `migrate` on the server when pending.
2. **Never commit secrets or customer data.** `.env`, `media/`, `var/`,
   payment proofs, and customer exports stay out of git. They are already in
   `.gitignore`; do not fight it.
3. **Back up before touching production.** Database, `media/`, and
   `var/payment_proofs` first. Then prepare, verify, and only then reload.
4. **Business logic goes in a service.** If you are writing payment, slot, or
   enrollment logic inside a view, stop and move it.
5. **Rebuild Tailwind after template class changes.** `output.css` is committed;
   `python manage.py runserver` will not rebuild it.

## Where to go next

- **Setting up:** [`docs/onboarding/01-setup.md`](docs/onboarding/01-setup.md)
- **Finding code:** [`docs/onboarding/02-codebase-map.md`](docs/onboarding/02-codebase-map.md)
- **Making changes:** [`docs/onboarding/03-workflows.md`](docs/onboarding/03-workflows.md)
- **Understanding bookings/payments:** [`docs/onboarding/04-domain-and-flows.md`](docs/onboarding/04-domain-and-flows.md)
- **First contribution:** [`docs/onboarding/05-first-tasks.md`](docs/onboarding/05-first-tasks.md)
- **Something is broken:** [`docs/onboarding/06-troubleshooting.md`](docs/onboarding/06-troubleshooting.md)
- **Pre-flight checks:** [`docs/onboarding/CHECKLIST.md`](docs/onboarding/CHECKLIST.md)

Deep references (read when needed, not front to back):

- [`Project_Documentation.md`](Project_Documentation.md) — complete technical
  reference: models, routes, services, tasks, security, testing.
- [`docs/booking_phase1_deployment.md`](docs/booking_phase1_deployment.md) —
  production runbook for bookings, Paystack, email, private storage, rollback.
- [`CONTRIBUTING.md`](CONTRIBUTING.md) — contribution workflow and PR checklist.
- [`Project_Improvements.md`](Project_Improvements.md) — completed hardening and
  known remaining work.

## Glossary

| Term | Meaning |
|---|---|
| Slot | A staff-created bookable consultant session (`ConsultantSlot`) |
| Hold | A temporary reservation while payment is in progress |
| Deposit | Partial payment (default 30%) with the balance due later |
| Proof | Private bank-transfer receipt uploaded by a customer |
| Signed link | URL with a time-limited token for payment or booking management |
| Readiness | `booking_readiness` checks that block an unsafe deploy |
| Compact page | Shared `.page-compact` density treatment in `design_tokens.css` |
