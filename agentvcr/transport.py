"""HTTPX Sync & Async transport interception for AgentVCR."""

from __future__ import annotations

import json
import time
from typing import Any, AsyncIterator, Iterator
from urllib.parse import urlparse

import httpx
import requests

from agentvcr.hashing import canonicalize_http_request, match_recorded_step
from agentvcr.models import EventType, RecordedStep, ReplayMatch
from agentvcr.otel import start_vcr_span
from agentvcr.serializer import safe_serialize
from agentvcr.session import ActiveVCRSession, get_active_session

_MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4.1": (2.00, 8.00),
    "claude-3-5-sonnet": (3.00, 15.00),
    "claude-3-7-sonnet": (3.00, 15.00),
    "claude-sonnet-4": (3.00, 15.00),
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-2.5-flash": (0.15, 0.60),
}


def _decode_body(raw: bytes | None) -> Any:
    if not raw:
        return None
    text = raw.decode("utf-8", errors="replace")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def _encode_body(body: Any) -> bytes:
    if body is None:
        return b""
    if isinstance(body, (bytes, bytearray)):
        return bytes(body)
    if isinstance(body, str):
        return body.encode("utf-8")
    return json.dumps(body, ensure_ascii=False).encode("utf-8")


def _extract_llm_usage(req_body: Any, resp_body: Any) -> tuple[int, int, float]:
    """Extract input/output tokens and estimate USD cost from OpenAI/Anthropic JSON payloads."""
    if not isinstance(resp_body, dict):
        return 0, 0, 0.0

    usage = resp_body.get("usage")
    if not isinstance(usage, dict):
        return 0, 0, 0.0

    tokens_in = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
    tokens_out = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)

    model = ""
    if isinstance(resp_body.get("model"), str):
        model = resp_body["model"].lower()
    elif isinstance(req_body, dict) and isinstance(req_body.get("model"), str):
        model = req_body["model"].lower()

    cost_usd = 0.0
    for prefix, (in_price, out_price) in _MODEL_PRICING_PER_1M.items():
        if prefix in model:
            cost_usd = (tokens_in * in_price + tokens_out * out_price) / 1_000_000.0
            break
    if cost_usd == 0.0 and (tokens_in or tokens_out):
        cost_usd = (tokens_in * 1.0 + tokens_out * 3.0) / 1_000_000.0

    return tokens_in, tokens_out, round(cost_usd, 6)


def _should_intercept_url(url: str, target_hosts: list[str] | None) -> bool:
    if not target_hosts:
        return True
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return any(
        host == pattern.lower() or host.endswith(f".{pattern.lower()}")
        for pattern in target_hosts
    )


def _parse_sse_chunks(raw_bytes: bytes) -> list[str]:
    text = raw_bytes.decode("utf-8", errors="replace")
    return [part + "\n\n" for part in text.split("\n\n") if part.strip()]


class _ReplayByteStream(httpx.SyncByteStream):
    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks

    def __iter__(self) -> Iterator[bytes]:
        yield from self._chunks


class _AsyncReplayByteStream(httpx.AsyncByteStream):
    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self._chunks:
            yield chunk


def _build_replay_httpx_response(
    request: httpx.Request, step: RecordedStep, *, is_async: bool = False
) -> httpx.Response:
    headers = {
        k: v
        for k, v in step.response_headers.items()
        if k.lower() not in {"content-length", "content-encoding", "transfer-encoding"}
    }
    headers["X-AgentVCR-Replayed"] = "true"
    headers["X-AgentVCR-Step"] = str(step.step_index)

    if step.is_streaming and step.sse_chunks:
        byte_chunks = [c.encode("utf-8") for c in step.sse_chunks]
        stream: httpx.SyncByteStream | httpx.AsyncByteStream = (
            _AsyncReplayByteStream(byte_chunks) if is_async else _ReplayByteStream(byte_chunks)
        )
        return httpx.Response(
            status_code=step.response_status or 200,
            headers=headers,
            stream=stream,
            request=request,
        )

    return httpx.Response(
        status_code=step.response_status or 200,
        headers=headers,
        content=_encode_body(step.response_body),
        request=request,
    )


def _match_http_step(
    session: ActiveVCRSession,
    step_index: int,
    method: str,
    url: str,
    headers: dict[str, str],
    body: Any,
) -> ReplayMatch:
    clean_body, _ = session.redactor.redact_value(body)
    clean_headers, _ = session.redactor.redact_headers(headers)
    canonical_text, req_hash = canonicalize_http_request(
        method=method,
        url=url,
        headers=clean_headers,
        body=clean_body,
    )
    return match_recorded_step(
        all_steps=session.recorded_steps,
        consumed_indices=session.consumed_indices,
        step_index=step_index,
        event_type=EventType.LLM_HTTP.value,
        actual_hash=req_hash,
        actual_canonical=canonical_text,
        match_mode=session.match_mode,
        min_similarity=session.min_similarity,
        endpoint_or_tool=url,
    )


def _finalize_recorded_http_step(
    session: ActiveVCRSession,
    step_index: int,
    method: str,
    url: str,
    req_headers: dict[str, str],
    req_body: Any,
    status_code: int,
    resp_headers: dict[str, str],
    resp_bytes: bytes,
    latency_ms: float,
) -> RecordedStep:
    content_type = resp_headers.get("content-type", "") or resp_headers.get("Content-Type", "")
    is_streaming = "text/event-stream" in content_type.lower()
    sse_chunks = _parse_sse_chunks(resp_bytes) if is_streaming else []
    resp_body = resp_bytes.decode("utf-8", errors="replace") if is_streaming else _decode_body(resp_bytes)
    tokens_in, tokens_out, cost_usd = _extract_llm_usage(req_body, resp_body)

    safe_req_body, w1 = safe_serialize(req_body)
    safe_resp_body, w2 = safe_serialize(resp_body)

    clean_req_headers, r1 = session.redactor.redact_headers(req_headers)
    clean_req_body, r2 = session.redactor.redact_value(safe_req_body)
    clean_resp_headers, r3 = session.redactor.redact_headers(resp_headers)
    clean_resp_body, r4 = session.redactor.redact_value(safe_resp_body)
    clean_sse: list[str] = []
    r5 = 0
    for chunk in sse_chunks:
        c_clean, c_count = session.redactor.redact_string(chunk)
        clean_sse.append(c_clean)
        r5 += c_count

    canonical_text, req_hash = canonicalize_http_request(
        method=method,
        url=url,
        headers=clean_req_headers,
        body=clean_req_body,
    )

    step = RecordedStep(
        step_index=step_index,
        event_type=EventType.LLM_HTTP,
        request_hash=req_hash,
        canonical_text=canonical_text,
        method=method.upper(),
        url=url,
        request_headers=clean_req_headers,
        request_body=clean_req_body,
        response_status=status_code,
        response_headers=clean_resp_headers,
        response_body=clean_resp_body,
        is_streaming=is_streaming,
        sse_chunks=clean_sse,
        latency_ms=round(latency_ms, 3),
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_usd=cost_usd,
        redaction_count=r1 + r2 + r3 + r4 + r5,
        serialization_warnings=w1 + w2,
    )
    session.record_live_step(step)
    return step


class AgentVCRTransport(httpx.BaseTransport):
    """Sync HTTPX transport that records or replays outbound HTTP/LLM calls."""

    def __init__(
        self,
        session: ActiveVCRSession | None = None,
        passthrough_transport: httpx.BaseTransport | None = None,
        target_hosts: list[str] | None = None,
    ) -> None:
        self.session = session
        self.passthrough_transport = passthrough_transport or httpx.HTTPTransport()
        self.target_hosts = target_hosts

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        active_session = self.session or get_active_session()
        url_str = str(request.url)
        if active_session is None or not _should_intercept_url(url_str, self.target_hosts):
            return self.passthrough_transport.handle_request(request)

        step_index = active_session.allocate_step_index()
        req_headers = dict(request.headers.items())
        req_body = _decode_body(request.read())

        if active_session.is_replay_step(step_index):
            with start_vcr_span(
                "agentvcr.llm_call",
                {
                    "agentvcr.mode": active_session.mode.value,
                    "agentvcr.trace_id": active_session.trace_meta.trace_id,
                    "agentvcr.step_index": step_index,
                    "agentvcr.cache_hit": True,
                    "http.method": request.method,
                    "url.full": url_str,
                },
            ) as span:
                match = _match_http_step(
                    active_session, step_index, request.method, url_str, req_headers, req_body
                )
                span.set_attribute("agentvcr.match_strategy", match.strategy)
                span.set_attribute("agentvcr.similarity", match.similarity_score)
                active_session.mark_replayed(
                    matched_step=match.step, step_index=step_index, drift_diff=match.drift_diff
                )
                return _build_replay_httpx_response(request, match.step, is_async=False)

        with start_vcr_span(
            "agentvcr.llm_call",
            {
                "agentvcr.mode": active_session.mode.value,
                "agentvcr.trace_id": active_session.trace_meta.trace_id,
                "agentvcr.step_index": step_index,
                "agentvcr.cache_hit": False,
                "http.method": request.method,
                "url.full": url_str,
            },
        ) as span:
            t0 = time.perf_counter()
            response = self.passthrough_transport.handle_request(request)
            resp_bytes = response.read()
            latency_ms = (time.perf_counter() - t0) * 1000.0
            resp_headers = dict(response.headers.items())

            step = _finalize_recorded_http_step(
                active_session,
                step_index,
                request.method,
                url_str,
                req_headers,
                req_body,
                response.status_code,
                resp_headers,
                resp_bytes,
                latency_ms,
            )
            span.set_attribute("agentvcr.redactions", step.redaction_count)
            span.set_attribute("agentvcr.cost_usd", step.cost_usd)

            clean_headers = {
                k: v
                for k, v in resp_headers.items()
                if k.lower() not in {"content-length", "content-encoding", "transfer-encoding"}
            }
            if step.is_streaming and step.sse_chunks:
                return httpx.Response(
                    status_code=response.status_code,
                    headers=clean_headers,
                    stream=_ReplayByteStream([c.encode("utf-8") for c in step.sse_chunks]),
                    request=request,
                )
            return httpx.Response(
                status_code=response.status_code,
                headers=clean_headers,
                content=resp_bytes,
                request=request,
            )


class AgentVCRRequestsAdapter(requests.adapters.HTTPAdapter):
    """Requests HTTPAdapter that intercepts requests.Session calls for AgentVCR."""

    def __init__(
        self,
        session: ActiveVCRSession | None = None,
        target_hosts: list[str] | None = None,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        self.vcr_session = session
        self.target_hosts = target_hosts
        super().__init__(*args, **kwargs)

    def send(
        self,
        request: requests.PreparedRequest,
        stream: bool = False,
        timeout: Any = None,
        verify: Any = True,
        cert: Any = None,
        proxies: Any = None,
    ) -> requests.Response:
        active_session = self.vcr_session or get_active_session()
        url_str = request.url or ""
        if active_session is None or not _should_intercept_url(url_str, self.target_hosts):
            return super().send(
                request,
                stream=stream,
                timeout=timeout,
                verify=verify,
                cert=cert,
                proxies=proxies,
            )

        step_index = active_session.allocate_step_index()
        req_headers = {str(k): str(v) for k, v in request.headers.items()}
        raw_body = request.body
        if isinstance(raw_body, str):
            raw_bytes = raw_body.encode("utf-8")
        elif isinstance(raw_body, bytes):
            raw_bytes = raw_body
        else:
            raw_bytes = b""
        req_body = _decode_body(raw_bytes)
        method = request.method or "GET"

        if active_session.is_replay_step(step_index):
            match = _match_http_step(
                active_session, step_index, method, url_str, req_headers, req_body
            )
            active_session.mark_replayed(
                matched_step=match.step, step_index=step_index, drift_diff=match.drift_diff
            )
            resp = requests.Response()
            resp.status_code = match.step.response_status or 200
            resp.url = url_str
            resp.request = request
            resp.headers.update(match.step.response_headers)
            resp.headers["X-AgentVCR-Replayed"] = "true"
            resp._content = _encode_body(match.step.response_body)
            return resp

        t0 = time.perf_counter()
        real_resp = super().send(
            request,
            stream=stream,
            timeout=timeout,
            verify=verify,
            cert=cert,
            proxies=proxies,
        )
        latency_ms = (time.perf_counter() - t0) * 1000.0
        _finalize_recorded_http_step(
            active_session,
            step_index,
            method,
            url_str,
            req_headers,
            req_body,
            real_resp.status_code,
            dict(real_resp.headers.items()),
            real_resp.content,
            latency_ms,
        )
        return real_resp


class AsyncAgentVCRTransport(httpx.AsyncBaseTransport):
    """Async HTTPX transport for recording and replaying async agents."""

    def __init__(
        self,
        session: ActiveVCRSession | None = None,
        passthrough_transport: httpx.AsyncBaseTransport | None = None,
        target_hosts: list[str] | None = None,
    ) -> None:
        self.session = session
        self.passthrough_transport = passthrough_transport or httpx.AsyncHTTPTransport()
        self.target_hosts = target_hosts

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        active_session = self.session or get_active_session()
        url_str = str(request.url)
        if active_session is None or not _should_intercept_url(url_str, self.target_hosts):
            return await self.passthrough_transport.handle_async_request(request)

        step_index = active_session.allocate_step_index()
        req_headers = dict(request.headers.items())
        req_body = _decode_body(await request.aread())

        if active_session.is_replay_step(step_index):
            match = _match_http_step(
                active_session, step_index, request.method, url_str, req_headers, req_body
            )
            active_session.mark_replayed(
                matched_step=match.step, step_index=step_index, drift_diff=match.drift_diff
            )
            return _build_replay_httpx_response(request, match.step, is_async=True)

        t0 = time.perf_counter()
        response = await self.passthrough_transport.handle_async_request(request)
        resp_bytes = await response.aread()
        latency_ms = (time.perf_counter() - t0) * 1000.0
        resp_headers = dict(response.headers.items())

        step = _finalize_recorded_http_step(
            active_session,
            step_index,
            request.method,
            url_str,
            req_headers,
            req_body,
            response.status_code,
            resp_headers,
            resp_bytes,
            latency_ms,
        )

        clean_headers = {
            k: v
            for k, v in resp_headers.items()
            if k.lower() not in {"content-length", "content-encoding", "transfer-encoding"}
        }
        if step.is_streaming and step.sse_chunks:
            return httpx.Response(
                status_code=response.status_code,
                headers=clean_headers,
                stream=_AsyncReplayByteStream([c.encode("utf-8") for c in step.sse_chunks]),
                request=request,
            )
        return httpx.Response(
            status_code=response.status_code,
            headers=clean_headers,
            content=resp_bytes,
            request=request,
        )


class AgentVCRRequestsAdapter(requests.adapters.HTTPAdapter):
    """Requests HTTPAdapter that intercepts requests.Session calls for AgentVCR."""

    def __init__(
        self,
        session: ActiveVCRSession | None = None,
        target_hosts: list[str] | None = None,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        self.vcr_session = session
        self.target_hosts = target_hosts
        super().__init__(*args, **kwargs)

    def send(
        self,
        request: requests.PreparedRequest,
        stream: bool = False,
        timeout: Any = None,
        verify: Any = True,
        cert: Any = None,
        proxies: Any = None,
    ) -> requests.Response:
        active_session = self.vcr_session or get_active_session()
        url_str = request.url or ""
        if active_session is None or not _should_intercept_url(url_str, self.target_hosts):
            return super().send(
                request,
                stream=stream,
                timeout=timeout,
                verify=verify,
                cert=cert,
                proxies=proxies,
            )

        step_index = active_session.allocate_step_index()
        req_headers = {str(k): str(v) for k, v in request.headers.items()}
        raw_body = request.body
        if isinstance(raw_body, str):
            raw_bytes = raw_body.encode("utf-8")
        elif isinstance(raw_body, bytes):
            raw_bytes = raw_body
        else:
            raw_bytes = b""
        req_body = _decode_body(raw_bytes)
        method = request.method or "GET"

        if active_session.is_replay_step(step_index):
            match = _match_http_step(
                active_session, step_index, method, url_str, req_headers, req_body
            )
            active_session.mark_replayed(
                matched_step=match.step, step_index=step_index, drift_diff=match.drift_diff
            )
            resp = requests.Response()
            resp.status_code = match.step.response_status or 200
            resp.url = url_str
            resp.request = request
            resp.headers.update(match.step.response_headers)
            resp.headers["X-AgentVCR-Replayed"] = "true"
            resp._content = _encode_body(match.step.response_body)
            return resp

        t0 = time.perf_counter()
        real_resp = super().send(
            request,
            stream=stream,
            timeout=timeout,
            verify=verify,
            cert=cert,
            proxies=proxies,
        )
        latency_ms = (time.perf_counter() - t0) * 1000.0
        _finalize_recorded_http_step(
            active_session,
            step_index,
            method,
            url_str,
            req_headers,
            req_body,
            real_resp.status_code,
            dict(real_resp.headers.items()),
            real_resp.content,
            latency_ms,
        )
        return real_resp
