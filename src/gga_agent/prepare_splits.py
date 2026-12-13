"""Build local kit data roots from pinned ZIPs, without running any pack code.

Each root contains games.json, assets/, upstream attribution and reader sources.
These are not standalone harness installations. No reader is registered here:
scoring needs a separate harness adapter; Jam's wrapper expects its original
layout and Practice's installer is not intended for the assembled root.
"""

import argparse
import hashlib
import json
import ntpath
import os
import re
import shutil
import stat
import tempfile
import unicodedata
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile

_MANIFEST = Path("game-splits-v1.json")
_ARCHIVES = Path("data/game-packs")
_OUT = Path("data/splits-v1")
_PUBLIC = {"asteroidcapitalist", "blarglike", "cavebots", "offline"}
_EXCLUDED_PRACTICE = {"bounce_back", "pulsegrid", "a_dark_room"}


def _unique(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _json(data: bytes) -> dict:
    obj = json.loads(data, object_pairs_hook=_unique)
    if not isinstance(obj, dict):
        raise ValueError("expected a JSON object")
    return obj


def _write_json(path: Path, obj: dict) -> None:
    path.write_text(
        json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def _parts(name: str) -> list[str]:
    # ZIP paths are POSIX-relative, even when extracted on Windows or WSL.
    if not isinstance(name, str) or re.search(r'[\\:<>"|?*\x00-\x1f]', name):
        raise ValueError(f"unsafe archive path: {name!r}")
    parts = name.split("/")
    if any(
        not p or p in {".", ".."} or p.endswith((" ", ".")) or ntpath.isreserved(p)
        for p in parts
    ):
        raise ValueError(f"unsafe archive path: {name!r}")
    return parts


def _files(pack: ZipFile) -> set[str]:
    files = set()
    seen = set()
    for member in pack.infolist():
        name = member.orig_filename.removesuffix("/")
        _parts(name)
        kind = stat.S_IFMT(member.external_attr >> 16)
        if kind not in (0, stat.S_IFDIR if member.is_dir() else stat.S_IFREG):
            raise ValueError(f"symlink or non-regular archive member: {name!r}")
        key = unicodedata.normalize("NFC", name).casefold()
        if key in seen:
            raise ValueError(f"duplicate archive member: {name!r}")
        seen.add(key)
        if not member.is_dir():
            files.add(name)
    return files


def _copy(pack: ZipFile, member: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with pack.open(member) as src, dest.open("xb") as dst:
        shutil.copyfileobj(src, dst)


def _copy_tree(pack: ZipFile, files: set[str], prefix: str, dest: Path) -> None:
    members = sorted(name for name in files if name.startswith(prefix + "/"))
    if not members:
        raise ValueError(f"missing archive tree: {prefix}/")
    for name in members:
        _copy(pack, name, dest / name[len(prefix) + 1 :])


def _normalized(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum()
    )


def _repo_key(source: str | dict) -> str:
    url = source["repo"] if isinstance(source, dict) else source
    repo = urlsplit(url)
    if not repo.hostname or not repo.path.strip("/"):
        raise ValueError(f"invalid source repository: {url!r}")
    return repo.hostname.casefold() + repo.path.rstrip("/").casefold().removesuffix(
        ".git"
    )


def _split(pack: ZipFile, spec: dict, split: str, root: Path, seen: dict) -> None:
    jam = split == "train"
    files = _files(pack)
    registry = _json(
        pack.read("data/extra_games/games_extra.json" if jam else "games.json")
    )
    catalog = registry["games"]
    ids = spec["games"]
    if (
        not isinstance(ids, list)
        or not ids
        or not all(isinstance(s, str) and s for s in ids)
    ):
        raise ValueError(f"{split}: expected a nonempty list of game IDs")

    selected = {}
    for game_id in ids:
        if game_id not in catalog:
            raise ValueError(f"{split}: unknown game ID {game_id!r}")
        row = catalog[game_id]
        if not row.get("scoring") or (jam and row.get("trivial") is not False):
            raise ValueError(f"{split}: unscored or trivial game: {game_id}")
        if not jam and game_id in _EXCLUDED_PRACTICE:
            raise ValueError(f"{split}: excluded practice game: {game_id}")
        title = _normalized(row["title"])
        if _normalized(game_id) in _PUBLIC or title in _PUBLIC:
            raise ValueError(f"{split}: official sample: {game_id}")
        for field, value in [
            ("ID", _normalized(game_id)),
            ("title", title),
            ("repo", _repo_key(row["source"])),
        ]:
            key = (field, value)
            if key in seen:
                raise ValueError(
                    f"duplicate {field} {value!r} in {split}/{game_id} and {seen[key]}"
                )
            seen[key] = f"{split}/{game_id}"

        entry = row["entry"]
        parts = _parts(entry)
        if len(parts) < 3:
            raise ValueError(f"{game_id}: expected <genre>/<slug>/... entry: {entry!r}")
        folder = "/".join(parts[:2])
        base = "data/extra_games" if jam else "assets"
        if f"{base}/{entry}" not in files:
            raise ValueError(f"{game_id}: missing entry: {entry}")
        if jam and f"{base}/{folder}/LICENSE.repo" not in files:
            raise ValueError(f"{game_id}: missing LICENSE.repo")
        _copy_tree(pack, files, f"{base}/{folder}", root / "assets" / folder)
        if not jam:
            licenses = f"licenses/{parts[1]}"
            _copy_tree(pack, files, licenses, root / licenses)
        selected[game_id] = {**row, "published": False, "split": split}

    registry["games"] = selected
    registry["comment"] = f"Frozen local {split} split; not a competition leaderboard."
    registry.setdefault("default_viewport", [1600, 1000])
    _write_json(root / "games.json", registry)
    upstream = root / "upstream"
    originals = ["README.md"]
    if jam:
        originals.append("tools/extra_games.py")
    else:
        originals.extend(
            [
                "PROVENANCE.md",
                "gga_practice/__init__.py",
                "gga_practice/install.py",
                "gga_practice/readers.py",
            ]
        )
    for path in originals:
        _copy(pack, path, upstream / path)
    if not jam:
        path = "gga_practice/readers.json"
        readers = _json(pack.read(path))
        _write_json(upstream / path, {game: readers[game] for game in ids})
    _write_json(
        upstream / "selection.json",
        {
            **spec,
            "version": 1,
            "split": split,
            "reader_status": "Reader source preserved for a separate adapter; not installed or registered by this builder.",
        },
    )


def prepare_splits(
    manifest: Path = _MANIFEST, archives: Path = _ARCHIVES, out: Path = _OUT
) -> Path:
    """Verify both packages and publish train/ and test/ together. Never merge into an existing root."""
    out = Path(out)
    if os.path.lexists(out):
        raise FileExistsError(f"output already exists: {out}")
    frozen = _json(Path(manifest).read_bytes())
    if type(frozen.get("version")) is not int or frozen["version"] != 1:
        raise ValueError("expected split manifest version 1")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f".{out.name}-", dir=out.parent) as tmp:
        root = Path(tmp) / "root"
        seen = {}
        for split in ("train", "test"):
            spec = frozen[split]
            filename = spec["archive"]
            if (
                len(_parts(filename)) != 1
                or not isinstance(spec["dataset"], str)
                or not spec["dataset"]
            ):
                raise ValueError(f"{split}: invalid archive name or dataset")
            with (Path(archives) / filename).open("rb") as handle:
                if hashlib.file_digest(handle, "sha256").hexdigest() != spec["sha256"]:
                    raise ValueError(f"SHA-256 mismatch: {filename}")
                handle.seek(0)
                with ZipFile(handle) as pack:
                    _split(pack, spec, split, root / split, seen)
        if os.path.lexists(out):
            raise FileExistsError(f"output already exists: {out}")
        root.rename(out)
    return out


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=_MANIFEST)
    parser.add_argument("--archives", type=Path, default=_ARCHIVES)
    parser.add_argument("--out", type=Path, default=_OUT)
    args = parser.parse_args(argv)
    try:
        result = prepare_splits(args.manifest, args.archives, args.out)
    except (OSError, ValueError, BadZipFile, KeyError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")
    print(f"Prepared train and test data in {result}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
