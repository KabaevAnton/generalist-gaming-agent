"""Play one prepared community split with the participant kit's local game runner."""

import argparse
import ast
import hashlib
import os
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

# SHA-256 of the original Python sources in the v1 source packs (not generated data).
_JAM = "d572e1dbb0b5605fd312cecfb4180635c8fdc9f3782b4b6b82114d5aef2d36a1"
_PRACTICE = "129ddd06a74c801448bb978fb34adb2dd566771b5b5b5d4a1cd9537550960407"


def _source(path: Path, expected: str) -> bytes:
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"not the pinned v1 reader source: {path}")
    return data


def _readers(split: Path, games: dict) -> dict:
    from gga.state import Hook, Reader, reader_js

    jam = split / "upstream/tools/extra_games.py"
    practice = split / "upstream/gga_practice/readers.py"
    if jam.is_file() == practice.is_file():
        raise ValueError(
            "expected exactly one community reader registry under upstream/"
        )
    if practice.is_file():
        # Skip __init__.py and the pack installer. readers.py locates its own sibling JSON.
        scope: dict = {"__file__": str(practice)}
        exec(compile(_source(practice, _PRACTICE), str(practice), "exec"), scope)
        return scope["build_readers"](games)

    # Importing the upstream wrapper would patch gga and eagerly hash absent games.
    # Keep its audited constructor, string constant and only the selected registrations.
    tree = ast.parse(_source(jam, _JAM), filename=str(jam))
    selected = []
    for node in tree.body:
        match node:
            case (
                ast.FunctionDef(name="_reader")
                | ast.Assign(targets=[ast.Name(id="_PLAY")])
            ):
                selected.append(node)
            case ast.Expr(
                value=ast.Call(
                    func=ast.Name(id="_reader"), args=[ast.Constant(value=gid), *_]
                )
            ) if gid in games:
                selected.append(node)
    tree.body = selected
    result: dict = {}
    exec(
        compile(tree, str(jam), "exec"),
        {
            "hashlib": hashlib,
            "EXTRA": split / "assets",
            "readers": SimpleNamespace(READERS=result),
            "Hook": Hook,
            "Reader": Reader,
            "reader_js": reader_js,
        },
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument(
        "--list", action="store_true", help="list the mounted split's game IDs"
    )
    choice.add_argument("--game", help="play one ID from --list")
    parser.add_argument("--games-root", type=Path, default=Path("/games"))
    kit = Path(os.environ.get("GGA_ROOT", "/app/data/competition"))
    parser.add_argument("--agent", default=str(kit / "submission/agent.py"))
    parser.add_argument("--minutes", default="10", help="game minutes (default: 10)")
    parser.add_argument(
        "--video-dir",
        type=Path,
        help="optional recording directory, e.g. /artifacts/videos",
    )
    args = parser.parse_args()

    from gga import spec

    split = args.games_root.resolve()
    try:
        games = spec.load_games(split / "games.json")
        if any(s.published for s in games.values()):
            raise ValueError("split games must be unpublished")
        if args.game is not None and args.game not in games:
            raise ValueError(f"unknown game {args.game!r} in this split (see --list)")
        readers = _readers(split, games)
        if readers.keys() != games.keys():
            raise ValueError(
                f"reader IDs differ from games.json: {sorted(readers.keys() ^ games.keys())}"
            )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if args.list:
        print("\n".join(sorted(games)))
        return

    from gga import browser, game, runner
    from gga.readers import READERS

    def load_split(path: Path = split / "games.json") -> dict:
        return spec.load_games(path)

    spec.ASSETS = browser.ASSETS = split / "assets"
    game.load_games = runner.load_games = load_split
    READERS.update(readers)
    # The public kit withholds this module; neither community pack uses a pause script.
    pause = ModuleType("gga.readers.pause")
    vars(pause).update(
        without_pause=lambda reader: reader, pause_input_script=lambda game_id: None
    )
    sys.modules[pause.__name__] = pause

    os.environ.setdefault("GGA_HEADLESS", "1")
    sys.argv = [
        "gga.game",
        "--game",
        args.game,
        "--agent",
        args.agent,
        "--minutes",
        args.minutes,
    ]
    if args.video_dir:
        args.video_dir.mkdir(parents=True, exist_ok=True)
        sys.argv.extend(["--video-dir", str(args.video_dir)])
    game.main()  # emits the official result JSON on stdout; diagnostics go to stderr


if __name__ == "__main__":
    main()
elif __name__ == "__mp_main__":
    # spawn copies the parent's argv; the submission must not receive the selected ID.
    sys.argv = ["agent"]
