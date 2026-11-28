from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.contract_adapter import review as run_review
from app.api.deps import current_principal
from app.auth import Principal
from app.db import get_session
from app.history import save_log
from app.schemas import JudgeResponse
from app.schemas.contract import ReviewRequest

router = APIRouter(prefix="/review", tags=["review"])


@router.post(
    "",
    response_model=JudgeResponse,
    summary="팀 API 명세서 형식으로 판정 (result) 또는 되묻기 (need_info)",
    description=(
        "2번 Slots, 1번 ClassifyResult, LabeledEvidence[]를 명세서 형식 그대로 받는다. "
        "응답의 근거 아이디는 요청으로 받은 실제 chunk_id다. 내부 형식으로 직접 부르려면 POST /judge."
    ),
)
def review(
    req: ReviewRequest,
    save: bool = Query(default=True, description="판정 이력 저장 여부"),
    db: Session = Depends(get_session),
    principal: Principal = Depends(current_principal),
):
    internal_req, res = run_review(db, req)
    if save:
        save_log(db, internal_req, res, created_by=principal.id)
    return res
