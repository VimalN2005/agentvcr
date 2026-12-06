"""Deterministic @tool decorator & destructive side-effect guard for AgentVCR."""

from __future__ import annotations

import builtins
import functools
import inspect
import time
from collections.abc import Callable
from typing import Any, TypeVar, overload

from agentvcr.exceptions import SideEffectBlockedError, StepReplayMissError
from agentvcr.hashing import canonicalize_tool_call, match_recorded_step
from agentvcr.models import EventType, RecordedStep
from agentvcr.otel import start_vcr_span
from agentvcr.serializer import safe_serialize
from agentvcr.session import ActiveVCRSession, get_active_session

F = TypeVar("F", bound=Callable[..., Any])


def _reconstruct_recorded_exception(tool_name: str, tool_error: dict[str, str]) -> Exception:
    exc_type_name = tool_error.get("type", "RuntimeError")
    exc_msg = tool_error.get("message", "")
    exc_cls = getattr(builtins, exc_type_name, None)
    if isinstance(exc_cls, type) and issubclass(exc_cls, Exception):
        return exc_cls(exc_msg)
    return RuntimeError(f"[Replayed {tool_name} -> {exc_type_name}] {exc_msg}")


def _prepare_tool_inputs(
    session: ActiveVCRSession,
    tool_name: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
) -> tuple[list[Any], dict[str, Any], str, str, list[str], int]:
    safe_args, w1 = safe_serialize(list(args))
    safe_kwargs, w2 = safe_serialize(kwargs)
    clean_args, r1 = session.redactor.redact_value(safe_args)
    clean_kwargs, r2 = session.redactor.redact_value(safe_kwargs)
    canonical_text, req_hash = canonicalize_tool_call(tool_name, clean_args, clean_kwargs)
    return clean_args, clean_kwargs, canonical_text, req_hash, w1 + w2, r1 + r2


def _replay_tool_step(
    session: ActiveVCRSession,
    step_index: int,
    tool_name: str,
    side_effect: bool,
    req_hash: str,
    canonical_text: str,
) -> Any:
    with start_vcr_span(
        "agentvcr.tool_call",
        {
            "agentvcr.mode": session.mode.value,
            "agentvcr.trace_id": session.trace_meta.trace_id,
            "agentvcr.step_index": step_index,
            "agentvcr.tool_name": tool_name,
            "agentvcr.side_effect": side_effect,
            "agentvcr.cache_hit": True,
        },
    ) as span:
        try:
            match = match_recorded_step(
                all_steps=session.recorded_steps,
                consumed_indices=session.consumed_indices,
                step_index=step_index,
                event_type=EventType.TOOL_CALL.value,
                actual_hash=req_hash,
                actual_canonical=canonical_text,
                match_mode=session.match_mode,
                min_similarity=session.min_similarity,
                endpoint_or_tool=tool_name,
            )
        except StepReplayMissError as exc:
            if side_effect and session.block_unrecorded_side_effects:
                raise SideEffectBlockedError(
                    f"Blocked destructive side-effect tool '{tool_name}' at step {step_index} "
                    f"because no matching recorded step exists during replay.\n{exc}"
                ) from exc
            raise

        span.set_attribute("agentvcr.match_strategy", match.strategy)
        span.set_attribute("agentvcr.similarity", match.similarity_score)
        session.mark_replayed(
            matched_step=match.step, step_index=step_index, drift_diff=match.drift_diff
        )
        effective_step = session.apply_replay_mutators(match.step, step_index)
        if effective_step.tool_error is not None:
            raise _reconstruct_recorded_exception(tool_name, effective_step.tool_error)
        return effective_step.tool_result


def _record_tool_outcome(
    session: ActiveVCRSession,
    step_index: int,
    tool_name: str,
    side_effect: bool,
    clean_args: list[Any],
    clean_kwargs: dict[str, Any],
    canonical_text: str,
    req_hash: str,
    input_warnings: list[str],
    input_redactions: int,
    result: Any,
    error: Exception | None,
    latency_ms: float,
) -> None:
    if error is not None:
        err_msg, r_err = session.redactor.redact_string(str(error))
        tool_error = {"type": type(error).__name__, "message": err_msg}
        clean_result = None
        w_res: list[str] = []
        r_res = r_err
    else:
        safe_result, w_res = safe_serialize(result)
        clean_result, r_res = session.redactor.redact_value(safe_result)
        tool_error = None

    step = RecordedStep(
        step_index=step_index,
        event_type=EventType.TOOL_CALL,
        request_hash=req_hash,
        canonical_text=canonical_text,
        tool_name=tool_name,
        tool_args=clean_args,
        tool_kwargs=clean_kwargs,
        tool_result=clean_result,
        tool_error=tool_error,
        side_effect=side_effect,
        agent_role=session.current_agent_role,
        parent_step_id=session.current_parent_step_id,
        latency_ms=round(latency_ms, 3),
        redaction_count=input_redactions + r_res,
        serialization_warnings=input_warnings + w_res,
    )
    session.record_live_step(step)


@overload
def tool(func: F) -> F: ...


@overload
def tool(
    *,
    name: str | None = None,
    side_effect: bool = False,
) -> Callable[[F], F]: ...


def tool(
    func: F | None = None,
    *,
    name: str | None = None,
    side_effect: bool = False,
) -> F | Callable[[F], F]:
    """
    Decorator for sync or async agent tools enabling deterministic record & replay.

    When `side_effect=True` (e.g. `send_email`, `charge_stripe`, `delete_db_row`),
    the underlying function is NEVER executed during replay.
    """

    def decorator(fn: F) -> F:
        tool_name = name or fn.__name__

        if inspect.iscoroutinefunction(fn):

            @functools.wraps(fn)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                session = get_active_session()
                if session is None:
                    return await fn(*args, **kwargs)

                step_index = session.allocate_step_index()
                clean_args, clean_kwargs, canonical_text, req_hash, w_in, r_in = (
                    _prepare_tool_inputs(session, tool_name, args, kwargs)
                )

                if session.is_replay_step(step_index):
                    return _replay_tool_step(
                        session, step_index, tool_name, side_effect, req_hash, canonical_text
                    )

                with start_vcr_span(
                    "agentvcr.tool_call",
                    {
                        "agentvcr.mode": session.mode.value,
                        "agentvcr.trace_id": session.trace_meta.trace_id,
                        "agentvcr.step_index": step_index,
                        "agentvcr.tool_name": tool_name,
                        "agentvcr.side_effect": side_effect,
                        "agentvcr.cache_hit": False,
                    },
                ):
                    t0 = time.perf_counter()
                    try:
                        res = await fn(*args, **kwargs)
                        latency_ms = (time.perf_counter() - t0) * 1000.0
                        _record_tool_outcome(
                            session,
                            step_index,
                            tool_name,
                            side_effect,
                            clean_args,
                            clean_kwargs,
                            canonical_text,
                            req_hash,
                            w_in,
                            r_in,
                            res,
                            None,
                            latency_ms,
                        )
                        return res
                    except Exception as exc:
                        latency_ms = (time.perf_counter() - t0) * 1000.0
                        _record_tool_outcome(
                            session,
                            step_index,
                            tool_name,
                            side_effect,
                            clean_args,
                            clean_kwargs,
                            canonical_text,
                            req_hash,
                            w_in,
                            r_in,
                            None,
                            exc,
                            latency_ms,
                        )
                        raise

            return async_wrapper  # type: ignore[return-value]

        @functools.wraps(fn)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            session = get_active_session()
            if session is None:
                return fn(*args, **kwargs)

            step_index = session.allocate_step_index()
            clean_args, clean_kwargs, canonical_text, req_hash, w_in, r_in = (
                _prepare_tool_inputs(session, tool_name, args, kwargs)
            )

            if session.is_replay_step(step_index):
                return _replay_tool_step(
                    session, step_index, tool_name, side_effect, req_hash, canonical_text
                )

            with start_vcr_span(
                "agentvcr.tool_call",
                {
                    "agentvcr.mode": session.mode.value,
                    "agentvcr.trace_id": session.trace_meta.trace_id,
                    "agentvcr.step_index": step_index,
                    "agentvcr.tool_name": tool_name,
                    "agentvcr.side_effect": side_effect,
                    "agentvcr.cache_hit": False,
                },
            ):
                t0 = time.perf_counter()
                try:
                    res = fn(*args, **kwargs)
                    latency_ms = (time.perf_counter() - t0) * 1000.0
                    _record_tool_outcome(
                        session,
                        step_index,
                        tool_name,
                        side_effect,
                        clean_args,
                        clean_kwargs,
                        canonical_text,
                        req_hash,
                        w_in,
                        r_in,
                        res,
                        None,
                        latency_ms,
                    )
                    return res
                except Exception as exc:
                    latency_ms = (time.perf_counter() - t0) * 1000.0
                    _record_tool_outcome(
                        session,
                        step_index,
                        tool_name,
                        side_effect,
                        clean_args,
                        clean_kwargs,
                        canonical_text,
                        req_hash,
                        w_in,
                        r_in,
                        None,
                        exc,
                        latency_ms,
                    )
                    raise

        return sync_wrapper  # type: ignore[return-value]

    if func is not None:
        return decorator(func)
    return decorator
