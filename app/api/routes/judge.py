from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import current_principal
from app.auth import Principal
from app.db import get_session
from app.history import save_log
from app.schemas import JudgeRequest, JudgeResponse
from app.service import judge as run_judge

router = APIRouter(prefix="/judge", tags=["judge"])


@router.post("", response_model=JudgeResponse, summary="최종 판정 (result) 또는 되묻기 (need_info)")
def judge(
    req: JudgeRequest,
    save: bool = Query(default=True, description="판정 이력 저장 여부"),
    db: Session = Depends(get_session),
    principal: Principal = Depends(current_principal),
):
    res = run_judge(db, req)
    if save:
        save_log(db, req, res, created_by=principal.id)
    return res
