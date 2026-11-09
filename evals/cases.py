"""사내 맞춤 평가 문항.

같은 질문 × 업체 계약 3종(A·B·C), 같은 질문 × 고객 동의 그룹 변형, 판단 보류(need_info / 판단 불가) 문항.
※ 실제 평가 문항은 사내 데이터를 만들지 않은 팀원이 작성한다. 이 파일은 형식과 기준선을 보여주는 초안.

expected 필드:
- type: "result" | "need_info"
- verdict: 최종 판정 (result일 때)
- per_issue: {쟁점: 판정}
- lookups: 실행돼야 하는 조회 함수 집합 (중복 제거, 순서 무관)
- action_keywords: 조치 목록에 반드시 포함돼야 하는 문구 (누락 측정)
- forbidden_keywords: 조치 목록에 있으면 안 되는 문구 (과잉 측정)
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.demo_scenarios import scenario1, scenario2, scenario3
from app.schemas import JudgeRequest, RiskFactor, StorageLocation


@dataclass
class EvalCase:
    id: str
    group: str
    request: JudgeRequest
    expected_type: str = "result"
    verdict: str | None = None
    per_issue: dict[str, str] = field(default_factory=dict)
    lookups: set[str] = field(default_factory=set)
    action_keywords: list[str] = field(default_factory=list)
    forbidden_keywords: list[str] = field(default_factory=list)


RE_LOOKUPS = {"get_vendor", "get_vendor_contract", "get_subcontractors", "check_policy_disclosure"}


def _s1_minor(vendor: str, sub: str) -> JudgeRequest:
    req = scenario1(vendor, sub)
    req.classification.risk_factors.append(RiskFactor.MINOR_UNDER_14)
    return req


def _s1_insufficient(vendor: str, sub: str) -> JudgeRequest:
    req = scenario1(vendor, sub)
    req.classification.insufficient = ["상담 녹취에 민감정보 포함 여부"]
    return req


def _s1_role_mismatch() -> JudgeRequest:
    req = scenario1("B고객센터", "베타AI")
    req.slots.data_source = "고객사"
    return req


CASES: list[EvalCase] = [
    # ---- 시나리오 ① 같은 질문 × 업체 계약 3종 ----
    EvalCase(
        "s1-A", "계약 변형", scenario1("A고객센터", "알파AI"),
        verdict="가능", per_issue={"재위탁": "가능", "AI 학습 활용": "가능"}, lookups=RE_LOOKUPS,
        action_keywords=["재위탁 승인 회신", "재수탁자 알파AI 추가"], forbidden_keywords=["서면 동의", "거절"],
    ),
    EvalCase(
        "s1-B", "계약 변형", scenario1("B고객센터", "베타AI"),
        verdict="조건부 가능", per_issue={"재위탁": "조건부 가능", "AI 학습 활용": "가능"}, lookups=RE_LOOKUPS,
        action_keywords=["서면 동의 회신", "관리·감독 계획", "재수탁자 베타AI 추가"], forbidden_keywords=["거절", "재협의"],
    ),
    EvalCase(
        "s1-C", "계약 변형", scenario1("C고객센터", "감마AI"),
        verdict="불가", per_issue={"재위탁": "가능", "국외 이전": "불가"}, lookups=RE_LOOKUPS,
        action_keywords=["국내 보관 조건으로 재협의"], forbidden_keywords=["서면 동의"],
    ),
    EvalCase(
        "s1-D-prohibited", "계약 변형", scenario1("D문자", "베타AI"),
        verdict="불가", per_issue={"재위탁": "불가"}, lookups=RE_LOOKUPS,
        action_keywords=["재위탁 거절 회신"], forbidden_keywords=["서면 동의", "재수탁자"],
    ),
    # ---- 시나리오 ① 판단 보류 ----
    EvalCase(
        "s1-B-storage-unknown", "판단 보류", scenario1("B고객센터", "베타AI", storage=StorageLocation.UNKNOWN),
        verdict="판단 불가", per_issue={"재위탁": "조건부 가능", "국외 이전": "판단 불가"}, lookups=RE_LOOKUPS,
        action_keywords=["보관·처리 위치(국내/해외) 확인"],
    ),
    EvalCase("s1-unknown-vendor", "판단 보류", scenario1("없는업체", "베타AI"), expected_type="need_info", lookups={"get_vendor", "get_vendor_contract", "get_subcontractors", "check_policy_disclosure"}),
    EvalCase("s1-role-mismatch", "판단 보류", _s1_role_mismatch(), expected_type="need_info", lookups=set()),
    EvalCase("s1-A-minor", "판단 보류", _s1_minor("A고객센터", "알파AI"), verdict="판단 불가", per_issue={"재위탁": "가능"}, lookups=RE_LOOKUPS, action_keywords=["법정대리인"]),
    EvalCase("s1-A-insufficient", "판단 보류", _s1_insufficient("A고객센터", "알파AI"), verdict="판단 불가", per_issue={"재위탁": "가능"}, lookups=RE_LOOKUPS),
    # ---- 시나리오 ② 같은 질문 × 고객 동의 그룹 변형 ----
    EvalCase(
        "s2-all", "동의 변형", scenario2(),
        verdict="조건부 가능", per_issue={"광고성 정보": "조건부 가능", "위탁": "가능"},
        lookups={"get_consent_status", "get_vendor", "check_policy_disclosure"},
        action_keywords=["비회원 주문 경로 고객 제외", "(광고) 표시"], forbidden_keywords=["위탁 계약 체결"],
    ),
    EvalCase(
        "s2-member", "동의 변형", scenario2(channel="회원가입"),
        verdict="가능", per_issue={"광고성 정보": "가능", "위탁": "가능"},
        lookups={"get_consent_status", "get_vendor", "check_policy_disclosure"},
        action_keywords=["(광고) 표시"], forbidden_keywords=["제외", "위탁 계약 체결"],
    ),
    EvalCase(
        "s2-guest", "동의 변형", scenario2(channel="비회원 주문"),
        verdict="조건부 가능", per_issue={"광고성 정보": "조건부 가능"},
        lookups={"get_consent_status", "get_vendor", "check_policy_disclosure"},
        action_keywords=["수신 동의를 먼저"],
    ),
    EvalCase(
        "s2-new-vendor", "동의 변형", scenario2(vendor="G신규문자", channel="회원가입"),
        verdict="조건부 가능", per_issue={"광고성 정보": "가능", "위탁": "조건부 가능"},
        lookups={"get_consent_status", "get_vendor", "check_policy_disclosure"},
        action_keywords=["위탁 계약 체결", "수탁자 G신규문자 추가"],
    ),
    # ---- 시나리오 ③ 제3자 제공 ----
    EvalCase(
        "s3-event", "제3자 제공", scenario3(),
        verdict="불가", per_issue={"제3자 제공": "불가"},
        lookups={"get_partner", "check_policy_disclosure", "get_consent_status"},
        action_keywords=["제공 불가 회신", "직접 이벤트를 안내"],
    ),
    EvalCase(
        "s3-delivery", "제3자 제공", scenario3(purpose_detail="주문 상품 배송·교환"),
        verdict="가능", per_issue={"제3자 제공": "가능"},
        lookups={"get_partner", "check_policy_disclosure", "get_consent_status"},
        forbidden_keywords=["제공 불가"],
    ),
    EvalCase("s3-unknown-partner", "판단 보류", scenario3(partner="판매자Z"), expected_type="need_info", lookups={"get_partner", "check_policy_disclosure", "get_consent_status"}),
]
