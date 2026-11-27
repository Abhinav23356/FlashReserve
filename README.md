# FlashReserve: one-day backend demo

FlashReserve is a small learning project for understanding common booking-backend techniques. It demonstrates one flow: **create an event → browse seats → reserve one seat → confirm a booking**. An event stores its venue name and city directly, and its seats use simple labels such as `R1-1`; the fuller venue/section schema from the first migration is kept only as legacy data. This is intentionally a local demo, not a production ticketing system.

## Run it

Needs Python 3.12+, Docker Compose, and a few minutes for the containers to become healthy.

```bash
cp .env.example .env
docker compose up --build
docker compose exec api alembic upgrade head
```

Open [http://localhost:8000/docs](http://localhost:8000/docs). The metrics endpoint is `/metrics`. Run the tests with `pip install -e '.[dev]' && pytest`.

The demo routes are `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `POST /api/v1/admin/events`, `GET /api/v1/events`, `GET /api/v1/events/{id}`, `GET /api/v1/events/{id}/seats`, `POST /api/v1/reservations`, and `POST /api/v1/bookings`. Admin event creation publishes immediately to keep the workflow short.

For local admin access, register a user, then promote that account in the development database:

```bash
docker compose exec db psql -U flashreserve -d flashreserve -c "UPDATE users SET role='ADMIN' WHERE email='you@example.com'"
```

These Compose credentials are for local development only. `JWT_SECRET_KEY` must be replaced before setting `APP_ENV=production`.

## Read the code in this order

1. [app/models/__init__.py](/Users/gireeshkumar/Documents/ChatGPT/FlashServe/app/models/__init__.py) — the small domain schema and important indexes.
2. [app/main.py](/Users/gireeshkumar/Documents/ChatGPT/FlashServe/app/main.py) — request models, auth, event endpoints, reservation transaction, idempotency, and observability hooks.
3. [app/core/security.py](/Users/gireeshkumar/Documents/ChatGPT/FlashServe/app/core/security.py) — Argon2 and short-lived JWT access tokens.
4. [app/core/infra.py](/Users/gireeshkumar/Documents/ChatGPT/FlashServe/app/core/infra.py) — Redis cache and rate-limit helpers.
5. [app/worker.py](/Users/gireeshkumar/Documents/ChatGPT/FlashServe/app/worker.py) — one Celery task consuming booking messages.
6. [tests/test_app.py](/Users/gireeshkumar/Documents/ChatGPT/FlashServe/tests/test_app.py) — the end-to-end flow using a temporary SQLite database.

## Checklist coverage

| Topic | Demo mechanism |
|---|---|
| API development | Versioned FastAPI routes with Pydantic validation and a common error shape |
| Database indexes | Event browse, event-city, and seat-availability indexes |
| Transactions | Lock an event-seat row with PostgreSQL `SELECT FOR UPDATE`; write seat, reservation, and response together |
| Idempotency keys | Unique `(user, scope, key)` record plus request hash and saved response |
| Connection pooling | SQLAlchemy pool size, overflow, timeout, recycle, and pre-ping settings |
| Caching | Redis cache-aside for event search with TTL and update invalidation; database remains authoritative |
| Message queues | RabbitMQ/Celery consumer records each booking message once in PostgreSQL |
| Rate limiting | Redis fixed-window limits on registration, login, event search, and reservations |
| Authentication | Argon2 password hashes, JWT access token, USER/ADMIN roles |
| Pagination | Validated limit/offset with total and next-page metadata |
| Timeouts and retries | Short Redis and broker connection timeouts; bounded Celery publish retry and transient database-task retry |
| Logs | JSON structured logs include a request ID and booking lifecycle events |
| Metrics | Prometheus request count and latency at `/metrics` |
| Traces | FastAPI OpenTelemetry spans printed to the console during local development |

## Demo limits

- A reservation covers one seat. Expired locks are released when the next request tries to reserve that seat; there is no scheduled expiry worker.
- This demo has no reservation cancellation or booking-history endpoint.
- The worker records that a booking message was processed. It does not send email or generate a ticket.
- The booking message is published after the database commit. This small demo has no transactional outbox, so a broker outage can lose the notification event while leaving the booking committed.
- Redis rate limiting fails open when Redis is unavailable. Event cache failures also fall back to PostgreSQL.
- The tests use SQLite for speed. SQLite ignores `SELECT FOR UPDATE`; validate seat-race behavior against PostgreSQL before relying on it.
- There is no payment gateway, refresh-token rotation, distributed trace collector, dashboard, or automated database backup.

These limits keep the code small enough to read in a day while making each included mechanism real and visible. The project does not claim production readiness.
