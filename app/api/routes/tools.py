"""Tool Calling 보조 경로. 2번 LangGraph의 Tool 노드가 도구 정의를 받아가고 실행 결과를 돌려받는다."""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import current_principal
from app.db import get_session
from app.lookup import TOOL_DEFINITIONS, call_tool
from app.lookup.mapping import ISSUE_LOOKUPS, LOOKUP_SPECS, RISK_LOOKUPS

router = APIRouter(prefix="/tools", tags=["tools"], dependencies=[Depends(current_principal)])


class ToolCall(BaseModel):
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ToolCallBatch(BaseModel):
    calls: list[ToolCall]


@router.get("/definitions", summary="사내 조회 도구 정의 (Anthropic tool 형식)")
def definitions() -> list[dict]:
    return TOOL_DEFINITIONS


@router.get("/mapping", summary="쟁점·이탈 요인 → 조회 룰 매핑")
def mapping() -> dict:
    return {
        "issues": {k.value: v for k, v in ISSUE_LOOKUPS.items()},
        "risk_factors": {k.value: v for k, v in RISK_LOOKUPS.items()},
        "specs": LOOKUP_SPECS,
    }


@router.post("/call", summary="도구 실행 (단건)")
def call(body: ToolCall, db: Session = Depends(get_session)) -> dict:
    try:
        return call_tool(db, body.name, body.arguments)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except TypeError as e:
        raise HTTPException(status_code=422, detail=f"invalid arguments: {e}")


@router.post("/call/batch", summary="도구 실행 (병렬 호출 결과를 한 번에)")
def call_batch(body: ToolCallBatch, db: Session = Depends(get_session)) -> list[dict]:
    out = []
    for c in body.calls:
        try:
            out.append({"name": c.name, "ok": True, "result": call_tool(db, c.name, c.arguments)})
        except (KeyError, TypeError) as e:
            out.append({"name": c.name, "ok": False, "error": str(e)})
    return out
