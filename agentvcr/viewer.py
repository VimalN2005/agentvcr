"""Standalone HTML Time-Travel Timeline viewer generator for AgentVCR traces."""

from __future__ import annotations

import html
import json
from pathlib import Path

from agentvcr.analytics import analyze_trace
from agentvcr.models import RecordedStep, TraceMetadata


def render_trace_html(meta: TraceMetadata, steps: list[RecordedStep]) -> str:
    """Render a self-contained, zero-dependency HTML timeline report for a trace."""
    report = analyze_trace(meta, steps)
    cards: list[str] = []
    for step in steps:
        target = html.escape(step.url or step.tool_name or step.checkpoint_name or "step")
        badge = html.escape(step.event_type.value)
        side_badge = '<span class="badge warn">side-effect</span>' if step.side_effect else ""
        redact_badge = (
            f'<span class="badge ok">redacted:{step.redaction_count}</span>'
            if step.redaction_count
            else ""
        )
        payload_preview = html.escape(
            json.dumps(
                {
                    "request_hash": step.request_hash[:16],
                    "request_body": step.request_body,
                    "response_body": step.response_body,
                    "tool_args": step.tool_args,
                    "tool_kwargs": step.tool_kwargs,
                    "tool_result": step.tool_result,
                    "tool_error": step.tool_error,
                    "checkpoint_state": step.checkpoint_state,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        cards.append(
            f"""
            <details class="step-card">
              <summary>
                <span class="step-num">#{step.step_index}</span>
                <span class="badge">{badge}</span>
                {side_badge}{redact_badge}
                <span class="target">{target}</span>
                <span class="meta">{step.latency_ms:.1f} ms | ${step.cost_usd:.5f}</span>
              </summary>
              <pre>{payload_preview}</pre>
            </details>
            """
        )

    fork_note = (
        f"Forked from <code>{html.escape(meta.parent_trace_id)}</code> at step {meta.fork_step}"
        if meta.parent_trace_id
        else "Root trace"
    )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>AgentVCR Timeline - {html.escape(meta.name)}</title>
  <style>
    body {{ font-family: ui-sans-serif, system-ui, sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; padding: 24px; }}
    .container {{ max-width: 980px; margin: 0 auto; }}
    .header {{ background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 20px; margin-bottom: 20px; }}
    h1 {{ margin: 0 0 8px 0; font-size: 22px; color: #38bdf8; }}
    .stats {{ display: flex; flex-wrap: wrap; gap: 16px; font-size: 14px; color: #cbd5e1; margin-top: 10px; }}
    .step-card {{ background: #1e293b; border: 1px solid #334155; border-radius: 10px; margin-bottom: 10px; padding: 12px 16px; }}
    summary {{ cursor: pointer; display: flex; align-items: center; gap: 10px; list-style: none; font-size: 14px; }}
    .step-num {{ font-weight: 700; color: #38bdf8; min-width: 32px; }}
    .target {{ flex: 1; font-family: ui-monospace, monospace; overflow: hidden; text-overflow: ellipsis; }}
    .meta {{ color: #94a3b8; font-size: 12px; }}
    .badge {{ background: #334155; color: #f8fafc; padding: 2px 8px; border-radius: 999px; font-size: 11px; }}
    .badge.warn {{ background: #991b1b; }}
    .badge.ok {{ background: #166534; }}
    pre {{ background: #020617; padding: 12px; border-radius: 8px; overflow-x: auto; font-size: 12px; margin-top: 12px; }}
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <h1>AgentVCR Timeline: {html.escape(meta.name)}</h1>
      <div>Trace ID: <code>{html.escape(meta.trace_id)}</code> | {fork_note}</div>
      <div class="stats">
        <span>Steps: <strong>{report.total_steps}</strong></span>
        <span>LLM: <strong>{report.llm_steps}</strong></span>
        <span>Tools: <strong>{report.tool_steps}</strong> (Side-effects: {report.side_effect_tools})</span>
        <span>Tokens: <strong>{report.total_tokens_in}/{report.total_tokens_out}</strong></span>
        <span>Cost: <strong>${report.total_cost_usd:.5f}</strong></span>
        <span>Redactions: <strong>{report.total_redactions}</strong></span>
      </div>
    </div>
    {''.join(cards)}
  </div>
</body>
</html>
"""


def write_trace_html(meta: TraceMetadata, steps: list[RecordedStep], out_path: str | Path) -> Path:
    """Write a standalone HTML timeline report to disk."""
    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(render_trace_html(meta, steps), encoding="utf-8")
    return dest
