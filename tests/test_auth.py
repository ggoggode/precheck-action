"""로그인·권한: 401(로그인 안 함) / 403(담당자가 관리자 전용 API) / 계정 관리."""
import time

from app.auth import hash_password, issue_token, read_token, verify_password
from app.config import get_settings
from app.db.seed import USERS

PASSWORD = get_settings().seed_password
ADMIN, MGR1, MGR2 = (u["employee_no"] for u in USERS)


def login(c, employee_no, password=PASSWORD):
    return c.post("/auth/login", json={"employee_no": employee_no, "password": password})


def test_password_hash_roundtrip():
    stored = hash_password("abc12345!")
    assert stored != "abc12345!" and verify_password("abc12345!", stored)
    assert not verify_password("abc12345?", stored)
    assert hash_password("same") != hash_password("same")  # salt가 달라 같은 비밀번호도 해시가 다르다


def test_token_rejects_tampering_and_expiry():
    secret = "test-secret-for-jwt-signing-0123456789"
    token = issue_token(MGR1, "manager", secret, 1)
    assert read_token(token, secret)["sub"] == MGR1
    head, body, sig = token.split(".")
    assert read_token(f"{head}.{body}.{sig[::-1]}", secret) is None
    assert read_token(token, "another-test-secret-for-jwt-0123456789") is None
    expired = issue_token(MGR1, "manager", secret, 1, now=time.time() - 2 * 3600)
    assert read_token(expired, secret) is None


def test_login_success_sets_httponly_cookie_and_me(anon):
    r = login(anon, MGR1)
    assert r.status_code == 200 and r.json()["role"] == "manager"
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "kk_session=" in cookie
    assert anon.get("/auth/me").json()["id"] == MGR1


def test_login_failure_does_not_reveal_which_part_is_wrong(anon):
    wrong_pw = login(anon, MGR1, "wrong")
    no_user = login(anon, "KK9999")
    assert wrong_pw.status_code == no_user.status_code == 401
    assert wrong_pw.json() == no_user.json()


def test_logout_clears_session(anon):
    login(anon, MGR1)
    assert anon.post("/auth/logout").status_code == 204
    assert anon.get("/auth/me").status_code == 401


def test_requires_login(anon):
    for path in ["/history", "/reviews", "/internal/vendors", "/stats/issues", "/admin/users", "/auth/me"]:
        assert anon.get(path).status_code == 401, path
    assert anon.post("/review?save=false", json={}).status_code == 401


def test_wrong_service_token_rejected(anon):
    assert anon.get("/internal/vendors", headers={"X-Service-Token": "nope"}).status_code == 401


def test_manager_uses_review_apis_but_not_admin(anon):
    login(anon, MGR1)
    for path in ["/history", "/reviews", "/internal/vendors", "/stats/issues"]:
        assert anon.get(path).status_code == 200, path
    assert anon.get("/admin/users").status_code == 403
    assert anon.post("/admin/users", json={}).status_code == 403


def test_service_cannot_manage_accounts(client):
    assert client.get("/admin/users").status_code == 403


def test_admin_manages_accounts(anon):
    login(anon, ADMIN)
    ids = {u["id"] for u in anon.get("/admin/users").json()}
    assert {ADMIN, MGR1, MGR2} <= ids

    new = {"employee_no": "kk2001", "name": "박신입", "dept": "개인정보보호팀", "role": "manager", "password": "newpass123"}
    r = anon.post("/admin/users", json=new)
    assert r.status_code == 201 and r.json()["id"] == "KK2001"
    assert anon.post("/admin/users", json=new).status_code == 409
    assert anon.post("/admin/users", json={**new, "employee_no": "KK2002", "password": "short"}).status_code == 422

    assert anon.patch("/admin/users/KK2001", json={"dept": "법무팀"}).json()["dept"] == "법무팀"
    assert anon.put("/admin/users/KK2001/password", json={"password": "changed123"}).status_code == 204

    other = anon.__class__(anon.app)  # 새 브라우저
    assert login(other, "KK2001", "newpass123").status_code == 401
    assert login(other, "KK2001", "changed123").status_code == 200
    assert other.get("/history").status_code == 200

    # 비활성화하면 이미 받은 쿠키로도 막힌다
    assert anon.patch("/admin/users/KK2001", json={"active": False}).json()["active"] is False
    assert other.get("/history").status_code == 401
    assert login(other, "KK2001", "changed123").status_code == 401


def test_admin_cannot_lock_out_admins(anon):
    login(anon, ADMIN)
    assert anon.patch(f"/admin/users/{ADMIN}", json={"active": False}).status_code == 400
    assert anon.patch(f"/admin/users/{ADMIN}", json={"role": "manager"}).status_code == 400
    assert anon.patch("/admin/users/NOPE", json={"dept": "x"}).status_code == 404
