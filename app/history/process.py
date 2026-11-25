"""검토(세션)별 담당자 처리 기록: 처리 상태·최종 판정, 요청자, 메모."""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ReviewMemo, ReviewProcess
from app.schemas import Verdict


class ProcessStatus(str, Enum):
    WAITING = "답변 대기"
    REVIEWING = "검토 중"
    ASKING_REQUESTER = "요청자 확인 중"
    DONE = "답변 완료"


class MemoTag(str, Enum):
    CHECK = "확인 필요"
    APPROVAL_BASIS = "승인 근거"
    NOTE = "참고"


# 처리 기록이 없거나 상태를 아직 저장하지 않은 검토의 상태
INITIAL_STATUS = ProcessStatus.WAITING


def status_of(process: ReviewProcess | None) -> str:
    return (process.status if process else None) or INITIAL_STATUS.value


def get_process(db: Session, session_id: str) -> ReviewProcess | None:
    return db.scalar(select(ReviewProcess).where(ReviewProcess.session_id == session_id))


def processes_by_session(db: Session, session_ids: Iterable[str] | None = None) -> dict[str, ReviewProcess]:
    """세션 id → 처리 기록. session_ids를 주지 않으면 전부."""
    stmt = select(ReviewProcess)
    if session_ids is not None:
        ids = set(session_ids)
        if not ids:
            return {}
        stmt = stmt.where(ReviewProcess.session_id.in_(ids))
    return {p.session_id: p for p in db.scalars(stmt).all()}


def _get_or_create(db: Session, session_id: str) -> ReviewProcess:
    process = get_process(db, session_id)
    if process is None:
        process = ReviewProcess(session_id=session_id)
        db.add(process)
    return process


def save_process(
    db: Session, session_id: str, status: ProcessStatus, final_verdict: Verdict | None, saved_by: str | None
) -> ReviewProcess:
    process = _get_or_create(db, session_id)
    process.status = status.value
    process.final_verdict = final_verdict.value if final_verdict else None
    process.saved_by = (saved_by or "").strip() or None
    process.saved_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(process)
    return process


def save_requester(db: Session, session_id: str, requester: str | None) -> ReviewProcess:
    process = _get_or_create(db, session_id)
    process.requester = (requester or "").strip() or None
    db.commit()
    db.refresh(process)
    return process


def add_memo(db: Session, session_id: str, author: str, text: str, tag: MemoTag) -> ReviewMemo:
    memo = ReviewMemo(session_id=session_id, author=author.strip(), text=text.strip(), tag=tag.value)
    db.add(memo)
    db.commit()
    db.refresh(memo)
    return memo


def list_memos(db: Session, session_id: str) -> list[ReviewMemo]:
    stmt = select(ReviewMemo).where(ReviewMemo.session_id == session_id).order_by(ReviewMemo.created_at, ReviewMemo.id)
    return list(db.scalars(stmt).all())


def memos_by_session(db: Session) -> dict[str, list[ReviewMemo]]:
    grouped: dict[str, list[ReviewMemo]] = {}
    for memo in db.scalars(select(ReviewMemo).order_by(ReviewMemo.created_at, ReviewMemo.id)).all():
        grouped.setdefault(memo.session_id, []).append(memo)
    return grouped
