from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import current_principal
from app.db import get_session
from app.db.models import JudgmentLog, ReviewProcess
from app.history import ProcessStatus, list_logs, processes_by_session, stats_by_issue, status_of

router = APIRouter(tags=["history"], dependencies=[Depends(current_principal)])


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
    # 담당자 처리 (세션 단위, /reviews 참고). 아직 손대지 않았으면 답변 대기
    process_status: ProcessStatus = ProcessStatus.WAITING
    final_verdict: Optional[str] = None
    requester: Optional[str] = None


class LogDetail(LogSummary):
    slots: dict[str, Any]
    classification: dict[str, Any]
    lookups: list[dict[str, Any]]
    response: dict[str, Any]


def _summary(log: JudgmentLog, process: Optional[ReviewProcess]) -> dict:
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
        "process_status": status_of(process),
        "final_verdict": process.final_verdict if process else None,
        "requester": process.requester if process else None,
    }


def _matches(row: dict, statuses: set[str], needle: str) -> bool:
    if statuses and row["process_status"] not in statuses:
        return False
    if not needle:
        return True
    fields = (row["question"], row["requester"], row["counterparty_name"], row["sub_vendor_name"])
    return any(needle in value.lower() for value in fields if value)


@router.get("/history", response_model=list[LogSummary], summary="판정 이력 목록")
def history(
    session_id: Optional[str] = Query(default=None),
    status: Optional[list[ProcessStatus]] = Query(default=None, description="처리 상태. 여러 번 주면 그중 하나에 해당하는 기록"),
    q: Optional[str] = Query(default=None, description="질문·요청자·상대 업체에서 찾을 말"),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_session),
):
    statuses = {s.value for s in status or []}
    needle = (q or "").strip().lower()
    if not statuses and not needle:
        logs = list_logs(db, session_id, limit, offset)
        processes = processes_by_session(db, {log.session_id for log in logs})
        return [_summary(log, processes.get(log.session_id)) for log in logs]
    # 처리 상태와 검색어는 다른 테이블과 JSON 값을 봐야 해서 전부 읽은 뒤 거른다 (기록 수가 적다)
    logs = list_logs(db, session_id, limit=None)
    processes = processes_by_session(db, {log.session_id for log in logs})
    rows = (_summary(log, processes.get(log.session_id)) for log in logs)
    return [row for row in rows if _matches(row, statuses, needle)][offset : offset + limit]


@router.get("/history/{log_id}", response_model=LogDetail, summary="판정 이력 상세")
def history_detail(log_id: int, db: Session = Depends(get_session)):
    log = db.get(JudgmentLog, log_id)
    if log is None:
        raise HTTPException(status_code=404, detail="log not found")
    process = processes_by_session(db, {log.session_id}).get(log.session_id)
    return {
        **_summary(log, process),
        "slots": log.slots,
        "classification": log.classification,
        "lookups": log.lookups,
        "response": log.response,
    }


@router.get("/stats/issues", summary="쟁점 유형별 판정 집계")
def stats(db: Session = Depends(get_session)) -> dict:
    return stats_by_issue(db)
