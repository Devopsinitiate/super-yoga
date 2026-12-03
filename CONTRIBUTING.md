# Contributing to Yoga Kailaasa

Thanks for helping improve Yoga Kailaasa. This guide covers the workflow,
local checks, migration policy, and documentation expectations.

## 1. Set Up the Project

```bash
git clone https://github.com/YOUR_USERNAME/yoga_kailasa_project.git
cd yoga_kailasa_project

python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env
# Fill in SECRET_KEY, database credentials, and optional Paystack/email values
python manage.py migrate
python manage.py createsuperuser
```

Run the development server:

```bash
python manage.py runserver
```

Celery is optional locally. The development settings use console email and
`LocMemCache`.

## 2. Create a Branch

Use a descriptive branch name:

```bash
git checkout -b feature/consultant-waitlist
git checkout -b bugfix/booking-hold-expiry
git checkout -b docs/update-booking-runbook
```

## 3. Make Changes

- Follow the existing layered structure:
  - HTTP concerns belong in `yoga_app/views/`.
  - Business rules belong in `yoga_app/services/`.
  - Data definitions belong in `yoga_app/models.py`.
- Prefer small, focused changes with tests.
- Preserve existing behaviour unless the change is intentional and documented.
- Keep templates consistent with the "Radiant Sanctuary" design system.
- Use `select_related` / `prefetch_related` for querysets that cross relations.
- Never log secrets, payment references linked to customers, or proof file
  contents.

## 4. Run the Checks

```bash
# Full test suite with coverage
python -m pytest -q

# Faster targeted run while iterating
python -m pytest yoga_app/tests/test_booking_lifecycle.py -q --no-cov

# Django checks
python manage.py check
python manage.py makemigrations --check --dry-run
```

The test suite uses `pytest`, not `manage.py test`. `pytest.ini` enables
parallel workers, coverage, and a 70% coverage gate.

Useful markers:

```bash
python -m pytest -m service -q
python -m pytest -m view -q
python -m pytest -m api -q
```

## 5. Database Migrations

- Generate migrations locally with `python manage.py makemigrations`.
- Commit the migration file with the model change.
- Run `python manage.py migrate` locally to verify it applies.
- Run `python manage.py makemigrations --check --dry-run` before opening a PR.
- **Never run `makemigrations` on PythonAnywhere.** The server only runs
  `migrate`, and only when there are pending migrations.

If a migration touches existing data, include a data migration or a clear
rollback note.

## 6. Documentation

Update documentation when a change affects:

- setup, environment variables, or deployment;
- public routes, staff routes, or API endpoints;
- models, status transitions, or payment behaviour;
- scheduled tasks or management commands;
- security controls or operational procedures.

Relevant files:

- `README.md` — project landing page and quick start.
- `Project_Documentation.md` — full technical reference.
- `docs/booking_phase1_deployment.md` — production booking/payment runbook.
- `Project_Improvements.md` — completed work and remaining considerations.

## 7. Commit Messages

Use [Conventional Commits](https://www.conventionalcommits.org/):

```text
<type>[optional scope]: <description>

[optional body]

[optional footer(s)]
```

Common types:

- `feat` — new feature
- `fix` — bug fix
- `docs` — documentation only
- `style` — formatting or whitespace
- `refactor` — code change without behaviour change
- `perf` — performance improvement
- `test` — tests only
- `build` — build or dependency changes
- `ci` — CI configuration
- `chore` — maintenance
- `revert` — revert a previous commit

Examples:

```bash
git commit -m "feat: add consultant waitlist"
git commit -m "fix: release slot when bank transfer is rejected"
git commit -m "docs: update booking deployment runbook"
```

## 8. Pull Request Checklist

Before opening a PR, confirm:

- [ ] The change is scoped to one feature or fix.
- [ ] New behaviour has tests.
- [ ] `python -m pytest -q` passes.
- [ ] `python manage.py check` is clean.
- [ ] `python manage.py makemigrations --check --dry-run` reports no changes.
- [ ] Documentation is updated where needed.
- [ ] No secrets, `.env` values, customer data, or payment proofs are committed.
- [ ] The PR description explains the problem, the approach, and any migration
      or deployment steps.

## 9. Reporting Bugs

Open an issue with:

- A clear description of the bug.
- Steps to reproduce.
- Expected and actual behaviour.
- Environment details (local, Docker, PythonAnywhere).
- Relevant logs with secrets and customer data removed.

## 10. Feature Requests

Open an issue describing:

- The problem the feature solves.
- The proposed behaviour.
- Any alternatives considered.
- Whether it affects payments, bookings, or production deployment.

Thank you for contributing to Yoga Kailaasa.
