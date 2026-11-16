"""FastAPI 앱. Swagger: /docs"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings
from app.db import create_all

from .routes import history, internal, judge, review, tools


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

app.include_router(judge.router)
app.include_router(review.router)
app.include_router(history.router)
app.include_router(internal.router)
app.include_router(tools.router)


@app.get("/health", tags=["ops"])
def health() -> dict:
    s = get_settings()
    return {"status": "ok", "internal_enabled": s.internal_enabled, "llm_polish_enabled": s.llm_polish_enabled}
