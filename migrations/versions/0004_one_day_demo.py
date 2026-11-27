"""Add the small seat reservation and idempotent worker demo fields.

Revision ID: 0004_one_day_demo
Revises: 0003_event_price_search_index
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0004_one_day_demo"
down_revision = "0003_event_price_search_index"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE TYPE seat_status AS ENUM ('AVAILABLE', 'RESERVED', 'BOOKED')")
    op.add_column(
        "event_seats",
        sa.Column(
            "availability",
            postgresql.ENUM("AVAILABLE", "RESERVED", "BOOKED", name="seat_status", create_type=False),
            nullable=False,
            server_default="AVAILABLE",
        ),
    )
    op.add_column("event_seats", sa.Column("reserved_until", sa.DateTime(timezone=True)))
    op.add_column("event_seats", sa.Column("current_reservation_id", sa.Uuid()))
    op.create_foreign_key(
        "fk_event_seats_current_reservation_id_reservations",
        "event_seats",
        "reservations",
        ["current_reservation_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_event_seats_event_availability", "event_seats", ["event_id", "availability"])
    op.create_table(
        "processed_booking_messages",
        sa.Column("booking_id", sa.Uuid(), sa.ForeignKey("bookings.id"), primary_key=True),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("processed_booking_messages")
    op.drop_index("ix_event_seats_event_availability", table_name="event_seats")
    op.drop_constraint("fk_event_seats_current_reservation_id_reservations", "event_seats", type_="foreignkey")
    op.drop_column("event_seats", "current_reservation_id")
    op.drop_column("event_seats", "reserved_until")
    op.drop_column("event_seats", "availability")
    op.execute("DROP TYPE seat_status")
