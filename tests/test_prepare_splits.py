import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from gga_agent.prepare_splits import prepare_splits


def test_frozen_v1_membership() -> None:
    path = Path(__file__).resolve().parents[1] / "game-splits-v1.json"
    manifest = json.loads(path.read_text())
    train, test = (set(manifest[k]["games"]) for k in ("train", "test"))
    assert manifest["version"] == 1
    assert (len(train), len(test)) == (23, 11)
    assert not train & test
    assert not (train | test) & {
        "off_line",
        "asteroid_capitalist",
        "blarglike",
        "cavebots",
    }
    assert "radius_raid" in test
    assert not test & {"bounce_back", "pulsegrid", "a_dark_room"}


def small_pack(tmp: Path, split: str, game: str) -> dict:
    archive = tmp / f"{split}.zip"
    folder = f"Arcade/{game}"
    row = {
        "title": game,
        "genre": "Arcade",
        "entry": f"{folder}/index.html",
        "description": "Catch the ball",
        "controls": "Left and right",
        "source": f"https://example.org/dev/{game}",
        "trivial": False,
        "scoring": {"reference": 10, "direction": "maximize"},
    }
    with ZipFile(archive, "w") as z:
        jam = split == "train"
        base = "data/extra_games/" if jam else "assets/"
        z.writestr(base + row["entry"], "ok")
        z.writestr("README.md", "license information")
        z.writestr(
            "data/extra_games/games_extra.json" if jam else "games.json",
            json.dumps({"games": {game: row}}),
        )
        if jam:
            z.writestr(base + folder + "/LICENSE.repo", "MIT")
            z.writestr("tools/extra_games.py", "")
        else:
            z.writestr(f"licenses/{game}/LICENSE", "MIT")
            z.writestr("PROVENANCE.md", "fixture")
            for name in ("__init__.py", "install.py", "readers.py"):
                z.writestr("gga_practice/" + name, "")
            z.writestr("gga_practice/readers.json", json.dumps({game: {}}))
    return {
        "archive": archive.name,
        "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
        "games": [game],
        "dataset": f"dummy/{split}",
    }


def test_separate_assets_and_refuse_overwrite(tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.json"
    config = {
        "version": 1,
        "train": small_pack(tmp_path, "train", "one"),
        "test": small_pack(tmp_path, "test", "two"),
    }
    manifest.write_text(json.dumps(config))
    out = prepare_splits(manifest, tmp_path, tmp_path / "result")
    for split, game in (("train", "one"), ("test", "two")):
        root = out / split
        registry = json.loads((root / "games.json").read_text())["games"]
        assert list(registry) == [game]
        assert not registry[game]["published"]
        assert list((root / "assets").glob("**/index.html")) == [
            root / "assets" / registry[game]["entry"]
        ]
    with pytest.raises(FileExistsError):
        prepare_splits(manifest, tmp_path, out)


def test_corrupt_second_archive_leaves_no_split(tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.json"
    config = {
        "version": 1,
        "train": small_pack(tmp_path, "train", "one"),
        "test": small_pack(tmp_path, "test", "two"),
    }
    config["test"]["sha256"] = "0" * 64
    manifest.write_text(json.dumps(config))
    with pytest.raises(ValueError, match="SHA-256"):
        prepare_splits(manifest, tmp_path, tmp_path / "result")
    assert not (tmp_path / "result").exists()
