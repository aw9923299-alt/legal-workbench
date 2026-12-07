from __future__ import annotations

import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from legal_workbench.domain.enums import (
    FeishuUserAuthorizationStatus,
    IntegrationScopeStatus,
    IntegrationScopeType,
    IntegrationSyncMode,
)
from legal_workbench.infrastructure.models import (
    AuditEventModel,
    FeishuUserAuthorizationModel,
    IntegrationScopeModel,
)
from legal_workbench.infrastructure.system_audit import redact_audit_payload
from legal_workbench.main import app


def test_audit_redaction_recurses_without_editing_stored_payload() -> None:
    raw = {
        "scope": "allowed",
        "nested": [{"clientSecret": "private", "API-Key": "private", "count": 3}],
        "tokenRef": None,
        "Password": {"value": "private"},
        "Authorization": "private",
        "credential_id": "private",
        "location": "/Users/example/private.txt",
        "database": "postgresql+psycopg://user:password@postgres/db",
        "error": "open /Volumes/private/report: failed",
    }
    result = redact_audit_payload(raw)
    assert result == {
        "scope": "allowed",
        "nested": [{"clientSecret": "[REDACTED]", "API-Key": "[REDACTED]", "count": 3}],
        "tokenRef": "[REDACTED]",
        "Password": "[REDACTED]",
        "Authorization": "[REDACTED]",
        "credential_id": "[REDACTED]",
        "location": "[REDACTED]",
        "database": "[REDACTED]",
        "error": "[REDACTED]",
    }
    assert raw["Authorization"] == "private"


@pytest.mark.parametrize("path", ["data-boundaries", "audit-events"])
def test_system_audit_requires_authentication(path: str) -> None:
    client = TestClient(app)
    assert client.get(f"/api/v1/system/{path}").status_code == 401


def test_audit_rejects_invalid_pagination_with_authenticated_session() -> None:
    client = TestClient(app)
    assert client.post("/api/v1/auth/local-session").status_code == 201
    for query in ("limit=0", "limit=101", "offset=-1"):
        assert client.get(f"/api/v1/system/audit-events?{query}").status_code == 422


@pytest.mark.integration
async def test_system_audit_reads_persisted_rows_and_redacts_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if os.getenv("RUN_POSTGRES_INTEGRATION_TESTS") != "1":
        pytest.skip("PostgreSQL integration tests are disabled")

    from legal_workbench.infrastructure import system_audit, system_status

    url = os.environ["LEGAL_WORKBENCH_TEST_DATABASE_URL"]
    # NullPool keeps the direct fixture setup and the TestClient event loop independent.
    engine = create_async_engine(url, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(system_audit, "get_session_factory", lambda: factory)
    monkeypatch.setattr(system_status, "get_session_factory", lambda: factory)

    async def database_ready() -> bool:
        return True

    async def redis_ready() -> bool:
        return False

    monkeypatch.setattr(system_status, "database_is_ready", database_ready)
    monkeypatch.setattr(system_status, "redis_is_ready", redis_ready)
    correlation = f"synthetic-audit-{uuid4()}"
    when = datetime.now(UTC)
    ids = sorted([uuid4(), uuid4()])
    try:
        baseline = await system_audit.read_boundary_audit_facts()
        async with factory.begin() as session:
            session.add_all([
                IntegrationScopeModel(
                    provider="feishu", external_scope_id=f"hidden-group-{correlation}",
                    scope_type=IntegrationScopeType.GROUP, status=IntegrationScopeStatus.ALLOWED,
                    sync_mode=IntegrationSyncMode.ALL_MESSAGES,
                ),
                IntegrationScopeModel(
                    provider="feishu", external_scope_id=f"hidden-p2p-{correlation}",
                    scope_type=IntegrationScopeType.P2P, status=IntegrationScopeStatus.ALLOWED,
                    sync_mode=IntegrationSyncMode.ALL_MESSAGES,
                ),
                FeishuUserAuthorizationModel(
                    open_id=f"hidden-account-{correlation}", tenant_key="synthetic",
                    access_token_ref="hidden-access-ref", refresh_token_ref="hidden-refresh-ref",
                    access_expires_at=when, refresh_expires_at=when,
                    status=FeishuUserAuthorizationStatus.EXPIRED,
                ),
            ])
            for event_id in ids:
                session.add(AuditEventModel(
                    id=event_id, aggregate_type="test_audit", aggregate_id=uuid4(),
                    event_type="reviewed", actor_id="synthetic-operator",
                    actor_source="local_session",
                    payload={"nested": [{"access_token": "do-not-disclose"}]},
                    correlation_id=correlation, created_at=when,
                ))
        client = TestClient(app)
        assert client.post("/api/v1/auth/local-session").status_code == 201
        response = client.get("/api/v1/system/audit-events", params={
            "limit": 1, "offset": 1, "aggregateType": "test_audit",
            "eventType": "reviewed", "actorId": "synthetic-operator",
            "correlationId": correlation,
        })
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["total"] == 2
        record, = response.json()["items"]
        assert record["id"] == str(ids[0])
        assert record["actorSource"] == "local_session"
        assert record["payload"] == {"nested": [{"access_token": "[REDACTED]"}]}
        assert "do-not-disclose" not in response.text
        assert client.get("/api/v1/system/audit-events", params={
            "correlationId": correlation, "actorId": "other"
        }).json() == {"total": 0, "items": []}

        response = client.get("/api/v1/system/data-boundaries")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        assert body["accessAndScopes"]["actorSource"] == "local_session"
        assert body["accessAndScopes"]["feishuGroupScopeCounts"]["allowed"] == (
            baseline.feishu_group_scope_counts["allowed"] + 1
        )
        assert body["accessAndScopes"]["feishuPersonalAuthorizationCounts"]["expired"] == (
            baseline.personal_authorization_counts["expired"] + 1
        )
        assert body["auditSummary"]["total"] == baseline.audit_summary.total + 2
        assert "test_audit" in body["auditSummary"]["aggregateTypes"]
        assert body["syncAndQueueHealth"]["components"]["postgresql"] == "normal"
        assert body["retentionAndGates"]["backupRetentionDays"] > 0
        assert "do-not-disclose" not in response.text
        assert "postgresql+" not in response.text
        assert "/data/" not in response.text
        assert "hidden-" not in response.text
        async with factory() as session:
            stored = await session.get(AuditEventModel, ids[0])
            assert stored is not None
            assert stored.payload == {"nested": [{"access_token": "do-not-disclose"}]}
    finally:
        await engine.dispose()
