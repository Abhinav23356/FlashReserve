"""The demo API: auth, event discovery, seat reservations, and bookings."""

import hashlib
import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Generic, TypeVar
from uuid import UUID, uuid4

import structlog
from fastapi import Depends, FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter, SimpleSpanProcessor
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.redis import RedisInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.instrumentation.celery import CeleryInstrumentor
from prometheus_client import Counter, Histogram, make_asgi_app
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import get_settings
from app.core.errors import APIError, api_error_handler
from app.core.infra import allow_request, cache_json, cached_json, clear_event_cache, redis_client
from app.core.logging import configure_logging
from app.core.security import create_access_token, hash_password, read_access_token, verify_password
from app.db.session import engine, get_db
from app.models import (
    Booking, BookingStatus, Event, EventSeat, EventStatus,
    IdempotencyRecord, Reservation, ReservationStatus,
    SeatStatus, User, UserRole,
)

settings = get_settings()
configure_logging(settings.log_level)
logger = structlog.get_logger(__name__)
security = HTTPBearer(auto_error=False)
REQUESTS = Counter("flashserve_requests_total", "HTTP requests", ["method", "route", "status"])
LATENCY = Histogram("flashserve_request_seconds", "Request latency", ["method", "route"])


@asynccontextmanager
async def lifespan(_: FastAPI):
    logger.info("app_started", environment=settings.app_env)
    yield
    engine.dispose()


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
app.mount("/metrics", make_asgi_app())

provider = TracerProvider(resource=Resource.create({"service.name": settings.app_name}))
provider.add_span_processor(
    BatchSpanProcessor(OTLPSpanExporter(endpoint=settings.otel_exporter_otlp_traces_endpoint))
)
# Keep local spans visible in logs as well as in Jaeger.
if settings.app_env != "production":
    provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
trace.set_tracer_provider(provider)
FastAPIInstrumentor.instrument_app(app)
SQLAlchemyInstrumentor().instrument(engine=engine)
RedisInstrumentor().instrument_client(redis_client)
CeleryInstrumentor().instrument()

from app.worker import record_booking  # noqa: E402


T = TypeVar("T")


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UserCreate(InputModel):
    email: str = Field(min_length=6, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=12, max_length=128)
    full_name: str = Field(min_length=1, max_length=160)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("email must be a string")
        return value.strip().lower()

    @field_validator("full_name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("full_name cannot be blank")
        return value


class Login(InputModel):
    email: str
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("email must be a string")
        return value.strip().lower()


class UserOut(BaseModel):
    id: UUID
    email: str
    full_name: str
    role: UserRole


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    role: UserRole


class EventCreate(InputModel):
    city: str = Field(min_length=1, max_length=120)
    venue_name: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=240)
    category: str = Field(min_length=1, max_length=80)
    starts_at: datetime
    ends_at: datetime
    base_price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    seat_count: int = Field(default=10, ge=1, le=100)

    @field_validator("city", "venue_name", "title", "category")
    @classmethod
    def strip_event_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("event fields cannot be blank")
        return value

    @field_validator("city", "category")
    @classmethod
    def normalize_search_text(cls, value: str) -> str:
        return value.lower()

    @model_validator(mode="after")
    def valid_schedule(self) -> "EventCreate":
        if self.starts_at.utcoffset() is None or self.ends_at.utcoffset() is None:
            raise ValueError("event times need a timezone")
        if self.ends_at <= self.starts_at:
            raise ValueError("ends_at must follow starts_at")
        return self


class EventOut(BaseModel):
    id: UUID
    city: str
    venue_name: str
    title: str
    category: str
    starts_at: datetime
    ends_at: datetime
    status: EventStatus
    base_price: Decimal


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int
    has_next: bool


class ReservationIn(InputModel):
    event_id: UUID
    event_seat_id: UUID


class BookingIn(InputModel):
    reservation_id: UUID


class ReservationOut(BaseModel):
    id: UUID
    event_id: UUID
    event_seat_id: UUID
    seat_label: str
    status: ReservationStatus
    expires_at: datetime


class BookingOut(BaseModel):
    id: UUID
    event_id: UUID
    reservation_id: UUID
    total_amount: Decimal
    status: BookingStatus


class BookingHistoryItem(BookingOut):
    title: str
    city: str
    venue_name: str
    starts_at: datetime
    seat_label: str | None


@app.middleware("http")#Responsible for RATE-LIMITING and PROMETHEUS METRICS COLLECTION and VALIDATION
async def request_controls(request: Request, call_next) -> Response:
    request_id = request.headers.get("X-Request-ID", str(uuid4()))[:80]
    client_ip = request.client.host if request.client else "unknown"
    bucket = None
    limit = 0
    if request.url.path == "/api/v1/auth/login":
        bucket, limit = "login", 10
    elif request.url.path == "/api/v1/auth/register":
        bucket, limit = "register", 5
    elif request.url.path == "/api/v1/reservations":
        bucket, limit = "reserve", 30
    elif request.url.path == "/api/v1/events":
        bucket, limit = "event-search", 120

    started = datetime.now(UTC)
    with structlog.contextvars.bound_contextvars(request_id=request_id):
        if bucket:
            # "allow_request" function for RATE-LIMITING
            allowed, ttl, remaining = await run_in_threadpool(allow_request, bucket, client_ip, limit)
            if not allowed:
                response = JSONResponse(
                    status_code=429,
                    content={"error": {"code": "RATE_LIMITED", "message": "Too many requests"}},
                    headers={"Retry-After": str(ttl), "X-RateLimit-Limit": str(limit)},
                )
            else:
                response = await call_next(request)
                response.headers["X-RateLimit-Limit"] = str(limit)
                response.headers["X-RateLimit-Remaining"] = str(remaining)
        else:
            response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        route = request.scope.get("route")
        route_name = getattr(route, "path", "unmatched")
        # "REQUESTS" and "LATENCY" part of PROMETHEUS
        REQUESTS.labels(request.method, route_name, str(response.status_code)).inc()
        LATENCY.labels(request.method, route_name).observe((datetime.now(UTC) - started).total_seconds())
        return response


@app.exception_handler(APIError)
async def handle_api_error(request: Request, exc: APIError) -> JSONResponse:
    return await api_error_handler(request, exc)


@app.exception_handler(RequestValidationError)
async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
    details = [
        {"field": ".".join(map(str, error["loc"])), "message": error["msg"]}
        for error in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content={"error": {"code": "VALIDATION_ERROR", "message": "Invalid request", "details": details}},
    )


@app.exception_handler(StarletteHTTPException)
async def handle_http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": "HTTP_ERROR", "message": str(exc.detail)}},
        headers=exc.headers,
    )


@app.exception_handler(Exception)
async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
    logger.exception("request_failed", error_type=type(exc).__name__)
    return JSONResponse(
        status_code=500,
        content={"error": {"code": "INTERNAL_ERROR", "message": "An internal error occurred"}},
    )


def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise APIError(401, "AUTHENTICATION_REQUIRED", "Bearer token required")
    user_id = read_access_token(credentials.credentials)
    user = db.scalar(select(User).where(User.id == user_id, User.is_active.is_(True)))
    if user is None:
        raise APIError(401, "INVALID_TOKEN", "The access token is invalid")
    return user


def current_admin(user: User = Depends(current_user)) -> User:
    if user.role != UserRole.ADMIN:
        raise APIError(403, "FORBIDDEN", "Admin access required")
    return user


@app.get("/health/live", tags=["health"])
def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"])
def ready() -> dict[str, str]:
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("SELECT 1")
    except SQLAlchemyError as exc:
        raise APIError(503, "DATABASE_UNAVAILABLE", "Database is unavailable") from exc
    return {"status": "ok"}


@app.post("/api/v1/auth/register", response_model=UserOut, status_code=201, tags=["auth"])
def register(payload: UserCreate, db: Session = Depends(get_db)) -> User:
    user = User(
        email=payload.email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        role=UserRole.USER,
    )
    db.add(user)
    try:
        db.commit()
        db.refresh(user)
    except IntegrityError as exc:
        db.rollback()
        raise APIError(409, "EMAIL_EXISTS", "An account with that email already exists") from exc
    return user


@app.post("/api/v1/auth/login", response_model=TokenOut, tags=["auth"])
def login(payload: Login, db: Session = Depends(get_db)) -> TokenOut:
    user = db.scalar(select(User).where(func.lower(User.email) == payload.email))
    if user is None or not user.is_active or not verify_password(payload.password, user.password_hash):
        raise APIError(401, "INVALID_CREDENTIALS", "Email or password is incorrect")
    return TokenOut(
        access_token=create_access_token(user.id),#JWT TOKEN CREATION
        expires_in=settings.access_token_minutes * 60,
        role=user.role,
    )


def event_output(event: Event) -> EventOut:
    return EventOut(
        id=event.id,
        city=event.city,
        venue_name=event.venue_name,
        title=event.title,
        category=event.category,
        starts_at=event.starts_at,
        ends_at=event.ends_at,
        status=event.status,
        base_price=event.base_price,
    )


@app.post("/api/v1/admin/events", response_model=EventOut, status_code=201, tags=["admin"])
def create_event(payload: EventCreate, _admin: User = Depends(current_admin), db: Session = Depends(get_db)) -> EventOut:
    with db.begin_nested():
        event = Event(
            city=payload.city,
            venue_name=payload.venue_name,
            title=payload.title,
            category=payload.category,
            starts_at=payload.starts_at,
            ends_at=payload.ends_at,
            base_price=payload.base_price,
            status=EventStatus.PUBLISHED,
        )
        db.add(event)
        db.flush()
        for number in range(1, payload.seat_count + 1):
            label = f"R{(number - 1) // 10 + 1}-{(number - 1) % 10 + 1}"
            db.add(EventSeat(event_id=event.id, label=label, price=payload.base_price))
        db.flush()
    db.commit()
    clear_event_cache()
    return event_output(event)


@app.get("/api/v1/admin/events", response_model=Page[EventOut], tags=["admin"])
def list_admin_events(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100_000),
    _admin: User = Depends(current_admin),
    db: Session = Depends(get_db),
) -> Page[EventOut]:
    total = db.scalar(select(func.count(Event.id))) or 0
    events = db.scalars(
        select(Event).order_by(Event.starts_at.desc(), Event.id).limit(limit).offset(offset)
    ).all()
    return Page(
        items=[event_output(event) for event in events],
        total=total,
        limit=limit,
        offset=offset,
        has_next=offset + len(events) < total,
    )


@app.delete("/api/v1/admin/events/{event_id}", status_code=204, tags=["admin"])
def remove_event(
    event_id: UUID,
    _admin: User = Depends(current_admin),
    db: Session = Depends(get_db),
) -> Response:
    event = db.get(Event, event_id)
    if event is None:
        raise APIError(404, "EVENT_NOT_FOUND", "Event not found")

    now = datetime.now(UTC)
    confirmed_bookings = db.scalar(
        select(func.count(Booking.id)).where(
            Booking.event_id == event_id,
            Booking.status.in_([BookingStatus.PENDING, BookingStatus.CONFIRMED]),
        )
    ) or 0
    active_reservations = db.scalar(
        select(func.count(Reservation.id)).where(
            Reservation.event_id == event_id,
            Reservation.status == ReservationStatus.ACTIVE,
            Reservation.expires_at > now,
        )
    ) or 0
    if confirmed_bookings or active_reservations:
        raise APIError(
            409,
            "EVENT_HAS_CUSTOMER_ACTIVITY",
            "This event has bookings or active reservations and cannot be removed",
        )

    event.status = EventStatus.CANCELLED
    db.commit()
    clear_event_cache()
    return Response(status_code=204)


@app.get("/api/v1/events", response_model=Page[EventOut], tags=["events"])
def list_events(
    request: Request,
    city: str | None = Query(default=None, max_length=120),
    category: str | None = Query(default=None, max_length=80),
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    min_price: Decimal | None = Query(default=None, ge=0),
    max_price: Decimal | None = Query(default=None, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100_000),
    db: Session = Depends(get_db),
) -> Page[EventOut]:
    if date_from and date_from.utcoffset() is None or date_to and date_to.utcoffset() is None:
        raise APIError(422, "INVALID_DATE", "Date filters need a timezone")
    if date_from and date_to and date_to < date_from:
        raise APIError(422, "INVALID_DATE_RANGE", "date_to must follow date_from")
    if min_price is not None and max_price is not None and max_price < min_price:
        raise APIError(422, "INVALID_PRICE_RANGE", "max_price must be at least min_price")

    cache_key = "events:" + hashlib.sha256(
        json.dumps(sorted(request.query_params.multi_items())).encode()
    ).hexdigest()
    cached = cached_json(cache_key)
    if cached is not None:
        return Page[EventOut].model_validate(cached)

    filters = [Event.status == EventStatus.PUBLISHED]
    if city:
        filters.append(Event.city == city.strip().lower())
    if category:
        filters.append(Event.category == category.strip().lower())
    if date_from:
        filters.append(Event.starts_at >= date_from)
    if date_to:
        filters.append(Event.starts_at <= date_to)
    if min_price is not None:
        filters.append(Event.base_price >= min_price)
    if max_price is not None:
        filters.append(Event.base_price <= max_price)
    total = db.scalar(select(func.count(Event.id)).where(*filters)) or 0
    events = db.scalars(
        select(Event).where(*filters)
        .order_by(Event.starts_at, Event.id).limit(limit).offset(offset)
    ).all()
    page = Page[EventOut](
        items=[event_output(event) for event in events],
        total=total,
        limit=limit,
        offset=offset,
        has_next=offset + len(events) < total,
    )
    cache_json(cache_key, page.model_dump(mode="json"))
    return page


@app.get("/api/v1/events/{event_id}", response_model=EventOut, tags=["events"])
def get_event(event_id: UUID, db: Session = Depends(get_db)) -> EventOut:
    event = db.scalar(
        select(Event).where(
            Event.id == event_id, Event.status == EventStatus.PUBLISHED
        )
    )
    if event is None:
        raise APIError(404, "EVENT_NOT_FOUND", "Published event not found")
    return event_output(event)


@app.get("/api/v1/events/{event_id}/seats", tags=["events"])
def list_seats(event_id: UUID, db: Session = Depends(get_db)) -> list[dict[str, str | UUID]]:
    event = db.get(Event, event_id)
    if event is None or event.status != EventStatus.PUBLISHED:
        raise APIError(404, "EVENT_NOT_FOUND", "Event not found")
    now = datetime.now(UTC)
    inventory = db.scalars(
        select(EventSeat).where(EventSeat.event_id == event_id)
    ).all()
    result = []
    for row in inventory:
        expires = row.reserved_until
        if expires and expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)
        available = row.availability == SeatStatus.RESERVED and expires and expires <= now
        result.append({
            "event_seat_id": row.id,
            "label": row.label,
            "price": str(row.price),
            "availability": SeatStatus.AVAILABLE.value if available else row.availability.value,
        })
    return result


def _request_hash(value: dict[str, str]) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _replay(record: IdempotencyRecord, request_hash: str, response_model):
    if record.request_hash != request_hash:
        raise APIError(409, "IDEMPOTENCY_KEY_REUSED", "This key was used with a different request")
    if record.status != "COMPLETED" or not record.response_body:
        raise APIError(409, "REQUEST_IN_PROGRESS", "The original request has not completed")
    return response_model.model_validate_json(record.response_body)


def _idempotency_record(db: Session, user_id: UUID, scope: str, key: str):
    return db.scalar(
        select(IdempotencyRecord).where(
            IdempotencyRecord.user_id == user_id,
            IdempotencyRecord.scope == scope,
            IdempotencyRecord.key == key,
        )
    )


def _release_expired_seat(db: Session, seat: EventSeat, now: datetime) -> None:
    until = seat.reserved_until
    if until and until.tzinfo is None:
        until = until.replace(tzinfo=UTC)
    if seat.availability == SeatStatus.RESERVED and until and until <= now:
        old = db.get(Reservation, seat.current_reservation_id) if seat.current_reservation_id else None
        if old and old.status == ReservationStatus.ACTIVE:
            old.status = ReservationStatus.EXPIRED
        seat.availability = SeatStatus.AVAILABLE
        seat.reserved_until = None
        seat.current_reservation_id = None


@app.post("/api/v1/reservations", response_model=ReservationOut, status_code=201, tags=["reservations"])
def create_reservation(
    payload: ReservationIn,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=255),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> ReservationOut:
    body_hash = _request_hash({"event_id": str(payload.event_id), "event_seat_id": str(payload.event_seat_id)})
    try:
        with db.begin_nested():
            old = _idempotency_record(db, user.id, "reservation.create", idempotency_key)
            if old:
                return _replay(old, body_hash, ReservationOut)
            record = IdempotencyRecord(
                user_id=user.id, scope="reservation.create", key=idempotency_key,
                request_hash=body_hash, status="PROCESSING",
            )
            db.add(record)
            db.flush()  # The unique constraint serializes duplicate keys.
            seat = db.scalar(
                select(EventSeat)
                .where(EventSeat.id == payload.event_seat_id, EventSeat.event_id == payload.event_id)
                .with_for_update()
            )
            if seat is None:
                raise APIError(404, "SEAT_NOT_FOUND", "Event seat not found")
            event = db.get(Event, payload.event_id)
            if event is None or event.status != EventStatus.PUBLISHED:
                raise APIError(404, "EVENT_NOT_FOUND", "Published event not found")
            now = datetime.now(UTC)
            _release_expired_seat(db, seat, now)
            if seat.availability != SeatStatus.AVAILABLE:
                raise APIError(409, "SEAT_UNAVAILABLE", "That seat is not available")
            reservation = Reservation(
                user_id=user.id,
                event_id=event.id,
                status=ReservationStatus.ACTIVE,
                expires_at=now + timedelta(seconds=settings.reservation_ttl_seconds),
            )
            db.add(reservation)
            db.flush()
            seat.availability = SeatStatus.RESERVED
            seat.reserved_until = reservation.expires_at
            seat.current_reservation_id = reservation.id
            db.flush()
            seat_label = seat.label
            result = ReservationOut(
                id=reservation.id,
                event_id=event.id,
                event_seat_id=seat.id,
                seat_label=seat_label,
                status=reservation.status,
                expires_at=reservation.expires_at,
            )
            record.status = "COMPLETED"
            record.response_status = 201
            record.response_body = result.model_dump_json()
    except IntegrityError as exc:
        db.rollback()
        old = _idempotency_record(db, user.id, "reservation.create", idempotency_key)
        if old:
            return _replay(old, body_hash, ReservationOut)
        raise APIError(409, "RESERVATION_CONFLICT", "The reservation could not be created") from exc
    return result


@app.post("/api/v1/bookings", response_model=BookingOut, status_code=201, tags=["bookings"])
def create_booking(
    payload: BookingIn,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=255),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> BookingOut:
    reservation_id = payload.reservation_id
    body_hash = _request_hash({"reservation_id": str(reservation_id)})
    should_publish = False
    try:
        with db.begin_nested():
            old = _idempotency_record(db, user.id, "booking.create", idempotency_key)
            if old:
                return _replay(old, body_hash, BookingOut)
            record = IdempotencyRecord(
                user_id=user.id, scope="booking.create", key=idempotency_key,
                request_hash=body_hash, status="PROCESSING",
            )
            db.add(record)
            db.flush()
            reservation = db.get(Reservation, reservation_id)
            if reservation is None or reservation.user_id != user.id:
                raise APIError(404, "RESERVATION_NOT_FOUND", "Reservation not found")
            seat = db.scalar(
                select(EventSeat)
                .where(EventSeat.current_reservation_id == reservation.id)
                .with_for_update()
            )
            reservation = db.scalar(
                select(Reservation).where(Reservation.id == reservation.id).with_for_update()
            )
            existing = db.scalar(select(Booking).where(Booking.reservation_id == reservation.id))
            if existing:
                result = BookingOut(
                    id=existing.id, event_id=existing.event_id, reservation_id=existing.reservation_id,
                    total_amount=existing.total_amount, status=existing.status,
                )
            else:
                now = datetime.now(UTC)
                expiry = reservation.expires_at
                if expiry.tzinfo is None:
                    expiry = expiry.replace(tzinfo=UTC)
                if reservation.status != ReservationStatus.ACTIVE or expiry <= now:
                    raise APIError(409, "RESERVATION_EXPIRED", "Reservation is no longer active")
                if seat is None or seat.availability != SeatStatus.RESERVED:
                    raise APIError(409, "SEAT_UNAVAILABLE", "The reserved seat is no longer held")
                booking = Booking(
                    user_id=user.id,
                    event_id=reservation.event_id,
                    reservation_id=reservation.id,
                    total_amount=seat.price,
                    status=BookingStatus.CONFIRMED,
                )
                db.add(booking)
                db.flush()
                should_publish = True
                seat.availability = SeatStatus.BOOKED
                seat.reserved_until = None
                reservation.status = ReservationStatus.CONVERTED
                result = BookingOut(
                    id=booking.id, event_id=booking.event_id, reservation_id=reservation.id,
                    total_amount=booking.total_amount, status=booking.status,
                )
            record.status = "COMPLETED"
            record.response_status = 201
            record.response_body = result.model_dump_json()
    except IntegrityError as exc:
        db.rollback()
        old = _idempotency_record(db, user.id, "booking.create", idempotency_key)
        if old:
            return _replay(old, body_hash, BookingOut)
        raise APIError(409, "BOOKING_CONFLICT", "The booking could not be created") from exc
    db.commit()  # The worker must never observe an uncommitted booking.
    if should_publish:
        try:
            record_booking.delay(str(result.id))
        except Exception:
            logger.exception("booking_message_publish_failed", booking_id=str(result.id))
    return result


@app.get("/api/v1/bookings", response_model=Page[BookingHistoryItem], tags=["bookings"])
def list_bookings(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> Page[BookingHistoryItem]:
    filters = Booking.user_id == user.id
    total = db.scalar(select(func.count()).select_from(Booking).where(filters)) or 0
    rows = db.execute(
        select(Booking, Event, EventSeat.label)
        .join(Event, Event.id == Booking.event_id)
        .join(Reservation, Reservation.id == Booking.reservation_id)
        .outerjoin(EventSeat, EventSeat.current_reservation_id == Reservation.id)
        .where(filters)
        .order_by(Booking.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    items = [
        BookingHistoryItem(
            id=booking.id,
            event_id=booking.event_id,
            reservation_id=booking.reservation_id,
            total_amount=booking.total_amount,
            status=booking.status,
            title=event.title,
            city=event.city,
            venue_name=event.venue_name,
            starts_at=event.starts_at,
            seat_label=seat_label,
        )
        for booking, event, seat_label in rows
    ]
    return Page(items=items, total=total, limit=limit, offset=offset, has_next=offset + len(items) < total)
