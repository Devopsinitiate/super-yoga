# 05 — First tasks

Pick one. Do it end to end — code, test, CSS if needed, docs if behaviour
changed. Ask for a review before expanding scope.

The order below goes from "no risk" to "touches real state". Start at the top if
this is your first Django project or your first week here.

---

## Task 1 — Add a regression test (warm-up)

**Goal:** prove you can run the suite and place a test correctly.

**Do this:**

1. Pick a public page, e.g. `/blog/` or `/courses/`.
2. Add a test to the matching file in `yoga_app/tests/` that asserts:
   - status `200`,
   - the expected template is used,
   - a key context variable or heading is present.
3. Run it:
   ```bash
   python -m pytest yoga_app/tests/test_views.py -q --no-cov
   ```

**Done when:** the test fails for the right reason if you temporarily break the
view, and passes after you revert.

**Why first:** it teaches the fixture layout and the `--no-cov` rule without
risking behaviour.

---

## Task 2 — Improve an empty state or accessibility detail

**Goal:** a small template change with a visible result.

**Ideas:**

- Add a helpful empty state to `blog_list.html` or `my_blog_posts.html` when
  there are no posts.
- Add `aria-label` / visible focus styles to an icon-only button in `base.html`.
- Improve a form error summary in `booking_page.html` or `profile_edit.html`.

**Files:** the template, plus `design_tokens.css` only if you need a reusable
class. Rebuild CSS if you add classes:

```bash
npm run build
```

**Done when:**

- Keyboard-only navigation works,
- the page renders at mobile and desktop widths,
- `python -m pytest yoga_app/tests/ -q --no-cov` still passes,
- `output.css` is committed if it changed.

---

## Task 3 — Add a model field end to end (guided)

**Goal:** practise the model → migration → admin → template → test path safely.

Example: add a `is_featured` boolean to `YogaPose` so the homepage can prefer
featured poses.

**Steps:**

1. **Model** — in `yoga_app/models.py`, add:
   ```python
   is_featured = models.BooleanField(
       default=False,
       db_index=True,
       help_text="Show this pose in featured/homepage selections.",
   )
   ```
2. **Migration** — locally only:
   ```bash
   python manage.py makemigrations yoga_app
   python manage.py migrate
   ```
   Inspect the generated file. It should be a simple `AddField`.
3. **Admin** — add `is_featured` to the `YogaPose` admin `list_display` /
   `list_filter` in `yoga_app/admin.py`.
4. **Query** — in `yoga_app/views/__init__.py`, decide the behaviour. Keep it
   backward compatible, e.g. prefer featured but fall back to random:
   ```python
   featured = list(YogaPose.objects.filter(is_featured=True).order_by('?')[:3])
   if len(featured) < 3:
       featured += list(
           YogaPose.objects.filter(is_featured=False).order_by('?')[: 3 - len(featured)]
       )
   ```
   Keep the existing context key (`yoga_poses`) so the template does not break.
5. **Test** — create a pose with `is_featured=True` and assert it appears in the
   home context; create only non-featured poses and assert the page still works.
6. **Verification:**
   ```bash
   python manage.py makemigrations --check --dry-run
   python manage.py check
   python -m pytest yoga_app/tests/test_views.py -q --no-cov
   ```

**Done when:** a fresh database can migrate from zero, the admin exposes the
field, and the homepage never renders fewer than the expected poses.

**Do not:** edit an already-applied migration, or run `makemigrations` on the
server.

---

## Task 4 — Add a read-only service helper + tests

**Goal:** learn the service layer without changing money or state.

Example: add a helper that returns a human-readable summary of a booking's
payment state for staff templates.

**Files:**

- `yoga_app/services/booking_service.py` (or `payment_service.py`),
- the staff template that displays it,
- `yoga_app/tests/test_booking_*.py`.

**Rules:**

- Read-only: no writes, no `.save()`, no external calls.
- Return plain data (string/dict), not a queryset or model instance.
- Keep the wording in one place so staff pages and emails do not drift.
- Add tests for: unpaid, deposit paid, fully paid, refunded.

**Done when:** the template no longer contains branching logic for the label,
and tests cover each state.

---

## Task 5 — Add an API filter (contract change)

**Goal:** extend the API in a way that is documented and permission-safe.

Example: allow `GET /api/v1/blog/?category=<slug>`.

**Steps:**

1. Inspect `yoga_app/api/viewsets.py` for the `BlogPostViewSet` filterset.
2. Add the filter (django-filter) and make sure unpublished posts stay hidden
   for anonymous users.
3. Add tests in `yoga_app/tests/test_api.py`:
   - filter returns only matching published posts,
   - anonymous access cannot see drafts,
   - no filter still returns the normal list.
4. Check the schema still renders at `/api/v1/docs/`.

**Done when:** the filter is documented by the schema and negative access is
tested, not just the happy path.

---

## Good follow-up tasks

- Add a `--dry-run` example to a management command's `help` text.
- Add a missing `select_related`/`prefetch_related` to a list view and a query
  count test.
- Add a test for the CSP nonce presence on a page with inline script.
- Improve the `.page-compact` documentation in `design_tokens.css`.
- Add a readiness check for a new required environment variable.

## Do not start with

- Payment fulfilment or webhook changes.
- Slot claiming/cancellation logic.
- Rewriting an applied migration.
- Changing `settings/base.py` security headers.
- Moving `PaymentProof` storage.
- A broad template refactor across many pages.

These are fine later, with review and tests. Start with something small enough
to finish in a day.

Next: [`06-troubleshooting.md`](06-troubleshooting.md)
