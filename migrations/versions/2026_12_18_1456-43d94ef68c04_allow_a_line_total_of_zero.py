"""Allow a line total of zero

Revision ID: 43d94ef68c04
Revises: 6588419888a7
Create Date: 2026-12-18 14:56:55.911080
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "43d94ef68c04"
down_revision: str | Sequence[str] | None = "6588419888a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("""
        ALTER TABLE transaction_lines
        DROP CONSTRAINT transaction_lines_line_total_positive,
        ADD CONSTRAINT transaction_lines_line_total_non_negative
            CHECK (line_total >= 0)
    """)


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("""
        ALTER TABLE transaction_lines
        DROP CONSTRAINT transaction_lines_line_total_non_negative,
        ADD CONSTRAINT transaction_lines_line_total_positive CHECK (line_total > 0)
    """)
