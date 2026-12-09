import argparse
import json
from math import ceil
from pathlib import Path
from statistics import median


def latency_summary(values: list[float]) -> dict[str, float] | None:
    if not values:
        return None
    ordered = sorted(values)
    return {
        "p50": median(ordered),
        "p95": ordered[ceil(0.95 * len(ordered)) - 1],
        "max": ordered[-1],
    }


def summarize_episode(path: Path) -> dict:
    episode = json.loads(path.read_text())
    log = path.parent / "steps.jsonl"
    lines = log.read_text().splitlines() if log.is_file() else []
    steps = [json.loads(line) for line in lines if line.strip()]
    score = episode.get("score")
    return {
        "game": episode["game"],
        "artifact_dir": str(path.parent),
        "first_attempt": episode.get("first_attempt"),
        "status": episode["status"],
        "minutes": episode.get("minutes"),
        "elapsed_s": episode.get("elapsed_s"),
        "steps": len(steps),
        "score": score,
        "score_available": score is not None,
        "action_errors": sum(
            not step["ok"] and step.get("error") != "episode is stopped"
            for step in steps
        ),
        "agent_errors": episode.get("agent_errors", 0),
        "decision_timeouts": episode.get("decision_timeouts", 0),
        "wall_capped_s": episode.get("wall_capped_s"),
        "reply_latency_s": latency_summary([step["reply_s"] for step in steps]),
        "wall_latency_s": latency_summary(
            [
                step["wall_latency_s"]
                for step in steps
                if step.get("wall_latency_s") is not None
            ]
        ),
        "latency_frames": latency_summary(
            [
                step["latency_frames"]
                for step in steps
                if step.get("latency_frames") is not None
            ]
        ),
        "render_stats": episode.get("render_stats"),
        "video": episode.get("video"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Summarize official local runner artifacts."
    )
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    episodes = sorted(args.run.glob("*/episode.json"))
    if not episodes:
        parser.error("expected a run directory containing <game>/episode.json")
    print(
        json.dumps(
            {
                "run": str(args.run),
                "note": "The public kit has no score readers; null is unavailable, not zero.",
                "episodes": [summarize_episode(path) for path in episodes],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
