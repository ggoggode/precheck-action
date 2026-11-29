"""쟁점·이탈 요인 → 사내 조회 룰 매핑.

1번의 issues[]/risk_factors[]에 따라 필요한 조회를 정해진 순서로 실행한다.
매핑에 없는 질문일 때만 LLM Tool Calling(tools.py)으로 조회 함수를 고른다.

| 쟁점·이탈 요인 | 조회 |
| --- | --- |
| 위탁 | 업체 등록 여부, 처리방침 수탁자 공개 여부 |
| 재위탁 | 수탁사 계약의 재위탁 조건, 재수탁 현황, 처리방침 재수탁자 공개 여부 |
| 제3자 제공 | 처리방침의 제공 항목·목적, 고객 동의 목적 범위 |
| 국외 이전·해외 보관 | 업체 보관 위치, 계약상 국외 이전 허용 여부 |
| AI 학습 활용 | 계약상 AI 학습 허용 여부 |
| 광고성 정보 | 수집 경로별 마케팅 수신 동의 현황 |
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.schemas import Classification, Issue, RiskFactor, Slots

from .functions import LookupRecorder, LookupResult

# 조회 이름 → (함수, 슬롯에서 인자를 뽑는 방법)
#   vendor      : counterparty_name 을 업체명으로
#   sub_vendor  : sub_vendor_name 을 재수탁 업체명으로 (없으면 건너뜀)
#   partner     : counterparty_name 을 판매자명으로
#   channel     : collection_channel (None 이면 전체)
LOOKUP_SPECS: dict[str, dict[str, Any]] = {
    "vendor": {"function": "get_vendor", "arg": "vendor"},
    "vendor_contract": {"function": "get_vendor_contract", "arg": "vendor"},
    "subcontractors": {"function": "get_subcontractors", "arg": "vendor"},
    "vendor_disclosure": {"function": "check_policy_disclosure", "arg": "vendor", "role": "수탁자"},
    "sub_vendor_disclosure": {"function": "check_policy_disclosure", "arg": "sub_vendor", "role": "재수탁자"},
    "partner": {"function": "get_partner", "arg": "partner"},
    "partner_disclosure": {"function": "check_policy_disclosure", "arg": "partner", "role": "제공받는 자"},
    "third_party_consent": {"function": "get_consent_status", "arg": "channel", "purpose": "third_party"},
    "marketing_consent": {"function": "get_consent_status", "arg": "channel", "purpose": "마케팅"},
}

ISSUE_LOOKUPS: dict[Issue, list[str]] = {
    Issue.ENTRUSTMENT: ["vendor", "vendor_disclosure"],
    Issue.RE_ENTRUSTMENT: ["vendor", "vendor_contract", "subcontractors", "sub_vendor_disclosure"],
    Issue.THIRD_PARTY: ["partner", "partner_disclosure", "third_party_consent"],
    Issue.OVERSEAS_TRANSFER: ["vendor", "vendor_contract", "subcontractors"],
    Issue.AI_TRAINING: ["vendor_contract"],
    Issue.MARKETING: ["marketing_consent"],
    Issue.PURPOSE_DEVIATION: ["third_party_consent", "marketing_consent"],
}

RISK_LOOKUPS: dict[RiskFactor, list[str]] = {
    RiskFactor.OVERSEAS_STORAGE: ["vendor", "vendor_contract", "subcontractors"],
    RiskFactor.AI_TRAINING: ["vendor_contract"],
    RiskFactor.AI_USE: ["vendor_contract", "subcontractors"],
}


def plan_lookups(classification: Classification) -> list[str]:
    """실행할 조회 이름을 중복 없이 정해진 순서로 돌려준다."""
    plan: list[str] = []
    for issue in classification.issues:
        for name in ISSUE_LOOKUPS.get(issue, []):
            if name not in plan:
                plan.append(name)
    for risk in classification.risk_factors:
        for name in RISK_LOOKUPS.get(risk, []):
            if name not in plan:
                plan.append(name)
    return plan


@dataclass
class InternalContext:
    """룰 엔진이 쓰는 사내 조회 결과 묶음."""

    enabled: bool = True
    plan: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list, metadata={"doc": "인자가 없어 건너뛴 조회"})
    results: dict[str, LookupResult] = field(default_factory=dict)

    def get(self, name: str) -> Optional[LookupResult]:
        return self.results.get(name)

    def found(self, name: str) -> bool:
        r = self.results.get(name)
        return bool(r and r.found)


def _resolve_args(spec: dict[str, Any], slots: Slots) -> Optional[dict[str, Any]]:
    arg = spec["arg"]
    if arg == "vendor":
        if not slots.counterparty_name:
            return None
        if spec["function"] == "check_policy_disclosure":
            return {"entity_name": slots.counterparty_name, "role": spec.get("role")}
        return {"vendor_name": slots.counterparty_name}
    if arg == "sub_vendor":
        if not slots.sub_vendor_name:
            return None
        return {"entity_name": slots.sub_vendor_name, "role": spec.get("role")}
    if arg == "partner":
        if not slots.counterparty_name:
            return None
        if spec["function"] == "check_policy_disclosure":
            return {"entity_name": slots.counterparty_name, "role": spec.get("role")}
        return {"partner_name": slots.counterparty_name}
    if arg == "channel":
        purpose = spec.get("purpose", "마케팅")
        if purpose == "third_party":
            purpose = slots.purpose_detail or "제3자 제공"
        return {"collection_channel": slots.collection_channel, "purpose": purpose}
    return None


def _run(ctx: InternalContext, recorder: LookupRecorder, slots: Slots, name: str) -> None:
    spec = LOOKUP_SPECS[name]
    args = _resolve_args(spec, slots)
    if args is None:
        ctx.skipped.append(name)
        return
    ctx.results[name] = recorder.call(spec["function"], **args)


def run_lookups(
    db: Session, slots: Slots, classification: Classification, *, enabled: bool = True
) -> tuple[InternalContext, LookupRecorder]:
    recorder = LookupRecorder(db)
    ctx = InternalContext(enabled=enabled, plan=plan_lookups(classification))
    if not enabled:
        return ctx, recorder
    for name in ctx.plan:
        _run(ctx, recorder, slots, name)
    return ctx, recorder


def extend_lookups(ctx: InternalContext, recorder: LookupRecorder, slots: Slots, names: list[str]) -> None:
    """처음 계획에 없던 조회를 마저 한다 (이미 한 조회는 다시 하지 않는다)."""
    for name in names:
        if name in ctx.plan:
            continue
        ctx.plan.append(name)
        if ctx.enabled:
            _run(ctx, recorder, slots, name)
