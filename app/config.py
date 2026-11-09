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


@lru_cache
def get_settings() -> Settings:
    return Settings()
