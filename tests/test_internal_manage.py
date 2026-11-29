"""사내 현황 관리 API: 권한, 값 검사, 판정 반영, 변경 이력.

다른 테스트와 시드 데이터를 같이 쓰지 않는다. 여기서는 사내 현황을 실제로 고치므로 테스트마다 새 DB를 만든다.
업체별 결과를 외우지 않고, 고친 값에서 기대 판정을 계산해 모든 조합과 대조한다.
"""
from itertools import product

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_settings
from app.db import get_session
from app.db import models  # noqa: F401
from app.db.base import Base
from app.db.models import InternalChange, PolicyDisclosure
from app.db.seed import POLICY_DISCLOSURES, USERS, VENDORS, seed
from app.internal_manage import RE_ENTRUSTMENT_VALUES, STORAGE_VALUES, VENDOR_STATUS_VALUES, diff_states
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

from .scenarios import EVIDENCES, scenario1

PASSWORD = get_settings().seed_password
ADMIN, MANAGER, _ = (u["employee_no"] for u in USERS)
NAMES = [v["name"] for v in VENDORS]
WITH_CONTRACT = [v["name"] for v in VENDORS if v["contract"]]
RE_ENTRUSTMENT_VERDICT = {"허용": Verdict.POSSIBLE, "사전 서면 동의": Verdict.CONDITIONAL, "금지": Verdict.IMPOSSIBLE}
CONTRACT = {"re_entrustment": "사전 서면 동의", "overseas_transfer_allowed": False, "ai_training_allowed": False, "clause_ref": "제1조"}


def _memory_engine():
    return create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)


@pytest.fixture(scope="module")
def seeded():
    """시드를 한 번만 넣어 둔 원본 DB. 테스트마다 이것을 복사해 쓴다 (비밀번호 해시 계산이 느려서)."""
    engine = _memory_engine()
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as s:
        seed(s)
        s.commit()
    return engine


@pytest.fixture
def world(seeded):
    """테스트 하나만 쓰는 DB와, 그 DB에 붙은 클라이언트를 만들어 주는 함수."""
    from app.api.main import app

    engine = _memory_engine()
    source, target = seeded.raw_connection(), engine.raw_connection()
    source.driver_connection.backup(target.driver_connection)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    def _override():
        s = SessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_session] = _override
    opened: list[TestClient] = []

    def client(who: str) -> TestClient:
        """who: anon(로그인 안 함) / service(다른 서버) / manager / admin"""
        headers = {"X-Service-Token": get_settings().service_token} if who == "service" else {}
        c = TestClient(app, headers=headers)
        c.__enter__()
        opened.append(c)
        if who in ("manager", "admin"):
            r = c.post("/auth/login", json={"employee_no": ADMIN if who == "admin" else MANAGER, "password": PASSWORD})
            assert r.status_code == 200
        return c

    yield type("World", (), {"client": staticmethod(client), "db": staticmethod(SessionLocal)})
    for c in opened:
        c.__exit__(None, None, None)
    app.dependency_overrides.clear()


def _vendor(c: TestClient, name: str) -> dict:
    return next(v for v in c.get("/internal/vendors").json() if v["name"] == name)


def _changes(world) -> list[InternalChange]:
    with world.db() as s:
        return list(s.scalars(select(InternalChange).order_by(InternalChange.id)).all())


def _request(vendor: str, issues: list[Issue], **slots) -> JudgeRequest:
    base = dict(our_role=OurRole.CONTROLLER, data_source=DataSource.OWN_CUSTOMER, counterparty=CounterpartyType.VENDOR,
                counterparty_name=vendor, purpose=UsagePurpose.ON_BEHALF, purpose_detail="업무 처리", data_items=["이름"])
    base.update(slots)
    return JudgeRequest(session_id=f"m-{vendor}", question="q", slots=Slots(**base), classification=Classification(issues=issues), evidences=EVIDENCES)


def _issue(res, issue: Issue):
    return next(p for p in res.per_issue if p.issue == issue)


# ---------- 권한 ----------
WRITES = [
    ("post", "/internal/vendors", {"name": "새업체", "service": "설문", "storage_location": "국내", "contract": CONTRACT}),
    ("patch", "/internal/vendors/B고객센터", {"service": "고객 상담"}),
    ("post", "/internal/vendors/B고객센터/subcontractors", {"name": "새AI", "service": "요약", "storage_location": "국내"}),
    ("patch", "/internal/vendors/A고객센터/subcontractors/알파AI", {"storage_location": "해외"}),
    ("delete", "/internal/vendors/A고객센터/subcontractors/알파AI", None),
]


@pytest.mark.parametrize("method,path,body", WRITES)
@pytest.mark.parametrize("who,allowed", [("anon", 401), ("service", 403), ("manager", None), ("admin", None)])
def test_only_signed_in_people_can_edit(world, method, path, body, who, allowed):
    c = world.client(who)
    r = getattr(c, method)(path, json=body) if body is not None else getattr(c, method)(path)
    if allowed is None:
        assert r.status_code in (200, 201, 204), r.text
    else:
        assert r.status_code == allowed
        assert _changes(world) == []  # 막힌 요청은 아무것도 바꾸지 않는다


@pytest.mark.parametrize("who,status", [("anon", 401), ("service", 403), ("manager", 403), ("admin", 200)])
def test_only_admin_reads_change_history(world, who, status):
    assert world.client(who).get("/internal/changes").status_code == status


# ---------- 조회 응답 ----------
def test_vendor_list_keeps_old_fields_and_adds_details(world):
    c = world.client("manager")
    rows = {v["name"]: v for v in c.get("/internal/vendors").json()}
    assert set(rows) == set(NAMES)
    disclosed = {d["entity_name"] for d in POLICY_DISCLOSURES if d["role"] == "수탁자"}
    for seeded in VENDORS:
        row = rows[seeded["name"]]
        contract = seeded["contract"] or {}
        assert row["service"] == seeded["service"] and row["storage_location"] == seeded["storage_location"]
        assert row["status"] == seeded.get("status", "등록") and row["data_items"] == seeded["data_items"]
        assert row["re_entrustment"] == contract.get("re_entrustment")
        assert row["overseas_transfer_allowed"] == contract.get("overseas_transfer_allowed")
        assert row["ai_training_allowed"] == contract.get("ai_training_allowed")
        assert row["disclosed"] == (seeded["name"] in disclosed)
        assert row["subcontractors"] == [s["name"] for s in seeded["subcontractors"]]
        assert [s["name"] for s in row["subcontractor_details"]] == row["subcontractors"]


# ---------- 계약 조건을 고치면 판정이 따라온다 ----------
@pytest.mark.parametrize("name", NAMES)
def test_judgment_follows_every_contract_combination(world, name):
    """모든 수탁사 × 재위탁 3종 × 국외 이전 2종 × AI 학습 2종. 계약이 없던 업체는 계약이 새로 생긴다."""
    c = world.client("manager")
    for re_entrustment, overseas, ai in product(RE_ENTRUSTMENT_VALUES, (True, False), (True, False)):
        contract = {"re_entrustment": re_entrustment, "overseas_transfer_allowed": overseas, "ai_training_allowed": ai, "clause_ref": "제3조"}
        r = c.patch(f"/internal/vendors/{name}", json={"contract": contract, "storage_location": "해외"})
        assert r.status_code == 200, r.text
        row = r.json()
        assert (row["re_entrustment"], row["overseas_transfer_allowed"], row["ai_training_allowed"], row["clause_ref"]) == (re_entrustment, overseas, ai, "제3조")
        with world.db() as db:
            assert _issue(judge(db, scenario1(name, "새로운AI")), Issue.RE_ENTRUSTMENT).verdict == RE_ENTRUSTMENT_VERDICT[re_entrustment]
            used = judge(db, _request(name, [Issue.ENTRUSTMENT, Issue.OVERSEAS_TRANSFER, Issue.AI_TRAINING], ai_training=AiTraining.YES))
            assert _issue(used, Issue.AI_TRAINING).verdict == (Verdict.CONDITIONAL if ai else Verdict.IMPOSSIBLE)
            assert _issue(used, Issue.OVERSEAS_TRANSFER).verdict == (Verdict.CONDITIONAL if overseas else Verdict.IMPOSSIBLE)


@pytest.mark.parametrize("name", NAMES)
def test_judgment_follows_storage_status_and_disclosure(world, name):
    """모든 수탁사 × 보관 위치 × 상태 × 처리방침 공개."""
    c = world.client("admin")
    for storage, status, disclosed in product(STORAGE_VALUES, VENDOR_STATUS_VALUES, (True, False)):
        r = c.patch(f"/internal/vendors/{name}", json={"storage_location": storage, "status": status, "disclosed": disclosed, "contract": CONTRACT})
        assert r.status_code == 200, r.text
        assert (r.json()["storage_location"], r.json()["status"], r.json()["disclosed"]) == (storage, status, disclosed)
        with world.db() as db:
            res = judge(db, _request(name, [Issue.ENTRUSTMENT, Issue.OVERSEAS_TRANSFER]))
        entrust = Verdict.POSSIBLE if status == "등록" and disclosed else Verdict.CONDITIONAL
        assert _issue(res, Issue.ENTRUSTMENT).verdict == entrust
        # CONTRACT는 국외 이전을 허용하지 않는다
        assert _issue(res, Issue.OVERSEAS_TRANSFER).verdict == (Verdict.IMPOSSIBLE if storage == "해외" else Verdict.POSSIBLE)


def test_disclosure_toggle_does_not_duplicate_rows(world):
    c = world.client("manager")
    for _ in range(3):
        assert c.patch("/internal/vendors/K배송연동", json={"disclosed": True}).json()["disclosed"] is True
    with world.db() as db:
        rows = db.scalars(select(PolicyDisclosure).where(PolicyDisclosure.entity_name == "K배송연동")).all()
    assert len(rows) == 1 and rows[0].role == "수탁자"
    assert c.patch("/internal/vendors/K배송연동", json={"disclosed": False}).json()["disclosed"] is False


# ---------- 지키는 규칙 ----------
def test_registered_vendor_needs_contract(world):
    c = world.client("manager")
    # 계약이 없는 업체는 등록으로 바꿀 수 없다. 계약 조건을 함께 보내면 된다
    assert c.patch("/internal/vendors/G신규문자", json={"status": "등록"}).status_code == 400
    assert _vendor(c, "G신규문자")["status"] == "미등록" and _changes(world) == []
    assert c.patch("/internal/vendors/G신규문자", json={"status": "등록", "contract": CONTRACT}).status_code == 200
    # 새 업체도 같다
    new = {"name": "L설문", "service": "설문", "storage_location": "국내"}
    assert c.post("/internal/vendors", json=new).status_code == 400
    assert c.post("/internal/vendors", json={**new, "status": "미등록"}).status_code == 201
    assert c.post("/internal/vendors", json={**new, "name": "M설문", "contract": CONTRACT}).status_code == 201


@pytest.mark.parametrize("name", ["B고객센터", "b고객센터", " B 고객센터 ", "B고객 센터"])
def test_vendor_name_is_unique_ignoring_space_and_case(world, name):
    c = world.client("manager")
    r = c.post("/internal/vendors", json={"name": name, "service": "고객센터", "storage_location": "국내", "contract": CONTRACT})
    assert r.status_code == 409
    assert len(c.get("/internal/vendors").json()) == len(NAMES)


def test_vendor_name_cannot_be_changed(world):
    c = world.client("manager")
    assert c.patch("/internal/vendors/B고객센터", json={"name": "Z고객센터", "service": "고객 상담"}).status_code == 200
    names = {v["name"] for v in c.get("/internal/vendors").json()}
    assert "B고객센터" in names and "Z고객센터" not in names


@pytest.mark.parametrize(
    "body",
    [
        {"storage_location": "화성"},
        {"status": "폐업"},
        {"service": "   "},
        {"service": "가" * 51},
        {"data_items": ["가" * 51]},
        {"contract": {"re_entrustment": "아마도", "overseas_transfer_allowed": False, "ai_training_allowed": False}},
        {"contract": {"re_entrustment": "허용"}},
        {"disclosed": "모름"},
    ],
)
def test_bad_values_are_rejected_and_change_nothing(world, body):
    c = world.client("manager")
    before = _vendor(c, "B고객센터")
    assert c.patch("/internal/vendors/B고객센터", json=body).status_code == 422
    assert _vendor(c, "B고객센터") == before and _changes(world) == []


def test_unknown_targets_are_404(world):
    c = world.client("manager")
    assert c.patch("/internal/vendors/없는업체", json={"service": "x"}).status_code == 404
    assert c.post("/internal/vendors/없는업체/subcontractors", json={"name": "a", "service": "b", "storage_location": "국내"}).status_code == 404
    assert c.patch("/internal/vendors/B고객센터/subcontractors/없는AI", json={"service": "x"}).status_code == 404
    assert c.delete("/internal/vendors/B고객센터/subcontractors/없는AI").status_code == 404
    assert _changes(world) == []


def test_data_items_are_trimmed_and_deduplicated(world):
    c = world.client("manager")
    r = c.patch("/internal/vendors/D문자", json={"data_items": [" 연락처 ", "이름", "", "연락처"]})
    assert r.json()["data_items"] == ["연락처", "이름"]


# ---------- 재수탁사 ----------
def test_subcontractor_lifecycle_changes_judgment(world):
    """B고객센터에 재수탁사를 등록하고 보관 위치를 바꾸면 재위탁·국외 이전 판정이 따라온다."""
    c = world.client("manager")
    base = "/internal/vendors/B고객센터/subcontractors"
    r = c.post(base, json={"name": "베타AI", "service": "상담 내용 AI 요약", "storage_location": "국내", "consented_at": "2026-11-20", "disclosed": True})
    assert r.status_code == 201
    assert r.json()["subcontractor_details"] == [{"name": "베타AI", "service": "상담 내용 AI 요약", "storage_location": "국내", "consented_at": "2026-11-20", "disclosed": True}]
    assert c.post(base, json={"name": "베타 ai", "service": "x", "storage_location": "국내"}).status_code == 409

    def verdicts():
        with world.db() as db:
            req = scenario1("B고객센터", "베타AI")
            req.classification.issues = [Issue.RE_ENTRUSTMENT, Issue.OVERSEAS_TRANSFER]
            res = judge(db, req)
        return res.verdict, _issue(res, Issue.RE_ENTRUSTMENT).internal

    verdict, internal = verdicts()
    assert verdict == Verdict.CONDITIONAL and internal["재수탁 현황"] == "등록(동의 완료)" and internal["처리방침 재수탁자 공개"] == "공개"

    # 해외 보관으로 바뀌면 계약상 국외 이전 불가에 걸린다
    assert c.patch(f"{base}/베타AI", json={"storage_location": "해외"}).status_code == 200
    assert verdicts()[0] == Verdict.IMPOSSIBLE
    # 동의일을 비우면 동의 전으로 돌아간다. 다른 값은 그대로다
    cleared = c.patch(f"{base}/베타AI", json={"consented_at": None}).json()["subcontractor_details"][0]
    assert cleared["consented_at"] is None and cleared["storage_location"] == "해외" and cleared["disclosed"] is True
    assert verdicts()[1]["재수탁 현황"] == "등록(동의 전)"

    assert c.delete(f"{base}/베타AI").status_code == 204
    assert _vendor(c, "B고객센터")["subcontractors"] == []
    with world.db() as db:
        assert db.scalars(select(PolicyDisclosure).where(PolicyDisclosure.entity_name == "베타AI")).all() == []


def test_removing_shared_subcontractor_keeps_its_disclosure(world):
    """같은 재수탁사를 쓰는 수탁사가 남아 있으면 처리방침 공개는 지우지 않는다."""
    c = world.client("manager")
    body = {"name": "알파AI", "service": "요약", "storage_location": "국내"}
    assert c.post("/internal/vendors/B고객센터/subcontractors", json=body).status_code == 201
    assert c.delete("/internal/vendors/B고객센터/subcontractors/알파AI").status_code == 204
    assert _vendor(c, "A고객센터")["subcontractor_details"][0]["disclosed"] is True
    assert c.delete("/internal/vendors/A고객센터/subcontractors/알파AI").status_code == 204
    with world.db() as db:
        assert db.scalars(select(PolicyDisclosure).where(PolicyDisclosure.entity_name == "알파AI")).all() == []


# ---------- 변경 이력 ----------
FIELD_CHANGES = [
    ({"service": "고객 상담 대행"}, {"위탁 업무": ("고객센터", "고객 상담 대행")}),
    ({"data_items": ["이름"]}, {"처리 항목": ("이름, 연락처, 주문 정보, 상담 녹취", "이름")}),
    ({"storage_location": "해외"}, {"보관 위치": ("국내", "해외")}),
    ({"status": "종료"}, {"상태": ("등록", "종료")}),
    ({"disclosed": False}, {"처리방침 공개": ("공개", "미공개")}),
    ({"contract": {**CONTRACT, "re_entrustment": "금지", "clause_ref": "제12조"}}, {"계약상 재위탁": ("사전 서면 동의", "금지")}),
    ({"contract": {**CONTRACT, "overseas_transfer_allowed": True, "clause_ref": "제12조"}}, {"계약상 국외 이전": ("불가", "허용")}),
    ({"contract": {**CONTRACT, "ai_training_allowed": True, "clause_ref": "제12조"}}, {"계약상 AI 학습": ("불가", "허용")}),
    ({"contract": {**CONTRACT, "clause_ref": "제20조"}}, {"계약 조항": ("제12조", "제20조")}),
    ({"contract": {**CONTRACT, "clause_ref": ""}}, {"계약 조항": ("제12조", None)}),
    (
        {"storage_location": "해외", "status": "종료", "contract": {**CONTRACT, "re_entrustment": "허용", "clause_ref": "제12조"}},
        {"보관 위치": ("국내", "해외"), "상태": ("등록", "종료"), "계약상 재위탁": ("사전 서면 동의", "허용")},
    ),
]


@pytest.mark.parametrize("body,expected", FIELD_CHANGES)
def test_history_records_exactly_what_changed(world, body, expected):
    c = world.client("manager")
    assert c.patch("/internal/vendors/B고객센터", json=body).status_code == 200
    rows = _changes(world)
    assert len(rows) == 1
    row = rows[0]
    assert (row.target_type, row.target_name, row.vendor_name, row.action) == ("수탁사", "B고객센터", "B고객센터", "수정")
    assert (row.actor_id, row.actor_name) == (MANAGER, "김보안")
    assert {item["field"]: (item["before"], item["after"]) for item in row.changes} == expected


@pytest.mark.parametrize("name", WITH_CONTRACT)
def test_saving_same_values_leaves_no_history(world, name):
    c = world.client("manager")
    row = _vendor(c, name)
    body = {
        "service": row["service"], "data_items": row["data_items"], "storage_location": row["storage_location"], "status": row["status"],
        "disclosed": row["disclosed"],
        "contract": {"re_entrustment": row["re_entrustment"], "overseas_transfer_allowed": row["overseas_transfer_allowed"],
                     "ai_training_allowed": row["ai_training_allowed"], "clause_ref": row["clause_ref"]},
    }
    assert c.patch(f"/internal/vendors/{name}", json=body).status_code == 200
    assert _vendor(c, name) == row and _changes(world) == []


def test_history_for_create_and_subcontractors(world):
    c = world.client("admin")
    c.post("/internal/vendors", json={"name": "L설문", "service": "설문", "data_items": ["이메일"], "storage_location": "국내", "status": "미등록"})
    c.post("/internal/vendors/L설문/subcontractors", json={"name": "설문AI", "service": "응답 분석", "storage_location": "해외"})
    c.patch("/internal/vendors/L설문/subcontractors/설문AI", json={"consented_at": "2026-11-29", "disclosed": True})
    c.delete("/internal/vendors/L설문/subcontractors/설문AI")
    listed = c.get("/internal/changes").json()
    assert [(r["target_type"], r["target_name"], r["vendor_name"], r["action"]) for r in listed] == [
        ("재수탁사", "설문AI", "L설문", "삭제"),
        ("재수탁사", "설문AI", "L설문", "수정"),
        ("재수탁사", "설문AI", "L설문", "추가"),
        ("수탁사", "L설문", "L설문", "추가"),
    ]
    assert all(r["actor_id"] == ADMIN and r["actor_name"] == "최관리" for r in listed)
    by_action = {(r["target_type"], r["action"]): {i["field"]: (i["before"], i["after"]) for i in r["changes"]} for r in listed}
    # 추가는 값이 있는 항목을 모두 적는다 (없던 것 → 생긴 값)
    assert by_action[("수탁사", "추가")] == {"위탁 업무": (None, "설문"), "처리 항목": (None, "이메일"), "보관 위치": (None, "국내"), "상태": (None, "미등록"), "처리방침 공개": (None, "미공개")}
    assert by_action[("재수탁사", "수정")] == {"위탁자 동의일": (None, "2026-11-29"), "처리방침 공개": ("미공개", "공개")}
    # 삭제는 지워지기 직전 값을 남긴다
    assert by_action[("재수탁사", "삭제")] == {"재위탁 업무": ("응답 분석", None), "보관 위치": ("해외", None), "위탁자 동의일": ("2026-11-29", None), "처리방침 공개": ("공개", None)}


def test_history_filter_and_paging(world):
    c = world.client("admin")
    for index, name in enumerate(["B고객센터", "C고객센터", "B고객센터", "D문자", "B고객센터"]):
        assert c.patch(f"/internal/vendors/{name}", json={"service": f"업무 {index}"}).status_code == 200
    everything = c.get("/internal/changes").json()
    assert [r["vendor_name"] for r in everything] == ["B고객센터", "D문자", "B고객센터", "C고객센터", "B고객센터"]
    assert [r["id"] for r in everything] == sorted((r["id"] for r in everything), reverse=True)
    only_b = c.get("/internal/changes", params={"vendor": "b 고객센터"}).json()
    assert len(only_b) == 3 and {r["vendor_name"] for r in only_b} == {"B고객센터"}
    assert c.get("/internal/changes", params={"limit": 2, "offset": 1}).json() == everything[1:3]
    assert c.get("/internal/changes", params={"limit": 0}).status_code == 422


def test_diff_states_reports_only_differences():
    assert diff_states({"a": 1, "b": 2}, {"a": 1, "b": 2}) == []
    assert diff_states({"a": 1, "b": 2}, {"a": 1, "b": 3}) == [{"field": "b", "before": 2, "after": 3}]
    assert diff_states({}, {"a": None, "b": "x"}) == [{"field": "b", "before": None, "after": "x"}]
    assert diff_states({"a": "x"}, {}) == [{"field": "a", "before": "x", "after": None}]
