"""FastAPI 앱. Swagger: /docs"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.db import create_all

from .routes import admin, auth, history, internal, internal_manage, judge, laws, review, reviews, tools


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # 로컬 SQLite 편의용. 운영(PostgreSQL)은 alembic upgrade head 로 관리한다.
    if get_settings().database_url.startswith("sqlite"):
        create_all()
    yield


app = FastAPI(
    title="precheck-internal (3번 파트)",
    description="사내 현황 연동 + 판정·조치 안내. 1번 classification·2번 슬롯을 받아 result / need_info 를 돌려준다.",
    version="0.1.0",
    lifespan=lifespan,
)

# 프론트(브라우저)가 이력·사내 현황 API를 직접 부를 수 있게 한다. 허용 주소는 CORS_ALLOWED_ORIGINS.
# 로그인 쿠키를 함께 보내야 하므로 allow_credentials를 켠다 (허용 주소는 와일드카드 없이 적는다).
_cors_origins = get_settings().cors_origins
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(laws.router)
app.include_router(judge.router)
app.include_router(review.router)
app.include_router(history.router)
app.include_router(reviews.router)
app.include_router(internal.router)
app.include_router(internal_manage.router)
app.include_router(tools.router)


@app.get("/health", tags=["ops"])
def health() -> dict:
    s = get_settings()
    return {"status": "ok", "internal_enabled": s.internal_enabled, "llm_polish_enabled": s.llm_polish_enabled}
