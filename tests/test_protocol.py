import pytest
from gga.protocol import API_VERSION, Action, check_action, normalize_key, validate


def test_api_version() -> None:
    assert API_VERSION == "1.3"


def test_skip_has_no_input_changes() -> None:
    action = Action("skip")
    assert action.params == {}
    assert validate(action.tool, action.params, 640, 640) == {}


@pytest.mark.parametrize("x,y", [(0, 0), (639, 639), (320, 100)])
def test_viewport_pixel_coordinates(x: int, y: int) -> None:
    assert validate("click", {"x": x, "y": y}, 640, 640) == {"x": x, "y": y}


@pytest.mark.parametrize("x,y", [(-1, 0), (640, 0), (0, 640), (0, -1), (999, 999)])
def test_out_of_bounds_coordinates(x: int, y: int) -> None:
    with pytest.raises(ValueError):
        validate("click", {"x": x, "y": y}, 640, 640)


def test_normalized_grid_is_not_native_pixels() -> None:
    with pytest.raises(ValueError):
        validate("click", {"x": 999, "y": 999}, 640, 640)


def test_sequence_can_hold_and_then_release() -> None:
    params = {
        "steps": [
            {"keys": ["ArrowRight"], "buttons": ["left"], "duration_frames": 4},
            {"keys": [], "buttons": [], "duration_ms": 0},
        ]
    }
    assert validate("sequence", params, 640, 640) == params


@pytest.mark.parametrize(
    "steps",
    [
        [],
        [{"keys": ["ArrowRight"]}],
        [{"duration_ms": 0, "duration_frames": 0}],
        [{"duration_ms": -1}],
        [{"duration_ms": 10001}],
        [{"duration_frames": 201}],
        [{"x": 10, "duration_ms": 0}],
        [{"keys": ["not-a-key"], "duration_ms": 0}],
        [{"keys": list("abcdefghi"), "duration_ms": 0}],
        [{"duration_ms": 0}] * 201,
    ],
)
def test_invalid_sequence(steps: list[dict]) -> None:
    with pytest.raises(ValueError):
        validate("sequence", {"steps": steps}, 640, 640)


def test_skip_cannot_request_release() -> None:
    with pytest.raises(ValueError):
        validate("skip", {"release_inputs": True}, 640, 640)


def test_wait_can_request_release() -> None:
    params = {"duration_ms": 1, "release_inputs": True}
    assert validate("wait", params, 640, 640) == params


@pytest.mark.parametrize(
    "name,expected", [("space", "Space"), ("KeyW", "w"), ("up", "ArrowUp")]
)
def test_key_normalization(name: str, expected: str) -> None:
    assert normalize_key(name) == expected


def test_unknown_tool() -> None:
    with pytest.raises(ValueError):
        check_action("teleport", {}, 640, 640)
