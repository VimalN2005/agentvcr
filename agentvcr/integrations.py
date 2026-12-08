"""Framework integration helpers for wrapping tool registries and callback lifecycles."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from agentvcr.session import get_active_session
from agentvcr.tools import tool


def wrap_tool_registry(
    tools: dict[str, Callable[..., Any]],
    *,
    side_effect_tools: Iterable[str] = (),
) -> dict[str, Callable[..., Any]]:
    """
    Wrap a mapping of `{name: callable}` with AgentVCR's `@tool` guard without
    modifying the original function definitions.
    """
    side_effect_set = set(side_effect_tools)
    return {
        name: tool(name=name, side_effect=(name in side_effect_set))(fn)
        for name, fn in tools.items()
    }


class AgentVCRCallbackHandler:
    """
    Lightweight framework-agnostic callback handler (compatible with LangChain/LangGraph-style
    lifecycle hooks) that records state checkpoints inside an active AgentVCR session.
    """

    def __init__(self, prefix: str = "cb") -> None:
        self.prefix = prefix
        self.events: list[str] = []

    def on_chain_start(self, name: str, inputs: dict[str, Any]) -> None:
        self.events.append(f"chain_start:{name}")
        sess = get_active_session()
        if sess is not None:
            sess.checkpoint(f"{self.prefix}.chain_start.{name}", inputs)

    def on_chain_end(self, name: str, outputs: dict[str, Any]) -> None:
        self.events.append(f"chain_end:{name}")
        sess = get_active_session()
        if sess is not None:
            sess.checkpoint(f"{self.prefix}.chain_end.{name}", outputs)

    def on_tool_error(self, name: str, error: Exception) -> None:
        self.events.append(f"tool_error:{name}:{type(error).__name__}")
        sess = get_active_session()
        if sess is not None:
            sess.checkpoint(
                f"{self.prefix}.tool_error.{name}",
                {"error_type": type(error).__name__, "message": str(error)},
            )
