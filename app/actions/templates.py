"""조치 템플릿. (쟁점, 사내 조건) 조합마다 조치 항목과 근거 chunk_id를 미리 정의한다.

LLM은 문장만 다듬고 항목을 추가·삭제하지 않는다 → 근거 없는 조치 방지.
플레이스홀더: {vendor} 수탁사, {sub_vendor} 재수탁 업체, {partner} 판매자, {channels_without} 동의 없는 경로
"""
from __future__ import annotations

from dataclasses import dataclass

from app.judgment import RuleOutcome, resolve_evidence_ids
from app.judgment.evidence import (
    ICNA_50_1,
    PIPA_15_1,
    PIPA_17_1,
    PIPA_18_1,
    PIPA_22_2,
    PIPA_26_1,
    PIPA_26_2,
    PIPA_26_3,
    PIPA_26_4,
    PIPA_26_6,
    PIPA_28_8,
    PIPA_30_1,
)
from app.schemas import Action, EvidenceWithLabel, Slots


@dataclass(frozen=True)
class ActionTemplate:
    text: str
    evidence_ids: tuple[str, ...] = ()
    needs_policy_revision: bool = False  # 처리방침 개정 문구 생성 트리거


ACTION_TEMPLATES: dict[str, list[ActionTemplate]] = {
    # ---- 재위탁 ----
    "re_entrustment.allowed": [
        ActionTemplate("{vendor}에 재위탁 승인 회신 (계약상 포괄 동의 범위임을 명시)", (PIPA_26_6,)),
        ActionTemplate("{sub_vendor} 관리·감독 계획을 {vendor}로부터 받아 확인", (PIPA_26_4,)),
        ActionTemplate("처리방침 위탁 현황표에 재수탁자 {sub_vendor} 추가", (PIPA_26_2, PIPA_30_1), needs_policy_revision=True),
    ],
    "re_entrustment.written_consent": [
        ActionTemplate("{vendor}에 재위탁 서면 동의 회신 (보관 위치 국내 유지, 학습 미사용 조건 명시)", (PIPA_26_6,)),
        ActionTemplate("{sub_vendor} 관리·감독 계획 수립 (접근 권한, 보관 기간, 파기 확인)", (PIPA_26_4,)),
        ActionTemplate("처리방침 위탁 현황표에 재수탁자 {sub_vendor} 추가", (PIPA_26_2, PIPA_30_1), needs_policy_revision=True),
    ],
    "re_entrustment.prohibited": [
        ActionTemplate("{vendor}에 재위탁 거절 회신 (계약상 재위탁 금지 조항 근거)", (PIPA_26_6, PIPA_26_1)),
        ActionTemplate("대체 방안 검토: 당사가 직접 AI 요약 솔루션을 도입하거나 계약 개정 협의", (PIPA_26_1,)),
    ],
    "re_entrustment.legal_only": [
        ActionTemplate("{vendor}와의 위탁 계약에서 재위탁 조건(허용/사전 동의/금지) 확인", (PIPA_26_6,)),
        ActionTemplate("재위탁 동의 시 처리방침에 재수탁자 공개", (PIPA_26_2,)),
    ],
    # ---- 위탁 ----
    "entrustment.registered_disclosed": [],
    "entrustment.not_registered": [
        ActionTemplate("{vendor}와 개인정보 처리 위탁 계약 체결 (위탁 업무·항목·기간·관리감독 조항 포함)", (PIPA_26_1,)),
        ActionTemplate("처리방침 위탁 현황표에 수탁자 {vendor} 추가", (PIPA_26_2, PIPA_30_1), needs_policy_revision=True),
    ],
    "entrustment.not_disclosed": [
        ActionTemplate("처리방침 위탁 현황표에 수탁자 {vendor} 추가", (PIPA_26_2, PIPA_30_1), needs_policy_revision=True),
    ],
    "entrustment.legal_only": [
        ActionTemplate("{vendor}가 위탁 현황에 등록된 수탁사인지, 처리방침에 공개됐는지 확인", (PIPA_26_1, PIPA_26_2)),
    ],
    # ---- 제3자 제공 ----
    "third_party.within_purpose": [],
    "third_party.out_of_purpose": [
        ActionTemplate("{partner}에 제공 불가 회신 (동의받은 제공 목적 범위 밖)", (PIPA_17_1, PIPA_18_1)),
        ActionTemplate("대안 안내: 당사가 마케팅 동의 고객에게 직접 이벤트를 안내하고 판매자에게는 연락처를 넘기지 않음", (PIPA_18_1,)),
    ],
    "third_party.not_disclosed": [
        ActionTemplate("처리방침 제3자 제공 표에 {partner} 추가", (PIPA_30_1,), needs_policy_revision=True),
    ],
    "third_party.not_registered": [
        ActionTemplate("정보주체에게 제공받는 자({partner})·이용 목적·제공 항목·보유 기간을 알리고 제3자 제공 동의 받기", (PIPA_17_1,)),
        ActionTemplate("처리방침 제3자 제공 표에 {partner} 추가", (PIPA_30_1,), needs_policy_revision=True),
    ],
    "third_party.legal_only": [
        ActionTemplate("{partner}에 대한 제3자 제공 동의 범위(제공받는 자·목적·항목) 확인", (PIPA_17_1,)),
    ],
    # ---- 국외 이전 ----
    "overseas.domestic": [],
    "overseas.prohibited": [
        ActionTemplate("{vendor}에 국내 보관 조건으로 재협의 요청 (해외 보관 시 재위탁 불가)", (PIPA_28_8, PIPA_26_1)),
    ],
    "overseas.allowed": [
        ActionTemplate("국외 이전받는 자·국가·항목·보유 기간을 확인하고 처리방침에 고지", (PIPA_28_8,)),
    ],
    "overseas.unknown": [
        ActionTemplate("{sub_vendor}의 데이터 보관·처리 위치(국내/해외) 확인", (PIPA_28_8,)),
    ],
    # ---- AI 학습 ----
    "ai_training.allowed": [],
    "ai_training.prohibited": [
        ActionTemplate("{sub_vendor}가 당사 고객 정보를 모델 학습에 쓰지 않도록 계약·설정으로 차단", (PIPA_18_1, PIPA_26_1)),
    ],
    "ai_training.unknown": [
        ActionTemplate("{sub_vendor}의 모델 학습 이용 여부 확인", (PIPA_18_1,)),
    ],
    # ---- 광고성 정보 ----
    "marketing.all_consented": [
        ActionTemplate("문자 본문에 (광고) 표시, 전송자 명칭, 수신거부 방법 포함", (ICNA_50_1,)),
    ],
    "marketing.partial": [
        ActionTemplate("발송 대상을 마케팅 수신 동의 고객으로 필터링 ({channels_without} 경로 고객 제외)", (ICNA_50_1,)),
        ActionTemplate("문자 본문에 (광고) 표시, 전송자 명칭, 수신거부 방법 포함", (ICNA_50_1,)),
        ActionTemplate("마케팅 업무를 문자 업체에 위탁한다는 사실을 고객에게 알렸는지 확인", (PIPA_26_3,)),
    ],
    "marketing.none": [
        ActionTemplate("마케팅 수신 동의를 먼저 받은 뒤 발송", (ICNA_50_1,)),
    ],
    "marketing.legal_only": [
        ActionTemplate("대상 고객의 마케팅 수신 동의 보유 여부 확인", (ICNA_50_1,)),
    ],
    # ---- 기타 ----
    "purpose_deviation.review": [
        ActionTemplate("수집 목적과 이용 목적의 관련성을 담당자가 검토", (PIPA_18_1, PIPA_15_1)),
    ],
    "special.minor": [
        ActionTemplate("만 14세 미만 아동 정보 포함 여부와 법정대리인 동의 확보 여부를 담당자가 검토", (PIPA_22_2,)),
    ],
    "special.sector": [
        ActionTemplate("특례 업종·민감정보 해당 여부와 개별법 적용을 담당자가 검토", ()),
    ],
}

POLICY_REVISION_KEYS = {k for k, v in ACTION_TEMPLATES.items() if any(t.needs_policy_revision for t in v)}


def _placeholders(slots: Slots, outcomes: list[RuleOutcome]) -> dict[str, str]:
    channels_without = ""
    for o in outcomes:
        if "마케팅 동의 없는 경로" in o.internal:
            channels_without = o.internal["마케팅 동의 없는 경로"]
    return {
        "vendor": slots.counterparty_name or "수탁사",
        "sub_vendor": slots.sub_vendor_name or "재수탁 업체",
        "partner": slots.counterparty_name or "판매자",
        "channels_without": channels_without or "동의 없는",
    }


def build_actions(slots: Slots, outcomes: list[RuleOutcome], evidences: list[EvidenceWithLabel]) -> tuple[list[Action], list[str]]:
    """outcomes 순서대로 템플릿을 펼쳐 번호를 매긴다. 반환: (actions, warnings)."""
    values = _placeholders(slots, outcomes)
    available = {e.chunk_id for e in evidences}
    actions: list[Action] = []
    warnings: list[str] = []
    seen: set[str] = set()
    for o in outcomes:
        for t in ACTION_TEMPLATES.get(o.condition_key, []):
            text = t.text.format(**values)
            if text in seen:
                continue
            seen.add(text)
            ids = list(t.evidence_ids)
            if evidences:
                dropped = [i for i in ids if i not in available]
                ids = [i for i in ids if i in available]
                if dropped:
                    warnings.append(f"[조치] 2번 근거 목록에 없어 인용하지 않은 조문: {', '.join(dropped)}")
            actions.append(Action(step=len(actions) + 1, text=text, evidence_ids=ids))
    return actions, warnings


def needs_policy_revision(outcomes: list[RuleOutcome]) -> bool:
    return any(o.condition_key in POLICY_REVISION_KEYS for o in outcomes)


__all__ = ["ACTION_TEMPLATES", "ActionTemplate", "build_actions", "needs_policy_revision", "resolve_evidence_ids"]
