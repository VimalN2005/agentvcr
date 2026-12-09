"""FastAPI Time-Travel Studio web backend & interactive inspector UI."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse

from agentvcr.analytics import analyze_trace
from agentvcr.diffing import build_fork_tree, compare_traces
from agentvcr.exceptions import TraceNotFoundError
from agentvcr.storage import TraceStore

_STUDIO_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>AgentVCR Time-Travel Studio</title>
  <style>
    body { font-family: ui-sans-serif, system-ui, sans-serif; background: #0b1120; color: #e2e8f0; margin: 0; }
    header { background: #111827; border-bottom: 1px solid #1e293b; padding: 16px 24px; display: flex; justify-content: space-between; align-items: center; }
    h1 { margin: 0; font-size: 18px; color: #38bdf8; }
    main { display: grid; grid-template-columns: 320px 1fr; min-height: calc(100vh - 57px); }
    aside { border-right: 1px solid #1e293b; padding: 16px; background: #0f172a; }
    section { padding: 20px 24px; overflow-y: auto; }
    .trace-btn { width: 100%; text-align: left; background: #1e293b; color: #e2e8f0; border: 1px solid #334155; border-radius: 8px; padding: 10px 12px; margin-bottom: 8px; cursor: pointer; }
    .trace-btn:hover { border-color: #38bdf8; }
    .card { background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 14px 16px; margin-bottom: 12px; }
    pre { background: #020617; padding: 10px; border-radius: 6px; overflow-x: auto; font-size: 12px; }
    .pill { background: #334155; padding: 2px 8px; border-radius: 999px; font-size: 11px; margin-right: 6px; }
  </style>
</head>
<body>
  <header>
    <h1>AgentVCR Time-Travel Studio</h1>
    <span id="stats" style="font-size:13px;color:#94a3b8">Loading...</span>
  </header>
  <main>
    <aside id="trace-list"></aside>
    <section id="detail"><p style="color:#94a3b8">Select a trace on the left to inspect its steps and fork lineage.</p></section>
  </main>
  <script>
    async function load() {
      const res = await fetch('/api/traces');
      const data = await res.json();
      document.getElementById('stats').textContent = `${data.stats.trace_count} traces | ${data.stats.total_steps} steps | $${data.stats.total_cost_usd.toFixed(5)} recorded`;
      const list = document.getElementById('trace-list');
      list.innerHTML = '';
      for (const t of data.traces) {
        const btn = document.createElement('button');
        btn.className = 'trace-btn';
        btn.innerHTML = `<strong>${t.name}</strong><br><small style="color:#94a3b8">${t.trace_id} · ${t.total_steps} steps${t.parent_trace_id ? ' · fork@' + t.fork_step : ''}</small>`;
        btn.onclick = () => inspectTrace(t.trace_id);
        list.appendChild(btn);
      }
    }
    async function inspectTrace(id) {
      const res = await fetch(`/api/traces/${id}`);
      const data = await res.json();
      const detail = document.getElementById('detail');
      detail.innerHTML = `<div class="card"><h2>${data.trace.name} (${data.trace.trace_id})</h2><div>Steps: ${data.report.total_steps} | Cost: $${data.report.total_cost_usd.toFixed(5)} | Redactions: ${data.report.total_redactions}</div></div>`;
      for (const s of data.steps) {
        const card = document.createElement('div');
        card.className = 'card';
        card.innerHTML = `<div><span class="pill">#${s.step_index}</span><span class="pill">${s.event_type}</span><code>${s.url || s.tool_name || s.checkpoint_name || ''}</code></div><pre>${JSON.stringify({request_body: s.request_body, response_body: s.response_body, tool_args: s.tool_args, tool_result: s.tool_result}, null, 2)}</pre>`;
        detail.appendChild(card);
      }
    }
    load();
  </script>
</body>
</html>
"""


def create_studio_app(db_path: str | Path = ".agentvcr/traces.db") -> FastAPI:
    """Create a FastAPI Time-Travel Studio app backed by a SQLite TraceStore."""
    app = FastAPI(title="AgentVCR Time-Travel Studio", version="0.3.0")
    resolved_db = Path(db_path)

    @app.get("/", response_class=HTMLResponse)
    def studio_index() -> str:
        return _STUDIO_HTML

    @app.get("/api/health")
    def api_health() -> dict[str, str]:
        return {"status": "ok", "db_path": str(resolved_db)}

    @app.get("/api/traces")
    def api_list_traces(
        limit: int = 50,
        agent_name: str | None = None,
    ) -> dict[str, Any]:
        store = TraceStore(resolved_db)
        try:
            traces = store.list_traces(limit=limit, agent_name=agent_name)
            stats = store.get_stats()
            return {
                "traces": [t.model_dump(mode="json") for t in traces],
                "stats": stats,
            }
        finally:
            store.close()

    @app.get("/api/traces/{trace_id_or_name}")
    def api_get_trace(trace_id_or_name: str) -> dict[str, Any]:
        store = TraceStore(resolved_db)
        try:
            meta, steps = store.get_trace(trace_id_or_name)
            report = analyze_trace(meta, steps)
            tree = build_fork_tree(store, meta.trace_id)
            return {
                "trace": meta.model_dump(mode="json"),
                "steps": [s.model_dump(mode="json") for s in steps],
                "report": report.model_dump(mode="json"),
                "fork_tree": tree.model_dump(mode="json"),
            }
        except TraceNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        finally:
            store.close()

    @app.get("/api/diff/{trace_a}/{trace_b}")
    def api_diff_traces(trace_a: str, trace_b: str) -> dict[str, Any]:
        store = TraceStore(resolved_db)
        try:
            return compare_traces(store, trace_a, trace_b)
        except TraceNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        finally:
            store.close()

    return app
