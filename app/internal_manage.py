"""사내 현황 관리: 수탁사, 위탁 계약 조건, 재수탁사, 처리방침 공개 여부를 고치고 변경 이력을 남긴다.

판정은 요청마다 이 값을 다시 읽으므로, 여기서 고치면 다음 검토부터 바로 반영된다.

변경 이력은 고친 코드가 직접 적지 않는다. 고치기 전·후의 상태를 같은 함수(vendor_state, sub_state)로
읽어 비교해서 달라진 항목만 남긴다. 고칠 수 있는 값이 늘어도 상태 함수에만 더하면 이력에 함께 남는다.

| 지키는 규칙 | 이유 |
| --- | --- |
| 수탁사 이름은 바꾸지 않는다 | 판정 이력이 업체를 이름으로 기억한다 |
| 이름은 공백·대소문자를 무시하고 겹치지 않는다 | 조회(lookup)가 그렇게 찾는다 |
| 상태가 "등록"이면 계약 조건이 있어야 한다 | 계약이 없는 등록 업체는 재위탁·국외 이전을 판정할 수 없다 |
| 수탁사를 지우지 않는다 (상태를 "종료"로 바꾼다) | 지난 검토가 가리키는 업체가 사라지면 안 된다 |
"""
from __future__ import annotations

from datetime import date
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Principal
from app.db.models import InternalChange, PolicyDisclosure, Subcontractor, Vendor, VendorContract

RE_ENTRUSTMENT_VALUES = ("허용", "사전 서면 동의", "금지")
STORAGE_VALUES = ("국내", "해외")
VENDOR_STATUS_VALUES = ("등록", "미등록", "종료")
REGISTERED = "등록"

ROLE_VENDOR = "수탁자"
ROLE_SUB = "재수탁자"

TARGET_VENDOR = "수탁사"
TARGET_SUB = "재수탁사"
ACTION_CREATE, ACTION_UPDATE, ACTION_DELETE = "추가", "수정", "삭제"


class ManageError(Exception):
    """요청을 받아들일 수 없을 때. status는 HTTP 상태 코드."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _norm(name: Optional[str]) -> str:
    return (name or "").strip().replace(" ", "").lower()


def _clean_items(items: list[str]) -> list[str]:
    """앞뒤 공백을 떼고 빈 값·중복을 뺀다 (순서는 유지)."""
    out: list[str] = []
    for item in items:
        text = item.strip()
        if text and text not in out:
            out.append(text)
    return out


# ---------- 찾기 ----------
def find_vendor(db: Session, name: str) -> Optional[Vendor]:
    key = _norm(name)
    if not key:
        return None
    for v in db.scalars(select(Vendor)).all():
        if _norm(v.name) == key:
            return v
    return None


def _vendor_or_404(db: Session, name: str) -> Vendor:
    v = find_vendor(db, name)
    if v is None:
        raise ManageError(404, "수탁사를 찾을 수 없습니다.")
    return v


def _find_sub(vendor: Vendor, name: str) -> Optional[Subcontractor]:
    key = _norm(name)
    for s in vendor.subcontractors:
        if _norm(s.name) == key:
            return s
    return None


def _sub_or_404(vendor: Vendor, name: str) -> Subcontractor:
    s = _find_sub(vendor, name)
    if s is None:
        raise ManageError(404, "재수탁사를 찾을 수 없습니다.")
    return s


# ---------- 처리방침 공개 ----------
def _disclosure_rows(db: Session, entity_name: str, role: str) -> list[PolicyDisclosure]:
    key = _norm(entity_name)
    return [d for d in db.scalars(select(PolicyDisclosure).where(PolicyDisclosure.role == role)).all() if _norm(d.entity_name) == key]


def is_disclosed(db: Session, entity_name: str, role: str) -> bool:
    return bool(_disclosure_rows(db, entity_name, role))


def _set_disclosed(db: Session, entity_name: str, role: str, disclosed: bool, *, description: str, items: list[str]) -> None:
    rows = _disclosure_rows(db, entity_name, role)
    if disclosed and not rows:
        db.add(PolicyDisclosure(entity_name=entity_name, role=role, description=description, items=list(items), revised_at=date.today()))
    elif not disclosed:
        for row in rows:
            db.delete(row)
    db.flush()


# ---------- 상태 (화면 응답과 변경 이력이 함께 쓴다) ----------
def _allowed(value: Optional[bool]) -> Optional[str]:
    return None if value is None else ("허용" if value else "불가")


def vendor_state(db: Session, v: Vendor) -> dict[str, Any]:
    """수탁사의 고칠 수 있는 값 전부. 키가 변경 이력에 적히는 항목 이름이다."""
    c = v.contract
    return {
        "위탁 업무": v.service,
        "처리 항목": ", ".join(v.data_items or []),
        "보관 위치": v.storage_location,
        "상태": v.status,
        "계약상 재위탁": c.re_entrustment if c else None,
        "계약상 국외 이전": _allowed(c.overseas_transfer_allowed) if c else None,
        "계약상 AI 학습": _allowed(c.ai_training_allowed) if c else None,
        "계약 조항": (c.clause_ref or None) if c else None,
        "처리방침 공개": "공개" if is_disclosed(db, v.name, ROLE_VENDOR) else "미공개",
    }


def sub_state(db: Session, s: Subcontractor) -> dict[str, Any]:
    return {
        "재위탁 업무": s.service,
        "보관 위치": s.storage_location,
        "위탁자 동의일": s.consented_at.isoformat() if s.consented_at else None,
        "처리방침 공개": "공개" if is_disclosed(db, s.name, ROLE_SUB) else "미공개",
    }


def diff_states(before: dict[str, Any], after: dict[str, Any]) -> list[dict[str, Any]]:
    """달라진 항목만. before가 빈 dict면 새로 생긴 것, after가 빈 dict면 없어진 것이다."""
    out = []
    for field in list(before) + [k for k in after if k not in before]:
        b, a = before.get(field), after.get(field)
        if b != a:
            out.append({"field": field, "before": b, "after": a})
    return out


def _record(db: Session, actor: Principal, *, target_type: str, target_name: str, vendor_name: str, action: str,
            before: dict[str, Any], after: dict[str, Any]) -> Optional[InternalChange]:
    changes = diff_states(before, after)
    if action == ACTION_UPDATE and not changes:
        return None  # 같은 값으로 저장하면 이력을 남기지 않는다
    row = InternalChange(target_type=target_type, target_name=target_name, vendor_name=vendor_name, action=action,
                         changes=changes, actor_id=actor.id, actor_name=actor.name or "")
    db.add(row)
    return row


# ---------- 화면 응답 ----------
def vendor_row(db: Session, v: Vendor) -> dict[str, Any]:
    c = v.contract
    return {
        "name": v.name,
        "service": v.service,
        "status": v.status,
        "storage_location": v.storage_location,
        "data_items": list(v.data_items or []),
        "re_entrustment": c.re_entrustment if c else None,
        "overseas_transfer_allowed": c.overseas_transfer_allowed if c else None,
        "ai_training_allowed": c.ai_training_allowed if c else None,
        "clause_ref": c.clause_ref if c else None,
        "disclosed": is_disclosed(db, v.name, ROLE_VENDOR),
        # 이름만 담은 목록은 예전부터 있던 필드다. 자세한 값은 subcontractor_details에 둔다
        "subcontractors": [s.name for s in v.subcontractors],
        "subcontractor_details": [
            {
                "name": s.name,
                "service": s.service,
                "storage_location": s.storage_location,
                "consented_at": s.consented_at.isoformat() if s.consented_at else None,
                "disclosed": is_disclosed(db, s.name, ROLE_SUB),
            }
            for s in v.subcontractors
        ],
    }


# ---------- 수탁사 ----------
def _apply_contract(v: Vendor, contract: dict[str, Any]) -> None:
    if v.contract is None:
        v.contract = VendorContract(**contract)
        return
    for key, value in contract.items():
        setattr(v.contract, key, value)


def _check_vendor(v: Vendor) -> None:
    if v.status == REGISTERED and v.contract is None:
        raise ManageError(400, "등록 상태의 수탁사에는 계약 조건이 있어야 합니다.")


def create_vendor(db: Session, actor: Principal, *, name: str, service: str, data_items: list[str], storage_location: str,
                  status: str, contract: Optional[dict[str, Any]], disclosed: bool) -> Vendor:
    name = name.strip()
    if find_vendor(db, name) is not None:
        raise ManageError(409, "이미 있는 수탁사입니다.")
    v = Vendor(name=name, service=service.strip(), data_items=_clean_items(data_items), storage_location=storage_location, status=status)
    if contract is not None:
        _apply_contract(v, contract)
    _check_vendor(v)
    db.add(v)
    db.flush()
    if disclosed:
        _set_disclosed(db, v.name, ROLE_VENDOR, True, description=v.service, items=v.data_items)
    _record(db, actor, target_type=TARGET_VENDOR, target_name=v.name, vendor_name=v.name, action=ACTION_CREATE, before={}, after=vendor_state(db, v))
    db.commit()
    db.refresh(v)
    return v


def update_vendor(db: Session, actor: Principal, name: str, change: dict[str, Any]) -> Vendor:
    """change에 들어 있는 값만 바꾼다. 키: service, data_items, storage_location, status, contract, disclosed."""
    v = _vendor_or_404(db, name)
    before = vendor_state(db, v)
    if "service" in change:
        v.service = change["service"].strip()
    if "data_items" in change:
        v.data_items = _clean_items(change["data_items"])
    if "storage_location" in change:
        v.storage_location = change["storage_location"]
    if "status" in change:
        v.status = change["status"]
    if change.get("contract") is not None:
        _apply_contract(v, change["contract"])
    _check_vendor(v)
    db.flush()
    if "disclosed" in change:
        _set_disclosed(db, v.name, ROLE_VENDOR, change["disclosed"], description=v.service, items=v.data_items)
    _record(db, actor, target_type=TARGET_VENDOR, target_name=v.name, vendor_name=v.name, action=ACTION_UPDATE, before=before, after=vendor_state(db, v))
    db.commit()
    db.refresh(v)
    return v


# ---------- 재수탁사 ----------
def _sub_description(vendor: Vendor, sub: Subcontractor) -> str:
    return f"{sub.service} ({vendor.name} 재위탁)"


def add_subcontractor(db: Session, actor: Principal, vendor_name: str, *, name: str, service: str, storage_location: str,
                      consented_at: Optional[date], disclosed: bool) -> Vendor:
    v = _vendor_or_404(db, vendor_name)
    name = name.strip()
    if _find_sub(v, name) is not None:
        raise ManageError(409, "이 수탁사에 이미 있는 재수탁사입니다.")
    s = Subcontractor(name=name, service=service.strip(), storage_location=storage_location, consented_at=consented_at)
    v.subcontractors.append(s)
    db.flush()
    # 처리방침 공개는 업체 이름에 붙는다. 같은 재수탁사가 다른 수탁사 밑에서 이미 공개돼 있을 수 있으므로
    # 추가할 때는 공개로 표시하는 것만 하고, 여기서 공개를 지우지는 않는다 (지우려면 수정에서 바꾼다)
    if disclosed:
        _set_disclosed(db, s.name, ROLE_SUB, True, description=_sub_description(v, s), items=[])
    _record(db, actor, target_type=TARGET_SUB, target_name=s.name, vendor_name=v.name, action=ACTION_CREATE, before={}, after=sub_state(db, s))
    db.commit()
    db.refresh(v)
    return v


def update_subcontractor(db: Session, actor: Principal, vendor_name: str, sub_name: str, change: dict[str, Any]) -> Vendor:
    """change에 들어 있는 값만 바꾼다. 키: service, storage_location, consented_at(None이면 동의 전으로), disclosed."""
    v = _vendor_or_404(db, vendor_name)
    s = _sub_or_404(v, sub_name)
    before = sub_state(db, s)
    if "service" in change:
        s.service = change["service"].strip()
    if "storage_location" in change:
        s.storage_location = change["storage_location"]
    if "consented_at" in change:
        s.consented_at = change["consented_at"]
    db.flush()
    if "disclosed" in change:
        _set_disclosed(db, s.name, ROLE_SUB, change["disclosed"], description=_sub_description(v, s), items=[])
    _record(db, actor, target_type=TARGET_SUB, target_name=s.name, vendor_name=v.name, action=ACTION_UPDATE, before=before, after=sub_state(db, s))
    db.commit()
    db.refresh(v)
    return v


def remove_subcontractor(db: Session, actor: Principal, vendor_name: str, sub_name: str) -> Vendor:
    v = _vendor_or_404(db, vendor_name)
    s = _sub_or_404(v, sub_name)
    before = sub_state(db, s)
    name = s.name
    v.subcontractors.remove(s)
    db.delete(s)
    db.flush()
    # 같은 이름의 재수탁사가 다른 수탁사에 남아 있으면 처리방침 공개는 그대로 둔다
    still_used = any(_norm(o.name) == _norm(name) for o in db.scalars(select(Subcontractor)).all())
    if not still_used:
        _set_disclosed(db, name, ROLE_SUB, False, description="", items=[])
    _record(db, actor, target_type=TARGET_SUB, target_name=name, vendor_name=v.name, action=ACTION_DELETE, before=before, after={})
    db.commit()
    db.refresh(v)
    return v


# ---------- 변경 이력 ----------
def list_changes(db: Session, *, vendor_name: Optional[str] = None, limit: int = 50, offset: int = 0) -> list[InternalChange]:
    stmt = select(InternalChange).order_by(InternalChange.created_at.desc(), InternalChange.id.desc())
    rows = list(db.scalars(stmt).all())
    if vendor_name:
        key = _norm(vendor_name)
        rows = [r for r in rows if _norm(r.vendor_name) == key]
    return rows[offset : offset + limit]
