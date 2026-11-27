"""Enforce case-insensitive uniqueness for user email addresses.

Revision ID: 0002_case_insensitive_email
Revises: 0001_foundation
"""
from alembic import op
import sqlalchemy as sa

revision = "0002_case_insensitive_email"
down_revision = "0001_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("uq_users_email", "users", type_="unique")
    op.create_index("uq_users_email_lower", "users", [sa.text("lower(email)")], unique=True)


def downgrade() -> None:
    op.drop_index("uq_users_email_lower", table_name="users")
    op.create_unique_constraint("uq_users_email", "users", ["email"])
