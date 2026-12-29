"""The processor loop: watch the inbox and publish uploads.

``exhib watch`` runs it forever. ``exhib rebuild`` and ``exhib variants``
are the one-shot jobs (``just admin rebuild``, ``just admin variants``).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path


from .bundle import POLYPHONY, build_and_publish, fail_package, publish_bundle, write_qr
from .editor import manifest
from .media import orientation, turn_master_upright
from .metadata import keep
from .paths import APP, CONTENT, INCOMING, ORIGINALS, POLL_SECONDS, PUBLIC
from .rules import SECTIONS, media_type, toml_string
from .variants import digest, is_candidate, make_all, make_variants


def update_page(page: Path, text: str) -> None:
    tmp = page.with_name("." + page.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(page)


def import_placeholders() -> None:
    """Give the bundled album an editable original once, also on old volumes."""
    folder = CONTENT / "albums/placeholders"
    page = folder / "_index.md"
    original = ORIGINALS / "album/placeholders"
    if original.exists() or not page.is_file():
        return
    text = page.read_text()
    data = tomllib.loads(text.removeprefix("+++").split("\n+++", 1)[0])
    original.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=original.parent, prefix=".seed-") as tmp:
        draft = Path(tmp) / folder.name
        draft.mkdir()
        items = []
        for row in data["resources"]:
            params = row.get("params", {})
            if params.get("role") in {"poster", "preview"}:
                continue
            name = row["src"]
            if Path(name).name != name or not media_type(folder / name):
                raise ValueError(f"Invalid placeholder file: {name}")
            os.link(folder / name, draft / name)
            items.append(
                dict(
                    name=name,
                    title=row.get("title"),
                    caption=params.get("caption"),
                    included=True,
                    position=params.get("position", len(items) + 1),
                )
            )
        data["items"] = sorted(items, key=lambda item: item["position"])
        data["date"] = manifest.iso(data["date"])
        data["kind"] = "album"
        if "2026" in data.get("tags", []):
            data["tags"].remove("2026")
            tags = ", ".join(toml_string(t) for t in data["tags"])
            update_page(
                page,
                re.sub(
                    r"(?m)^tags[ \t]*=.*$", lambda _: f"tags = [{tags}]", text, count=1
                ),
            )
        manifest.save(draft, data)
        draft.rename(original)


def migrate_writings() -> None:
    # Check both trees before moving any slug. Keep the old section index outside Hugo.
    moves = []
    for source, target in (
        (CONTENT / "writings", CONTENT / "pieces"),
        (ORIGINALS / "writing", ORIGINALS / "piece"),
    ):
        if not source.exists():
            continue
        for item in source.iterdir():
            if item.is_dir():
                dest = target / item.name
                if dest.exists():
                    raise FileExistsError(f"Cannot move {item} to {dest}")
                moves.append((item, dest))
    for item, dest in moves:
        page = item / "index.md"
        if item.parent == CONTENT / "writings" and page.is_file():
            text = page.read_text()
            if not text.startswith("+++\n"):
                raise ValueError(f"Expected TOML front matter in {page}")
            if not text.startswith("+++\npiece_type = "):
                update_page(page, '+++\npiece_type = "writing"\n' + text[4:])
        dest.parent.mkdir(exist_ok=True)
        item.rename(dest)
    old = CONTENT / "writings"
    if old.exists():
        old.rename(CONTENT.parent / ".writings")


def prepare_library() -> None:
    for path in (INCOMING, CONTENT, ORIGINALS, PUBLIC):
        path.mkdir(parents=True, exist_ok=True)
    # On first boot, seed the persistent content tree from the repository.
    seed = APP / "content"
    if not any(CONTENT.iterdir()) and seed.is_dir():
        shutil.copytree(seed, CONTENT, dirs_exist_ok=True)
    for root, old, new in (
        (CONTENT, "collections", "albums"),
        (CONTENT, "series", "albums"),
        (CONTENT, "playlists", "mixtapes"),
        (ORIGINALS, "collection", "album"),
        (ORIGINALS, "series", "album"),
        (ORIGINALS, "playlist", "mixtape"),
    ):
        source, target = root / old, root / new
        if source.exists():
            if target.exists():
                raise FileExistsError(f"Cannot merge {source} into {target}")
            source.rename(target)
    for section, titles in (
        ("albums", ("Collections", "Series")),
        ("mixtapes", ("Playlists",)),
    ):
        index = CONTENT / section / "_index.md"
        if index.is_file():
            text = index.read_text()
            for title in titles:
                if f'title = "{title}"' in text:
                    update_page(
                        index,
                        text.replace(
                            f'title = "{title}"', f'title = "{section.title()}"', 1
                        ),
                    )
    migrate_writings()
    # Published mixtapes keep the old host in both the page and its QR code.
    for page in CONTENT.glob("mixtapes/*/index.md"):
        text = page.read_text()
        old_host = 'share = "https://audiopoly.0xbf.ch/'
        if old_host in text:
            text = text.replace(old_host, f'share = "{POLYPHONY}', 1)
            qr = page.with_name("qr.svg")
            if qr.exists():
                link = tomllib.loads(text.split("\n+++", 1)[0].removeprefix("+++"))[
                    "share"
                ]
                tmp = qr.with_suffix(".tmp")
                if not write_qr(link, tmp):
                    raise ValueError(f"Cannot update {qr}")
                tmp.replace(qr)
            update_page(page, text)
    # A section added after the first boot still needs its index page, or
    # its link in the navigation leads nowhere until the first upload.
    for section in SECTIONS.values():
        page = CONTENT / section / "_index.md"
        if (seed / section / "_index.md").is_file() and not page.exists():
            page.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(seed / section / "_index.md", page)
    import_placeholders()


def main() -> None:
    # Conversions use every CPU of the pod. SWS and the editor go first.
    os.nice(10)
    prepare_library()
    build_and_publish()
    while True:
        packages = sorted(
            p for p in INCOMING.iterdir() if p.is_dir() and not p.name.startswith(".")
        )
        for package in packages:
            try:
                publish_bundle(package)
            except Exception as exc:
                print(
                    f"Upload {package.name} failed: {exc}", file=sys.stderr, flush=True
                )
                # Do not retry a malformed package in a tight loop. It goes
                # back to the drafts with the error (the web editor shows it).
                try:
                    fail_package(package, exc)
                except OSError:
                    pass
        time.sleep(POLL_SECONDS)


def rebuild() -> None:
    build_and_publish()


def variants() -> None:
    made = make_all(CONTENT)
    print(f"{made} copies made", flush=True)
    build_and_publish()


def original_of(master: Path) -> Path | None:
    """The uploaded source of a master, from /data/originals, if it is there."""
    section, slug = master.parent.parent.name, master.parent.name
    kind = {v: k for k, v in SECTIONS.items()}.get(section)
    folder = ORIGINALS / kind / slug if kind else None
    if folder is None or not folder.is_dir():
        return None
    stem = master.stem.removesuffix("-poster")
    for path in sorted(folder.iterdir()):
        if path.stem == stem and media_type(path):
            return path
    return None


def metadata() -> None:
    """Bring every published image to the kept metadata (exhib.metadata).

    The colour profile comes from the uploaded original when it is still
    there; every other tag from the master itself. The pixels do not
    change, so the small copies are renamed to the new hash, not encoded
    again. Safe to re-run.
    """
    masters = sorted(p for p in CONTENT.rglob("*.webp") if is_candidate(p))
    for index, master in enumerate(masters, 1):
        keep(master, master)
        original = original_of(master)
        if original is not None and media_type(original) == "image":
            subprocess.run(
                ["exiftool", "-q", "-m", "-overwrite_original"]
                + ["-tagsFromFile", str(original), "-ICC_Profile", str(master)],
                check=False,
            )
        # Same pixels, new bytes: the copies stay valid under the new hash.
        new = digest(master)
        own = re.compile(re.escape(master.stem) + r"\.([0-9a-f]{8})\.(w\d+)\.webp")
        for copy in master.parent.iterdir():
            match = own.fullmatch(copy.name)
            if match and match[1] != new:
                copy.rename(copy.with_name(f"{master.stem}.{new}.{match[2]}.webp"))
        print(f"[{index}/{len(masters)}] {master.relative_to(CONTENT)}", flush=True)
    build_and_publish()


def upright() -> None:
    """Turn published images with an Orientation tag upright, with new copies.

    Edited images (rotate or crop in the manifest) whose original has a tag
    may be turned or cropped wrongly in their pixels. They are only listed:
    check them in the editor and publish again. Safe to re-run.
    """
    for master in sorted(p for p in CONTENT.rglob("*.webp") if is_candidate(p)):
        if turn_master_upright(master):
            make_variants(master)
            print(f"turned {master.relative_to(CONTENT)}", flush=True)
    for path in sorted(ORIGINALS.glob("*/*/manifest.toml")):
        for entry in tomllib.loads(path.read_text()).get("media") or []:
            source = path.parent / str(entry.get("file"))
            edited = entry.get("rotate") or entry.get("crop")
            if edited and source.is_file() and orientation(source) != 1:
                heic = source.suffix.lower() in {".heic", ".heif"}
                if not heic and media_type(source) == "image":
                    print(f"check {source.relative_to(ORIGINALS)}", flush=True)
    build_and_publish()
