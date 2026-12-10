# Onboarding modules

Start at the root [`ONBOARDING.md`](../../ONBOARDING.md) if you have not already.
Each module is short and task-oriented; the deep reference stays in
[`Project_Documentation.md`](../../Project_Documentation.md).

| Module | Read it when |
|---|---|
| [`01-setup.md`](01-setup.md) | You need a running local environment |
| [`02-codebase-map.md`](02-codebase-map.md) | You need to find where a change belongs |
| [`03-workflows.md`](03-workflows.md) | You are about to make, test, or deploy a change |
| [`04-domain-and-flows.md`](04-domain-and-flows.md) | You are touching bookings, payments, courses, or accounts |
| [`05-first-tasks.md`](05-first-tasks.md) | You want a safe first contribution |
| [`06-troubleshooting.md`](06-troubleshooting.md) | Something does not work as expected |
| [`CHECKLIST.md`](CHECKLIST.md) | You are preparing a PR or a production deploy |

## Suggested path

1. Set up the app and run the full test suite once (`01-setup.md`).
2. Trace one request end to end, e.g. `/courses/` (`02-codebase-map.md`).
3. Make a small template or test change and run the targeted tests
   (`03-workflows.md`).
4. Read the booking/payment lifecycle before touching anything with money
   (`04-domain-and-flows.md`).
5. Pick a task from `05-first-tasks.md`.
6. Before pushing or deploying, run the relevant checklist.

## Documentation ownership

When you change behaviour, update the closest source of truth:

- Model/route/service/task reference → `Project_Documentation.md`.
- Production procedure → `docs/booking_phase1_deployment.md`.
- How a new developer gets started → this folder.
- Contribution rules → `CONTRIBUTING.md`.

Avoid copying long reference tables into onboarding docs. Link instead.
