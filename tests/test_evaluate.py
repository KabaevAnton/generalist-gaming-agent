import json
from pathlib import Path

from gga_agent.evaluate import latency_summary, summarize_episode


def test_latency_summary() -> None:
    assert latency_summary([]) is None
    assert latency_summary([0.3]) == {"p50": 0.3, "p95": 0.3, "max": 0.3}
    result = latency_summary([float(i) for i in range(1, 21)])
    assert result == {"p50": 10.5, "p95": 19.0, "max": 20.0}


def test_unavailable_score_is_not_zero(tmp_path: Path) -> None:
    episode = tmp_path / "episode.json"
    episode.write_text(json.dumps({"game": "off_line", "status": "ok", "score": None}))
    (tmp_path / "steps.jsonl").write_text(
        json.dumps(
            {"ok": True, "reply_s": 0.01, "wall_latency_s": 0.02, "latency_frames": 4}
        )
        + "\n"
        + json.dumps(
            {
                "ok": False,
                "reply_s": 0.03,
                "wall_latency_s": None,
                "latency_frames": None,
            }
        )
        + "\n"
    )
    result = summarize_episode(episode)
    assert result["score"] is None
    assert result["score_available"] is False
    assert result["steps"] == 2
    assert result["action_errors"] == 1
    assert result["reply_latency_s"]["p50"] == 0.02
    assert result["wall_latency_s"]["p95"] == 0.02
    assert result["artifact_dir"] == str(tmp_path)


def test_episode_end_is_not_an_action_error(tmp_path: Path) -> None:
    episode = tmp_path / "episode.json"
    first_attempt = {"status": "error", "artifacts": "off_line.crash1", "score": None}
    episode.write_text(
        json.dumps({"game": "off_line", "status": "ok", "first_attempt": first_attempt})
    )
    (tmp_path / "steps.jsonl").write_text(
        json.dumps({"ok": False, "error": "episode is stopped", "reply_s": 0.01})
    )
    result = summarize_episode(episode)
    assert result["action_errors"] == 0
    assert result["first_attempt"] == first_attempt


def test_measured_zero_score_is_preserved(tmp_path: Path) -> None:
    episode = tmp_path / "episode.json"
    episode.write_text(json.dumps({"game": "off_line", "status": "ok", "score": 0.0}))
    (tmp_path / "steps.jsonl").write_text("")
    result = summarize_episode(episode)
    assert result["score"] == 0.0
    assert result["score_available"] is True
    assert result["reply_latency_s"] is None


def test_failed_start_without_step_log(tmp_path: Path) -> None:
    episode = tmp_path / "episode.json"
    episode.write_text(json.dumps({"game": "off_line", "status": "agent_load_error"}))
    result = summarize_episode(episode)
    assert result["status"] == "agent_load_error"
    assert result["score"] is None
    assert result["steps"] == 0
    assert result["reply_latency_s"] is None
