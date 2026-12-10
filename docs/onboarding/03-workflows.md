# 03 — Workflows

The loop for a normal change, plus the project-specific rules that are easy to
get wrong.

## The daily loop

```bash
git switch main
git pull --ff-only
git switch -c feature/short-description

# edit -> run targeted tests while iterating
python -m pytest path/to/test_file.py -q --no-cov

# refresh CSS if you changed template classes
npm run build

# pre-push checks
python manage.py check
python manage.py makemigrations --check --dry-run
python -m pytest -q

git add -p
git commit -m "feat: describe the user-visible change"
git push -u origin HEAD
```

Open a PR against `main`. CI runs migrations, `collectstatic --dry-run`, and the
full test suite with the 70% coverage gate. A PR that lowers coverage or leaves
model changes without a migration will fail.

## Branch and commit conventions

- Branches: `feature/...`, `bugfix/...`, `docs/...`, `chore/...`.
- Commits: imperative, scoped by area, e.g.
  `fix: release expired slot holds in the same transaction`.
- Keep migrations in the same commit as the model change.
- Do not mix large formatting churn with behaviour changes.

See `CONTRIBUTING.md` for the full PR checklist.

## Template and CSS changes

`output.css` is generated and committed. The server does not build CSS.

1. Prefer existing tokens/components from
   `yoga_app/static/css/design_tokens.css`.
2. Use Tailwind utilities in templates for layout/spacing.
3. If you add a new reusable component or a design token, add it **once** to
   `design_tokens.css`. Do not copy token blocks into page templates.
4. Rebuild:
   ```bash
   npm run build          # one-off minified build
   npm run watch          # while iterating
   ```
5. Commit `output.css` with the template change.
6. Check both desktop and a narrow viewport. Dense pages use the shared
   `.page-compact` class; do not fork it per page.

If a class works locally but not in production, suspect a stale `output.css` or
a missing `collectstatic`.

## Adding a page

1. **Route** — add `path(...)` and a name in `yoga_app/urls.py`.
2. **View** — add a function to the relevant `yoga_app/views/<area>_views.py`.
   Keep it thin: permissions, form handling, context, render.
3. **Template** — add `yoga_app/templates/yoga_app/<name>.html`, extending
   `base.html` or `base_detail.html`.
4. **Service** — if there is a business rule, put it in `services/`.
5. **Test** — add a view test (status, template, permissions) and a service test
   for the rule.
6. **Nav/link** — only if the page should be discoverable.
7. Run `python manage.py check` and the targeted tests.

## Adding business logic

Put it in `yoga_app/services/`, not in a view or model method, when it:

- touches payments, prices, holds, or slot state;
- spans multiple rows/tables and must be atomic;
- calls an external service (Paystack, email, storage);
- needs to be reused by a view, an API endpoint, and a management command.

Pattern used throughout the codebase: a class with `@staticmethod` methods that
returns `(success: bool, reason: str)` or a result dict, wraps writes in
`transaction.atomic()`, and raises/translates domain exceptions
(`SlotUnavailable`, `BookingChangeNotAllowed`). Follow the neighbouring service.

## Model changes and migrations

Migrations are **generated locally and committed**; production only applies
them.

```bash
python manage.py makemigrations
python manage.py sqlmigrate yoga_app 00XX   # inspect the SQL
python manage.py migrate
python manage.py makemigrations --check --dry-run
```

Rules:

1. **Never run `makemigrations` on PythonAnywhere.** The server may not have the
   source state you think it does, and generated migrations must be reviewed.
2. Commit the migration file with the model change.
3. On deploy, check first, then migrate only if something is pending:
   ```bash
   python manage.py showmigrations yoga_app | Select-String "\[ \]"
   python manage.py migrate --noinput
   ```
4. For data changes, write a data migration rather than editing rows by hand.
5. Constraints and indexes belong in the model `Meta`; include them in the
   migration.
6. If a migration is already applied in production, do not rewrite it. Add a
   new one.

## Testing

```bash
# Full CI-equivalent run (coverage gate, parallel)
python -m pytest -q

# Targeted run while iterating (no coverage gate)
python -m pytest yoga_app/tests/test_booking_lifecycle.py -q --no-cov

# One test
python -m pytest yoga_app/tests/test_booking_lifecycle.py::TestName::test_case -q --no-cov

# By marker
python -m pytest -m "not slow" -q --no-cov
```

Why `--no-cov` for partial runs: `pytest.ini` enforces
`--cov-fail-under=70` globally. Running one file will usually fail that gate
even when the test passes. Only the full suite needs coverage enabled.

Use the fixtures in `conftest.py` instead of hand-building users, courses,
slots, bookings, and payments. If you need a new shared object, add a fixture
there.

Test at the right level:

| You changed | Test type |
|---|---|
| A service rule | service test (fast, direct) |
| A view/permission | view test (`client`, status, template, redirect) |
| A model constraint | model test (`IntegrityError`) |
| An API endpoint | API test (`APIClient`, auth, schema) |
| A payment/webhook path | payment/booking test with mocked Paystack |

## JavaScript and CSP

The site uses a **per-request CSP nonce**. Inline event handlers
(`onclick="..."`) are blocked.

- Preferred: `data-*` attributes and delegated listeners in
  `yoga_app/static/yoga_app/js/kailasa.js`.
- If you truly need an inline `<script>`, add
  `nonce="{{ request.csp_nonce }}"`.
- Do not add `unsafe-inline` to CSP to make a snippet work.

Test in the browser console; a CSP violation is logged there with the blocked
directive.

## Email

- Development uses the console backend: messages appear in the terminal.
- Production uses SMTP only when `EMAIL_HOST_USER` is set; otherwise it falls
  back to console and logs a warning.
- Celery tasks wrap `.delay()` in `try/except`; if the broker is down, the
  action may be skipped rather than crash the request. Check logs when an email
  "did not send".
- Email templates live under `yoga_app/templates/yoga_app/emails/`.

## Payments locally

- Use Paystack **test** keys in `.env`.
- Webhooks need a public URL. For local testing, use a tunnel and set
  `PAYSTACK_WEBHOOK_URL` to the tunnel URL, or exercise the service directly in
  tests with mocked HTTP.
- Never put live keys in `.env` on a shared machine, and never commit them.

## Deploying to PythonAnywhere (summary)

Full procedure: [`../booking_phase1_deployment.md`](../booking_phase1_deployment.md).
The order is not optional:

```bash
# 1. Back up first (DB, media, private proofs) — see the runbook
# 2. Update code
git pull --ff-only

# 3. Only if requirements changed
pip install -r requirements.txt

# 4. Static files
python manage.py collectstatic --noinput

# 5. Only if migrations are pending
python manage.py showmigrations yoga_app
python manage.py migrate --noinput

# 6. Verify before reload
python manage.py booking_readiness --strict

# 7. Reload the web app, then smoke test
# 8. If broken: restore code/DB from the saved commit/backup and reload
```

Additional rules:

- Set `DJANGO_ENV=production` in the WSGI file/environment.
- Never run `makemigrations` on the server.
- Production uses `CompressedManifestStaticFilesStorage`; missing static output
  causes 500s. Always `collectstatic` before reload.
- Save the current commit (`git rev-parse HEAD`) before pulling so rollback is
  a known target.

## Useful commands

```bash
python manage.py check
python manage.py showmigrations
python manage.py shell
python manage.py collectstatic --noinput --dry-run
python manage.py release_expired_slot_holds --dry-run
python manage.py send_booking_reminders --dry-run
python manage.py booking_readiness
```

Next: [`04-domain-and-flows.md`](04-domain-and-flows.md)
