"""``exhib playlist URL FOLDER``: write the manifest of a playlist.

Lab86 (music.lab86.io) reads the public playlist from Spotify, Apple Music,
TIDAL, Deezer or YouTube Music. Its share API gives the track list with the
ISRC of each recording. The manifest keeps the list, so the page does not
depend on Lab86 or the source service later.

Run it again on the same folder to update the track list. The title, date,
description and tags you wrote stay as they are.
"""

from __future__ import annotations

import json
import sys
import tomllib
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

from .rules import SLUG, toml_string

LAB86 = "https://music.lab86.io"
USAGE = "usage: exhib playlist <playlist-url> <folder>"


def get(path: str) -> dict:
    request = urllib.request.Request(
        LAB86 + path, headers={"User-Agent": "exhib", "Accept": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            body = json.load(response)
    except urllib.error.HTTPError as exc:
        try:
            message = json.load(exc).get("error") or exc.reason
        except ValueError:
            message = exc.reason
        raise ValueError(f"Lab86: {message} (HTTP {exc.code})") from None
    if not body.get("success"):
        raise ValueError(f"Lab86: {body.get('error') or 'no data'}")
    return body["data"]


def fetch(url: str) -> dict:
    """Name and tracks of a public playlist, through a Lab86 share link."""
    share = get("/api/share/from-url?url=" + quote(url, safe=""))
    return get("/api/share/" + quote(share["shareId"], safe=""))


def render(url: str, data: dict, old: dict) -> str:
    date = old.get("date") or datetime.now(UTC).replace(microsecond=0)
    lines = [
        'kind = "playlist"',
        f"title = {toml_string(old.get('title') or data['playlistName'])}",
        f"date = {date.isoformat()}",
    ]
    if old.get("description"):
        lines.append(f"description = {toml_string(old['description'])}")
    if old.get("tags"):
        lines.append("tags = [" + ", ".join(toml_string(t) for t in old["tags"]) + "]")
    lines.append(f"source = {toml_string(url)}")
    for track in data["tracks"]:
        lines += ["", "[[tracks]]"]
        for key, source in (
            ("title", "name"),
            ("artist", "artist"),
            ("album", "album"),
            ("isrc", "isrc"),
        ):
            if track.get(source):
                lines.append(f"{key} = {toml_string(track[source])}")
    return "\n".join(lines) + "\n"


def main(args: list[str]) -> int:
    if len(args) != 2:
        print(USAGE, file=sys.stderr)
        return 2
    url, folder = args[0], Path(args[1])
    if urlsplit(url).scheme != "https":
        print("The playlist URL must start with https://", file=sys.stderr)
        return 2
    if not SLUG.fullmatch(folder.resolve().name):
        print("The folder name must be a lowercase slug.", file=sys.stderr)
        return 2
    path = folder / "manifest.toml"
    old = tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if old and old.get("kind") != "playlist":
        print(f"{path} is not a playlist manifest.", file=sys.stderr)
        return 1
    try:
        data = fetch(url)
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    if not data.get("tracks"):
        print("The playlist has no tracks.", file=sys.stderr)
        return 1
    text = render(url, data, old)
    tomllib.loads(text)  # Never write a file the processor cannot read.
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(f"Wrote {path}: {len(data['tracks'])} tracks")
    return 0
