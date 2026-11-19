"""조치 목록의 일반 규칙 검사.

특정 업체나 시나리오의 결과를 외워서 맞추는 테스트가 아니다.
"최종 판정이 불가·판단 불가면 진행용 조치를 내지 않는다"는 규칙이
쟁점·사내 조건의 모든 조합에서 지켜지는지 본다. 룰이나 템플릿이 늘어도 그대로 통과해야 한다.
"""
from itertools import product

import pytest

from app.actions import NoopPolisher
from app.actions.templates import (
    ACTION_TEMPLATES,
    BLOCKING_VERDICTS,
    CONFIRM_ACTION,
    FALLBACK_ACTION,
    build_actions,
    needs_policy_revision,
)
from app.judgment import RuleOutcome, evaluate
from app.schemas import AiTraining, Issue, JudgeResult, RiskFactor, Slots, StorageLocation, Verdict
from app.schemas.common import most_severe
from app.service import to_response

from .scenarios import scenario1, scenario2, scenario3

SLOTS = Slots(counterparty_name="갑업체", sub_vendor_name="을업체")
KEYS = list(ACTION_TEMPLATES)
# 템플릿에 없는 조건 키도 섞는다. 룰이 새로 생겼는데 템플릿을 아직 안 만든 경우를 흉내 낸다
KEYS_WITH_UNKNOWN = [*KEYS, "new_rule.not_in_templates"]


def _texts(outcomes: list[RuleOutcome]) -> list[str]:
    """최종 판정을 따지지 않았을 때 이 쟁점들이 만드는 조치 문구."""
    return [a.text for a in build_actions(SLOTS, outcomes, [])[0]]


def _check(outcomes: list[RuleOutcome], actions, overall: Verdict, unresolved: list[str]) -> None:
    texts = [a.text for a in actions]
    assert [a.step for a in actions] == list(range(1, len(actions) + 1)), "번호는 1부터 빠짐없이"
    assert len(texts) == len(set(texts)), "같은 조치가 두 번 나오면 안 된다"

    if overall not in BLOCKING_VERDICTS:
        # 진행하는 결과면 모든 쟁점의 조치가 그대로 나온다
        assert texts == _texts(outcomes)
        return

    blocking_texts = set(_texts([o for o in outcomes if o.verdict in BLOCKING_VERDICTS]))
    confirm_texts = {CONFIRM_ACTION.format(item=item) for item in unresolved}
    # 진행을 막은 쟁점의 조치, 부족한 정보 확인, 담당자 검토 말고는 나오면 안 된다
    assert set(texts) <= blocking_texts | confirm_texts | {FALLBACK_ACTION}
    # 부족한 정보는 하나도 빠짐없이 확인 조치로 나온다
    assert confirm_texts <= set(texts)
    # 진행할 수 없는데 할 일이 없는 결과는 없다
    assert texts
    assert (FALLBACK_ACTION in texts) == (not blocking_texts and not confirm_texts)


@pytest.mark.parametrize("unresolved", [[], ["민감정보 포함 여부"], ["항목 A", "항목 B"]])
def test_rule_holds_for_every_pair_of_outcomes(unresolved):
    """조건 키 2개 × 판정 4종의 모든 조합 (템플릿에 없는 키 포함)."""
    verdicts = list(Verdict)
    count = 0
    for (k1, v1), (k2, v2) in product(product(KEYS_WITH_UNKNOWN, verdicts), repeat=2):
        outcomes = [
            RuleOutcome(issue=Issue.RE_ENTRUSTMENT, verdict=v1, condition_key=k1),
            RuleOutcome(issue=Issue.OVERSEAS_TRANSFER, verdict=v2, condition_key=k2),
        ]
        overall = most_severe([v1, v2])
        actions, _ = build_actions(SLOTS, outcomes, [], overall=overall, unresolved=unresolved)
        _check(outcomes, actions, overall, unresolved)
        if overall in BLOCKING_VERDICTS:
            assert not needs_policy_revision(outcomes, overall)
        count += 1
    assert count == (len(KEYS_WITH_UNKNOWN) * 4) ** 2


def test_rule_holds_with_no_outcomes_at_all():
    """쟁점 결과가 하나도 없이 판정이 보류돼도 할 일은 나온다."""
    actions, _ = build_actions(SLOTS, [], [], overall=Verdict.UNDETERMINED)
    assert [a.text for a in actions] == [FALLBACK_ACTION]
    actions, _ = build_actions(SLOTS, [], [], overall=Verdict.UNDETERMINED, unresolved=["민감정보 포함 여부"])
    assert [a.text for a in actions] == ["민감정보 포함 여부 확인 후 다시 점검"]


def test_without_overall_nothing_is_filtered():
    """최종 판정을 주지 않으면 예전 동작 그대로다 (다른 곳에서 부르는 코드가 깨지지 않게)."""
    outcomes = [RuleOutcome(issue=Issue.RE_ENTRUSTMENT, verdict=Verdict.POSSIBLE, condition_key="re_entrustment.allowed")]
    assert len(build_actions(SLOTS, outcomes, [])[0]) == len(ACTION_TEMPLATES["re_entrustment.allowed"])


def _real_requests():
    """실제 룰을 거치는 요청을 넓게 만든다: 업체 × 보관 위치 × AI 학습 × 부족 정보 × 특례."""
    vendors = [("A고객센터", "알파AI"), ("B고객센터", "베타AI"), ("C고객센터", "감마AI"), ("D문자", "베타AI"), ("G신규문자", "새AI")]
    for (vendor, sub), storage, ai, insufficient, minor in product(
        vendors, StorageLocation, AiTraining, ([], ["민감정보 포함 여부"]), (False, True)
    ):
        req = scenario1(vendor, sub, storage=storage, ai_training=ai)
        req.classification.insufficient = list(insufficient)
        if minor:
            req.classification.risk_factors = [*req.classification.risk_factors, RiskFactor.MINOR_UNDER_14]
        yield f"s1/{vendor}/{storage.value}/{ai.value}/{bool(insufficient)}/{minor}", req
    for vendor, channel in product(["D문자", "E택배", "G신규문자"], [None, "회원가입", "비회원 주문"]):
        yield f"s2/{vendor}/{channel}", scenario2(vendor, channel)
    for partner, purpose in product(["판매자X", "판매자Y"], ["리뷰 이벤트", "주문 상품 배송·교환", "A/S 안내"]):
        yield f"s3/{partner}/{purpose}", scenario3(partner, purpose)


def test_rule_holds_through_real_rules(db):
    """실제 판정 룰을 거친 결과에서도 같은 규칙이 지켜진다. 문서도 조치 목록과 어긋나지 않는다."""
    seen: dict[Verdict, int] = {}
    for name, req in _real_requests():
        ev = evaluate(db, req)
        res = to_response(req, ev, NoopPolisher())
        if not isinstance(res, JudgeResult):
            continue  # 되물음은 조치가 없다
        seen[res.verdict] = seen.get(res.verdict, 0) + 1
        try:
            # 실제 응답은 근거 목록에 따라 인용만 달라지고 문구는 같다
            assert [a.text for a in res.actions] == [
                a.text
                for a in build_actions(req.slots, ev.outcomes, [], overall=res.verdict, unresolved=req.classification.insufficient)[0]
            ]
            _check_real(req, ev.outcomes, res)
        except AssertionError as e:
            raise AssertionError(f"{name} (최종 {res.verdict.value}): {e}") from e
    # 네 가지 판정이 모두 실제로 나왔는지 (한쪽만 검사하고 통과하는 것을 막는다)
    assert set(seen) == set(Verdict), seen


def _check_real(req, outcomes, res: JudgeResult) -> None:
    values_slots = req.slots
    texts = [a.text for a in res.actions]
    full = [a.text for a in build_actions(values_slots, outcomes, [])[0]]
    if res.verdict not in BLOCKING_VERDICTS:
        assert texts == full
        return
    blocking = {a.text for a in build_actions(values_slots, [o for o in outcomes if o.verdict in BLOCKING_VERDICTS], [])[0]}
    confirm = {CONFIRM_ACTION.format(item=i) for i in req.classification.insufficient}
    assert set(texts) <= blocking | confirm | {FALLBACK_ACTION}
    assert confirm <= set(texts)
    assert texts
    assert res.documents.policy_revision is None
    # 회신문의 "해야 할 일"에도 빠진 조치가 다시 들어가면 안 된다
    for dropped in set(full) - set(texts):
        assert dropped not in res.documents.reply
