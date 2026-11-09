import json

from pydantic import TypeAdapter

from app.schemas import JudgeRequest, JudgeResponse, JudgeResult, NeedInfo, Verdict, most_severe


def test_most_severe_order():
    assert most_severe([Verdict.POSSIBLE, Verdict.CONDITIONAL]) == Verdict.CONDITIONAL
    assert most_severe([Verdict.CONDITIONAL, Verdict.UNDETERMINED]) == Verdict.UNDETERMINED
    assert most_severe([Verdict.UNDETERMINED, Verdict.IMPOSSIBLE]) == Verdict.IMPOSSIBLE
    assert most_severe([]) == Verdict.UNDETERMINED


def test_request_defaults_unknown():
    req = JudgeRequest(session_id="s1", question="q")
    assert req.slots.our_role == "unknown"
    assert req.classification.issues == []


def test_response_discriminator():
    ta = TypeAdapter(JudgeResponse)
    r = ta.validate_python({"type": "result", "verdict": "가능", "per_issue": [], "actions": []})
    assert isinstance(r, JudgeResult)
    n = ta.validate_python({"type": "need_info", "missing": ["보관 위치"], "question": "어디에 보관하나요?"})
    assert isinstance(n, NeedInfo)
    assert json.loads(ta.dump_json(n))["type"] == "need_info"
