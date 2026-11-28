"""add users and judgment log author

Revision ID: c5e1a7d3b9f2
Revises: a3c7e5f1b2d4
Create Date: 2026-11-28 22:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c5e1a7d3b9f2'
down_revision: Union[str, Sequence[str], None] = 'a3c7e5f1b2d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('users',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('employee_no', sa.String(length=20), nullable=False, comment='사번 (로그인 아이디)'),
    sa.Column('name', sa.String(length=50), nullable=False),
    sa.Column('dept', sa.String(length=50), nullable=False),
    sa.Column('role', sa.String(length=20), nullable=False, comment='admin(관리자) / manager(개인정보 담당자)'),
    sa.Column('password_hash', sa.String(length=200), nullable=False),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_users_employee_no'), ['employee_no'], unique=True)

    with op.batch_alter_table('judgment_logs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('created_by', sa.String(length=20), nullable=True, comment='검토를 요청한 사람의 사번'))
        batch_op.create_index(batch_op.f('ix_judgment_logs_created_by'), ['created_by'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('judgment_logs', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_judgment_logs_created_by'))
        batch_op.drop_column('created_by')

    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_users_employee_no'))

    op.drop_table('users')
