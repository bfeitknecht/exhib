"""``exhib playlist LINK FOLDER``: write the manifest of a playlist.

LINK is an audiopoly share link (https://audiopoly.0xbf.ch/#v1.…). Its
fragment holds the playlist: name, source link and tracks. Make it in
audiopoly: sign in, pick the playlist, share. This command reads the link
only. It makes no network request.

Run it again on the same folder to update the track list. The title, date,
description and tags you wrote stay as they are.
"""

from __future__ import annotations

import base64
import json
import sys
import tomllib
import zlib
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from .rules import SLUG, toml_string

USAGE = "usage: exhib playlist <audiopoly-share-link> <folder>"


def decode(link: str) -> dict:
    """The playlist in an audiopoly share link. Inverse of bundle.share_link."""
    fragment = urlsplit(link).fragment
    if not fragment.startswith("v1."):
        raise ValueError("not an audiopoly share link (no #v1. fragment)")
    payload = fragment[3:]
    try:
        raw = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
        data = json.loads(zlib.decompress(raw, -15).decode())
    except (ValueError, zlib.error) as exc:
        raise ValueError(f"the share link does not decode: {exc}") from None
    if not isinstance(data, dict) or not data.get("tracks"):
        raise ValueError("the share link has no tracks")
    return data


def render(data: dict, old: dict) -> str:
    date = old.get("date") or datetime.now(UTC).replace(microsecond=0)
    lines = [
        'kind = "playlist"',
        f"title = {toml_string(old.get('title') or data.get('name') or 'Playlist')}",
        f"date = {date.isoformat()}",
    ]
    if old.get("description"):
        lines.append(f"description = {toml_string(old['description'])}")
    if old.get("tags"):
        lines.append("tags = [" + ", ".join(toml_string(t) for t in old["tags"]) + "]")
    if data.get("source"):
        lines.append(f"source = {toml_string(data['source'])}")
    for track in data["tracks"]:
        lines += ["", "[[tracks]]"]
        for key in ("title", "artist", "album", "isrc"):
            if track.get(key):
                lines.append(f"{key} = {toml_string(track[key])}")
    return "\n".join(lines) + "\n"


def main(args: list[str]) -> int:
    if len(args) != 2:
        print(USAGE, file=sys.stderr)
        return 2
    link, folder = args[0], Path(args[1])
    if not SLUG.fullmatch(folder.resolve().name):
        print("The folder name must be a lowercase slug.", file=sys.stderr)
        return 2
    path = folder / "manifest.toml"
    old = tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if old and old.get("kind") != "playlist":
        print(f"{path} is not a playlist manifest.", file=sys.stderr)
        return 1
    try:
        data = decode(link)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    text = render(data, old)
    tomllib.loads(text)  # Never write a file the processor cannot read.
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(f"Wrote {path}: {len(data['tracks'])} tracks")
    return 0
