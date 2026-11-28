"""로그인 보안 도구: 비밀번호 해시, 로그인 토큰(JWT).

- 비밀번호는 PBKDF2-SHA256(무작위 salt)으로 해시해 저장하고 원문은 남기지 않는다.
- 로그인 토큰은 HS256으로 서명한 JWT다 (sub=사번, role=역할, exp=만료 시각).
  session 서버도 같은 AUTH_SECRET으로 토큰을 확인한다.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time
from dataclasses import dataclass
from typing import Optional

import jwt

_ALGO = "pbkdf2_sha256"
_ITERATIONS = 200_000
_JWT_ALGO = "HS256"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def hash_password(password: str, *, iterations: int = _ITERATIONS) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"{_ALGO}${iterations}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iterations, salt, digest = stored.split("$")
    except ValueError:
        return False
    if algo != _ALGO:
        return False
    got = hashlib.pbkdf2_hmac("sha256", password.encode(), _unb64(salt), int(iterations))
    return hmac.compare_digest(got, _unb64(digest))


def issue_token(user_id: str, role: str, secret: str, hours: int, *, now: Optional[float] = None) -> str:
    issued = int(now or time.time())
    payload = {"sub": user_id, "role": role, "iat": issued, "exp": issued + hours * 3600}
    return jwt.encode(payload, secret, algorithm=_JWT_ALGO)


def read_token(token: Optional[str], secret: str) -> Optional[dict]:
    """서명이 맞고 만료되지 않았으면 본문(sub, role, exp), 아니면 None."""
    if not token:
        return None
    try:
        return jwt.decode(token, secret, algorithms=[_JWT_ALGO], options={"require": ["sub", "exp"]})
    except jwt.InvalidTokenError:
        return None


# 역할: 관리자(시스템 관리 — 계정·사내 데이터 관리, 검토 화면도 모두 쓴다) / 담당자(개인정보보호팀 — 검토)
ADMIN = "admin"
MANAGER = "manager"
ROLES = (ADMIN, MANAGER)


@dataclass(frozen=True)
class Principal:
    """요청을 보낸 주체. 사람(user) 또는 다른 서버(service)."""

    kind: str                 # "user" / "service"
    id: Optional[str] = None  # 사번. service면 대신 요청한 사람의 사번(X-Actor-Id), 없으면 None
    name: str = ""
    dept: str = ""
    role: str = MANAGER

    @property
    def is_admin(self) -> bool:
        return self.kind == "user" and self.role == ADMIN
