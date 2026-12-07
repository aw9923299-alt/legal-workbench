from __future__ import annotations

import argparse
import asyncio
import json
import re
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Never
from uuid import uuid4

from legal_workbench.application.local_knowledge_import import LocalKnowledgeImportService
from legal_workbench.application.material_inventory import MaterialInventoryService
from legal_workbench.application.token_budget import DeterministicTokenEstimator, KnowledgeBudget
from legal_workbench.config import Settings, get_settings
from legal_workbench.infrastructure.database import dispose_engine
from legal_workbench.infrastructure.unit_of_work import SqlAlchemyUnitOfWorkFactory
from legal_workbench.integrations.document_extractors import IsolatedExtractionProcessRunner

ROOT_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}")


def _print(payload: dict[str, object]) -> None:
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        # argparse's default errors echo untrusted arguments verbatim.
        _print({"status": "failed", "errorCode": "INVALID_ARGUMENTS"})
        raise SystemExit(2)


async def _import(
    source: Path, root_key: str, extractor: IsolatedExtractionProcessRunner, budget: KnowledgeBudget
) -> int:
    service = LocalKnowledgeImportService(
        SqlAlchemyUnitOfWorkFactory(), extractor,
        max_single_chunk_tokens=budget.max_single_chunk_tokens,
    )
    try:
        scan = await service.execute(
            source=source, source_root_key=root_key, correlation_id=f"knowledge-import:{uuid4()}"
        )
    finally:
        await dispose_engine()
    _print({
        "scanId": str(scan.id), "sourceRootKey": scan.source_root_key, "status": scan.status.value,
        "discoveredCount": scan.discovered_count, "importedCount": scan.imported_count,
        "unchangedCount": scan.unchanged_count, "deduplicatedCount": scan.deduplicated_count,
        "unsupportedCount": scan.unsupported_count, "failedCount": scan.failed_count,
        "missingCount": scan.missing_count,
    })
    return 0 if not scan.failed_count else 2


def _inventory(
    source: Path, extractor: IsolatedExtractionProcessRunner, budget: KnowledgeBudget
) -> int:
    report = MaterialInventoryService(extractor, DeterministicTokenEstimator()).build(
        source, retrieval_budget=budget
    )
    _print({
        "fileCount": report.file_count, "parseableFileCount": report.parseable_file_count,
        "unparseableFileCount": report.unparseable_file_count,
        "unsupportedFileCount": report.unsupported_file_count,
        "totalDiskSize": report.total_disk_size,
        "estimatedTokenCount": report.estimated_token_count,
        "uniqueSha256TokenCount": report.unique_sha256_token_count,
        "duplicateTokenSavings": report.duplicate_token_savings,
        "tokenEstimator": report.token_estimator,
        "knowledgeBudget": budget.as_audit_dict(),
        "budgetComparison": {
            "uniqueChunkCount": report.unique_chunk_count,
            "largestChunkTokens": report.largest_chunk_tokens,
            "budgetedTokenUpperBound": report.budgeted_token_upper_bound,
            "wholeCorpusFitsChunkLimit": report.unique_chunk_count <= budget.max_chunks,
            "wholeCorpusFitsTokenLimit": report.unique_sha256_token_count <= budget.max_tokens,
        },
    })
    return 0 if not report.unparseable_file_count else 2


def _budget(settings: Settings) -> KnowledgeBudget:
    return KnowledgeBudget(
        max_chunks=settings.legal_knowledge_max_chunks,
        max_tokens=settings.legal_knowledge_max_tokens,
        max_single_chunk_tokens=settings.legal_knowledge_max_single_chunk_tokens,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = _Parser(description="Inventory or import a read-only legal knowledge source.")
    parser.add_argument("command", choices=("inventory", "import"), nargs="?", default="import")
    parser.add_argument("--source", type=Path, help="Default: configured knowledge root.")
    parser.add_argument("--source-root-key", help="Stable logical ID for one import source.")
    args = parser.parse_args(argv)
    root_key = args.source_root_key or "mounted_knowledge"
    if (
        not ROOT_KEY.fullmatch(root_key)
        or (args.command == "import" and args.source is not None and not args.source_root_key)
    ):
        _print({"status": "failed", "errorCode": "INVALID_SOURCE_ROOT_KEY"})
        return 2

    try:
        settings = get_settings()
        source = (args.source or Path(settings.knowledge_root)).resolve(strict=True)
        budget = _budget(settings)
        # Private scratch space is independent of the read-only source mount and
        # works on hosts without a writable /data directory.
        with TemporaryDirectory(prefix="legal-workbench-indexer-") as scratch:
            extractor = IsolatedExtractionProcessRunner(
                attachment_root=source,
                work_root=Path(scratch),
                max_file_bytes=settings.knowledge_import_max_file_bytes,
                timeout_seconds=settings.document_extraction_timeout_seconds,
                max_output_bytes=settings.document_extraction_max_output_bytes,
            )
            if args.command == "inventory":
                return _inventory(source, extractor, budget)
            return asyncio.run(_import(source, root_key, extractor, budget))
    except Exception:
        # Paths, credentials and extraction error text are never CLI output.
        _print({"status": "failed", "errorCode": "KNOWLEDGE_INDEXER_FAILED"})
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
