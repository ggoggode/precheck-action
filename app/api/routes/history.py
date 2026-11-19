from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.history import list_logs, stats_by_issue

router = APIRouter(tags=["history"])


class IssueVerdict(BaseModel):
    """쟁점 하나의 판정과 그 이유."""

    issue: str
    verdict: str
    reason: str = ""


class LogSummary(BaseModel):
    id: int
    session_id: str
    question: str
    response_type: str
    verdict: Optional[str]
    issues: list[str]
    internal_enabled: bool
    created_at: datetime
    # 목록에서도 업체 보여준다
    counterparty_name: Optional[str] = None
    sub_vendor_name: Optional[str] = None
    # 최종 판정은 쟁점별 판정 중 가장 엄격한 것이다. 어느 쟁점 때문인지 목록에서 보이게 한다
    per_issue: list[IssueVerdict] = []
    # 되물은 기록이면 그때 물은 질문
    need_info_question: Optional[str] = None


class LogDetail(LogSummary):
    slots: dict[str, Any]
    classification: dict[str, Any]
    lookups: list[dict[str, Any]]
    response: dict[str, Any]


def _summary(log) -> dict:
    slots = log.slots or {}
    return {
        "counterparty_name": slots.get("counterparty_name"),
        "sub_vendor_name": slots.get("sub_vendor_name"),
        "per_issue": [
            {"issue": p["issue"], "verdict": p.get("verdict", ""), "reason": p.get("reason", "")} for p in log.per_issue
        ],
        "need_info_question": (log.response or {}).get("question") if log.response_type == "need_info" else None,
        "id": log.id,
        "session_id": log.session_id,
        "question": log.question,
        "response_type": log.response_type,
        "verdict": log.verdict,
        "issues": [p["issue"] for p in log.per_issue],
        "internal_enabled": log.internal_enabled,
        "created_at": log.created_at,
    }


@router.get("/history", response_model=list[LogSummary], summary="판정 이력 목록")
def history(
    session_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, le=500),
    db: Session = Depends(get_session),
):
    return [_summary(log) for log in list_logs(db, session_id, limit)]


@router.get("/history/{log_id}", response_model=LogDetail, summary="판정 이력 상세")
def history_detail(log_id: int, db: Session = Depends(get_session)):
    from fastapi import HTTPException

    from app.db.models import JudgmentLog

    log = db.get(JudgmentLog, log_id)
    if log is None:
        raise HTTPException(status_code=404, detail="log not found")
    return {**_summary(log), "slots": log.slots, "classification": log.classification, "lookups": log.lookups, "response": log.response}


@router.get("/stats/issues", summary="쟁점 유형별 판정 집계")
def stats(db: Session = Depends(get_session)) -> dict:
    return stats_by_issue(db)
