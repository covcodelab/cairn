"""publication decisions on activities and DPIAs

Revision ID: a35b0c1d2e3f
Revises: d6e8b445c66a
Create Date: 2026-12-03 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a35b0c1d2e3f'
down_revision: Union[str, Sequence[str], None] = 'd6e8b445c66a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ('processing_activity', 'dpia')


def upgrade() -> None:
    for table in TABLES:
        op.add_column(table, sa.Column('publication_decision', sa.Enum('UNDECIDED', 'PUBLISH', 'WITHHOLD', name='publicationdecision', create_type=False), server_default='UNDECIDED', nullable=False))
        op.add_column(table, sa.Column('withhold_ground', sa.Enum('FOI_S24', 'FOI_S31', 'FOI_S38', 'FOI_S40', 'FOI_S43', 'EIR_12_5_A', 'EIR_12_5_B', 'EIR_12_5_E', 'EIR_13', 'OTHER', name='withholdground', create_type=False), nullable=True))
        op.add_column(table, sa.Column('publication_note', sa.Text(), nullable=True))
    op.add_column('dpia', sa.Column('public_summary', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('dpia', 'public_summary')
    for table in reversed(TABLES):
        op.drop_column(table, 'publication_note')
        op.drop_column(table, 'withhold_ground')
        op.drop_column(table, 'publication_decision')
