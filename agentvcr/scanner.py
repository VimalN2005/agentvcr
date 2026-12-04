"""Pre-commit and CI security scanner for AgentVCR traces and exported JSON cassettes."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from agentvcr.models import RecordedStep, TraceMetadata
from agentvcr.redactor import DEFAULT_SENSITIVE_HEADERS, PII_PATTERNS, SECRET_PATTERNS


class SecurityFinding(BaseModel):
    """A single leaked secret, unredacted header, or PII finding in a trace/cassette."""

    step_index: int
    location: str
    category: str
    preview: str


class SecurityScanReport(BaseModel):
    """Summary of security findings across a trace or cassette file."""

    target: str
    steps_scanned: int
    findings: list[SecurityFinding] = Field(default_factory=list)

    @property
    def passed(self) -> bool:
        return len(self.findings) == 0


def _scan_string(
    text: str,
    *,
    step_index: int,
    location: str,
    check_pii: bool,
    findings: list[SecurityFinding],
) -> None:
    patterns = list(SECRET_PATTERNS) + (list(PII_PATTERNS) if check_pii else [])
    for label, pattern in patterns:
        match = pattern.search(text)
        if match:
            snippet = match.group(0)
            masked = snippet[:6] + "..." if len(snippet) > 8 else "***"
            findings.append(
                SecurityFinding(
                    step_index=step_index,
                    location=location,
                    category=label,
                    preview=masked,
                )
            )


def _scan_value(
    value: Any,
    *,
    step_index: int,
    location: str,
    check_pii: bool,
    findings: list[SecurityFinding],
) -> None:
    if value is None:
        return
    if isinstance(value, str):
        _scan_string(value, step_index=step_index, location=location, check_pii=check_pii, findings=findings)
        return
    if isinstance(value, dict):
        for k, v in value.items():
            _scan_value(v, step_index=step_index, location=f"{location}.{k}", check_pii=check_pii, findings=findings)
        return
    if isinstance(value, (list, tuple)):
        for idx, item in enumerate(value):
            _scan_value(item, step_index=step_index, location=f"{location}[{idx}]", check_pii=check_pii, findings=findings)


def scan_trace(
    meta: TraceMetadata,
    steps: list[RecordedStep],
    *,
    check_pii: bool = True,
) -> SecurityScanReport:
    """Scan all steps of a trace for unredacted sensitive headers, API keys, or PII."""
    findings: list[SecurityFinding] = []
    redacted_marker = re.compile(r"^\[REDACTED:HEADER:[A-Z0-9_-]+\]$")

    for step in steps:
        for hdr_map_name, hdrs in (
            ("request_headers", step.request_headers),
            ("response_headers", step.response_headers),
        ):
            for k, v in hdrs.items():
                if k.lower() in DEFAULT_SENSITIVE_HEADERS and not redacted_marker.match(str(v)):
                    findings.append(
                        SecurityFinding(
                            step_index=step.step_index,
                            location=f"{hdr_map_name}.{k}",
                            category="UNREDACTED_HEADER",
                            preview=str(v)[:8] + "...",
                        )
                    )
                else:
                    _scan_string(
                        str(v),
                        step_index=step.step_index,
                        location=f"{hdr_map_name}.{k}",
                        check_pii=check_pii,
                        findings=findings,
                    )

        for field_name, payload in (
            ("request_body", step.request_body),
            ("response_body", step.response_body),
            ("tool_args", step.tool_args),
            ("tool_kwargs", step.tool_kwargs),
            ("tool_result", step.tool_result),
            ("checkpoint_state", step.checkpoint_state),
        ):
            _scan_value(
                payload,
                step_index=step.step_index,
                location=field_name,
                check_pii=check_pii,
                findings=findings,
            )

    return SecurityScanReport(
        target=f"{meta.name} ({meta.trace_id})",
        steps_scanned=len(steps),
        findings=findings,
    )


def scan_cassette_file(path: str | Path, *, check_pii: bool = True) -> SecurityScanReport:
    """Scan an exported JSON cassette file for leaked secrets or PII."""
    src = Path(path)
    bundle = json.loads(src.read_text(encoding="utf-8"))
    meta = TraceMetadata.model_validate(bundle["trace"])
    steps = [RecordedStep.model_validate(item) for item in bundle["steps"]]
    report = scan_trace(meta, steps, check_pii=check_pii)
    report.target = str(src)
    return report
