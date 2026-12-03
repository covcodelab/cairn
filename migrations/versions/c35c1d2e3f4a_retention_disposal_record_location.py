"""retention rule disposal record location

Revision ID: c35c1d2e3f4a
Revises: a35b0c1d2e3f
Create Date: 2026-12-03 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c35c1d2e3f4a'
down_revision: Union[str, Sequence[str], None] = 'a35b0c1d2e3f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('retention_rule', sa.Column('disposal_record_location', sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column('retention_rule', 'disposal_record_location')
