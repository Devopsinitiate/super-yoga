# 04 — Domain and flows

The project is more than a content site. This module explains the domains that
carry real state and money, so you do not break them while polishing a page.

## Domain map

| Domain | Main models | Service | Views/templates |
|---|---|---|---|
| Accounts | `User`, `UserProfile` | — (signals) | `auth_views`, `user_views` |
| Wellness | `YogaPose`, `BreathingTechnique`, `Mudra`, `Meditation`, `Chakra`, `DailyPractice`, `KriyaSession`, `KriyaStep` | `search_service` | `content_views`, `wellness_views` |
| Courses | `Course`, `Module`, `Lesson`, `UserProfile.enrolled_courses`, completions | `enrollment_service`, `progress_service` | `course_views` |
| Community | `DiscussionTopic`, `DiscussionPost`, `LessonComment`, `CourseReview` | `discussion_service`, `review_service` | `discussion_views` |
| Blog | `BlogPost`, `BlogPostCategory`, `BlogComment`, `Tag` | `blog_service` | `blog_views` |
| Bookings | `Consultant`, `ConsultantSlot`, `Booking` | `booking_service` | `booking_views` |
| Payments | `Payment`, `PaymentProof` | `payment_service` | `payment_views`, staff templates |
| Notifications | `Notification` | `notification_service` | `user_views` |
| Homepage content | `Testimonial`, `HighlightSession` | — | `views/__init__.py` |
| API | serializers/viewsets | services | `api/` |
| Ops | — | `readiness` | management commands |

## Accounts

- `UserProfile` is created automatically by a `post_save` signal on `User`.
- Profile pictures are optimised asynchronously; a missing worker does not block
  registration.
- `UserProfile.enrolled_courses` is the source of truth for access. Payments and
  free enrollment both add to it.
- `last_viewed_lesson` powers course resume.

If you add a user-facing preference, add it to `UserProfile` and decide whether
it affects email, in-app notifications, or both.

## Courses and enrollment

Two paths:

1. **Free course** — `EnrollmentService.enroll_free_course()` creates a
   zero-amount `Payment` with status `success`, adds the course to the profile,
   and queues a confirmation email.
2. **Paid course** — `payment_service` initiates Paystack checkout; webhook or
   callback fulfilment verifies the amount and calls enrollment.

Invariants:

- Do not add to `enrolled_courses` outside `enrollment_service` /
  `payment_service`.
- Enrollment is idempotent: duplicate calls return `already_enrolled`.
- Lesson completion and course completion are separate rows; certificates are
  generated in a Celery task.
- Progress is calculated in `progress_service`; do not recompute it ad hoc in a
  template.

## Wellness content

Mostly CRUD/content. Notes:

- Descriptions use CKEditor 5. Sanitisation and rendering go through the existing
  template/filter path.
- `difficulty` and `chakra` are indexed and used for filtering.
- The homepage picks three random poses; this is intentional and prevents full
  page caching.

## Blog

- Drafts are private to the author; published posts are public.
- The editor is a frontend form, not the Django admin.
- Likes and comments have uniqueness/ownership rules in `blog_service`.
- Publishing can queue `send_new_blog_post_notifications`.
- Blog pages use the shared compact density (`.page-compact`); keep new blog
  templates consistent with `blog_list.html` and `blog_detail.html`.

## Community

- Discussion topics belong to a course; posts belong to a topic.
- Review uniqueness is per user/course; updates go through `review_service`.
- Permissions matter: author-or-staff for edits/deletes. Test the negative case.

## Bookings and payments — the important part

This is the highest-risk area. Read this before changing anything that touches
`Booking`, `ConsultantSlot`, `Payment`, or `PaymentProof`.

### Objects

```text
Consultant
  └── ConsultantSlot   status: open | held | booked
        └── Booking    status: pending | pending_payment | pending_verification
                              | confirmed | cancelled | completed
              └── Payment  status: pending | awaiting_verification | success
                                  | failed | refunded
                    └── PaymentProof (private file)
```

A `Booking` can also be a free-form request without a slot; those are legacy
and are not reminded automatically.

### Slot booking and holds

1. Staff create a `ConsultantSlot` in the admin.
2. A visitor picks an open future slot on `/booking/`.
3. `BookingService.create_slot_booking()`:
   - `select_for_update()` the slot,
   - re-checks it is open and future,
   - marks it `held`,
   - creates a `pending_payment` booking with total and deposit amounts.
4. The initial hold uses `BOOKING_BANK_TRANSFER_HOLD_HOURS` (default 24h)
   because the payment method is not chosen yet.
5. Choosing card shortens the hold to `BOOKING_PAYSTACK_HOLD_MINUTES` (30m).
6. Choosing bank transfer keeps/restores the transfer window.
7. `release_expired_slot_holds` frees expired holds and cancels the pending
   bookings. Schedule it hourly in production.

A partial unique constraint prevents two active bookings for the same slot.
Do not bypass the service to "just update" a slot.

### Amounts

`PaymentService.booking_amount_due()` returns, in order:

- outstanding balance if something is already credited,
- deposit amount for a deposit booking,
- otherwise the full total.

`booking_payment_kind()` returns `deposit`, `full`, or `balance` for display.
Never compute the amount in a template or view from raw fields.

### Card / Paystack

1. Customer opens the signed payment link and chooses card.
2. `initiate_booking_payment()` locks the booking, validates the hold, creates a
   `pending` Paystack `Payment`, returns checkout config.
3. Paystack inline checkout collects payment.
4. Callback hits `/payments/verify/`; Paystack also posts to
   `/payments/webhook/paystack/`.
5. Fulfilment:
   - verifies the signature and the amount in **kobo**,
   - marks the payment `success`,
   - credits `Booking.amount_paid`,
   - sets `payment_status` to `deposit_paid` or `paid`,
   - confirms the booking and marks the slot `booked`,
   - queues the confirmation email with an `.ics` attachment.

Fulfilment is **idempotent**: an already-successful payment is not credited
twice. If you add a new fulfilment path, preserve that guarantee and use a
transaction.

### Bank transfer

1. Customer chooses bank transfer.
2. `initiate_booking_bank_transfer()` reuses an open transfer if the amount still
   matches, otherwise creates a new `pending` transfer.
3. Customer uploads proof. `PaymentProof` is stored in `PRIVATE_MEDIA_ROOT`
   (`var/payment_proofs/`), not public media.
4. `mark_bank_transfer_submitted()` → payment `awaiting_verification`, booking
   `pending_verification`.
5. Staff verify from the booking detail page, the Payment Verification page, or
   an admin action:
   - **Verify** → payment `success`, booking credited/confirmed.
   - **Reject** → payment `failed`, booking back to `pending_payment` so the
     customer can retry.
6. Staff can record cash/offline payments against the balance.

Proof files are streamed by a staff-only view. Never add a public URL, never
move the directory under `media/`, and never log the file contents.

### Reschedule and cancel

- Customers use a signed management link valid for 90 days.
- Changes are allowed until `BOOKING_CANCELLATION_HOURS` before the session
  (default 24h).
- Reschedule:
  - releases the old slot,
  - claims the new slot atomically,
  - keeps paid bookings confirmed and marks the new slot `booked`,
  - keeps unpaid bookings held for the transfer window,
  - resets `reminder_sent_at`.
- Cancel:
  - releases the slot,
  - marks the booking `cancelled`,
  - closes open `pending` / `awaiting_verification` payments as `failed`,
  - sends a cancellation email with a `METHOD:CANCEL` `.ics`.
- Cancellation reasons are trimmed and capped at 500 characters.
- Staff cancellation skips the customer window but still releases the slot and
  closes open payments.

### Reminders

`send_booking_reminders` selects confirmed slot bookings with:

- `reminder_sent_at` empty,
- start in the future,
- start within `BOOKING_REMINDER_HOURS` (default 24h).

Each reminder is claimed with `UPDATE ... WHERE reminder_sent_at IS NULL`, so
overlapping runs do not duplicate. Run it hourly in production.

### Status reference

| Booking status | Meaning |
|---|---|
| `pending` | Legacy/free-form request awaiting staff contact |
| `pending_payment` | Slot held; payment not received |
| `pending_verification` | Proof uploaded; awaiting staff review |
| `confirmed` | Paid or staff-confirmed |
| `cancelled` | Cancelled; slot released |
| `completed` | Session delivered |

| Payment status | Meaning |
|---|---|
| `pending` | Created; not paid/submitted |
| `awaiting_verification` | Proof uploaded |
| `success` | Received and credited |
| `failed` | Rejected, abandoned, or closed after cancellation |
| `refunded` | Refund recorded |

| Slot status | Meaning |
|---|---|
| `open` | Bookable |
| `held` | Temporarily reserved during payment |
| `booked` | Confirmed |

### Readiness checks

`python manage.py booking_readiness --strict` verifies environment, payment
keys, email configuration, storage, and pending migrations. It is a deploy gate;
if it fails, do not reload production.

## Notifications and email

- In-app notifications are created by `notification_service` and surfaced by the
  bell/unread count.
- Outbound email goes through Celery tasks in `tasks.py`.
- Templates are under `templates/yoga_app/emails/`.
- If email "did not send", check: console backend in dev, missing
  `EMAIL_HOST_USER` in production, or a broker/worker failure.
- Never put customer email addresses or payment references in logs.

## REST API

- Base path `/api/v1/`; JWT auth via SimpleJWT.
- Browsable docs at `/api/v1/docs/` (Swagger) and `/api/v1/redoc/`.
- ViewSets live in `yoga_app/api/viewsets.py`; serializers alongside.
- Permissions and filtering are part of the contract. Add tests for both allowed
  and denied access.
- Prefer reusing services; do not duplicate booking/payment logic in a viewset.

## Staff surfaces

Staff can:

- create/manage consultants and slots,
- see bookings, verify/reject proofs, download proofs,
- record offline payments,
- cancel bookings,
- run readiness/audit commands.

Staff actions use the same services as customer actions. If you add a staff
button, wire it to the existing service method and add a permission test.

Next: [`05-first-tasks.md`](05-first-tasks.md)
