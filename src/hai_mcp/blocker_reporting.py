"""Reporting path for genuine HAI-MCP defects.

An agent that is blocked by a defect of HAI-MCP itself (not by a normal gate
denial) reports the defect here instead of asking the owner a second time.
The report is sanitized, reduced to a structured shape and published as one
issue in the fixed repository smlfg/hai-mcp.

Fail-closed for content, forgiving for the vocabulary:

* A report without problem, observed, expected, blocked action, HAI
  responsibility or evidence is rejected.
* An unknown category is **not** a rejection. It falls back to the category
  "other" and keeps the original value as "reported_category", because the
  reporting path is needed most exactly when a report is rejected (issue #31).
* Every rejection names the valid categories and shows a valid example call
  ("valid_categories" and "example_call"), so nobody has to guess.

The publisher needs neither a lease nor the control plane. It is a separate,
process-safe path: the pending report is written locally before any network
call, ambiguous creates are reconciled by fingerprint marker instead of being
blindly retried, and only a verified readback counts as reported.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlsplit, urlunsplit

REPO = "smlfg/hai-mcp"

# The closed vocabulary of blocker categories. "other" is a valid choice and at
# the same time the fallback for an unknown category.
CATEGORIES: tuple[str, ...] = (
    "contract_violation",
    "expected_gate",
    "other",
    "server_error",
    "transport_error",
    "unexpected_behavior",
)
FALLBACK_CATEGORY = "other"

# Error codes of normal gate denials. They are expected behaviour, not a defect.
EXPECTED_CODES: frozenset[str] = frozenset(
    {
        "active_mission_exists",
        "device_mount_required",
        "invalid_args",
        "lease_expired",
        "lease_revoked",
        "max_active_lanes",
        "missing_project",
        "mission_not_active",
        "no_proposal",
        "owner_channel_unavailable",
        "owner_denied",
        "owner_gate_required",
        "parallel_session_denied",
        "path_outside_root",
        "review_required",
    }
)

# The accepted input fields. The derived fields are accepted as well, so that a
# stored report can be validated again without losing the fallback note.
FIELDS: frozenset[str] = frozenset(
    {
        "agent",
        "blocked_action",
        "cause",
        "cause_confidence",
        "cause_evidence",
        "category",
        "category_fallback",
        "error_code",
        "evidence",
        "expected",
        "hai_responsibility",
        "observed",
        "problem",
        "reported_category",
        "session",
        "unexpected_gate",
        "unexpected_gate_evidence",
        "unexpected_gate_reason",
    }
)

# The values a cause confidence may take.
CAUSE_CONFIDENCES: tuple[str, ...] = ("unknown", "suspected", "confirmed")

# Bounds of one published report.
MAX_EVIDENCE_ITEMS = 12
MAX_REPORT_CHARS = 18_000

# A valid report. It is returned with every rejection, so that the caller can
# correct its call without a second guessing round.
EXAMPLE_REPORT: dict[str, Any] = {
    "category": "contract_violation",
    "problem": "hai_recontract rejects a contract update with a valid field",
    "observed": "hai_recontract returned ok=false, status=invalid_report",
    "expected": "hai_recontract accepts the update and returns the new contract version",
    "blocked_action": "renew the mission contract before the next session starts",
    "hai_responsibility": "HAI-MCP rejected a contract update that matches the contract",
    "evidence": ["hai_recontract returned error=unknown recontract field"],
    "cause_confidence": "unknown",
}


class ReportValidationError(ValueError):
    """A report that cannot be published, with a human readable reason."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class PublishFailure(Exception):
    """A publisher failure that is not a validation problem."""

    def __init__(self, kind: str, *, definitely_not_created: bool = False) -> None:
        super().__init__(kind)
        self.kind = kind
        self.definitely_not_created = definitely_not_created


def example_call() -> dict[str, Any]:
    """A valid report the caller can send as-is."""
    return dict(EXAMPLE_REPORT)


def invalid_report(detail: str) -> dict[str, Any]:
    """The error contract of a rejected report.

    The reason names the valid categories and the payload carries a valid
    example call, so a rejected report can be corrected without guessing the
    vocabulary again (issue #31).
    """
    return {
        "ok": False,
        "status": "invalid_report",
        "error": f"{detail}. Valid categories: {', '.join(CATEGORIES)}.",
        "detail": detail,
        "valid_categories": list(CATEGORIES),
        "example_call": example_call(),
    }


# The sanitizer is taken over unchanged from the deployed implementation: it is the
# only thing that keeps secrets, local paths and identities out of a public issue.
def sanitize(value: str) -> str:
    value = re.sub(r'-----BEGIN [^-]+-----.*?-----END [^-]+-----', '[REDACTED_KEY]', value, flags=re.S)
    value = re.sub(r'(?i)(["\x27]?[A-Za-z0-9_]*(?:token|password|secret|api_?key|owner_?code|authorization|cookie)[A-Za-z0-9_]*["\x27]?\s*[:=]\s*)(?:"[^"]*"|\x27[^\x27]*\x27|[^\s,;}]+)', r'\1[REDACTED]', value)
    value = re.sub(r'file://[^\s<>"\x27)]+', '[LOCAL_PATH]', value)
    value = re.sub(r'\b(?:gh[pousr]_[A-Za-z0-9_]+|github_pat_[A-Za-z0-9_]+|sk[-_][A-Za-z0-9_-]{8,})', '[REDACTED_TOKEN]', value)
    value = re.sub(r'(?im)^\s*(authorization|cookie|set-cookie)\s*:.*$', r'\1: [REDACTED]', value)
    value = re.sub(r'(?i)\bBasic\s+[A-Za-z0-9+/_.=-]+', 'Basic [REDACTED]', value)
    value = re.sub(r'(?i)\bBearer\s+[^\s,;]+', 'Bearer [REDACTED]', value)
    value = re.sub(r'(?i)\b(authorization|cookie|token|api[_-]?key|password|secret)\s*[:=]\s*(?:"[^"]*"|\x27[^\x27]*\x27|[^\s,;]+)', r'\1=[REDACTED]', value)
    value = re.sub(r'\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+', '[REDACTED_JWT]', value)
    def url(match):
        try:
            parts = urlsplit(match.group())
            host = parts.hostname or ''
            if parts.port: host += ':' + str(parts.port)
            return urlunsplit((parts.scheme, host, parts.path, '', ''))
        except ValueError:
            return '[REDACTED_URL]'
    value = re.sub(r'https?://[^\s<>"\x27)]+', url, value)
    value = re.sub(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b', '[REDACTED_EMAIL]', value)
    value = re.sub(r'["\x27](?:/(?:Users|home|private|tmp|var|Volumes|opt|etc|Applications|Library|System|mnt|workspace|workspaces)/)[^"\x27]*["\x27]', '[LOCAL_PATH]', value)
    value = re.sub(r'(?<![:/\w])/(?:Users|home|private|tmp|var|Volumes|opt|etc|Applications|Library|System|mnt|workspace|workspaces)(?:/[^\s<>"\x27,;)]*)?', '[LOCAL_PATH]', value)
    value = re.sub(r'["\x27]/(?!/)[^"\x27]*["\x27]', '[LOCAL_PATH]', value)
    value = re.sub(r'(?<![:/\w])/(?!/)[^\s<>"\x27,;)]*', '[LOCAL_PATH]', value)
    value = re.sub(r'~/(?:[^\s<>"\x27,;)]*)', '[LOCAL_PATH]', value)
    value = re.sub(r'\b[A-Za-z]:\\[^\s<>"\x27,;)]*', '[LOCAL_PATH]', value)
    # Control characters and terminal escapes are never forwarded.
    value = re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', value)
    return ''.join(ch for ch in value if ch in '\n\t' or ord(ch) >= 32)[:6000]


def resolve_category(raw: dict[str, Any]) -> tuple[str, bool, str | None]:
    """Map the reported category onto the closed vocabulary.

    An unknown category never rejects the report: it falls back to "other" and
    the original value is kept, so the report still reaches the owner
    (issue #31).
    """
    raw_category = raw.get("category")
    known = isinstance(raw_category, str) and raw_category in CATEGORIES
    if known and raw.get("category_fallback") is not True:
        return raw_category, False, None
    reported = raw.get("reported_category")
    if not isinstance(reported, str) or not reported.strip():
        reported = raw_category if isinstance(raw_category, str) and raw_category.strip() else None
    return FALLBACK_CATEGORY, True, reported


def clean_report(raw: Any) -> dict[str, Any]:
    """Validate and sanitize one report.

    Raises ReportValidationError when the report cannot be published.
    """
    if not isinstance(raw, dict) or set(raw) - FIELDS:
        raise ReportValidationError(
            "report must contain only supported structured fields; repository overrides are forbidden"
        )
    category, fallback, reported_category = resolve_category(raw)
    unexpected = raw.get("unexpected_gate", False)
    if type(unexpected) is not bool:
        raise ReportValidationError("unexpected_gate must be boolean")
    if category == "expected_gate" or (raw.get("error_code") in EXPECTED_CODES and not unexpected):
        return {"category": "expected_gate"}
    if unexpected:
        proof = raw.get("unexpected_gate_evidence")
        if (
            category != "contract_violation"
            or not isinstance(raw.get("unexpected_gate_reason"), str)
            or not raw["unexpected_gate_reason"].strip()
            or not isinstance(proof, list)
            or not proof
            or any(not isinstance(item, str) or not item.strip() for item in proof)
        ):
            raise ReportValidationError(
                "unexpected gate needs contract_violation, concrete reason and evidence"
            )
    output: dict[str, Any] = {"category": category}
    if fallback:
        output["reported_category"] = reported_category
        output["category_fallback"] = True
    if unexpected:
        output.update(
            unexpected_gate=True,
            unexpected_gate_reason=sanitize(raw["unexpected_gate_reason"]),
            unexpected_gate_evidence=[
                sanitize(item) for item in raw["unexpected_gate_evidence"][:MAX_EVIDENCE_ITEMS]
            ],
        )
    for key in ("problem", "observed", "expected", "blocked_action", "hai_responsibility"):
        if not isinstance(raw.get(key), str) or not raw[key].strip():
            raise ReportValidationError(key + " is required")
        output[key] = sanitize(raw[key].strip())
    evidence = raw.get("evidence")
    if (
        not isinstance(evidence, list)
        or not evidence
        or len(evidence) > MAX_EVIDENCE_ITEMS
        or any(not isinstance(item, str) or not item.strip() for item in evidence)
    ):
        raise ReportValidationError("one to twelve minimal non-confidential evidence summaries required")
    output["evidence"] = [sanitize(item.strip()) for item in evidence]
    confidence = raw.get("cause_confidence", "unknown")
    if confidence not in CAUSE_CONFIDENCES:
        raise ReportValidationError("invalid cause confidence")
    output["cause_confidence"] = confidence
    output["cause"] = (
        "Unknown; not established from available evidence."
        if confidence == "unknown"
        else sanitize(str(raw.get("cause", "")).strip())
    )
    if not output["cause"]:
        raise ReportValidationError("suspected/confirmed cause needs an explicit description")
    if confidence == "confirmed":
        proof = raw.get("cause_evidence")
        if (
            not isinstance(proof, list)
            or not proof
            or any(not isinstance(item, str) or not item.strip() for item in proof)
        ):
            raise ReportValidationError("confirmed cause requires explicit supporting evidence")
        output["cause_evidence"] = [sanitize(item) for item in proof[:MAX_EVIDENCE_ITEMS]]
    for key in ("agent", "session", "error_code"):
        if key in raw:
            if not isinstance(raw[key], str):
                raise ReportValidationError(key + " must be text")
            output[key] = sanitize(raw[key])
    if len(json.dumps(output, ensure_ascii=False)) > MAX_REPORT_CHARS:
        raise ReportValidationError(
            "report too large; trim to 18,000 sanitized characters and minimal evidence "
            "(20,000 rendered maximum)"
        )
    return output


def fingerprint(report: dict) -> str:
    symptom = report['problem'] + '\n' + report['observed']
    symptom = re.sub(r'\b(?:[MSC]-[A-Za-z0-9_-]+|[0-9a-f]{8}-[0-9a-f-]{27,}|[0-9a-f]{12,})\b','[ID]',symptom,flags=re.I)
    symptom = re.sub(r'\b\d+(?:[-:.T]\d+)*Z?\b','[N]',symptom)
    symptom = re.sub(r'\s+',' ',symptom).strip().lower()
    return hashlib.sha256((report['category']+'\n'+symptom).encode()).hexdigest()[:24]


def body_for(report: dict[str, Any], marker: str) -> str:
    """The issue body of one report."""
    sections = [
        marker,
        "## Problem",
        report["problem"],
        "## Observed",
        report["observed"],
        "## Expected",
        report["expected"],
        "## Blocked action",
        report["blocked_action"],
        "## Why HAI is responsible",
        report["hai_responsibility"],
        "## Evidence",
    ]
    sections.extend("- " + item for item in report["evidence"])
    if report.get("category_fallback"):
        reported = report.get("reported_category") or "unknown"
        sections.insert(
            1,
            "## Category\n"
            f"Reported as {FALLBACK_CATEGORY}: {reported} is not a valid category. "
            f"Valid categories: {', '.join(CATEGORIES)}.",
        )
    if report.get("unexpected_gate"):
        sections += ["## Evidenced unexpected gate", report["unexpected_gate_reason"]]
        sections.extend("- " + item for item in report["unexpected_gate_evidence"])
    sections += ["## Cause (" + report["cause_confidence"] + ")", report["cause"]]
    sections.extend("- " + item for item in report.get("cause_evidence", []))
    if report.get("agent"):
        sections += ["## Reporter", report["agent"]]
    if report.get("session"):
        sections += ["Session: " + report["session"]]
    sections += ["", "Minimal sanitized agent report. Protected work remains stopped."]
    return "\n\n".join(sections) + "\n"


def _write(path: Path, data: dict[str, Any]) -> None:
    """Write one JSON file atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + path.name, dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(data, stream, indent=2, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _gh(args: list[str]) -> Any:
    """Call the GitHub API through the gh CLI."""
    method, endpoint = args[:2]
    command = ["gh", "api", "--hostname", "github.com", "--method", method, endpoint]
    if method == "POST":
        command += ["-f", "title=" + args[2], "-F", "body=@" + args[3]]
    try:
        result = subprocess.run(command, shell=False, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PublishFailure("github_unavailable") from exc
    if result.returncode:
        refused = bool(re.search(r"HTTP (?:400|401|403|404|422)\b", result.stderr))
        raise PublishFailure("github_auth_or_network_error", definitely_not_created=refused)
    try:
        return json.loads(result.stdout)
    except (ValueError, TypeError) as exc:
        raise PublishFailure("invalid_github_response") from exc


def _find(marker: str) -> dict[str, Any] | None:
    """Find an already published report with the same fingerprint."""
    for page in range(1, 21):
        issues = _gh(["GET", f"repos/{REPO}/issues?state=all&per_page=100&page={page}"])
        if not isinstance(issues, list):
            raise PublishFailure("invalid_github_query")
        for issue in issues:
            if (
                not isinstance(issue, dict)
                or type(issue.get("number")) is not int
                or issue["number"] < 1
                or "body" not in issue
                or (issue["body"] is not None and not isinstance(issue["body"], str))
            ):
                raise PublishFailure("invalid_github_query")
            if "pull_request" not in issue and marker in (issue["body"] or ""):
                return issue
        if len(issues) < 100:
            return None
    raise PublishFailure("github_query_incomplete")


def _verified(number: int, marker: str, expected_body: str | None = None) -> dict[str, Any]:
    """Read the issue back; only a verified issue counts as reported."""
    if type(number) is not int or number < 1:
        raise PublishFailure("invalid_issue_number")
    issue = _gh(["GET", f"repos/{REPO}/issues/{number}"])
    url = f"https://github.com/{REPO}/issues/{number}"
    if not isinstance(issue, dict) or issue.get("html_url") != url or issue.get("number") != number:
        raise PublishFailure("issue_readback_mismatch")
    body = issue.get("body")
    if (
        not isinstance(body, str)
        or marker not in body
        or (expected_body is not None and body != expected_body)
    ):
        raise PublishFailure("issue_body_readback_mismatch")
    return dict(url=url, body_sha256=hashlib.sha256(body.encode()).hexdigest())


@contextlib.contextmanager
def _report_lock(home: Path) -> Iterator[None]:
    """Serialize the publishers of the same local report home."""
    home.mkdir(parents=True, exist_ok=True)
    with open(home / "publish.lock", "a") as lock:
        end = time.monotonic() + 5
        while True:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= end:
                    raise PublishFailure("reporter_busy")
                time.sleep(0.05)
        try:
            yield
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def report_home() -> Path:
    """The local home of the pending reports."""
    configured = os.environ.get(
        "HAI_BLOCKER_REPORT_HOME", str(Path.home() / ".local/state/hai-mcp-blocker-reports")
    )
    return Path(configured).expanduser().resolve()


def publish(raw: Any) -> dict[str, Any]:
    """Publish one sanitized report. Never raises; the result carries the status."""
    try:
        report = clean_report(raw)
    except ReportValidationError as exc:
        return invalid_report(exc.detail)
    if report["category"] == "expected_gate":
        return {"ok": True, "status": "skipped_expected_gate", "published": False}
    home = report_home()
    fp = fingerprint(report)
    marker = "<!-- hai-mcp-blocker:" + fp + " -->"
    queued = home / "outbox" / (uuid.uuid4().hex + ".json")
    state_path = home / "state" / (fp + ".json")
    response: dict[str, Any] = {
        "ok": False,
        "status": "pending",
        "fingerprint": fp,
        "marker": marker,
        "report_file": str(queued),
        "retry_argv": [
            sys.executable,
            "-m",
            "hai_mcp.blocker_reporting",
            "--report-file",
            str(queued),
        ],
        "category": report["category"],
    }
    if report.get("category_fallback"):
        response["category_fallback"] = True
        response["reported_category"] = report.get("reported_category")
    try:
        _write(queued, {"report": report, "fingerprint": fp, "status": "pending"})
        with _report_lock(home):
            if state_path.exists():
                state = json.loads(state_path.read_text(encoding="utf-8"))
                if not isinstance(state, dict) or state.get("fingerprint") != fp:
                    raise PublishFailure("invalid_local_report_state")
                stored_report = clean_report(state.get("report"))
                if stored_report.get("category") == "expected_gate" or fingerprint(stored_report) != fp:
                    raise PublishFailure("invalid_local_report_state")
                state["report"] = stored_report
                # Never trust cached arbitrary issue text.
                state["body"] = body_for(stored_report, marker)
                _write(state_path, state)
            else:
                state = dict(
                    fingerprint=fp, report=report, body=body_for(report, marker), status="new"
                )
                _write(state_path, state)
            if state.get("number"):
                verified = _verified(
                    state["number"], marker, state["body"] if state.get("created_here") else None
                )
            else:
                existing = _find(marker)  # Query errors never fall through to create.
                if existing:
                    state["number"] = existing.get("number")
                    state["created_here"] = state.get("created_here", False)
                    _write(state_path, state)
                elif state.get("status") == "unknown_create":
                    raise PublishFailure("create_outcome_unknown_reconcile_only")
                else:
                    state["status"] = "unknown_create"
                    state["created_here"] = True
                    # Durable BEFORE subprocess/network; ambiguous retries never recreate.
                    _write(state_path, state)
                    body_path = home / "bodies" / (fp + ".md")
                    body_path.parent.mkdir(parents=True, exist_ok=True)
                    with open(body_path, "w") as stream:
                        stream.write(state["body"])
                    try:
                        created = _gh(
                            [
                                "POST",
                                f"repos/{REPO}/issues",
                                "[HAI blocker] " + state["report"]["problem"][:140],
                                str(body_path),
                            ]
                        )
                    except PublishFailure as exc:
                        if exc.definitely_not_created:
                            state["status"] = "create_refused"
                            _write(state_path, state)
                        raise
                    if not isinstance(created, dict) or type(created.get("number")) is not int:
                        raise PublishFailure("create_outcome_unknown")
                    state["number"] = created["number"]
                    state["status"] = "readback_pending"
                    _write(state_path, state)
                verified = _verified(
                    state["number"], marker, state["body"] if state.get("created_here") else None
                )
            state.update(status="verified", **verified)
            _write(state_path, state)
            _write(queued, {"report": report, "fingerprint": fp, "status": "verified", **verified})
            return {
                **response,
                **verified,
                "ok": True,
                "status": "verified",
                "verified": True,
                "published": True,
                "repository": REPO,
            }
    except (PublishFailure, OSError, ValueError, KeyError, TypeError) as exc:
        return {
            **response,
            "error": exc.kind if isinstance(exc, PublishFailure) else "local_report_storage_error",
            "saved": queued.is_file(),
            "verified": False,
        }


def main(argv: list[str] | None = None) -> int:
    """Publish one report from a JSON file, without an MCP connection."""
    parser = argparse.ArgumentParser(
        description="Publish one sanitized HAI blocker without MCP/mission access."
    )
    parser.add_argument("--report-file", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        data = json.loads(args.report_file.read_text(encoding="utf-8"))
        raw = data.get("report", data) if isinstance(data, dict) else data
        result = publish(raw)
    except (OSError, ValueError):
        result = {
            "ok": False,
            "status": "invalid_report_file",
            "error": "cannot read structured report file",
            "valid_categories": list(CATEGORIES),
            "example_call": example_call(),
        }
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
