"""판정 이력 저장 + 쟁점 유형별 집계."""
from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import JudgmentLog
from app.schemas import JudgeRequest, JudgeResult, NeedInfo


def save_log(db: Session, req: JudgeRequest, res: JudgeResult | NeedInfo, created_by: str | None = None) -> JudgmentLog:
    is_result = isinstance(res, JudgeResult)
    log = JudgmentLog(
        session_id=req.session_id,
        question=req.question,
        slots=req.slots.model_dump(mode="json"),
        classification=req.classification.model_dump(mode="json"),
        lookups=[r.model_dump(mode="json") for r in res.lookups],
        response_type=res.type,
        verdict=res.verdict.value if is_result else None,
        per_issue=[p.model_dump(mode="json") for p in res.per_issue] if is_result else [],
        response=res.model_dump(mode="json"),
        internal_enabled=res.internal_enabled if is_result else True,
        created_by=created_by,
    )
    db.add(log)
    db.commit()
    db.refresh(log)
    return log


def list_logs(db: Session, session_id: str | None = None, limit: int | None = 50, offset: int = 0) -> list[JudgmentLog]:
    """최신순. limit이 None이면 전부."""
    stmt = select(JudgmentLog).order_by(JudgmentLog.created_at.desc(), JudgmentLog.id.desc())
    if session_id:
        stmt = stmt.where(JudgmentLog.session_id == session_id)
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    return list(db.scalars(stmt).all())


def stats_by_issue(db: Session) -> dict[str, Any]:
    """쟁점 유형별 판정 분포 + 전체 분포 + need_info 비율."""
    logs = db.scalars(select(JudgmentLog)).all()
    by_issue: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    overall: dict[str, int] = defaultdict(int)
    need_info = 0
    for log in logs:
        if log.response_type == "need_info":
            need_info += 1
            continue
        overall[log.verdict or "?"] += 1
        for p in log.per_issue:
            by_issue[p["issue"]][p["verdict"]] += 1
    total = int(db.scalar(select(func.count()).select_from(JudgmentLog)) or 0)
    return {
        "total": total,
        "need_info": need_info,
        "overall": dict(overall),
        "by_issue": {k: dict(v) for k, v in by_issue.items()},
    }
