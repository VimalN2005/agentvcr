"""Days 16-18 Demo: Determinism Freezing, Tool Registry Wrapping, Polyglot Proxy & Batch Audit."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import httpx

from agentvcr import (
    AgentVCR,
    AgentVCRCallbackHandler,
    MatchMode,
    ReplayProxyEngine,
    audit_all_traces,
    freeze_determinism,
    wrap_tool_registry,
)


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "d16_18.db"
        vcr = AgentVCR(db_path=db_path)

        def lookup(item: str) -> dict[str, str]:
            return {"item": item, "status": "in_stock"}

        def dispatch_order(order_id: str) -> dict[str, str]:
            return {"order_id": order_id, "dispatched": "yes"}

        tools = wrap_tool_registry(
            {"lookup": lookup, "dispatch_order": dispatch_order},
            side_effect_tools=["dispatch_order"],
        )
        cb = AgentVCRCallbackHandler(prefix="workflow")

        def mock_llm(req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"model": "gpt-4o", "choices": [{"message": {"content": "ready"}}]})

        with freeze_determinism(seed=7, start_iso="2026-06-01T09:00:00+00:00") as (clock, uuids):
            run_uid = str(uuids.next_uuid())
            ts = clock.now().isoformat()
            with vcr.record("polyglot-order", agent_name="fulfillment"):
                cb.on_chain_start("fulfill", {"run_id": run_uid, "ts": ts})
                with httpx.Client(transport=httpx.MockTransport(mock_llm)) as c:
                    c.post(
                        "https://api.openai.com/v1/chat/completions",
                        json={"model": "gpt-4o", "messages": [{"role": "user", "content": f"check {run_uid}"}]},
                    )
                tools["lookup"]("sku-9")
                tools["dispatch_order"]("ord-9")
                cb.on_chain_end("fulfill", {"done": True})

        audit = audit_all_traces(vcr.store)
        vcr.close()

        proxy = ReplayProxyEngine(db_path, "polyglot-order", match_mode=MatchMode.STRICT)
        try:
            with freeze_determinism(seed=7, start_iso="2026-06-01T09:00:00+00:00") as (_, uuids2):
                replay_uid = str(uuids2.next_uuid())
                status, headers, body = proxy.handle(
                    method="POST",
                    path="/v1/chat/completions",
                    headers={},
                    body={"model": "gpt-4o", "messages": [{"role": "user", "content": f"check {replay_uid}"}]},
                )
        finally:
            proxy.close()

        print(
            json.dumps(
                {
                    "audit_passed": audit.all_passed,
                    "proxy_status": status,
                    "proxy_replayed": headers["X-AgentVCR-Replayed"],
                    "proxy_reply": body["choices"][0]["message"]["content"],
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
