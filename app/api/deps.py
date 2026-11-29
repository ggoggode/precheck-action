"""요청한 사람 확인과 권한 검사 (FastAPI 의존성).

- 브라우저: 로그인 때 받은 쿠키(AUTH_COOKIE_NAME)의 서명 토큰으로 사용자를 찾는다.
- 다른 서버(session): X-Service-Token 헤더로 들어오고, 대신 요청한 사람의 사번은 X-Actor-Id로 받는다.
- 로그인하지 않았으면 401, 관리자 전용 API(계정 관리)를 담당자가 부르면 403.
- 사내 현황을 고치는 API는 로그인한 사람만 부른다 (다른 서버의 토큰으로는 403). 누가 바꿨는지 남겨야 하기 때문이다.
"""
from __future__ import annotations

import hmac

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Principal, read_token
from app.config import get_settings
from app.db import get_session
from app.db.models import User

SERVICE_HEADER = "X-Service-Token"
ACTOR_HEADER = "X-Actor-Id"


def user_principal(user: User) -> Principal:
    return Principal(kind="user", id=user.employee_no, name=user.name, dept=user.dept, role=user.role)


def current_principal(request: Request, db: Session = Depends(get_session)) -> Principal:
    settings = get_settings()
    service = request.headers.get(SERVICE_HEADER)
    if service:
        if not hmac.compare_digest(service, settings.service_token):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="잘못된 서버 토큰입니다.")
        return Principal(kind="service", id=(request.headers.get(ACTOR_HEADER) or "").strip() or None)
    payload = read_token(request.cookies.get(settings.auth_cookie_name), settings.auth_secret)
    if payload is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="로그인이 필요합니다.")
    # 비활성화된 계정은 발급받은 쿠키가 남아 있어도 바로 막는다
    user = db.scalar(select(User).where(User.employee_no == payload.get("sub")))
    if user is None or not user.active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="로그인이 필요합니다.")
    return user_principal(user)


def require_user(principal: Principal = Depends(current_principal)) -> Principal:
    if principal.kind != "user":
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="로그인한 사용자만 쓸 수 있습니다.")
    return principal


def require_admin(principal: Principal = Depends(current_principal)) -> Principal:
    if not principal.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="관리자만 쓸 수 있습니다.")
    return principal
