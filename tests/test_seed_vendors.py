"""시드의 수탁사 전체에 대한 일반 규칙 검사.

업체별 결과를 외워서 맞추지 않는다. 시드에 적힌 계약 조건에서 기대 판정을 계산해
모든 수탁사 × 쟁점 × AI 학습 × 보관 위치 조합과 대조한다. 수탁사를 더 넣어도 그대로 통과해야 한다.
"""
from itertools import product

import pytest

from app.db.seed import POLICY_DISCLOSURES, VENDORS
from app.schemas import (
    AiTraining,
    Classification,
    CounterpartyType,
    DataSource,
    Issue,
    JudgeRequest,
    OurRole,
    Slots,
    StorageLocation,
    UsagePurpose,
    Verdict,
)
from app.service import judge

from .scenarios import EVIDENCES, scenario1

DISCLOSED_VENDORS = {d["entity_name"] for d in POLICY_DISCLOSURES if d["role"] == "수탁자"}
NAMES = [v["name"] for v in VENDORS]
BY_NAME = {v["name"]: v for v in VENDORS}


def _request(vendor: str, issues: list[Issue], **slots) -> JudgeRequest:
    base = dict(
        our_role=OurRole.CONTROLLER,
        data_source=DataSource.OWN_CUSTOMER,
        counterparty=CounterpartyType.VENDOR,
        counterparty_name=vendor,
        purpose=UsagePurpose.ON_BEHALF,
        purpose_detail="업무 처리",
        data_items=["이름"],
    )
    base.update(slots)
    return JudgeRequest(session_id=f"seed-{vendor}", question="q", slots=Slots(**base), classification=Classification(issues=issues), evidences=EVIDENCES)


def _issue(res, issue: Issue):
    return next((p for p in res.per_issue if p.issue == issue), None)


def test_new_vendor_categories_are_seeded():
    """시장 조사에서 제안한 범주가 들어 있고, 이름이 겹치지 않는다."""
    assert {"H클라우드", "I인증", "J추천", "K배송연동"} <= set(NAMES)
    assert len(NAMES) == len(set(NAMES))


@pytest.mark.parametrize("name", NAMES)
def test_entrustment_follows_registration_and_disclosure(db, name):
    vendor = BY_NAME[name]
    res = judge(db, _request(name, [Issue.ENTRUSTMENT]))
    registered = vendor.get("status", "등록") == "등록"
    expected = Verdict.POSSIBLE if registered and name in DISCLOSED_VENDORS else Verdict.CONDITIONAL
    assert _issue(res, Issue.ENTRUSTMENT).verdict == expected


@pytest.mark.parametrize("name", NAMES)
def test_overseas_follows_vendor_storage_and_contract(db, name):
    """보관 위치를 질문에서 못 받았으면 위탁 현황의 보관 위치와 계약상 국외 이전 조건으로 정한다."""
    vendor = BY_NAME[name]
    res = judge(db, _request(name, [Issue.ENTRUSTMENT, Issue.OVERSEAS_TRANSFER]))
    overseas = _issue(res, Issue.OVERSEAS_TRANSFER)
    if vendor["storage_location"] != "해외":
        assert overseas.verdict == Verdict.POSSIBLE
        return
    allowed = bool(vendor["contract"] and vendor["contract"]["overseas_transfer_allowed"])
    assert overseas.verdict == (Verdict.CONDITIONAL if allowed else Verdict.IMPOSSIBLE)


@pytest.mark.parametrize("name", NAMES)
def test_ai_training_follows_contract(db, name):
    vendor = BY_NAME[name]
    allowed = bool(vendor["contract"] and vendor["contract"]["ai_training_allowed"])
    used = _issue(judge(db, _request(name, [Issue.ENTRUSTMENT, Issue.AI_TRAINING], ai_training=AiTraining.YES)), Issue.AI_TRAINING)
    assert used.verdict == (Verdict.CONDITIONAL if allowed else Verdict.IMPOSSIBLE)
    unused = _issue(judge(db, _request(name, [Issue.ENTRUSTMENT, Issue.AI_TRAINING], ai_training=AiTraining.NO)), Issue.AI_TRAINING)
    assert unused.verdict == Verdict.POSSIBLE


@pytest.mark.parametrize("name", NAMES)
def test_re_entrustment_follows_contract(db, name):
    vendor = BY_NAME[name]
    res = judge(db, scenario1(name, "새로운AI"))
    if not vendor["contract"]:
        assert res.type == "need_info"  # 계약이 없는 업체는 재위탁을 판정할 근거가 없다
        return
    expected = {"허용": Verdict.POSSIBLE, "사전 서면 동의": Verdict.CONDITIONAL, "금지": Verdict.IMPOSSIBLE}[vendor["contract"]["re_entrustment"]]
    assert _issue(res, Issue.RE_ENTRUSTMENT).verdict == expected


def test_conditional_verdict_always_says_what_to_do(db):
    """조건부 가능인데 해야 할 일이 비어 있는 결과는 없다 (모든 수탁사 × 쟁점 × AI 학습 × 보관 위치)."""
    issue_sets = [
        [Issue.ENTRUSTMENT],
        [Issue.ENTRUSTMENT, Issue.OVERSEAS_TRANSFER],
        [Issue.ENTRUSTMENT, Issue.AI_TRAINING],
        [Issue.ENTRUSTMENT, Issue.OVERSEAS_TRANSFER, Issue.AI_TRAINING],
    ]
    checked = 0
    for name, issues, ai, storage in product(NAMES, issue_sets, AiTraining, StorageLocation):
        res = judge(db, _request(name, issues, ai_training=ai, storage_location=storage))
        if res.type == "result" and res.verdict == Verdict.CONDITIONAL:
            assert res.actions, f"{name} / {[i.value for i in issues]} / AI 학습 {ai.value} / 보관 {storage.value}"
            checked += 1
    for name, ai, storage in product(NAMES, AiTraining, StorageLocation):
        res = judge(db, scenario1(name, "새로운AI", storage=storage, ai_training=ai))
        if res.type == "result" and res.verdict == Verdict.CONDITIONAL:
            assert res.actions, f"재위탁 {name} / AI 학습 {ai.value} / 보관 {storage.value}"
            checked += 1
    assert checked > 0
