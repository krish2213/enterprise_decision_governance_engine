"""document chunks and embeddings (replaces Chroma)

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-21 18:00:00.000000
"""

import sqlalchemy as sa
from alembic import op


revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('doc_chunks',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('scope', sa.String(length=36), nullable=False),
    sa.Column('chunk_id', sa.String(length=64), nullable=False),
    sa.Column('filename', sa.String(length=255), nullable=False),
    sa.Column('chunk_index', sa.Integer(), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('embedding_json', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('scope', 'chunk_id', name='uq_doc_chunk_scope_id')
    )
    op.create_index(op.f('ix_doc_chunks_scope'), 'doc_chunks', ['scope'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_doc_chunks_scope'), table_name='doc_chunks')
    op.drop_table('doc_chunks')
