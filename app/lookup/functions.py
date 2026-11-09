"""사내 조회 함수 6종. LLM Tool Calling과 룰 매핑 양쪽에서 같은 함수를 쓴다.

| 함수 | 입력 | 반환 |
| --- | --- | --- |
| get_vendor | 업체명 | 등록 여부, 위탁 업무, 처리 항목, 보관 위치, 계약 기간 |
| get_vendor_contract | 업체명 | 재위탁 조건, 국외 이전·AI 학습 허용 여부 |
| get_subcontractors | 수탁사명 | 재수탁 업체 목록, 위탁 업무, 보관 위치, 동의일 |
| get_partner | 판매자명 | 제공 항목, 동의받은 제공 목적 |
| check_policy_disclosure | 업체·판매자명 | 처리방침에 수탁자·재수탁자·제공받는 자로 공개됐는지 |
| get_consent_status | 수집 경로, 목적 | 마케팅 수신·제3자 제공 동의 보유 여부, 동의일 |
"""
from __future__ import annotations

from typing import Any, Callable, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Consent, Partner, PolicyDisclosure, Subcontractor, Vendor, VendorContract
from app.schemas import LookupRecord


class LookupResult(dict):
    """조회 결과. found 플래그를 함께 들고 다닌다."""

    def __init__(self, found: bool, **data: Any):
        super().__init__(**data)
        self.found = found


def _norm(name: Optional[str]) -> str:
    return (name or "").strip().replace(" ", "").lower()


def _find_vendor(db: Session, name: Optional[str]) -> Optional[Vendor]:
    if not name:
        return None
    key = _norm(name)
    for v in db.scalars(select(Vendor)).all():
        if _norm(v.name) == key:
            return v
    return None


def get_vendor(db: Session, vendor_name: str) -> LookupResult:
    v = _find_vendor(db, vendor_name)
    if v is None:
        return LookupResult(False, vendor_name=vendor_name, registered=False, status="미등록")
    return LookupResult(
        True,
        vendor_name=v.name,
        registered=v.status == "등록",
        status=v.status,
        service=v.service,
        data_items=list(v.data_items or []),
        storage_location=v.storage_location,
        contract_start=v.contract_start.isoformat() if v.contract_start else None,
        contract_end=v.contract_end.isoformat() if v.contract_end else None,
    )


def get_vendor_contract(db: Session, vendor_name: str) -> LookupResult:
    v = _find_vendor(db, vendor_name)
    if v is None or v.contract is None:
        return LookupResult(False, vendor_name=vendor_name, has_contract=False)
    c: VendorContract = v.contract
    return LookupResult(
        True,
        vendor_name=v.name,
        has_contract=True,
        re_entrustment=c.re_entrustment,
        overseas_transfer_allowed=c.overseas_transfer_allowed,
        ai_training_allowed=c.ai_training_allowed,
        clause_ref=c.clause_ref,
    )


def get_subcontractors(db: Session, vendor_name: str) -> LookupResult:
    v = _find_vendor(db, vendor_name)
    if v is None:
        return LookupResult(False, vendor_name=vendor_name, subcontractors=[])
    subs = [
        {
            "name": s.name,
            "service": s.service,
            "storage_location": s.storage_location,
            "consented_at": s.consented_at.isoformat() if s.consented_at else None,
        }
        for s in v.subcontractors
    ]
    return LookupResult(True, vendor_name=v.name, subcontractors=subs)


def get_partner(db: Session, partner_name: str) -> LookupResult:
    key = _norm(partner_name)
    for p in db.scalars(select(Partner)).all():
        if _norm(p.name) == key:
            return LookupResult(
                True,
                partner_name=p.name,
                status=p.status,
                provided_items=list(p.provided_items or []),
                provision_purposes=list(p.provision_purposes or []),
            )
    return LookupResult(False, partner_name=partner_name)


def check_policy_disclosure(db: Session, entity_name: str, role: Optional[str] = None) -> LookupResult:
    key = _norm(entity_name)
    rows = [d for d in db.scalars(select(PolicyDisclosure)).all() if _norm(d.entity_name) == key]
    if role:
        rows = [d for d in rows if d.role == role]
    disclosed = [
        {
            "role": d.role,
            "description": d.description,
            "items": list(d.items or []),
            "revised_at": d.revised_at.isoformat() if d.revised_at else None,
        }
        for d in rows
    ]
    return LookupResult(bool(rows), entity_name=entity_name, disclosed=bool(rows), roles=[d["role"] for d in disclosed], entries=disclosed)


def get_consent_status(
    db: Session, collection_channel: Optional[str] = None, purpose: str = "마케팅"
) -> LookupResult:
    """purpose: '마케팅' 또는 제3자 제공 목적 문구 (예: '주문 상품 배송·교환')."""
    stmt = select(Consent)
    if collection_channel:
        stmt = stmt.where(Consent.collection_channel == collection_channel)
    rows = db.scalars(stmt).all()
    if not rows:
        return LookupResult(False, collection_channel=collection_channel, purpose=purpose, channels=[])
    channels = []
    for c in rows:
        if purpose == "마케팅":
            consented = c.marketing_consent
        else:
            consented = any(_norm(purpose) in _norm(p) or _norm(p) in _norm(purpose) for p in (c.third_party_purposes or []))
        channels.append(
            {
                "collection_channel": c.collection_channel,
                "consented": consented,
                "marketing_channels": list(c.marketing_channels or []),
                "third_party_purposes": list(c.third_party_purposes or []),
                "customer_count": c.customer_count,
                "consented_since": c.consented_since.isoformat() if c.consented_since else None,
            }
        )
    consented_channels = [ch["collection_channel"] for ch in channels if ch["consented"]]
    return LookupResult(
        True,
        collection_channel=collection_channel,
        purpose=purpose,
        channels=channels,
        all_consented=all(ch["consented"] for ch in channels),
        any_consented=bool(consented_channels),
        consented_channels=consented_channels,
        not_consented_channels=[ch["collection_channel"] for ch in channels if not ch["consented"]],
    )


LOOKUP_FUNCTIONS: dict[str, Callable[..., LookupResult]] = {
    "get_vendor": get_vendor,
    "get_vendor_contract": get_vendor_contract,
    "get_subcontractors": get_subcontractors,
    "get_partner": get_partner,
    "check_policy_disclosure": check_policy_disclosure,
    "get_consent_status": get_consent_status,
}


class LookupRecorder:
    """조회 실행 + 기록. 같은 (함수, 인자) 조회는 한 번만 실행한다."""

    def __init__(self, db: Session):
        self.db = db
        self.records: list[LookupRecord] = []
        self._cache: dict[tuple, LookupResult] = {}

    def call(self, function: str, **args: Any) -> LookupResult:
        key = (function, tuple(sorted(args.items())))
        if key in self._cache:
            return self._cache[key]
        fn = LOOKUP_FUNCTIONS[function]
        result = fn(self.db, **args)
        self._cache[key] = result
        self.records.append(LookupRecord(function=function, args=dict(args), found=result.found, result=dict(result)))
        return result

    def count_rows(self) -> int:
        return int(self.db.scalar(select(func.count()).select_from(Vendor)) or 0)
