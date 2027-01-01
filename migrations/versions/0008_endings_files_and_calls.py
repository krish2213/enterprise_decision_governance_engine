"""how a run ended, both sides' files, every outside call, structured steps

All new columns are nullable: older rows have no value and are never filled with a guess.

Revision ID: 0008
Revises: 0007
Create Date: 2027-01-01 09:00:00.000000
"""

import sqlalchemy as sa
from alembic import op


revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None

_TIME = sa.DateTime(timezone=True)
COLUMNS = {
    'runs': [
        ('fail_reason', sa.String(length=32)),
        ('failed_agent', sa.String(length=64)),
        ('error_id', sa.Integer()),
        ('available_at', _TIME),
        ('stop_requested_at', _TIME),
        ('stopped_by', sa.String(length=100)),
    ],
    'uploads': [
        ('side', sa.String(length=16)),
        ('pages', sa.Integer()),
        ('deleted_at', _TIME),
    ],
    'doc_chunks': [('side', sa.String(length=16))],
    'run_steps': [('data_json', sa.Text())],
    'api_usage': [
        ('model', sa.String(length=128)),
        ('started_at', _TIME),
        ('duration_ms', sa.Integer()),
        ('attempt', sa.Integer()),
        ('status', sa.String(length=16)),
        ('http_status', sa.Integer()),
        ('wait_seconds', sa.Float()),
        ('error_id', sa.Integer()),
        ('detail_json', sa.Text()),
    ],
}


def upgrade() -> None:
    for table, columns in COLUMNS.items():
        for name, kind in columns:
            op.add_column(table, sa.Column(name, kind, nullable=True))


def downgrade() -> None:
    for table, columns in COLUMNS.items():
        for name, _kind in reversed(columns):
            op.drop_column(table, name)
