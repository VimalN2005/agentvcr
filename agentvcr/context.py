"""AgentVCR high-level context managers and HTTPX patching engine."""

from __future__ import annotations

import functools
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import httpx
import requests

from agentvcr.models import MatchMode, RedactionConfig, TraceMetadata, VCRMode
from agentvcr.otel import start_vcr_span
from agentvcr.redactor import SecretRedactor
from agentvcr.session import _ACTIVE_SESSION, ActiveVCRSession
from agentvcr.storage import TraceStore
from agentvcr.transport import (
    AgentVCRRequestsAdapter,
    AgentVCRTransport,
    AsyncAgentVCRTransport,
)

_PATCH_LOCK = threading.RLock()
_PATCH_REFCOUNT = 0
_ORIG_HTTPX_INIT: Any = None
_ORIG_HTTPX_ASYNC_INIT: Any = None
_ORIG_HTTPX_SEND: Any = None
_ORIG_HTTPX_ASYNC_SEND: Any = None
_ORIG_REQUESTS_INIT: Any = None


def _install_httpx_patches(target_hosts: list[str] | None) -> None:
    global _PATCH_REFCOUNT
    global _ORIG_HTTPX_INIT, _ORIG_HTTPX_ASYNC_INIT
    global _ORIG_HTTPX_SEND, _ORIG_HTTPX_ASYNC_SEND
    global _ORIG_REQUESTS_INIT

    with _PATCH_LOCK:
        _PATCH_REFCOUNT += 1
        if _PATCH_REFCOUNT > 1:
            return

        _ORIG_HTTPX_INIT = httpx.Client.__init__
        _ORIG_HTTPX_ASYNC_INIT = httpx.AsyncClient.__init__
        _ORIG_HTTPX_SEND = httpx.Client.send
        _ORIG_HTTPX_ASYNC_SEND = httpx.AsyncClient.send
        _ORIG_REQUESTS_INIT = requests.Session.__init__

        @functools.wraps(_ORIG_HTTPX_INIT)
        def patched_httpx_init(self: httpx.Client, *args: Any, **kwargs: Any) -> None:
            passed_transport = kwargs.get("transport")
            if not isinstance(passed_transport, AgentVCRTransport):
                kwargs["transport"] = AgentVCRTransport(
                    session=None,
                    passthrough_transport=passed_transport,
                    target_hosts=target_hosts,
                )
            _ORIG_HTTPX_INIT(self, *args, **kwargs)

        @functools.wraps(_ORIG_HTTPX_ASYNC_INIT)
        def patched_httpx_async_init(self: httpx.AsyncClient, *args: Any, **kwargs: Any) -> None:
            passed_transport = kwargs.get("transport")
            if not isinstance(passed_transport, AsyncAgentVCRTransport):
                kwargs["transport"] = AsyncAgentVCRTransport(
                    session=None,
                    passthrough_transport=passed_transport,
                    target_hosts=target_hosts,
                )
            _ORIG_HTTPX_ASYNC_INIT(self, *args, **kwargs)

        @functools.wraps(_ORIG_HTTPX_SEND)
        def patched_httpx_send(
            self: httpx.Client, request: httpx.Request, *args: Any, **kwargs: Any
        ) -> httpx.Response:
            if not isinstance(self._transport, AgentVCRTransport):
                self._transport = AgentVCRTransport(
                    session=None,
                    passthrough_transport=self._transport,
                    target_hosts=target_hosts,
                )
            return _ORIG_HTTPX_SEND(self, request, *args, **kwargs)

        @functools.wraps(_ORIG_HTTPX_ASYNC_SEND)
        async def patched_httpx_async_send(
            self: httpx.AsyncClient, request: httpx.Request, *args: Any, **kwargs: Any
        ) -> httpx.Response:
            if not isinstance(self._transport, AsyncAgentVCRTransport):
                self._transport = AsyncAgentVCRTransport(
                    session=None,
                    passthrough_transport=self._transport,
                    target_hosts=target_hosts,
                )
            return await _ORIG_HTTPX_ASYNC_SEND(self, request, *args, **kwargs)

        @functools.wraps(_ORIG_REQUESTS_INIT)
        def patched_requests_init(self: requests.Session, *args: Any, **kwargs: Any) -> None:
            _ORIG_REQUESTS_INIT(self, *args, **kwargs)
            adapter = AgentVCRRequestsAdapter(session=None, target_hosts=target_hosts)
            self.mount("https://", adapter)
            self.mount("http://", adapter)

        httpx.Client.__init__ = patched_httpx_init  # type: ignore[method-assign]
        httpx.AsyncClient.__init__ = patched_httpx_async_init  # type: ignore[method-assign]
        httpx.Client.send = patched_httpx_send  # type: ignore[method-assign]
        httpx.AsyncClient.send = patched_httpx_async_send  # type: ignore[method-assign]
        requests.Session.__init__ = patched_requests_init  # type: ignore[method-assign]


def _uninstall_httpx_patches() -> None:
    global _PATCH_REFCOUNT
    with _PATCH_LOCK:
        _PATCH_REFCOUNT = max(0, _PATCH_REFCOUNT - 1)
        if _PATCH_REFCOUNT > 0:
            return
        if _ORIG_HTTPX_INIT is not None:
            httpx.Client.__init__ = _ORIG_HTTPX_INIT  # type: ignore[method-assign]
        if _ORIG_HTTPX_ASYNC_INIT is not None:
            httpx.AsyncClient.__init__ = _ORIG_HTTPX_ASYNC_INIT  # type: ignore[method-assign]
        if _ORIG_HTTPX_SEND is not None:
            httpx.Client.send = _ORIG_HTTPX_SEND  # type: ignore[method-assign]
        if _ORIG_HTTPX_ASYNC_SEND is not None:
            httpx.AsyncClient.send = _ORIG_HTTPX_ASYNC_SEND  # type: ignore[method-assign]
        if _ORIG_REQUESTS_INIT is not None:
            requests.Session.__init__ = _ORIG_REQUESTS_INIT  # type: ignore[method-assign]


class AgentVCR:
    """Main entry point for deterministic recording and replaying of AI agent runs."""

    def __init__(
        self,
        db_path: str | Path = ".agentvcr/traces.db",
        *,
        redaction: RedactionConfig | None = None,
        target_hosts: list[str] | None = None,
        block_unrecorded_side_effects: bool = True,
    ) -> None:
        self.store = TraceStore(db_path=db_path)
        self.redactor = SecretRedactor(redaction)
        self.target_hosts = target_hosts
        self.block_unrecorded_side_effects = block_unrecorded_side_effects

    def close(self) -> None:
        self.store.close()

    @contextmanager
    def record(
        self,
        name: str,
        *,
        agent_name: str = "default",
        tags: dict[str, str] | None = None,
        patch_http: bool = True,
    ) -> Iterator[ActiveVCRSession]:
        """Record all outbound LLM HTTP calls and @tool invocations into SQLite."""
        meta = self.store.create_trace(
            TraceMetadata(
                name=name,
                agent_name=agent_name,
                tags=tags or {},
            )
        )
        session = ActiveVCRSession(
            mode=VCRMode.RECORD,
            store=self.store,
            trace_meta=meta,
            redactor=self.redactor,
            block_unrecorded_side_effects=self.block_unrecorded_side_effects,
        )
        token = _ACTIVE_SESSION.set(session)
        if patch_http:
            _install_httpx_patches(self.target_hosts)
        try:
            with start_vcr_span(
                "agentvcr.session",
                {
                    "agentvcr.mode": "record",
                    "agentvcr.trace_id": meta.trace_id,
                    "agentvcr.trace_name": meta.name,
                },
            ):
                yield session
        finally:
            if patch_http:
                _uninstall_httpx_patches()
            _ACTIVE_SESSION.reset(token)

    @contextmanager
    def fork(
        self,
        trace_id_or_name: str,
        *,
        from_step: int,
        new_name: str | None = None,
        match_mode: MatchMode | str = MatchMode.HYBRID,
        min_similarity: float = 0.72,
        patch_http: bool = True,
    ) -> Iterator[ActiveVCRSession]:
        """
        Time-Travel Fork: replay steps [0, from_step) in milliseconds, then switch to live
        execution + recording from `from_step` onward into a new forked trace.
        """
        if from_step < 0:
            raise ValueError("from_step must be >= 0")

        mode_enum = match_mode if isinstance(match_mode, MatchMode) else MatchMode(match_mode)
        parent_meta, steps = self.store.get_trace(trace_id_or_name)
        forked_meta = self.store.create_trace(
            TraceMetadata(
                name=new_name or f"{parent_meta.name}@fork-{from_step}",
                agent_name=parent_meta.agent_name,
                parent_trace_id=parent_meta.trace_id,
                fork_step=from_step,
                tags={**parent_meta.tags, "forked_from": parent_meta.trace_id},
            )
        )
        session = ActiveVCRSession(
            mode=VCRMode.FORK,
            store=self.store,
            trace_meta=forked_meta,
            redactor=self.redactor,
            match_mode=mode_enum,
            min_similarity=min_similarity,
            recorded_steps=steps,
            fork_step=from_step,
            block_unrecorded_side_effects=self.block_unrecorded_side_effects,
        )
        token = _ACTIVE_SESSION.set(session)
        if patch_http:
            _install_httpx_patches(self.target_hosts)
        try:
            with start_vcr_span(
                "agentvcr.session",
                {
                    "agentvcr.mode": "record",
                    "agentvcr.trace_id": meta.trace_id,
                    "agentvcr.trace_name": meta.name,
                },
            ):
                yield session
        finally:
            if patch_http:
                _uninstall_httpx_patches()
            _ACTIVE_SESSION.reset(token)

    @contextmanager
    def replay(
        self,
        trace_id_or_name: str,
        *,
        match_mode: MatchMode | str = MatchMode.STRICT,
        min_similarity: float = 0.72,
        patch_http: bool = True,
    ) -> Iterator[ActiveVCRSession]:
        """Deterministically replay a recorded trace at $0 API cost with side-effect protection."""
        mode_enum = match_mode if isinstance(match_mode, MatchMode) else MatchMode(match_mode)
        meta, steps = self.store.get_trace(trace_id_or_name)
        session = ActiveVCRSession(
            mode=VCRMode.REPLAY,
            store=self.store,
            trace_meta=meta,
            redactor=self.redactor,
            match_mode=mode_enum,
            min_similarity=min_similarity,
            recorded_steps=steps,
            block_unrecorded_side_effects=self.block_unrecorded_side_effects,
        )
        token = _ACTIVE_SESSION.set(session)
        if patch_http:
            _install_httpx_patches(self.target_hosts)
        try:
            with start_vcr_span(
                "agentvcr.session",
                {
                    "agentvcr.mode": "record",
                    "agentvcr.trace_id": meta.trace_id,
                    "agentvcr.trace_name": meta.name,
                },
            ):
                yield session
        finally:
            if patch_http:
                _uninstall_httpx_patches()
            _ACTIVE_SESSION.reset(token)

    @contextmanager
    def fork(
        self,
        trace_id_or_name: str,
        *,
        from_step: int,
        new_name: str | None = None,
        match_mode: MatchMode | str = MatchMode.HYBRID,
        min_similarity: float = 0.72,
        patch_http: bool = True,
    ) -> Iterator[ActiveVCRSession]:
        """
        Time-Travel Fork: replay steps [0, from_step) in milliseconds, then switch to live
        execution + recording from `from_step` onward into a new forked trace.
        """
        if from_step < 0:
            raise ValueError("from_step must be >= 0")

        mode_enum = match_mode if isinstance(match_mode, MatchMode) else MatchMode(match_mode)
        parent_meta, steps = self.store.get_trace(trace_id_or_name)
        forked_meta = self.store.create_trace(
            TraceMetadata(
                name=new_name or f"{parent_meta.name}@fork-{from_step}",
                agent_name=parent_meta.agent_name,
                parent_trace_id=parent_meta.trace_id,
                fork_step=from_step,
                tags={**parent_meta.tags, "forked_from": parent_meta.trace_id},
            )
        )
        session = ActiveVCRSession(
            mode=VCRMode.FORK,
            store=self.store,
            trace_meta=forked_meta,
            redactor=self.redactor,
            match_mode=mode_enum,
            min_similarity=min_similarity,
            recorded_steps=steps,
            fork_step=from_step,
            block_unrecorded_side_effects=self.block_unrecorded_side_effects,
        )
        token = _ACTIVE_SESSION.set(session)
        if patch_http:
            _install_httpx_patches(self.target_hosts)
        try:
            with start_vcr_span(
                "agentvcr.session",
                {
                    "agentvcr.mode": "record",
                    "agentvcr.trace_id": meta.trace_id,
                    "agentvcr.trace_name": meta.name,
                },
            ):
                yield session
        finally:
            if patch_http:
                _uninstall_httpx_patches()
            _ACTIVE_SESSION.reset(token)
