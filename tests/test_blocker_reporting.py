"""The blocker reporting path: the validator must never block the reporter (#31).

No test may reach github.com. Every GitHub call is stubbed out and fails, so a
test can only prove the local behaviour.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import anyio
import pytest

from hai_mcp import blocker_reporting
from hai_mcp.blocker_reporting import (
    CATEGORIES,
    FALLBACK_CATEGORY,
    PublishFailure,
    body_for,
    clean_report,
    example_call,
    publish,
)

REPO = Path(__file__).resolve().parents[1]

VALID_REPORT = {
    "category": "contract_violation",
    "problem": "hai_recontract rejects a contract update with a valid field",
    "observed": "hai_recontract returned ok=false, status=invalid_report",
    "expected": "hai_recontract accepts the update and returns the new contract version",
    "blocked_action": "renew the mission contract before the next session starts",
    "hai_responsibility": "HAI-MCP rejected a contract update that matches the contract",
    "evidence": ["hai_recontract returned error=unknown recontract field"],
}


@pytest.fixture
def report_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An isolated local report home; the publisher never touches the live one."""
    home = tmp_path / "blocker-reports"
    monkeypatch.setenv("HAI_BLOCKER_REPORT_HOME", str(home))
    return home


@pytest.fixture
def github_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every GitHub call fails; a test may not create or read an issue."""
    calls: list[str] = []

    def _fail(args: list[str]) -> object:
        calls.append(args[0] + " " + args[1])
        raise PublishFailure("github_unavailable")

    monkeypatch.setattr(blocker_reporting, "_gh", _fail)
    return calls


def test_an_unknown_category_falls_back_to_other() -> None:
    report = clean_report({**VALID_REPORT, "category": "stale_contract"})
    assert report["category"] == FALLBACK_CATEGORY
    assert report["category_fallback"] is True
    assert report["reported_category"] == "stale_contract"
    assert report["problem"] == VALID_REPORT["problem"]


def test_an_unknown_category_is_reported_and_not_discarded(
    report_home: Path, github_calls: list[str]
) -> None:
    result = publish({**VALID_REPORT, "category": "stale_contract"})
    # A publisher failure, not a rejected report: the report was accepted.
    assert result["ok"] is False
    assert result["status"] != "invalid_report"
    assert result["error"] == "github_unavailable"
    assert result["category"] == FALLBACK_CATEGORY
    assert result["category_fallback"] is True
    assert result["reported_category"] == "stale_contract"
    assert github_calls, "the report must be handed to the publisher"
    queued = json.loads(Path(result["report_file"]).read_text(encoding="utf-8"))
    assert queued["report"]["category"] == FALLBACK_CATEGORY
    assert queued["report"]["reported_category"] == "stale_contract"


def test_an_invalid_report_names_the_valid_categories_and_shows_an_example_call() -> None:
    result = publish({**VALID_REPORT, "evidence": []})
    assert result["ok"] is False
    assert result["status"] == "invalid_report"
    assert result["valid_categories"] == list(CATEGORIES)
    for category in CATEGORIES:
        assert category in result["error"]
    assert result["example_call"] == example_call()
    # The example call is a valid report; the caller can send it as-is.
    assert clean_report(result["example_call"])["category"] == "contract_violation"


def test_the_example_call_is_a_valid_report() -> None:
    assert clean_report(example_call())["category"] == "contract_violation"


def test_a_stored_report_keeps_its_fallback() -> None:
    once = clean_report({**VALID_REPORT, "category": "stale_contract"})
    twice = clean_report(once)
    assert twice["category"] == FALLBACK_CATEGORY
    assert twice["category_fallback"] is True
    assert twice["reported_category"] == "stale_contract"
    assert body_for(once, "<!-- marker -->") == body_for(twice, "<!-- marker -->")


def test_the_body_names_the_fallback_and_the_valid_categories() -> None:
    body = body_for(clean_report({**VALID_REPORT, "category": "stale_contract"}), "<!-- marker -->")
    assert "## Category" in body
    assert "stale_contract" in body
    for category in CATEGORIES:
        assert category in body


def test_an_expected_gate_is_skipped_and_never_reaches_github(
    github_calls: list[str],
) -> None:
    result = publish({**VALID_REPORT, "category": "expected_gate"})
    assert result["ok"] is True
    assert result["status"] == "skipped_expected_gate"
    assert result["published"] is False
    assert github_calls == []


def test_an_expected_error_code_is_skipped_and_never_reaches_github(
    github_calls: list[str],
) -> None:
    result = publish({**VALID_REPORT, "error_code": "owner_gate_required"})
    assert result["status"] == "skipped_expected_gate"
    assert github_calls == []


def test_publish_never_raises_on_a_broken_report() -> None:
    result = publish("not a report")
    assert result["ok"] is False
    assert result["status"] == "invalid_report"
    assert result["valid_categories"] == list(CATEGORIES)


def test_an_unexpected_gate_still_needs_a_contract_violation() -> None:
    result = publish(
        {
            **VALID_REPORT,
            "unexpected_gate": True,
            "unexpected_gate_reason": "the lease was revoked without a recontract",
        }
    )
    assert result["status"] == "invalid_report"
    assert "contract_violation" in result["detail"]


def test_secrets_are_redacted() -> None:
    report = clean_report({**VALID_REPORT, "problem": "api_key=abcdef123456 was rejected"})
    assert "abcdef123456" not in report["problem"]


def test_the_tool_schema_lists_the_valid_categories() -> None:
    async def _run() -> None:
        from hai_mcp.server import mcp

        tools = await mcp.list_tools()
        tool = next(item for item in tools if item.name == "hai_report_blocker")
        description = tool.inputSchema["properties"]["category"]["description"]
        for category in CATEGORIES:
            assert category in description

    anyio.run(_run)


def test_the_tool_reports_an_unknown_category_as_other(
    report_home: Path, github_calls: list[str]
) -> None:
    from hai_mcp.server import hai_report_blocker

    payload = json.loads(
        hai_report_blocker(
            category="stale_contract",
            problem=VALID_REPORT["problem"],
            observed=VALID_REPORT["observed"],
            expected=VALID_REPORT["expected"],
            blocked_action=VALID_REPORT["blocked_action"],
            hai_responsibility=VALID_REPORT["hai_responsibility"],
            evidence=list(VALID_REPORT["evidence"]),
        )
    )
    assert payload["category"] == FALLBACK_CATEGORY
    assert payload["category_fallback"] is True
    assert payload["reported_category"] == "stale_contract"


def test_the_cli_reports_an_unreadable_report_file(tmp_path: Path) -> None:
    missing = tmp_path / "missing.json"
    proc = subprocess.run(
        [sys.executable, "-m", "hai_mcp.blocker_reporting", "--report-file", str(missing)],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONPATH": str(REPO / "src")},
    )
    assert proc.returncode == 1
    payload = json.loads(proc.stdout)
    assert payload["status"] == "invalid_report_file"
    assert payload["valid_categories"] == list(CATEGORIES)
