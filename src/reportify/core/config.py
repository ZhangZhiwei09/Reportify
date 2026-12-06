"""Application settings loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import PostgresDsn, RedisDsn, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration.

    Secrets have no defaults on purpose: a missing ``REPORTIFY_SECRET_KEY`` must
    fail fast instead of silently using an insecure value.
    """

    model_config = SettingsConfigDict(
        env_prefix="REPORTIFY_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["dev", "test", "prod"] = "dev"
    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "INFO"

    database_url: PostgresDsn
    redis_url: RedisDsn | None = None

    workspace_dir: Path = Path("workspace")
    reports_dir: Path = Path("reports")

    secret_key: SecretStr
    key_version: int = 1
    auth_token: SecretStr | None = None

    # Model access. Missing key is allowed: the app starts and runs fail with
    # a structured `model_not_configured` error instead of crashing at boot.
    deepseek_api_key: SecretStr | None = None
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-flash"

    # Run budgets. See docs/architecture/02-agent-runtime.md §9.1.
    run_timeout_seconds: int = 900
    run_request_limit: int = 40
    run_tool_calls_limit: int = 25
    run_total_tokens_limit: int = 300_000
    run_tool_timeout_seconds: int = 120
    # A parked approval must not wait forever; 0 disables expiry (M11).
    approval_timeout_seconds: int = 900
    max_concurrent_runs: int = 4
    instructions_char_budget: int = 28_000
    max_prompt_chars: int = 20_000
    # Context compression (M14): history over the budget keeps the newest turns
    # and folds the rest into a bounded digest.
    history_char_budget: int = 48_000
    history_keep_recent: int = 8
    history_digest_chars: int = 2_000

    # MCP. ``ssrf_allow_loopback`` defaults to on outside prod so a local fake
    # server can be used; production deployments must keep it off.
    ssrf_allow_loopback: bool | None = None
    mcp_connect_timeout_seconds: float = 30.0
    mcp_read_timeout_seconds: float = 60.0
    mcp_probe_timeout_seconds: float = 5.0
    # OAuth 2.1 callback base (M15); must be reachable from the browser.
    public_base_url: str = "http://127.0.0.1:8000"

    # Scheduler (M8). The tick loop claims due rows with SKIP LOCKED, so it is
    # safe to leave enabled on every instance; tests switch it off to stay
    # deterministic.
    scheduler_enabled: bool = True
    scheduler_tick_seconds: float = 15.0
    scheduler_batch_size: int = 10

    # Worker queue (M13). Off by default: a single local process executes runs
    # inline. Compose turns it on so runs execute in the arq worker instead.
    queue_enabled: bool = False
    queue_name: str = "reportify"
    queue_job_timeout_seconds: int = 3600
    # M16: how often a worker checks task_run.cancel_requested_at.
    cancel_poll_seconds: float = 2.0

    # Long-term memory (M10): lexical recall, bounded per run.
    memory_enabled: bool = True
    memory_max_items: int = 5

    # Profiling samples (M37). ``mask_sensitive`` drops the values of columns that
    # look personal; ``none`` drops every column's values; ``raw`` disables
    # redaction and is meant for local debugging only.
    profiling_sample_mode: Literal["mask_sensitive", "none", "raw"] = "mask_sensitive"

    # Notifications and retention (M12).
    notify_webhook_url: SecretStr | None = None
    notify_webhook_timeout_seconds: float = 5.0
    maintenance_enabled: bool = True
    maintenance_interval_seconds: float = 3600.0
    retention_run_event_days: int = 90
    retention_audit_days: int = 180
    retention_workspace_audit_days: int = 90
    retention_snapshot_days: int = 90
    retention_notification_days: int = 30

    # Observability. Unset means tracing is a no-op (09 §10).
    otel_exporter_otlp_endpoint: str | None = None

    @field_validator(
        "auth_token",
        "deepseek_api_key",
        "notify_webhook_url",
        mode="before",
    )
    @classmethod
    def _blank_secret_is_unset(cls, value: Any) -> Any:
        """An empty env var (``FOO=``) means "not configured", not an empty secret.

        Compose passes ``REPORTIFY_DEEPSEEK_API_KEY: ${REPORTIFY_DEEPSEEK_API_KEY:-}``
        which expands to ``""``; without this the app would boot with an empty
        DeepSeek key and crash instead of reporting ``model_not_configured``.
        """
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def allow_loopback(self) -> bool:
        if self.ssrf_allow_loopback is not None:
            return self.ssrf_allow_loopback
        return self.app_env in {"dev", "test"}

    @property
    def database_dsn(self) -> str:
        """Return the database URL as a plain string for SQLAlchemy/Alembic."""
        return str(self.database_url)

    @property
    def model_configured(self) -> bool:
        return self.deepseek_api_key is not None


@lru_cache
def get_settings() -> Settings:
    return Settings()
