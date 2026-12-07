# ruff: noqa: RUF001

from __future__ import annotations

import asyncio
import json
import os
from datetime import UTC, date, datetime
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pytest

from legal_workbench.agents.codex_cli import CodexCliRuntime
from legal_workbench.agents.legal_butler import ButlerPlanningOutput, ButlerSynthesisOutput
from legal_workbench.agents.legal_contracts import LEGAL_OUTPUT_MODELS
from legal_workbench.application.knowledge import (
    KnowledgeManagementService,
    KnowledgeMetadataUpdate,
    KnowledgeRetrievalService,
)
from legal_workbench.application.legal_agent_orchestrator import (
    LegalAgentOrchestrator,
    LegalAgentTrigger,
)
from legal_workbench.application.legal_context import LegalContextBuilder
from legal_workbench.application.legal_evaluations import (
    score_butler_outputs,
    score_legal_work_product,
)
from legal_workbench.application.local_knowledge_import import LocalKnowledgeImportService
from legal_workbench.application.ports import UnitOfWorkFactory
from legal_workbench.domain.entities import (
    ContextSnapshot,
    LegalMatter,
)
from legal_workbench.domain.enums import (
    AgentExecutionPlanStatus,
    AgentRunRole,
    AgentRunStatus,
    AuthorityRole,
    AuthorityStatus,
    AuthorityType,
    BusinessImpact,
    Confidentiality,
    KnowledgeMetadataStatus,
    LegalRisk,
    MatterCategory,
    ReviewPackageStatus,
)
from legal_workbench.integrations.document_extractors import IsolatedExtractionProcessRunner


async def _import_synthetic_corpus(factory: UnitOfWorkFactory) -> None:
    source = Path(__file__).parent / "fixtures" / "knowledge" / "synthetic_corpus_v1"
    with TemporaryDirectory(prefix="real-e2e-corpus-") as work:
        scan = await LocalKnowledgeImportService(
            factory,
            IsolatedExtractionProcessRunner(
                attachment_root=source,
                work_root=Path(work),
                max_file_bytes=1024 * 1024,
                timeout_seconds=20,
                max_output_bytes=1024 * 1024,
            ),
        ).execute(
            source=source,
            source_root_key="synthetic_corpus_v1",
            correlation_id="real-e2e:synthetic-corpus-v1",
        )
    assert scan.discovered_count == scan.imported_count == 8
    service = KnowledgeManagementService(factory)
    docs = await service.list_documents(limit=20)
    assert len(docs) == 8
    for document in docs:
        code, title = document.title.split("-", 1)
        kind = (
            AuthorityType.BUSINESS_RULE if code == "02" else document.authority_type
        )
        role = (
            AuthorityRole.STRATEGY_REFERENCE if code == "07" else AuthorityRole.INTERNAL_BASIS
        )
        await service.update_metadata(
            document_id=document.id,
            expected_version=document.version,
            update=KnowledgeMetadataUpdate(
                title=title,
                authority_type=kind,
                authority_role=role,
                authority_status=AuthorityStatus.SUPERSEDED if code == "08"
                else AuthorityStatus.EFFECTIVE,
                jurisdiction="CN",
                effective_from=date(2024, 1, 1) if code == "08" else date(2026, 1, 1),
                effective_to=date(2024, 12, 31) if code == "08" else None,
                issuer="非敏感合成测试资料",
                document_number=f"SYNTHETIC-V1-{code}",
                enabled=True,
            ),
            actor_id="synthetic-e2e-user",
            correlation_id=f"real-e2e:metadata-{code}",
            idempotency_key=f"real-e2e:metadata-{code}",
        )
    assert len(await service.list_documents(metadata_status=KnowledgeMetadataStatus.READY)) == 8


def _snapshot(matter_id: object, text: str) -> ContextSnapshot:
    content_hash = sha256(text.encode()).hexdigest()
    snapshot_id = uuid4()
    return ContextSnapshot(
        id=snapshot_id,
        source_type="synthetic_real_codex_e2e",
        source_id=uuid4().hex,
        source_ids=["synthetic-e2e"],
        message_ids=[f"synthetic-{uuid4().hex}"],
        file_ids=[],
        relevant_matter_ids=[str(matter_id)],
        participant_ids=["synthetic-business-user"],
        permission_snapshot={"synthetic": True, "authorized": True},
        generated_at=datetime.now(UTC),
        content_hash=content_hash,
        included_segments=[
            {
                "contentHash": content_hash,
                "paragraphNumber": 1,
                "content": text,
            }
        ],
        content={
            "messages": [
                {
                    "messageId": "synthetic-e2e-message",
                    "plainText": text,
                }
            ]
        },
        builder_version="real-e2e-v1",
        selection_policy_version="real-e2e-v1",
        original_size=len(text),
        included_size=len(text),
    )


@pytest.mark.real_codex
@pytest.mark.integration
@pytest.mark.asyncio
async def test_real_codex_single_and_multi_agent_e2e() -> None:
    if os.getenv("RUN_REAL_CODEX_E2E") != "1":
        pytest.skip("Real Codex Legal Agent E2E is explicitly gated")
    if os.getenv("RUN_POSTGRES_INTEGRATION_TESTS") != "1":
        pytest.skip("PostgreSQL integration tests are disabled")
    assert os.getenv("LEGAL_WORKBENCH_ENABLE_REAL_CODEX") == "true"
    assert os.getenv("LEGAL_WORKBENCH_CODEX_AUTH_HOME")
    from sqlalchemy.engine import make_url

    database_url = os.environ["LEGAL_WORKBENCH_TEST_DATABASE_URL"]
    database = make_url(database_url).database
    assert database is not None and database.startswith("legal_workbench_test")

    from sqlalchemy import func, select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from legal_workbench.infrastructure.models import (
        CommunicationModel,
        DraftArtifactModel,
        ReviewPackageModel,
    )
    from legal_workbench.infrastructure.unit_of_work import SqlAlchemyUnitOfWorkFactory

    engine = create_async_engine(database_url)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    factory = SqlAlchemyUnitOfWorkFactory(session_factory)
    cases = [
        {
            "name": "single",
            "title": "非敏感宣传内容法律咨询",
            "category": MatterCategory.GENERAL_CONSULTATION,
            "secondary": [],
            "objective": "判断虚构官网宣传图片缺书面授权是否可上线，说明咨询分级与书面授权四要素",
            "text": (
                "业务拟在官网发布一张合作方提供的宣传图片，目前只收到口头同意，"
                "未提供书面授权。"
            ),
            "specialist": "legal_consultation",
            "expected_agents": {"legal_consultation"},
        },
        {
            "name": "dispute",
            "title": "非敏感虚构服务费争议",
            "category": MatterCategory.DISPUTE,
            "secondary": [],
            "objective": "整理虚构服务费争议及验收异议，核查往来证据固定与催告前审核",
            "text": (
                "虚构服务项目约定完成验收后付款。服务方称已通过邮件交付，客户以未达到"
                "验收标准为由拒付。目前只有服务方制作的工作汇总，没有签字验收记录、"
                "完整往来邮件、付款凭证或客户提出质量异议的时间记录。"
            ),
            "specialist": "dispute_complaint",
            "expected_agents": {"dispute_complaint"},
        },
        {
            "name": "labor",
            "title": "非敏感虚构违纪解除评估",
            "category": MatterCategory.EMPLOYMENT,
            "secondary": [],
            "objective": "分开评估虚构违纪解除的实体和程序风险，核查制度公示、处分阶梯、工会与送达",
            "text": (
                "虚构员工一个月内多次迟到，公司拟以严重违纪解除。目前只有考勤汇总，"
                "未提供规章制度的制定程序、公示或签收记录、历次处分、员工申辩、工会"
                "通知及解除通知送达记录。"
            ),
            "specialist": "labor_employment",
            "expected_agents": {"labor_employment"},
        },
        {
            "name": "multi",
            "title": "非敏感合作合同与图片授权审查",
            "category": MatterCategory.CONTRACT,
            "secondary": [MatterCategory.INTELLECTUAL_PROPERTY],
            "objective": "审查虚构合作合同第8.2条累计责任上限及图片书面授权四要素和授权链",
            "text": (
                "虚构合同第8.2条：乙方对任何损失承担全部责任且无责任上限。"
                "附件说明双方可使用合作图片，但没有权利人、渠道、地域和期限信息。"
            ),
            "specialist": None,
            "expected_agents": {"contract_review", "ip_copyright"},
        },
    ]
    selected_case = os.getenv("LEGAL_WORKBENCH_REAL_E2E_CASE")
    if selected_case:
        cases = [case for case in cases if case["name"] == selected_case]
        assert cases, "Unknown synthetic Real Codex case."
    runs_root = Path(os.environ["LEGAL_WORKBENCH_REAL_E2E_RUNS_ROOT"])
    runtime = CodexCliRuntime(runs_root=runs_root)
    orchestrator = LegalAgentOrchestrator(
        factory,
        runtime,
        LegalContextBuilder(KnowledgeRetrievalService(factory)),
        runs_root=runs_root,
        timeout_seconds=900,
    )
    expected_terms = {
        "legal_consultation": (("授权",), ("书面授权",)),
        "dispute_complaint": (("验收", "付款"), ("验收", "邮件")),
        "labor_employment": (("解除",), ("公示", "工会", "送达")),
        "contract_review": (("责任上限",), ("责任上限",)),
        "ip_copyright": (("授权",), ("权利人", "渠道", "地域", "期限")),
    }
    scores: dict[str, object] = {}
    quality_failures: list[str] = []
    try:
        await _import_synthetic_corpus(factory)
        async with session_factory() as session:
            communications_before = int(
                await session.scalar(select(func.count(CommunicationModel.id))) or 0
            )
        assert communications_before == 0
        for case in cases:
            matter = LegalMatter.create(
                title=str(case["title"]),
                primary_category=case["category"],
                secondary_categories=case["secondary"],
                owner_id="synthetic-e2e-user",
                legal_risk=LegalRisk.MEDIUM,
                business_impact=BusinessImpact.PROJECT,
                confidentiality=Confidentiality.INTERNAL,
                requester_ids=[],
                summary="合成非敏感 Real Codex E2E。",
                objective=str(case["objective"]),
            )
            snapshot = _snapshot(matter.id, str(case["text"]))
            async with factory() as uow:
                await uow.matters.add(matter)
                await uow.context_snapshots.add(snapshot)
                await uow.commit()
            result = await orchestrator.execute(
                LegalAgentTrigger(
                    matter_id=matter.id,
                    context_snapshot_id=snapshot.id,
                    objective=str(case["objective"]),
                    actor_id="synthetic-e2e-user",
                    correlation_id=f"real-e2e:{case['name']}:{uuid4().hex}",
                    idempotency_key=f"real-e2e:{case['name']}:{uuid4().hex}",
                    specialist_only=case["specialist"],
                )
            )
            # This test drives the orchestrator directly, without a Celery consumer.
            # Honor retries already queued by the real runtime's bounded retry policy.
            for delay in (20, 40):
                if result.status != AgentExecutionPlanStatus.RUNNING:
                    break
                await asyncio.sleep(delay)
                result = await orchestrator.recover(plan_id=result.plan_id)
            async with factory() as uow:
                plan = await uow.agent_execution_plans.get(result.plan_id)
                runs = list(await uow.agent_runs.list_by_plan(result.plan_id))
                sources = {
                    run.id: await uow.agent_run_sources.list_by_run(run.id) for run in runs
                }
            assert plan is not None
            accepted_plan = result.status in {
                AgentExecutionPlanStatus.COMPLETED,
                AgentExecutionPlanStatus.NEEDS_INFORMATION,
            }
            assert {step.agent_key for step in plan.steps} == case["expected_agents"]
            assert all(step.latest_run_id for step in plan.steps)
            assert {run.run_role for run in runs} == {
                AgentRunRole.BUTLER_PLANNING,
                AgentRunRole.SPECIALIST,
                AgentRunRole.BUTLER_SYNTHESIS,
            }
            specialist_runs = [run for run in runs if run.run_role == AgentRunRole.SPECIALIST]
            assert all(run.parent_run_id == plan.planning_run_id for run in runs[1:])
            planning_run, = (r for r in runs if r.run_role == AgentRunRole.BUTLER_PLANNING)
            synthesis_run, = (r for r in runs if r.run_role == AgentRunRole.BUTLER_SYNTHESIS)
            assert all(
                run.runtime_version == "0.146.0"
                for run in runs
                if run.status in {AgentRunStatus.COMPLETED, AgentRunStatus.NEEDS_MORE_INFORMATION}
            )
            planning = ButlerPlanningOutput.model_validate(planning_run.output_payload)
            butler_scores = None
            if synthesis_run.output_payload:
                synthesis = ButlerSynthesisOutput.model_validate(synthesis_run.output_payload)
                case_score = score_butler_outputs(
                    planning, synthesis, required_specialists=frozenset(case["expected_agents"])
                )
                assert case_score.routing_accuracy == case_score.synthesis_completeness == 1
                butler_scores = case_score.to_dict()
            specialist_scores = {}
            for step in plan.steps:
                run, = (r for r in specialist_runs if r.id == step.latest_run_id)
                if not run.output_payload:
                    quality_failures.append(f"{step.agent_key}: no accepted Specialist output")
                    continue
                run_sources = sources[run.id]
                refs = frozenset(
                    str(source.citation_metadata["sourceRef"]) for source in run_sources
                )
                precedents = frozenset(
                    str(source.citation_metadata["sourceRef"]) for source in run_sources
                    if source.citation_metadata.get("internalPrecedent") is True
                )
                knowledge_refs = {ref for ref in refs if ref.startswith("knowledge:chunk:")}
                product = LEGAL_OUTPUT_MODELS[step.agent_key].model_validate(run.output_payload)
                issue_terms, missing_terms = expected_terms[step.agent_key]
                quality = score_legal_work_product(
                    product, authorized_source_refs=refs, internal_precedent_refs=precedents,
                    expected_issue_terms=issue_terms, expected_missing_information=missing_terms,
                )
                assert quality.schema_validity == quality.citation_fidelity == 1
                cited_knowledge = {c.source_ref for c in product.citations} & knowledge_refs
                if not cited_knowledge:
                    quality_failures.append(f"{step.agent_key}: no synthetic knowledge citation")
                specialist_scores[step.agent_key] = {
                    **quality.to_dict(), "corpus_citations": len(cited_knowledge),
                }
            case_report = {
                "plan_status": result.status.value,
                "butler": butler_scores,
                "specialists": specialist_scores,
            }
            scores[str(case["name"])] = case_report
            if not accepted_plan:
                assert result.artifact_id is None
                assert result.review_package_id is None
                failures = [run.failure_code for run in runs if run.failure_code]
                quality_failures.append(f"{case['name']}: {result.status.value} {failures}")
                continue
            assert butler_scores is not None
            assert result.artifact_id is not None
            assert result.review_package_id is not None
            async with session_factory() as session:
                artifact = await session.get(DraftArtifactModel, result.artifact_id)
                review = await session.get(ReviewPackageModel, result.review_package_id)
            assert artifact is not None
            assert artifact.structured_payload["participatingAgents"]
            assert artifact.structured_payload["citations"]
            assert review is not None
            assert review.status == ReviewPackageStatus.PENDING_REVIEW
            case_report["review_status"] = review.status.value
            print(f"Real Codex scored {case['name']}", flush=True)
            citation_refs = {
                str(value["sourceRef"]) for value in review.citations
            }
            for section, refs_key in (
                ("coreFacts", "sourceRefs"),
                ("keyLegalIssues", "sourceRefs"),
                ("integratedRisks", "supportRefs"),
                ("recommendedStrategy", "supportRefs"),
                ("nextActions", "supportRefs"),
            ):
                grounded_items = review.grounding_payload[section]
                assert grounded_items
                assert all(value[refs_key] for value in grounded_items)
                assert all(
                    set(value[refs_key]) <= citation_refs for value in grounded_items
                )
        async with session_factory() as session:
            communications_after = int(
                await session.scalar(select(func.count(CommunicationModel.id))) or 0
            )
        assert communications_after == communications_before == 0
        report = {"runtime": "real", "corpus": "synthetic_corpus_v1",
                  "communication_count": communications_after, "cases": scores,
                  "quality_failures": quality_failures}
        print(json.dumps(report, sort_keys=True), flush=True)
        runs_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        report_suffix = f"-{selected_case}" if selected_case else ""
        report_path = runs_root / f"quality-summary{report_suffix}.json"
        fd = os.open(report_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2, ensure_ascii=False, sort_keys=True)
            stream.write("\n")
        assert not quality_failures, quality_failures
    finally:
        await engine.dispose()
