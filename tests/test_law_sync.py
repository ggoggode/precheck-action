"""법령 최신화: 관리자만 시작·조회하고, kb의 동기화 작업을 그대로 전달한다."""
import pytest

from app import kb_client
from app.config import get_settings
from app.db.seed import USERS

ADMIN, MGR1, _ = (u["employee_no"] for u in USERS)
JOB = "job_019deb0159974d0cba0818863da719ef"


def login(c, employee_no):
    assert c.post("/auth/login", json={"employee_no": employee_no, "password": get_settings().seed_password}).status_code == 200


@pytest.fixture
def fake_kb(monkeypatch):
    calls = []
    jobs = {JOB: {"job_id": JOB, "kind": "law_sync", "status": "done", "stage": None,
                  "chunk_count": 396, "changed_articles": ["PIPA:26"], "error": None}}
    monkeypatch.setattr(kb_client, "start_law_sync", lambda: calls.append("start") or {"job_id": JOB, "request_id": "r"})
    monkeypatch.setattr(kb_client, "law_sync_job", lambda job_id: calls.append(job_id) or jobs[job_id])
    return calls


def test_admin_starts_sync_and_reads_result(anon, fake_kb):
    login(anon, ADMIN)
    r = anon.post("/admin/laws/sync")
    assert r.status_code == 202
    assert r.json() == {"job_id": JOB, "status": "done", "stage": None, "chunk_count": 396,
                        "changed_articles": ["PIPA:26"], "error": None}
    assert anon.get(f"/admin/laws/sync/{JOB}").json()["status"] == "done"
    assert fake_kb == ["start", JOB, JOB]


def test_only_admin_can_sync(anon, client, fake_kb):
    assert anon.post("/admin/laws/sync").status_code == 401
    login(anon, MGR1)
    assert anon.post("/admin/laws/sync").status_code == 403
    assert anon.get(f"/admin/laws/sync/{JOB}").status_code == 403
    assert client.post("/admin/laws/sync").status_code == 403  # 서버 토큰으로도 못 부른다
    assert fake_kb == []


def test_rejects_malformed_job_id(anon, fake_kb):
    login(anon, ADMIN)
    for bad in ("..%2Fchunks", "job_XYZ", "abc"):
        assert anon.get(f"/admin/laws/sync/{bad}").status_code in (404, 422)
    assert fake_kb == []


def test_kb_unreachable_is_502(anon, monkeypatch):
    def down():
        raise kb_client.KbError("지식베이스 서버에 연결하지 못했습니다.")
    monkeypatch.setattr(kb_client, "start_law_sync", down)
    login(anon, ADMIN)
    r = anon.post("/admin/laws/sync")
    assert r.status_code == 502 and "연결" in r.json()["detail"]


def test_kb_client_reports_connection_failure(monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_url", "http://127.0.0.1:9")
    monkeypatch.setattr(get_settings(), "kb_timeout_seconds", 1.0)
    with pytest.raises(kb_client.KbError):
        kb_client.start_law_sync()
