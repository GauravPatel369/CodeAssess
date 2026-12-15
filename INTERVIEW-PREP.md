# CodeAssess: interview prep

This file is for speaking about the project in an interview. It is written as
things you can say, in the order an interviewer usually asks them.

- **The day before:** read sections 1 to 4 out loud.
- **Practise:** draw the diagram in section 3 from memory in under 3 minutes.
- **For follow-up questions:** sections 5 to 17.
- **For more depth on any topic:** [PROJECT-GUIDE.md](PROJECT-GUIDE.md) and [docs/](docs/).

**The shape of a good answer:** *what* it does → *how* it works → *why* I chose
it → *what it cost*. Interviewers mostly score the last two.

---

## 1. The pitch, in three lengths

### 30 seconds

> "CodeAssess is an interview prep platform. Candidates solve coding, SQL and
> multiple-choice questions, and their code is graded against hidden test cases
> inside a locked-down Docker sandbox. An AI then reviews the solution like an
> interviewer would. It runs as eight microservices behind an NGINX gateway,
> each with its own Postgres database, talking through RabbitMQ events. The
> hard parts were running untrusted code safely, grading in the background
> without losing work, and keeping the answer key unreachable."

### 2 minutes

Add these four points to the 30-second version:

1. **Users and features:** candidates practise and take timed, proctored tests;
   interviewers run live coding rooms; admins manage questions. 5 languages.
2. **Core flow:** a submission is accepted in about 25 ms with `202 Accepted`,
   then graded in the background by a grader that claims jobs from Postgres
   with `FOR UPDATE SKIP LOCKED`. The result is announced as an event, and
   rating, test scoring and AI review each react to it on their own.
3. **Sandbox:** no network, read-only disk, 64-process cap, 256 MB with no swap,
   non-root user, all Linux capabilities dropped. It is tested against real
   fork bombs, memory bombs and output floods.
4. **Honest trade-off:** at this size a modular monolith would be simpler. I
   split it to build the patterns properly, which costs eventual consistency
   and 19 containers instead of 3.

### 5 minutes (when they say "walk me through the project")

| Minute | Say |
|---|---|
| 1 | The problem and the three hard parts (section 2) |
| 2 | Draw the architecture (section 3) |
| 3 | Walk through one submission end to end (section 4) |
| 4 | Go deep on one hard part: sandbox **or** outbox **or** `SKIP LOCKED` queue |
| 5 | Trade-offs, current limits and what you'd do next (sections 12, 16) |

Then stop and let them pick what to dig into.

---

## 2. The problem and the three hard parts

**The problem:** practising for coding interviews needs (a) real grading
against cases you can't see, (b) feedback like an interviewer gives, and (c)
realistic conditions: timers, proctoring and live pair coding.

**The three hard problems:**

| # | Problem | Why it's hard | The solution, in one line |
|---|---|---|---|
| 1 | Run strangers' code safely | Running user code on a server is a security hole by design | A Docker sandbox with 12+ layered controls, on its own isolated service |
| 2 | Grade without losing work | Grading takes seconds; workers can crash; messages can be lost | A Postgres job queue, a reaper for crashed jobs, and a transactional outbox for events |
| 3 | Keep the answer key secret | Hidden test cases must never leak through the API, AI or sandbox | Response types that *can't* hold hidden cases, `/internal`-only routes, a sandbox with no network |

---

## 3. The whiteboard diagram (draw it in this order)

Draw it in steps and talk while you draw. Each step is one sentence.

1. **Browser → gateway.** "Everything enters through one NGINX gateway, which
   does routing, rate limiting and request ids."
2. **Eight services in a row.** "Each one owns a business capability."
3. **A database under each.** "Each has its own Postgres database and login.
   No service can read another's tables."
4. **Execution off to the side.** "Only the execution service can touch Docker.
   That's the most dangerous permission, so I isolated it."
5. **RabbitMQ along the bottom.** "When something happens, services announce it
   as an event. When they need an answer now, they call over HTTP."
6. **Number the submission flow** (section 4).

```
                         Browser (React)
                              │ HTTPS / WebSocket
                              ▼
     ┌──────────── NGINX gateway :8080 ────────────┐   rate limit · X-Request-ID
     │  routes by path · blocks /internal           │   WebSocket: hash $uri
     └──┬──────┬───────┬────────┬──────┬─────┬─────┬┘
        ▼      ▼       ▼        ▼      ▼     ▼     ▼
      auth question assessment rating room submission ai ──► LLM (Gemini/Ollama)
        │      │       │        │      │     │  │    │
       [db]   [db]    [db]     [db]   [db]  [db] │  [db]       each [db] = its own
        │      │       │        │            │   │   │         Postgres database
        │      │       │        │            │   ▼   │
        │      │       │        │            │  execution ──► Docker sandboxes
        │      │       │        │            │  (no db, isolated host)
     ═══╧══════╧═══════╧════════╧════════════╧═══════╧═══  RabbitMQ (events)
```

**The 5 events (know them by heart):**

| Event | From | To | Why |
|---|---|---|---|
| `submission.graded` | submission | rating, assessment, ai | Elo update, test score, AI review |
| `submission.failed` | submission | assessment | Mark the test item failed |
| `rating.user_updated` | rating | auth | Auth keeps a copy of the rating for profiles |
| `rating.question_updated` | rating | question | Question keeps a copy of its difficulty |
| `ai.review_completed` | ai | submission | Store the review next to the grade |

---

## 4. The core flow: "What happens when I click Submit?"

This is the question you will almost always get. Practise it until it's smooth.

```
 1  Browser ── POST /api/v1/submissions ──► gateway (rate limit) ──► submission
 2  submission ── GET /internal/questions/{id} ──► question   (exists? language ok?)
 3  submission: INSERT row status='queued'  →  reply 202 + poll_url   (~25 ms)
 4  grader:     SELECT … FOR UPDATE SKIP LOCKED → UPDATE status='running'
 5  grader ──► question: hidden test cases           (/internal only)
 6  grader ──► execution /internal/evaluate ──► sandbox containers
 7  grader: ONE transaction = results + status='completed' + outbox row
 8  relay  ──► RabbitMQ  submission.graded
 9  rating (Elo) · assessment (test score) · ai (LLM review), each on its own
10  rating ──► rating.*_updated ──► auth, question copy the new numbers
    ai     ──► ai.review_completed ──► submission stores the review
11  Browser polls GET /submissions/{id}: grade first, then the review
```

**The "why" behind each step (this is what earns marks):**

- **Step 3: why reply before grading?** Grading can take 8–16 s. Holding the
  request open would tie up connections, lose results on a timeout, and let a
  burst of submissions slow down sign-in. Accepting and grading are scaled
  separately.
- **Step 3: why is the INSERT the enqueue?** The old design used Celery and
  Redis, which meant two writes. That caused a real bug: jobs went to a broker
  that didn't exist, and submissions were accepted but never graded. One write
  means the row and the job can't disagree.
- **Step 4: why `SKIP LOCKED`?** Many graders can run at once. Each skips rows
  another grader has locked instead of waiting, so adding graders adds
  throughput. The conditional `UPDATE … WHERE status='queued'` makes sure only
  one grader wins a row.
- **Step 6: why a separate execution service?** Access to the Docker socket is
  close to root on the host. Only one small, stateless service has it.
- **Step 7: why save the event with the results?** That is the **transactional
  outbox**. If the event were published separately, a crash in between would
  lose it, or announce a grade that rolled back.
- **Step 9: why events and not direct calls?** The grade doesn't depend on
  ratings or the AI. If either is down, grading still works and the events
  wait in their queues.
- **Step 11: why polling?** It's simple, it survives reconnects, and the
  frontend backs off. Server push is listed as a future improvement.

**If they ask "what if the grader crashes at step 6?"**
> The row stays `running`. A reaper sweep every 60 s puts rows stuck too long
> back to `queued`. An attempt counter caps it at 3 tries, so a submission
> that always crashes the grader is marked failed instead of looping forever.

---

## 5. The other three flows (short versions)

**Sign in**
> The gateway allows 5 sign-ins a minute per IP. Auth checks the Argon2id
> hash, which takes the same time whether or not the email exists, so
> attackers can't discover accounts by timing. It returns a 15-minute access
> token signed with RS256 and a 14-day refresh token that rotates on every
> use. Every other service checks tokens with the public key and reads the
> user from the token, so no service calls auth on each request.

**Timed test**
> Assessment starts the session. For adaptive tests it asks rating for the
> user's level, falling back to 1200 if rating is down, and asks question to
> pick questions near that level. It copies each question into the session,
> so editing a question mid-test changes nothing. The server owns the clock.
> Answers autosave as drafts, and proctoring events are stored append-only.
> On submit, each answer goes to submission with an idempotency key
> `session:<sid>:item:<iid>`, so a retry never creates a duplicate. A sweep
> finishes any submit that stopped halfway. That chain is the **saga**.

**Live interview room**
> The interviewer creates a room and shares a join code. Both open a
> WebSocket; the gateway hashes the room URL, so both land on the same room
> server. Every edit carries the version it was based on and is saved with a
> unique `(room_id, version)` constraint. If two edits clash, one insert
> fails, and that client rebases and retries. "Run" sends the code to
> execution's `/internal/execute`. The edit log also gives session replay.

---

## 6. Service by service

| Service | Owns | Its one interesting problem | One line to say |
|---|---|---|---|
| **auth** | users, refresh tokens | Token theft | "Rotating refresh tokens; reusing an old one revokes the whole family" |
| **question** | questions, test cases | Leaking the answer key | "The public response type has no field a hidden case could leak into" |
| **submission** | submissions, results, outbox | Not losing or double-grading jobs | "Postgres is the queue; the INSERT is the enqueue" |
| **execution** | nothing (stateless) | Hostile code | "The only service with docker.sock; 12+ sandbox controls" |
| **assessment** | sessions, items, violations | Finishing a test across services | "A saga with idempotency keys and a sweep that retries" |
| **rating** | user and question ratings, topic mastery | Fair, self-correcting difficulty | "Elo, where every attempt is a match between user and question" |
| **ai** | AI call ledger, outbox | Cost, and LLMs being wrong | "Advisory only; it never decides the score; daily budget per user" |
| **room** | rooms, participants, edit log | Concurrent edits | "A unique constraint on (room, version) instead of a CRDT" |

---

## 7. The big design decisions

For each one: **decision → alternatives → why → cost.** Say all four.

**1. Microservices instead of a modular monolith**
- Alternatives: keep the modular monolith.
- Why: to isolate the Docker permission, scale grading on its own, stop AI or
  rating outages from affecting grading, and build the patterns properly.
- Cost: eventual consistency, 19 containers, harder debugging. *Say it:* "At
  this size the monolith was simpler; I made this trade knowingly."

**2. A database per service**
- Alternative: one shared database with a schema per service.
- Why: with a shared database, services get coupled through tables and one
  migration can break another team. Here each service even has its own
  database login.
- Cost: no joins across services. 19 of the 25 foreign keys became plain ids,
  checked by API calls instead.

**3. HTTP when you need an answer, events when you announce a fact**
- Rule: if the caller can't continue without the answer, call (grader →
  question). If it's just news, publish an event (`submission.graded`).
- Why: calls chained everywhere mean any outage spreads. Events decouple
  services in time.

**4. Transactional outbox and inbox**
- Problem (the *dual-write* problem): "save to the database" and "publish to
  RabbitMQ" are two writes, and a crash between them loses or invents events.
- Solution: write the event into `outbox_events` in the same transaction as
  the change; a relay publishes it and marks it sent after the broker
  confirms.
- Delivery is at least once, so every consumer records event ids in
  `processed_events` and skips duplicates (an *idempotent consumer*).

**5. RabbitMQ, not Kafka or Redis**
- Why RabbitMQ: low message volume, one queue per consuming service, routing
  by topic, per-message acknowledgements, dead-lettering built in. That
  exactly matches "announce a fact to a few services".
- Kafka is better for very high throughput and replaying history, but it is
  more to operate, and this project doesn't need replay.
- Redis pub/sub loses messages if a consumer is offline.

**6. Postgres `SKIP LOCKED` for grading jobs, not the broker**
- Why: the job *is* the submission row. Keeping it in the same database means
  one write, inspection with plain SQL, and no lost-enqueue bug.
- Cost: up to 1 s polling delay, and a ceiling of about thousands of jobs per
  second. Past that, move jobs to a broker.

**7. RS256 tokens, not HS256 or server sessions**
- HS256 is one shared secret, so any service could forge an admin token.
  Server sessions mean a lookup on every request.
- RS256: only auth has the private key; everyone else verifies with the public
  key. The algorithm is pinned, which blocks the RS256-to-HS256 confusion
  attack.
- Cost: a banned user's access token works for up to 15 minutes.

**8. A saga, not a distributed transaction**
- Two-phase commit across services is slow, fragile and blocks when a
  participant is down.
- A saga uses small local steps, each retry-safe (idempotency keys), plus a
  sweep that finishes unfinished work.

**9. A Docker sandbox with a warm pool**
- Fresh container per run: 825 ms. Warm pool: 411 ms (2× faster).
- Cost: containers are reused across users. Mitigated by killing leftover
  processes, wiping the workspace, recycling after 50 runs, and destroying on
  any cleanup failure. It can be turned off with a config flag.
- Honest limit: containers share the kernel; for hostile users use gVisor or
  Firecracker. The sandbox is behind an interface, so that's a contained
  change.

**10. NGINX as the gateway**
- Why: proven, fast, with routing, rate limiting, WebSocket support and
  request ids built in. No business logic belongs in the gateway.

**11. Smaller ones, one line each**
- **Polling, not push:** a poll can't miss a row; push can be missed during a
  restart.
- **Elo, not IRT:** IRT needs hundreds of answers per question; Elo works
  from the first one.
- **Unique constraint, not a CRDT, for rooms:** CRDTs solve offline
  peer-to-peer editing; here there's a server and 2–4 people.
- **Postgres, not MongoDB:** the data is deeply relational, and constraints
  make bad states impossible.

---

## 8. System design concepts in this project (checklist)

If they ask "what system design concepts did you use?", name them by area:

- **Architecture:** microservices, an API gateway, domain-based service
  boundaries.
- **Data:** a database per service, eventual consistency, snapshots (test
  questions), copies kept fresh by events, CHECK constraints, partial indexes.
- **Communication:** synchronous REST for queries, asynchronous pub/sub for
  facts, a topic exchange.
- **Reliability:** the transactional outbox, idempotent consumers, idempotency
  keys, a saga, a dead-letter queue (after 5 tries), a reaper for stuck jobs,
  graceful degradation, version guards against stale updates.
- **Scalability:** stateless services, a competing-consumers queue
  (`SKIP LOCKED`), sticky routing by consistent hash for WebSockets, rate
  limiting, async `202` processing.
- **Security:** asymmetric JWT, least privilege (only execution has Docker),
  defence in depth in the sandbox, zero-trust internal calls (an
  `X-Internal-Token` header and `/internal` blocked at the gateway).
- **Operations:** request-id tracing, health checks, versioned migrations per
  service, architecture tests that fail the build if a boundary breaks.

---

## 9. "What happens if X goes down?"

| Down | What breaks | What still works | Why |
|---|---|---|---|
| RabbitMQ | Ratings, AI reviews and test scores pause | Submitting **and grading** | Events wait in each outbox and are sent when it's back |
| rating | Ratings stop updating | Grading; adaptive tests start at 1200 | Graceful fallback |
| ai / LLM | No reviews or hints | Grading | AI is advisory; a review is simply missing |
| question | New submissions and new tests | Tests already running | Questions were snapshotted at test start |
| execution | Grading pauses (jobs stay queued) | Accepting submissions | The queue is durable; graders retry |
| A grader crashes mid-job | That one job is delayed | Everything else | Reaper requeues it; 3 tries max |
| auth | Sign-in, refresh | Requests with a valid token | Other services verify tokens locally |
| Postgres | That service's features | Other services | Each service has its own database (one server today, so in practice: all) |

Be honest about the last row: today all 7 databases live on **one** Postgres
server, so it's a single point of failure. They are separate databases with
separate logins, so moving each to its own server is configuration, not code.

---

## 10. Consistency: what's strong, what's eventual

- **Strong (within one service):** a grade, its results and its outbox row
  are one Postgres transaction. A refresh-token rotation is one transaction.
  A room edit is one INSERT guarded by a unique constraint.
- **Eventual (across services):** your new Elo shows a moment after your
  grade. The question's difficulty copy and the AI review arrive later.
- **How eventual data is kept correct:** exactly one owner per piece of data;
  copies are updated only by events; a version check (`rating_version`) stops
  an old event from overwriting a newer value; and the inbox makes repeats
  harmless.
- **The CAP angle:** across services the system chooses availability. Grading
  keeps working during a partition, and copies catch up afterwards.
- **Never say "exactly-once delivery."** Say: "at-least-once delivery plus
  idempotent consumers, so it is effectively processed once."

---

## 11. Security in one breath

> "RS256 tokens, so only auth can sign. 15-minute access tokens and rotating
> refresh tokens with reuse detection. Argon2id passwords with constant-time
> sign-in. `/internal` routes blocked at the gateway and protected by a shared
> service token. 404 instead of 403 for other people's data. Response types
> that can't hold hidden test cases. And a sandbox with no network, read-only
> disk, 64 processes, 256 MB with no swap, a non-root user and no
> capabilities."

The two sandbox stories interviewers love:

- **Output flood:** `while True: print('A'*10**6)`. The container's memory
  limit doesn't help, because output leaves the container and fills the
  *reader's* memory. Fix: keep at most 64 KB but **keep draining** the pipe;
  if you stop reading, the program blocks on `write()` and never exits.
- **Sleep:** a CPU-time limit misses `time.sleep(999)`. So there's also a
  wall-clock timeout that kills the whole process group, not just the parent.

---

## 12. Scale: "How much load can it handle?"

These are **estimates** from the configuration. No load test has been run.
Say that.

**Today, one machine, default settings:**

| What | Roughly |
|---|---|
| Normal API requests | ~1,000–2,000 per second in total |
| Sign-ins | ~10–20 per second (Argon2 is slow on purpose) |
| Accepting submissions | Hundreds per second (they just queue) |
| **Grading** | **~0.3–1 per second ≈ 25k–85k a day** (1 grader, 4 sandbox slots) |
| AI reviews (real LLM) | ~6k–15k a day |
| Active users at once | ~1,000–3,000 |

Measured on a laptop with the earlier version: 3 workers graded about 2
submissions per second, and accepting one took ~25 ms.

**The bottlenecks, worst first:**
1. Grading: one grader and 4 concurrent sandbox runs.
2. One Postgres server with the default 100 connections, while each API
   process may open 20.
3. One `uvicorn` process per container.
4. Rate limiting per IP, so a whole campus behind one IP shares 20 req/s.
5. Polling adds requests; Elo updates lock the same row for a popular
   question; live rooms can't spread across replicas yet.

**How you'd scale (say it as steps):**
1. More graders (`--scale submission-grader=8`) and more execution hosts,
   autoscaled on **queue depth, not CPU**.
2. PgBouncer in front of Postgres; rate limits by user instead of IP.
3. Several replicas of each API on Kubernetes with autoscaling.
4. Move the busiest databases (submission, assessment) to their own servers,
   plus read replicas for question reads.
5. Server push instead of polling; Redis pub/sub for rooms; batch Elo
   updates.

**The key insight to say:** "The architecture scales horizontally because
services are stateless and the queue supports competing consumers. The real
cost driver is sandbox CPU: at about 1 CPU-second per submission, 10 million
submissions a day needs roughly 120 cores busy on average, several hundred at
peak."

---

## 13. Data model, the parts worth mentioning

- **UUID keys:** sequential ids leak business volume.
- **CHECK constraints** like `cases_passed <= cases_total`: bugs that *cannot*
  happen.
- **Partial index** on submissions `WHERE status IN ('queued','running')`: the
  table grows forever, but the queue index stays tiny.
- **Test cases are rows, not JSON:** "which case fails most often?" is one
  query. It found a wrong expected answer in the seed data.
- **JSONB only where the shape varies:** question payloads, event bodies, AI
  reviews.
- **After the split:** ids that cross services are plain columns. The owner
  checks them over HTTP when they're written.

---

## 14. Observability and operations

- Every request gets an `X-Request-ID` at the gateway, which appears in every
  service's JSON logs (structlog), so you can follow one request across
  services.
- Health checks at `/health/live` and `/health/ready`; Docker Compose waits
  for Postgres and RabbitMQ before starting services.
- The RabbitMQ management UI shows queue depth and the dead-letter queues.
- Each service has its own Alembic migrations, run on container start.
- **What's missing (say it):** distributed tracing (OpenTelemetry), metrics
  dashboards, alerting, and CI.

---

## 15. Testing

- **168 tests:** 115 unit, 36 architecture, 17 real sandbox attacks (fork
  bomb, memory bomb, output flood, network access and others, run against
  real Docker), plus an end-to-end smoke test.
- **Architecture tests** fail the build if a service imports another service's
  code, shares a table, has a cross-service foreign key, or exposes an
  `/internal` route publicly. They keep the boundaries from rotting.
- **The lesson from the bugs:** 7 of the 12 recorded bugs only appeared
  against real infrastructure, not mocks. That's why the sandbox tests attack
  real Docker.
- **Honest gaps:** the old integration tests that needed a real Postgres
  weren't ported after the split; there is no CI and no load test yet.

---

## 16. Bug stories (STAR format)

**Bug 1: the security fix that undid itself**
- **Situation:** refresh-token reuse should revoke the whole token family.
- **Task:** make sure a stolen token is worth one use, not 14 days.
- **Action:** I found that the code revoked the family, then raised a 401,
  and the error rolled back the transaction, so the revocation never happened
  while the logs said it had. I made it commit before raising and added a test
  that checks every token in the family is actually dead.
- **Result and lesson:** test the *outcome* a security control claims, not
  just that the request was rejected.

**Bug 2: submissions accepted but never graded**
- **Situation:** with Celery, every submission returned `202` and every
  health check was green.
- **Action:** traced it to the API process sending jobs to a default broker
  that didn't exist.
- **Result:** moved the queue into Postgres, so the INSERT is the enqueue and
  this whole class of bug can't happen. Lesson: two writes that must agree
  will eventually disagree.

**Bug 3: a fork bomb poisoned a pooled container**
- **Situation:** the 64-process limit stopped the bomb, but the cleanup
  command needed a free process slot itself, and the health check still
  passed because `true` fit in the last slot.
- **Action:** read the real process count from the cgroup (`pids.current`)
  and destroy saturated containers.
- **Lesson:** a health check can lie if it is cheaper than the real work.

---

## 17. Rapid-fire questions

**Why 202 and not 200?**
> 200 means done. 202 means accepted and still in progress, with a URL to
> poll.

**How do you prevent duplicate submissions on a double click?**
> The client sends an `Idempotency-Key` header; a repeat returns the original
> submission.

**How does a request get traced across services?**
> The gateway sets `X-Request-ID`, and every service logs it and passes it on
> internal calls.

**How do services authenticate each other?**
> `/internal` routes need an `X-Internal-Token` header and are blocked at the
> gateway. The next step would be a separate identity per service, such as
> mTLS.

**What's a dead-letter queue and why do you have one?**
> After 5 failed deliveries, an event moves to `<queue>.dead`, so one broken
> message can't block the ones behind it, and it can be inspected later.

**How do you change a schema without breaking other services?**
> Each service owns its schema and migrations. Others only see its API and
> event payloads, so internal schema changes are free. Event payload changes
> must be backward compatible: add fields, never remove them.

**Why does the auth service keep a copy of the rating?**
> So the profile page doesn't need to call rating. Rating stays the only
> owner; auth only updates its copy from events, guarded by a version number.

**Can two graders grade the same submission?**
> No. `SKIP LOCKED` spreads rows across graders, and the conditional update
> lets only one win.

**How do the periodic sweeps run once when there are many workers?**
> Each sweep first takes a Postgres advisory lock (`pg_try_advisory_lock`);
> only the winner runs it.

**What if a test's deadline passes while the user is offline?**
> The `expire_sessions` sweep ends it on the server. The server owns the
> clock.

**How is proctoring enforced?**
> The browser reports tab switches and leaving fullscreen: two warnings, then
> auto-submit. It's honest to add that a determined cheater can bypass
> browser-side checks.

**Why is the AI not allowed to grade?**
> LLMs aren't deterministic and can be talked into things. Test cases are the
> ground truth; the AI only explains and asks a follow-up.

**How do you control AI cost?**
> Each call is logged in `ai_interactions`, and a daily budget per user
> (default 50) is counted from that ledger.

**What's the biggest risk in production?**
> The sandbox: a kernel exploit escapes containers. Mitigations are isolating
> the execution host, and gVisor or Firecracker for hostile users.

**What would you do first with more time?**
> Per-user rate limits on submissions (the sandbox is the most expensive
> resource), then CI, then a load test to replace estimates with real
> numbers.

**Monolith or microservices for a new startup?**
> A modular monolith first, with clean module boundaries, then split along
> those boundaries when a real need appears: scaling, isolation, or team
> size. This project shows both ends of that path.

---

## 18. Numbers to remember

| | |
|---|---|
| Services / containers | 8 / 19 |
| Databases | 7 (execution has none), on one Postgres server |
| Events | 5; dead-letter after 5 tries |
| Languages / question types | 5 / 3 (code, SQL, MCQ) |
| Accept a submission | ~25 ms |
| Sandbox run | 411 ms pooled vs 825 ms fresh |
| Sandbox limits | 256 MB, no swap, 64 processes, 10 s, 64 KB output, no network |
| Tokens | 15-min access, 14-day rotating refresh |
| Gateway limits | 20 req/s per IP (burst 40); 5 sign-ins/min |
| Grader retries | 3; reaper every 60 s |
| Foreign keys removed by the split | 19 of 25 |
| Tests | 168 (115 unit, 36 architecture, 17 sandbox attacks) + smoke test |
| Elo K | user 32 → 16 after 30 attempts; question 8 |
| AI budget | 50 calls per user per day |

---

## 19. Things NOT to say

- ❌ "Exactly-once delivery." ✅ "At-least-once plus idempotent consumers."
- ❌ "Microservices made it faster." ✅ "They gave isolation and independent
  scaling; a single request is actually a little slower."
- ❌ "It handles 10 million users." ✅ "These are estimates; I haven't load
  tested it, and here's where it would break first."
- ❌ "The AI grades the code." ✅ "Test cases grade; the AI explains."
- ❌ "Kafka would be better" (without a reason). ✅ Explain why RabbitMQ fits
  this message volume.
- ❌ Taking credit for team work. ✅ Be clear which parts were the team's
  version 1 and which parts you designed and built, and be ready to open any
  file and explain it.
