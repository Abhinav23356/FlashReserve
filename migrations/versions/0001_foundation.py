"""Create the initial FlashReserve domain schema.

Revision ID: 0001_foundation
Revises:
"""
from alembic import op

revision = "0001_foundation"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE TYPE user_role AS ENUM ('USER', 'ADMIN')")
    op.execute("CREATE TYPE event_status AS ENUM ('DRAFT', 'PUBLISHED', 'CANCELLED')")
    op.execute("CREATE TYPE reservation_status AS ENUM ('ACTIVE', 'CONVERTED', 'EXPIRED', 'CANCELLED')")
    op.execute("CREATE TYPE booking_status AS ENUM ('PENDING', 'CONFIRMED', 'CANCELLED', 'EXPIRED')")
    op.execute("CREATE TYPE payment_status AS ENUM ('INITIATED', 'SUCCESS', 'FAILED', 'REFUNDED')")
    statements = [
        """CREATE TABLE users (
            id UUID PRIMARY KEY, email VARCHAR(320) NOT NULL, password_hash VARCHAR(255) NOT NULL,
            full_name VARCHAR(160) NOT NULL, role user_role NOT NULL DEFAULT 'USER',
            is_active BOOLEAN NOT NULL DEFAULT TRUE, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(), CONSTRAINT uq_users_email UNIQUE (email))""",
        """CREATE TABLE refresh_tokens (
            id UUID PRIMARY KEY, user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash VARCHAR(128) NOT NULL UNIQUE, expires_at TIMESTAMPTZ NOT NULL,
            revoked_at TIMESTAMPTZ, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
        """CREATE TABLE idempotency_records (
            id UUID PRIMARY KEY, user_id UUID REFERENCES users(id) ON DELETE CASCADE,
            scope VARCHAR(100) NOT NULL, key VARCHAR(255) NOT NULL, request_hash VARCHAR(64) NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'PROCESSING', response_status INTEGER, response_body TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_idempotency_user_scope_key UNIQUE (user_id, scope, key))""",
        """CREATE TABLE venues (
            id UUID PRIMARY KEY, name VARCHAR(200) NOT NULL, city VARCHAR(120) NOT NULL,
            address VARCHAR(500) NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
        """CREATE TABLE venue_sections (
            id UUID PRIMARY KEY, venue_id UUID NOT NULL REFERENCES venues(id) ON DELETE CASCADE,
            name VARCHAR(120) NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(), CONSTRAINT uq_venue_sections_venue_name UNIQUE (venue_id, name))""",
        """CREATE TABLE seats (
            id UUID PRIMARY KEY, section_id UUID NOT NULL REFERENCES venue_sections(id) ON DELETE CASCADE,
            row_label VARCHAR(20) NOT NULL, seat_number VARCHAR(20) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_seats_section_row_number UNIQUE (section_id, row_label, seat_number))""",
        """CREATE TABLE events (
            id UUID PRIMARY KEY, venue_id UUID NOT NULL REFERENCES venues(id) ON DELETE RESTRICT,
            title VARCHAR(240) NOT NULL, description VARCHAR(4000) NOT NULL DEFAULT '',
            category VARCHAR(80) NOT NULL, starts_at TIMESTAMPTZ NOT NULL, ends_at TIMESTAMPTZ NOT NULL,
            status event_status NOT NULL DEFAULT 'DRAFT', base_price NUMERIC(12,2) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_events_event_schedule_valid CHECK (ends_at > starts_at),
            CONSTRAINT ck_events_event_base_price_nonnegative CHECK (base_price >= 0))""",
        """CREATE TABLE event_seats (
            id UUID PRIMARY KEY, event_id UUID NOT NULL REFERENCES events(id) ON DELETE CASCADE,
            seat_id UUID NOT NULL REFERENCES seats(id) ON DELETE RESTRICT, price NUMERIC(12,2) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_event_seats_event_seat UNIQUE (event_id, seat_id),
            CONSTRAINT ck_event_seats_event_seat_price_nonnegative CHECK (price >= 0))""",
        """CREATE TABLE reservations (
            id UUID PRIMARY KEY, user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            event_id UUID NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
            status reservation_status NOT NULL DEFAULT 'ACTIVE', expires_at TIMESTAMPTZ NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
        """CREATE TABLE reservation_items (
            id UUID PRIMARY KEY, reservation_id UUID NOT NULL REFERENCES reservations(id) ON DELETE CASCADE,
            event_seat_id UUID NOT NULL REFERENCES event_seats(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_reservation_items_reservation_seat UNIQUE (reservation_id, event_seat_id))""",
        """CREATE TABLE bookings (
            id UUID PRIMARY KEY, user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            event_id UUID NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
            reservation_id UUID NOT NULL UNIQUE REFERENCES reservations(id) ON DELETE RESTRICT,
            status booking_status NOT NULL DEFAULT 'PENDING', total_amount NUMERIC(12,2) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_bookings_booking_total_nonnegative CHECK (total_amount >= 0))""",
        """CREATE TABLE booking_items (
            id UUID PRIMARY KEY, booking_id UUID NOT NULL REFERENCES bookings(id) ON DELETE CASCADE,
            event_seat_id UUID NOT NULL REFERENCES event_seats(id) ON DELETE RESTRICT, price NUMERIC(12,2) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_booking_items_booking_seat UNIQUE (booking_id, event_seat_id),
            CONSTRAINT ck_booking_items_booking_item_price_nonnegative CHECK (price >= 0))""",
        """CREATE TABLE payments (
            id UUID PRIMARY KEY, booking_id UUID NOT NULL REFERENCES bookings(id) ON DELETE RESTRICT,
            status payment_status NOT NULL DEFAULT 'INITIATED', amount NUMERIC(12,2) NOT NULL,
            currency VARCHAR(3) NOT NULL DEFAULT 'INR', provider VARCHAR(80) NOT NULL,
            provider_reference VARCHAR(200) UNIQUE, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(), CONSTRAINT ck_payments_payment_amount_nonnegative CHECK (amount >= 0))""",
        """CREATE TABLE outbox_events (
            id UUID PRIMARY KEY, event_type VARCHAR(160) NOT NULL, aggregate_id VARCHAR(64) NOT NULL,
            payload TEXT NOT NULL, occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(), published_at TIMESTAMPTZ,
            attempts INTEGER NOT NULL DEFAULT 0, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
        """CREATE TABLE notification_logs (
            id UUID PRIMARY KEY, event_id UUID NOT NULL UNIQUE REFERENCES outbox_events(id) ON DELETE RESTRICT,
            channel VARCHAR(40) NOT NULL,
            recipient_ref VARCHAR(100) NOT NULL, status VARCHAR(20) NOT NULL, error_summary VARCHAR(500),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
    ]
    for statement in statements:
        op.execute(statement)
    for statement in [
        "CREATE INDEX ix_refresh_tokens_user_id_expires_at ON refresh_tokens (user_id, expires_at)",
        "CREATE INDEX ix_idempotency_records_created_at ON idempotency_records (created_at)",
        "CREATE INDEX ix_venues_city_name ON venues (city, name)",
        "CREATE INDEX ix_seats_section_row ON seats (section_id, row_label)",
        "CREATE INDEX ix_events_status_starts_at ON events (status, starts_at)",
        "CREATE INDEX ix_events_category_starts_at ON events (category, starts_at)",
        "CREATE INDEX ix_events_venue_starts_at ON events (venue_id, starts_at)",
        "CREATE INDEX ix_event_seats_event_id ON event_seats (event_id)",
        "CREATE INDEX ix_reservations_status_expires_at ON reservations (status, expires_at)",
        "CREATE INDEX ix_reservations_user_created ON reservations (user_id, created_at)",
        "CREATE INDEX ix_reservation_items_event_seat ON reservation_items (event_seat_id)",
        "CREATE INDEX ix_bookings_user_created ON bookings (user_id, created_at)",
        "CREATE INDEX ix_bookings_event_status ON bookings (event_id, status)",
        "CREATE INDEX ix_booking_items_event_seat ON booking_items (event_seat_id)",
        "CREATE INDEX ix_payments_booking_created ON payments (booking_id, created_at)",
        "CREATE INDEX ix_payments_status_created ON payments (status, created_at)",
        "CREATE INDEX ix_outbox_events_unpublished ON outbox_events (published_at, created_at)",
        "CREATE INDEX ix_notification_logs_status_created ON notification_logs (status, created_at)",
    ]:
        op.execute(statement)


def downgrade() -> None:
    for table in (
        "notification_logs", "outbox_events", "payments", "booking_items", "bookings",
        "reservation_items", "reservations", "event_seats", "events", "seats",
        "venue_sections", "venues", "idempotency_records", "refresh_tokens", "users",
    ):
        op.execute(f"DROP TABLE {table}")
    for enum_type in ("payment_status", "booking_status", "reservation_status", "event_status", "user_role"):
        op.execute(f"DROP TYPE {enum_type}")
