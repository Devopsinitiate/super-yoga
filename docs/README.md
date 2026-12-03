# Documentation Index

| Document | Purpose |
|---|---|
| [`../README.md`](../README.md) | Project landing page, quick start, feature overview |
| [`../Project_Documentation.md`](../Project_Documentation.md) | Complete technical reference: architecture, models, routes, services, tasks, security, testing, deployment |
| [`booking_phase1_deployment.md`](booking_phase1_deployment.md) | Production runbook for consultant bookings, Paystack, Gmail SMTP, private proof storage, scheduled tasks, smoke tests, and rollback |
| [`../Project_Improvements.md`](../Project_Improvements.md) | Completed hardening work, go-live checklist, and future work |
| [`../CONTRIBUTING.md`](../CONTRIBUTING.md) | Contribution workflow, local checks, migration policy, and PR checklist |

## Most-used commands

```bash
# Local checks
python manage.py check
python manage.py makemigrations --check --dry-run
python -m pytest -q

# Booking operations
python manage.py release_expired_slot_holds --dry-run
python manage.py send_booking_reminders --dry-run
python manage.py booking_readiness --strict

# Production deploy order (PythonAnywhere)
git pull
pip install -r requirements.txt        # only when dependencies changed
python manage.py collectstatic --noinput
python manage.py migrate               # only if migrations are pending
python manage.py booking_readiness --strict
# reload the web app
```

Never run `makemigrations` on the server.
