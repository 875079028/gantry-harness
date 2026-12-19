"""conversation permission_mode

Revision ID: a3f1c9d27b4e
Revises: 212404a769ea
Create Date: 2026-12-19 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a3f1c9d27b4e'
down_revision: Union[str, None] = '212404a769ea'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('conversations', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                'permission_mode',
                sa.String(length=16),
                nullable=False,
                server_default='ask',
            )
        )


def downgrade() -> None:
    with op.batch_alter_table('conversations', schema=None) as batch_op:
        batch_op.drop_column('permission_mode')