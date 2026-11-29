"""add internal change history

Revision ID: d7a2c4e6f8b1
Revises: c5e1a7d3b9f2
Create Date: 2026-11-29 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd7a2c4e6f8b1'
down_revision: Union[str, Sequence[str], None] = 'c5e1a7d3b9f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('internal_changes',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('target_type', sa.String(length=20), nullable=False, comment='수탁사 / 재수탁사'),
    sa.Column('target_name', sa.String(length=100), nullable=False, comment='바뀐 대상의 이름'),
    sa.Column('vendor_name', sa.String(length=100), nullable=False, comment='대상이 속한 수탁사 (수탁사면 자기 이름)'),
    sa.Column('action', sa.String(length=10), nullable=False, comment='추가 / 수정 / 삭제'),
    sa.Column('changes', sa.JSON(), nullable=False, comment='[{field, before, after}] 바뀐 항목만'),
    sa.Column('actor_id', sa.String(length=20), nullable=True, comment='바꾼 사람의 사번'),
    sa.Column('actor_name', sa.String(length=50), nullable=False, comment='바꾼 당시의 이름'),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('internal_changes', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_internal_changes_actor_id'), ['actor_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_internal_changes_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_internal_changes_target_name'), ['target_name'], unique=False)
        batch_op.create_index(batch_op.f('ix_internal_changes_vendor_name'), ['vendor_name'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('internal_changes', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_internal_changes_vendor_name'))
        batch_op.drop_index(batch_op.f('ix_internal_changes_target_name'))
        batch_op.drop_index(batch_op.f('ix_internal_changes_created_at'))
        batch_op.drop_index(batch_op.f('ix_internal_changes_actor_id'))

    op.drop_table('internal_changes')
