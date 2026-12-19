"""model capability fields

Revision ID: c9e41b7a2d58
Revises: a3f1c9d27b4e
Create Date: 2026-12-19 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c9e41b7a2d58'
down_revision: Union[str, None] = 'a3f1c9d27b4e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('model_configs', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                'provider',
                sa.String(length=32),
                nullable=False,
                server_default='other',
            )
        )
        batch_op.add_column(sa.Column('input_modalities', sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column('max_input_tokens', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('max_output_tokens', sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column(
                'thinking',
                sa.String(length=16),
                nullable=False,
                server_default='default',
            )
        )


def downgrade() -> None:
    with op.batch_alter_table('model_configs', schema=None) as batch_op:
        batch_op.drop_column('thinking')
        batch_op.drop_column('max_output_tokens')
        batch_op.drop_column('max_input_tokens')
        batch_op.drop_column('input_modalities')
        batch_op.drop_column('provider')