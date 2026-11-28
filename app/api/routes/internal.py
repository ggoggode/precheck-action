"""사내 조회 API. 룰 매핑·Tool Calling이 쓰는 함수를 그대로 HTTP로 노출한다 (디버깅·데모용)."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_principal
from app.db import get_session
from app.db.models import Consent, Partner, Vendor
from app.lookup.functions import (
    check_policy_disclosure,
    get_consent_status,
    get_partner,
    get_subcontractors,
    get_vendor,
    get_vendor_contract,
)

router = APIRouter(prefix="/internal", tags=["internal"], dependencies=[Depends(current_principal)])


def _or_404(result):
    if not result.found:
        raise HTTPException(status_code=404, detail=dict(result))
    return dict(result)


@router.get("/vendors", summary="수탁사 목록")
def vendors(db: Session = Depends(get_session)) -> list[dict]:
    return [
        {
            "name": v.name,
            "service": v.service,
            "status": v.status,
            "storage_location": v.storage_location,
            "re_entrustment": v.contract.re_entrustment if v.contract else None,
            "overseas_transfer_allowed": v.contract.overseas_transfer_allowed if v.contract else None,
            "ai_training_allowed": v.contract.ai_training_allowed if v.contract else None,
            "subcontractors": [s.name for s in v.subcontractors],
        }
        for v in db.scalars(select(Vendor).order_by(Vendor.name)).all()
    ]


@router.get("/vendors/{name}", summary="수탁사 상세")
def vendor(name: str, db: Session = Depends(get_session)) -> dict:
    return _or_404(get_vendor(db, name))


@router.get("/vendors/{name}/contract", summary="위탁 계약 조건")
def vendor_contract(name: str, db: Session = Depends(get_session)) -> dict:
    return _or_404(get_vendor_contract(db, name))


@router.get("/vendors/{name}/subcontractors", summary="재수탁 현황")
def subcontractors(name: str, db: Session = Depends(get_session)) -> dict:
    return _or_404(get_subcontractors(db, name))


@router.get("/partners", summary="입점 판매자 목록")
def partners(db: Session = Depends(get_session)) -> list[dict]:
    return [
        {"name": p.name, "provided_items": p.provided_items, "provision_purposes": p.provision_purposes}
        for p in db.scalars(select(Partner).order_by(Partner.name)).all()
    ]


@router.get("/partners/{name}", summary="입점 판매자 상세")
def partner(name: str, db: Session = Depends(get_session)) -> dict:
    return _or_404(get_partner(db, name))


@router.get("/disclosures/{name}", summary="처리방침 공개 여부")
def disclosure(name: str, role: Optional[str] = None, db: Session = Depends(get_session)) -> dict:
    return dict(check_policy_disclosure(db, name, role))


@router.get("/consents", summary="수집 경로별 동의 현황")
def consents(
    collection_channel: Optional[str] = None, purpose: str = "마케팅", db: Session = Depends(get_session)
) -> dict:
    return dict(get_consent_status(db, collection_channel, purpose))


@router.get("/consents/channels", summary="수집 경로 목록")
def channels(db: Session = Depends(get_session)) -> list[str]:
    return [c.collection_channel for c in db.scalars(select(Consent)).all()]
