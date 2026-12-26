# FlashReserve Kubernetes Test Results

**Run date:** 2026-12-26  
**Environment:** Local `kind` cluster (`kind-flashreserve`), one control-plane node, Docker Desktop engine  
**Purpose:** Verify the Kubernetes deployment and exercise the API with a small, repeatable read-only load profile. These results describe this local run and are not a production capacity benchmark.

## Test plan

The checks were run in this order:

1. Start the local Kubernetes cluster and deploy PostgreSQL, Redis, and RabbitMQ.
2. Run Alembic migrations and seed the sample movies.
3. Deploy the API, Celery worker, React frontend, Prometheus, and Jaeger.
4. Check API health, frontend-to-API proxying, pod health, and HPA metrics.
5. Run the existing pytest suite.
6. Run Locust at 30 users to exercise event search above its configured per-IP rate limit, then at 2 users below that limit.

## Results

| Check | Result | Details |
| --- | --- | --- |
| Kubernetes deployment | Passed | PostgreSQL, Redis, RabbitMQ, 2 API pods, worker, frontend, Prometheus, and Jaeger were ready. Migration and seed Jobs completed. |
| API health | Passed | `GET /health/live` returned HTTP 200 and `{"status":"ok"}`. |
| Frontend API proxy | Passed | `GET /api/v1/events?limit=2` through the frontend service returned seeded event data. |
| Pytest | Passed | 2 tests passed. This includes auth validation and a sequential event-to-booking flow with seat conflict and idempotency replay checks. |
| Locust: 30 users, 30 seconds | Rate limit observed | 655 requests total; 535 returned HTTP 429 (81.68%). Average response time was 26 ms. Event search is limited to 120 requests per minute per client IP; all Locust users shared one source IP. |
| Locust: 2 users, 30 seconds | Passed | 45 requests; 0 failures. Average response time was 16 ms; median was 13 ms. |
| HPA / resource metrics | Passed | Metrics Server became available. HPA showed 8% CPU against a 65% target and kept 2 API replicas. |
| Prometheus API scrape | Passed | Prometheus query `up{job="flashreserve-api"}` returned `1`. |

The 30-user result is expected throttling at the configured rate limit, not evidence that the API crashed. The 2-user run shows successful browsing below that threshold. It does not represent high-throughput production capacity.

## Coverage limits

- The pytest fixture uses SQLite. It verifies a sequential seat conflict, but it does **not** test simultaneous requests against PostgreSQL row locks.
- The Locust profile in `tests/locustfile.py` only reads event lists. It does not create reservations, bookings, or payments.
- This single-node local cluster uses one replica each for PostgreSQL, Redis, and RabbitMQ. It does not test node failure, persistent storage recovery, broker outages, or multi-node scaling.
- The API HPA was configured for 2–6 replicas. During this run the measured CPU stayed below its 65% scale-up threshold, so an HPA scale-out was not demonstrated.
- The Prometheus scrape uses the Kubernetes API Service address. The `up=1` result verifies the service target, but does not independently report per-pod targets.

## Re-run

Start the local cluster and forward the API port as described in [the Kubernetes setup guide](README.md). Then run the tests and load profiles:

```bash
pytest
locust -f tests/locustfile.py --host http://localhost:8000 --headless --users 30 --spawn-rate 5 --run-time 30s
locust -f tests/locustfile.py --host http://localhost:8000 --headless --users 2 --spawn-rate 1 --run-time 30s
kubectl get hpa -n flashreserve
kubectl top pods -n flashreserve
```

The tests and load profile require the project dev dependencies. Locust is included in the `dev` optional dependency group in `pyproject.toml`.
