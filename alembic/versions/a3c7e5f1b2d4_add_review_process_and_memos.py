"""add review process and memos

Revision ID: a3c7e5f1b2d4
Revises: 1fe9dec136b7
Create Date: 2026-11-25 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a3c7e5f1b2d4'
down_revision: Union[str, Sequence[str], None] = '1fe9dec136b7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('review_processes',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('session_id', sa.String(length=100), nullable=False),
    sa.Column('requester', sa.String(length=100), nullable=True, comment='누가 물어봤는지 (예: 마케팅팀 홍길동)'),
    sa.Column('status', sa.String(length=20), nullable=True, comment='답변 대기 / 검토 중 / 요청자 확인 중 / 답변 완료. None이면 아직 저장 전(답변 대기)'),
    sa.Column('final_verdict', sa.String(length=20), nullable=True, comment='담당자가 정한 최종 판정'),
    sa.Column('saved_by', sa.String(length=100), nullable=True, comment='처리 상태를 저장한 사람'),
    sa.Column('saved_at', sa.DateTime(timezone=True), nullable=True, comment='처리 상태를 저장한 시각'),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('review_processes', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_review_processes_session_id'), ['session_id'], unique=True)
        batch_op.create_index(batch_op.f('ix_review_processes_status'), ['status'], unique=False)

    op.create_table('review_memos',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('session_id', sa.String(length=100), nullable=False),
    sa.Column('author', sa.String(length=100), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('tag', sa.String(length=20), nullable=False, comment='확인 필요 / 승인 근거 / 참고'),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('review_memos', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_review_memos_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_review_memos_session_id'), ['session_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('review_memos', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_review_memos_session_id'))
        batch_op.drop_index(batch_op.f('ix_review_memos_created_at'))

    op.drop_table('review_memos')
    with op.batch_alter_table('review_processes', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_review_processes_status'))
        batch_op.drop_index(batch_op.f('ix_review_processes_session_id'))

    op.drop_table('review_processes')
