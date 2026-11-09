"""Alembic 환경. DATABASE_URL(.env)과 app.db 메타데이터를 그대로 사용한다."""
from logging.config import fileConfig

from alembic import context

from app.config import get_settings
from app.db import models  # noqa: F401 - 테이블 등록
from app.db.base import Base, get_engine

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata
settings = get_settings()


def _include_schema() -> bool:
    return not settings.database_url.startswith("sqlite")


def run_migrations_offline() -> None:
    context.configure(
        url=settings.database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        version_table_schema=settings.db_schema if _include_schema() else None,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = get_engine()
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            version_table_schema=settings.db_schema if _include_schema() else None,
            render_as_batch=not _include_schema(),  # SQLite ALTER 제약 우회
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
