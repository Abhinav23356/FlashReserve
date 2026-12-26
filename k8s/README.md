# Local Kubernetes

These manifests run on a local Kubernetes cluster (Docker Desktop Kubernetes or `kind`). PostgreSQL, Redis, and RabbitMQ each use one replica for local learning; the API and worker are separate workloads. This is a development topology, not a production high-availability database setup. The credentials in `infra.yaml` are demo-only.

For `kind`, create a cluster and load the locally built images. For Docker Desktop Kubernetes, build the images directly into Docker's image store and skip `kind load`:

```bash
kind create cluster --name flashreserve
docker build -t flashreserve-api:local .
docker build -t flashreserve-frontend:local ./frontend
kind load docker-image flashreserve-api:local flashreserve-frontend:local --name flashreserve
kubectl apply -f k8s/infra.yaml
kubectl wait --for=condition=ready pod -l app=postgres -n flashreserve --timeout=180s
kubectl apply -f k8s/migrate.yaml
kubectl wait --for=condition=complete job/flashreserve-migrate -n flashreserve --timeout=180s
kubectl apply -f k8s/seed-movies.yaml
kubectl wait --for=condition=complete job/flashreserve-seed-movies -n flashreserve --timeout=180s
kubectl apply -f k8s/app.yaml
kubectl apply -f k8s/observability.yaml
kubectl port-forward -n flashreserve service/frontend 3000:80
```

Open `http://localhost:3000`. For API testing and Locust, open a second terminal and run `kubectl port-forward -n flashreserve service/api 8000:8000`. Prometheus is available through `kubectl port-forward -n flashreserve service/prometheus 9090:9090`; Jaeger through `kubectl port-forward -n flashreserve service/jaeger 16686:16686`.

The API HPA uses CPU utilization. A local `kind` cluster needs metrics-server; install it and enable kind's kubelet TLS option with:

```bash
kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml
kubectl patch deployment metrics-server -n kube-system --type=json -p='[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
kubectl get hpa -n flashreserve
kubectl top pods -n flashreserve
```

The insecure TLS option is only for this local kind setup. Docker Desktop may provide its own metrics API.

## Tests and load simulation

See [TEST_RESULTS.md](TEST_RESULTS.md) for the results from the latest local Kubernetes and Locust runs.

Run the regular tests from the project environment with `pytest`. They currently cover authentication validation, event publishing/listing, reservation, seat conflict, booking, and idempotency replay. They use SQLite and do not prove PostgreSQL row-lock behavior under simultaneous requests.

Install dev dependencies (Locust is included) and run a bounded read-only API workload after the API port-forward is active:

```bash
locust -f tests/locustfile.py --host http://localhost:8000 --headless --users 30 --spawn-rate 5 --run-time 30s
```

The Locust profile exercises event search only and is safe to repeat. Event search is rate limited to 120 requests per minute per client IP, so a 30-user run from one machine is expected to receive HTTP 429 responses. Treat those as rate-limit behavior, not a booking correctness or server crash test. Use a low user count to observe successful requests below that limit. This local cluster is not sized to establish production capacity.
