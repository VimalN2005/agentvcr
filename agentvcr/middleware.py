"""SDK client wrappers and RetryLab-inspired deterministic chaos injection during replay."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import httpx

from agentvcr.transport import AgentVCRTransport, AsyncAgentVCRTransport


@dataclass
class ReplayFaultRule:
    """Inject a simulated HTTP fault at a specific replay step (RetryLab synergy)."""

    step_index: int
    status_code: int = 429
    body: dict[str, Any] = field(
        default_factory=lambda: {"error": {"type": "rate_limit_exceeded", "message": "Simulated 429"}}
    )
    headers: dict[str, str] = field(default_factory=lambda: {"Retry-After": "1"})
    times: int = 1
    _triggered: int = 0

    def should_trigger(self, current_step: int) -> bool:
        if current_step != self.step_index:
            return False
        if self._triggered >= self.times:
            return False
        self._triggered += 1
        return True


class ChaosReplayTransport(httpx.BaseTransport):
    """
    Wraps AgentVCRTransport to inject deterministic faults at specific steps during replay,
    bridging RetryLab chaos testing with AgentVCR deterministic trace playback.
    """

    def __init__(
        self,
        inner: AgentVCRTransport | None = None,
        faults: list[ReplayFaultRule] | None = None,
    ) -> None:
        self.inner = inner or AgentVCRTransport()
        self.faults = faults or []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        from agentvcr.session import get_active_session

        session = get_active_session()
        if session is not None and session.is_replay_mode():
            # Peek current step index before delegating
            next_idx = session._next_step_index
            for rule in self.faults:
                if rule.should_trigger(next_idx):
                    return httpx.Response(
                        status_code=rule.status_code,
                        headers={"Content-Type": "application/json", "X-AgentVCR-Chaos": "true", **rule.headers},
                        json=rule.body,
                        request=request,
                    )
        return self.inner.handle_request(request)


class AsyncChaosReplayTransport(httpx.AsyncBaseTransport):
    """Async counterpart of ChaosReplayTransport for async agent retry-resilience testing."""

    def __init__(
        self,
        inner: AsyncAgentVCRTransport | None = None,
        faults: list[ReplayFaultRule] | None = None,
    ) -> None:
        self.inner = inner or AsyncAgentVCRTransport()
        self.faults = faults or []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        from agentvcr.session import get_active_session

        session = get_active_session()
        if session is not None and session.is_replay_mode():
            next_idx = session._next_step_index
            for rule in self.faults:
                if rule.should_trigger(next_idx):
                    return httpx.Response(
                        status_code=rule.status_code,
                        headers={"Content-Type": "application/json", "X-AgentVCR-Chaos": "true", **rule.headers},
                        json=rule.body,
                        request=request,
                    )
        return await self.inner.handle_async_request(request)


def wrap_httpx_client(client: httpx.Client, *, target_hosts: list[str] | None = None) -> httpx.Client:
    """Attach AgentVCRTransport to an existing httpx.Client or SDK internal HTTP client."""
    if not isinstance(client._transport, AgentVCRTransport):
        client._transport = AgentVCRTransport(
            session=None,
            passthrough_transport=client._transport,
            target_hosts=target_hosts,
        )
    return client


def wrap_async_httpx_client(
    client: httpx.AsyncClient, *, target_hosts: list[str] | None = None
) -> httpx.AsyncClient:
    """Attach AsyncAgentVCRTransport to an existing httpx.AsyncClient."""
    if not isinstance(client._transport, AsyncAgentVCRTransport):
        client._transport = AsyncAgentVCRTransport(
            session=None,
            passthrough_transport=client._transport,
            target_hosts=target_hosts,
        )
    return client


def patch_sdk_client(sdk_client: Any, *, target_hosts: list[str] | None = None) -> Any:
    """
    Attach AgentVCR transport to OpenAI/Anthropic-style SDK clients that expose `_client`
    (an `httpx.Client` or `httpx.AsyncClient`).
    """
    inner = getattr(sdk_client, "_client", None)
    if isinstance(inner, httpx.Client):
        wrap_httpx_client(inner, target_hosts=target_hosts)
    elif isinstance(inner, httpx.AsyncClient):
        wrap_async_httpx_client(inner, target_hosts=target_hosts)
    elif isinstance(sdk_client, httpx.Client):
        wrap_httpx_client(sdk_client, target_hosts=target_hosts)
    elif isinstance(sdk_client, httpx.AsyncClient):
        wrap_async_httpx_client(sdk_client, target_hosts=target_hosts)
    else:
        raise TypeError(
            f"Unsupported SDK client type {type(sdk_client).__name__}; expected httpx client or wrapper with ._client"
        )
    return sdk_client
