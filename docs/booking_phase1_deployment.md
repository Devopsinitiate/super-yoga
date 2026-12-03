# Booking Phase 1 — Deployment Runbook

This runbook covers the paid consultant-booking flow: staff-created slots,
Paystack and bank-transfer payments, proof verification, reminders, calendar
invites, and customer reschedule/cancel.

For the full technical reference, see
[`../Project_Documentation.md`](../Project_Documentation.md). For a docs index,
see [`README.md`](README.md).

> **Never run `makemigrations` on PythonAnywhere.** Migrations are generated
> and committed locally. The server only runs `migrate`, and only when there
> are pending migrations.

## 1. What Phase 1 includes

- Staff-created one-off `ConsultantSlot` records (admin).
- Slot booking with an atomic hold:
  - 30 minutes while a Paystack card payment is in progress.
  - 24 hours while a bank transfer is awaiting proof/verification.
- Deposit (default 30%) or full payment.
- Paystack checkout + signed webhook fulfilment.
- Bank-transfer instructions, private proof upload, and staff verification.
- Staff-recorded offline/balance payments.
- Confirmation, reminder, reschedule, and cancellation emails with `.ics`
  attachments.
- Customer self-service page with a signed 90-day management link.
- 24-hour cancellation/reschedule window by default.

## 2. Environment variables

Copy `.env.example` to `.env` and fill in the values below.

### Required in production

| Variable | Purpose |
|---|---|
| `SECRET_KEY` | Unique Django secret. Never reuse the development key. |
| `DJANGO_ENV` | Set to `production`. |
| `ALLOWED_HOSTS` | Comma-separated production hostnames. |
| `EXTRA_CSRF_TRUSTED_ORIGINS` | `https://yogakailasa.com,https://www.yogakailasa.com` |
| `POSTGRES_*` | Production database connection. |
| `SITE_URL` | `https://yogakailasa.com` — used in email links. |
| `PAYSTACK_SECRET_KEY` | Live secret key (`sk_live_...`). |
| `PAYSTACK_PUBLIC_KEY` | Live public key (`pk_live_...`). |
| `PAYSTACK_WEBHOOK_URL` | `https://yogakailasa.com/payments/webhook/paystack/` |
| `EMAIL_HOST_USER` | Gmail address used for transactional mail. |
| `EMAIL_HOST_PASSWORD` | Gmail app password (not the account password). |
| `COMPANY_BANK_NAME` | Real bank name. |
| `COMPANY_BANK_ACCOUNT_NAME` | Real account name. |
| `COMPANY_BANK_ACCOUNT_NUMBER` | Real account number. |

### Booking policy (defaults are safe to start)

| Variable | Default | Notes |
|---|---|---|
| `BOOKING_DEPOSIT_PERCENT` | `30` | Percentage due for a deposit. |
| `BOOKING_PAYSTACK_HOLD_MINUTES` | `30` | Card-checkout hold. |
| `BOOKING_BANK_TRANSFER_HOLD_HOURS` | `24` | Bank-transfer hold. |
| `BOOKING_CANCELLATION_HOURS` | `24` | Customer change/refund window. |
| `BOOKING_REMINDER_HOURS` | `24` | Reminder look-ahead window. |

`PRIVATE_MEDIA_ROOT` defaults to `<project>/var/payment_proofs`. It must stay
outside `MEDIA_ROOT`. Payment proofs are streamed only through the staff-only
`payment_proof_download_view`.

## 3. Paystack setup

1. Complete Paystack business verification and switch the dashboard to **Live**.
2. Add the live public and secret keys to `.env`.
3. In **Settings → API Keys & Webhooks**, set the webhook URL to:
   `https://yogakailasa.com/payments/webhook/paystack/`
4. Confirm the endpoint is reachable over HTTPS and returns HTTP 200 for a
   valid test event.
5. Run one low-value live transaction before announcing the flow.

Webhook fulfilment is idempotent: it checks the Paystack signature, validates
the amount in kobo, and routes by `Payment.purpose`. Do not disable signature
verification.

## 4. Gmail SMTP

Phase 1 keeps Gmail SMTP:

```dotenv
EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend'
EMAIL_HOST='smtp.gmail.com'
EMAIL_PORT='587'
EMAIL_USE_TLS='true'
EMAIL_HOST_USER='notifications@yogakailasa.com'
EMAIL_HOST_PASSWORD='<16-character app password>'
DEFAULT_FROM_EMAIL='Yoga Kailaasa <notifications@yogakailasa.com>'
```

Use a Google app password with 2-Step Verification enabled. If
`EMAIL_HOST_USER` is missing, production falls back to the console backend and
customers receive no mail; `booking_readiness` flags this as a blocking issue.

## 5. Private proof storage

- `PRIVATE_MEDIA_ROOT` must not be inside `MEDIA_ROOT`.
- The application user must be able to create/write the directory.
- Back up `var/payment_proofs` together with the database.
- Do not add a public URL or web-server alias for this directory.
- Only staff can download proofs; responses are marked `private, no-store`.

## 6. PythonAnywhere scheduled tasks

Add both commands as **hourly** tasks (Tasks tab), using the virtualenv Python:

```bash
# Release slots whose payment hold expired
python manage.py release_expired_slot_holds

# Email confirmed bookings starting inside BOOKING_REMINDER_HOURS
python manage.py send_booking_reminders
```

Both commands are safe to re-run. Reminders are claimed atomically so
overlapping runs do not send duplicates. Use `--dry-run` to preview.

## 7. Deploy order

From a PythonAnywhere Bash console:

```bash
cd ~/yoga_kailasa_project
git pull
# Update .env if new variables were added
pip install -r requirements.txt        # only when dependencies changed
python manage.py collectstatic --noinput
python manage.py migrate               # only if migrations are pending
python manage.py booking_readiness --strict
# Reload the web app from the Web tab
```

Check for pending migrations without applying them:

```bash
python manage.py showmigrations --plan | grep '\[ \]' || true
```

Never run `makemigrations` on the server.

## 8. Readiness command

```bash
python manage.py booking_readiness
python manage.py booking_readiness --strict   # exit 1 on blocking issues
python manage.py booking_readiness --skip-db  # skip migration check
```

It checks:

- `SECRET_KEY`, debug mode, allowed hosts, public site URL.
- Paystack keys and webhook URL (test keys are a warning).
- Gmail SMTP configuration.
- Real bank-transfer details.
- `PRIVATE_MEDIA_ROOT` separation and write access.
- Booking policy values.
- Collected static files and pending migrations.
- Manual reminders for scheduled tasks, the Paystack dashboard, and backups.

`[FAIL]` items block a strict deploy. `[WARN]` items should be reviewed.
`[INFO]` items are manual checks that cannot be verified from code.

## 9. Post-deploy smoke test

1. Create a slot in admin with a future start time and a price.
2. Book it as a visitor and choose **Pay with card**; confirm the slot shows
   **Held** and the hold expiry is about 30 minutes.
3. Complete a low-value Paystack payment; confirm the booking becomes
   **Confirmed** and the confirmation email arrives with an `.ics` attachment.
4. Book another slot and choose **Bank transfer**; upload a small proof file.
5. As staff, open **Teacher → Payments**, verify the proof, and confirm the
   booking is confirmed and the balance is recorded.
6. Open the customer management link, reschedule to another open slot, then
   cancel a different booking outside the 24-hour window.
7. Run `python manage.py send_booking_reminders --dry-run` and confirm eligible
   bookings are listed.
8. Run `python manage.py booking_readiness --strict`.

## 10. Rollback

- Keep the previous commit hash before pulling.
- If a deploy fails before `migrate`, `git checkout <previous-commit>` and
  reload.
- If a migration was applied, do not reverse it blindly. Restore the database
  backup taken before the deploy, then check out the previous commit.
- Payment proofs are files, not database rows: restore `var/payment_proofs`
  from backup alongside the database.

## 11. Known placeholders before go-live

- Real bank name, account name, and account number must be set in `.env`.
- `COMPANY_ADDRESS`, `COMPANY_EMAIL`, `COMPANY_PHONE`, and tax identifiers
  should be filled in for the footer, invoices, and legal pages.
- Confirm the production domain has working mail (MX records) if
  `COMPANY_EMAIL` uses that domain.
