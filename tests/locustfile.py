"""Read-only event-search load profile for local demo environments."""

from locust import HttpUser, between, task


class EventSearchUser(HttpUser):
    wait_time = between(0.5, 2)

    @task(5)
    def browse_events(self):
        with self.client.get("/api/v1/events?limit=20", name="GET /api/v1/events", catch_response=True) as response:
            if response.status_code != 200:
                response.failure(f"unexpected status {response.status_code}")
                return
            try:
                if "items" not in response.json():
                    response.failure("missing items in page response")
            except ValueError:
                response.failure("response was not JSON")

    @task(1)
    def browse_city(self):
        self.client.get("/api/v1/events?city=mumbai&limit=20", name="GET /api/v1/events?city=...")
