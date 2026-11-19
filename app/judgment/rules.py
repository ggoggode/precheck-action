"""쟁점별 룰. 1번의 법적 판정 × 사내 조건 → 쟁점 판정 + 조치 템플릿 키.

| 1번 판정 | 사내 조건 | 쟁점 판정 |
| --- | --- | --- |
| 재위탁 | 수탁사 계약 "허용" | 가능 |
| 재위탁 | "위탁자 사전 서면 동의" | 조건부 가능 |
| 재위탁 | "금지" | 불가 |
| 위탁 | 업체 미등록 / 처리방침 미공개 | 조건부 가능 |
| 국외 보관 | 계약상 국외 이전 불가 | 불가 |
| 제3자 제공 | 동의받은 제공 목적 범위 밖 | 불가 |
| 광고성 정보 | 일부 고객 마케팅 동의 없음 | 조건부 가능 |
| 핵심 슬롯 unknown | - | 판단 불가 + 갈래별 결론 |
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

from app.lookup import InternalContext
from app.schemas import (
    AiTraining,
    Branch,
    Classification,
    CounterpartyType,
    Issue,
    RiskFactor,
    Slots,
    StorageLocation,
    Verdict,
)


@dataclass
class RuleOutcome:
    """룰 하나의 결과. need_info가 채워지면 판정 대신 되묻기."""

    issue: Issue
    verdict: Verdict = Verdict.UNDETERMINED
    condition_key: str = ""
    internal: dict[str, str] = field(default_factory=dict)
    reason: str = ""
    branches: list[Branch] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    need_info: Optional[str] = None  # 되물을 질문
    warnings: list[str] = field(default_factory=list)


@dataclass
class RuleInput:
    slots: Slots
    classification: Classification
    ctx: InternalContext


def _name(slots: Slots) -> str:
    return slots.counterparty_name or "해당 업체"


def _sub_name(slots: Slots) -> str:
    return slots.sub_vendor_name or "재수탁 업체"


# ---------- 공통: 보관 위치 해석 ----------
def resolve_storage(inp: RuleInput) -> tuple[StorageLocation, str]:
    """재수탁 업체(DB) > 슬롯 > 수탁사(DB) 순으로 보관 위치를 정한다. 반환: (위치, 출처)."""
    slots, ctx = inp.slots, inp.ctx
    subs = ctx.get("subcontractors")
    if slots.sub_vendor_name and subs and subs.found:
        key = slots.sub_vendor_name.replace(" ", "").lower()
        for s in subs["subcontractors"]:
            if s["name"].replace(" ", "").lower() == key:
                loc = StorageLocation.OVERSEAS if s["storage_location"] == "해외" else StorageLocation.DOMESTIC
                return loc, f"재수탁 현황({s['name']})"
    if slots.storage_location != StorageLocation.UNKNOWN:
        return slots.storage_location, "질문 조건"
    vendor = ctx.get("vendor")
    if vendor and vendor.found and slots.counterparty == CounterpartyType.VENDOR and Issue.RE_ENTRUSTMENT not in inp.classification.issues:
        loc = StorageLocation.OVERSEAS if vendor["storage_location"] == "해외" else StorageLocation.DOMESTIC
        return loc, f"위탁 현황({vendor['vendor_name']})"
    return StorageLocation.UNKNOWN, "미확인"


# ---------- 재위탁 ----------
def rule_re_entrustment(inp: RuleInput) -> RuleOutcome:
    slots, ctx = inp.slots, inp.ctx
    out = RuleOutcome(issue=Issue.RE_ENTRUSTMENT)
    if not ctx.enabled:
        out.verdict, out.condition_key = Verdict.CONDITIONAL, "re_entrustment.legal_only"
        out.reason = "재위탁은 위탁자(당사) 동의가 필요하다. 사내 계약 조건을 확인하지 않은 법적 판정."
        return out
    if not slots.counterparty_name:
        out.need_info = "재위탁을 요청한 수탁 업체(고객센터 등)의 이름이 무엇인가요?"
        out.missing = ["counterparty_name"]
        return out
    contract = ctx.get("vendor_contract")
    if not contract or not contract.found:
        out.need_info = f"'{_name(slots)}'이(가) 위탁 현황에 없습니다. 업체명을 다시 확인해 주세요."
        out.missing = ["counterparty_name"]
        return out

    cond = contract["re_entrustment"]
    subs = ctx.get("subcontractors")
    sub_status = "미등록"
    if subs and subs.found and slots.sub_vendor_name:
        key = slots.sub_vendor_name.replace(" ", "").lower()
        for s in subs["subcontractors"]:
            if s["name"].replace(" ", "").lower() == key:
                sub_status = "등록(동의 완료)" if s["consented_at"] else "등록(동의 전)"
    storage, storage_src = resolve_storage(inp)
    disclosure = ctx.get("sub_vendor_disclosure")
    out.internal = {
        "계약상 재위탁": cond,
        "재수탁 현황": sub_status,
        "보관 위치": storage.value if storage != StorageLocation.UNKNOWN else "미확인",
        "처리방침 재수탁자 공개": "공개" if (disclosure and disclosure.found) else "미공개",
    }
    if cond == "금지":
        out.verdict, out.condition_key = Verdict.IMPOSSIBLE, "re_entrustment.prohibited"
        out.reason = f"{_name(slots)}와의 위탁 계약({contract.get('clause_ref') or '재위탁 조항'})이 재위탁을 금지한다."
    elif cond == "사전 서면 동의":
        out.verdict, out.condition_key = Verdict.CONDITIONAL, "re_entrustment.written_consent"
        out.reason = f"계약상 재위탁에는 위탁자(당사)의 사전 서면 동의가 필요하다. 서면 동의 회신 후 진행 가능."
    else:  # 허용 (계약에 포괄 동의 포함)
        out.verdict, out.condition_key = Verdict.POSSIBLE, "re_entrustment.allowed"
        out.reason = "계약상 재위탁이 허용(포괄 동의)돼 있어 별도 동의 없이 가능. 처리방침에 재수탁자를 공개해야 한다."
    return out


# ---------- 위탁 ----------
def rule_entrustment(inp: RuleInput) -> RuleOutcome:
    slots, ctx = inp.slots, inp.ctx
    out = RuleOutcome(issue=Issue.ENTRUSTMENT)
    if not ctx.enabled:
        out.verdict, out.condition_key = Verdict.CONDITIONAL, "entrustment.legal_only"
        out.reason = "위탁은 문서 계약 체결과 수탁자 공개가 전제. 사내 등록 여부를 확인하지 않은 법적 판정."
        return out
    if not slots.counterparty_name:
        out.need_info = "업무를 맡길 외부 업체의 이름이 무엇인가요?"
        out.missing = ["counterparty_name"]
        return out
    vendor = ctx.get("vendor")
    disclosure = ctx.get("vendor_disclosure")
    registered = bool(vendor and vendor.found and vendor.get("registered"))
    disclosed = bool(disclosure and disclosure.found)
    out.internal = {
        "위탁 현황 등록": "등록" if registered else ("미등록(검토 중)" if vendor and vendor.found else "미등록"),
        "처리방침 수탁자 공개": "공개" if disclosed else "미공개",
    }
    if not registered:
        out.verdict, out.condition_key = Verdict.CONDITIONAL, "entrustment.not_registered"
        out.reason = f"{_name(slots)}은(는) 위탁 현황에 등록된 수탁사가 아니다. 위탁 계약 체결과 처리방침 공개 후 진행 가능."
    elif not disclosed:
        out.verdict, out.condition_key = Verdict.CONDITIONAL, "entrustment.not_disclosed"
        out.reason = f"{_name(slots)}은(는) 등록된 수탁사지만 처리방침에 공개돼 있지 않다."
    else:
        out.verdict, out.condition_key = Verdict.POSSIBLE, "entrustment.registered_disclosed"
        out.reason = f"{_name(slots)}은(는) 등록·공개된 수탁사다."
    return out


# ---------- 제3자 제공 ----------
def _purpose_matches(requested: Optional[str], allowed: list[str]) -> bool:
    if not requested:
        return False
    r = requested.replace(" ", "")
    return any(a.replace(" ", "") in r or r in a.replace(" ", "") for a in allowed)


def rule_third_party(inp: RuleInput) -> RuleOutcome:
    slots, ctx = inp.slots, inp.ctx
    out = RuleOutcome(issue=Issue.THIRD_PARTY)
    if not ctx.enabled:
        out.verdict, out.condition_key = Verdict.CONDITIONAL, "third_party.legal_only"
        out.reason = "제3자 제공은 제공받는 자·목적·항목에 대한 정보주체 동의가 필요. 사내 동의 범위를 확인하지 않은 법적 판정."
        return out
    if not slots.counterparty_name:
        out.need_info = "정보를 받으려는 판매자(또는 제3자)의 이름이 무엇인가요?"
        out.missing = ["counterparty_name"]
        return out
    partner = ctx.get("partner")
    if not partner or not partner.found:
        if slots.counterparty == CounterpartyType.PARTNER:
            out.need_info = f"'{_name(slots)}'이(가) 입점 판매자 목록에 없습니다. 판매자명을 다시 확인해 주세요."
            out.missing = ["counterparty_name"]
            return out
        # 입점 판매자가 아닌 제3자(제휴사 등): 등록된 제공 동의가 없으므로 동의·공개를 조건으로 건다
        disclosure = ctx.get("partner_disclosure")
        out.internal = {
            "제공받는 자 등록": "미등록",
            "요청 목적": slots.purpose_detail or "미확인",
            "처리방침 제공받는 자 공개": "공개" if (disclosure and disclosure.found) else "미공개",
        }
        out.verdict, out.condition_key = Verdict.CONDITIONAL, "third_party.not_registered"
        out.reason = (
            f"{_name(slots)}은(는) 제공받는 자로 등록돼 있지 않아 이 상대에 대한 제3자 제공 동의가 확인되지 않는다. "
            "제공받는 자·목적·항목을 알리고 동의를 받은 뒤 처리방침에 공개하면 진행 가능."
        )
        return out
    if not slots.purpose_detail:
        out.need_info = f"{_name(slots)}이(가) 정보를 어떤 목적으로 쓰려고 하나요?"
        out.missing = ["purpose_detail"]
        return out
    allowed = partner["provision_purposes"]
    disclosure = ctx.get("partner_disclosure")
    consent = ctx.get("third_party_consent")
    within = _purpose_matches(slots.purpose_detail, allowed) and bool(consent and consent.found and consent.get("any_consented"))
    out.internal = {
        "동의받은 제공 목적": ", ".join(allowed) or "없음",
        "요청 목적": slots.purpose_detail,
        "처리방침 제공받는 자 공개": "공개" if (disclosure and disclosure.found) else "미공개",
    }
    if not within:
        out.verdict, out.condition_key = Verdict.IMPOSSIBLE, "third_party.out_of_purpose"
        out.reason = f"동의받은 제공 목적은 '{', '.join(allowed)}'뿐이라 '{slots.purpose_detail}'은(는) 범위 밖이다."
    elif not (disclosure and disclosure.found):
        out.verdict, out.condition_key = Verdict.CONDITIONAL, "third_party.not_disclosed"
        out.reason = "동의 범위 안이지만 처리방침에 제공받는 자로 공개돼 있지 않다."
    else:
        out.verdict, out.condition_key = Verdict.POSSIBLE, "third_party.within_purpose"
        out.reason = "동의받은 제공 목적 범위 안이고 처리방침에도 공개돼 있다."
    return out


# ---------- 국외 이전 / 해외 보관 ----------
def rule_overseas(inp: RuleInput) -> RuleOutcome:
    slots, ctx = inp.slots, inp.ctx
    out = RuleOutcome(issue=Issue.OVERSEAS_TRANSFER)
    storage, src = resolve_storage(inp)
    contract = ctx.get("vendor_contract") if ctx.enabled else None
    allowed = contract.get("overseas_transfer_allowed") if (contract and contract.found) else None
    out.internal = {
        "보관 위치": storage.value if storage != StorageLocation.UNKNOWN else "미확인",
        "보관 위치 출처": src,
        "계약상 국외 이전": ("허용" if allowed else "불가") if allowed is not None else "미확인",
    }
    if storage == StorageLocation.UNKNOWN:
        out.verdict, out.condition_key = Verdict.UNDETERMINED, "overseas.unknown"
        out.missing = ["storage_location"]
        out.reason = "정보가 보관·처리되는 위치를 확인할 수 없다."
        out.branches = [
            Branch(condition="보관 위치가 국내", verdict=Verdict.POSSIBLE, note="국외 이전 쟁점 없음"),
            Branch(
                condition="보관 위치가 해외",
                verdict=Verdict.IMPOSSIBLE if allowed is False else Verdict.CONDITIONAL,
                note="계약상 국외 이전 불가 → 국내 보관 재협의" if allowed is False else "국외 이전 고지·동의 요건 확인 필요",
            ),
        ]
        return out
    if storage == StorageLocation.DOMESTIC:
        out.verdict, out.condition_key = Verdict.POSSIBLE, "overseas.domestic"
        out.reason = f"국내 보관({src})이라 국외 이전 쟁점이 없다."
        return out
    if allowed is False:
        out.verdict, out.condition_key = Verdict.IMPOSSIBLE, "overseas.prohibited"
        out.reason = f"{_sub_name(slots) if slots.sub_vendor_name else _name(slots)}의 해외 보관은 {_name(slots)}와의 계약상 국외 이전 불가 조항에 어긋난다."
    else:
        out.verdict, out.condition_key = Verdict.CONDITIONAL, "overseas.allowed"
        out.reason = "계약상 국외 이전이 허용되지만 이전받는 자·국가·항목 고지와 보호조치를 확인해야 한다."
    return out


# ---------- AI 학습 활용 ----------
def rule_ai_training(inp: RuleInput) -> RuleOutcome:
    slots, ctx = inp.slots, inp.ctx
    out = RuleOutcome(issue=Issue.AI_TRAINING)
    contract = ctx.get("vendor_contract") if ctx.enabled else None
    allowed = contract.get("ai_training_allowed") if (contract and contract.found) else None
    out.internal = {
        "AI 학습 여부": slots.ai_training.value,
        "계약상 AI 학습": ("허용" if allowed else "불가") if allowed is not None else "미확인",
    }
    if slots.ai_training == AiTraining.NO:
        out.verdict, out.condition_key = Verdict.POSSIBLE, "ai_training.allowed"
        out.reason = "상담 내용을 AI 학습에 쓰지 않으므로 목적 외 이용 쟁점이 없다."
        return out
    if slots.ai_training == AiTraining.UNKNOWN:
        out.verdict, out.condition_key = Verdict.UNDETERMINED, "ai_training.unknown"
        out.missing = ["ai_training"]
        out.reason = "AI 업체가 당사 고객 정보를 모델 학습에 쓰는지 확인되지 않았다."
        out.branches = [
            Branch(condition="학습에 쓰지 않음", verdict=Verdict.POSSIBLE),
            Branch(
                condition="학습에 씀",
                verdict=Verdict.IMPOSSIBLE if allowed is not True else Verdict.CONDITIONAL,
                note="계약상 AI 학습 불허" if allowed is not True else "학습 목적·범위 계약 명시 필요",
            ),
        ]
        return out
    if allowed is True:
        out.verdict, out.condition_key = Verdict.CONDITIONAL, "ai_training.allowed"
        out.reason = "계약상 AI 학습이 허용되지만 학습 범위·가명처리 여부를 계약에 명시해야 한다."
    else:
        out.verdict, out.condition_key = Verdict.IMPOSSIBLE, "ai_training.prohibited"
        out.reason = "위탁 목적(업무 대행)을 벗어난 AI 학습 이용이며 계약상으로도 허용되지 않는다."
    return out


# ---------- 광고성 정보 ----------
def rule_marketing(inp: RuleInput) -> RuleOutcome:
    slots, ctx = inp.slots, inp.ctx
    out = RuleOutcome(issue=Issue.MARKETING)
    if not ctx.enabled:
        out.verdict, out.condition_key = Verdict.CONDITIONAL, "marketing.legal_only"
        out.reason = "영리 목적 광고성 정보는 사전 수신 동의가 필요. 사내 동의 현황을 확인하지 않은 법적 판정."
        return out
    consent = ctx.get("marketing_consent")
    if not consent or not consent.found:
        out.need_info = "대상 고객의 수집 경로(회원가입, 비회원 주문 등)를 알려 주세요."
        out.missing = ["collection_channel"]
        return out
    out.internal = {
        "마케팅 동의 보유 경로": ", ".join(consent["consented_channels"]) or "없음",
        "마케팅 동의 없는 경로": ", ".join(consent["not_consented_channels"]) or "없음",
    }
    if consent["all_consented"]:
        out.verdict, out.condition_key = Verdict.POSSIBLE, "marketing.all_consented"
        out.reason = "대상 경로 고객 모두 마케팅 수신 동의가 있다."
    elif consent["any_consented"]:
        out.verdict, out.condition_key = Verdict.CONDITIONAL, "marketing.partial"
        out.reason = f"{', '.join(consent['not_consented_channels'])} 경로 고객은 마케팅 동의가 없어 발송 대상에서 제외해야 한다."
    else:
        out.verdict, out.condition_key = Verdict.CONDITIONAL, "marketing.none"
        out.reason = "마케팅 수신 동의가 없어 동의를 먼저 받아야 발송할 수 있다."
    return out


# ---------- 목적 외 이용 ----------
def rule_purpose_deviation(inp: RuleInput) -> RuleOutcome:
    out = RuleOutcome(issue=Issue.PURPOSE_DEVIATION)
    out.verdict, out.condition_key = Verdict.UNDETERMINED, "purpose_deviation.review"
    out.reason = "수집 목적과 이용 목적의 관련성은 사내 룰로 단정하기 어렵다. 담당자 검토가 필요하다."
    out.missing = ["purpose_detail"]
    return out


RULES: dict[Issue, Callable[[RuleInput], RuleOutcome]] = {
    Issue.RE_ENTRUSTMENT: rule_re_entrustment,
    Issue.ENTRUSTMENT: rule_entrustment,
    Issue.THIRD_PARTY: rule_third_party,
    Issue.OVERSEAS_TRANSFER: rule_overseas,
    Issue.AI_TRAINING: rule_ai_training,
    Issue.MARKETING: rule_marketing,
    Issue.PURPOSE_DEVIATION: rule_purpose_deviation,
}

SPECIAL_RISKS: dict[RiskFactor, tuple[str, str]] = {
    RiskFactor.MINOR_UNDER_14: ("special.minor", "만 14세 미만 아동 정보는 법정대리인 동의 등 특례 대상이라 담당자 검토가 필요하다."),
    RiskFactor.SPECIAL_SECTOR: ("special.sector", "금융 등 특례 업종은 개별법 우선 적용 여부를 담당자가 검토해야 한다."),
    RiskFactor.SENSITIVE_INFO: ("special.sector", "민감정보는 별도 동의·안전조치 요건이 있어 담당자 검토가 필요하다."),
}
