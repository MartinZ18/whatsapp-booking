# WhatsApp booking

A booking service designed for small clinics and practices, or any business that books fixed slots
(winery visits, for example). It is a personal project and has no real customers. A customer books a
slot over WhatsApp, pays a deposit through MercadoPago, and gets a reminder 24 hours before the
appointment. A FastAPI + Postgres API owns all state and every hard case (races, duplicate or late
payment webhooks, rescheduling); n8n only handles the channel side (WhatsApp in and out, an LLM
assistant, reminder and notification crons) and never writes state itself.

## Architecture

```mermaid
flowchart LR
    Customer([Customer]) <-->|messages| WA["WhatsApp - Meta Cloud API"]
    WA -->|inbound| Assistant

    subgraph n8n
        Assistant["Assistant workflow - LLM with HTTP tools"]
        Reminders["Reminders cron - every 5 min"]
        Notifier["Notifier - every 1 min"]
        Expire["Expire holds - every 2 min"]
    end

    Assistant -->|"availability, book, /me/reservations (assistant key + X-Customer-Phone)"| API
    Reminders -->|"POST /reminders/claim, then /sent"| API
    Notifier -->|"POST /outbox/claim, then /sent"| API
    Expire -->|"POST /internal/expire-holds"| API
    Assistant -->|replies| WA
    Reminders -->|templates| WA
    Notifier -->|templates| WA

    API["FastAPI booking API"] <-->|plain SQL| DB[("Postgres 16")]
    API -->|"create preference"| MP["MercadoPago"]
    MP -->|"POST /webhooks/mercadopago"| API
    API -->|"GET /v1/payments/id, re-fetch"| MP
    Customer -->|pays deposit| MP
```

The booking API exposes availability, holds and reservations, the MercadoPago webhook, and the
claim/ack endpoints n8n polls (`app/routes.py`, `app/webhooks.py`, `app/delivery.py`). Payment
confirmation queues an outbox message; the notifier workflow claims it and sends the WhatsApp template.

## Design decisions

- **No double booking, enforced by the database.** A partial unique index allows one live reservation
  per resource and slot, so concurrent requests cannot both win; the loser gets `409 slot_taken` (F1).
  `migrations/001_booking_core.sql`, `app/reservations.py`.
- **Webhooks are never trusted.** The notification body is ignored: the payment is re-fetched from
  MercadoPago by id, `x-signature` is verified (HMAC-SHA256), and the `payments.mp_payment_id` UNIQUE key
  makes redelivery idempotent (F3, F4). `app/webhooks.py`, `app/mercadopago.py`, `migrations/003_payments.sql`.
- **Late payments reconcile instead of vanishing.** An approved payment after the hold expired confirms
  the booking if the slot is still free; otherwise the reservation becomes `payment_orphaned`, is flagged
  for a manual refund, and the customer is notified (F2). `app/payments.py`.
- **Claims use `FOR UPDATE SKIP LOCKED` plus a lease token.** Overlapping reminder or notification runs
  never claim the same item, and only the holder of the current token can mark it sent (F12).
  `app/delivery.py`.
- **The assistant is untrusted.** Its text is attacker-controlled, so the customer identity comes only from
  a fixed `X-Customer-Phone` header set by n8n, the assistant uses its own scoped key limited to an exact
  method and route allow-list (403 otherwise), and foreign reservations answer 404 like missing ones
  (F23). `app/main.py`, `app/routes.py`; threat model in [n8n/README.md](n8n/README.md#threat-model).
- **No clinical data stored.** The schema has no free-text clinical field and message text is not
  persisted (F17).

## Run locally

Prerequisites: Docker and, for the tests, Python 3.13.

```bash
cp .env.example .env        # then edit the keys; never commit .env
docker compose up --build   # postgres, api (127.0.0.1:8000 only), n8n (:5678)
curl http://localhost:8000/health
# {"status":"ok","database":"up"}
```

Migrations run on API startup and seed a demo resource and two services. To load the n8n workflows,
create the credentials and activate them, follow [n8n/README.md](n8n/README.md#import). Without Meta and
MercadoPago accounts the API still works: call it directly with the `X-API-Key` header.

## Environment variables

Read by `app/settings.py`; `docker-compose.yml` forwards the ones marked "compose".

| Variable | Required in prod | Default | Purpose |
|----------|------------------|---------|---------|
| `DATABASE_URL` | yes | none (compose points it at the postgres service) | Postgres connection string |
| `API_KEY` | yes | none (compose requires it) | Operator key for `X-API-Key`; non-blank, no surrounding whitespace; the app refuses to start with empty or `change-me` |
| `ASSISTANT_API_KEY` | yes | empty, assistant disabled | Scoped key for the n8n assistant; must differ from `API_KEY` |
| `APP_ENV` | yes (`prod`) | `dev` | `dev`, `test` or `prod`; `prod` enforces the required MercadoPago settings; `test` enables a clock endpoint, never use in production |
| `BUSINESS_TZ` | no | `America/Argentina/Mendoza` | Business timezone (compose) |
| `SLOT_MINUTES` | no | `30` | Slot grid size (compose) |
| `OPENING_TIME`, `CLOSING_TIME` | no | `09:00`, `18:00` | Business hours (compose) |
| `WORKDAYS` | no | `mon,tue,wed,thu,fri` | Days that take bookings (compose) |
| `RATE_LIMIT_MESSAGES` / `RATE_LIMIT_MESSAGES_WINDOW_SECONDS` | no | `20` / `600` | Per-number inbound messages allowed before the LLM runs. n8n must call `POST /me/messages` (assistant key + `X-Customer-Phone`) first; `429` + `Retry-After` means reply "please wait" and skip the model |
| `RATE_LIMIT_HOLDS` / `RATE_LIMIT_HOLDS_WINDOW_SECONDS` | no | `10` / `3600` | Per-number temporary holds (`POST /reservations`) and fresh payment links, which share the budget because each one creates a MercadoPago preference; over the limit answers `429` and creates nothing. Counters are in memory: run one API worker |
| `HOLD_MINUTES` | no | `15` | How long a pending reservation holds its slot (compose) |
| `REMINDER_LEASE_MINUTES` | no | `10` | Lease on a claimed reminder |
| `OUTBOX_LEASE_MINUTES` | no | `5` | Lease on a claimed outbox message |
| `DEPOSIT_AMOUNT`, `DEPOSIT_CURRENCY` | no | `5000`, `ARS` | Deposit charged per reservation (compose) |
| `MP_ACCESS_TOKEN` | yes, except `APP_ENV=test` | empty | MercadoPago access token; startup fails if blank or space-padded (any placeholder works for a local demo) |
| `MP_WEBHOOK_SECRET` | yes, except `APP_ENV=test` | empty | Webhook signature secret; signatures are always enforced and startup fails if it is blank or space-padded |
| `MP_API_BASE` | no | `https://api.mercadopago.com` | MercadoPago API base URL (compose) |
| `MP_TIMEOUT_SECONDS` | no | `5` | Seconds to wait for MercadoPago before answering 503 |
| `PUBLIC_BASE_URL` | yes, set explicitly | `http://localhost:8000` | Public API URL used as the MercadoPago `notification_url` (compose) |
| `WHATSAPP_PHONE_NUMBER_ID` | n/a (n8n) | empty | Sender number id read by the n8n workflows (compose, n8n service) |
| `N8N_WEBHOOK_URL` | n/a (n8n) | `http://localhost:5678/` | Public URL n8n advertises for its webhooks (compose, n8n service) |

## Tests

```bash
python -m pytest
```

Needs Docker (Testcontainers starts Postgres 16) and the dev dependencies
(`pip install -r requirements-dev.txt`). The suite is end to end: the real app runs under uvicorn
against real Postgres, with a fake MercadoPago HTTP server. Every test is tagged with the failure
modes (F1 to F23) it covers. After a run, `reports/e2e-report.md` lists the commit, a coverage
table per failure mode (a mode without tests shows `NOT COVERED`) and every test result;
`reports/e2e-junit.xml` has the JUnit output.

### Architecture checks

```bash
lint-imports
```

The `.importlinter` contract fails if the domain modules (`reservations`, `payments`, `slots`,
`errors`, `payment_gateway`, `repositories`) import, directly or through another module,
FastAPI, Starlette, psycopg or the adapters (`mercadopago`, the `*_store` modules, `routes`,
`webhooks`, `main`, `db`).

## Status and limitations

- The n8n workflows are validated (JSON parses, `validate_workflow` reports no errors) but have never run
  live: there are no Meta, Groq or MercadoPago accounts yet.
- Known security gaps, each one an `xfail(strict)` test in `tests/security/`: n8n shares the Docker network with
  Postgres, failed n8n executions keep the message text, the text-only notice skips the message limit,
  baseline response headers are missing, 422 bodies echo the rejected input, and containers are not hardened.
- No automatic refunds in v1. Cancelled-after-payment, orphaned and mismatched payments are only flagged
  for a person to refund.
- Delivery of reminders and notifications is at-least-once: a run that outlives its lease can send twice.
- Out of scope for v1: admin panel, Google Calendar sync, deployment.
