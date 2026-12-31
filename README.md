# FlashReserve

FlashReserve is a learning-focused event ticket reservation backend built as a **modular monolith** with FastAPI. It demonstrates how an event booking API can combine authentication, event discovery, temporary seat reservations, booking confirmation, and background processing while keeping PostgreSQL as the source of truth.

The project is intentionally small enough to understand in a day. Its features are real within the implemented scope, but it is not a production ticketing service.

## Features

### Web experience

- A responsive event discovery interface with city, category, date, price, and text filters.
- Event cards show event details and starting prices from the API.
- Users can register or sign in, inspect event-specific seats, hold one seat, and confirm a booking.
- The browser stores the access token locally and sends it to authenticated reservation and booking routes.
- Nginx serves the frontend and proxies API requests to FastAPI, so the browser and API share an origin without changing backend CORS or business logic.

### Accounts and access control

- Register and log in with passwords stored as Argon2 hashes.
- Authenticate API requests with short-lived JWT access tokens.
- Assign `USER` and `ADMIN` roles; event management is restricted to admins.
- Validate request bodies and return consistent API errors.

Create a local admin account through the one-off bootstrap script. It creates a new admin or promotes an existing account only after the supplied password matches:

```bash
ADMIN_EMAIL=admin@example.com ADMIN_PASSWORD='use-a-long-local-password' ADMIN_FULL_NAME='FlashReserve Admin' \
  docker compose run --rm -e ADMIN_EMAIL -e ADMIN_PASSWORD -e ADMIN_FULL_NAME api python scripts/create_admin.py
```

Sign in with that account to see the **Admin** control in the frontend. Admin accounts are never created through public registration.

### Event discovery and management

- Admins can list events, publish new events with a city, venue name, schedule, category, price, and seat inventory, and remove events from public listings.
- Removing an event marks it cancelled instead of deleting its database row. Events with confirmed bookings or active reservations cannot be removed, preserving customer records.
- Users can browse events and filter by city, category, date, and price.
- Event lists use validated limit-offset pagination and include total and next-page metadata.
- Event details and seat availability have dedicated endpoints.

### Seat reservations and bookings

- Users can temporarily reserve an available seat and confirm a booking from that reservation.
- Signed-in users can reopen **My tickets** to see their saved bookings, including showtime, venue, seat, amount, and booking reference.
- Reservation writes run in a database transaction. PostgreSQL uses `SELECT FOR UPDATE` on the event-seat row so competing requests serialize on the seat before changing its state.
- A unique database constraint prevents more than one active reservation for the same event seat.
- Expired seat holds are released when a later reservation request checks that seat.
- Reservation and booking endpoints accept idempotency keys. The API stores a request hash and original response under a unique user, operation, and key combination. Repeating the same request returns the saved response; reusing the key with a different request is rejected.

### Supporting backend capabilities

- **Database:** SQLAlchemy 2.0 models and Alembic migrations describe users, events, event seats, reservations, bookings, idempotency records, and processed booking messages. Indexes support event browsing and seat availability queries.
- **Connection pooling:** SQLAlchemy pool size, overflow, timeout, recycle, and pre-ping settings are configurable through environment variables.
- **Cache and rate limits:** Redis provides cache-aside event search and fixed-window request limits. Cache failures fall back to PostgreSQL; PostgreSQL remains authoritative for seat state.
- **Background work:** RabbitMQ and Celery carry booking messages to a worker. The worker records processed message IDs so duplicate delivery does not duplicate that record.
- **Observability:** JSON structured logs include request IDs; Prometheus exposes request count and latency; FastAPI OpenTelemetry spans are emitted to the console in the development configuration.
- **API documentation:** FastAPI publishes an OpenAPI schema for the versioned REST API.

## Main request flows

### Reserve and book a seat

1. The user browses published events and checks an event's seat inventory.
2. The user sends a reservation request with an idempotency key.
3. The API locks the selected event-seat row, checks availability, and stores the reservation and idempotency response in a transaction.
4. The user confirms the reservation with a booking request. The API updates the seat and booking state transactionally.
5. After commit, the API publishes a booking message for asynchronous processing.

The transaction and database constraints protect seat correctness. Redis is not used to decide whether a seat can be booked.

### Explore events

Event search supports city, category, date, and price filters with limit-offset pagination. Search responses can be cached in Redis for a short TTL. Event updates invalidate related cached results, and a cache outage falls back to database queries.

## API surface

All business routes use the `/api/v1` prefix.

| Area | Routes | Purpose |
|---|---|---|
| Authentication | `POST /auth/register`, `POST /auth/login` | Create an account and obtain an access token |
| Events | `GET /events`, `GET /events/{event_id}` | Search events and view event details |
| Event seats | `GET /events/{event_id}/seats` | View event-specific seat states |
| Admin events | `GET /admin/events`, `POST /admin/events`, `DELETE /admin/events/{event_id}` | List all events, publish an event, or remove it from public listings; removal is blocked by bookings or live reservations |
| Reservations | `POST /reservations` | Temporarily hold an available seat; requires `Idempotency-Key` |
| Bookings | `POST /bookings`, `GET /bookings` | Confirm a reservation with an idempotency key, or list the signed-in user's paginated booking history |
| Health | `GET /health/live`, `GET /health/ready` | Check process liveness and service readiness |
| Metrics | `GET /metrics` | Expose Prometheus request metrics |

FastAPI's generated OpenAPI document describes request and response schemas for the implemented routes.

## Jenkins CI/CD

`Jenkinsfile` defines three stages: install dependencies and run pytest plus the React production build; build versioned API and frontend Docker images; deploy those images to the local kind cluster and verify Kubernetes rollouts. `DEPLOY_TO_K8S` defaults to `true`, so Docker Desktop and the configured kind cluster must be available for a normal build. Set it to `false` in **Build with Parameters** to run CI and image builds without changing the cluster.

Create a Jenkins Pipeline job from this repository and set its script path to `Jenkinsfile`. The Jenkins agent needs Python 3.12, Node.js/npm, Docker access, `kubectl`, and `kind`. Create the `flashreserve` kind cluster under the same OS user and Kubernetes context available to that agent. The pipeline tags images with the Jenkins build number and loads them directly into kind; it does not publish to a container registry.

Install the Jenkins GitHub plugin and configure a repository webhook to `https://<your-jenkins-host>/github-webhook/` to trigger builds on pushes. Because deployment defaults to enabled, each triggered build deploys to the local kind cluster after tests and image builds succeed. Keep Docker daemon access limited to a trusted local Jenkins agent. A remote or production deployment should use a registry and Jenkins-managed Kubernetes credentials instead of the local kind context.

## Architecture

```text
Client
  │
  ▼
Nginx frontend ── /api proxy ── FastAPI modular monolith ── Prometheus / OpenTelemetry / JSON logs
  │             │
  │                              ├──────── Redis (event cache and rate limits)
  │                              │
  ├──────────────────────────────┴──────── PostgreSQL (accounts, events, seats, reservations, bookings)
  │
  └────────────────────── after database commit ── RabbitMQ ── Celery worker
```

The application is separated into logical modules rather than deployed as microservices. PostgreSQL owns booking state, Redis supports read performance and distributed limits, and the queue handles work outside the request path.

## Scope and current limitations

- Reservations currently hold one seat each; abandoned holds are cleaned up during a later reservation request rather than by a scheduled expiry worker.
- There are no reservation cancellation or payment endpoints. Refresh-token rotation is not implemented.
- The Celery worker records booking message processing; it does not send email or generate tickets.
- Booking messages are published after the database transaction commits. There is no transactional outbox, so a broker failure can lose the message while the booking remains committed.
- Redis rate limiting fails open during a Redis outage. Event cache failures fall back to PostgreSQL.
- Automated tests use SQLite, which does not enforce PostgreSQL row-level locking. Concurrent reservation correctness must be validated against PostgreSQL.
- Traces are emitted to the development console; a trace collector, Grafana dashboards, and automated database backups are not included.

These boundaries keep the code approachable while making the implemented mechanisms visible. The project demonstrates backend design concepts; it does not claim production readiness.
