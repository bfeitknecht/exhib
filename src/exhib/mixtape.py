"""``exhib mixtape LINK FOLDER``: write the manifest of a mixtape.

LINK is a polyphony share link (https://polyphony.0xbf.ch/#v1.…). Its
fragment holds the mixtape: name, source link and tracks. Make it in
polyphony: sign in, pick the playlist, share. This command reads the link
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

from .rules import SLUG, current_kind, toml_string

USAGE = "usage: exhib mixtape <polyphony-share-link> <folder>"


def decode(link: str) -> dict:
    """The mixtape in a polyphony share link. Inverse of bundle.share_link."""
    fragment = urlsplit(link).fragment
    if not fragment.startswith("v1."):
        raise ValueError("not a polyphony share link (no #v1. fragment)")
    payload = fragment[3:]
    try:
        raw = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
        data = json.loads(zlib.decompress(raw, -15).decode())
    except (ValueError, zlib.error) as exc:
        raise ValueError(f"the share link does not decode: {exc}") from None
    if not isinstance(data, dict) or not data.get("tracks"):
        raise ValueError("the share link has no tracks")
    return data


TRACK_KEYS = ("title", "artist", "album", "isrc", "url")


def https_url(value: object) -> bool:
    if not isinstance(value, str):
        return False
    parts = urlsplit(value)
    return parts.scheme == "https" and bool(parts.hostname)


def checked_tracks(data: dict) -> list[dict]:
    source = data.get("source")
    if source is not None and not https_url(source):
        raise ValueError("source must be the https link of the mixtape")
    tracks = data.get("tracks")
    if not isinstance(tracks, list) or not tracks:
        raise ValueError("a mixtape needs tracks with title and artist")
    clean = []
    for number, track in enumerate(tracks, 1):
        if not isinstance(track, dict):
            raise ValueError(f"track {number} must be a table")
        unknown = set(track) - set(TRACK_KEYS)
        if unknown:
            raise ValueError(f"track {number}: unknown keys {', '.join(unknown)}")
        if not all(isinstance(v, str) for v in track.values()):
            raise ValueError(f"track {number}: use text for each field")
        row = {
            k: track[k].strip() for k in TRACK_KEYS if k in track and track[k].strip()
        }
        if not row.get("title") or not row.get("artist"):
            raise ValueError(f"track {number} needs title and artist")
        if "url" in row and not https_url(row["url"]):
            raise ValueError(f"track {number}: url must be an https link")
        clean.append(row)
    return clean


def track_lines(data: dict) -> list[str]:
    lines = []
    if data.get("source"):
        lines.append(f"source = {toml_string(data['source'])}")
    for track in checked_tracks(data):
        lines += ["", "[[tracks]]"]
        lines += [f"{k} = {toml_string(v)}" for k, v in track.items()]
    return lines


def render(data: dict, old: dict) -> str:
    date = old.get("date") or datetime.now(UTC).replace(microsecond=0)
    lines = [
        'kind = "mixtape"',
        f"title = {toml_string(old.get('title') or data.get('name') or 'Mixtape')}",
        f"date = {date.isoformat()}",
    ]
    if old.get("description"):
        lines.append(f"description = {toml_string(old['description'])}")
    if old.get("tags"):
        lines.append("tags = [" + ", ".join(toml_string(t) for t in old["tags"]) + "]")
    lines += track_lines(data)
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
    if old and current_kind(old.get("kind")) != "mixtape":
        print(f"{path} is not a mixtape manifest.", file=sys.stderr)
        return 1
    try:
        data = decode(link)
        text = render(data, old)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    tomllib.loads(text)  # Never write a file the processor cannot read.
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(f"Wrote {path}: {len(data['tracks'])} tracks")
    return 0
