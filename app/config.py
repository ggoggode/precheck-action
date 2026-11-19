from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "sqlite:///./precheck.sqlite3"
    db_schema: str = "internal"
    internal_enabled: bool = True
    llm_polish_enabled: bool = False
    llm_model: str = "claude-opus-5-5"
    app_name: str = "precheck-internal"
    # 브라우저(프론트)에서 직접 호출을 허용할 주소. 쉼표로 구분. 비우면 CORS 헤더를 붙이지 않는다.
    cors_allowed_origins: str = ""

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
