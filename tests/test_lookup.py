from app.lookup import LookupRecorder, call_tool, plan_lookups, run_lookups, tool_names
from app.lookup.functions import check_policy_disclosure, get_consent_status, get_partner, get_vendor, get_vendor_contract
from app.schemas import Classification, Issue, RiskFactor, Slots


def test_vendor_lookups(db):
    assert get_vendor(db, "B고객센터").found
    assert not get_vendor(db, "없는업체").found
    assert get_vendor(db, "G신규문자")["registered"] is False
    c = get_vendor_contract(db, "b고객센터")  # 공백·대소문자 무시
    assert c["re_entrustment"] == "사전 서면 동의" and c["overseas_transfer_allowed"] is False


def test_partner_and_disclosure(db):
    p = get_partner(db, "판매자X")
    assert p["provision_purposes"] == ["주문 상품 배송·교환"]
    d = check_policy_disclosure(db, "알파AI", role="재수탁자")
    assert d["disclosed"] is True
    assert check_policy_disclosure(db, "베타AI")["disclosed"] is False


def test_consent_status(db):
    all_ch = get_consent_status(db, None, "마케팅")
    assert all_ch["any_consented"] and not all_ch["all_consented"]
    assert "비회원 주문" in all_ch["not_consented_channels"]
    tp = get_consent_status(db, None, "리뷰 이벤트")
    assert tp["any_consented"] is False
    tp2 = get_consent_status(db, "회원가입", "주문 상품 배송·교환")
    assert tp2["all_consented"] is True


def test_plan_and_run_lookups(db):
    cls = Classification(issues=[Issue.RE_ENTRUSTMENT], risk_factors=[RiskFactor.AI_USE])
    plan = plan_lookups(cls)
    assert plan == ["vendor", "vendor_contract", "subcontractors", "sub_vendor_disclosure"]
    slots = Slots(counterparty_name="B고객센터")  # sub_vendor_name 없음 → 재수탁자 공개 조회는 건너뜀
    ctx, rec = run_lookups(db, slots, cls)
    assert ctx.found("vendor_contract") and "sub_vendor_disclosure" in ctx.skipped
    assert [r.function for r in rec.records] == ["get_vendor", "get_vendor_contract", "get_subcontractors"]


def test_recorder_dedupes(db):
    rec = LookupRecorder(db)
    rec.call("get_vendor", vendor_name="A고객센터")
    rec.call("get_vendor", vendor_name="A고객센터")
    assert len(rec.records) == 1


def test_tool_dispatch(db):
    assert "get_consent_status" in tool_names()
    out = call_tool(db, "check_policy_disclosure", {"entity_name": "D문자", "role": None})
    assert out["found"] and out["roles"] == ["수탁자"]
    out2 = call_tool(db, "get_consent_status", {"collection_channel": None, "purpose": "마케팅"})
    assert out2["consented_channels"] == ["회원가입", "이벤트 응모"]


def test_third_party_consent_ignores_filler_words(db):
    """동의 조회도 판정 룰과 같은 기준으로 목적을 비교한다 ("교환 처리" = 동의 목적 "주문 상품 배송·교환")."""
    from app.lookup.functions import get_consent_status
    assert get_consent_status(db, purpose="교환 처리")["any_consented"]
    assert not get_consent_status(db, purpose="신상품 홍보")["any_consented"]
