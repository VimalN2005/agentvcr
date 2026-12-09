"""AgentVCR: Deterministic AI Agent Replay & Time-Travel Debugging Engine."""

from __future__ import annotations

from agentvcr.analytics import TraceReport, analyze_trace
from agentvcr.cassettes import (
    export_golden_jsonl,
    merge_cassettes,
    read_cassette,
    verify_cassette_checksum,
    write_cassette,
)
from agentvcr.context import AgentVCR
from agentvcr.debugger import TimeTravelDebugger
from agentvcr.determinism import (
    DeterministicClock,
    DeterministicUUIDGenerator,
    freeze_determinism,
)
from agentvcr.diffing import ForkNode, build_fork_tree, compare_traces
from agentvcr.evals import (
    assert_cost_under,
    assert_no_live_calls,
    assert_no_prompt_drift,
    assert_tool_sequence,
)
from agentvcr.exceptions import (
    AgentVCRError,
    BudgetExceededError,
    NonSerializableWarning,
    PromptDriftError,
    SerializationError,
    SideEffectBlockedError,
    StepReplayMissError,
    TraceNotFoundError,
)
from agentvcr.integrations import AgentVCRCallbackHandler, wrap_tool_registry
from agentvcr.middleware import (
    AsyncChaosReplayTransport,
    ChaosReplayTransport,
    ReplayFaultRule,
    patch_sdk_client,
    wrap_async_httpx_client,
    wrap_httpx_client,
)
from agentvcr.models import (
    BudgetConfig,
    EventType,
    MatchMode,
    PromptDriftDiff,
    RecordedStep,
    RedactionConfig,
    ReplayMatch,
    ReplayTimingMode,
    TraceMetadata,
    VCRMode,
)
from agentvcr.mutators import (
    StepMutator,
    inject_tool_error,
    mutate_http_response,
    mutate_tool_result,
)
from agentvcr.otel import export_trace_otel_spans
from agentvcr.proxy import ReplayProxyEngine, create_proxy_app
from agentvcr.redactor import SecretRedactor
from agentvcr.reporting import render_junit_xml, render_pr_scorecard
from agentvcr.scanner import SecurityFinding, SecurityScanReport, scan_cassette_file, scan_trace
from agentvcr.serializer import safe_serialize
from agentvcr.session import ActiveVCRSession, get_active_session
from agentvcr.storage import TraceStore
from agentvcr.suite import SuiteAuditReport, TraceAuditItem, audit_all_traces
from agentvcr.tools import tool
from agentvcr.transport import (
    AgentVCRRequestsAdapter,
    AgentVCRTransport,
    AsyncAgentVCRTransport,
)
from agentvcr.viewer import render_trace_html, write_trace_html

__version__ = "1.0.0"

__all__ = [
    "__version__",
    "ActiveVCRSession",
    "AgentVCR",
    "AgentVCRCallbackHandler",
    "AgentVCRError",
    "AgentVCRRequestsAdapter",
    "AgentVCRTransport",
    "AsyncAgentVCRTransport",
    "AsyncChaosReplayTransport",
    "BudgetConfig",
    "BudgetExceededError",
    "ChaosReplayTransport",
    "DeterministicClock",
    "DeterministicUUIDGenerator",
    "EventType",
    "ForkNode",
    "MatchMode",
    "NonSerializableWarning",
    "PromptDriftDiff",
    "PromptDriftError",
    "RecordedStep",
    "RedactionConfig",
    "ReplayFaultRule",
    "ReplayMatch",
    "ReplayProxyEngine",
    "ReplayTimingMode",
    "SecretRedactor",
    "SecurityFinding",
    "SecurityScanReport",
    "SerializationError",
    "SideEffectBlockedError",
    "StepMutator",
    "StepReplayMissError",
    "SuiteAuditReport",
    "TimeTravelDebugger",
    "TraceAuditItem",
    "TraceMetadata",
    "TraceNotFoundError",
    "TraceReport",
    "TraceStore",
    "VCRMode",
    "analyze_trace",
    "assert_cost_under",
    "assert_no_live_calls",
    "assert_no_prompt_drift",
    "assert_tool_sequence",
    "audit_all_traces",
    "build_fork_tree",
    "compare_traces",
    "create_proxy_app",
    "export_golden_jsonl",
    "export_trace_otel_spans",
    "freeze_determinism",
    "get_active_session",
    "inject_tool_error",
    "merge_cassettes",
    "mutate_http_response",
    "mutate_tool_result",
    "patch_sdk_client",
    "read_cassette",
    "render_junit_xml",
    "render_pr_scorecard",
    "render_trace_html",
    "safe_serialize",
    "scan_cassette_file",
    "scan_trace",
    "tool",
    "verify_cassette_checksum",
    "wrap_async_httpx_client",
    "wrap_httpx_client",
    "wrap_tool_registry",
    "write_cassette",
    "write_trace_html",
]
