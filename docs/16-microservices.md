# 16. From modular monolith to microservices

CodeAssess began as a modular monolith: one FastAPI app, one worker process,
one PostgreSQL database. This document covers how it was split into eight
services, step by step: what was found, what each coupling was replaced with,
and what the split cost. The decision itself, and the alternatives that were
rejected, are in [ADR-0012](adr/0012-split-into-microservices.md).

The pre-split code is preserved in version control. Documents 02, 03, 07 and
13 still describe the monolith's design. Most of their reasoning carries over
unchanged, and each one says where it no longer applies.

---

## 1. The result, in one picture

```
                    Browser (React, unchanged)
                               │  same URLs as before
                               ▼
                 ┌──────── NGINX gateway :8080 ────────┐
                 │ routes by path · rate limits ·       │
                 │ X-Request-ID · blocks /internal/*    │
                 └──┬─────┬──────┬──────┬──────┬────┬───┘
                    │     │      │      │      │    │   (WebSocket)
                  auth question submission assessment rating ai room
                    │     │      │  ▲      │      │    │    │
                    │     │      │  │HTTP  │      │    │    │
                    │     │      ▼  │      │      │    │    ▼
                    │     │    execution (only one with docker.sock)
                    │     │      │
          each service: its own PostgreSQL database and login
                    │     │      │      │      │    │    │
                    └─────┴──────┴──── RabbitMQ ┴────┴────┘
                         topic exchange "codeassess.events"
```

| Service | Port | Owns (tables) | Public routes |
| --- | --- | --- | --- |
| **auth** | 8001 | `users`, `refresh_tokens` | `/api/v1/auth/*` |
| **question** | 8002 | `questions`, `test_cases` | `/api/v1/questions/*` |
| **submission** | 8003 | `submissions`, `submission_results` + its grading queue | `/api/v1/submissions/*` |
| **execution** | 8004 | nothing (stateless) | none, internal only |
| **assessment** | 8005 | `test_sessions`, `session_items`, `violations` | `/api/v1/sessions/*` |
| **rating** | 8006 | `user_ratings`, `question_ratings`, `topic_mastery`, `solved_questions` | `/api/v1/ratings/me` |
| **ai** | 8007 | `ai_interactions` | `/api/v1/submissions/hint` |
| **room** | 8008 | `interview_rooms`, `room_participants`, `room_events` | `/api/v1/rooms/*`, `/ws/rooms/*` |

Every service that sends or receives events also has an `outbox_events` table
(it publishes) and/or a `processed_events` table (it consumes).

---

## 2. How the split was done

### Step 0: fix what must not change

Two things were frozen before touching any code:

- **The public API.** Every path, request body and response shape the frontend
  uses stays the same. The browser now talks to a gateway on `:8080` instead
  of the monolith on `:8000`, and that one-line Vite proxy change is the only
  edit in `frontend/`. A split the client can notice is a rewrite, not a
  refactor.
- **The behaviour that makes the system correct**: the answer key never leaves
  the server, the server owns the test clock, grading is exactly-once per claim,
  and AI output never touches a score. Each of these had to survive the split,
  and section 4 shows where each one now lives.

### Step 1: find the seams

The monolith was already split into modules (`services/auth.py`,
`services/sessions.py`, ...), so the obvious move was one service per module.
That would have been wrong: modules are split by code, and services have to be
split by **data**. The real map came from two lists.

**Which module writes which table.** Every table had exactly one natural owner,
except two:

- `users.rating` was written by the Elo code after every graded submission,
  not by auth.
- `questions.rating`, `attempt_count` and `pass_count` were written by the
  same Elo code, not by the question module.

Ratings were a separate capability living inside other modules' tables, which
is why **rating** became its own service.

**Every place one module reached into another's data.** These are the
couplings the split had to replace. All of them:

| Where | What it did in the monolith |
| --- | --- |
| `api/deps.py` | loaded the `User` row on every request, to check the token's user |
| `services/submissions.py` | read `Question` + `TestCase` to validate a submission |
| `workers/tasks.py` | joined `Question` to grade; then **called** `update_ratings()` and `ai_review_submission()` directly |
| `services/sessions.py` | picked questions from the `questions` table; finalising INSERTed into `submissions`; results JOINed `submissions` to `questions` |
| `services/adaptive.py` | "already solved" was a subquery on `submissions` |
| `services/ai_review.py` | read `Submission`, `Question`; wrote `submissions.ai_review_id` |
| `api/ws.py` | loaded `User` to authenticate a socket; ran the sandbox in-process |
| `services/rooms.py` | checked the `Question` exists |
| foreign keys | 19 of the 25 crossed what are now service boundaries |

Each row in that table is a line that, after the split, has to cross a network
or disappear.

### Step 2: extract a shared kernel, and keep it dumb

`libs/common` (`codeassess_common`) holds what every service needs and what
has no business rules in it: settings, logging, the error envelope, the
database helpers, JWT **verification**, the event envelope, the outbox and
inbox, the broker client, the worker loop and the service-to-service HTTP
client.

The test of whether something belongs there: *would two services ever need it
to behave differently?* If yes, it is business logic and stays in a service.
Grading strategies, Elo and the answer-key filter all failed that test. A shared
library that grows business logic becomes a distributed monolith, because now
every service has to deploy together. `tests/test_architecture.py` enforces the
boundary by failing the build if any service imports another service's package.

### Step 3: auth that other services do not have to call

In the monolith, `get_current_user` decoded the JWT and then **loaded the user
row**. After the split, only the auth service can see that table, and calling
auth on every request of every service would make it a single point of failure
on every page.

Two changes remove the need:

1. **The access token carries what others needed from the row**: id, role and
   now also the display name (the `name` claim). Every service builds the
   caller (`AuthUser`) from the token alone.
2. **HS256 became RS256.** With a shared HMAC secret, every service that can
   verify a token can also *mint* one, so one compromised service could forge
   an admin. Now only the auth service holds the private key (compose mounts
   the file into that container alone); the other services get the public key
   and can verify but not sign. The algorithm stays pinned at decode, which
   also blocks the RS256→HS256 confusion attack (tested in
   `libs/common/tests/test_tokens.py`).

The cost is stated plainly: a deactivated account keeps working until its
access token expires, at most 15 minutes, because nobody checks the row any
more. Refresh still goes through auth, which does check it.

### Step 4: one database per service, and replacing every foreign key

Each service has its own database **and its own login**. The init script
(`infra/postgres/01-service-databases.sh`) creates `codeassess_<service>`
owned by role `codeassess_<service>` and revokes `CONNECT` from `PUBLIC`, so
the submission service's credentials cannot open the auth database at all.
Locally they share one Postgres server; in production they could each be
separate.

A foreign key cannot point into another database, so every cross-service
foreign key became a plain UUID column. Each guarantee those keys gave had to
be kept some other way:

| Lost guarantee | Replacement |
| --- | --- |
| a submission's question exists | checked over HTTP at intake (`GET /internal/questions/{id}`) |
| a question with submissions cannot be deleted (`ON DELETE RESTRICT`) | questions are never hard-deleted, only archived |
| deleting a user cascades | not replaced: there is no account deletion yet (see section 6) |
| `JOIN` for scores, topics, ratings | data copied where it is read (step 5) |

### Step 5: for each coupling, a call or an event

The rule that decided every case:

> **If the caller needs the answer to finish what it is doing, it is a
> synchronous HTTP call. If it is telling others that something happened, it is
> an event.**

| Coupling | Became | Why |
| --- | --- | --- |
| submission intake validates the question | HTTP: question `GET /internal/questions/{id}` | cannot accept the submission without the answer |
| grader needs the answer key | HTTP: question `GET /internal/questions/{id}` | cannot grade without it |
| grader runs the code | HTTP: execution `POST /internal/evaluate` | the result *is* the grade |
| room "Run" button | HTTP: execution `POST /internal/execute` | user is waiting for output |
| starting a test picks questions | HTTP: rating `/internal/users/{id}/profile`, then question `/internal/questions/pick` | the test cannot start without questions |
| finalising a test creates submissions | HTTP: submission `POST /internal/submissions` | needs the submission ids back |
| grade → update Elo | **event** `submission.graded` → rating | the grader does not need to wait for Elo |
| grade → AI review | **event** `submission.graded` → ai | slow, optional, must never block a grade |
| grade → test score | **event** `submission.graded` / `submission.failed` → assessment | same |
| new rating → shown on profile | **event** `rating.user_updated` → auth | auth keeps a read-only copy |
| new question rating → browser sort, adaptive pick | **event** `rating.question_updated` → question | question keeps a read-only copy |
| review ready → shown on submission | **event** `ai.review_completed` → submission | submission keeps a copy |

The events replaced what used to be **direct function calls after a commit**
in `workers/tasks.py`. The grader no longer knows who cares about a grade.
Adding a new consumer, such as a leaderboard, means binding a new queue, with
no change to the submission service.

Some data is now **copied** into the service that reads it (`users.rating` in
auth, `questions.rating` in question, `submissions.ai_review` in submission,
the question snapshot in each test item). Each copy has exactly one owner that
writes the truth and publishes changes. The copies are read-only, and each is
guarded against arriving out of order:

- user rating: `rating_version` must increase;
- question stats: `attempt_count` never decreases, so it acts as a version;
- AI review: last write wins, which is fine because there is one review per
  submission.

### Step 6: the outbox, so an event can never be lost or invented

The naive version of "update my table, then publish an event" is two writes to
two systems, and it fails in both directions: commit then crash before
publishing, and the event is lost; publish then roll back, and the event
describes something that never happened. This is the same dual-write bug the
monolith had with Celery ([14-bugs-found](14-bugs-found.md) #8,
[ADR-0011](adr/0011-postgres-queue-over-celery.md)), now between services.

The fix is the **transactional outbox** (`codeassess_common/outbox.py`):

1. The service writes the event into its own `outbox_events` table **in the
   same transaction** as the change. Both commit or neither does.
2. A relay in the service's worker reads unpublished rows
   (`FOR UPDATE SKIP LOCKED`), publishes each one with RabbitMQ publisher
   confirms, and only then marks it published.

The relay can crash after publishing and before marking, so an event can be
delivered twice. Delivery is **at least once**, and every consumer is
idempotent through an **inbox**: `processed_events` records each event id in
the same transaction as the consumer's effect, and a duplicate hits the
primary key and is skipped. At-least-once delivery plus an idempotent consumer
is the honest form of "exactly once".

A message that keeps failing (a poison message) is retried up to
`EVENT_MAX_DELIVERIES` (5) times by the quorum queue's delivery limit, then
dead-lettered to `<queue>.dead` for a human to inspect.
`make doctor` shows the dead-letter counts.

### Step 7: the grading path, end to end

The submission table is still the grading queue. The `SKIP LOCKED` design from
ADR-0011 moved into the submission service unchanged, because it is internal
to one service and gains nothing from a broker.

```
browser ─POST /api/v1/submissions──▶ gateway ─▶ submission service
                                                  │ GET question (validate)
                                                  │ INSERT status=queued
                          ◀──────────── 202 ──────┘

submission-grader (N processes)
  1 claim    UPDATE ... SET status='running' WHERE status='queued'  (SKIP LOCKED)
  2 fetch    question service  GET /internal/questions/{id}   (answer key)
  3 evaluate execution service POST /internal/evaluate        (sandbox)
  4 persist  results + outbox row "submission.graded"   ── ONE transaction

submission-worker   relay: outbox ──▶ RabbitMQ "codeassess.events"
                                         │ submission.graded
             ┌───────────────────────────┼────────────────────────────┐
             ▼                           ▼                            ▼
     rating-worker               assessment-worker               ai-worker
     Elo; outbox:                writes item score              fetch code + question,
     rating.user_updated,                                       review; outbox:
     rating.question_updated                                    ai.review_completed
        │            │                                                │
        ▼            ▼                                                ▼
   auth-worker   question-worker                           submission-worker
   users.rating  questions.rating                          submissions.ai_review
```

If the question or execution service is down at step 2 or 3, the submission
goes back to `queued`, and its `attempt` count (bumped by each claim) bounds
the retries. If the broker is down, grading carries on: the grader never
touches the broker, and the events wait in the outbox.

### Step 8: finalising a test became a small saga

In the monolith, "submit test" closed the session and INSERTed one submission
per drafted answer, in one transaction. Now each submission is an HTTP call to
another service, and any one of them can fail.

`assessment_service/finalise.py` makes the step retryable:

- each item is sent with idempotency key `session:<sid>:item:<iid>`, so a retry
  after a timeout returns the submission that already exists instead of
  grading the answer twice;
- an item whose call fails is left without a submission id, and the session
  keeps `finalised_at = NULL`;
- the assessment worker's `finalise_pending_sessions` sweep retries those
  sessions every 15 seconds until every drafted answer has a submission;
- a 4xx from the submission service (for example, no language selected) is
  permanent, so the item is marked `rejected` and scores zero rather than
  being retried forever.

The test **result** used to JOIN `submissions` to `questions`. Now each
`session_items` row carries its own `topic`, `score` and `grade_status`,
written by the `submission.graded` consumer, so the result is computed from
the assessment service's own data. It is a live view that fills in as grades
arrive, which is what it was before, too.

Starting a test now **snapshots** the picked questions (the public view,
answer key already stripped) into the items. A test in progress never needs
the question service again, and an admin editing a question mid-test can no
longer change a test someone is sitting.

### Step 9: the gateway

`gateway/nginx.conf` is the only public entry point. It routes by path prefix
(one exact-match exception: `POST /api/v1/submissions/hint` goes to the AI
service, so the frontend's URL did not change), refuses `/internal/*` with a
404, rate-limits sign-in to 5 per minute per IP, and stamps an `X-Request-ID`
that every service logs and forwards on its own internal calls. One request
can then be followed through every hop with a single `grep`.

It deliberately does **not** check tokens. Each service verifies the JWT
itself, so a request that somehow bypasses the gateway is still refused.

WebSockets are pinned: the room service's live fan-out is in-process, so the
gateway hashes the `/ws/rooms/<id>` path to send every participant of a room
to the same replica. It hashes the path and not the query string, because the
query string carries each user's own token.

### Step 10: internal routes, migrations, workers

- **Internal routes** (`/internal/*`) are for service-to-service calls only.
  They are behind two locks: the gateway never forwards them, and every one
  requires the shared `X-Internal-Token`, answering 404 without it.
  Production would replace the token with mTLS or a service mesh identity.
- **Migrations** are per service: each has its own `alembic/` folder and
  history, recorded in its own database. The baseline revision is frozen SQL,
  generated once from the models at the split, so it will never change when a
  model does. Each API container runs `alembic upgrade head` against its own
  database on start.
- **Workers**: each service's background work moved with it. The submission
  service has two processes, the grader (scaled for throughput, never touches
  the broker) and the events worker (outbox relay, consumer, reaper). Sweeps
  that must run once per fleet still use a Postgres advisory lock, now one per
  service.

---

## 3. Running it

```bash
python scripts/generate_keys.py                        # once: RS256 key pair
docker compose -f infra/docker-compose.yml up -d --build
make seed                                              # demo users + questions
make smoke                                             # end-to-end, via gateway
cd frontend && npm install && npm run dev              # http://localhost:5173
```

`make up` does the first two lines. The stack is 19 containers: Postgres,
RabbitMQ (management UI on `:15672`), the gateway and 16 application
processes. Each service's own OpenAPI docs are on its port, for example
<http://localhost:8003/docs>.

`scripts/smoke_test.py` drives the real system through the gateway and checks
the event-driven paths that unit tests cannot reach: that a graded submission
moves the user's rating in the rating service *and* in the auth service's
copy, that a test is scored from events, and that `/internal` is unreachable
from outside.

---

## 4. Where the invariants went

| Invariant | Monolith | Now |
| --- | --- | --- |
| answer key never public | `to_detail()` | still `to_detail()`, in the question service. The full question exists only on `/internal`, which the gateway blocks |
| server owns the clock | `ends_at` checked on every write | unchanged, in the assessment service |
| exactly-once grading claim | conditional UPDATE + SKIP LOCKED | unchanged, in the submission service |
| no lost work | queue row = the job | queue row = the job; plus the outbox for events and the finalise sweep for tests |
| AI never scores | AI ran after the grade committed | the AI service only ever receives a grade that is final; it cannot write to the submission's score |
| sandbox isolation | worker had `docker.sock` | only the execution service has `docker.sock`; nothing else can reach the container runtime |

---

## 5. What happens when something is down

| Down | Still works | Degrades |
| --- | --- | --- |
| **ai** | everything | no reviews, no hints (503 "no hint available") |
| **rating** | everything else; tests start | adaptive tests use the default rating; profile ratings lag, then catch up from the queue |
| **RabbitMQ** | sign-in, browsing, submitting, **grading** | ratings, reviews and test scores pause; events wait in the outboxes and flow when it returns |
| **execution** | browsing, starting tests, autosave | grading retries (up to 3 attempts), room "Run" reports an error |
| **question** | tests in progress (snapshotted), viewing results | browsing, new submissions, starting a test |
| **submission** | tests in progress (drafts autosave) | submitting; finalising a test is retried by the sweep |
| **auth** | every signed-in user until their token expires | sign-in, refresh, sign-up |

The monolith, by contrast, was all-or-nothing.

---

## 6. What the split cost, and what is not done

**Costs that come with the design:**

- **Eventual consistency.** After a submission is graded, the rating on the
  profile page updates a moment later, not in the same response. Every such
  copy is labelled in the code with who owns the truth.
- **Operational weight.** 19 containers instead of 3. Local startup needs
  several GB of RAM. This is the honest price of the pattern, and the main
  reason a team this size would normally *not* do this (see ADR-0012).
- **Debugging crosses processes.** `X-Request-ID` and the event
  `correlation_id` make a request traceable with `grep`, but there is no
  distributed tracing (OpenTelemetry), which a production system would want.

**Not done, and known:**

- **Data migration** from an existing monolith database into the eight new
  ones is not written. New installs start empty and seed; an existing install
  would need a one-off copy per table, with user ids preserved.
- **Account deletion** has no cross-service story yet. It would be a
  `user.deleted` event that every service handles by anonymising or deleting
  its rows.
- **Room fan-out** is per replica, pinned by the gateway. Two room replicas
  cannot share a room. A Redis or RabbitMQ fan-out would remove the pinning.
- **Database-backed integration tests.** The monolith's Postgres integration
  suite (auth flow, queue, sessions, rooms, AI ledger) was written against one
  shared database and was not ported; each service would need its own test
  database. Its sandbox attack tests were ported to the execution service.
  Until then, `scripts/smoke_test.py` covers those flows end to end.
- **Service identity** is a shared token. mTLS or a mesh would give each
  service its own identity, so one compromised service could not call every
  internal route.

---

## 7. Where to find things

```
libs/common/codeassess_common/   shared kernel
    config.py      settings, base for every service
    security.py    JWT verification (public key only)
    auth.py        AuthUser from token; require_internal
    events.py      event envelope + the five contracts
    outbox.py      outbox (producer) and inbox (consumer)
    broker.py      RabbitMQ: topic exchange, quorum queues, dead letters
    worker.py      worker loop: relay, consume, sweeps, advisory lock
    http.py        service-to-service client (internal token, request id)
services/<name>/
    <name>_service/main.py     the API app
    <name>_service/worker.py   events / sweeps (where the service has them)
    <name>_service/models.py   the tables it owns
    alembic/                   its own migrations
    tests/                     its own tests
services/submission/submission_service/grader.py      the grading loop
services/assessment/assessment_service/finalise.py    the finalise saga
gateway/nginx.conf               routing, rate limits, request ids
infra/docker-compose.yml         the whole stack
infra/postgres/                  database-per-service init
tests/test_architecture.py       the boundary rules, enforced
scripts/smoke_test.py            end-to-end check through the gateway
```
