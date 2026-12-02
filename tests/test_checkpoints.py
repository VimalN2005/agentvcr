"""Tests for agent state checkpoints across record, replay, and time-travel fork."""

from __future__ import annotations

from pathlib import Path

import pytest

from agentvcr import AgentVCR, MatchMode, PromptDriftError


def test_checkpoint_record_replay_and_drift_detection(tmp_path: Path) -> None:
    db_path = tmp_path / "ckpt.db"
    vcr = AgentVCR(db_path=db_path)

    with vcr.record("ckpt-run"):
        from agentvcr import get_active_session

        sess = get_active_session()
        assert sess is not None
        out = sess.checkpoint("planner_state", {"step": 1, "api_key": "sk-proj-secret1234567890"})
        assert out["api_key"] == "[REDACTED:KEY:API_KEY]"

    with vcr.replay("ckpt-run", match_mode=MatchMode.STRICT):
        sess = get_active_session()
        assert sess is not None
        replayed = sess.checkpoint("planner_state", {"step": 1, "api_key": "sk-proj-secret1234567890"})
        assert replayed["step"] == 1

    with pytest.raises(PromptDriftError):
        with vcr.replay("ckpt-run", match_mode=MatchMode.STRICT):
            sess = get_active_session()
            assert sess is not None
            sess.checkpoint("planner_state", {"step": 2, "api_key": "sk-proj-secret1234567890"})

    vcr.close()
