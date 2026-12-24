"""Validate uploads, write Hugo page bundles and rebuild the public site."""

from __future__ import annotations

import base64
import filecmp
import gzip
import json
import os
import shutil
import subprocess
import time
import tomllib
import zlib
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from .media import (
    convert_image,
    convert_video,
    megapixels,
    parse_edit,
    probe_video,
    run,
    video_aspect_ratio,
)
from .paths import APP, CONTENT, DATA, DRAFTS, ORIGINALS, PUBLIC, RESOURCES, TRASH
from .rules import (
    IMAGE_EXTS,
    SECTIONS,
    SLUG,
    VIDEO_EXTS,
    current_kind,
    humanize_stem,
    media_type,
    natural_key,
    toml_string,
)
from .variants import VARIANT, digest, make_variants


def safe_relative(root: Path, value: str) -> Path:
    path = Path(value)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"media path must stay inside its upload folder: {value}")
    resolved = (root / path).resolve()
    if root.resolve() not in resolved.parents:
        raise ValueError(f"media path escapes upload folder: {value}")
    return resolved


def visible_files(package: Path) -> list[Path]:
    return sorted(
        (p for p in package.iterdir() if p.is_file() and not p.name.startswith(".")),
        key=lambda p: natural_key(p.name),
    )


def collect_media(package: Path) -> list[dict]:
    # No [[media]] tables in the manifest: every supported file in the
    # folder becomes an item, in natural filename order, titled after the
    # filename. The position follows the index (set later).
    entries = [
        {"file": p.name, "title": humanize_stem(p.stem)}
        for p in visible_files(package)
        if media_type(p)
    ]
    if not entries:
        raise ValueError("no supported media files in the folder")
    return entries


def read_manifest(package: Path) -> dict:
    slug = package.name
    if not SLUG.fullmatch(slug):
        raise ValueError(f"upload folder name must be a lowercase slug: {slug}")
    manifest_path = package / "manifest.toml"
    if not manifest_path.is_file():
        raise ValueError("manifest.toml is missing")
    manifest = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["kind"] = current_kind(manifest.get("kind"))
    if manifest.get("kind") not in SECTIONS:
        raise ValueError("kind must be 'piece', 'series', 'writing' or 'playlist'")
    if not manifest.get("title"):
        raise ValueError("manifest.toml must include a title")
    if not isinstance(manifest.get("date"), datetime):
        raise ValueError("date must be a TOML datetime, e.g. 2026-11-07T12:00:00Z")
    return manifest


def build_front_matter(
    manifest: dict, media_rows: list[dict], thumbnail: str | None
) -> str:
    lines = ["+++", f"title = {toml_string(manifest['title'])}"]
    date = manifest["date"]
    if date.tzinfo is None:
        date = date.replace(tzinfo=UTC)
    lines.append(f"date = {date.isoformat()}")
    if manifest.get("description"):
        lines.append(f"description = {toml_string(manifest['description'])}")
    tags = manifest.get("tags")
    if tags:
        if not isinstance(tags, list) or not all(
            isinstance(t, str) and t.strip() for t in tags
        ):
            raise ValueError("tags must be a list of non-empty strings")
        lines.append("tags = [" + ", ".join(toml_string(t.strip()) for t in tags) + "]")
    sort = manifest.get("sort", "position")
    if sort not in {"position", "date"}:
        raise ValueError("sort must be 'position' or 'date'")
    if sort == "date" and manifest["kind"] in {"piece", "series"}:
        # Media order on the page: capture date, then position. Default is
        # position only.
        lines.append('sort = "date"')
    if manifest["kind"] == "series" and thumbnail:
        lines.append(f"thumbnail = {toml_string(thumbnail)}")
        focus = manifest.get("thumbnail_focus")
        if focus is not None:
            # Crop of the cover on the homepage card: [x, y] in percent,
            # used as CSS object-position. Default is the center.
            if not (
                isinstance(focus, list)
                and len(focus) == 2
                and all(isinstance(v, int | float) and 0 <= v <= 100 for v in focus)
            ):
                raise ValueError("thumbnail_focus must be [x, y] in percent (0-100)")
            lines.append(f"thumbnail_focus = [{round(focus[0])}, {round(focus[1])}]")
    if manifest["kind"] == "playlist":
        # Validated by write_playlist. Hugo reserves url, so: source.
        for key in ("source", "share"):
            if manifest.get(key):
                lines.append(f"{key} = {toml_string(manifest[key])}")
    for row in media_rows:
        lines += [
            "",
            "[[resources]]",
            f"src = {toml_string(row['file'])}",
            f"title = {toml_string(row['title'])}",
            "[resources.params]",
            f"position = {int(row['position'])}",
            f"kind = {toml_string(row['kind'])}",
        ]
        for key in (
            "format",
            "resolution",
            "framerate",
            "duration",
            "ratio",
            "caption",
            "date",
            "poster",
            "preview",
            "role",
        ):
            if row.get(key):
                lines.append(f"{key} = {toml_string(row[key])}")
    if manifest["kind"] == "playlist":
        for track in manifest["tracks"]:
            lines += ["", "[[tracks]]"]
            lines += [f"{k} = {toml_string(v)}" for k, v in track.items()]
    lines.append("+++")
    return "\n".join(lines) + "\n"


# Hugo resizes images in parallel. Large posters (35 Mpx RGBA) then pass the
# 2 GiB pod limit and the kernel kills Hugo. Fewer threads and a Go soft
# memory limit keep the build inside the limit. Override from the pod env.
HUGO_ENV = {
    "HUGO_RESOURCEDIR": str(RESOURCES),
    # /app is read-only at runtime; the module and file cache goes to the PVC
    "HUGO_CACHEDIR": str(DATA / ".hugo-cache"),
    "GOMAXPROCS": os.environ.get("EXHIB_HUGO_THREADS", "2"),
    "GOMEMLIMIT": os.environ.get("EXHIB_HUGO_MEMLIMIT", "1GiB"),
}


# Text files SWS serves from a ".gz" sibling (compression-static), so no
# request pays for compression. Binary formats are already compressed.
PRECOMPRESS = {".html", ".xml", ".svg", ".js", ".css", ".txt"}


def precompress(root: Path) -> None:
    for path in root.rglob("*"):
        if path.suffix not in PRECOMPRESS or not path.is_file():
            continue
        data = path.read_bytes()
        if len(data) < 512:
            continue
        # mtime=0 keeps the output reproducible. SWS reads Last-Modified from
        # the original file, not from the .gz.
        packed = gzip.compress(data, compresslevel=9, mtime=0)
        if len(packed) < len(data):
            path.with_name(path.name + ".gz").write_bytes(packed)


def build_and_publish() -> None:
    staging = DATA / ".public-next"
    backup = DATA / ".public-previous"
    shutil.rmtree(staging, ignore_errors=True)
    shutil.rmtree(backup, ignore_errors=True)
    staging.mkdir(parents=True)
    run(
        [
            "hugo",
            "--source",
            str(APP),
            "--contentDir",
            str(CONTENT),
            "--destination",
            str(staging),
            "--minify",
            # Drop resized images that no page uses any more.
            "--gc",
        ],
        env=os.environ | HUGO_ENV,
    )
    precompress(staging)
    if PUBLIC.exists():
        PUBLIC.rename(backup)
    try:
        staging.rename(PUBLIC)
    except Exception:
        if backup.exists() and not PUBLIC.exists():
            backup.rename(PUBLIC)
        raise
    shutil.rmtree(backup, ignore_errors=True)


def write_writing(package: Path, manifest: dict, bundle_dir: Path) -> None:
    # A writing upload is manifest.toml plus exactly one markdown body.
    files = [p for p in visible_files(package) if p.name != "manifest.toml"]
    bodies = [p for p in files if p.suffix.lower() == ".md"]
    if len(bodies) != 1:
        raise ValueError("a writing needs exactly one .md file for the body")
    extra = [p.name for p in files if p != bodies[0]]
    if extra:
        raise ValueError(f"a writing takes no other files: {', '.join(extra)}")
    body = bodies[0].read_text(encoding="utf-8")
    if body.lstrip().startswith(("+++", "---")):
        raise ValueError("the body must not have front matter; put it in manifest.toml")
    page = build_front_matter(manifest, [], None) + "\n" + body.lstrip("\n")
    (bundle_dir / "index.md").write_text(page, encoding="utf-8")


def https_url(value: object) -> bool:
    if not isinstance(value, str):
        return False
    parts = urlsplit(value)
    return parts.scheme == "https" and bool(parts.netloc)


TRACK_KEYS = ("title", "artist", "album", "isrc", "url")


POLYPHONY = "https://polyphony.0xbf.ch/"
# Keys of a track in a polyphony share link (polyphony README).
SHARE_KEYS = ("title", "artist", "album", "isrc")
QR = "qr.svg"


def share_link(name: str, source: str | None, tracks: list[dict]) -> str:
    """The polyphony link that carries the playlist in its fragment.

    Format (fixed by polyphony): #v1.<base64url, no padding, of raw DEFLATE
    of the UTF-8 JSON {name, source?, tracks: [{title, artist, album?, isrc?}]}>.
    """
    data: dict = {"name": name}
    if source:
        data["source"] = source
    data["tracks"] = [{k: t[k] for k in SHARE_KEYS if t.get(k)} for t in tracks]
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    packer = zlib.compressobj(9, zlib.DEFLATED, -15)
    raw = packer.compress(text.encode()) + packer.flush()
    return POLYPHONY + "#v1." + base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def write_qr(link: str, target: Path) -> bool:
    """Write the QR code of link as SVG. False if it does not fit in one."""
    if not shutil.which("qrencode"):
        print("qrencode is missing: the playlist gets no QR code", flush=True)
        return False
    done = subprocess.run(
        [
            "qrencode",
            "-t",
            "SVG",
            "--svg-path",
            "-m",
            "2",
            "-l",
            "L",
            "-o",
            str(target),
            link,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode:
        # Too long for the largest QR code (about 2.9 KB): link only.
        print(f"No QR code: {done.stderr.strip()}", flush=True)
        target.unlink(missing_ok=True)
    return not done.returncode


def write_playlist(
    package: Path, manifest: dict, bundle_dir: Path, published: Published | None
) -> None:
    # A playlist upload is manifest.toml, the track list, and at most one
    # cover image.
    files = [p for p in visible_files(package) if p.name != "manifest.toml"]
    covers = [p for p in files if media_type(p) == "image"]
    extra = [p.name for p in files if p not in covers]
    if extra:
        raise ValueError(f"a playlist takes only one cover image: {', '.join(extra)}")
    if len(covers) > 1:
        raise ValueError("a playlist takes at most one cover image")
    source = manifest.get("source")
    if source is not None and not https_url(source):
        raise ValueError("source must be the https link of the playlist")
    tracks = manifest.get("tracks")
    if not isinstance(tracks, list) or not tracks:
        raise ValueError("a playlist needs [[tracks]] with title and artist")
    clean = []
    for number, track in enumerate(tracks, 1):
        if not isinstance(track, dict):
            raise ValueError(f"track {number} must be a table")
        unknown = set(track) - set(TRACK_KEYS)
        if unknown:
            raise ValueError(f"track {number}: unknown keys {', '.join(unknown)}")
        row = {k: str(track[k]).strip() for k in TRACK_KEYS if k in track}
        if not row.get("title") or not row.get("artist"):
            raise ValueError(f"track {number} needs title and artist")
        if "url" in row and not https_url(row["url"]):
            raise ValueError(f"track {number}: url must be an https link")
        clean.append({k: v for k, v in row.items() if v})
    share = share_link(str(manifest["title"]), source, clean)
    manifest = manifest | {"tracks": clean, "share": share}
    # The QR code is a resource like the cover. role = "qr" keeps it out of
    # the media (sorted-media.html).
    qr = [
        {"file": QR, "title": "QR code", "position": 0, "kind": "image", "role": "qr"}
    ]
    if not write_qr(share, bundle_dir / QR):
        qr = []
    if covers:
        cover = [{"file": covers[0].name, "title": manifest["title"]}]
        write_media_bundle(
            package, manifest | {"media": cover}, bundle_dir, published, qr
        )
    else:
        page = build_front_matter(manifest, qr, None)
        (bundle_dir / "index.md").write_text(page, encoding="utf-8")


# cwebp needs up to 0.8 GB for 35 Mpx (docs/manual.md 6.1). Larger images, and
# images of unknown size, run alone.
PARALLEL_MPX = 36
CGROUP = Path("/sys/fs/cgroup")


def cgroup_limit(name: str) -> list[str]:
    try:
        return (CGROUP / name).read_text().split()
    except OSError:
        return ["max"]


def worker_count() -> int:
    """Images converted at once: one per CPU of the pod limit, 1 GiB each.

    1 GiB of the limit stays free. EXHIB_WORKERS overrides.
    """
    if override := os.environ.get("EXHIB_WORKERS"):
        return max(1, int(override))
    workers = os.process_cpu_count() or 1
    cpu = cgroup_limit("cpu.max")
    if cpu[0] != "max":
        workers = min(workers, int(cpu[0]) // int(cpu[1]))
    memory = cgroup_limit("memory.max")
    if memory[0] != "max":
        workers = min(workers, int(memory[0]) // 1024**3 - 1)
    return max(1, workers)


def convert_all(
    sources: dict[int, Path],
    convert: Callable[[int], tuple[Path, ...]],
    progress: Path,
) -> dict[int, tuple[Path, ...]]:
    """Run ``convert`` for every source, by its index. Images run in parallel.

    Videos (ffmpeg has its own threads) and very large images (memory) run
    one at a time afterwards. The first error stops the rest.
    """
    images = [p for p in sources.values() if p.suffix.lower() in IMAGE_EXTS]
    sizes = megapixels(images)
    small = [
        i for i, p in sources.items() if sizes.get(p, PARALLEL_MPX + 1) <= PARALLEL_MPX
    ]
    alone = [i for i in sources if i not in set(small)]
    total = len(sources)
    results: dict[int, tuple[Path, ...]] = {}
    started = time.monotonic()

    def done(index: int, made: tuple[Path, ...]) -> None:
        results[index] = made
        progress.write_text(f"{len(results)}/{total}")
        print(
            f"[{len(results)}/{total}] {sources[index].name}"
            f" ({time.monotonic() - started:.0f} s)",
            flush=True,
        )

    if not sources:
        return results
    progress.write_text(f"0/{total}")
    workers = worker_count()
    print(f"Converting {total} files, {workers} at once", flush=True)
    with ThreadPoolExecutor(workers) as pool:
        futures = {pool.submit(convert, i): i for i in small}
        try:
            for future in as_completed(futures):
                done(futures[future], future.result())
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            raise
    for index in alone:
        done(index, convert(index))
    return results


def output_names(source: Path) -> list[str]:
    """The files a source becomes. Image masters (and posters) come last."""
    if source.suffix.lower() in VIDEO_EXTS:
        return [source.stem + ".webm", source.stem + "-poster.webp"]
    return [source.stem + ".webp"]


class Published:
    """The published version of an item: its original and its bundle.

    A file that did not change (same bytes, same rotate and crop) does not
    convert again: the new bundle links the published output.
    """

    def __init__(self, original: Path, bundle: Path) -> None:
        self.original, self.bundle = original, bundle
        self.edits: dict[str, tuple] = {}
        self.copies: dict[str, list[Path]] = {}
        try:
            manifest = read_manifest(original)
            media = manifest.get("media") or collect_media(original)
            edits = {str(e["file"]): parse_edit(e) for e in media}
        except OSError, ValueError, KeyError, TypeError:
            return  # Unreadable: convert everything.
        # Items published long ago can hold two sources of one stem. Whose
        # output survived is unknown, so neither counts.
        owners = Counter(n for f in edits for n in output_names(Path(f)))
        for file, edit in edits.items():
            if all(owners[n] == 1 for n in output_names(Path(file))):
                self.edits[file] = edit
        for path in bundle.iterdir() if bundle.is_dir() else []:
            if match := VARIANT.search(path.name):
                master = path.name[: match.start()] + ".webp"
                self.copies.setdefault(master, []).append(path)

    def reuse(
        self, file: str, source: Path, edit: tuple, target: Path
    ) -> tuple[Path, ...] | None:
        """Link the published output of ``source`` into ``target``, or None."""
        if self.edits.get(file) != edit:
            return None
        old = self.original / file
        if not old.is_file() or not (
            os.path.samefile(old, source) or filecmp.cmp(old, source, shallow=False)
        ):
            return None
        masters = [self.bundle / name for name in output_names(source)]
        if not all(m.is_file() and m.stat().st_size for m in masters):
            return None
        image = masters[-1]
        mark = f".{digest(image)}.w"
        copies = [c for c in self.copies.get(image.name, []) if mark in c.name]
        for path in [*masters, *copies]:
            link_or_copy(str(path), str(target / path.name))
        if not copies:
            make_variants(target / image.name)
        return tuple(target / m.name for m in masters)


def write_media_bundle(
    package: Path,
    manifest: dict,
    bundle_dir: Path,
    published: Published | None = None,
    extra_rows: list[dict] | None = None,
) -> None:
    kind = manifest["kind"]
    media = manifest.get("media")
    if media is None:
        media = collect_media(package)
    elif not isinstance(media, list) or not media:
        raise ValueError("manifest.toml: [[media]] must be a non-empty list")
    for old in ("order", "weight"):
        if any(old in entry for entry in media):
            raise ValueError(f"[[media]] {old} is renamed to position")

    converted = bundle_dir / ".converted"
    converted.mkdir()
    # Check every entry before the first conversion: a bad one fails at once.
    sources: list[Path] = []
    edits: list[tuple] = []
    outputs: dict[str, str] = {}
    # Keep the bundled artwork and its video previews at their original URLs.
    seed = APP / "content/series" / package.name
    bundled = {}
    if package.name == "placeholders" and (seed / "_index.md").is_file():
        front = tomllib.loads(
            (seed / "_index.md")
            .read_text()
            .strip()
            .removeprefix("+++")
            .removesuffix("+++")
        )
        bundled = {r["src"]: r.get("params", {}) for r in front["resources"]}
    originals = {}
    for entry in media:
        source = safe_relative(package, str(entry["file"]))
        if not source.is_file():
            raise ValueError(f"media file does not exist: {entry['file']}")
        ext = source.suffix.lower()
        if not media_type(source):
            raise ValueError(f"unsupported media type: {source.suffix}")
        edit = parse_edit(entry)
        if any(edit) and ext not in IMAGE_EXTS:
            raise ValueError(f"rotate and crop apply to images only: {entry['file']}")
        # The output is named after the stem. Two sources with one stem would
        # overwrite each other, and corrupt each other when run in parallel.
        names = output_names(source)
        if (
            source.name in bundled
            and not any(edit)
            and filecmp.cmp(source, seed / source.name, shallow=False)
        ):
            params = bundled[source.name]
            originals[len(sources)] = params
            names = [source.name] + [
                params[k] for k in ("poster", "preview") if k in params
            ]
        for name in names:
            if name in outputs:
                raise ValueError(
                    f"{outputs[name]} and {entry['file']} both become {name}: rename one"
                )
            outputs[name] = str(entry["file"])
        sources.append(source)
        edits.append(edit)

    def convert(index: int) -> tuple[Path, ...]:
        source = sources[index]
        if source.suffix.lower() in IMAGE_EXTS:
            image = convert_image(source, converted, *edits[index])
            made: tuple[Path, ...] = (image,)
        else:
            made = convert_video(source, converted)
            image = made[1]
        # Small lossy copies for grids, cards and stages.
        make_variants(image)
        return made

    results: dict[int, tuple[Path, ...]] = {}
    if published is not None:
        for index, entry in enumerate(media):
            if index in originals:
                continue
            made = published.reuse(
                str(entry["file"]), sources[index], edits[index], converted
            )
            if made:
                results[index] = made
        reused = len(results) + len(originals)
        print(f"{reused} of {len(media)} files did not change", flush=True)
    todo = {
        i: s for i, s in enumerate(sources) if i not in results and i not in originals
    }
    results |= convert_all(todo, convert, progress=package / PROGRESS)

    rows: list[dict] = []
    source_to_output: dict[str, str] = {}
    for index, entry in enumerate(media):
        source = sources[index]
        # Title: short name, defaults to the file name. Caption: optional
        # markdown text shown under the title in the detail panel.
        row = {
            "file": source.name,
            "title": str(entry.get("title") or humanize_stem(source.stem)),
            "position": int(entry.get("position", index + 1)),
        }
        caption = str(entry.get("caption") or "").strip()
        if index in originals:
            params = originals[index]
            shutil.copyfile(source, bundle_dir / source.name)
            rows.append({"kind": "image"} | params | row | {"caption": caption})
            for role in ("poster", "preview"):
                if name := params.get(role):
                    shutil.copyfile(seed / name, bundle_dir / name)
                    rows.append(row | {"file": name, "kind": "image", "role": role})
            source_to_output[source.name] = params.get("poster", source.name)
            continue
        made = results[index]
        row["file"] = made[0].name
        if len(made) == 1:
            rows.append(row | {"caption": caption, "kind": "image"})
        else:
            output, poster = made
            rows.append(
                row
                | {
                    "caption": caption,
                    "kind": "video",
                    "poster": poster.name,
                    "format": "WebM · VP9",
                    # The source dimensions can be storage-oriented (phone
                    # rotation metadata). Use the served WebM dimensions for
                    # layout so a wide clip cannot be put in a portrait box.
                    "ratio": video_aspect_ratio(output),
                    **probe_video(source),
                }
            )
            rows.append(row | {"file": poster.name, "kind": "image", "role": "poster"})
        source_to_output[source.name] = made[-1].name
    for file in converted.iterdir():
        shutil.move(str(file), bundle_dir / file.name)
    converted.rmdir()

    thumbnail_source = manifest.get("thumbnail")
    thumbnail = None
    if thumbnail_source:
        thumbnail = source_to_output.get(Path(str(thumbnail_source)).name)
        if not thumbnail:
            raise ValueError("thumbnail must refer to a listed media file")
    page_file = bundle_dir / ("_index.md" if kind == "series" else "index.md")
    page_file.write_text(
        build_front_matter(manifest, rows + (extra_rows or []), thumbnail),
        encoding="utf-8",
    )


# Marker from the web editor: the package replaces the published item of
# this kind (the text of the file) and slug.
REPLACE = ".replace"
ERROR = ".error"
# How far the conversion is ("23/67"). The web editor's list shows it.
PROGRESS = ".progress"
META = {REPLACE, ERROR, PROGRESS}


def link_or_copy(src: str, dst: str) -> None:
    # Hard links: the package is deleted right after, so the original keeps
    # the same inodes and an edit costs no disk.
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def publish_bundle(package: Path) -> None:
    manifest = read_manifest(package)
    kind = manifest["kind"]
    slug = package.name
    marker = package / REPLACE
    replace = current_kind(marker.read_text().strip()) if marker.is_file() else None
    if replace is not None and replace not in SECTIONS:
        raise ValueError(f"bad replace marker: {replace!r}")

    original_dir = ORIGINALS / kind / slug
    if original_dir.exists() and replace != kind:
        raise ValueError(f"an item with this slug already exists: {slug}")
    if replace and not (ORIGINALS / replace / slug).is_dir():
        raise ValueError(f"nothing to replace: {replace} {slug} is not published")
    original_dir.parent.mkdir(parents=True, exist_ok=True)
    original_pending = original_dir.parent / ("." + slug + ".pending")
    if original_pending.exists():
        raise ValueError(
            f"a previous processing attempt left a pending original for {slug}"
        )
    bundle_dir = CONTENT / SECTIONS[kind] / slug
    old_bundle = CONTENT / SECTIONS[replace] / slug if replace else None
    if bundle_dir.exists() and bundle_dir != old_bundle:
        # No upload original owns this bundle: it is left over from a
        # stopped attempt, seeded from the repo or added by hand. The
        # upload replaces it.
        shutil.rmtree(bundle_dir)
    # Build the new bundle off to the side; the old one stays live meanwhile.
    staging = DATA / ".bundle-next" / slug
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    backup = DATA / ".bundle-previous" / slug
    shutil.rmtree(backup, ignore_errors=True)
    swapped = False
    try:
        if kind == "writing":
            write_writing(package, manifest, staging)
        else:
            published = (
                Published(ORIGINALS / replace / slug, old_bundle)
                if replace and old_bundle
                else None
            )
            if kind == "playlist":
                write_playlist(package, manifest, staging, published)
            else:
                write_media_bundle(package, manifest, staging, published)
        shutil.copytree(
            package,
            original_pending,
            ignore=shutil.ignore_patterns(*META),
            copy_function=link_or_copy,
        )
        if old_bundle is not None and old_bundle.exists():
            backup.parent.mkdir(parents=True, exist_ok=True)
            old_bundle.rename(backup)
        bundle_dir.parent.mkdir(parents=True, exist_ok=True)
        staging.rename(bundle_dir)
        swapped = True
        build_and_publish()
    except Exception:
        if swapped:
            shutil.rmtree(bundle_dir, ignore_errors=True)
        if backup.exists() and old_bundle is not None:
            backup.rename(old_bundle)
        shutil.rmtree(staging, ignore_errors=True)
        shutil.rmtree(original_pending, ignore_errors=True)
        # Leave the incoming folder available for inspection/retry.
        raise
    shutil.rmtree(backup, ignore_errors=True)
    if replace:
        retire_original(ORIGINALS / replace / slug, original_pending)
    original_pending.rename(original_dir)
    shutil.rmtree(package)
    print(f"Published {kind} {slug}" + (" (replaced)" if replace else ""), flush=True)


def retire_original(old: Path, new: Path) -> None:
    """Remove the replaced original. Files the new version dropped go to the trash.

    A file the new version still has (same name and inode, or same bytes) is
    simply unlinked: the new original holds it.
    """
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    trash = TRASH / f"{stamp}-{old.parent.name}-{old.name}"
    for path in old.iterdir():
        kept = new / path.name
        same = False
        if path.is_file() and kept.is_file():
            same = os.path.samefile(path, kept) or (
                path.stat().st_size == kept.stat().st_size
                and path.read_bytes() == kept.read_bytes()
            )
        if path.is_file() and not same and path.name != "manifest.toml":
            trash.mkdir(parents=True, exist_ok=True)
            shutil.move(str(path), trash / path.name)
    if (old / "manifest.toml").is_file() and trash.exists():
        shutil.copy2(old / "manifest.toml", trash / "manifest.toml")
    shutil.rmtree(old)


def fail_package(package: Path, exc: Exception) -> None:
    """A failed upload goes back to the drafts (the web editor shows the error)."""
    (package / PROGRESS).unlink(missing_ok=True)
    (package / ERROR).write_text(f"{exc}\n")
    target = DRAFTS / package.name
    if not target.exists():
        DRAFTS.mkdir(parents=True, exist_ok=True)
        package.rename(target)
        return
    failed = package.parent / (".failed-" + package.name)
    shutil.rmtree(failed, ignore_errors=True)
    package.rename(failed)
