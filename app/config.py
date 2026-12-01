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

    # 로그인. 토큰 서명 키와 서버 간 호출 토큰은 배포 때 반드시 바꾼다 (session과 같은 값을 쓴다)
    auth_secret: str = "dev-only-auth-secret-change-me-in-production"
    auth_cookie_name: str = "kk_session"
    auth_cookie_secure: bool = False  # HTTPS로 배포하면 true
    auth_token_hours: int = 12
    service_token: str = "dev-only-service-token-change-me"
    # seed가 만드는 시연 계정의 비밀번호
    seed_password: str = "kkokko1234!"
    # 법령 최신화를 맡기는 지식베이스(kb) 서버 주소
    kb_url: str = "http://localhost:8000"
    kb_timeout_seconds: float = 10.0

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
