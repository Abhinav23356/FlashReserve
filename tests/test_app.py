from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.main as api
from app.db.base import Base
from app.db.session import get_db
from app.models import User, UserRole
from app.core.security import hash_password


@pytest.fixture
def client(monkeypatch) -> Generator[TestClient, None, None]:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)

    def test_db() -> Generator[Session, None, None]:
        with sessions() as session:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    api.app.dependency_overrides[get_db] = test_db
    monkeypatch.setattr(api, "allow_request", lambda *_args: (True, 0, 100))
    monkeypatch.setattr(api, "cached_json", lambda _key: None)
    monkeypatch.setattr(api, "cache_json", lambda *_args: None)
    monkeypatch.setattr(api, "clear_event_cache", lambda: None)
    monkeypatch.setattr(api.record_booking, "delay", lambda *_args: None)
    with sessions() as db:
        db.add(
            User(
                email="admin@example.com",
                full_name="Admin",
                password_hash=hash_password("admin-password-123"),
                role=UserRole.ADMIN,
            )
        )
        db.commit()
    with TestClient(api.app) as test_client:
        yield test_client
    api.app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    engine.dispose()


def token(client: TestClient, email: str, password: str) -> str:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200
    return response.json()["access_token"]


def test_event_to_booking_is_idempotent_and_protects_the_seat(client: TestClient) -> None:
    admin_token = token(client, "admin@example.com", "admin-password-123")
    admin = {"Authorization": f"Bearer {admin_token}"}
    start = datetime.now(UTC) + timedelta(days=30)
    event = client.post(
        "/api/v1/admin/events",
        headers=admin,
        json={
            "city": "Pune",
            "venue_name": "City Hall",
            "title": "Live Music",
            "category": "Music",
            "starts_at": start.isoformat(),
            "ends_at": (start + timedelta(hours=2)).isoformat(),
            "base_price": "1200.00",
            "seat_count": 2,
        },
    )
    assert event.status_code == 201
    event_id = event.json()["id"]
    assert event.json()["status"] == "PUBLISHED"
    page = client.get("/api/v1/events", params={"city": "pune", "category": "music", "limit": 1})
    assert page.json()["total"] == 1
    assert page.json()["has_next"] is False
    seats = client.get(f"/api/v1/events/{event_id}/seats").json()
    seat_id = seats[0]["event_seat_id"]

    registered = client.post(
        "/api/v1/auth/register",
        json={"email": "fan@example.com", "password": "fan-password-123", "full_name": "Fan"},
    )
    assert registered.status_code == 201
    fan = {"Authorization": f"Bearer {token(client, 'fan@example.com', 'fan-password-123')}"}
    reserve_body = {"event_id": event_id, "event_seat_id": seat_id}
    reservation = client.post(
        "/api/v1/reservations", headers={**fan, "Idempotency-Key": "reserve-001"}, json=reserve_body
    )
    assert reservation.status_code == 201
    replay = client.post(
        "/api/v1/reservations", headers={**fan, "Idempotency-Key": "reserve-001"}, json=reserve_body
    )
    assert replay.json()["id"] == reservation.json()["id"]
    changed = client.post(
        "/api/v1/reservations",
        headers={**fan, "Idempotency-Key": "reserve-001"},
        json={**reserve_body, "event_seat_id": seats[1]["event_seat_id"]},
    )
    assert changed.status_code == 409

    other = client.post(
        "/api/v1/auth/register",
        json={"email": "other@example.com", "password": "other-password-123", "full_name": "Other"},
    )
    assert other.status_code == 201
    other_auth = {"Authorization": f"Bearer {token(client, 'other@example.com', 'other-password-123')}"}
    conflict = client.post(
        "/api/v1/reservations",
        headers={**other_auth, "Idempotency-Key": "reserve-002"},
        json=reserve_body,
    )
    assert conflict.status_code == 409

    booking = client.post(
        "/api/v1/bookings",
        headers={**fan, "Idempotency-Key": "booking-001"},
        json={"reservation_id": reservation.json()["id"]},
    )
    assert booking.status_code == 201
    again = client.post(
        "/api/v1/bookings",
        headers={**fan, "Idempotency-Key": "booking-001"},
        json={"reservation_id": reservation.json()["id"]},
    )
    assert again.json()["id"] == booking.json()["id"]
    seats_after_booking = client.get(f"/api/v1/events/{event_id}/seats").json()
    booked_seat = next(seat for seat in seats_after_booking if seat["event_seat_id"] == seat_id)
    assert booked_seat["availability"] == "BOOKED"

    history = client.get("/api/v1/bookings", headers=fan, params={"limit": 1})
    assert history.status_code == 200
    assert history.json()["total"] == 1
    assert history.json()["items"][0]["id"] == booking.json()["id"]
    assert history.json()["items"][0]["seat_label"] == booked_seat["label"]
    assert client.get("/api/v1/bookings", headers=other_auth).json()["total"] == 0

    admin_events = client.get("/api/v1/admin/events", headers=admin)
    assert admin_events.status_code == 200
    assert admin_events.json()["total"] == 1
    assert client.get("/api/v1/admin/events", headers=fan).status_code == 403
    assert client.delete(f"/api/v1/admin/events/{event_id}", headers=admin).status_code == 409

    removable = client.post(
        "/api/v1/admin/events",
        headers=admin,
        json={
            "city": "Pune",
            "venue_name": "Studio Two",
            "title": "Unbooked Film",
            "category": "Film",
            "starts_at": start.isoformat(),
            "ends_at": (start + timedelta(hours=2)).isoformat(),
            "base_price": "300.00",
            "seat_count": 2,
        },
    )
    assert removable.status_code == 201
    removed = client.delete(f"/api/v1/admin/events/{removable.json()['id']}", headers=admin)
    assert removed.status_code == 204
    assert client.get("/api/v1/events", params={"city": "pune"}).json()["total"] == 1


def test_auth_validation_and_health(client: TestClient) -> None:
    assert client.get("/health/live").json() == {"status": "ok"}
    invalid = client.post(
        "/api/v1/auth/register",
        json={"email": "bad", "password": "short", "full_name": "Fan"},
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "VALIDATION_ERROR"
    denied = client.post(
        "/api/v1/admin/events",
        json={
            "city": "Pune", "venue_name": "City Hall", "title": "Show", "category": "Music",
            "starts_at": "2030-01-01T20:00:00Z", "ends_at": "2030-01-01T22:00:00Z",
            "base_price": "100", "seat_count": 1,
        },
    )
    assert denied.status_code == 401
