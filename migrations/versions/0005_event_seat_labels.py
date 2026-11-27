"""Store a compact location and seat label on the demo event inventory.

Revision ID: 0005_event_seat_labels
Revises: 0004_one_day_demo
"""
from alembic import op
import sqlalchemy as sa

revision = "0005_event_seat_labels"
down_revision = "0004_one_day_demo"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("events", sa.Column("city", sa.String(120)))
    op.add_column("events", sa.Column("venue_name", sa.String(200)))
    op.execute(
        "UPDATE events AS e SET city = v.city, venue_name = v.name "
        "FROM venues AS v WHERE v.id = e.venue_id"
    )
    op.execute("UPDATE events SET city = lower(city), category = lower(category)")
    op.alter_column("events", "city", nullable=False)
    op.alter_column("events", "venue_name", nullable=False)
    op.alter_column("events", "venue_id", nullable=True)
    op.add_column("event_seats", sa.Column("label", sa.String(40)))
    op.execute(
        "UPDATE event_seats AS es SET label = vs.name || '-' || s.row_label || '-' || s.seat_number "
        "FROM seats AS s JOIN venue_sections AS vs ON vs.id = s.section_id WHERE s.id = es.seat_id"
    )
    op.alter_column("event_seats", "label", nullable=False)
    op.alter_column("event_seats", "seat_id", nullable=True)
    op.create_unique_constraint("uq_event_seats_event_label", "event_seats", ["event_id", "label"])
    op.create_index("ix_events_city_starts_at", "events", ["city", "starts_at"])


def downgrade() -> None:
    op.drop_index("ix_events_city_starts_at", table_name="events")
    op.drop_constraint("uq_event_seats_event_label", "event_seats", type_="unique")
    op.drop_column("event_seats", "label")
    op.drop_column("events", "venue_name")
    op.drop_column("events", "city")
