# 01 — Local setup

Goal: a running development server, a working PostgreSQL database, and a green
test suite.

## Prerequisites

| Tool | Version | Why |
|---|---|---|
| Python | 3.13 | Project target; matches CI/Docker |
| PostgreSQL | 16 | **Required** — the settings have no SQLite fallback |
| Node.js | 18+ | Tailwind CSS build |
| Git | any recent | Source control |
| Redis | 7 (optional) | Celery broker; not needed for basic pages |
| Docker | optional | Easiest way to get PostgreSQL/Redis |

On Windows, commands below show PowerShell activation. On macOS/Linux, use
`source venv/bin/activate`.

## 1. Clone and create a virtual environment

```bash
git clone <repo-url>
cd yoga_kailasa_project

python -m venv venv
# Windows PowerShell
.\venv\Scripts\Activate.ps1
# macOS / Linux
# source venv/bin/activate

pip install -r requirements.txt
```

If PowerShell blocks activation, run `Set-ExecutionPolicy -Scope CurrentUser
RemoteSigned` once, or call `venv\Scripts\python.exe` directly.

## 2. Create `.env`

```bash
cp .env.example .env
```

Edit `.env` and set at minimum:

```dotenv
SECRET_KEY='<generated-value>'
DEBUG='true'
ALLOWED_HOSTS='localhost,127.0.0.1'
POSTGRES_DB='yoga_kailasa_db'
POSTGRES_USER='yoga_user'
POSTGRES_PASSWORD='yoga_password'
POSTGRES_HOST='localhost'
POSTGRES_PORT='5432'
```

Generate a key:

```bash
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

`SECRET_KEY` is mandatory: `base.py` raises `RuntimeError` at import time if it
is missing. Leave Paystack/email/bank values as-is for now; they are only needed
for payment and email work.

### `DJANGO_ENV` is read too early for `.env`

`yoga_kailasa/settings/__init__.py` chooses `development.py` or
`production.py` **before** `base.py` calls `load_dotenv()`. A `DJANGO_ENV` line
inside `.env` therefore does not select the settings module.

- The default is `development`, so local work normally needs nothing.
- For any command where you want production settings, export it in the shell:
  ```powershell
  $env:DJANGO_ENV='production'
  ```
- On PythonAnywhere it must be set in the WSGI file/environment, not only in
  `.env`.

## 3. Create the database

### Option A — local PostgreSQL (recommended for editing)

Create a role and database matching `.env`:

```bash
psql -U postgres
```

```sql
CREATE USER yoga_user WITH PASSWORD 'yoga_password';
CREATE DATABASE yoga_kailasa_db OWNER yoga_user;
\q
```

### Option B — Docker PostgreSQL

The `db` service in `docker-compose.yml` intentionally does **not** publish
port `5432` to the host, so a host-run Django process cannot reach it as
configured. Add a local-only override file (do not commit it if your team keeps
compose files shared):

```yaml
# docker-compose.override.yml
services:
  db:
    ports:
      - "5432:5432"
```

Then:

```bash
docker compose up -d db redis
```

Use the same `POSTGRES_*` values in `.env`. Docker Compose defaults are
`yoga_kailasa_db` / `yoga_user` / `yoga_password`.

> `docker compose up` also starts `web` and `celery` with **production**
> settings and gunicorn. For local development run only `db` and `redis`, and
> run Django on the host.

## 4. Migrate and create an admin user

```bash
python manage.py migrate
python manage.py createsuperuser
```

The project currently has 44 migrations. If `migrate` fails, see
[`06-troubleshooting.md`](06-troubleshooting.md).

## 5. Build the CSS once

`output.css` is committed, but it is generated. Install Node dependencies and
build:

```bash
npm ci          # or: npm install
npm run build   # minified one-off build
# during active template work:
npm run watch   # rebuilds on change
```

If your template change introduces new Tailwind classes and the page looks
unstyled, you forgot this step.

## 6. Run the app

```bash
python manage.py runserver
```

Open <http://127.0.0.1:8000/>. Useful entry points:

| URL | What |
|---|---|
| `/` | Home |
| `/admin/` | Django admin (superuser) |
| `/courses/` | Course list |
| `/booking/` | Consultant booking |
| `/api/v1/docs/` | Swagger UI |
| `/api/v1/redoc/` | ReDoc |

### Optional: Celery and Redis

Email, certificate PDFs, and image optimisation are Celery tasks. Without a
worker they are queued or skipped; the site still renders. To exercise them
locally:

```bash
# terminal 2, with Redis running
celery -A yoga_kailasa worker --loglevel=info
```

Development email uses the console backend, so messages print in the worker or
server terminal instead of being delivered. That is expected.

## 7. Verify the setup

```bash
python manage.py check
python -m pytest -q
```

The full suite is the CI gate: **459 tests**, coverage floor **70%**, run in
parallel via `pytest-xdist`. A first run takes a while.

For a quick targeted run, always disable coverage — partial runs cannot meet the
global threshold:

```bash
python -m pytest yoga_app/tests/test_booking_lifecycle.py -q --no-cov
```

## 8. Load something to look at

There is no seed/fixture command. Create content through `/admin/`:

1. Add a few `YogaPose`, `Course`, and `Consultant` records.
2. Add a `ConsultantSlot` with a future start time.
3. Add a `Testimonial` and mark it approved if you want the homepage populated.

The homepage shows randomized poses and the next open slot, so it is normal for
the layout to change between refreshes.

## Environment notes

- **`staticfiles/` and `media/` are gitignored.** `collectstatic` output is
  local/production state, not source.
- **`var/payment_proofs/` is private.** Bank-transfer proofs are stored outside
  `MEDIA_ROOT` and streamed only to staff. Never move them into `media/`.
- **Redis is optional locally.** `base.py` uses `LocMemCache`; production tries
  Redis and falls back to `LocMemCache` if unreachable.
- **Do not run `makemigrations` against a shared/production database.** See
  [`03-workflows.md`](03-workflows.md).

Next: [`02-codebase-map.md`](02-codebase-map.md)
