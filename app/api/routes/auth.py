"""로그인·로그아웃·현재 사용자."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_principal
from app.auth import Principal, issue_token, verify_password
from app.config import get_settings
from app.db import get_session
from app.db.models import User

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginIn(BaseModel):
    employee_no: str = Field(min_length=1, max_length=20)
    password: str = Field(min_length=1, max_length=200)


class UserOut(BaseModel):
    id: str
    name: str
    dept: str
    role: str


def _out(p: Principal) -> dict:
    return {"id": p.id, "name": p.name, "dept": p.dept, "role": p.role}


@router.post("/login", response_model=UserOut, summary="사번·비밀번호로 로그인 (쿠키 발급)")
def login(body: LoginIn, response: Response, db: Session = Depends(get_session)):
    user = db.scalar(select(User).where(User.employee_no == body.employee_no.strip()))
    # 사번이 없을 때와 비밀번호가 틀릴 때 같은 응답을 준다 (계정 존재 여부를 알려주지 않는다)
    if user is None or not user.active or not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="사번 또는 비밀번호가 맞지 않습니다.")
    s = get_settings()
    token = issue_token(user.employee_no, user.role, s.auth_secret, s.auth_token_hours)
    response.set_cookie(
        s.auth_cookie_name, token, max_age=s.auth_token_hours * 3600,
        httponly=True, secure=s.auth_cookie_secure, samesite="lax", path="/",
    )
    return {"id": user.employee_no, "name": user.name, "dept": user.dept, "role": user.role}


@router.post("/logout", status_code=204, summary="로그아웃 (쿠키 삭제)")
def logout(response: Response):
    response.delete_cookie(get_settings().auth_cookie_name, path="/")


@router.get("/me", response_model=UserOut, summary="로그인한 사용자")
def me(principal: Principal = Depends(current_principal)):
    if principal.kind != "user":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="로그인이 필요합니다.")
    return _out(principal)
