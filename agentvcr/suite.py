"""Batch regression auditing across all traces in an AgentVCR SQLite store."""

from __future__ import annotations

from pydantic import BaseModel, Field

from agentvcr.analytics import analyze_trace
from agentvcr.scanner import scan_trace
from agentvcr.storage import TraceStore


class TraceAuditItem(BaseModel):
    """Audit outcome for a single trace in the batch suite."""

    trace_id: str
    name: str
    steps: int
    cost_usd: float
    security_passed: bool
    budget_passed: bool
    integrity_passed: bool
    issues: list[str] = Field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.security_passed and self.budget_passed and self.integrity_passed


class SuiteAuditReport(BaseModel):
    """Aggregate audit summary across all scanned traces."""

    total_traces: int
    passed_traces: int
    failed_traces: int
    items: list[TraceAuditItem] = Field(default_factory=list)

    @property
    def all_passed(self) -> bool:
        return self.failed_traces == 0


def audit_all_traces(
    store: TraceStore,
    *,
    limit: int = 200,
    max_cost_usd: float | None = None,
    check_security: bool = True,
) -> SuiteAuditReport:
    """Audit stored traces for contiguous steps, security leaks, and optional cost budgets."""
    metas = store.list_traces(limit=limit)
    items: list[TraceAuditItem] = []

    for meta in metas:
        _, steps = store.get_trace(meta.trace_id)
        report = analyze_trace(meta, steps)
        issues: list[str] = []

        integrity_ok = True
        for expected_idx, step in enumerate(steps):
            if step.step_index != expected_idx or not step.request_hash:
                integrity_ok = False
                issues.append(f"integrity error at step {step.step_index}")

        sec_ok = True
        if check_security:
            sec = scan_trace(meta, steps)
            if not sec.passed:
                sec_ok = False
                issues.append(f"{len(sec.findings)} security finding(s)")

        budget_ok = True
        if max_cost_usd is not None and report.total_cost_usd > max_cost_usd:
            budget_ok = False
            issues.append(f"cost ${report.total_cost_usd:.5f} > ${max_cost_usd:.5f}")

        items.append(
            TraceAuditItem(
                trace_id=meta.trace_id,
                name=meta.name,
                steps=report.total_steps,
                cost_usd=report.total_cost_usd,
                security_passed=sec_ok,
                budget_passed=budget_ok,
                integrity_passed=integrity_ok,
                issues=issues,
            )
        )

    passed_count = sum(1 for item in items if item.passed)
    return SuiteAuditReport(
        total_traces=len(items),
        passed_traces=passed_count,
        failed_traces=len(items) - passed_count,
        items=items,
    )
