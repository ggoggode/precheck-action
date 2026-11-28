"""관리자: 계정 관리 (목록, 추가, 정보·역할·사용 여부 변경, 비밀번호 초기화).

관리자 자신을 막거나 담당자로 바꿀 수 없고, 사용 중인 관리자가 한 명은 남아야 한다 (아무도 관리하지 못하는 상태를 막는다).
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.auth import ADMIN, Principal, hash_password
from app.db import get_session
from app.db.models import User

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])

Role = Literal["admin", "manager"]
EMPLOYEE_NO = r"^[A-Za-z0-9]{2,20}$"


class UserRow(BaseModel):
    id: str
    name: str
    dept: str
    role: Role
    active: bool
    created_at: datetime


class UserCreate(BaseModel):
    employee_no: str = Field(pattern=EMPLOYEE_NO)
    name: str = Field(min_length=1, max_length=50)
    dept: str = Field(min_length=1, max_length=50)
    role: Role = "manager"
    password: str = Field(min_length=8, max_length=200)


class UserUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=50)
    dept: Optional[str] = Field(default=None, min_length=1, max_length=50)
    role: Optional[Role] = None
    active: Optional[bool] = None


class PasswordReset(BaseModel):
    password: str = Field(min_length=8, max_length=200)


def _row(u: User) -> dict:
    return {"id": u.employee_no, "name": u.name, "dept": u.dept, "role": u.role, "active": u.active, "created_at": u.created_at}


def _get(db: Session, employee_no: str) -> User:
    user = db.scalar(select(User).where(User.employee_no == employee_no))
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="계정을 찾을 수 없습니다.")
    return user


def _active_admins(db: Session) -> int:
    return int(db.scalar(select(func.count()).select_from(User).where(User.role == ADMIN, User.active.is_(True))) or 0)


@router.get("/users", response_model=list[UserRow], summary="계정 목록")
def list_users(db: Session = Depends(get_session)):
    return [_row(u) for u in db.scalars(select(User).order_by(User.employee_no)).all()]


@router.post("/users", response_model=UserRow, status_code=201, summary="계정 추가")
def create_user(body: UserCreate, db: Session = Depends(get_session)):
    employee_no = body.employee_no.upper()
    if db.scalar(select(User).where(User.employee_no == employee_no)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="이미 있는 사번입니다.")
    user = User(employee_no=employee_no, name=body.name.strip(), dept=body.dept.strip(), role=body.role,
                password_hash=hash_password(body.password), active=True)
    db.add(user)
    db.commit()
    db.refresh(user)
    return _row(user)


@router.patch("/users/{employee_no}", response_model=UserRow, summary="이름·부서·역할·사용 여부 변경")
def update_user(employee_no: str, body: UserUpdate, db: Session = Depends(get_session),
                me: Principal = Depends(require_admin)):
    user = _get(db, employee_no)
    if user.employee_no == me.id and (body.active is False or (body.role is not None and body.role != ADMIN)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="자기 계정은 막거나 담당자로 바꿀 수 없습니다.")
    losing_admin = user.role == ADMIN and user.active and (body.active is False or (body.role not in (None, ADMIN)))
    if losing_admin and _active_admins(db) <= 1:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="사용 중인 관리자가 한 명은 있어야 합니다.")
    if body.name is not None:
        user.name = body.name.strip()
    if body.dept is not None:
        user.dept = body.dept.strip()
    if body.role is not None:
        user.role = body.role
    if body.active is not None:
        user.active = body.active
    db.commit()
    db.refresh(user)
    return _row(user)


@router.put("/users/{employee_no}/password", status_code=204, summary="비밀번호 초기화")
def reset_password(employee_no: str, body: PasswordReset, db: Session = Depends(get_session)):
    user = _get(db, employee_no)
    user.password_hash = hash_password(body.password)
    db.commit()
    return Response(status_code=204)
