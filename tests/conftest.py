"""테스트용 인메모리 SQLite + 시드 데이터."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db import models  # noqa: F401
from app.config import get_settings
from app.db.seed import seed


@pytest.fixture(scope="session")
def engine():
    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    with Session(eng) as s:
        seed(s)
        s.commit()
    return eng


@pytest.fixture
def db(engine) -> Session:
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    s = SessionLocal()
    try:
        yield s
        s.rollback()
    finally:
        s.close()


@pytest.fixture
def client(engine):
    from fastapi.testclient import TestClient

    from app.api.main import app
    from app.db import get_session

    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    def _override():
        s = SessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_session] = _override
    # 이 client는 서버 간 호출(session → action)처럼 서버 토큰으로 부른다. 로그인·권한 테스트는 tests/test_auth.py
    with TestClient(app, headers={"X-Service-Token": get_settings().service_token}) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def anon(engine):
    """토큰 없이 부르는 브라우저. 로그인하면 쿠키가 붙는다."""
    from fastapi.testclient import TestClient

    from app.api.main import app
    from app.db import get_session

    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    def _override():
        s = SessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_session] = _override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
