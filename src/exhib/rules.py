"""Rules that the processor and the editor share. Change them here only."""

from __future__ import annotations

import filecmp
import json
import re
from pathlib import Path

from .paths import APP

IMAGE_EXTS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".avif",
    ".tif",
    ".tiff",
    ".heic",
    ".heif",
}
VIDEO_EXTS = {".mov", ".mp4", ".m4v", ".3gp", ".mkv", ".webm"}
AUDIO_EXTS = {".mp3", ".m4a", ".wav", ".flac", ".ogg"}
# Upload kind -> Hugo section directory.
SECTIONS = {
    "album": "albums",
    "piece": "pieces",
    "mixtape": "mixtapes",
}
KINDS = tuple(SECTIONS)
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def current_kind(kind: str | None) -> str | None:
    # Old uploads, drafts and queued replacement markers.
    if not isinstance(kind, str):
        return None
    return {
        "collection": "album",
        "series": "album",
        "writing": "piece",
        "playlist": "mixtape",
    }.get(kind, kind)


def normalize_manifest(data: dict) -> None:
    if data.get("kind") == "writing":
        data.setdefault("piece_type", "writing")
    data["kind"] = current_kind(data.get("kind"))


def body_file(folder: Path) -> Path:
    bodies = [
        p
        for p in folder.iterdir()
        if not p.name.startswith(".") and p.suffix.lower() == ".md" and p.is_file()
    ]
    if len(bodies) > 1:
        raise ValueError("a piece takes at most one Markdown body")
    return bodies[0] if bodies else folder / "body.md"


def natural_key(name: str) -> list:
    """Numeric-aware sort key, so "2-a.jpg" comes before "10-b.jpg"."""
    return [
        int(part) if part.isdigit() else part.lower()
        for part in re.split(r"(\d+)", name)
    ]


def humanize_stem(stem: str) -> str:
    """The default title of a file: "01-evening-walk" -> "Evening walk"."""
    text = re.sub(r"^\d+[-_ ]*", "", stem)
    text = re.sub(r"[-_]+", " ", text).strip()
    return (text[:1].upper() + text[1:]) if text else stem


def media_type(path: Path) -> str | None:
    ext = path.suffix.lower()
    # Only the SVGs that ship with the gallery are trusted.
    if ext == ".svg" and path.parent.name == "placeholders":
        seed = APP / "content/albums/placeholders" / path.name
        if seed.is_file() and path.is_file() and filecmp.cmp(seed, path, shallow=False):
            return "image"
    if ext in IMAGE_EXTS:
        return "image"
    if ext in AUDIO_EXTS:
        return "audio"
    if ext in VIDEO_EXTS:
        return "video"
    return None


def toml_string(value: str) -> str:
    return json.dumps(str(value), ensure_ascii=False)
