"""run profiles (typed profile per run and side)

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-21 12:00:00.000000
"""

import sqlalchemy as sa
from alembic import op


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('run_profiles',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('run_id', sa.String(length=36), nullable=False),
    sa.Column('side', sa.String(length=16), nullable=False),
    sa.Column('profile_json', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('run_id', 'side', name='uq_run_profile_side')
    )
    op.create_index(op.f('ix_run_profiles_run_id'), 'run_profiles', ['run_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_run_profiles_run_id'), table_name='run_profiles')
    op.drop_table('run_profiles')
