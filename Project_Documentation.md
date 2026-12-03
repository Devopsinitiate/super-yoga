# Yoga Kailaasa — Complete Project Documentation

> **Last updated:** December 3, 2026
>
> **Current release:** Phase 1 consultant bookings and payments
>
> **Codebase state:** 32 models, 44 migrations, 454 tests, 83.95% coverage

This document is the technical reference for the current codebase. For a docs
index, see [`docs/README.md`](docs/README.md). For the production deployment
checklist, see
[`docs/booking_phase1_deployment.md`](docs/booking_phase1_deployment.md).

---

## 1. Project Overview

Yoga Kailaasa is a full-stack Django platform for online yoga education,
wellness practice, consultant bookings, and community engagement.

### Core features

- **Course platform** — structured video lessons, progress tracking, and PDF
  certificates on completion.
- **Wellness library** — yoga poses, breathing techniques (pranayama), mudras,
  guided meditations, chakra guide, and Kriya sessions.
- **Daily practice journal** — authenticated users log sessions with mood
  tracking and history.
- **Blog** — categories, tags, likes, comments, and a frontend draft editor.
- **Community** — course discussion forums, lesson comments, and reviews.
- **Course payments** — Paystack inline checkout with webhook verification and
  duplicate-enrollment prevention.
- **Consultant bookings** — staff-created slots, deposit or full payment,
  Paystack or bank transfer, private proof upload, staff verification,
  reminders, calendar invites, and customer reschedule/cancel.
- **Notifications** — in-app notification bell with unread count.
- **Global search** — live autocomplete across poses, breathing techniques, and
  courses.
- **REST API** — versioned at `/api/v1/` with JWT auth and OpenAPI docs.
- **Async tasks** — Celery + Redis for email, certificates, and image
  optimisation, with synchronous fallbacks.
- **Staff portal** — booking dashboard, payment verification, and proof
  downloads.

### Tech stack

| Layer | Technology |
|---|---|
| Backend | Django 5.2.3, Python 3.13 |
| Database | PostgreSQL 16 |
| Cache / broker | Redis 7 |
| Task queue | Celery 5.5.3 |
| Frontend | Tailwind CSS, Noto Serif + Manrope, Font Awesome |
| Rich text | CKEditor 5 |
| Payments | Paystack (inline JS + signed webhook) |
| Static files | WhiteNoise |
| API | Django REST Framework 3.15.2 + drf-spectacular |
| PDF | ReportLab |
| Testing | pytest, pytest-django, hypothesis, factory-boy |

---

## 2. Repository Structure

```text
yoga_kailasa_project/
├── yoga_kailasa/                  # Django project package
│   ├── settings/
│   │   ├── __init__.py            # Selects dev/production from DJANGO_ENV
│   │   ├── base.py                # Shared settings
│   │   ├── development.py         # DEBUG=True, console email, LocMemCache
│   │   └── production.py          # DEBUG=False, Redis cache, SMTP, security
│   ├── urls.py                    # Root URL config + /health/
│   ├── wsgi.py
│   └── celery.py
├── yoga_app/                      # Main application
│   ├── models.py                  # 32 models
│   ├── admin.py                   # Admin registrations and actions
│   ├── forms.py                   # Public and staff forms
│   ├── tasks.py                   # Celery tasks
│   ├── middleware.py              # CSP + UserProfile middleware
│   ├── context_processors.py
│   ├── validators.py
│   ├── storage.py                 # PrivateMediaStorage
│   ├── views/
│   │   ├── __init__.py            # Re-export shim
│   │   ├── auth_views.py
│   │   ├── blog_views.py
│   │   ├── booking_views.py       # Slots, booking form, manage, .ics
│   │   ├── content_views.py
│   │   ├── course_views.py
│   │   ├── discussion_views.py
│   │   ├── feedback_views.py
│   │   ├── payment_views.py       # Course + booking payments
│   │   ├── search_views.py
│   │   ├── teacher_views.py       # Staff bookings, payments, proofs
│   │   ├── user_views.py
│   │   └── wellness_views.py
│   ├── services/
│   │   ├── blog_service.py
│   │   ├── booking_service.py     # Slots, holds, tokens, lifecycle
│   │   ├── discussion_service.py
│   │   ├── enrollment_service.py
│   │   ├── notification_service.py
│   │   ├── payment_service.py     # Paystack, transfers, offline payments
│   │   ├── progress_service.py
│   │   ├── readiness.py           # Deployment readiness checks
│   │   ├── report_service.py
│   │   ├── review_service.py
│   │   └── search_service.py
│   ├── api/
│   │   ├── urls.py
│   │   ├── viewsets.py
│   │   └── serializers.py
│   ├── management/commands/
│   │   ├── audit_consultants.py
│   │   ├── booking_readiness.py
│   │   ├── release_expired_slot_holds.py
│   │   └── send_booking_reminders.py
│   ├── templatetags/
│   ├── utils/
│   │   ├── calendar.py            # RFC 5545 .ics generation
│   │   ├── certificate.py
│   │   ├── email.py
│   │   ├── http.py                # private_response decorator
│   │   ├── image_optimize.py
│   │   └── pagination.py
│   ├── templates/yoga_app/
│   │   ├── emails/
│   │   ├── registration/
│   │   ├── teacher/
│   │   └── ...                    # Public pages and booking templates
│   ├── static/
│   ├── tests/
│   └── migrations/                # 44 migrations (latest 0044)
├── docs/
│   └── booking_phase1_deployment.md
├── conftest.py
├── pytest.ini
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
├── gunicorn.conf.py
├── README.md
├── CONTRIBUTING.md
├── Project_Documentation.md
├── Project_Improvements.md
└── .github/workflows/django-ci.yml
```

---

## 3. Architecture Overview

### Request flow

```text
Browser / API client
        │
        ▼
Django URL routing (yoga_app/urls.py, yoga_app/api/urls.py)
        │
        ▼
View (yoga_app/views/*)
        │
        ▼
Service layer (yoga_app/services/*)
        │
        ▼
Models / database (yoga_app/models.py)
        │
        ├── Celery task (email, PDF, image optimisation)
        └── External service (Paystack API, SMTP)
```

Views handle HTTP concerns, permissions, forms, and messages. Business rules
live in services so they can be reused by views, admin actions, management
commands, and tests.

### Key architectural decisions

- **Settings package** — `DJANGO_SETTINGS_MODULE` stays
  `yoga_kailasa.settings`; `settings/__init__.py` selects development or
  production from `DJANGO_ENV`.
- **Service layer** — booking holds, payment fulfilment, token handling, and
  readiness checks are testable outside views.
- **Atomic slot claiming** — `select_for_update()` plus a partial unique
  constraint prevents two customers booking the same slot.
- **Signed links** — payment tokens expire after 30 days; customer management
  tokens expire after 90 days. Both use Django signing with separate salts.
- **Private proof storage** — bank-transfer proofs live under
  `PRIVATE_MEDIA_ROOT`, outside public `MEDIA_ROOT`, and are streamed only to
  staff.
- **Async with fallback** — confirmation and enrollment emails try Celery first,
  then fall back to synchronous sending.
- **Idempotent webhooks** — Paystack fulfilment validates the signature and
  amount in kobo and only fulfils a payment once.

---

## 4. Data Models

### 4.1 User & profile

**`UserProfile`** — extends Django's built-in `User` via OneToOne.

| Field | Type | Notes |
|---|---|---|
| user | OneToOneField(User) | |
| enrolled_courses | M2M(Course) | Courses the user has paid for or enrolled in |
| last_viewed_lesson | FK(Lesson, null) | Resumes course from last position |
| profile_picture | ImageField | Auto-optimised on upload |
| bio | TextField | |
| date_of_birth | DateField | |
| phone_number | CharField | |
| address, city, country | CharField | |
| facebook/twitter/linkedin/instagram_profile | URLField | |
| receive_email_notifications | BooleanField | |
| receive_app_notifications | BooleanField | |

A `post_save` signal on `User` auto-creates a `UserProfile` on registration.

### 4.2 Yoga content

**`YogaPose`**

| Field | Type |
|---|---|
| name | CharField (indexed) |
| sanskrit_name | CharField |
| difficulty | Beginner / Intermediate / Advanced |
| description | CKEditor5Field |
| instructions | CKEditor5Field |
| image_url | URLField (legacy) |
| image | ImageField (`poses/`) — takes priority over `image_url` |
| video_url | URLField |
| search_vector | SearchVectorField — updated by PostgreSQL trigger |

**`BreathingTechnique`**

| Field | Type |
|---|---|
| name | CharField (unique, indexed) |
| sanskrit_name | CharField |
| description | CKEditor5Field |
| instructions | CKEditor5Field |
| duration | CharField |
| image_url | URLField (legacy) |
| image | ImageField (`breathing/`) |
| video_url | URLField |
| search_vector | SearchVectorField — updated by PostgreSQL trigger |

### 4.3 Courses

**`Course`**

| Field | Type | Notes |
|---|---|---|
| title | CharField | |
| description | CKEditor5Field | |
| instructor_name | CharField | |
| overview_content | CKEditor5Field | |
| price | DecimalField | `is_free` auto-set when price == 0 |
| duration | CharField | e.g. "4 weeks" |
| is_free | BooleanField | Auto-computed |
| includes | CKEditor5Field | |
| image_url | URLField (legacy) | |
| image | ImageField (`courses/`) | Takes priority over `image_url` |
| is_popular | BooleanField | |
| start_date | DateField | |
| search_vector | SearchVectorField | Updated by PostgreSQL trigger |

- **`Module`** — belongs to `Course`, ordered.
- **`Lesson`** — belongs to `Module`, ordered; has `is_preview`, `video_url`,
  and `resources_content`.
- **`UserLessonCompletion`** — tracks per-user lesson completion.
- **`UserCourseCompletion`** — tracks per-user course completion.

### 4.4 Wellness library

**`Mudra`** — sacred hand gestures.

| Field | Type |
|---|---|
| name, sanskrit_name | CharField |
| difficulty | Beginner / Intermediate / Advanced |
| associated_chakra | root / sacral / solar_plexus / heart / throat / third_eye / crown / all |
| description, instructions, benefits | TextField |
| duration | CharField |
| image_url | URLField (legacy) |
| image | ImageField (`mudras/`) |
| video_url | URLField |
| is_featured | BooleanField |

**`Meditation`** — guided meditation sessions.

| Field | Type |
|---|---|
| title | CharField |
| category | morning / sleep / focus / healing / stress / gratitude / chakra / breathwork |
| difficulty | Beginner / Intermediate / Advanced |
| description, instructions, benefits | TextField |
| guided_by | CharField |
| duration_minutes | PositiveIntegerField |
| audio_url, video_url | URLField |
| image_url | URLField (legacy) |
| image | ImageField (`meditations/`) |
| is_featured | BooleanField |

**`Chakra`** — the seven energy centres.

| Field | Type |
|---|---|
| key | unique choice (root → crown) |
| name, sanskrit_name | CharField |
| number | 1–7 |
| color, color_hex | CharField |
| element, location, seed_mantra | CharField |
| description, signs_of_balance, signs_of_imbalance | TextField |
| image_url | URLField (legacy) |
| image | ImageField (`chakras/`) |
| associated_poses | M2M(YogaPose) |
| associated_mudras | M2M(Mudra) |
| associated_breathing | M2M(BreathingTechnique) |

**`KriyaSession`** — structured practice sequences.

| Field | Type |
|---|---|
| name, sanskrit_name | CharField |
| category | energising / cleansing / grounding / heart_opening / kundalini / morning / evening / healing / chakra |
| difficulty | Beginner / Intermediate / Advanced |
| description | CKEditor5Field |
| benefits | CKEditor5Field |
| duration_minutes | PositiveIntegerField |
| image_url | URLField (legacy) |
| image | ImageField (`kriyas/`) |
| is_featured | BooleanField |

**`KriyaStep`** — a single ordered step within a `KriyaSession`.

| Field | Type |
|---|---|
| kriya | FK(KriyaSession) |
| order | PositiveSmallIntegerField (unique per kriya) |
| step_type | pose / breathing / mudra / meditation |
| pose, breathing, mudra, meditation | nullable FKs |
| duration_seconds | PositiveIntegerField |
| repetitions | PositiveSmallIntegerField |
| instruction_note | CKEditor5Field |

**`DailyPractice`** — one journal entry per user per day.

| Field | Type |
|---|---|
| user | FK(User) |
| date | DateField (unique with user) |
| mood_before, mood_after | 1–5 scale |
| poses, breathing_techniques, mudras, meditations, kriyas | M2M |
| duration_minutes | PositiveIntegerField |
| notes | TextField |

### 4.5 Community & discussion

- **`DiscussionTopic`** — thread within a course; supports likes and an optional
  lesson link.
- **`DiscussionPost`** — reply within a topic; supports nested replies and likes.
- **`LessonComment`** — comment on a specific lesson.
- **`CourseReview`** — 1–5 star rating and comment per user per course.

### 4.6 Blog

- **`BlogPostCategory`** — name + slug.
- **`Tag`** — name + slug.
- **`BlogPost`** — title, slug, author, category, tags, excerpt, content
  (CKEditor5), featured image, publication state, and likes.
- **`BlogComment`** — comment on a blog post.

Authenticated users can submit drafts from the frontend. Drafts remain
unpublished until staff review. Staff can publish directly from the edit form.
The Django admin remains available for full control.

### 4.7 Consultants, slots, and bookings

**`Consultant`**

| Field | Notes |
|---|---|
| name, specialty | Indexed CharFields |
| bio | CKEditor5Field |
| profile_picture_url | Legacy URLField |
| profile_picture | ImageField (`consultants/`), optimised on save |
| is_available | Controls whether the consultant appears as available |
| contact_email, phone_number | Internal contact details |
| created_at, updated_at | Timestamps |

`display_picture` returns the uploaded image URL, falling back to the legacy URL.

**`ConsultantSlot`** — a single staff-created bookable session.

| Field | Notes |
|---|---|
| consultant | FK(Consultant), indexed |
| start | DateTimeField, indexed |
| duration_minutes | PositiveIntegerField, must be > 0 |
| price | DecimalField, must be >= 0 |
| status | `open`, `held`, `booked` |
| held_until | Expiry for an unconfirmed hold |
| is_active | Inactive slots are hidden from visitors |
| notes | Internal staff notes |
| created_at, updated_at | Timestamps |

Constraints: unique `(consultant, start)`, non-negative price, positive
duration. `end` and `is_open` are convenience properties.

**`Booking`** — a private session booking, optionally linked to a user.

| Field | Notes |
|---|---|
| user | FK(User, null) — authenticated visitor, when available |
| consultant | FK(Consultant, null) |
| slot | FK(ConsultantSlot, null) — set for slot bookings |
| full_name, email, phone_number | Customer contact details |
| preferred_date, preferred_time | Legacy free-form booking fields |
| status | `pending`, `pending_payment`, `pending_verification`, `confirmed`, `cancelled`, `completed` |
| payment_option | `deposit` or `full` |
| payment_status | `unpaid`, `deposit_paid`, `paid`, `refunded` |
| total_amount, deposit_amount, amount_paid | Decimal amounts |
| reminder_sent_at | Idempotency marker for reminders |
| teacher_notes | Internal staff notes |
| booked_at, updated_at | Timestamps |
| message | Customer notes or requests |

A partial unique constraint allows only one active booking per slot. The
`balance_due` and `is_fully_paid` properties drive payment links and staff
screens. `clean()` rejects mismatched consultants and overpayments.

### 4.8 Payments and proofs

**`Payment`** — a course, booking, or membership transaction.

| Field | Notes |
|---|---|
| user | FK(User, null) |
| course | FK(Course, null) |
| booking | FK(Booking, null, related_name=`payments`) |
| amount | DecimalField |
| reference | Unique internal UUID or staff reference |
| purpose | `course`, `booking`, `membership` |
| method | `paystack`, `bank_transfer`, `manual` |
| status | `pending`, `awaiting_verification`, `success`, `failed`, `refunded` |
| paid_at, verified_at | Payment and verification timestamps |
| verified_by | Staff user who verified a transfer |
| admin_note | Internal verification/rejection notes |
| refunded_at | Refund timestamp |
| created_at, updated_at | Timestamps |

Indexes cover user/status/date, reference, status, and booking/date.

**`PaymentProof`** — proof of a bank transfer.

| Field | Notes |
|---|---|
| payment | FK(Payment, related_name=`proofs`) |
| file | Private storage, dated UUID filename |
| note | Optional payer note |
| uploaded_at | Timestamp |

Allowed file types: JPG, JPEG, PNG, PDF. Maximum size: 5 MB. Files are stored
under `PRIVATE_MEDIA_ROOT` (`var/payment_proofs` by default), never in public
media.

### 4.9 Notifications, feedback, and homepage content

- **`Notification`** — types: reply, like, course update, admin message, blog
  comment, blog post like, new blog post.
- **`Testimonial`** — public testimonials; requires `is_approved=True`.
- **`ContactMessage`** — contact form submissions with an `is_read` flag.
- **`NewsletterSubscription`** — email plus `is_active`.
- **`HighlightSession`** — homepage video highlights with title, session type,
  description, video URL, thumbnail, instructor label, duration label, order,
  and active state.

---

## 5. Booking & Payment Lifecycle

### 5.1 Slot booking and holds

1. Staff create one `ConsultantSlot` per session in the admin.
2. A visitor selects an open, future, active slot on `/booking/`.
3. `BookingService.create_slot_booking()` atomically:
   - locks the slot row,
   - verifies it is still open and in the future,
   - marks it `held`,
   - creates a `pending_payment` booking with total and deposit amounts.
4. The initial hold uses `BOOKING_BANK_TRANSFER_HOLD_HOURS` (default 24 hours)
   because the visitor has not chosen a payment method yet.
5. Choosing card checkout shortens the hold to
   `BOOKING_PAYSTACK_HOLD_MINUTES` (default 30 minutes).
6. Choosing bank transfer keeps or restores the bank-transfer window.
7. `release_expired_slot_holds` releases expired holds and cancels their
   pending bookings.

### 5.2 Payment amounts

`PaymentService.booking_amount_due()` returns:

- the outstanding balance when a payment has already been credited,
- the deposit amount when the booking uses the deposit option,
- otherwise the full total.

`booking_payment_kind()` returns `deposit`, `full`, or `balance` for display.

### 5.3 Card / Paystack flow

1. The customer opens the signed payment link and chooses **Pay with card**.
2. `initiate_booking_payment()` locks the booking, validates the hold, creates a
   `pending` Paystack `Payment`, and returns checkout configuration.
3. Paystack inline checkout collects the payment.
4. The callback hits `/payments/verify/`, or Paystack sends a webhook to
   `/payments/webhook/paystack/`.
5. Fulfilment:
   - verifies the signature and amount in kobo,
   - marks the payment `success`,
   - credits `Booking.amount_paid`,
   - updates `payment_status` to `deposit_paid` or `paid`,
   - moves the booking to `confirmed`,
   - marks the slot `booked`,
   - sends the confirmation email with an `.ics` attachment.

Fulfilment is idempotent: a payment that is already `success` is not credited
twice.

### 5.4 Bank-transfer flow

1. The customer chooses **Bank transfer** on the payment page.
2. `initiate_booking_bank_transfer()` reuses an open transfer when the amount
   still matches, or creates a new `pending` transfer.
3. The customer uploads a proof file. `PaymentProof` is stored privately.
4. `mark_bank_transfer_submitted()` moves the payment to
   `awaiting_verification` and the booking to `pending_verification`.
5. Staff verify from the booking detail page, the Payment Verification page, or
   the admin action:
   - **Verify** → payment `success`, booking credited and confirmed.
   - **Reject** → payment `failed`, booking returns to `pending_payment` so the
     customer can try again.
6. Staff can also record a cash/offline payment against the outstanding balance.

### 5.5 Reschedule and cancel

- Customers use a signed management link valid for 90 days.
- Changes are allowed until `BOOKING_CANCELLATION_HOURS` before the session
  (default 24 hours).
- Rescheduling:
  - releases the old slot,
  - claims the new slot atomically,
  - keeps paid bookings confirmed and marks the new slot `booked`,
  - keeps unpaid bookings held for the bank-transfer window,
  - resets `reminder_sent_at`.
- Cancelling:
  - releases the slot,
  - marks the booking `cancelled`,
  - closes open `pending`/`awaiting_verification` payments as `failed`,
  - sends a cancellation email with a `METHOD:CANCEL` calendar attachment.
- Cancellation reasons are trimmed and capped at 500 characters.
- Staff cancellation skips the customer window but still releases the slot and
  closes open payments.

### 5.6 Reminders

`send_booking_reminders` selects confirmed slot bookings with:

- `reminder_sent_at` empty,
- a session start in the future,
- a start inside `BOOKING_REMINDER_HOURS` (default 24 hours).

Each reminder is claimed atomically with an `UPDATE ... WHERE
reminder_sent_at IS NULL`, so overlapping scheduled runs do not send duplicates.
Free-form booking requests are not reminded.

### 5.7 Status reference

| Booking status | Meaning |
|---|---|
| `pending` | Legacy/free-form request awaiting staff contact |
| `pending_payment` | Slot held; payment not yet received |
| `pending_verification` | Bank-transfer proof uploaded and awaiting staff review |
| `confirmed` | Payment received or staff confirmed the session |
| `cancelled` | Session cancelled; slot released |
| `completed` | Session delivered |

| Payment status | Meaning |
|---|---|
| `pending` | Created, not yet paid or submitted |
| `awaiting_verification` | Bank-transfer proof uploaded |
| `success` | Payment received and credited |
| `failed` | Rejected, abandoned, or closed after cancellation |
| `refunded` | Refund recorded |

---

## 6. URL Reference

### 6.1 Public and customer routes

| URL | View | Name |
|---|---|---|
| `/` | home_view | home |
| `/poses/` | pose_list_view | poses |
| `/poses/<id>/` | pose_detail_view | pose_detail |
| `/breathing/` | breathing_list_view | breathing |
| `/breathing/<id>/` | breathing_technique_detail_view | breathing_technique_detail |
| `/mudras/` | mudra_list_view | mudras |
| `/mudras/<id>/` | mudra_detail_view | mudra_detail |
| `/meditations/` | meditation_list_view | meditations |
| `/meditations/<id>/` | meditation_detail_view | meditation_detail |
| `/chakras/` | chakra_guide_view | chakra_guide |
| `/kriyas/` | kriya_list_view | kriyas |
| `/kriyas/<id>/` | kriya_detail_view | kriya_detail |
| `/practice/` | daily_practice_view | daily_practice |
| `/practice/log/` | log_practice_view | log_practice |
| `/courses/` | course_list_view | courses |
| `/courses/<id>/` | course_detail_view | course_detail |
| `/courses/<id>/content/` | course_content_view | course_content_base |
| `/courses/<id>/content/<lesson_id>/` | course_content_view | course_content |
| `/courses/<id>/review/submit/` | submit_course_review_view | submit_course_review |
| `/courses/complete/<id>/` | mark_course_complete_view | mark_course_complete |
| `/courses/<id>/lessons/<lesson_id>/complete/` | mark_lesson_complete_view | mark_lesson_complete |
| `/courses/<id>/discussion/` | course_discussion_list_view | course_discussion_list |
| `/courses/<id>/discussion/<topic_id>/` | discussion_topic_detail_view | course_discussion_detail |
| `/enroll/free/<id>/` | enroll_free_course_view | enroll_free_course |
| `/courses/initiate-payment/<id>/` | initiate_payment_view | initiate_payment |
| `/payments/verify/` | verify_payment_view | verify_payment |
| `/payments/webhook/paystack/` | paystack_webhook_view | paystack_webhook |
| `/payments/webhook/paystack` | paystack_webhook_view | no-slash webhook variant |
| `/blog/` | blog_list_view | blog_list |
| `/blog/new/` | create_blog_post_view | create_blog_post |
| `/blog/my-posts/` | my_blog_posts_view | my_blog_posts |
| `/blog/<slug>/` | blog_detail_view | blog_detail |
| `/blog/<slug>/edit/` | edit_blog_post_view | edit_blog_post |
| `/blog/<slug>/delete/` | delete_blog_post_view | delete_blog_post |
| `/blog/<slug>/comment/` | add_blog_comment_view | add_blog_comment |
| `/blog/<slug>/like/` | toggle_blog_post_like | toggle_blog_post_like |
| `/consultants/` | consultant_list_view | consultant_list |
| `/consultants/<id>/` | consultant_detail_view | consultant_detail |
| `/booking/` | booking_view | booking |
| `/bookings/pay/<token>/` | booking_payment_view | booking_payment |
| `/bookings/pay/<token>/bank-transfer/` | booking_bank_transfer_view | booking_bank_transfer |
| `/bookings/manage/<token>/` | booking_manage_view | booking_manage |
| `/bookings/manage/<token>/calendar.ics` | booking_ics_view | booking_ics |
| `/dashboard/` | user_dashboard_view | dashboard |
| `/profile/edit/` | profile_update_view | profile_edit |
| `/notifications/` | all_notifications_view | all_notifications |
| `/notifications/api/` | get_notifications_api | get_notifications_api |
| `/search/` | global_search_view | global_search |
| `/register/` | register_view | register |
| `/login/` | CustomLoginView | login |
| `/logout/` | CustomLogoutView | logout |
| `/password_reset/` | PasswordResetView | password_reset |
| `/contact/` | contact_view | contact |
| `/about/` | about_view | about |
| `/privacy-policy/` | privacy_policy_view | privacy_policy |
| `/terms-of-service/` | terms_of_service_view | terms_of_service |
| `/certificate/<course_id>/` | download_certificate_view | download_certificate |
| `/request-report/` | request_report_view | request_report |
| `/health/` | health_check | health_check |
| `/admin/` | Django admin | — |

### 6.2 Staff routes

| URL | View | Name |
|---|---|---|
| `/teacher/bookings/` | teacher_dashboard_view | teacher_dashboard |
| `/teacher/bookings/<id>/` | booking_detail_view | teacher_booking_detail |
| `/teacher/bookings/<id>/status/` | update_booking_status_view | teacher_update_booking_status |
| `/teacher/bookings/<id>/record-payment/` | teacher_record_payment_view | teacher_record_payment |
| `/teacher/payments/` | teacher_payments_view | teacher_payments |
| `/teacher/payments/<id>/verify/` | teacher_verify_payment_view | teacher_verify_payment |
| `/teacher/payment-proofs/<id>/` | payment_proof_download_view | payment_proof_download |

### 6.3 REST API routes (`/api/v1/`)

| Endpoint | ViewSet | Notes |
|---|---|---|
| `courses/` | CourseViewSet | Read-only; filter by price/instructor/duration |
| `courses/<id>/enroll/` | CourseViewSet.enroll | POST, auth required |
| `courses/<id>/progress/` | CourseViewSet.progress | GET, auth required |
| `poses/` | YogaPoseViewSet | Filter by difficulty |
| `breathing/` | BreathingTechniqueViewSet | |
| `blog/` | BlogPostViewSet | Filter by category/tag; like/comment actions |
| `consultants/` | ConsultantViewSet | Contact details hidden for anonymous users |
| `notifications/` | NotificationViewSet | Auth required; mark_all_read action |
| `users/` | UserViewSet | Admin only |
| `profile/` | UserProfileViewSet | Auth required; dashboard/progress actions |
| `testimonials/` | TestimonialViewSet | Approved only |
| `bookings/` | BookingViewSet | Create requires auth |
| `contact/` | ContactMessageViewSet | Create public; list admin only |
| `search/global/` | SearchViewSet | Query params: `q`, `category` |
| `search/suggestions/` | SearchViewSet | |
| `auth/token/` | TokenObtainPairView | JWT login |
| `auth/token/refresh/` | TokenRefreshView | |
| `auth/token/verify/` | TokenVerifyView | |
| `schema/` | SpectacularAPIView | OpenAPI JSON |
| `docs/` | SpectacularSwaggerView | Swagger UI |
| `redoc/` | SpectacularRedocView | ReDoc UI |

---

## 7. Views Architecture

| File | Responsibility |
|---|---|
| `auth_views.py` | Registration, login, logout, email verification, password reset, account deletion |
| `blog_views.py` | Blog list, detail, comments, likes, frontend editor |
| `booking_views.py` | Consultant list/detail, slot booking, customer manage page, `.ics` download |
| `content_views.py` | Pose list/detail, breathing list/detail |
| `course_views.py` | Course list/detail, content, enrollment, completion, reviews |
| `discussion_views.py` | Course discussion topics and posts (CRUD + likes) |
| `feedback_views.py` | Feedback form, newsletter, contact form |
| `payment_views.py` | Course checkout, booking checkout, bank transfer, verification, webhook |
| `search_views.py` | Global search, suggestions, about, privacy, terms |
| `teacher_views.py` | Staff booking dashboard, detail, status updates, payments, proof downloads |
| `user_views.py` | User dashboard, notifications, report requests, certificate download |
| `wellness_views.py` | Mudras, meditations, chakra guide, practice journal, kriya sessions |

---

## 8. Services Layer

| Service | Key responsibilities |
|---|---|
| `BookingService` | Open slots, atomic slot claiming, deposit calculation, signed tokens, hold expiry, cancellation, rescheduling, reminder candidates |
| `PaymentService` | Course payments, booking deposits/balances, Paystack initiation, bank transfers, proof submission, staff verification/rejection, offline payments, webhook fulfilment, signature checks |
| `EnrollmentService` | Enroll free courses, check enrollment, mark lessons/courses complete, update last viewed lesson |
| `ProgressService` | Lesson/course completion percentages, dashboard data |
| `NotificationService` | Create and deliver in-app notifications |
| `SearchService` | Global search and autocomplete across poses, breathing, and courses |
| `BlogService` | Blog retrieval and filtering |
| `DiscussionService` | Discussion topic and post management |
| `ReviewService` | Submit/update course reviews, average ratings |
| `ReportService` | Generate user activity reports |
| `readiness` | Read-only deployment checks for environment, payments, email, storage, and migrations |

---

## 9. Celery Tasks & Scheduled Commands

### Celery tasks

All tasks use `bind=True` with retry logic. Redis is the broker and result
backend.

| Task | Trigger | Retries |
|---|---|---|
| `send_enrollment_confirmation_email` | After free or paid enrollment | 3 × 60s |
| `send_course_completion_email` | After course completion; attaches PDF | 3 × 60s |
| `send_booking_confirmation_email` | After payment fulfilment or staff confirmation; attaches `.ics` | 3 × 30s |
| `send_booking_reminder_email` | Hourly reminder command | 3 × 300s |
| `send_booking_cancellation_email` | Customer or staff cancellation; attaches `METHOD:CANCEL` `.ics` | 3 × 60s |
| `send_booking_reschedule_email` | Customer reschedule; attaches updated `.ics` | 3 × 60s |
| `send_new_blog_post_notifications` | After blog post published | 2 × 120s |
| `send_newsletter_email` | Manual trigger | 3 × 60s |
| `generate_report_task` | User requests report | 2 × 120s |
| `optimize_profile_picture_task` | After profile picture upload | 2 × 10s |

If Redis/Celery is unavailable, enrollment and booking confirmation emails fall
back to synchronous sending where implemented.

### Management commands

| Command | Purpose |
|---|---|
| `python manage.py release_expired_slot_holds` | Release expired slot holds and cancel their pending bookings; supports `--dry-run` |
| `python manage.py send_booking_reminders` | Email confirmed bookings inside the reminder window; supports `--dry-run` and `--hours` |
| `python manage.py booking_readiness` | Check production readiness; supports `--strict` and `--skip-db` |
| `python manage.py audit_consultants` | Audit consultant bios and optionally write a backup |

On PythonAnywhere, schedule `release_expired_slot_holds` and
`send_booking_reminders` hourly.

---

## 10. Email System

`yoga_app/utils/email.py` provides:

```python
send_html_email(subject, template, context, recipient, attachments=None)
```

It renders an HTML template, strips tags for a plain-text fallback, supports
`(filename, bytes, mimetype)` attachments, and returns `True`/`False` while
logging failures.

### Templates (`yoga_app/templates/yoga_app/emails/`)

- `base_email.html` — branded base with gradient header and footer
- `enrollment_confirmation.html`
- `course_completion.html`
- `booking_confirmation.html`
- `booking_reminder.html`
- `booking_cancelled.html`
- `booking_rescheduled.html`
- `new_blog_post.html`

Password reset uses Django's built-in flow with a branded HTML template under
`registration/`.

### Delivery configuration

- Development defaults to the console backend.
- Production uses SMTP when `EMAIL_HOST_USER` is set, otherwise falls back to
  the console backend with a warning.
- Gmail SMTP is the current production choice: `smtp.gmail.com`, port 587, TLS,
  and a Google app password.

---

## 11. Calendar Invites (`.ics`)

`yoga_app/utils/calendar.py` generates RFC 5545 calendar content.

- `build_booking_ics(booking, manage_url=None, method='PUBLISH',
  status='CONFIRMED', sequence=0)` builds the event.
- Events include a stable UID (`booking-<id>@yogakailasa.com`), start/end times,
  consultant, summary, description, and the management URL.
- Cancellations use `METHOD:CANCEL` and `STATUS:CANCELLED`.
- Reschedules increment `SEQUENCE`.
- Lines are folded to 75 octets and special characters are escaped.
- `booking_ics_filename()` returns a stable download name.

Customers can download the invite from the management page. Confirmation,
reminder, reschedule, and cancellation emails attach the relevant `.ics` file.

---

## 12. PDF Certificate Generation

`yoga_app/utils/certificate.py` — `generate_certificate(user, course) -> bytes | None`

- A4 landscape (841 × 595 pt) PDF via ReportLab.
- Brand colour `#855300` with a double decorative border.
- Includes platform name, "Certificate of Completion", display name, course
  title, completion date, and unique ID `YK-{user.id}-{course.id}`.
- Returns `None` on failure and logs the error; the completion email is still
  sent without an attachment.

---

## 13. Middleware & Security

### `ContentSecurityPolicyMiddleware`

Applied to all non-admin responses. Allows:

- Scripts: self, Paystack JS, cdnjs, YouTube, ytimg
- Styles: self, Google Fonts, cdnjs, Paystack
- Fonts: self, Google Fonts, cdnjs
- Frames: self, YouTube (www, no-www, nocookie), Paystack checkout
- Images: self, data:, https:, blob:
- Connect: self, Paystack API, YouTube, Google APIs
- Media: self, https:

Configurable via `CSP_EXTRA_SCRIPT_SRC` and `CSP_EXTRA_FRAME_SRC`.

### `UserProfileMiddleware`

Attaches `request.user_profile` for authenticated users, avoiding repeated
queries in views and templates.

### Security controls

- `SECRET_KEY` raises `RuntimeError` at startup when missing.
- CSRF protection on all forms; trusted origins configurable via environment.
- Production security headers: HSTS (1 year), `X-Frame-Options: DENY`,
  `X-Content-Type-Options: nosniff`, and SSL redirect.
- Content Security Policy via middleware.
- Rate limiting with `django-ratelimit` on login, registration, comments,
  booking creation, payment pages, management pages, and `.ics` downloads.
- Paystack webhook HMAC-SHA512 signature verification.
- Paystack booking amounts are validated in kobo before fulfilment.
- Passwords: minimum 8 characters plus `PasswordComplexityValidator`.
- JWT: 1-hour access tokens, 7-day refresh tokens with rotation.
- Payment and management links use signed, expiring tokens with separate salts.
- Booking management, `.ics`, and payment-proof responses use
  `Cache-Control: private, no-store`, `Referrer-Policy: no-referrer`, and
  `X-Robots-Tag: noindex, nofollow`.
- Bank-transfer proofs are stored outside public media and streamed only to
  staff.
- Customer cancellation reasons are capped at 500 characters.

---

## 14. Template Tags & Design System

### `app_filters` (`{% load app_filters %}`)

| Filter | Usage |
|---|---|
| `split_lines` | Split text by newlines for step lists |
| `ljust` | Pad a string |
| `cut` | Remove a substring |
| `get_range` | Build a range for star loops |
| `multiply` | Multiply a value |
| `read_time` | Estimate reading time from stripped HTML |
| `embed_url` | Convert video URLs to embed URLs |

### `custom_filters` (`{% load custom_filters %}`)

| Filter | Usage |
|---|---|
| `add_class` | Add a CSS class to a form field |

### Design system

The "Radiant Sanctuary" design system uses warm amber and parchment tones.

| Token | Value |
|---|---|
| `--rs-surface` | `#fff8f3` |
| `--rs-primary` | `#855300` |
| `--rs-secondary` | `#a73a00` |
| `--rs-primary-container` | `#f59e0b` |
| `--rs-on-surface` | `#1f1b14` |
| `--rs-on-surface-variant` | `#534434` |
| `--rs-outline` | `#867461` |

**Typography:** Noto Serif for headlines (`.rs-headline`) and Manrope for body.

**Key rules:**

- No 1px dividers; use tonal background shifts.
- Gradient CTAs: `#855300` → `#f59e0b`.
- Glassmorphism navigation: 85% opacity with 20px backdrop blur.
- Ambient shadows: 32px+ blur at 6% opacity.

---

## 15. Configuration & Environment Variables

All sensitive configuration is loaded from `.env` via `python-dotenv`.

### Core

| Variable | Required | Notes |
|---|---|---|
| `SECRET_KEY` | Yes | Raises `RuntimeError` if missing |
| `DJANGO_ENV` | Production | `development` (default) or `production` |
| `DEBUG` | Yes | `'true'` or `'false'` |
| `ALLOWED_HOSTS` | Yes | Comma-separated hostnames |
| `EXTRA_CSRF_TRUSTED_ORIGINS` | No | Tunnels/proxies; include `https://` |
| `POSTGRES_DB/USER/PASSWORD/HOST/PORT` | Yes | Database connection |
| `REDIS_URL` | No | Falls back to LocMemCache in development |
| `SITE_URL` | Yes in production | Used in email and payment links |

### Payments

| Variable | Default | Notes |
|---|---|---|
| `PAYSTACK_SECRET_KEY` | — | Live secret key in production |
| `PAYSTACK_PUBLIC_KEY` | — | Live public key in production |
| `PAYSTACK_WEBHOOK_URL` | — | `https://<domain>/payments/webhook/paystack/` |
| `COMPANY_BANK_NAME` | — | Real bank name |
| `COMPANY_BANK_ACCOUNT_NAME` | — | Real account name |
| `COMPANY_BANK_ACCOUNT_NUMBER` | — | Real account number |
| `BOOKING_DEPOSIT_PERCENT` | `30` | Deposit percentage |
| `BOOKING_PAYSTACK_HOLD_MINUTES` | `30` | Card-checkout hold |
| `BOOKING_BANK_TRANSFER_HOLD_HOURS` | `24` | Bank-transfer hold |
| `BOOKING_CANCELLATION_HOURS` | `24` | Customer change/refund window |
| `BOOKING_REMINDER_HOURS` | `24` | Reminder look-ahead window |

### Email

| Variable | Default | Notes |
|---|---|---|
| `EMAIL_BACKEND` | console in dev | SMTP in production |
| `EMAIL_HOST` | `smtp.gmail.com` | |
| `EMAIL_PORT` | `587` | |
| `EMAIL_USE_TLS` | `true` | |
| `EMAIL_HOST_USER` | — | Gmail address |
| `EMAIL_HOST_PASSWORD` | — | Gmail app password |
| `DEFAULT_FROM_EMAIL` | `no-reply@yogakailasa.com` | |

### Security (production)

| Variable | Default |
|---|---|
| `SECURE_SSL_REDIRECT` | `true` |
| `SESSION_COOKIE_SECURE` | `true` |
| `CSRF_COOKIE_SECURE` | `true` |

### Company identity

| Variable | Notes |
|---|---|
| `COMPANY_LEGAL_NAME` | Registered legal name |
| `COMPANY_TRADE_NAME` | Public trading name |
| `COMPANY_BN_NUMBER` | Business registration number |
| `COMPANY_ADDRESS` | Registered office address |
| `COMPANY_EMAIL` | Monitored public mailbox |
| `COMPANY_PHONE` | Public phone number |
| `COMPANY_TIN` | Tax identification number |
| `COMPANY_VAT_NUMBER` | VAT registration number |

### Cache behaviour

- `DEBUG=true` → always `LocMemCache`.
- `DEBUG=false` + `REDIS_URL` set + Redis reachable → `RedisCache`.
- If Redis is unreachable, production stays on `LocMemCache`.

### Storage

- `MEDIA_ROOT` — public uploads (`media/`).
- `PRIVATE_MEDIA_ROOT` — bank-transfer proofs (`var/payment_proofs/`).
- `STATIC_ROOT` — collected static files (`staticfiles/`).

---

## 16. Admin Guide

### Consultant slots

`ConsultantSlotAdmin` supports creating one-off sessions with consultant, start
time, duration, price, status, hold expiry, active flag, and internal notes.
Filters cover status, active state, and consultant; dates use a hierarchy.

### Bookings

`BookingAdmin` shows customer, consultant, slot, preferred date, status, payment
status, amount paid, and booking time. Fieldsets group customer, session,
payment, staff, and timestamp data. Staff can edit internal notes and see when a
reminder was sent.

### Payments

`PaymentAdmin` shows user, purpose, course, booking, amount, method, status,
reference, paid time, and verifier. It includes two actions:

- **Verify selected bank transfers** — calls
  `PaymentService.verify_bank_transfer()`.
- **Reject selected bank transfers** — calls
  `PaymentService.reject_bank_transfer()`.

### Payment proofs

`PaymentProofAdmin` never exposes the raw file field. It shows the stored
filename and a staff-only download link, and disables manual additions.

### Other admin features

- Testimonials: approve/unapprove inline or via actions.
- Contact messages: mark read/unread inline or via actions.
- Blog posts: publish/unpublish via actions.
- Highlight sessions: reorder and activate inline.

---

## 17. Testing

### Framework and commands

```bash
# Full suite with coverage (same as CI)
python -m pytest -q

# Targeted tests without coverage
python -m pytest yoga_app/tests/test_booking_lifecycle.py -q --no-cov

# Static checks
python manage.py check
python manage.py makemigrations --check --dry-run
```

### Configuration

`pytest.ini` sets:

- `DJANGO_SETTINGS_MODULE = yoga_kailasa.settings`
- `-x` (stop on first failure)
- `-n auto` (parallel workers)
- coverage for `yoga_app`
- `--cov-fail-under=70`

Registered markers: `slow`, `integration`, `api`, `service`, `model`, `view`.

### Test files

| File | Focus |
|---|---|
| `test_api.py` | REST API, JWT, permissions |
| `test_bank_transfers.py` | Bank-transfer checkout, proof upload, verification, offline payments |
| `test_booking_admin.py` | Booking/slot admin behaviour |
| `test_booking_hardening.py` | Input validation, private headers, rate limits, readiness checks |
| `test_booking_lifecycle.py` | Reminders, `.ics`, cancellation, reschedule, lifecycle emails |
| `test_booking_payments.py` | Paystack booking payments and webhook fulfilment |
| `test_booking_slots.py` | Slot claiming, holds, expiry, deposit calculation |
| `test_company_disclosure.py` | Company identity and legal disclosures |
| `test_consultant_audit.py` | Consultant bio audit command |
| `test_email_verification.py` | Registration email verification |
| `test_highlights.py` | Homepage highlight sessions |
| `test_immediate_user_features.py` | Certificates, search cards, password reset, property-based checks |
| `test_integration.py` | Cross-feature integration |
| `test_models.py` | Model behaviour and validation |
| `test_services.py` | Service-layer behaviour |
| `test_site_consistency.py` | Navigation, templates, site-wide consistency |
| `test_views.py` | View tests, auth flows, payment integration |

**Current baseline:** 454 tests passing, 83.95% coverage.

**Fixtures:** `conftest.py` provides users, profiles, courses, lessons, wellness
content, blog data, consultants, slots, bookings, payments, notifications, and
API clients. Celery runs eagerly in tests, so no broker is required.

**Property-based testing:** Hypothesis with `max_examples=100`.

---

## 18. Deployment

### Docker Compose

```bash
docker-compose up --build
```

Services:

- `db` — PostgreSQL 16-alpine
- `redis` — Redis 7-alpine
- `web` — Django + Gunicorn on port 8000
- `celery` — Celery worker (concurrency 2)

### Manual / generic production

```bash
pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --noinput
gunicorn yoga_kailasa.wsgi:application --config gunicorn.conf.py

# Separate process
celery -A yoga_kailasa worker --loglevel=info
```

### PythonAnywhere

The production host is PythonAnywhere. The deploy order is:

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

**Never run `makemigrations` on the server.** Generate migrations locally,
commit them, and only run `migrate` on the server when the plan shows pending
migrations.

### Scheduled tasks

Add both commands as hourly PythonAnywhere tasks:

```bash
python manage.py release_expired_slot_holds
python manage.py send_booking_reminders
```

### Readiness check

```bash
python manage.py booking_readiness
python manage.py booking_readiness --strict
python manage.py booking_readiness --skip-db
```

It checks the secret key, debug mode, allowed hosts, site URL, Paystack keys and
webhook, SMTP, bank details, private proof storage, booking policy values,
static files, pending migrations, and manual operational items.

### CI/CD (GitHub Actions)

Triggers on push/PR to `main` and `develop`:

1. Spins up PostgreSQL 16 + Redis 7.
2. Installs dependencies (Python 3.13, pip cache).
3. Runs migrations.
4. Checks `collectstatic --dry-run`.
5. Runs pytest with the 70% coverage gate.
6. Uploads coverage to Codecov.
7. Emails the team on failure.

For the full production checklist, smoke test, and rollback procedure, see
[`docs/booking_phase1_deployment.md`](docs/booking_phase1_deployment.md).

---

## 19. Operations & Troubleshooting

### Slots are stuck as held

Run:

```bash
python manage.py release_expired_slot_holds --dry-run
python manage.py release_expired_slot_holds
```

Check that the hourly scheduled task is running.

### Reminder emails are not sending

1. Run `python manage.py send_booking_reminders --dry-run` to confirm candidates.
2. Confirm the booking is `confirmed` and has a future slot.
3. Confirm `reminder_sent_at` is empty.
4. Check SMTP credentials and Celery worker health.

### A bank transfer is stuck awaiting verification

Open **Teacher → Payments** or the booking detail page. Verify or reject the
payment. Rejecting returns the booking to `pending_payment` so the customer can
try again.

### Paystack webhook is not fulfilling bookings

1. Confirm the dashboard webhook URL is
   `https://<domain>/payments/webhook/paystack/`.
2. Confirm the live secret key matches the account.
3. Check logs for signature failures, amount mismatches, or missing payment
   records.
4. Remember the endpoint returns HTTP 200 for business-logic non-errors so
   Paystack does not retry indefinitely.

### Payment proof upload fails

- Confirm the file is JPG, JPEG, PNG, or PDF and under 5 MB.
- Confirm `PRIVATE_MEDIA_ROOT` exists or its parent is writable.
- Run `python manage.py booking_readiness` and fix any storage errors.

### Readiness check fails

Run without `--strict` to see every check, then fix blocking items first:

- `[FAIL]` — must be fixed before go-live.
- `[WARN]` — review before go-live.
- `[INFO]` — manual operational check.

### Useful commands

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py showmigrations --plan
python manage.py booking_readiness
python manage.py release_expired_slot_holds --dry-run
python manage.py send_booking_reminders --dry-run
python -m pytest -q
```

---

## 20. Known Limitations & Roadmap

### Before go-live

- Set the real bank name, account name, and account number in `.env`.
- Switch Paystack from test keys to live keys and configure the live webhook.
- Confirm Gmail SMTP deliverability and the sender address.
- Fill in company address, public email, phone, and tax identifiers.
- Schedule the hourly hold-release and reminder commands on PythonAnywhere.
- Run `booking_readiness --strict` and complete the smoke test.

### Technical limitations

- YouTube videos with embedding disabled show a "Watch on YouTube" fallback.
- Database connection pooling (PgBouncer) is not configured for high-traffic
  production.
- Refund processing is recorded manually; there is no automated Paystack refund
  workflow.
- Bank-transfer verification is staff-driven; there is no bank API integration.
- The booking flow uses one-off slots; recurring availability templates are not
  implemented.
- Email delivery depends on Gmail SMTP quotas and app-password configuration.
- Customer-facing times use the server timezone (`UTC`); a per-user timezone
  preference is not yet implemented.

### Possible next phases

- Recurring availability templates and bulk slot creation.
- Automated refunds and partial-refund reconciliation.
- Waitlists for fully booked consultants.
- Per-user timezone display and calendar preferences.
- SMS or WhatsApp reminders alongside email.
- Staff analytics for booking revenue and conversion.
- A public API for consultant availability.
