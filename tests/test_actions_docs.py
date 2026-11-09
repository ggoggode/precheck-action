from app.actions import NoopPolisher, validate_document
from app.schemas import JudgeResult, NeedInfo, Verdict
from app.service import judge

from .scenarios import scenario1, scenario2, scenario3


def test_vendor_b_actions_and_documents(db):
    res = judge(db, scenario1("B고객센터", "베타AI"))
    assert isinstance(res, JudgeResult)
    assert res.verdict == Verdict.CONDITIONAL
    texts = [a.text for a in res.actions]
    assert texts[0].startswith("B고객센터에 재위탁 서면 동의 회신")
    assert any("베타AI 관리·감독 계획" in t for t in texts)
    assert any("재수탁자 베타AI 추가" in t for t in texts)
    assert [a.step for a in res.actions] == list(range(1, len(res.actions) + 1))
    assert res.actions[0].evidence_ids == ["PIPA-26-6"]
    # 문서 3종 모두 생성
    assert "결론: 조건부 가능" in res.documents.reply
    assert "재위탁 서면 동의 조건" in res.documents.vendor_reply and "국외 이전 금지" in res.documents.vendor_reply
    assert "| 재수탁자 | 베타AI |" in res.documents.policy_revision
    assert not any("검증에 실패" in w for w in res.warnings)


def test_vendor_c_rejection_letter(db):
    res = judge(db, scenario1("C고객센터", "감마AI"))
    assert res.verdict == Verdict.IMPOSSIBLE
    assert "거절 사유" in res.documents.vendor_reply and "국내로 한정" in res.documents.vendor_reply
    assert any("국내 보관 조건으로 재협의" in a.text for a in res.actions)
    # 재위탁 자체는 허용이라 처리방침 개정 문구도 생성되지만 결론은 불가로 표기
    assert "적용 결론: 불가" in res.documents.policy_revision


def test_vendor_a_approval_letter(db):
    res = judge(db, scenario1("A고객센터", "알파AI"))
    assert res.verdict == Verdict.POSSIBLE
    assert "재위탁 승인 조건" in res.documents.vendor_reply
    assert res.actions[0].text.startswith("A고객센터에 재위탁 승인 회신")


def test_scenario2_filtering_action(db):
    res = judge(db, scenario2())
    assert res.verdict == Verdict.CONDITIONAL
    assert any("비회원 주문 경로 고객 제외" in a.text for a in res.actions)
    assert res.documents.vendor_reply is None  # 재위탁 건이 아님
    assert res.documents.policy_revision is None  # D문자는 이미 공개됨


def test_scenario3_alternative_action(db):
    res = judge(db, scenario3())
    assert res.verdict == Verdict.IMPOSSIBLE
    assert any("직접 이벤트를 안내" in a.text for a in res.actions)
    assert "결론: 불가" in res.documents.reply


def test_need_info_response(db):
    res = judge(db, scenario1("없는업체", "베타AI"))
    assert isinstance(res, NeedInfo)
    assert res.missing == ["counterparty_name"]


def test_evidence_filtering_warns(db):
    req = scenario1("B고객센터", "베타AI")
    req.evidences = [e for e in req.evidences if e.chunk_id != "PIPA-26-4"]
    res = judge(db, req)
    assert all("PIPA-26-4" not in a.evidence_ids for a in res.actions)
    assert any("PIPA-26-4" in w for w in res.warnings)
    assert "PIPA-26-4" not in res.documents.reply


def test_validate_document_catches_problems():
    allowed = {"PIPA-26-6"}
    ok = "결론: 조건부 가능\n근거 PIPA-26-6"
    assert validate_document(ok, Verdict.CONDITIONAL, allowed) == []
    bad = "결론: 가능\n근거 PIPA-99-1"
    problems = validate_document(bad, Verdict.CONDITIONAL, allowed)
    assert len(problems) == 3


class _BadPolisher:
    def polish(self, kind, text):
        return text.replace("결론: 조건부 가능", "결론: 가능") + "\n근거 PIPA-99-9"


def test_bad_polish_falls_back_to_template(db):
    req = scenario1("B고객센터", "베타AI")
    res = judge(db, req, polisher=_BadPolisher())
    baseline = judge(db, req, polisher=NoopPolisher())
    assert res.documents.reply == baseline.documents.reply
    assert any("검증에 실패" in w for w in res.warnings)
