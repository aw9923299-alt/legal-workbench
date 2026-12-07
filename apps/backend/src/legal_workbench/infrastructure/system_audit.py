from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, text

from legal_workbench.domain.enums import (
    FeishuUserAuthorizationStatus,
    IntegrationScopeStatus,
    IntegrationScopeType,
)
from legal_workbench.infrastructure.database import get_session_factory
from legal_workbench.infrastructure.models import (
    AuditEventModel,
    FeishuUserAuthorizationModel,
    IntegrationScopeModel,
)

REDACTED = "[REDACTED]"
_SENSITIVE_KEY = re.compile(r"secret|token|password|passwd|apikey|authorization|credential")
_SENSITIVE_TEXT = re.compile(
    r"(?:[a-z][a-z0-9+.-]*://[^\s/@]+(?::[^\s/@]*)?@"
    r"|(?:^|[\s=:'\x22(])(?:file://|[a-z]:[\\/]|\\\\|/(?!/)[^\s/]+/)"
    r"|^/[^\s]+$|\b(?:bearer|basic)\s+[a-z0-9._+/=-]+"
    r"|\b(?:secret|token|password|api[_ -]?key|authorization|credential)\s*[=:])",
    re.IGNORECASE,
)


def _sensitive_key(key: str) -> bool:
    return bool(_SENSITIVE_KEY.search(re.sub(r"[^a-z0-9]", "", key.casefold())))


def _redact(value: object, depth: int) -> object:
    if depth >= 32:
        return REDACTED
    if isinstance(value, dict):
        return redact_audit_payload(value, depth=depth)
    if isinstance(value, list):
        return [_redact(item, depth + 1) for item in value]
    if isinstance(value, str) and _SENSITIVE_TEXT.search(value):
        return REDACTED
    return value


def redact_audit_payload(payload: dict[str, object], *, depth: int = 0) -> dict[str, object]:
    return {
        (REDACTED if _SENSITIVE_TEXT.search(key) else key): (
            REDACTED if _sensitive_key(key) or _SENSITIVE_TEXT.search(key)
            else _redact(value, depth + 1)
        )
        for key, value in payload.items()
    }


@dataclass(frozen=True, slots=True)
class AuditFilters:
    aggregate_type: str | None = None
    event_type: str | None = None
    actor_id: str | None = None
    correlation_id: str | None = None


@dataclass(frozen=True, slots=True)
class AuditEventView:
    id: UUID
    aggregate_type: str
    aggregate_id: UUID
    event_type: str
    actor_id: str
    actor_source: str
    correlation_id: str
    created_at: datetime
    payload: dict[str, object]


@dataclass(frozen=True, slots=True)
class AuditPage:
    total: int
    items: list[AuditEventView]


@dataclass(frozen=True, slots=True)
class AuditSummary:
    total: int
    latest_at: datetime | None
    aggregate_types: list[str]


@dataclass(frozen=True, slots=True)
class BoundaryAuditFacts:
    feishu_group_scope_counts: dict[str, int]
    personal_authorization_counts: dict[str, int]
    audit_summary: AuditSummary


async def read_boundary_audit_facts() -> BoundaryAuditFacts:
    scope_counts = dict.fromkeys((state.value for state in IntegrationScopeStatus), 0)
    authorization_counts = dict.fromkeys(
        (state.value for state in FeishuUserAuthorizationStatus), 0
    )
    async with get_session_factory()() as session:
        scope_groups = await session.execute(
            select(IntegrationScopeModel.status, func.count())
            .where(
                IntegrationScopeModel.provider == "feishu",
                IntegrationScopeModel.scope_type == IntegrationScopeType.GROUP,
            )
            .group_by(IntegrationScopeModel.status)
        )
        for scope_status, count in scope_groups:
            scope_counts[scope_status.value] = count

        authorizations = await session.execute(
            select(FeishuUserAuthorizationModel.status, func.count())
            .group_by(FeishuUserAuthorizationModel.status)
        )
        for authorization_status, count in authorizations:
            authorization_counts[authorization_status.value] = count

        groups = await session.execute(
            select(
                AuditEventModel.aggregate_type, func.count(), func.max(AuditEventModel.created_at)
            )
            .group_by(AuditEventModel.aggregate_type)
            .order_by(AuditEventModel.aggregate_type)
        )
        rows = groups.all()
    return BoundaryAuditFacts(
        feishu_group_scope_counts=scope_counts,
        personal_authorization_counts=authorization_counts,
        audit_summary=AuditSummary(
            total=sum(count for _, count, _ in rows),
            latest_at=max((latest for _, _, latest in rows if latest is not None), default=None),
            aggregate_types=[value for value, _, _ in rows],
        ),
    )


async def read_audit_events(filters: AuditFilters, *, limit: int, offset: int) -> AuditPage:
    predicates = [
        column == value
        for column, value in (
            (AuditEventModel.aggregate_type, filters.aggregate_type),
            (AuditEventModel.event_type, filters.event_type),
            (AuditEventModel.actor_id, filters.actor_id),
            (AuditEventModel.correlation_id, filters.correlation_id),
        )
        if value is not None
    ]
    async with get_session_factory()() as session, session.begin():
        # The total and the page must describe the same snapshot during audit writes.
        await session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        total = await session.scalar(
            select(func.count()).select_from(AuditEventModel).where(*predicates)
        )
        events = await session.scalars(
            select(AuditEventModel).where(*predicates)
            .order_by(AuditEventModel.created_at.desc(), AuditEventModel.id.desc())
            .limit(limit).offset(offset)
        )
        return AuditPage(
            total=total or 0,
            items=[
                AuditEventView(
                    id=row.id, aggregate_type=row.aggregate_type, aggregate_id=row.aggregate_id,
                    event_type=row.event_type, actor_id=row.actor_id, actor_source=row.actor_source,
                    correlation_id=row.correlation_id, created_at=row.created_at,
                    payload=redact_audit_payload(row.payload),
                )
                for row in events
            ],
        )
