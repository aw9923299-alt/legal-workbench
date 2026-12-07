from enum import StrEnum
from functools import lru_cache
from typing import Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class RuntimeEnvironment(StrEnum):
    LOCAL = "local"
    DEVELOPMENT = "development"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


class FeishuEventSourceMode(StrEnum):
    LONG_CONNECTION = "long_connection"
    WEBHOOK = "webhook"


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables or a local .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="LEGAL_WORKBENCH_",
        case_sensitive=False,
        extra="ignore",
        populate_by_name=True,
    )

    app_name: str = "法务工作台 API"
    environment: RuntimeEnvironment = RuntimeEnvironment.DEVELOPMENT
    api_prefix: str = "/api/v1"
    log_level: str = "INFO"
    local_timezone: str = "Asia/Shanghai"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    database_url: str = Field(
        default=(
            "postgresql+psycopg://legal_workbench:legal_workbench@localhost:5432/legal_workbench"
        )
    )
    redis_url: str = "redis://localhost:6379/0"

    feishu_app_id: str | None = None
    feishu_app_secret: str | None = None
    feishu_verification_token: str | None = None
    feishu_encrypt_key: str | None = None
    feishu_api_base_url: str = "https://open.feishu.cn/open-apis"
    feishu_request_timeout_seconds: int = 15
    feishu_event_source: FeishuEventSourceMode = FeishuEventSourceMode.LONG_CONNECTION
    feishu_reconnect_max_seconds: int = 30
    feishu_reconcile_window_minutes: int = 60
    feishu_user_sync_interval_seconds: int = 60
    feishu_user_sync_overlap_minutes: int = 5
    feishu_reconcile_chat_ids: list[str] = Field(default_factory=list)
    feishu_allowed_chat_ids: list[str] = Field(default_factory=list)
    feishu_excluded_chat_ids: list[str] = Field(default_factory=list)
    feishu_receive_direct_messages: bool = True
    feishu_group_mentions_only: bool = True
    feishu_configured_group_all_messages: bool = True
    feishu_tenant_key: str | None = None
    feishu_attachment_root: str = "/data/feishu-attachments"
    feishu_attachment_max_bytes: int = 50 * 1024 * 1024
    feishu_attachment_total_quota_bytes: int = 5 * 1024 * 1024 * 1024
    document_extraction_work_root: str = "/data/document-extractions"
    document_extraction_timeout_seconds: int = 30
    document_extraction_max_output_bytes: int = 5 * 1024 * 1024

    knowledge_root: str = "/data/knowledge"
    knowledge_import_max_file_bytes: int = 100 * 1024 * 1024
    legal_knowledge_max_chunks: int = Field(
        default=8,
        validation_alias="LEGAL_KNOWLEDGE_MAX_CHUNKS",
    )
    legal_knowledge_max_tokens: int = Field(
        default=12_000,
        validation_alias="LEGAL_KNOWLEDGE_MAX_TOKENS",
    )
    legal_knowledge_max_single_chunk_tokens: int = Field(
        default=3_000,
        validation_alias="LEGAL_KNOWLEDGE_MAX_SINGLE_CHUNK_TOKENS",
    )
    codex_runs_root: str = "/data/codex-runs"
    codex_auth_home: str | None = None
    setup_secret_root: str = "/data/local-secrets"
    operations_state_root: str = "/data/operations"
    backup_root: str = "/data/backups"
    backup_retention_days: int = 14
    backup_max_age_hours: int = 36
    minimum_disk_free_bytes: int = 5 * 1024 * 1024 * 1024
    codex_run_retention_days: int = 14
    codex_command: str = "codex"
    codex_cli_version: str = Field(
        default="0.146.0",
        validation_alias="CODEX_CLI_VERSION",
    )
    codex_run_timeout_seconds: int = 900
    codex_sandbox_uid: int | None = None
    codex_sandbox_gid: int | None = None

    enable_real_feishu: bool = False
    enable_real_codex: bool = False
    enable_external_send: bool = False
    evaluation_fixture_path: str = (
        "apps/backend/tests/fixtures/evaluations/message_judgement_v1.json"
    )

    local_actor_id: str = "local-legal-user"
    local_supervisor_actor_id: str = "mac-supervisor"
    session_secret: str = "development-only-change-me"
    session_cookie_name: str = "legal_workbench_session"
    session_ttl_seconds: int = 43200
    allow_development_actor_header: bool = False

    outbox_batch_size: int = 50
    outbox_lock_seconds: int = 60
    outbox_max_attempts: int = 8
    outbox_retry_base_seconds: int = 15
    outbox_retry_max_seconds: int = 3600
    outbox_worker_id: str = "local-outbox-worker"

    context_max_messages: int = 20
    context_max_text_characters: int = 20000
    context_max_single_message_characters: int = 8000
    context_max_attachments: int = 10
    context_max_attachment_segments: int = 100
    context_max_single_attachment_segment_characters: int = 4000
    context_builder_version: str = "2.0.0"
    context_selection_policy_version: str = "thread-v2"
    message_analysis_manual_review_threshold: float = 0.75
    message_analysis_retry_base_seconds: int = 30
    message_analysis_retry_max_seconds: int = 900
    agent_run_lease_seconds: int = 60
    analysis_recovery_interval_seconds: int = 30
    analysis_recovery_stale_seconds: int = 120
    analysis_recovery_batch_size: int = 100

    @property
    def codex_expected_version(self) -> str:
        """Compatibility name for the single CODEX_CLI_VERSION setting."""
        return self.codex_cli_version

    @field_validator("codex_sandbox_uid", "codex_sandbox_gid", mode="before")
    @classmethod
    def normalize_optional_process_ids(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("local_timezone")
    @classmethod
    def validate_local_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Local timezone must be a valid IANA timezone.") from exc
        return value

    @model_validator(mode="after")
    def validate_security_boundaries(self) -> Self:
        if (
            self.enable_real_feishu
            and self.feishu_event_source == FeishuEventSourceMode.WEBHOOK
            and not (self.feishu_verification_token or "").strip()
        ):
            raise ValueError("Real Feishu webhook mode requires a verification token.")
        if self.environment not in {
            RuntimeEnvironment.LOCAL,
            RuntimeEnvironment.DEVELOPMENT,
        } and (
            self.session_secret == "development-only-change-me"
            or len(self.session_secret.strip()) < 32
        ):
            raise ValueError(
                "Non-local environments require an explicit session secret of at least 32 "
                "characters."
            )
        if (
            self.environment == RuntimeEnvironment.PRODUCTION
            and self.allow_development_actor_header
        ):
            raise ValueError("Development actor headers cannot be enabled in production.")
        if not 0 <= self.message_analysis_manual_review_threshold <= 1:
            raise ValueError("Message analysis manual-review threshold must be between 0 and 1.")
        if min(
            self.backup_max_age_hours, self.backup_retention_days, self.codex_run_retention_days
        ) < 1:
            raise ValueError("Backup age and Codex retention settings must be positive.")
        if self.minimum_disk_free_bytes < 0:
            raise ValueError("Minimum disk free bytes cannot be negative.")
        if self.knowledge_import_max_file_bytes < 1:
            raise ValueError("Knowledge import maximum file size must be positive.")
        if (
            self.legal_knowledge_max_chunks < 1
            or self.legal_knowledge_max_tokens < 1
            or self.legal_knowledge_max_single_chunk_tokens < 1
            or self.legal_knowledge_max_single_chunk_tokens
            > self.legal_knowledge_max_tokens
        ):
            raise ValueError("Legal knowledge token budget must be positive and consistent.")
        if self.analysis_recovery_stale_seconds < 1:
            raise ValueError("Analysis recovery stale seconds must be positive.")
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
