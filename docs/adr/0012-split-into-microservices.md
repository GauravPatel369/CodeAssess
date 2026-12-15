# ADR-0012: Split the modular monolith into microservices

Status: Accepted
Date: 2026-12-14

## Context

CodeAssess was a modular monolith: one FastAPI process, one worker process and
one PostgreSQL database, with modules for auth, questions, submissions,
sessions, rooms, ratings and AI. It worked, and the architecture document
argued that it was the right shape for its size.

The decision to split it was taken to build and demonstrate the patterns a
service-oriented system needs: database-per-service, asynchronous events with
delivery guarantees, a gateway, and failure isolation. It was not forced by
load or team size. That matters for reading the rest of this record honestly:
several of the costs below would normally argue *against* this move at this
scale.

Some forces were real all the same:

- **The sandbox's blast radius.** The worker process that graded code held the
  Docker socket (root-equivalent on the host) and also held database
  credentials for every table, including password hashes. Compromising that
  one process gave an attacker both.
- **Uneven load.** Grading is CPU-heavy and bursty; browsing and sign-in are
  light. In the monolith the worker could only be scaled as one unit, even
  though grading was the only part that needed more capacity.
- **An optional feature could hurt a required one.** AI review ran inside the
  grading worker, after the grade, so a slow LLM held a grading slot.

## Options considered

### A. Stay a modular monolith

Keep one deployable; enforce module boundaries with import rules.

- Pros: simplest to run (3 containers), strongly consistent, one transaction
  can span everything, easiest to debug.
- Cons: none of the forces above are addressed; the sandbox worker still holds
  every credential.

### B. Separate services, one shared database

Split the code into services but keep one Postgres schema they all use.

- Pros: easy migration; joins and foreign keys still work.
- Cons: the worst of both. Services are coupled through the schema, so any
  table change needs every service to deploy together, and any service can
  still read password hashes. This is a distributed monolith.

### C. Database per service, synchronous HTTP between them

Each service owns its tables; services call each other's APIs for everything.

- Pros: real data ownership; simple request/response mental model.
- Cons: long synchronous chains (grade → rating → auth) mean one slow or down
  service fails requests elsewhere; there is still a dual-write problem for
  "update my data and tell the others".

### D. Database per service, HTTP for queries, events for facts (chosen)

Each service owns its data. A synchronous call is used only when the caller
needs the answer to proceed; everything that announces a change is an event on
RabbitMQ, written through a transactional outbox and consumed idempotently.

- Pros: failure isolation (section 5 of doc 16); the grading path does not
  depend on ratings, AI or the broker being up; new consumers can be added
  without changing producers.
- Cons: eventual consistency; more moving parts; the operational cost below.

### E. As D, but grading jobs go through the broker too

Replace the `SKIP LOCKED` submissions queue with a RabbitMQ work queue.

- Rejected. The grading queue is internal to one service, so there is no dual
  write for a broker to solve, and moving it would reintroduce exactly the
  "row committed, job never enqueued" gap that ADR-0011 removed. The broker
  carries facts between services, not work inside one.

## Decision

Option D, with eight services: auth, question, submission, execution,
assessment, rating, ai and room. Supporting choices:

- **RS256 tokens**, verified locally by every service with the public key;
  only auth holds the private key. No per-request call to auth.
- **Transactional outbox + inbox** in the shared library, so every event is
  published at least once and processed effectively once.
- **Execution as its own stateless service**, the only container with the
  Docker socket and with no database credentials at all.
- **Snapshots and replicated read-only copies** (question snapshot in a test,
  ratings in auth and question, AI review in submission) instead of
  cross-service joins, each with a single owner and an ordering guard.
- **NGINX gateway** that keeps every public URL unchanged.

## Consequences

### What this makes easy

- Scaling grading alone: `--scale submission-grader=N`.
- Losing AI, ratings or the broker without losing grading.
- Adding a consumer of grades (a leaderboard, analytics) with no change to the
  submission service.
- Reasoning about the sandbox: the one process that can create containers has
  no database credentials, and the processes that hold user data cannot create
  containers.

### What this makes hard

- Anything that must be atomic across services. Finalising a test became a
  retried, idempotent saga (doc 16, step 8) instead of one transaction.
- Reading after writing across services: a new rating appears on the profile a
  moment after the grade, not with it.
- Running it: 19 containers locally, against 3 before.
- Debugging: a request crosses up to four processes; `X-Request-ID` makes it
  traceable, but there is no distributed tracing yet.

### What we will have to revisit

- A data migration path from an existing monolith database (not written).
- Account deletion across services (a `user.deleted` event).
- Shared-token service identity, to be replaced by mTLS or a mesh.
- In-process room fan-out, which pins each room to one replica.
