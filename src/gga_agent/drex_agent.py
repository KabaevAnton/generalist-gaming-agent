"""Local CUDA int8 port of the GGA Drex Max starter; /weights is the pinned HF snapshot."""

import argparse
import io
import json
import math
import os
import sys
import time
from importlib import import_module
from pathlib import Path

from gga.protocol import Action, Observation, ToolSpec
from PIL import Image

WEIGHTS = Path("/weights")
REPLY_SECONDS = 1.25
KEYS = [
    *[
        [k]
        for k in "Space Enter ArrowLeft ArrowRight ArrowUp ArrowDown w a s d Shift Control Escape Tab Backspace".split()
    ],
    *[[k] for k in "bcefghijklmnopqrtuvxyz0123456789"],
    *[[v, h] for v in ["ArrowUp", "ArrowDown"] for h in ["ArrowLeft", "ArrowRight"]],
    *[[v, h] for v in "ws" for h in "ad"],
    *[[k, "Space"] for k in ["ArrowLeft", "ArrowRight", "a", "d"]],
]
GRID = 15, 13
CELLS = [
    ((c + 0.5) / GRID[0], (r + 0.5) / GRID[1])
    for r in range(GRID[1])
    for c in range(GRID[0])
]
OPTIONS: dict[str, list[str] | tuple[float, float] | None] = {
    "wait": None,
    **{"hold " + " and ".join(keys): keys for keys in KEYS},
    **{f"click {x:.0%} {y:.0%}": (x, y) for x, y in CELLS},
}
QUESTION = {
    "type": "choice",
    "criteria": dict.fromkeys(OPTIONS),
    "instructions": (
        "You are playing the video game in the image. Choose the input that best makes progress in the game. "
        "hold X holds key X until your next choice, and choosing it again presses it again. "
        "click X% Y% clicks X% across and Y% down the screen. wait lets go of every key and button."
    ),
}


class Agent:
    def __init__(self) -> None:
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
        code = WEIGHTS / "code"
        expected = code / "drex_max/model.py"
        if not expected.is_file():
            raise FileNotFoundError(f"Missing Drex loader: {expected}")
        sys.path.insert(0, str(code))
        try:
            loader = import_module("drex_max.model")
        finally:
            sys.path.remove(str(code))
        if not loader.__file__ or Path(loader.__file__).resolve() != expected.resolve():
            raise ImportError(f"Drex loader must come from {expected}")
        self.model = loader.DecisionModel(WEIGHTS, device="cuda", load_in_8bit=True)
        linear_int8 = import_module("bitsandbytes.nn").Linear8bitLt
        self.int8_layers = sum(
            isinstance(m, linear_int8) for m in self.model.backbone.modules()
        )
        if not self.int8_layers:
            raise RuntimeError("Drex backbone has no int8 linear layers")
        self.last_action = "none"
        self.probability = 0.0
        self.thought_s = 0.0
        # First forward may compile CUDA kernels. Pay that cost before the game clock starts.
        started = time.monotonic()
        encoded = io.BytesIO()
        Image.new("RGB", (768, 480), "gray").save(encoded, format="JPEG")
        self.probabilities(
            encoded.getvalue(), "Choose an action.", "Keyboard and mouse."
        )
        print(
            f"Drex warm-up: {time.monotonic() - started:.3f} s",
            file=sys.stderr,
            flush=True,
        )

    def probabilities(
        self, image: bytes, description: str, controls: str
    ) -> list[float]:
        with Image.open(io.BytesIO(image)) as source:
            frame = source.convert("RGB")
        frame.thumbnail((768, 768))
        state = f"Brief: {description}\nControls: {controls}\nPrevious action: {self.last_action}"
        row = {"state": state, "question": QUESTION, "images": [frame]}
        predict_started = time.monotonic()
        (probs,) = self.model.predict([row])
        self.predict_s = time.monotonic() - predict_started
        if len(probs) != 255 or not all(
            math.isfinite(p) and 0 <= p <= 1 for p in probs
        ):
            raise ValueError("Drex must return 255 finite probabilities in [0, 1]")
        if not math.isclose(math.fsum(probs), 1.0, abs_tol=1e-5):
            raise ValueError("Drex probabilities do not sum to one")
        return probs

    def step(self, obs: Observation, tools: list[ToolSpec]) -> Action:
        start = time.monotonic()
        probs = self.probabilities(
            obs.image, obs.info["description"], obs.info["controls"]
        )
        best = max(range(len(OPTIONS)), key=probs.__getitem__)
        self.last_action, target = list(OPTIONS.items())[best]
        self.probability = probs[best]
        before_sleep = time.monotonic()
        self.thought_s = before_sleep - start
        time.sleep(max(0, REPLY_SECONDS - self.thought_s))
        after_sleep = time.monotonic()
        if trace := os.environ.get("DREX_TRACE_DIR"):
            record = {
                "frame": obs.frame,
                "elapsed_s": obs.elapsed_s,
                "predict_s": self.predict_s,
                "before_sleep_s": self.thought_s,
                "sleep_s": after_sleep - before_sleep,
                "choice": self.last_action,
                "target": target,
                "probability": self.probability,
                "held": obs.held,
                "previous_reply": obs.last_action,
            }
            root = Path(trace)
            (root / f"obs-{obs.frame}.jpg").write_bytes(obs.image)
            with (root / "steps.jsonl").open("a", encoding="utf-8") as log:
                print(json.dumps(record, allow_nan=False), file=log)
        if target is None:
            return Action("wait", {"duration_ms": 1, "release_inputs": True})
        if isinstance(target, list):
            return Action(
                "sequence",
                {
                    "steps": [
                        {"keys": [], "duration_ms": 50},
                        {"keys": target, "duration_ms": 0},
                    ]
                },
            )
        x, y = target
        return Action(
            "click",
            {
                "x": round(x * (obs.info["width"] - 1)),
                "y": round(y * (obs.info["height"] - 1)),
            },
        )


def smoke(
    image: Path | None = None, description: str = "", controls: str = ""
) -> dict[str, object]:
    """Score a local image (a generated RGB gradient by default) with the real model."""
    if image is None:
        gradient = Image.linear_gradient("L")
        pattern = Image.merge(
            "RGB", (gradient, gradient.rotate(90), gradient.rotate(180))
        )
        encoded = io.BytesIO()
        pattern.save(encoded, format="PNG")
        data = encoded.getvalue()
    else:
        data = image.read_bytes()
    cuda = import_module("torch").cuda
    cuda.init()
    cuda.reset_peak_memory_stats()
    agent = Agent()
    probs = agent.probabilities(data, description, controls)
    best = max(range(len(probs)), key=probs.__getitem__)
    return {
        "image": str(image) if image is not None else "generated RGB gradient",
        "checkpoint": str(WEIGHTS),
        "int8_linear_layers": agent.int8_layers,
        "count": len(probs),
        "finite": True,
        "probability_sum": math.fsum(probs),
        "argmax": best,
        "action": list(OPTIONS)[best],
        "probabilities": probs,
        "peak_cuda_allocated_bytes": cuda.max_memory_allocated(),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Score one local image with Drex Max int8."
    )
    parser.add_argument(
        "--image",
        type=Path,
        help="use a screenshot instead of the generated RGB gradient",
    )
    parser.add_argument("--description", default="")
    parser.add_argument("--controls", default="")
    args = parser.parse_args()
    print(
        json.dumps(smoke(args.image, args.description, args.controls), allow_nan=False)
    )
