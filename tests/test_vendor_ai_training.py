"""수탁사의 AI 학습은 어느 경로(위탁, 자기 목적 이용)로 판단하든 위탁 계약의 AI 학습 조항을 따른다.

업체별 결과를 외우지 않고, 시드 계약 조건에서 기대 판정을 계산해 모든 수탁사와 대조한다.
"""
import pytest

from app.db.seed import VENDORS
from app.schemas import (
    AiTraining,
    Classification,
    CounterpartyType,
    DataSource,
    Issue,
    JudgeRequest,
    OurRole,
    Slots,
    UsagePurpose,
    Verdict,
)
from app.service import judge

from .scenarios import EVIDENCES, scenario3

CONTRACTED = [v["name"] for v in VENDORS if v["contract"]]
AI_ALLOWED = {v["name"]: v["contract"]["ai_training_allowed"] for v in VENDORS if v["contract"]}


def _request(name: str, issues: list[Issue], ai: AiTraining, counterparty=CounterpartyType.VENDOR) -> JudgeRequest:
    slots = Slots(
        our_role=OurRole.CONTROLLER,
        data_source=DataSource.OWN_CUSTOMER,
        counterparty=counterparty,
        counterparty_name=name,
        purpose=UsagePurpose.ON_BEHALF,
        purpose_detail="업무 처리",
        data_items=["이름"],
        ai_training=ai,
    )
    return JudgeRequest(session_id=f"ai-{name}", question="q", slots=slots, classification=Classification(issues=issues), evidences=EVIDENCES)


def _ai(res):
    return next((p for p in res.per_issue if p.issue == Issue.AI_TRAINING), None)


def _expected(name: str) -> Verdict:
    return Verdict.CONDITIONAL if AI_ALLOWED[name] else Verdict.IMPOSSIBLE


@pytest.mark.parametrize("name", CONTRACTED)
def test_entrustment_path_checks_contract_for_ai_training(db, name):
    """위탁 쟁점만 받아도 AI 학습을 하면 계약 조항으로 판정한다 (계약 조회를 빠뜨리지 않는다)."""
    res = judge(db, _request(name, [Issue.ENTRUSTMENT], AiTraining.YES))
    assert _ai(res).verdict == _expected(name)


@pytest.mark.parametrize("name", CONTRACTED)
def test_own_use_path_still_checks_contract_for_ai_training(db, name):
    """수탁사가 자기 목적으로 쓰는 것(제3자 제공)으로 봐도 계약의 AI 학습 조항을 함께 본다."""
    res = judge(db, _request(name, [Issue.THIRD_PARTY], AiTraining.YES))
    assert _ai(res).verdict == _expected(name)
    if not AI_ALLOWED[name]:
        assert res.verdict == Verdict.IMPOSSIBLE


@pytest.mark.parametrize("name", CONTRACTED)
def test_own_use_without_ai_training_adds_nothing(db, name):
    res = judge(db, _request(name, [Issue.THIRD_PARTY], AiTraining.NO))
    assert _ai(res) is None


def test_unregistered_recipient_gets_no_contract_check(db):
    """등록된 수탁사가 아닌 상대(입점 판매자 등)에게는 위탁 계약 조항을 걸지 않는다."""
    req = scenario3("판매자X", "주문 상품 배송·교환")
    req.slots.ai_training = AiTraining.YES
    res = judge(db, req)
    assert res.type == "result" and _ai(res) is None
