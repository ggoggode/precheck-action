"""관리자: 법령 최신화. 국가법령정보 API에서 최신 법령을 다시 받아 지식베이스에 반영하고, 바뀐 조문을 알려 준다."""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import BaseModel

from app import kb_client
from app.api.deps import require_admin

router = APIRouter(prefix="/admin/laws", tags=["admin"], dependencies=[Depends(require_admin)])

JOB_ID = r"^job_[0-9a-f]{8,64}$"


class LawSyncJob(BaseModel):
    job_id: str
    status: Literal["queued", "running", "done", "failed"]
    stage: Optional[str] = None
    chunk_count: Optional[int] = None
    changed_articles: Optional[list[str]] = None
    error: Optional[str] = None


def _job(raw: dict) -> LawSyncJob:
    return LawSyncJob(**{k: raw.get(k) for k in LawSyncJob.model_fields})


@router.post("/sync", response_model=LawSyncJob, status_code=202, summary="법령 최신화 시작")
def start_sync():
    """이미 진행 중인 최신화가 있으면 kb가 그 작업을 돌려준다 (한 번에 하나만 돈다)."""
    try:
        accepted = kb_client.start_law_sync()
        return _job(kb_client.law_sync_job(accepted["job_id"]))
    except (kb_client.KbError, KeyError) as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(e) or "법령 최신화를 시작하지 못했습니다.") from e


@router.get("/sync/{job_id}", response_model=LawSyncJob, summary="법령 최신화 진행 상태")
def sync_status(job_id: str = Path(pattern=JOB_ID)):
    try:
        return _job(kb_client.law_sync_job(job_id))
    except kb_client.KbError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(e)) from e
