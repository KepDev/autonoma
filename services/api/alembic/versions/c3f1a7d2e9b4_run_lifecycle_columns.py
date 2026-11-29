"""run lifecycle columns (started_at, finished_at, cancel_requested)

Also back-fills the verify/autofix/spec_steps columns that older deployments got
from create_all but the initial revision never declared. Idempotent: only the
columns missing from the live schema are added.

Revision ID: c3f1a7d2e9b4
Revises: b0a6e9015dcd
Create Date: 2026-11-12 00:10:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c3f1a7d2e9b4'
down_revision: Union[str, None] = 'b0a6e9015dcd'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns() -> list[sa.Column]:
    return [
        sa.Column('spec_steps', sa.Text(), nullable=True),
        sa.Column('verify_status', sa.String(), nullable=False, server_default=''),
        sa.Column('verify_detail', sa.Text(), nullable=True),
        sa.Column('autofix_status', sa.String(), nullable=False, server_default=''),
        sa.Column('autofix_detail', sa.Text(), nullable=True),
        sa.Column('autofix_attempts', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('cancel_requested', sa.Boolean(), nullable=False, server_default=sa.false()),
    ]


def upgrade() -> None:
    existing = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('runs')}
    missing = [c for c in _columns() if c.name not in existing]
    if missing:
        with op.batch_alter_table('runs', schema=None) as batch_op:
            for col in missing:
                batch_op.add_column(col)


def downgrade() -> None:
    existing = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('runs')}
    with op.batch_alter_table('runs', schema=None) as batch_op:
        for name in ('cancel_requested', 'finished_at', 'started_at'):
            if name in existing:
                batch_op.drop_column(name)
