from datetime import datetime
from uuid import UUID

from legal_workbench.api.schemas.base import ApiModel


class AccessAndScopesResponse(ApiModel):
    actor_id: str
    actor_source: str
    environment: str
    enable_real_feishu: bool
    enable_external_send: bool
    feishu_event_source: str
    feishu_receive_direct_messages: bool
    feishu_group_mentions_only: bool
    feishu_configured_group_all_messages: bool
    feishu_group_scope_counts: dict[str, int]
    feishu_personal_authorization_counts: dict[str, int]


class SyncAndQueueHealthResponse(ApiModel):
    observed_at: datetime
    components: dict[str, str]
    outbox_pending: int | None
    outbox_dead_letters: int | None
    pending_recovery: int | None
    last_backup_at: datetime | None
    last_backup_status: str | None
    last_wake_check_at: datetime | None


class KnowledgeBudgetResponse(ApiModel):
    max_chunks: int
    max_tokens: int
    max_single_chunk_tokens: int


class RetentionAndGatesResponse(ApiModel):
    backup_retention_days: int
    backup_max_age_hours: int
    codex_run_retention_days: int
    attachment_quota_bytes: int
    minimum_disk_free_bytes: int
    knowledge_import_max_file_bytes: int
    knowledge_budget: KnowledgeBudgetResponse
    enable_real_feishu: bool
    enable_real_codex: bool
    enable_external_send: bool


class AuditSummaryResponse(ApiModel):
    total: int
    latest_at: datetime | None
    aggregate_types: list[str]


class DataBoundariesResponse(ApiModel):
    access_and_scopes: AccessAndScopesResponse
    sync_and_queue_health: SyncAndQueueHealthResponse
    retention_and_gates: RetentionAndGatesResponse
    audit_summary: AuditSummaryResponse


class AuditEventResponse(ApiModel):
    id: UUID
    aggregate_type: str
    aggregate_id: UUID
    event_type: str
    actor_id: str
    actor_source: str
    correlation_id: str
    created_at: datetime
    payload: dict[str, object]


class AuditEventsResponse(ApiModel):
    total: int
    items: list[AuditEventResponse]
