"""검토(세션)별 담당자 처리: 처리 상태·최종 판정, 요청자, 메모.

판정 이력(/history)과는 session_id로 묶인다. 판정 이력이 아직 없는 세션(되묻기 중)에도 남길 수 있다.
"""
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.api.deps import current_principal
from app.db import get_session
from app.db.models import ReviewMemo, ReviewProcess
from app.history import (
    MemoTag,
    ProcessStatus,
    add_memo,
    get_process,
    list_memos,
    memos_by_session,
    processes_by_session,
    save_process,
    save_requester,
)
from app.schemas import Verdict

router = APIRouter(prefix="/reviews", tags=["reviews"], dependencies=[Depends(current_principal)])


class ProcessOut(BaseModel):
    status: ProcessStatus
    final_verdict: Optional[str]
    saved_at: datetime
    saved_by: Optional[str]


class MemoOut(BaseModel):
    id: int
    author: str
    text: str
    tag: MemoTag
    created_at: datetime


class ReviewRecordOut(BaseModel):
    session_id: str
    requester: Optional[str] = None
    # 담당자가 처리 상태를 아직 저장하지 않았으면 None (= 답변 대기)
    process: Optional[ProcessOut] = None
    memos: list[MemoOut] = []


class ProcessIn(BaseModel):
    status: ProcessStatus
    final_verdict: Optional[Verdict] = None
    saved_by: Optional[str] = Field(default=None, max_length=100)


class RequesterIn(BaseModel):
    requester: Optional[str] = Field(default=None, max_length=100)


class MemoIn(BaseModel):
    author: str = Field(max_length=100)
    text: str = Field(max_length=2000)
    tag: MemoTag

    @field_validator("author", "text")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("비어 있을 수 없다")
        return value


def _memo(memo: ReviewMemo) -> dict:
    return {"id": memo.id, "author": memo.author, "text": memo.text, "tag": memo.tag, "created_at": memo.created_at}


def _record(session_id: str, process: ReviewProcess | None, memos: list[ReviewMemo]) -> dict:
    saved = process is not None and process.status is not None
    return {
        "session_id": session_id,
        "requester": process.requester if process else None,
        "process": {
            "status": process.status,
            "final_verdict": process.final_verdict,
            "saved_at": process.saved_at,
            "saved_by": process.saved_by,
        }
        if saved
        else None,
        "memos": [_memo(m) for m in memos],
    }


@router.get("", response_model=list[ReviewRecordOut], summary="처리 기록이나 메모가 있는 검토 전체")
def list_reviews(db: Session = Depends(get_session)):
    processes = processes_by_session(db)
    memos = memos_by_session(db)
    session_ids = sorted(processes.keys() | memos.keys())
    return [_record(sid, processes.get(sid), memos.get(sid, [])) for sid in session_ids]


@router.get("/{session_id}", response_model=ReviewRecordOut, summary="검토 한 건의 처리 기록. 없으면 빈 기록")
def get_review(session_id: str, db: Session = Depends(get_session)):
    return _record(session_id, get_process(db, session_id), list_memos(db, session_id))


@router.put("/{session_id}/process", response_model=ReviewRecordOut, summary="처리 상태와 최종 판정 저장")
def put_process(session_id: str, body: ProcessIn, db: Session = Depends(get_session)):
    process = save_process(db, session_id, body.status, body.final_verdict, body.saved_by)
    return _record(session_id, process, list_memos(db, session_id))


@router.put("/{session_id}/requester", response_model=ReviewRecordOut, summary="요청자(누가 물어봤는지) 저장")
def put_requester(session_id: str, body: RequesterIn, db: Session = Depends(get_session)):
    process = save_requester(db, session_id, body.requester)
    return _record(session_id, process, list_memos(db, session_id))


@router.get("/{session_id}/memos", response_model=list[MemoOut], summary="담당자 메모 목록 (오래된 것부터)")
def get_memos(session_id: str, db: Session = Depends(get_session)):
    return [_memo(m) for m in list_memos(db, session_id)]


@router.post("/{session_id}/memos", response_model=MemoOut, status_code=201, summary="담당자 메모 추가")
def post_memo(session_id: str, body: MemoIn, db: Session = Depends(get_session)):
    return _memo(add_memo(db, session_id, body.author, body.text, body.tag))
