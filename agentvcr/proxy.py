"""Polyglot HTTP LLM Replay Proxy server for non-Python agents (Node.js, Go, curl, SDKs)."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from agentvcr.exceptions import PromptDriftError, StepReplayMissError
from agentvcr.hashing import canonicalize_http_request, match_recorded_step
from agentvcr.models import EventType, MatchMode
from agentvcr.redactor import SecretRedactor
from agentvcr.storage import TraceStore


class ReplayProxyEngine:
    """Stateful deterministic replay engine serving recorded HTTP steps over any HTTP client."""

    def __init__(
        self,
        db_path: str | Path,
        trace_id_or_name: str,
        *,
        match_mode: MatchMode = MatchMode.HYBRID,
        min_similarity: float = 0.72,
    ) -> None:
        self.store = TraceStore(db_path)
        self.meta, all_steps = self.store.get_trace(trace_id_or_name)
        self.http_steps = [s for s in all_steps if s.event_type == EventType.LLM_HTTP]
        self.match_mode = match_mode
        self.min_similarity = min_similarity
        self.redactor = SecretRedactor()
        self._lock = threading.RLock()
        self.consumed_indices: set[int] = set()
        self.cursor = 0

    def close(self) -> None:
        self.store.close()

    def reset(self) -> None:
        with self._lock:
            self.consumed_indices.clear()
            self.cursor = 0

    def handle(
        self,
        *,
        method: str,
        path: str,
        headers: dict[str, str],
        body: Any,
    ) -> tuple[int, dict[str, str], Any]:
        with self._lock:
            if self.cursor >= len(self.http_steps):
                raise StepReplayMissError("All recorded HTTP steps in trace have already been replayed.")

            expected_step = self.http_steps[self.cursor]
            # Reconstruct target URL using recorded scheme+host if path is relative
            target_url = expected_step.url or path
            if expected_step.url and path.startswith("/"):
                parsed = urlparse(expected_step.url)
                target_url = f"{parsed.scheme}://{parsed.netloc}{path}"

            clean_headers, _ = self.redactor.redact_headers(headers)
            clean_body, _ = self.redactor.redact_value(body)
            canonical_text, req_hash = canonicalize_http_request(
                method=method,
                url=target_url,
                headers=clean_headers,
                body=clean_body,
            )

            match = match_recorded_step(
                all_steps=self.http_steps,
                consumed_indices=self.consumed_indices,
                step_index=expected_step.step_index,
                event_type=EventType.LLM_HTTP.value,
                actual_hash=req_hash,
                actual_canonical=canonical_text,
                match_mode=self.match_mode,
                min_similarity=self.min_similarity,
                endpoint_or_tool=target_url,
            )
            self.consumed_indices.add(match.step.step_index)
            self.cursor += 1

            resp_headers = {
                k: v
                for k, v in match.step.response_headers.items()
                if k.lower() not in {"content-length", "content-encoding", "transfer-encoding"}
            }
            resp_headers["X-AgentVCR-Replayed"] = "true"
            resp_headers["X-AgentVCR-Match-Strategy"] = match.strategy
            return (match.step.response_status or 200), resp_headers, match.step.response_body


def create_proxy_app(
    db_path: str | Path,
    trace_id_or_name: str,
    *,
    match_mode: MatchMode = MatchMode.HYBRID,
    min_similarity: float = 0.72,
) -> FastAPI:
    """Create a FastAPI ASGI replay proxy app for polyglot agents (point OPENAI_BASE_URL here)."""
    engine = ReplayProxyEngine(
        db_path=db_path,
        trace_id_or_name=trace_id_or_name,
        match_mode=match_mode,
        min_similarity=min_similarity,
    )
    app = FastAPI(title=f"AgentVCR Replay Proxy ({engine.meta.name})", version="0.5.0")
    app.state.proxy_engine = engine

    @app.get("/_agentvcr/health")
    def proxy_health() -> dict[str, Any]:
        return {
            "status": "ok",
            "trace": engine.meta.name,
            "trace_id": engine.meta.trace_id,
            "remaining_steps": len(engine.http_steps) - engine.cursor,
        }

    @app.post("/_agentvcr/reset")
    def proxy_reset() -> dict[str, str]:
        engine.reset()
        return {"status": "reset"}

    @app.api_route("/{full_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def proxy_replay(full_path: str, request: Request) -> Response:
        raw = await request.body()
        body: Any = None
        if raw:
            try:
                body = json.loads(raw.decode("utf-8"))
            except json.JSONDecodeError:
                body = raw.decode("utf-8", errors="replace")

        try:
            status, headers, resp_body = engine.handle(
                method=request.method,
                path="/" + full_path,
                headers=dict(request.headers.items()),
                body=body,
            )
        except (PromptDriftError, StepReplayMissError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        if isinstance(resp_body, (dict, list)):
            return JSONResponse(status_code=status, content=resp_body, headers=headers)
        content = "" if resp_body is None else str(resp_body)
        return Response(status_code=status, content=content, headers=headers)

    return app
