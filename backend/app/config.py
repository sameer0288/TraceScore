from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    database_url: str = "postgresql+psycopg://tracescore:change-me-locally@localhost:5432/tracescore"
    jwt_secret: str = "dev-only-secret-change-me-before-any-deploy"
    jwt_expire_minutes: int = 720

    anthropic_api_key: str = ""
    llm_timeout_seconds: float = 120.0
    llm_max_retries: int = 3
    llm_backoff_seconds: float = 2.0  # base for exponential backoff; 0 disables sleeping (tests)
    mock_latency: bool = True  # mock models sleep a little so latency charts look realistic

    embedding_provider: str = "fastembed"  # fastembed | hash
    embedding_dim: int = 384

    worker_concurrency: int = 3
    worker_poll_seconds: float = 1.0
    # a running job whose heartbeat is older than this is treated as crashed and recovered
    job_stale_seconds: int = 180
    job_max_attempts: int = 3
    job_backoff_seconds: float = 5.0

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"


@lru_cache
def get_settings() -> Settings:
    return Settings()
