from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest

from legal_workbench.integrations import file_indexer


def test_inventory_is_read_only_and_reports_chunk_and_token_budgets(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    body = "synthetic confidential text\n\n" + "abcd" * 60
    (tmp_path / "check.md").write_text(body)
    (tmp_path / "duplicate.md").write_text(body)
    monkeypatch.setenv("LEGAL_KNOWLEDGE_MAX_CHUNKS", "1")
    monkeypatch.setenv("LEGAL_KNOWLEDGE_MAX_TOKENS", "50")
    monkeypatch.setenv("LEGAL_KNOWLEDGE_MAX_SINGLE_CHUNK_TOKENS", "25")
    monkeypatch.setenv("LEGAL_WORKBENCH_DATABASE_URL", "unused-by-inventory")
    monkeypatch.setattr(file_indexer, "get_settings", file_indexer.Settings)

    assert file_indexer.main(["inventory", "--source", str(tmp_path)]) == 0
    captured = capsys.readouterr()
    assert body[:20] not in captured.out
    assert str(tmp_path) not in captured.out + captured.err
    result = json.loads(captured.out)
    assert result["fileCount"] == result["parseableFileCount"] == 2
    assert result["duplicateTokenSavings"] > 0
    assert result["knowledgeBudget"] == {
        "maxChunks": 1, "maxTokens": 50, "maxSingleChunkTokens": 25,
    }
    assert result["budgetComparison"]["uniqueChunkCount"] > 1
    assert result["budgetComparison"]["largestChunkTokens"] <= 25
    assert result["budgetComparison"]["budgetedTokenUpperBound"] <= 25


def test_bad_source_and_root_key_do_not_echo_paths(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert file_indexer.main(["inventory", "--source", str(tmp_path / "not-found")]) == 2
    assert str(tmp_path) not in capsys.readouterr().out
    assert file_indexer.main(["--source-root-key", str(tmp_path)]) == 2
    assert str(tmp_path) not in capsys.readouterr().out


@pytest.mark.integration
def test_module_defaults_to_import_and_is_idempotent(tmp_path: Path) -> None:
    if os.getenv("RUN_POSTGRES_INTEGRATION_TESTS") != "1":
        pytest.skip("PostgreSQL integration tests are disabled")
    (tmp_path / "synthetic.md").write_text(f"# Synthetic fixture\n\n{uuid4().hex}")
    root_key = f"file-indexer-test-{uuid4().hex}"
    env = dict(
        os.environ,
        LEGAL_WORKBENCH_DATABASE_URL=os.environ["LEGAL_WORKBENCH_TEST_DATABASE_URL"],
        LEGAL_WORKBENCH_KNOWLEDGE_ROOT=str(tmp_path),
    )
    command = [
        sys.executable, "-m", "legal_workbench.integrations.file_indexer",
        "--source-root-key", root_key,
    ]
    results = []
    for args in (command, [*command[:3], "import", *command[3:]]):
        completed = subprocess.run(args, env=env, text=True, capture_output=True, check=True)
        assert str(tmp_path) not in completed.stdout + completed.stderr
        result = json.loads(completed.stdout)
        assert result["sourceRootKey"] == root_key
        assert result["discoveredCount"] == 1
        assert result["failedCount"] == result["deduplicatedCount"] == 0
        results.append(result)
    assert (results[0]["importedCount"], results[0]["unchangedCount"]) == (1, 0)
    assert (results[1]["importedCount"], results[1]["unchangedCount"]) == (0, 1)
    assert results[0]["scanId"] != results[1]["scanId"]
