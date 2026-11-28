from app.judgment import evaluate
from app.schemas import Issue, RiskFactor, StorageLocation, Verdict

from .scenarios import scenario1, scenario2, scenario3


def _issue(ev, issue):
    return next(p for p in ev.per_issue if p.issue == issue)


def test_scenario1_vendor_a_possible(db):
    ev = evaluate(db, scenario1("A고객센터", "알파AI"))
    assert not ev.is_need_info
    assert ev.verdict == Verdict.POSSIBLE
    re = _issue(ev, Issue.RE_ENTRUSTMENT)
    assert re.internal["계약상 재위탁"] == "허용" and re.internal["보관 위치"] == "국내"
    assert "PIPA-26-6" in re.evidence_ids


def test_scenario1_vendor_b_conditional(db):
    ev = evaluate(db, scenario1("B고객센터", "베타AI"))
    assert ev.verdict == Verdict.CONDITIONAL
    re = _issue(ev, Issue.RE_ENTRUSTMENT)
    assert re.internal == {
        "계약상 재위탁": "사전 서면 동의",
        "재수탁 현황": "미등록",
        "보관 위치": "국내",
        "처리방침 재수탁자 공개": "미공개",
    }
    assert [r.function for r in ev.lookups] == ["get_vendor", "get_vendor_contract", "get_subcontractors", "check_policy_disclosure"]


def test_scenario1_vendor_c_impossible_overseas(db):
    # 질문에서는 국내라고 했지만 재수탁 현황(감마AI)이 해외 → DB가 우선
    ev = evaluate(db, scenario1("C고객센터", "감마AI", storage=StorageLocation.DOMESTIC))
    assert ev.verdict == Verdict.IMPOSSIBLE
    assert _issue(ev, Issue.RE_ENTRUSTMENT).verdict == Verdict.POSSIBLE
    ov = _issue(ev, Issue.OVERSEAS_TRANSFER)
    assert ov.verdict == Verdict.IMPOSSIBLE and ov.internal["계약상 국외 이전"] == "불가"


def test_scenario1_storage_unknown_undetermined_with_branches(db):
    ev = evaluate(db, scenario1("B고객센터", "베타AI", storage=StorageLocation.UNKNOWN))
    assert ev.verdict == Verdict.UNDETERMINED
    assert "storage_location" in ev.missing
    assert {b.condition: b.verdict for b in ev.branches} == {
        "보관 위치가 국내": Verdict.POSSIBLE,
        "보관 위치가 해외": Verdict.IMPOSSIBLE,
    }


def test_scenario1_prohibited_vendor(db):
    ev = evaluate(db, scenario1("D문자", "베타AI"))
    assert ev.verdict == Verdict.IMPOSSIBLE
    assert _issue(ev, Issue.RE_ENTRUSTMENT).internal["계약상 재위탁"] == "금지"


def test_unknown_vendor_returns_need_info(db):
    ev = evaluate(db, scenario1("없는업체", "베타AI"))
    assert ev.is_need_info and "없는업체" in ev.need_info
    assert ev.missing == ["counterparty_name"]


def test_role_source_mismatch_need_info(db):
    req = scenario1("B고객센터", "베타AI")
    req.slots.data_source = "고객사"
    ev = evaluate(db, req)
    assert ev.is_need_info and "수탁자" in ev.need_info


def test_insufficient_forces_undetermined(db):
    req = scenario1("A고객센터", "알파AI")
    req.classification.insufficient = ["처리 항목에 민감정보 포함 여부"]
    ev = evaluate(db, req)
    assert ev.verdict == Verdict.UNDETERMINED
    assert "처리 항목에 민감정보 포함 여부" in ev.missing


def test_special_risk_requires_review(db):
    req = scenario1("A고객센터", "알파AI")
    req.classification.risk_factors.append(RiskFactor.MINOR_UNDER_14)
    ev = evaluate(db, req)
    assert ev.verdict == Verdict.UNDETERMINED
    assert any("담당자 검토" in w for w in ev.warnings)


def test_scenario2_marketing_partial(db):
    ev = evaluate(db, scenario2())
    assert ev.verdict == Verdict.CONDITIONAL
    mk = _issue(ev, Issue.MARKETING)
    assert mk.verdict == Verdict.CONDITIONAL and "비회원 주문" in mk.internal["마케팅 동의 없는 경로"]
    assert _issue(ev, Issue.ENTRUSTMENT).verdict == Verdict.POSSIBLE


def test_scenario2_member_only_possible(db):
    ev = evaluate(db, scenario2(channel="회원가입"))
    assert ev.verdict == Verdict.POSSIBLE


def test_scenario2_unregistered_vendor_conditional(db):
    ev = evaluate(db, scenario2(vendor="G신규문자", channel="회원가입"))
    assert ev.verdict == Verdict.CONDITIONAL
    assert _issue(ev, Issue.ENTRUSTMENT).internal["위탁 현황 등록"] == "미등록(검토 중)"


def test_scenario3_third_party_out_of_purpose(db):
    ev = evaluate(db, scenario3())
    assert ev.verdict == Verdict.IMPOSSIBLE
    tp = _issue(ev, Issue.THIRD_PARTY)
    assert tp.internal["동의받은 제공 목적"] == "주문 상품 배송·교환"


def test_scenario3_within_purpose_possible(db):
    ev = evaluate(db, scenario3(purpose_detail="주문 상품 배송·교환"))
    assert ev.verdict == Verdict.POSSIBLE


def test_scenario3_unknown_partner_need_info(db):
    ev = evaluate(db, scenario3(partner="판매자Z"))
    assert ev.is_need_info


def test_internal_disabled_legal_only(db):
    req = scenario1("C고객센터", "감마AI")
    req.internal_enabled = False
    ev = evaluate(db, req)
    assert ev.lookups == [] and ev.internal_enabled is False
    assert _issue(ev, Issue.RE_ENTRUSTMENT).verdict == Verdict.CONDITIONAL


def test_purpose_match_ignores_filler_words():
    from app.judgment.rules import _purpose_matches
    allowed = ["주문 상품 배송·교환"]
    assert _purpose_matches("교환 처리", allowed)
    assert _purpose_matches("배송", allowed)
    assert not _purpose_matches("신상품 홍보", allowed)
    assert not _purpose_matches("리뷰 이벤트", allowed)
    assert not _purpose_matches("처리", allowed)  # 일반어만 남으면 비교하지 않는다
    assert _purpose_matches("교환 상품 회수", allowed)  # 동의 목적의 행위 낱말(교환)이 들어 있음
    assert not _purpose_matches("상품 홍보", allowed)  # 일반어(상품)만 겹치면 다른 목적
    assert not _purpose_matches("주문 알림", allowed)
    assert _purpose_matches("A/S 일정 안내", ["A/S 안내"])


def test_ai_training_not_used_cites_entrustment_document_rule(db):
    """학습에 안 쓰면 근거는 위탁 문서의 목적 외 처리 금지(제26조 제1항)."""
    from app.judgment.evidence import CONDITION_EVIDENCE
    assert CONDITION_EVIDENCE["ai_training.not_used"] == ["PIPA-26-1"]
