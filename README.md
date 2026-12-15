# CodeAssess

A technical interview preparation platform. Candidates practise against timed,
proctored question sets. Their code runs in a hardened container against hidden
test cases, and an LLM reviews the solution and asks a follow-up question. A
live room lets an interviewer and a candidate share one editor in real time.

The backend is **eight Python microservices** (FastAPI, each with its own
PostgreSQL database) behind an NGINX gateway, talking over HTTP and RabbitMQ
events. The frontend is React with Vite. The design goal throughout was to take
the hard parts seriously: running untrusted code safely, grading it
asynchronously without losing work, keeping the answer key unreachable, and
making sure no service can lose or invent an event.

It started as a modular monolith; how it was split, and what that cost, is in
[docs/16-microservices](docs/16-microservices.md).

Full engineering documentation is in [`docs/`](docs/).

---

## What it does

- **Question bank** across code, SQL and multiple choice, filterable by topic,
  type and difficulty. Question responses carry sample test cases only; hidden
  cases have no serialisable shape, so they cannot leak through a response model.
- **Sandboxed execution** for Python, JavaScript, C++, Java and Go, each run in
  a container with no network, no capabilities, a read-only root filesystem, a
  pid limit and a memory cap.
- **Asynchronous grading.** The API validates, inserts a `queued` row and
  returns `202`. Workers claim jobs and grade them out of band.
- **Timed tests** with server-enforced deadlines, autosaved drafts,
  browser-reported proctoring and per-topic scoring.
- **AI review.** Rubric-based feedback and a follow-up question on graded
  submissions. The model never sees the answer key and never decides the score.
- **Adaptive difficulty** through Elo ratings on both users and questions, so a
  question's real difficulty corrects itself from evidence.
- **Live interview rooms**: a shared Monaco editor over WebSockets with
  presence, chat, and the ability to run the shared document in the sandbox.

## How it fits together

```
                 Browser (React + Vite + Monaco)
                            │ REST + WebSocket, same URLs as ever
                            ▼
            NGINX gateway :8080  (routing, rate limits, request ids)
   ┌───────┬────────┬──────────┬───────────┬────────┬──────┬────────┐
   ▼       ▼        ▼          ▼           ▼        ▼      ▼        │
 auth  question  submission  assessment  rating    ai    room ◀─────┘ /ws
   │       │        │   │ HTTP                              │ HTTP
   │       │        │   ▼                                   ▼
   │       │        │  execution ──docker.sock──▶ sandbox containers
   │       │        │
   └───────┴────────┴──────────┴───────────┴────────┴──────┘
        each: own PostgreSQL database + login; events via RabbitMQ
```

| Service | Owns | Does |
| --- | --- | --- |
| auth | users, refresh tokens | sign-in; signs RS256 tokens every service verifies locally |
| question | questions, test cases | the bank; public views never include the answer key |
| submission | submissions, results | accepts answers (202) and grades them from a `SKIP LOCKED` queue |
| execution | nothing | runs code in the sandbox; the only service with the Docker socket |
| assessment | tests, items, violations | timed tests; the server owns the clock |
| rating | ratings, mastery | Elo for users and questions |
| ai | AI ledger | code review and hints; never in the scoring path |
| room | rooms, op log | live interview rooms over WebSocket |

A graded submission is announced as a `submission.graded` event, written
through a **transactional outbox** in the same transaction as the grade. The
rating, assessment and AI services consume it independently and idempotently.
If RabbitMQ is down, grading carries on and the events wait in the outbox.

More detail: [microservices](docs/16-microservices.md),
[ADR-0012](docs/adr/0012-split-into-microservices.md),
[async evaluation](docs/07-async-evaluation.md).

### Stack

| | |
| --- | --- |
| Services | Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic v2 |
| Database | PostgreSQL 16, one database per service; also the grading queue |
| Messaging | RabbitMQ 3.13 (topic exchange, quorum queues, dead-lettering) |
| Gateway | NGINX |
| Sandbox | Docker, with a dev-only `subprocess` fallback |
| Auth | Argon2id passwords, RS256 JWT access tokens, rotating refresh tokens |
| AI | Google Gemini or Ollama, behind a provider interface |
| Frontend | React 18, TypeScript, Vite, React Router, Monaco |
| Tooling | ruff, mypy (strict), pytest, structlog |

---

## Getting started

You need Docker 24+ with Compose, Python 3.11+ (for the key script, tests and
the smoke test), Node 20+, and about 6 GB of RAM free for the 19 containers.

```bash
python scripts/generate_keys.py                         # once: RS256 key pair
docker compose -f infra/docker-compose.yml up -d --build
make seed                                               # demo users + question bank
make smoke                                              # end-to-end check via the gateway

cd frontend && npm install && npm run dev               # http://localhost:5173
```

`make up` runs the first two lines. Then:

| | |
| --- | --- |
| Frontend | <http://localhost:5173> |
| Gateway (the only public entry point) | <http://localhost:8080> |
| A service's own API docs | <http://localhost:8001/docs> … `:8008/docs` |
| RabbitMQ management | <http://localhost:15672> (`codeassess` / `codeassess`) |

Seeded accounts:

| Role | Email | Password |
| --- | --- | --- |
| admin | `admin@codeassess.dev` | `admin-password-123` |
| interviewer | `interviewer@codeassess.dev` | `interviewer-pass-123` |
| student | `student@codeassess.dev` | `student-password-123` |

Code questions need the language images: `make images` pulls them once. On
Linux your user must be in the `docker` group.

### Common tasks

`make help` lists everything. The ones used most:

| | |
| --- | --- |
| `make up` / `make down` | Start or stop the whole system |
| `make ps` / `make logs` / `make log s=submission-grader` | What is running, and its logs |
| `make seed` / `make reseed` | Load or reload the demo data |
| `make smoke` | End-to-end test through the gateway |
| `make dev-install` | One `.venv` with every package installed editable |
| `make test` | Every service's unit tests |
| `make check` | Lint plus unit tests, which is what CI would run |
| `make doctor` | Diagnose a broken setup (keys, gateway, each service, dead letters) |
| `make reap` | Destroy sandbox containers left behind |

Scale a part on its own: `docker compose -f infra/docker-compose.yml up -d
--scale submission-grader=4`.

---

## Configuration

Every setting comes from the environment and is validated at import, so a
misconfigured service fails at boot. `.env.example` lists the shared ones;
compose sets the container-network values itself. The ones that matter:

| Variable | Default | Notes |
| --- | --- | --- |
| `ENVIRONMENT` | `local` | Outside local and test, a weak internal token and the insecure sandbox are refused |
| `JWT_PUBLIC_KEY_PATH` | `infra/keys/jwt_public.pem` | Every service: verifies tokens |
| `JWT_PRIVATE_KEY_PATH` | `infra/keys/jwt_private.pem` | Auth service only: signs tokens |
| `INTERNAL_SERVICE_TOKEN` | dev default | Guards `/internal/*`; 32+ random bytes outside local |
| `RABBITMQ_URL` | local broker | Event bus |
| `SANDBOX_BACKEND` | `docker` | Execution service. `subprocess` is dev-only |
| `SANDBOX_TIMEOUT_SECONDS` | `10` | Wall-clock cap per run |
| `SANDBOX_MEMORY_MB` | `256` | Swap is pinned to the same value |
| `SANDBOX_POOL_ENABLED` | `true` | Warm containers. Set `false` for genuinely adversarial users |
| `AI_PROVIDER` | `fake` in compose | `gemini`, `ollama` or `fake` |
| `AI_DAILY_BUDGET_PER_USER` | `50` | Counted from the AI service's ledger |

Database settings are per service: each defaults to its own database and login
(`codeassess_<service>`), which is why `POSTGRES_DB` is not in `.env.example`.

---

## API

Versioned under `/api/v1`. Each service serves its own interactive docs at
`/docs` on its own port, outside production.

| Area | Endpoints |
| --- | --- |
| Auth | `POST /auth/signup`, `/signin`, `/refresh`, `/signout`, `/signout-all`; `GET /auth/me` |
| Questions | `GET /questions`, `/questions/topics`, `/questions/{id}`; `POST`, `PATCH`, `DELETE` for admins |
| Submissions | `POST /submissions`, `GET /submissions`, `GET /submissions/{id}`, `POST /submissions/hint`, `GET /submissions/languages` |
| Sessions | `POST /sessions`, `GET /sessions/{id}`, `PUT /sessions/{id}/items/{item}/draft`, `POST /sessions/{id}/violations`, `POST /sessions/{id}/submit`, `GET /sessions/{id}/result` |
| Rooms | `POST /rooms`, `POST /rooms/join`, `GET /rooms/{id}/replay`, `POST /rooms/{id}/end`, `PUT /rooms/{id}/feedback`, `WS /ws/rooms/{id}` |
| Ratings | `GET /ratings/me` (rating and per-topic mastery) |
| Operational | `GET /health/live` (gateway); `GET /health/live`, `/health/ready` on each service's port |

All of it is served through the gateway at `:8080`, which routes each prefix to
the service that owns it. `/internal/*` routes exist for service-to-service
calls only and are never routed.

Conventions worth knowing before you write a client:

- **One error envelope, always.** Validation errors, `HTTPException`s and
  unhandled exceptions all serialise to `{ "error": { code, message, field },
  "request_id" }`, so clients never branch on which layer failed. The
  `request_id` is echoed in a response header and appears on every log line for
  that request.
- **`202`, not `200`, for submissions**, because the work has not happened yet.
  The response carries a `poll_url`.
- **`404`, not `403`, for someone else's resource**, since a `403` confirms the
  id is real.
- **`Idempotency-Key` on submissions**, so a retried POST returns the original
  instead of paying for a second sandbox run.
- **`limit + 1`, not `COUNT(*)`**, for listings, which report `has_more`.

Full reasoning: [04-api-design](docs/04-api-design.md).

---

## Security

Running code written by people you do not trust is structurally the same
situation as a remote code execution vulnerability, and the only thing
separating a code judge from one is the quality of the confinement. The sandbox
is therefore layered on the assumption that any single control will eventually
fail: no network, all capabilities dropped, `no-new-privileges`, a read-only
root filesystem, a bounded `noexec` tmpfs, a pid limit that stops fork bombs,
swap pinned equal to the memory limit, a non-root uid, rlimits, and an output
reader that keeps draining the pipe but stops storing after 64 KB.

Only the execution service can reach the Docker socket, and it holds no
database credentials. The most dangerous capability in the system sits in its
smallest service, and none of the services that hold user data can create a
container.

Elsewhere: Argon2id password hashing, 15-minute RS256 access tokens (only the
auth service holds the signing key) with 14-day rotating refresh tokens and
reuse detection, the JWT algorithm pinned at decode,
sign-in that does not leak whether an account exists, and an allow-list filter
on question payloads so a new field cannot become an answer leak by default.

Details and the threat model: [05-security](docs/05-security.md) and
[06-sandbox-deep-dive](docs/06-sandbox-deep-dive.md). The honest list of gaps,
including the execution service's Docker socket access and the shared-token
service identity, is in [15-limitations](docs/15-limitations.md) and
[16-microservices](docs/16-microservices.md).

---

## Tests

```bash
make dev-install          # once
make test                 # every service's unit tests, each in its own process
pytest                    # repo root: architecture rules across all services
make test-sandbox         # needs Docker: real attack cases against real containers
make smoke                # needs the stack up: end-to-end through the gateway
```

Each service has its own `tests/`. The repo-level `tests/test_architecture.py`
enforces the boundaries mechanically: no service imports another, no foreign
key crosses a database, every event has a producer and a consumer, every public
route is reachable through the gateway, and the grader's request matches the
execution service's contract. The subprocess-sandbox tests need POSIX and skip
on Windows.

More: [12-testing](docs/12-testing.md).

---

## Layout

```
libs/common/            shared kernel: config, logging, errors, JWT verification,
                        events, outbox/inbox, broker, worker loop, HTTP client
services/
  auth/                 each service: <name>_service/ (main.py, models.py,
  question/             service/api modules, worker.py), alembic/, tests/,
  submission/           pyproject.toml
  execution/
  assessment/
  rating/
  ai/
  room/
gateway/nginx.conf      routing, rate limits, request ids, /internal blocked
infra/                  docker-compose, service Dockerfile, Postgres init,
                        RabbitMQ config, JWT keys (generated, git-ignored)
scripts/                generate_keys.py, smoke_test.py
tests/                  architecture rules across all services
frontend/src/           api client, pages, hooks, components (unchanged by the split)
docs/                   engineering documentation and ADRs
```

---

## Documentation

[`docs/`](docs/) has the full set. The entry points:

| | |
| --- | --- |
| [00-project-overview](docs/00-project-overview.md) | What it does and the shape of the system |
| [16-microservices](docs/16-microservices.md) | **How the monolith was split**, step by step, and what it cost |
| [02-architecture](docs/02-architecture.md) | Components, flows, failure behaviour (pre-split design) |
| [06-sandbox-deep-dive](docs/06-sandbox-deep-dive.md) | Every sandbox control and the attack it blocks |
| [07-async-evaluation](docs/07-async-evaluation.md) | Queue semantics, idempotency, crash recovery |
| [13-deployment](docs/13-deployment.md) | Setup, configuration, troubleshooting |
| [14-bugs-found](docs/14-bugs-found.md) | Twelve real defects, with root causes and fixes |
| [15-limitations](docs/15-limitations.md) | What is missing and what to fix first |
| [adr/](docs/adr/) | Decision records, each naming the rejected alternatives |
