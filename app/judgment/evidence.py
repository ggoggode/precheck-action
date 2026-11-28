"""(쟁점, 사내 조건) 조합 → 근거 chunk_id.

※ 아이디는 형식 예시(개인정보 보호법 조문 번호 기반). 실제 chunk_id는 1번 지식베이스 기준으로 확정한다.
2번이 evidences를 넘기면 그 목록에 있는 아이디만 인용하고, 나머지는 warnings에 남긴다.
"""
from __future__ import annotations

from app.schemas import EvidenceWithLabel

# 개인정보 보호법
PIPA_15_1 = "PIPA-15-1"  # 수집·이용 (동의 범위)
PIPA_17_1 = "PIPA-17-1"  # 제3자 제공 동의
PIPA_18_1 = "PIPA-18-1"  # 목적 외 이용·제공 제한
PIPA_22_2 = "PIPA-22-2-1"  # 만 14세 미만 아동 법정대리인 동의
PIPA_26_1 = "PIPA-26-1"  # 위탁 시 문서(계약) 체결
PIPA_26_2 = "PIPA-26-2"  # 수탁자·위탁 업무 공개
PIPA_26_3 = "PIPA-26-3"  # 마케팅 업무 위탁 시 고지
PIPA_26_4 = "PIPA-26-4"  # 수탁자 교육·관리·감독
PIPA_26_6 = "PIPA-26-6"  # 재위탁 시 위탁자 동의
PIPA_28_8 = "PIPA-28-8-1"  # 국외 이전 요건
PIPA_30_1 = "PIPA-30-1"  # 처리방침 수립·공개
# 정보통신망법
ICNA_50_1 = "ICNA-50-1"  # 영리목적 광고성 정보 전송 사전 동의

CONDITION_EVIDENCE: dict[str, list[str]] = {
    # 재위탁
    "re_entrustment.allowed": [PIPA_26_6, PIPA_26_2],
    "re_entrustment.written_consent": [PIPA_26_6, PIPA_26_4, PIPA_26_2],
    "re_entrustment.prohibited": [PIPA_26_6, PIPA_26_1],
    "re_entrustment.legal_only": [PIPA_26_6],
    # 위탁
    "entrustment.registered_disclosed": [PIPA_26_1, PIPA_26_2],
    "entrustment.not_registered": [PIPA_26_1, PIPA_26_2],
    "entrustment.not_disclosed": [PIPA_26_2, PIPA_30_1],
    "entrustment.legal_only": [PIPA_26_1, PIPA_26_2],
    # 제3자 제공
    "third_party.within_purpose": [PIPA_17_1],
    "third_party.out_of_purpose": [PIPA_17_1, PIPA_18_1],
    "third_party.not_disclosed": [PIPA_17_1, PIPA_30_1],
    "third_party.not_registered": [PIPA_17_1, PIPA_30_1],
    "third_party.legal_only": [PIPA_17_1],
    # 국외 이전
    "overseas.domestic": [PIPA_28_8],
    "overseas.prohibited": [PIPA_28_8, PIPA_26_1],
    "overseas.allowed": [PIPA_28_8],
    "overseas.unknown": [PIPA_28_8],
    # AI 학습 활용
    "ai_training.prohibited": [PIPA_18_1, PIPA_26_1],
    "ai_training.not_used": [PIPA_26_1],  # 학습에 안 씀: 위탁 문서의 목적 외 처리 금지로 충분
    "ai_training.allowed": [PIPA_15_1, PIPA_26_1],
    "ai_training.conditional": [PIPA_15_1, PIPA_26_1],
    "ai_training.unknown": [PIPA_18_1],
    # 광고성 정보
    "marketing.all_consented": [ICNA_50_1],
    "marketing.partial": [ICNA_50_1, PIPA_26_3],
    "marketing.none": [ICNA_50_1],
    "marketing.legal_only": [ICNA_50_1],
    # 목적 외 이용
    "purpose_deviation.review": [PIPA_18_1, PIPA_15_1],
    # 특례
    "special.minor": [PIPA_22_2],
    "special.sector": [],
    "insufficient": [],
}


def resolve_evidence_ids(
    condition_key: str, evidences: list[EvidenceWithLabel]
) -> tuple[list[str], list[str]]:
    """템플릿 근거 아이디를 2번이 넘긴 근거 목록과 대조한다.

    반환: (인용할 아이디, 목록에 없어 제외한 아이디)
    evidences가 비어 있으면 대조 없이 템플릿 아이디를 그대로 쓴다.
    """
    wanted = CONDITION_EVIDENCE.get(condition_key, [])
    if not evidences:
        return list(wanted), []
    available = {e.chunk_id for e in evidences}
    cited = [w for w in wanted if w in available]
    dropped = [w for w in wanted if w not in available]
    return cited, dropped
