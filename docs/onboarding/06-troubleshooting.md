# 06 — Troubleshooting

Symptom → likely cause → fix. Start with the exact error text; Django usually
tells you which layer failed.

## Setup and startup

| Symptom | Cause | Fix |
|---|---|---|
| `RuntimeError: SECRET_KEY environment variable is not set` | `.env` missing `SECRET_KEY`, or you ran from the wrong directory | Add `SECRET_KEY` to `.env` at the repo root; confirm `BASE_DIR` is the project root |
| `ImproperlyConfigured: Invalid DJANGO_ENV value` | Typo in `DJANGO_ENV` | Use exactly `development` or `production` |
| `.env` changes to `DJANGO_ENV` are ignored | `settings/__init__.py` reads the real environment **before** `base.py` loads `.env` | Export it in the shell / WSGI config: `$env:DJANGO_ENV='production'` |
| `psycopg2.OperationalError: connection refused` | PostgreSQL not running, wrong host/port, or Docker `db` port not published | Start Postgres; verify `POSTGRES_HOST`/`PORT`; add the `5432:5432` override from `01-setup.md` |
| `FATAL: database "yoga_kailasa_db" does not exist` | DB not created | `createdb`/`CREATE DATABASE`, or `docker compose up -d db` |
| `password authentication failed` | `.env` credentials do not match the role | Align `POSTGRES_USER`/`PASSWORD`, or reset the role |
| PowerShell will not activate the venv | Execution policy | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, or call `venv\Scripts\python.exe` |
| `ModuleNotFoundError` after install | Wrong interpreter/venv | `where python`, activate the venv, reinstall `-r requirements.txt` |

## Server, templates, and static

| Symptom | Cause | Fix |
|---|---|---|
| Page shows old HTML after an edit | `runserver --noreload` and/or a second server still listening | Restart the server; ensure only one process owns port 8000 |
| `[Errno 10048] address already in use` | Another server instance | Find and stop it: `Get-NetTCPConnection -LocalPort 8000` → `Stop-Process -Id <pid>` |
| New Tailwind classes have no effect | `output.css` not rebuilt | `npm run build` (or `npm run watch`), then hard-refresh |
| Styles work in dev but not production | Stale/missing `collectstatic` output with manifest storage | `python manage.py collectstatic --noinput`, then reload |
| `ValueError: Missing staticfiles manifest entry` | Same as above; a referenced file is not collected | Run `collectstatic`, check the file exists under `STATICFILES_DIRS` |
| `TemplateDoesNotExist` | Wrong app/path or template not saved | Templates live in `yoga_app/templates/yoga_app/`; root overrides in `templates/yoga_app/` |
| 404 for an uploaded image in production | Media not served/configured by the host | Check the PythonAnywhere static mapping for `media/`; do not put proofs there |
| Admin looks unstyled | Django admin static not collected/served | Run `collectstatic`; verify WhiteNoise/static mapping |

## CSP and JavaScript

| Symptom | Cause | Fix |
|---|---|---|
| `Refused to execute inline event handler` | CSP blocks `onclick=` etc. | Use `data-*` + delegated listeners in `kailasa.js` |
| `Refused to execute inline script` | Inline `<script>` without a nonce | Add `nonce="{{ request.csp_nonce }}"` |
| A library script is blocked | Domain not allowlisted in CSP | Update the CSP directive in `middleware.py` deliberately; do not add `unsafe-inline` |
| Works on one page, not another | Nonce missing from a custom base template | Extend `base.html` or include the nonce |

Check the browser console for the exact blocked directive before changing CSP.

## Tests and coverage

| Symptom | Cause | Fix |
|---|---|---|
| Targeted test run fails the 70% coverage gate | `pytest.ini` enforces global coverage | Add `--no-cov` for partial runs; only the full suite needs coverage |
| `pytest-xdist` worker crash / hang | Too many workers or a shared-resource test | Run `-p no:xdist` (or `-n 0`) to isolate; fix the test's shared state |
| Tests pass alone, fail in the suite | Order-dependent global state (cache, settings, files) | Use fixtures/`override_settings`; clean up files; avoid module-level mutation |
| `Skipped: Database access not allowed` | Missing `@pytest.mark.django_db` / fixture | Use the DB fixtures from `conftest.py` |
| Hypothesis test is slow/flaky | Unbounded strategy | Constrain with `max_examples` / `settings`; mark `slow` if needed |
| `relation ... does not exist` in tests | Migrations out of sync | `python manage.py makemigrations`, commit, rerun |

Run the full suite before pushing:

```bash
python -m pytest -q
```

## Migrations and database

| Symptom | Cause | Fix |
|---|---|---|
| `You have N unapplied migration(s)` | Local DB behind the code | `python manage.py migrate` |
| `makemigrations --check` fails in CI | Model change without a committed migration | `makemigrations` locally, inspect, commit |
| `Table ... already exists` | Migration state diverged (often a manual DB change) | Do **not** fake blindly; inspect `showmigrations`, restore a backup locally, or `migrate --fake-initial` only when correct |
| Need to change an applied migration | Never rewrite history | Add a new migration |
| Production is missing a column | `migrate` not run after deploy | Run `showmigrations`, then `migrate --noinput`; see the runbook |

**Never** run `makemigrations` on PythonAnywhere. Generate locally, review, commit.

## Payments and email

| Symptom | Cause | Fix |
|---|---|---|
| Paystack checkout does not open | Missing/invalid `PAYSTACK_PUBLIC_KEY`, CSP blocking the script, or no booking hold | Check keys, browser console, and that the hold has not expired |
| Webhook never arrives locally | Paystack cannot reach `localhost` | Use a tunnel and set `PAYSTACK_WEBHOOK_URL`; or test the service with mocks |
| Payment succeeds but booking stays `pending_payment` | Fulfilment not reached, signature/amount rejected, or exception | Check server logs; verify kobo amount and secret; re-drive verify/webhook |
| Payment credited twice | A new path bypassed idempotency | Route fulfilment through `payment_service`; assert success-state guard |
| Email not delivered in dev | Console backend | Look in the terminal — that is the delivery |
| Email not delivered in production | `EMAIL_HOST_USER` unset → console fallback; wrong app password; worker down | Set SMTP env vars, check logs/worker, test with a real address |
| Reminder/cancellation duplicates | Scheduled task overlap | The claim is atomic; check you did not add a second sender or clear `reminder_sent_at` |
| Proof download 403 for staff | Wrong permission/storage path | Confirm staff login and `PRIVATE_MEDIA_ROOT`; proofs are staff-only by design |
| Proof file missing | File was moved/deleted or stored under public media | Restore from backup; never relocate `var/payment_proofs` into `media/` |

Payment debugging rule: reproduce in a test with a mocked Paystack response
before touching production data.

## HTTP and deployment

| Symptom | Cause | Fix |
|---|---|---|
| `DisallowedHost` | Host not in `ALLOWED_HOSTS` | Add the hostname (no scheme) to `.env`/server env |
| `CSRF verification failed` behind a tunnel/proxy | Origin not trusted | Add `https://...` to `EXTRA_CSRF_TRUSTED_ORIGINS` |
| Redirect loop after enabling HTTPS | Proxy not forwarding `X-Forwarded-Proto` | Ensure the proxy sets it; `SECURE_PROXY_SSL_HEADER` is configured |
| 500 only in production | `DEBUG=False` hides the traceback; often static manifest or env | Check the error log; run `booking_readiness --strict`; `collectstatic` |
| Deploy "succeeds" but old code runs | Wrong directory, reload not clicked, or pull failed | Confirm `git rev-parse HEAD` on the server; reload the web app |
| Booking readiness fails | Missing payment/email/storage config or pending migrations | Read each `[FAIL]` line; fix before reload |
| Rollback needed | Bad deploy | Restore the saved commit and DB backup, then reload; see the runbook |

## Privacy and safety

- Do not paste `.env`, payment references, customer emails, or proof files into
  issues, chat, or logs.
- Do not disable CSP, TLS redirects, or staff-only checks to "test quickly" in
  production.
- Do not run destructive SQL against production. Use a backup and a dry run.

## Still stuck?

1. Re-read the exact error and the file/line it names.
2. Run the smallest command that reproduces it (`manage.py check`, one test).
3. Search the codebase for the error text or setting name.
4. Check `Project_Documentation.md` and the booking runbook.
5. Ask with: what you ran, the full error, and what you changed. Never include
   secrets.

Next: [`CHECKLIST.md`](CHECKLIST.md)
