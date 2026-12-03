"""publication release

Revision ID: d6e8b445c66a
Revises: 7d3f0b8e6a15
Create Date: 2026-12-03 08:37:44.474725

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd6e8b445c66a'
down_revision: Union[str, Sequence[str], None] = '7d3f0b8e6a15'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    sa.Enum('UNDECIDED', 'PUBLISH', 'WITHHOLD', name='publicationdecision').create(
        op.get_bind(), checkfirst=True
    )
    sa.Enum(
        'FOI_S24', 'FOI_S31', 'FOI_S38', 'FOI_S40', 'FOI_S43',
        'EIR_12_5_A', 'EIR_12_5_B', 'EIR_12_5_E', 'EIR_13', 'OTHER',
        name='withholdground',
    ).create(op.get_bind(), checkfirst=True)
    op.create_table('publication_release',
    sa.Column('view_key', sa.String(), nullable=False),
    sa.Column('released_at', sa.DateTime(), nullable=False),
    sa.Column('released_by', sa.String(), nullable=False),
    sa.Column('row_count', sa.Integer(), nullable=False),
    sa.Column('withheld_count', sa.Integer(), nullable=False),
    sa.Column('csv', sa.Text(), nullable=False),
    sa.Column('html', sa.Text(), nullable=False),
    sa.Column('sha256', sa.String(), nullable=False),
    sa.Column('previous_release_id', sa.String(), nullable=True),
    sa.Column('changes', sa.JSON(), nullable=False),
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.Column('created_by', sa.String(), nullable=True),
    sa.Column('updated_by', sa.String(), nullable=True),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('change_note', sa.String(), nullable=True),
    sa.ForeignKeyConstraint(['created_by'], ['user.id'], ),
    sa.ForeignKeyConstraint(['previous_release_id'], ['publication_release.id'], ),
    sa.ForeignKeyConstraint(['released_by'], ['user.id'], ),
    sa.ForeignKeyConstraint(['updated_by'], ['user.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.add_column('information_asset', sa.Column('holds_environmental_information', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column('information_asset', sa.Column('publication_decision', sa.Enum('UNDECIDED', 'PUBLISH', 'WITHHOLD', name='publicationdecision', create_type=False), server_default='UNDECIDED', nullable=False))
    op.add_column('information_asset', sa.Column('withhold_ground', sa.Enum('FOI_S24', 'FOI_S31', 'FOI_S38', 'FOI_S40', 'FOI_S43', 'EIR_12_5_A', 'EIR_12_5_B', 'EIR_12_5_E', 'EIR_13', 'OTHER', name='withholdground', create_type=False), nullable=True))
    op.add_column('information_asset', sa.Column('publication_note', sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('information_asset', 'publication_note')
    op.drop_column('information_asset', 'withhold_ground')
    op.drop_column('information_asset', 'publication_decision')
    op.drop_column('information_asset', 'holds_environmental_information')
    op.drop_table('publication_release')
