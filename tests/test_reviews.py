"""검토별 담당자 처리 API: 처리 상태·최종 판정, 요청자, 메모, 이력 목록 연동."""
import pytest

from .scenarios import scenario1

STATUSES = ["답변 대기", "검토 중", "요청자 확인 중", "답변 완료"]
VERDICTS = ["가능", "조건부 가능", "불가", "판단 불가"]
TAGS = ["확인 필요", "승인 근거", "참고"]


def _judge(client, session_id: str, vendor: str = "B고객센터", sub: str = "베타AI"):
    req = scenario1(vendor, sub).model_dump(mode="json")
    req["session_id"] = session_id
    r = client.post("/judge", json=req)
    assert r.status_code == 200, r.text
    return r.json()


def test_untouched_review_is_empty_record(client):
    body = client.get("/reviews/rv-none").json()
    assert body == {"session_id": "rv-none", "requester": None, "process": None, "memos": []}
    assert client.get("/reviews/rv-none/memos").json() == []


@pytest.mark.parametrize("status", STATUSES)
@pytest.mark.parametrize("verdict", [*VERDICTS, None])
def test_save_process_every_status_and_verdict(client, status, verdict):
    sid = f"rv-proc-{status}-{verdict}"
    r = client.put(f"/reviews/{sid}/process", json={"status": status, "final_verdict": verdict, "saved_by": "김담당"})
    assert r.status_code == 200, r.text
    process = r.json()["process"]
    assert process["status"] == status and process["final_verdict"] == verdict
    assert process["saved_by"] == "김담당" and process["saved_at"]
    assert client.get(f"/reviews/{sid}").json()["process"] == process


def test_save_process_overwrites_and_keeps_requester_and_memos(client):
    sid = "rv-overwrite"
    client.put(f"/reviews/{sid}/requester", json={"requester": "마케팅팀 홍길동"})
    client.post(f"/reviews/{sid}/memos", json={"author": "김담당", "text": "계약서 확인", "tag": "확인 필요"})
    client.put(f"/reviews/{sid}/process", json={"status": "검토 중", "final_verdict": None, "saved_by": "김담당"})
    body = client.put(f"/reviews/{sid}/process", json={"status": "답변 완료", "final_verdict": "불가", "saved_by": "이담당"}).json()
    assert body["process"]["status"] == "답변 완료" and body["process"]["final_verdict"] == "불가"
    assert body["process"]["saved_by"] == "이담당"
    assert body["requester"] == "마케팅팀 홍길동"
    assert [m["text"] for m in body["memos"]] == ["계약서 확인"]


@pytest.mark.parametrize(
    "payload",
    [
        {"status": "보류", "final_verdict": None},
        {"status": "답변 완료", "final_verdict": "승인"},
        {"final_verdict": "가능"},
        {"status": "", "final_verdict": None},
    ],
)
def test_save_process_rejects_unknown_values(client, payload):
    assert client.put("/reviews/rv-bad/process", json=payload).status_code == 422
    assert client.get("/reviews/rv-bad").json()["process"] is None


def test_requester_alone_does_not_start_process(client):
    sid = "rv-requester"
    body = client.put(f"/reviews/{sid}/requester", json={"requester": "  CS팀 박직원  "}).json()
    assert body["requester"] == "CS팀 박직원" and body["process"] is None


@pytest.mark.parametrize("blank", [None, "", "   "])
def test_requester_blank_clears(client, blank):
    sid = f"rv-requester-clear-{blank!r}"
    client.put(f"/reviews/{sid}/requester", json={"requester": "CS팀 박직원"})
    assert client.put(f"/reviews/{sid}/requester", json={"requester": blank}).json()["requester"] is None


def test_requester_too_long_rejected(client):
    assert client.put("/reviews/rv-long/requester", json={"requester": "가" * 101}).status_code == 422


@pytest.mark.parametrize("tag", TAGS)
def test_add_memo_every_tag(client, tag):
    sid = f"rv-memo-{tag}"
    r = client.post(f"/reviews/{sid}/memos", json={"author": "김담당", "text": "  메모 내용  ", "tag": tag})
    assert r.status_code == 201, r.text
    memo = r.json()
    assert memo["tag"] == tag and memo["text"] == "메모 내용" and memo["author"] == "김담당" and memo["created_at"]
    assert client.get(f"/reviews/{sid}/memos").json() == [memo]
    # 메모만 있고 처리 상태를 저장하지 않았으면 답변 대기 그대로다
    assert client.get(f"/reviews/{sid}").json()["process"] is None


def test_memos_listed_oldest_first(client):
    sid = "rv-memo-order"
    for text in ["첫째", "둘째", "셋째"]:
        client.post(f"/reviews/{sid}/memos", json={"author": "김담당", "text": text, "tag": "참고"})
    assert [m["text"] for m in client.get(f"/reviews/{sid}/memos").json()] == ["첫째", "둘째", "셋째"]


@pytest.mark.parametrize(
    "payload",
    [
        {"author": "김담당", "text": "메모", "tag": "기타"},
        {"author": "김담당", "text": "   ", "tag": "참고"},
        {"author": " ", "text": "메모", "tag": "참고"},
        {"author": "김담당", "tag": "참고"},
        {"author": "김담당", "text": "가" * 2001, "tag": "참고"},
    ],
)
def test_add_memo_rejects_bad_input(client, payload):
    assert client.post("/reviews/rv-memo-bad/memos", json=payload).status_code == 422
    assert client.get("/reviews/rv-memo-bad/memos").json() == []


def test_list_reviews_includes_process_only_and_memo_only(client):
    client.put("/reviews/rv-list-proc/process", json={"status": "검토 중", "final_verdict": None, "saved_by": None})
    client.post("/reviews/rv-list-memo/memos", json={"author": "김담당", "text": "메모", "tag": "참고"})
    client.put("/reviews/rv-list-req/requester", json={"requester": "CS팀 박직원"})
    by_id = {r["session_id"]: r for r in client.get("/reviews").json()}
    assert by_id["rv-list-proc"]["process"]["status"] == "검토 중" and by_id["rv-list-proc"]["memos"] == []
    assert by_id["rv-list-memo"]["process"] is None and len(by_id["rv-list-memo"]["memos"]) == 1
    assert by_id["rv-list-req"]["requester"] == "CS팀 박직원" and by_id["rv-list-req"]["process"] is None
    assert "rv-none" not in by_id


def test_session_id_with_korean_and_spaces(client):
    sid = "s1-B고객센터 재검토"
    client.put(f"/reviews/{sid}/process", json={"status": "답변 완료", "final_verdict": "가능", "saved_by": "김담당"})
    assert client.get(f"/reviews/{sid}").json()["session_id"] == sid


def test_history_carries_process_fields(client):
    sid = "rv-hist"
    _judge(client, sid)
    row = client.get("/history", params={"session_id": sid}).json()[0]
    assert (row["process_status"], row["final_verdict"], row["requester"]) == ("답변 대기", None, None)

    client.put(f"/reviews/{sid}/requester", json={"requester": "마케팅팀 홍길동"})
    row = client.get("/history", params={"session_id": sid}).json()[0]
    assert (row["process_status"], row["requester"]) == ("답변 대기", "마케팅팀 홍길동")

    client.put(f"/reviews/{sid}/process", json={"status": "답변 완료", "final_verdict": "불가", "saved_by": "김담당"})
    row = client.get("/history", params={"session_id": sid}).json()[0]
    assert (row["process_status"], row["final_verdict"], row["verdict"]) == ("답변 완료", "불가", "조건부 가능")
    detail = client.get(f"/history/{row['id']}").json()
    assert (detail["process_status"], detail["final_verdict"], detail["requester"]) == ("답변 완료", "불가", "마케팅팀 홍길동")


def test_history_every_log_of_a_session_shares_process(client):
    sid = "rv-hist-shared"
    _judge(client, sid, "없는업체")  # need_info
    _judge(client, sid)
    client.put(f"/reviews/{sid}/process", json={"status": "검토 중", "final_verdict": None, "saved_by": None})
    rows = client.get("/history", params={"session_id": sid}).json()
    assert len(rows) == 2 and {r["process_status"] for r in rows} == {"검토 중"}


@pytest.mark.parametrize("status", STATUSES)
def test_history_status_filter(client, status):
    sid = f"rv-filter-{status}"
    _judge(client, sid)
    if status != "답변 대기":  # 답변 대기는 저장하지 않은 상태로도 걸려야 한다
        client.put(f"/reviews/{sid}/process", json={"status": status, "final_verdict": None, "saved_by": None})
    rows = client.get("/history", params={"status": status, "limit": 500}).json()
    assert sid in {r["session_id"] for r in rows}
    assert {r["process_status"] for r in rows} == {status}
    others = [s for s in STATUSES if s != status]
    assert sid not in {r["session_id"] for r in client.get("/history", params={"status": others, "limit": 500}).json()}


def test_history_status_filter_accepts_several(client):
    for status in ["검토 중", "답변 완료"]:
        _judge(client, f"rv-multi-{status}")
        client.put(f"/reviews/rv-multi-{status}/process", json={"status": status, "final_verdict": None, "saved_by": None})
    rows = client.get("/history", params={"status": ["검토 중", "요청자 확인 중"], "limit": 500}).json()
    ids = {r["session_id"] for r in rows}
    assert "rv-multi-검토 중" in ids and "rv-multi-답변 완료" not in ids


def test_history_status_filter_rejects_unknown(client):
    assert client.get("/history", params={"status": "보류"}).status_code == 422


def test_history_search_question_requester_counterparty(client):
    sid = "rv-search"
    _judge(client, sid, "C고객센터", "감마AI")
    client.put(f"/reviews/{sid}/requester", json={"requester": "물류팀 Search담당"})

    def found(q: str) -> bool:
        return sid in {r["session_id"] for r in client.get("/history", params={"q": q, "limit": 500}).json()}

    assert found("search담당")  # 요청자, 대소문자 무시
    assert found("  물류팀 ")  # 앞뒤 공백 무시
    assert found("감마AI")  # 하위 업체
    assert found("C고객센터")  # 상대 업체
    assert found("재위탁 동의")  # 질문
    assert not found("어디에도없는말")


def test_history_filter_with_limit_and_offset(client):
    for n in range(3):
        sid = f"rv-page-{n}"
        _judge(client, sid)
        client.put(f"/reviews/{sid}/requester", json={"requester": "페이지팀"})
    all_rows = client.get("/history", params={"q": "페이지팀", "limit": 500}).json()
    assert [r["session_id"] for r in all_rows] == ["rv-page-2", "rv-page-1", "rv-page-0"]  # 최신순
    page = client.get("/history", params={"q": "페이지팀", "limit": 1, "offset": 1}).json()
    assert [r["session_id"] for r in page] == ["rv-page-1"]
    assert client.get("/history", params={"q": "페이지팀", "limit": 5, "offset": 3}).json() == []


def test_history_offset_without_filter(client):
    first_two = client.get("/history", params={"limit": 2}).json()
    second = client.get("/history", params={"limit": 1, "offset": 1}).json()
    assert len(first_two) == 2 and second == first_two[1:]
