"""Index event price filtering for public search.

Revision ID: 0003_event_price_search_index
Revises: 0002_case_insensitive_email
"""
from alembic import op

revision = "0003_event_price_search_index"
down_revision = "0002_case_insensitive_email"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_events_status_base_price_starts_at",
        "events",
        ["status", "base_price", "starts_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_events_status_base_price_starts_at", table_name="events")
