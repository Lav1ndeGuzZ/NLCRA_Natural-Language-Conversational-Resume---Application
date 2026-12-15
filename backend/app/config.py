from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent

DEFAULT_DB_PATH = str(BASE_DIR / "data" / "nlcra.db")


class Settings(BaseSettings):
    app_name: str = "NLCRA"
    environment: str = "development"
    version: str = "0.1.0"

    # Single-user SQLite store.
    database_path: str = DEFAULT_DB_PATH

    # Shared access gate for deployments. Empty means disabled (local dev).
    app_access_code: str = ""

    # Liepin Agent API
    liepin_base_url: str = "https://open-agent.liepin.com"
    liepin_timeout_seconds: float = 30.0
    liepin_connect_timeout_seconds: float = 5.0
    liepin_retry_attempts: int = 3
    liepin_retry_base_delay_seconds: float = 0.3
    liepin_retry_max_delay_seconds: float = 2.0
    liepin_circuit_fail_threshold: int = 5
    liepin_circuit_reset_seconds: float = 30.0
    liepin_cache_ttl_seconds: int = 60
    liepin_cache_stale_seconds: int = 3600
    liepin_max_concurrency: int = 8
    liepin_apply_pending_seconds: int = 120

    # DeepSeek (OpenAI-compatible)
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-chat"
    deepseek_timeout_seconds: float = 60.0
    deepseek_retry_attempts: int = 2
    deepseek_circuit_fail_threshold: int = 5
    deepseek_circuit_reset_seconds: float = 30.0
    deepseek_max_concurrency: int = 8

    # Audit trail (JSON lines). Empty means <database dir>/audit.log
    audit_log_path: str = ""
    audit_recent_limit: int = 200

    # Demo mode keeps the UI usable without a Liepin token / DeepSeek key.
    demo_mode: bool = True

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def deepseek_configured(self) -> bool:
        return bool(self.deepseek_api_key.strip())

    @property
    def audit_log_file(self) -> Path:
        raw = self.audit_log_path.strip()
        if raw:
            return Path(raw)
        return Path(self.database_path).with_name("audit.log")


@lru_cache
def get_settings() -> Settings:
    return Settings()
