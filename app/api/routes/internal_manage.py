"""사내 현황 관리 API: 수탁사·계약 조건·재수탁사·처리방침 공개 여부를 고치고, 변경 이력을 본다.

| 누가 | 할 수 있는 것 |
| --- | --- |
| 담당자, 관리자 (로그인한 사람) | 수탁사 추가·수정, 재수탁사 추가·수정·삭제 |
| 관리자 | 위에 더해 변경 이력 조회 |
| 다른 서버(X-Service-Token) | 못 고친다 (403). 누가 바꿨는지 남겨야 한다 |

조회(GET /internal/vendors 등)는 routes/internal.py에 있다.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app import internal_manage as manage
from app.api.deps import require_admin, require_user
from app.auth import Principal
from app.db import get_session

router = APIRouter(prefix="/internal", tags=["internal-manage"])

ReEntrustment = Literal["허용", "사전 서면 동의", "금지"]
Storage = Literal["국내", "해외"]
VendorStatus = Literal["등록", "미등록", "종료"]

NAME_MAX = 100
SERVICE_MAX = 50
SUB_SERVICE_MAX = 100
ITEM_MAX = 50
ITEMS_MAX = 30


def _not_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("빈 값은 쓸 수 없습니다.")
    return value


class ContractIn(BaseModel):
    re_entrustment: ReEntrustment
    overseas_transfer_allowed: bool
    ai_training_allowed: bool
    clause_ref: Optional[str] = Field(default=None, max_length=50)

    @field_validator("clause_ref")
    @classmethod
    def _clause(cls, value: Optional[str]) -> Optional[str]:
        return (value or "").strip() or None


class VendorCreate(BaseModel):
    name: str = Field(min_length=1, max_length=NAME_MAX)
    service: str = Field(min_length=1, max_length=SERVICE_MAX)
    data_items: list[str] = Field(default_factory=list, max_length=ITEMS_MAX)
    storage_location: Storage
    status: VendorStatus = "등록"
    contract: Optional[ContractIn] = None
    disclosed: bool = False

    _name = field_validator("name", "service")(_not_blank)

    @field_validator("data_items")
    @classmethod
    def _items(cls, value: list[str]) -> list[str]:
        if any(len(item) > ITEM_MAX for item in value):
            raise ValueError(f"처리 항목은 하나에 {ITEM_MAX}자까지 적을 수 있습니다.")
        return value


class VendorUpdate(BaseModel):
    """보낸 값만 바뀐다. 이름은 바꿀 수 없다."""

    service: Optional[str] = Field(default=None, min_length=1, max_length=SERVICE_MAX)
    data_items: Optional[list[str]] = Field(default=None, max_length=ITEMS_MAX)
    storage_location: Optional[Storage] = None
    status: Optional[VendorStatus] = None
    contract: Optional[ContractIn] = None
    disclosed: Optional[bool] = None

    @field_validator("service")
    @classmethod
    def _service(cls, value: Optional[str]) -> Optional[str]:
        return value if value is None else _not_blank(value)

    @field_validator("data_items")
    @classmethod
    def _items(cls, value: Optional[list[str]]) -> Optional[list[str]]:
        if value and any(len(item) > ITEM_MAX for item in value):
            raise ValueError(f"처리 항목은 하나에 {ITEM_MAX}자까지 적을 수 있습니다.")
        return value


class SubCreate(BaseModel):
    name: str = Field(min_length=1, max_length=NAME_MAX)
    service: str = Field(min_length=1, max_length=SUB_SERVICE_MAX)
    storage_location: Storage
    consented_at: Optional[date] = None
    disclosed: bool = False

    _name = field_validator("name", "service")(_not_blank)


class SubUpdate(BaseModel):
    """보낸 값만 바뀐다. consented_at을 null로 보내면 동의 전으로 돌린다."""

    service: Optional[str] = Field(default=None, min_length=1, max_length=SUB_SERVICE_MAX)
    storage_location: Optional[Storage] = None
    consented_at: Optional[date] = None
    disclosed: Optional[bool] = None

    @field_validator("service")
    @classmethod
    def _service(cls, value: Optional[str]) -> Optional[str]:
        return value if value is None else _not_blank(value)


class ChangeItem(BaseModel):
    field: str
    before: Optional[str]
    after: Optional[str]


class ChangeOut(BaseModel):
    id: int
    target_type: str
    target_name: str
    vendor_name: str
    action: str
    changes: list[ChangeItem]
    actor_id: Optional[str]
    actor_name: str
    created_at: datetime


def _sent(body: BaseModel, *, nullable: tuple[str, ...] = ()) -> dict[str, Any]:
    """요청에 실제로 들어 있던 값만. null은 nullable에 적힌 칸에서만 "비운다"는 뜻으로 받고 나머지는 안 보낸 것으로 본다."""
    data = body.model_dump(exclude_unset=True)
    return {key: value for key, value in data.items() if value is not None or key in nullable}


def _run(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except manage.ManageError as error:
        raise HTTPException(status_code=error.status, detail=error.message) from error


@router.post("/vendors", status_code=201, summary="수탁사 추가")
def create_vendor(body: VendorCreate, db: Session = Depends(get_session), me: Principal = Depends(require_user)) -> dict:
    vendor = _run(
        manage.create_vendor, db, me,
        name=body.name, service=body.service, data_items=body.data_items, storage_location=body.storage_location,
        status=body.status, contract=body.contract.model_dump() if body.contract else None, disclosed=body.disclosed,
    )
    return manage.vendor_row(db, vendor)


@router.patch("/vendors/{name}", summary="수탁사·계약 조건·처리방침 공개 여부 변경")
def update_vendor(name: str, body: VendorUpdate, db: Session = Depends(get_session), me: Principal = Depends(require_user)) -> dict:
    return manage.vendor_row(db, _run(manage.update_vendor, db, me, name, _sent(body)))


@router.post("/vendors/{name}/subcontractors", status_code=201, summary="재수탁사 추가")
def add_subcontractor(name: str, body: SubCreate, db: Session = Depends(get_session), me: Principal = Depends(require_user)) -> dict:
    vendor = _run(
        manage.add_subcontractor, db, me, name,
        name=body.name, service=body.service, storage_location=body.storage_location, consented_at=body.consented_at, disclosed=body.disclosed,
    )
    return manage.vendor_row(db, vendor)


@router.patch("/vendors/{name}/subcontractors/{sub_name}", summary="재수탁사 변경")
def update_subcontractor(name: str, sub_name: str, body: SubUpdate, db: Session = Depends(get_session),
                         me: Principal = Depends(require_user)) -> dict:
    change = _sent(body, nullable=("consented_at",))
    return manage.vendor_row(db, _run(manage.update_subcontractor, db, me, name, sub_name, change))


@router.delete("/vendors/{name}/subcontractors/{sub_name}", status_code=204, summary="재수탁사 삭제")
def remove_subcontractor(name: str, sub_name: str, db: Session = Depends(get_session), me: Principal = Depends(require_user)):
    _run(manage.remove_subcontractor, db, me, name, sub_name)
    return Response(status_code=204)


@router.get("/changes", response_model=list[ChangeOut], summary="사내 현황 변경 이력 (관리자, 최신순)")
def changes(vendor: Optional[str] = Query(default=None, description="이 수탁사와 그 재수탁사의 변경만"),
            limit: int = Query(default=50, ge=1, le=200), offset: int = Query(default=0, ge=0),
            db: Session = Depends(get_session), _admin: Principal = Depends(require_admin)):
    return manage.list_changes(db, vendor_name=vendor, limit=limit, offset=offset)
