"""Tests for requests.Session adapter record, offline replay, and header redaction."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import requests

from agentvcr import AgentVCR


def test_requests_session_record_replay_and_redaction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "requests_vcr.db"
    vcr = AgentVCR(db_path=db_path)

    def fake_super_send(self: requests.adapters.HTTPAdapter, request: requests.PreparedRequest, **kwargs):
        resp = requests.Response()
        resp.status_code = 200
        resp.url = request.url or ""
        resp._content = b'{"ok": "from-requests", "email": "bob@example.com"}'
        resp.headers["Content-Type"] = "application/json"
        return resp

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", fake_super_send)

    with vcr.record("req-run") as rec_sess:
        sess = requests.Session()
        r1 = sess.post(
            "https://example.com/api",
            headers={"Authorization": "Bearer sk-proj-secretkey1234567890"},
            json={"q": "hello"},
        )
        assert r1.json()["ok"] == "from-requests"

    assert rec_sess.redaction_count >= 2
    _, steps = vcr.store.get_trace("req-run")
    blob = json.dumps([s.model_dump(mode="json") for s in steps])
    assert "sk-proj-secretkey1234567890" not in blob
    assert "bob@example.com" not in blob

    def fail_send(self: requests.adapters.HTTPAdapter, request: requests.PreparedRequest, **kwargs):
        raise AssertionError("Network must not be called during replay")

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", fail_send)
    with vcr.replay("req-run"):
        sess2 = requests.Session()
        r2 = sess2.post(
            "https://example.com/api",
            headers={"Authorization": "Bearer sk-proj-differentkey00000000"},
            json={"q": "hello"},
        )
        assert r2.headers["X-AgentVCR-Replayed"] == "true"
        assert r2.json()["ok"] == "from-requests"
    vcr.close()
