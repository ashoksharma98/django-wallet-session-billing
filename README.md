# Wallet-Based Per-Minute Session Billing

A Django REST backend for paid 1:1 consultations, such as a live chat or call with an astrologer. A user tops up a prepaid wallet, books a provider, and is charged **per minute** while the consultation runs. If the wallet can't pay for the next minute, the session **ends automatically**.

The focus areas are the session **state machine**, **wallet integrity**, **per-minute billing**, handling **insufficient balance**, **idempotency**, and **tests**.

**Stack:** Python 3.12 · Django 5.2 LTS · Django REST Framework 3.18 · PostgreSQL 16 (SQLite fallback) · uv · pytest

---

## Contents

1. [Quick start (Docker)](#1-quick-start-docker)
2. [Local setup (uv)](#2-local-setup-uv)
3. [Running the tests](#3-running-the-tests)
4. [Configuration](#4-configuration)
5. [Try it: a full session with curl](#5-try-it-a-full-session-with-curl)
6. [API reference](#6-api-reference)
7. [Session state diagram](#7-session-state-diagram)
8. [ER diagram](#8-er-diagram)
9. [Key implementation decisions](#9-key-implementation-decisions)
10. [Assumptions and interpretations](#10-assumptions-and-interpretations)
11. [Known limitations and future work](#11-known-limitations-and-future-work)
12. [Project structure](#12-project-structure)
13. [AI tools disclosure](#13-ai-tools-disclosure)

---

## 1. Quick start (Docker)

You only need Docker. This starts PostgreSQL 16 and the API, applies migrations, and serves on <http://localhost:8000/api/v1/>. A third container, `billing`, runs `bill_active_sessions` every 10 seconds, so a session whose balance runs out is ended by the system even if no client calls `/bill/`.

```bash
docker compose up --build
```

Run the test suite against PostgreSQL:

```bash
docker compose run --rm web pytest
```

The containers come with working development defaults. You don't need a `.env` file for Docker.

---

## 2. Local setup (uv)

Dependencies and the virtual environment are managed by [uv](https://docs.astral.sh/uv/). The versions are locked in `uv.lock`.

```bash
# 1. Install uv (once). Windows: powershell -c "irm https://astral.sh/uv/install.ps1 | iex"
curl -LsSf https://astral.sh/uv/install.sh | sh

# 2. Install Python 3.12 and all dependencies into .venv
uv sync

# 3. Create your local configuration
cp .env.example .env            # Windows: copy .env.example .env

# 4. Create the database and run the server
uv run python manage.py migrate
uv run python manage.py runserver
```

By default the app runs locally on **SQLite**. To use **PostgreSQL** locally, which is recommended (see [§9](#9-key-implementation-decisions)):

```bash
docker compose up -d db         # PostgreSQL on localhost:5432
# then in .env, uncomment:  DB_HOST=localhost
uv run python manage.py migrate
```

If PostgreSQL is already installed and listening on port 5432 on your machine, `localhost:5432` reaches that server instead of the container, and you'll see a misleading `password authentication failed` error. Stop the local server, or map the container to another port and set `DB_PORT` to match.

---

## 3. Running the tests

```bash
uv run pytest                                  # whole suite
uv run pytest tests/test_required_scenarios.py # only the six required scenarios
uv run ruff check . && uv run ruff format --check .   # lint and format check
```

The suite has **186 tests** and runs in about 25 seconds. Five of them are concurrency tests that need PostgreSQL; they're skipped automatically on SQLite (181 pass, 5 skipped). Time is controlled with [time-machine](https://github.com/adamchainz/time-machine), so no test sleeps. "Five minutes later" is a single `clock.shift(...)`.

### The six required scenarios

[`tests/test_required_scenarios.py`](tests/test_required_scenarios.py) contains one test per scenario from the assignment, numbered in the same order. Each runs end to end through the HTTP API.

| # | Scenario | Test | What it verifies |
|---|---|---|---|
| 1 | Insufficient balance | `test_1_user_with_less_than_five_minutes_of_balance_cannot_start` | ₹249.99 at ₹50/min is refused with 400 `insufficient_balance`. The state and balance don't change |
| 2 | Happy path | `test_2_happy_path_bills_two_minutes` | Recharge → create → accept → start → bill → end. Two minutes charged, ₹500 → ₹400 |
| 3 | Balance runs out | `test_3_session_ends_automatically_when_the_next_minute_cannot_be_paid` | The assignment's own example: ₹40 left at ₹50/min. The session ends, `ended_by=system`, reason `insufficient_balance`, and the wallet stays at ₹40 |
| 4 | Invalid transition | `test_4_ending_a_session_before_it_starts_returns_400` | Ending before start → 400 `invalid_transition` with a clear message |
| 5 | Duplicate recharge callback | `test_5_duplicate_success_callback_credits_the_wallet_once` | The same signed callback twice → credited once. The second response says `already_processed: true` |
| 6 | Duplicate billing | `test_6_billing_the_same_minute_twice_charges_once` | Billing twice within a minute → `minutes_charged` is 1, then 0 |

### Other test files

| File | Covers |
|---|---|
| `test_db_constraints.py` | The database rejects a negative balance, a double charge for a minute, a double credit for a recharge, malformed ledger rows, and a second active session. These tests bypass all application code |
| `test_state_machine.py` | Every transition in the table is allowed, and every one outside it is rejected (about 60 cases). Wrong parties are refused, and terminal states record who ended the session and why |
| `test_billing_math.py` | Rounding boundaries: exactly 1:00 is 1 minute, 1:00 plus 1µs is 2, 3:01 is 4 |
| `test_consultation_services.py` | The 5× start rule, the rate fixed at start, billing that runs late, shortfalls, recharge during a session, and the management command |
| `test_accounts_wallet_payments.py` | Signup is atomic, a debit can't overdraw, the balance always equals the ledger total, and callback idempotency |
| `test_api.py` | Auth (401), role gates (403), visibility (404), the callback signature, `is_busy`, rate changes, and the error format |
| `test_permissions.py` | The `IsUser` and `IsProvider` permission classes |
| `test_concurrency.py` | **PostgreSQL only.** 8 threads, released at the same moment, send the same callback or bill the same session. The wallet is credited once and each minute charged once. Racing starts (same user, or two users with one provider) let exactly one through, and racing signups with one username create one account. With the row locks removed, the callback and billing tests fail |

**CI:** [`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs ruff and the full suite against a real PostgreSQL 16 service on every push.

---

## 4. Configuration

All settings come from environment variables. [`.env.example`](.env.example) documents them. A local `.env` is loaded automatically, but real environment variables (Docker, CI) always take precedence.

| Variable | Purpose | Default |
|---|---|---|
| `DEBUG` | Django debug mode | `0` |
| `SECRET_KEY` | Django secret. **Required when `DEBUG=0`** | dev-only value in debug |
| `ALLOWED_HOSTS` | Comma-separated host names | `localhost,127.0.0.1` |
| `RECHARGE_WEBHOOK_SECRET` | HMAC key for recharge callbacks. **Required when `DEBUG=0`** | dev-only value in debug |
| `DB_HOST` | When set, use PostgreSQL. When unset, use SQLite | unset |
| `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | PostgreSQL connection | `5432`, `billing`, `billing`, (empty) |

With `DEBUG` off, the app **refuses to start** if a required secret is missing.

---

## 5. Try it: a full session with curl

These commands assume the Docker setup (`docker compose up`). The callback secret there is `docker-dev-webhook-secret`.

```bash
API=http://localhost:8000/api/v1

# 1. Sign up a provider (astrologer) at ₹50/min and a user. Each response includes a token.
curl -s -X POST $API/auth/register/ -H "Content-Type: application/json" \
  -d '{"username":"astro_ravi","password":"s3cret-pass-123","role":"PROVIDER","rate_per_minute":"50.00"}'
curl -s -X POST $API/auth/register/ -H "Content-Type: application/json" \
  -d '{"username":"seeker","password":"s3cret-pass-123","role":"USER"}'

PROVIDER_TOKEN=<token from the first response>
USER_TOKEN=<token from the second response>
PROVIDER_ID=<id from the first response>

# 2. Start a ₹500 recharge (it stays pending until the gateway calls back)
curl -s -X POST $API/recharges/ -H "Authorization: Token $USER_TOKEN" \
  -H "Content-Type: application/json" -d '{"amount":"500.00"}'
REFERENCE=<reference from the response>

# 3. Simulate the gateway: a signed callback (HMAC-SHA256 of the exact body)
BODY="{\"reference\":\"$REFERENCE\",\"status\":\"success\"}"
SIG=$(printf '%s' "$BODY" | openssl dgst -sha256 -hmac "docker-dev-webhook-secret" | sed 's/^.* //')
curl -s -X POST $API/recharges/callback/ -H "Content-Type: application/json" \
  -H "X-Signature: $SIG" -d "$BODY"
curl -s $API/wallet/ -H "Authorization: Token $USER_TOKEN"          # {"balance": "500.00"}

# 4. Book the provider; the provider accepts; the user starts (minute 1 is charged)
curl -s -X POST $API/sessions/ -H "Authorization: Token $USER_TOKEN" \
  -H "Content-Type: application/json" -d "{\"provider_id\":$PROVIDER_ID}"
SESSION=<id from the response>
curl -s -X POST $API/sessions/$SESSION/accept/ -H "Authorization: Token $PROVIDER_TOKEN"
curl -s -X POST $API/sessions/$SESSION/start/  -H "Authorization: Token $USER_TOKEN"

# 5. Bill periodically while the session runs (safe to call any number of times)
curl -s -X POST $API/sessions/$SESSION/bill/ -H "Authorization: Token $USER_TOKEN"

# 6. End: a final bill runs first, then the session completes
curl -s -X POST $API/sessions/$SESSION/end/ -H "Authorization: Token $USER_TOKEN"
```

Billing can also be run for every active session at once, which is how a cron job or scheduler would drive it. The Docker `billing` service already does this every 10 seconds; to run it once by hand:

```bash
docker compose run --rm web python manage.py bill_active_sessions
```

---

## 6. API reference

Every path is under `/api/v1/`. Requests and responses are JSON. Authentication is by token: `Authorization: Token <key>`.

### Conventions

- **Money** is a decimal string with 2 places (`"50.00"`), never a float.
- **Timestamps** are ISO-8601 in UTC. **Only the server's clock is used**: no endpoint accepts a timestamp, price or amount to charge.
- **Lists** are paginated: `?page=N` returns `{count, next, previous, results}`.
- **Limits:** a recharge is at most 100000.00, a provider rate at most 10000.00 per minute, and a wallet balance at most 9999999999.99.
- **Errors** always have the same shape:

```json
{"error": {"code": "invalid_transition", "message": "Cannot end a session that is 'assigned'."}}
```

| HTTP | `code` | When |
|---|---|---|
| 400 | `validation_error` | Invalid input. The only error that includes `details` (per field) |
| 400 | `parse_error` | The body isn't valid JSON |
| 400 | `invalid_transition` | The action isn't allowed in the session's current state |
| 400 | `insufficient_balance` | Starting with less than 5× the per-minute rate |
| 400 | `active_session_exists` | The user already has a session in progress |
| 400 | `provider_busy` | The provider is in another session |
| 400 | `wallet_limit_exceeded` | A credit would take the balance above 9999999999.99 |
| 401 | `not_authenticated` | Missing or invalid token |
| 403 | `not_allowed` | Wrong role, or the wrong party for this action |
| 403 | `invalid_signature` | Recharge callback with a missing or wrong signature |
| 404 | `not_found` | Doesn't exist, **or isn't visible to the caller**. Unknown URLs (including a missing trailing slash) also get this JSON 404 |
| 405 | `method_not_allowed` | Wrong HTTP method for the endpoint |
| 415 | `unsupported_media_type` | Body isn't `application/json` |
| 500 | `server_error` | Unexpected failure (no internals are exposed) |

### Endpoints

| Method | Path | Who | Purpose |
|---|---|---|---|
| POST | `/auth/register/` | anyone | Sign up as `USER` or `PROVIDER` (a provider must send `rate_per_minute`). Returns a token |
| POST | `/auth/login/` | anyone | `{username, password}` → `{token}` |
| GET | `/providers/` | USER | Providers with `rate_per_minute` and `is_busy` |
| PATCH | `/providers/me/` | PROVIDER | Update your rate. **Affects future sessions only** |
| GET | `/wallet/` | USER | `{balance}` |
| POST | `/recharges/` | USER | `{amount}` → `{reference, amount, status: "pending"}` |
| POST | `/recharges/callback/` | gateway (HMAC) | `{reference, status: "success" \| "failed"}`. No token; header `X-Signature` |
| POST | `/sessions/` | USER | Create a session, optionally with `{provider_id}` (then it is `assigned`) |
| GET | `/sessions/` | USER / PROVIDER | Your own sessions only |
| GET | `/sessions/{id}/` | participant | Session detail |
| POST | `/sessions/{id}/assign/` | owner | `{provider_id}`: `unassigned` → `assigned` |
| POST | `/sessions/{id}/accept/` | assigned provider | `assigned` → `accepted_by_provider` |
| POST | `/sessions/{id}/reject/` | assigned provider | `assigned` → `cancelled` |
| POST | `/sessions/{id}/cancel/` | owner | Before start → `cancelled` |
| POST | `/sessions/{id}/start/` | owner | → `in_progress`. Checks the 5× minimum, copies the rate, charges minute 1 |
| POST | `/sessions/{id}/end/` | owner or assigned provider | → `completed`, after a final bill. `ended_by` comes from the caller's token |
| POST | `/sessions/{id}/bill/` | participant | Charges the minutes due now. Returns `{minutes_charged, session}` |

*Owner* means the session's user. *Participant* means the session's user or its assigned provider. Anyone else gets **404**.

### Session representation

```json
{
  "id": 7, "status": "in_progress", "user": 3,
  "provider": {"id": 5, "username": "astro_ravi"},
  "rate_per_minute": "50.00",
  "started_at": "2026-12-14T10:00:00Z", "ended_at": null,
  "billed_minutes": 2, "billed_amount": "100.00", "actual_seconds": null,
  "ended_by": null, "end_reason": null,
  "paid_until": "2026-12-14T10:02:00Z", "next_minute_affordable": true,
  "created_at": "2026-12-14T09:55:00Z"
}
```

- `rate_per_minute`: copied from the provider at start and fixed from then on.
- `paid_until`, `next_minute_affordable`: calculated, and only set while `in_progress`. A client can warn the user ("1 minute left, recharge to continue"), and a call server could cut the line at `paid_until`. The user's balance itself is never shown to the provider.
- `ended_by`: `user`, `provider` or `system`.
- `end_reason`: `user_ended`, `provider_ended`, `insufficient_balance`, `user_cancelled` or `provider_rejected`.

---

## 7. Session state diagram

```mermaid
stateDiagram-v2
    direction TB

    [*] --> unassigned : create (USER)

    unassigned --> assigned : assign (owner)
    unassigned --> cancelled : cancel (owner)

    assigned --> accepted_by_provider : accept (assigned provider)
    assigned --> cancelled : reject (assigned provider)
    assigned --> cancelled : cancel (owner)

    accepted_by_provider --> in_progress : start (owner), balance >= 5x rate
    accepted_by_provider --> cancelled : cancel (owner)

    in_progress --> in_progress : bill, charge minutes due
    in_progress --> completed : end (owner)
    in_progress --> completed : end (assigned provider)
    in_progress --> completed : system end, next minute unaffordable

    completed --> [*]
    cancelled --> [*]
```

- **Any arrow not drawn is invalid** and returns 400 `invalid_transition`. A request by the wrong party returns 403.
- `completed` and `cancelled` are terminal. A session is never reopened.
- An `in_progress` session can't be *cancelled*, only *ended*, so the time used is always billed.
- The whole table lives in one place: [`consultations/state_machine.py`](consultations/state_machine.py).

---

## 8. ER diagram

```mermaid
erDiagram
    USER ||--o| WALLET : "owns (USER role)"
    USER ||--o| PROVIDER_PROFILE : "has (PROVIDER role)"
    USER ||--o{ RECHARGE_TRANSACTION : initiates
    USER ||--o{ CONSULTATION_SESSION : books
    PROVIDER_PROFILE |o--o{ CONSULTATION_SESSION : serves
    WALLET ||--o{ WALLET_TRANSACTION : "ledger of"
    RECHARGE_TRANSACTION |o--o| WALLET_TRANSACTION : "credited by"
    CONSULTATION_SESSION |o--o{ WALLET_TRANSACTION : "billed by"

    USER {
        bigint id PK
        string username UK
        string role "USER | PROVIDER"
    }

    PROVIDER_PROFILE {
        bigint user_id PK,FK "one per PROVIDER"
        decimal rate_per_minute "CHECK > 0"
    }

    WALLET {
        bigint id PK
        bigint user_id FK,UK "one per USER"
        decimal balance "CHECK >= 0"
        datetime updated_at
    }

    RECHARGE_TRANSACTION {
        bigint id PK
        bigint user_id FK
        decimal amount "CHECK > 0"
        uuid reference UK "server-generated"
        string status "pending | success | failed"
        datetime created_at
        datetime updated_at
    }

    CONSULTATION_SESSION {
        bigint id PK
        bigint user_id FK
        bigint provider_id FK "nullable until assigned"
        string status
        decimal rate_per_minute "copied at start"
        datetime started_at
        datetime ended_at
        int billed_minutes
        int actual_seconds "set at end"
        string ended_by
        string end_reason
        datetime created_at
    }

    WALLET_TRANSACTION {
        bigint id PK
        bigint wallet_id FK
        string type "credit | debit"
        decimal amount "CHECK > 0"
        bigint session_id FK "debits only"
        int minute_number "debits only, from 1"
        bigint recharge_id FK,UK "credits only"
        datetime created_at
    }
```

### Database constraints

| Table | Constraint | Guarantees |
|---|---|---|
| `wallet` | `CHECK (balance >= 0)` | The balance can never go negative |
| `wallet_transaction` | `UNIQUE (session, minute_number) WHERE type = 'debit'` | A minute can never be charged twice |
| `wallet_transaction` | `UNIQUE (recharge)` | A recharge can credit the wallet at most once |
| `wallet_transaction` | `CHECK` on the row's shape | A debit has a session and a minute ≥ 1; a credit has a recharge, and nothing else |
| `consultation_session` | `UNIQUE (user) WHERE status = 'in_progress'` | One active session per user |
| `consultation_session` | `UNIQUE (provider) WHERE status = 'in_progress'` | One active session per provider |
| all money fields | `CHECK (amount > 0)` / `(rate > 0)` | No zero or negative amounts |

Every foreign key from a financial record uses `on_delete=PROTECT`, so money history is never removed by a cascading delete.

---

## 9. Key implementation decisions

### State transitions
- **An explicit transition table** (`action → allowed source states, target state, allowed parties`) instead of a library. It is short, easy to review and easy to test exhaustively: the tests generate every valid and invalid combination from the table itself.
- **Three kinds of rejection, three status codes.** A wrong *role* is stopped by DRF permission classes (`IsUser`, `IsProvider`) → 403. Someone who isn't part of *this session* gets 404, so other people's sessions aren't revealed. A valid participant whose action isn't allowed in the current state gets 400 `invalid_transition`, as the assignment requires.

### Wallet and money
- **Money is `Decimal(12, 2)`**, never float. Billing only multiplies a rate by whole minutes, so the arithmetic stays exact.
- **A stored balance plus an append-only ledger.** `Wallet.balance` allows fast checks. Every change is also a `WalletTransaction` row, written in the same database transaction: a credit per successful recharge, a debit per billed minute. The balance always equals the ledger total, and a test checks this.
- **Recharges are payment records, separate from the ledger.** A `RechargeTransaction` is an *attempt* with a changing status. The ledger records only money that actually moved, and its rows are never changed.
- **Only one place changes a balance:** `wallet/services.py`. Both functions lock the wallet row, and `debit()` refuses to overdraw.
- **The database is the final guarantee.** Every money rule is backed by a constraint (see §8), so even a bug or a race can't produce a negative balance or a double charge.

### Per-minute billing
- **Billed in advance, rounded up.** A minute is charged the moment it begins, and minute 1 is charged at start. One formula serves both periodic billing and the final bill: `minutes_due = max(1, ceil(elapsed / 60s))`. Ending at exactly 3:00 bills 3 minutes; 3:01 bills 4. A minute is never given before it has been paid for.
- **Each minute is a numbered ledger row** (`session`, `minute_number`). Billing charges `billed_minutes + 1 … minutes_due`, so calling it again in the same minute charges nothing. The unique constraint makes a double charge impossible even under concurrency.
- **The rate is copied onto the session at start** from the provider's profile. Later rate changes don't affect a running session. The client never sends a price.
- **One billing function, several triggers.** `bill_session()` is used by `POST /sessions/{id}/bill/`, by the end action (as a final bill), and by the `bill_active_sessions` management command. Billing is synchronous, as the assignment allows.
- **The billing arithmetic is a set of pure functions** ([`consultations/billing.py`](consultations/billing.py)), with no database or clock, so the rounding rules are unit-tested directly.

### Insufficient balance
- **Start requires at least 5× the rate.** It is checked against the locked wallet, and the start fails cleanly with no state change and no charge.
- **During a session, billing stops at the first minute the wallet can't cover.** The system ends the session: `completed`, `ended_by=system`, `end_reason=insufficient_balance`. That minute is not charged, so the wallet never goes negative.
- **Late billing is handled.** If nobody bills for a while, a later bill charges the missed minutes **in order while the balance allows**, then ends the session. `actual_seconds` (real talk time) is stored next to `billed_minutes` (paid time), so any unpaid gap is visible and auditable instead of hidden.
- **A recharge during a session just works.** Billing reads the balance when it charges, so a confirmed recharge lets the session continue. A recharge after the session has ended never reopens it.

### Idempotency
- **Recharge callback:** lock the recharge row, then act only if it is still `pending`. Repeats, and conflicting statuses after settlement, return **200** with `already_processed: true`. A non-2xx response would make a real gateway keep retrying.
- **Callback authenticity:** an HMAC-SHA256 signature of the **raw body**, checked before parsing and compared in constant time. The signature proves who sent the callback; the `pending` check stops duplicates. Both are needed.
- **Billing:** idempotent by design (see above), with the unique `(session, minute_number)` constraint as backup.

### Concurrency
- **Row locks (`SELECT … FOR UPDATE`) in a fixed order:** session first, wallet last; or recharge, then wallet. Because the wallet is always locked last, two operations can never deadlock waiting on each other.
- **Two simultaneous "start" requests** lock different rows, so partial unique constraints catch the race. The resulting error is returned as the same clear 400 (`active_session_exists` / `provider_busy`).
- **PostgreSQL is the target database.** SQLite ignores `SELECT … FOR UPDATE`, so the locking is only fully exercised on PostgreSQL (Docker, and CI). `test_concurrency.py` proves it: without the locks, simultaneous requests fail; with them, they run one after another and charge or credit exactly once.

### Architecture
- **Thin views, service functions, models with constraints.** Views validate input and call exactly one service function. Services hold the business rules, transactions and locks. Models hold data and database constraints, with no logic in `save()` and no signals.
- **Function-based services** rather than service classes: each operation is stateless and is one transaction, so a class would only add ceremony.
- **The server's clock only.** The code reads `timezone.now()` once per operation, and tests control it with time-machine. No endpoint accepts a time from the client.
- **Token authentication** (DRF `TokenAuthentication`) and a lean, JSON-only setup: no admin, sessions or browsable API, since the UI and admin panel are out of scope.

---

## 10. Assumptions and interpretations

Where the assignment was open to interpretation, these are the readings taken:

| Topic | Interpretation |
|---|---|
| "Assign session" | The **user** picks the provider (as on consultation platforms). Creating a session with a `provider_id` assigns it in the same transaction, so the `unassigned` state still exists |
| "A wallet for each user" | Read as **USER-role accounts**. Providers have a profile with their rate; provider earnings are out of scope |
| Minimum balance | The 5× rule is checked **at start**, not at creation. Creating a session costs nothing, and the balance can change in between |
| "1:1 consultation" | Besides one active session per **user** (required), a **provider** can also be in only one active session. Otherwise two users would pay for the same time. Users can see `is_busy` before choosing |
| Cancellation paths | The user can cancel before start, and the provider can reject an assigned session. Both lead to `cancelled`, with who and why recorded. An `in_progress` session can only be ended, not cancelled |
| Provider signup | Providers self-register with a rate, to keep the project self-contained. A real platform would onboard and verify astrologers |

---

## 11. Known limitations and future work

- **Billing is driven by a polling loop.** In Docker, the `billing` service calls the management command every 10 seconds; elsewhere, billing runs when the endpoint or command is called. In production, a real scheduler (Celery beat, cron) would call `bill_session()` at each minute boundary, and the chat or call server would end the call at `paid_until` itself.
- **Partial minute on provider end.** Because billing rounds up, a provider who ends at 1:01 still earns minute 2. A production system could refund the unused part of the minute when the provider ends the session.
- **Timeouts** (a provider never accepts, a user never starts) need a scheduler and aren't implemented.
- **Auth tokens don't expire** (DRF's built-in tokens). Production would add expiry or switch to JWT.
- **`runserver`** is used in Docker for development. Production would use a WSGI server such as gunicorn.
- **Provider onboarding:** an "incomplete profile" flow (verification before listing) would be a natural next step.

---

## 12. Project structure

```
├── config/                    Django settings (environment-driven) and root URLs
├── common/exceptions.py       Domain errors + the single DRF exception handler
├── accounts/                  User (role), ProviderProfile, signup/login, role permissions
├── wallet/                    Wallet + WalletTransaction ledger; credit()/debit()
├── payments/                  RechargeTransaction, HMAC signing, idempotent callback
├── consultations/
│   ├── models.py              ConsultationSession
│   ├── state_machine.py       Transition table + check()/apply()
│   ├── billing.py             Pure billing arithmetic
│   ├── services.py            Lifecycle + billing (transactions, locks)
│   ├── views.py               SessionViewSet: one action per transition
│   └── management/commands/bill_active_sessions.py
├── tests/                     pytest suite (see §3)
├── Dockerfile, docker-compose.yml
├── pyproject.toml, uv.lock    Dependencies (uv) and tool configuration (ruff, pytest)
└── .github/workflows/ci.yml   Lint + tests on PostgreSQL
```

---

## 13. AI tools disclosure

As the assignment permits, I used **Claude** (Anthropic's AI assistant, through Claude Code) while building this project. I used it to:

- break the requirements into modules and list open questions,
- compare design options and their trade-offs for each major decision (billing model, idempotency, locking, schema and API shape),
- draft code, tests and this README, which I then reviewed and refined.

I made every design decision myself after discussing the alternatives. I reviewed all the code and can explain any part of it and the reasoning behind it.
