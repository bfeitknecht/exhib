# exhib manual

How to publish albums, pieces and mixtapes.
Commands are nushell. The `just` recipes set `KUBECONFIG` to `../infra/kubeconfig` (the infra repo root, next to this repo); this overrides `$env.KUBECONFIG`. Raw `kubectl` commands below need the same: `$env.KUBECONFIG = ("../infra/kubeconfig" | path expand)` from the exhib repo root.

Short form:

```nu
just new uploads/2026-11       # edit manifest.toml in the browser
just publish uploads/2026-11   # send it to the gallery
just admin logs                # watch it publish
```

## 1. The library

The library is the PVC `exhib-site`, mounted at `/data` in the pod. The image holds code and templates only. It holds no media.

```
/data
├── incoming/      upload inbox; the processor polls it every 3 s
│   └── .failed-*  uploads that failed; kept for inspection
├── content/       live Hugo content tree (page bundles); source of truth for the site
│   ├── albums/<slug>/_index.md + converted media
│   ├── pieces/<slug>/index.md + converted media
│   └── mixtapes/<slug>/index.md
├── originals/     private copies of every upload, never served
│   ├── album/<slug>/
│   ├── piece/<slug>/
│   └── mixtape/<slug>/
├── public/        Hugo output; SWS serves this at gallery.0xbf.ch
└── .hugo-resources/  Hugo resized previews; cache, safe to delete
```

What lives where:

| Thing                                   | Lives in                  | Goes live by                    |
| --------------------------------------- | ------------------------- | ------------------------------- |
| Templates, CSS, JS, processor, sws.toml | this repo, baked in image | `v*` tag, CI push, Keel restart |
| Albums, pieces, mixtapes                | PVC `/data/content`       | `just publish` or web editor    |
| Originals                               | PVC `/data/originals`     | never served                    |

On first boot, the processor copies `content/` to the empty library. It also adds missing section indexes on upgrades. It imports the Placeholders album into the editor once, including on existing volumes. Open `placeholders` at `exhib.internal` to change its tags, cover, order or captions. The editor keeps the original artwork and video previews. Later starts keep your edits.

On upgrade, the processor moves series to albums and playlists to mixtapes. It moves writings to pieces with `piece_type = "writing"`. A duplicate piece slug stops the migration before it moves any writing. Old URLs have no redirects.

## 1.1 The gallery editor on the web (`exhib.internal`)

The same editor as `just new` (section 2.1), in the browser, on the
gallery's own data. It opens only from the LAN or Tailscale, and only for the
authentik user `bf`.

- **The list** shows every item as a card with a small picture: drafts and
  items being published first (dashed), then the published ones. **find**
  filters by slug or kind. Click a card to edit it, or type a slug under
  **new item** and press **create**.
- **Editing** works exactly as in section 2.1: title, date (`DD/MM/YYYY`),
  description, tags, kind, sort, the media grid with order, titles, captions,
  cover, crop and rotate. Click a tile to open it in a dialog: **‹ ›** (or the
  arrow keys) step to the next item, **done** or Esc closes it (Esc leaves
  crop / rotate first). Drop images, videos and audio anywhere on the page (or tap the
  box under the grid to choose from Photos) to add them. **delete file** in the
  dialog removes one file. The gallery name at the top goes back to the list.
- **save** writes the draft. Nothing on the site changes yet. A draft lives in
  `/data/drafts/<slug>` and keeps until you publish or discard it, so you can
  edit in several sittings.
- **publish** sends the draft to the processor. The site shows the new version
  a few minutes later. Files you deleted move to `/data/trash/<time>-<kind>-<slug>`
  (with the old `manifest.toml`), never straight to nothing. If publishing
  fails, the item comes back as a draft with the error at the top.
- **discard draft** throws the draft away. A published item stays as it is; a
  new item is gone with its uploaded files.

Opening a published item makes its draft with hard links to the originals: no
extra disk, and the published originals are never written. Previews are
upright JPEGs (HEIC too), made on the server.

## 2. The upload folder

Every item is one folder. The folder name is the URL slug. Use lowercase letters, digits and hyphens (`evening-walks`, `2026-11`). The folder holds `manifest.toml` and the source files:

| Kind      | Source files                    | URL                 |
| --------- | ------------------------------- | ------------------- |
| `album`   | images and videos               | `/albums/<slug>/`   |
| `piece`   | Markdown, image, video or audio | `/pieces/<slug>/`   |
| `mixtape` | at most one image (the cover)   | `/mixtapes/<slug>/` |

Do not convert media. The processor does that.

### 2.1 Manifest editor (`just new`)

You do not need to write `manifest.toml` by hand. Put the source files in a slug folder under `uploads/`, then run the editor.

```
just new [folder] [-- [--port N] [--no-browser]]
```

| Argument       | Meaning                                                                         |
| -------------- | ------------------------------------------------------------------------------- |
| `[folder]`     | `uploads` (default) or one slug folder in it. Relative to where you run `just`. |
| `--port N`     | serve on port `N`. Default: any free port.                                      |
| `--no-browser` | do not open the browser. Open the printed URL yourself.                         |

```nu
just new                        # folder list of uploads/
just new uploads/bw             # opens bw directly
just new uploads -- --port 4321 # fixed URL: http://127.0.0.1:4321/
```

One server serves all of `uploads/`:

- **Path bar** (top left, `uploads/<slug>`): type or pick another folder and press Enter. The browser back button works. With unsaved changes it asks first.
- Only direct child folders of `uploads/` open. No other path is reachable (no `..`, no `/`, no hidden folders).
- A folder name that is not a lowercase slug opens with a warning. Rename it before upload.
- Starting on a slug folder (`just new uploads/bw`) uses its parent as the root.

It runs on your machine only and never talks to the cluster. It needs [uv](https://docs.astral.sh/uv/). It writes only `manifest.toml`, plus `body.md` for a piece. It never changes media files. Stop it with Ctrl-C.

On the page:

- **Kind**: album, piece or mixtape. The editor suggests piece for a single file, a Markdown body or audio. Select mixtape for a track list.
- **Type** (piece): enter any label. The page and its cards show this label.
- **Title, date, description, tags.** Date is `DD/MM/YYYY` (dots work too), time is 24h `HH:MM`, in the browser time zone (shown below the fields). **now** fills in the current minute. A click or Tab selects the whole field, so typing overwrites it; a second click places the caret. Type digits only: `15112026` gives `15/11/2026` and jumps to the time, `1830` gives `18:30`. Leaving a field pads it (`5/3/26` → `05/03/2026`, `930` → `09:30`). ↑/↓ step one day or minute; with Shift, one month or hour. Enter moves from date to time. The manifest stores local time with its offset, e.g. `2026-11-15T18:30:00+01:00`. Description is markdown. Tags: type and press Enter or comma; Backspace in the empty field removes the last one.
- **Card**: live preview of the homepage card: cover or mosaic, title, date, rendered description, tags.
- **Sort** (right of the media label): `position` or `date`. Saved as `sort`; `position` writes nothing.
- **Media grid** (album, piece): one tile per file, in position order. Badges show the `position` and `cover`. Excluded tiles are dimmed. Drag tiles to reorder. Click a tile to edit it.
- **Item editor** (below the grid, after a click): large preview, title (empty means the file name), caption (optional, markdown), `position` (1 comes first; a number past the end means last), include, ← / → to move, and **cover** (album only).
- **crop / rotate** (images only): opens the edit stage. ⟲ / ⟳ turn by 90°; the slider straightens by up to ±45° in 0.1° steps (double-click resets); the crop box drags and resizes (8 handles), `crop aspect` locks a ratio, `fit` crops away the empty corners of a straighten, `no crop` clears it. `Esc` or the button again leaves the edit stage. The tiles and the card show the edited picture. Videos cannot be edited (convert them first or rotate in the source).
- **Cover**: press **cover** to make this item the homepage cover; press it again for the mosaic of the first nine images. Pressing it on another item moves the cover. A cover is always included. A video cover shows its poster on the site.
- **Cover crop**: while the item is the cover, the large preview shows the card's 1:√2 frame. Drag it to choose the part shown on the card; the card preview follows. **center** resets it. An image with the card's aspect ratio has nothing to crop.
- **Body** (piece): the text, saved to `body.md` (or to the one `.md` file already in the folder).
- **save** (button or ⌘S): checks the values and writes `manifest.toml`. Errors show next to the button; nothing is written then. A ✓ shows when saved; any edit turns it back to `unsaved`. `[[media]]` tables (`file`, `title`, `caption`, `position`, `rotate`, `crop`) appear only if you excluded a file, changed the order, or set a title, caption or edit. `thumbnail_focus` appears only if the crop is not centered.

Full flow for one album:

```nu
just new                   # open bw from the list; set fields, cover, crop; ⌘S
just publish uploads/bw
just admin logs            # wait for "Published album bw"
```

### 2.2 Manifest keys

```toml
kind = "album"
title = "Evening walks"
date = 2026-11-07T18:30:00Z
```

| Key               | Required | Meaning                                                                                                                         |
| ----------------- | -------- | ------------------------------------------------------------------------------------------------------------------------------- |
| `kind`            | yes      | `"album"`, `"piece"` or `"mixtape"`                                                                                             |
| `piece_type`      | no       | Free text for a piece.                                                                                                          |
| `title`           | yes      | page title                                                                                                                      |
| `date`            | yes      | TOML datetime (not a string). No zone means UTC. Sets feed order, newest first.                                                 |
| `description`     | no       | markdown; shown in intro and cards, flattened in feeds and `<meta>`                                                             |
| `tags`            | no       | list of strings, e.g. `["evergrowing"]`. Use slug-like names.                                                                   |
| `thumbnail`       | no       | album only. File name of one source file. Without it, the card shows a mosaic.                                                  |
| `sort`            | no       | album and piece. `"position"` (default) or `"date"`. See below.                                                                 |
| `thumbnail_focus` | no       | album only, with `thumbnail`. Crop of the cover on the card: `[x, y]` in percent, as CSS `object-position`. Default `[50, 50]`. |
| `[[media]]`       | no       | album and piece. Per-file overrides. Without it, every supported file is included.                                              |

Without `[[media]]`:

- Every supported file in the folder becomes one item. Hidden files and unknown types are skipped.
- Order is numeric-aware filename order (`2-a.jpg` before `10-b.jpg`).
- Title comes from the file name: `01-paper-light.jpg` becomes "Paper light". No caption.

In the fullscreen view, the info panel starts with **Title** and, if set, **Caption**, then resolution, capture date and the image metadata (or format, frame rate and duration for a video). The title is also the image alt text.

With `[[media]]`, only the listed files are included:

```toml
[[media]]
file = "IMG_4012.HEIC"
title = "Street after rain"   # optional; falls back to the file name
caption = "Zurich, *late*."   # optional; markdown, shown under the title
position = 1                  # optional; falls back to list index
rotate = 90                    # optional; degrees clockwise, any number
crop = [0.1, 0.1, 0.8, 0.8]     # optional; fractions of the rotated image

[[media]]
file = "clip.mov"
```

`rotate` and `crop` redo the edits Apple Photos loses when you export an original. `rotate` is degrees clockwise, any number (`90`, `-90`, `3.5`). Whole quarter turns are exact. `crop` is `[x, y, width, height]` as fractions (0 to 1) of the **upright image after rotation** — of the bounding box that holds the tilted picture, so a straightened photo can be cropped past its empty corners. The processor decodes the source upright (EXIF orientation applied), applies the turn, then the crop, and writes the result as the lossless master; the small copies are made from it as usual. The editor draws the same frame, so what you see is what the cluster builds. Capture dates and the rest of the EXIF are kept.

`position` sets the place in the grid: lower comes first. It was called `weight`, then `order`. A manifest with either fails with `[[media]] weight is renamed to position` (or `order`). The editor reads both and writes `position`. Bundles already on the PVC with `weight` still sort correctly.

Order on the page. One order for every view: the grid, the fullscreen navigation (`<< n/m >>`, arrow keys), the piece stage and the homepage mosaic. Images and videos mix.

| `sort`                 | Order                                                                                                        |
| ---------------------- | ------------------------------------------------------------------------------------------------------------ |
| `"position"` (default) | `position` only. Capture dates are ignored.                                                                  |
| `"date"`               | capture date, oldest first: image EXIF date, video creation date. Items without a date follow by `position`. |

Use `sort = "date"` for dumps (e.g. a month of phone photos): no `[[media]]` needed, everything sorts chronologically. PNG exports from design tools usually have no capture date, so `date` mode falls back to position for them.

Supported media:

- Images: `jpg jpeg png webp avif tif tiff heic heif`
- Video: `mov mp4 m4v 3gp mkv webm`

## 3. Album

Example, a monthly snapshot:

```
2026-11/
├── manifest.toml
├── IMG_4001.HEIC
├── IMG_4002.HEIC
└── IMG_4003.MOV
```

```toml
kind = "album"
title = "November 2026"
date = 2026-11-30T12:00:00Z
tags = ["evergrowing"]
thumbnail = "IMG_4002.HEIC"
```

## 4. Pieces

Use `piece_type` for a label such as `"poem"`, `"essay"`, `"film"` or `"graphic design"`. The label does not control the layout. A piece needs a Markdown body, media or both. It shows the first ordered image or video, audio players and the body. Use an album for a grid.

Audio files (`.mp3`, `.m4a`, `.wav`, `.flac`, `.ogg`) are served as uploaded, including metadata. Use a format your listeners can play.

```toml
kind = "piece"
piece_type = "graphic design"
title = "Evening study"
date = 2026-11-01T00:00:00Z
description = "A short note about this work."
tags = ["design"]
```

### 4.1 Text pieces

```
field-notes/
├── manifest.toml
└── body.md
```

```toml
kind = "piece"
piece_type = "essay"
title = "Field notes"
date = 2026-11-08T12:00:00Z
description = "Optional summary. *Markdown* is supported."
tags = ["essay"]
```

```markdown
First line
Second line

A new stanza.
```

Rules:

- Use at most one `.md` file. The editor uses `body.md` by default.
- The body has no front matter. All metadata is in `manifest.toml`. A body that starts with `+++` or `---` fails the upload.
- Markdown. A single newline breaks the line (`white-space: pre-line`), so verse keeps its shape. A blank line starts a new paragraph or stanza.
- Raw HTML is dropped (`markup.goldmark.renderer.unsafe = false`).

Both editors have a body field for pieces.

## 5. Mixtapes

A mixtape page shows an optional cover, the track list and a share block: a QR code and links to polyphony (polyphony.0xbf.ch), one per service (Spotify, TIDAL, YouTube Music), plus the source link. The polyphony link carries the whole mixtape in its `#` fragment, so it never expires and nothing is stored. The listener picks a service there, signs in and imports the mixtape. Mixtapes show in the home feed (with the cover as the card image, else text only), in `/mixtapes/`, in `/tags/` and in the RSS and Atom feeds.

Share the mixtape in polyphony and copy the link. Then write the manifest:

```nu
just new uploads/night-drive --mixtape "https://polyphony.0xbf.ch/#v1.…"
just publish uploads/night-drive
```

`just new --mixtape` decodes the link (no network) and writes `manifest.toml`: the title, the current date, the source link and one `[[tracks]]` table per track. Edit the title, date, description and tags in the file. Run `just new --mixtape` again on the same folder to update the tracks; it keeps the title, date, description and tags.

```
night-drive/
├── manifest.toml
└── cover.jpg        optional, one image
```

```toml
kind = "mixtape"
title = "Night drive"
date = 2026-12-17T20:00:00Z
description = "For the long way home."
source = "https://open.spotify.com/playlist/<id>" # optional

[[tracks]]
title = "Song one"
artist = "Artist A"
album = "Album"       # optional
isrc = "USAAA0000001" # optional: exact match in polyphony
url = "https://open.spotify.com/track/<id>" # optional: links the title
```

Rules:

- The folder holds `manifest.toml` and at most one image (the cover). Other files fail the upload. The cover is converted like any image.
- `source` and a track `url` must be `https` links. Each track needs `title` and `artist`. Other track keys fail the upload.
- The processor builds the polyphony link and its QR code (`qr.svg`, with `qrencode`). A QR code holds about 2.9 KB: a long mixtape gets the links only.
- In either editor, select **mixtape**. Add or edit tracks. Use **up** and **down** to change their order. Add one cover image or leave the media grid empty. Publishing updates the Polyphony links and QR code.

## 6. Make it go live

The processor keeps only camera, lens, exposure, flash, capture time, **GPS** and the colour profile, and adds the nearest town and country (offline). **The position is published**: the detail panel shows the place and the coordinates. Remove the GPS from a photo before upload if it must stay private (Photos: Info > Location > Remove Location, or Options > Location off in the share sheet).

```nu
exiftool -G1 -a -s path/to/2026-11/IMG_4001.HEIC          # inspect
exiftool -GPS:all= -overwrite_original path/to/2026-11/*  # drop GPS
```

Upload and watch:

```nu
just publish path/to/2026-11
just admin logs
```

Success prints `Published album 2026-11` (or `piece`, `mixtape`). The page is live at `https://gallery.0xbf.ch/albums/2026-11/`. No commit, tag or image build is needed.

Video conversion is slow (lossless VP9 on the Pi). A minute of video can take many minutes. The site keeps serving the old build until the new build is complete.

### 6.1 Staging folder and size limits

Keep upload folders in `uploads/` at the repo root. Git and Docker ignore it. Do **not** put upload folders in `content/`: that only seeds an empty PVC, and it puts the files into git and the image.

```nu
just new uploads/bw
just publish uploads/bw
```

The pod has 2 GiB. Measured with a 2 GiB cap:

| Step                                | Peak memory                      |
| ----------------------------------- | -------------------------------- |
| `cwebp` on 4961×7016 RGBA (35 Mpx)  | 0.6–0.8 GB                       |
| `cwebp` on 7016×9921 RGBA (70 Mpx)  | 1.5 GB (too close; do not use)   |
| Hugo cold build with 35 Mpx posters | 1.5 GB (2 threads, `GOMEMLIMIT`) |

Keep images at or below about 35 Mpx (A2 at 300 dpi, 4961×7016). Downscale larger ones before upload:

```nu
sips --resampleHeightWidth 7016 4961 uploads/bw/abriss.png
```

If a step is killed for memory, the upload fails like any other (§8), and the site stays up. `EXHIB_HUGO_THREADS` (default `2`) and `EXHIB_HUGO_MEMLIMIT` (default `1GiB`) in the pod env tune the Hugo build.

Avoid `?`, `*`, `[` and `]` in file names. Hugo reads a resource `src` as a glob, so `??.png` matches other files and the image drops off the page.

### 6.2 Previews

The grid, the homepage cards and the piece stage show resized lossy WebP previews (1200 px wide; 2400 px for the piece stage) that Hugo makes at build time. The fullscreen view shows the lossless original and loads it only when opened. Previews are cached in `/data/.hugo-resources`, so a rebuild or pod restart reuses them. The first build after a new image makes all missing previews once.

Hugo does not build pages with a date in the future. A future-dated item appears only at the first rebuild after that date. Rebuilds happen on upload, `just admin rebuild` or pod restart.

Preview templates or a piece locally with repo content:

```nu
just serve   # http://127.0.0.1:8080
```

## 7. Change, replace or delete an item

Easiest: the web editor (section 1.1). Open the item, change anything,
publish. The rest of this section is the manual way.

A slug can be uploaded once. A second upload with the same slug fails with `an item with this slug already exists`. To replace or delete, remove the bundle and the original, then rebuild:

```nu
kubectl -n exhib exec deploy/exhib -- rm -rf /data/content/albums/2026-11 /data/originals/album/2026-11
just admin rebuild
```

Section and original folders: `albums` / `album`, `pieces` / `piece`, `mixtapes` / `mixtape`.

A bundle with no upload original (seeded from the repo or added by hand) is replaced by an upload with the same slug.

The small image copies (`<stem>.<hash>.w480.webp` and so on) are made when an upload is processed. An item that has none (uploaded before they existed, or added by hand) is served with Hugo resizes, which is slow to build and large for big sources. Run `just admin variants` to create the missing copies for every image and rebuild. It handles one image at a time and is safe to re-run.

Items published before 2026-11-25 still carry all source metadata (Apple MakerNote and so on) and no place name. Run `just admin metadata` once: it reduces every published image to the kept set, takes the colour profile from the original, adds the place, renames the small copies to the new hash (no re-encode) and rebuilds. Safe to re-run.

For a text-only fix (title, description, tags), you can also edit the front matter of `/data/content/<section>/<slug>/_index.md` (or `index.md`) in place, then `just admin rebuild`. Keep the `[[resources]]` blocks. They are generated.

A pod restart also rebuilds (the processor builds on boot), but the `Recreate` strategy gives a short outage. Prefer `just admin rebuild`.

## 8. When an upload fails

The processor logs `Upload <slug> failed: <reason>` and renames the folder to `/data/incoming/.failed-<slug>`. It removes the partial bundle and the pending original. The live site is not changed.

```nu
kubectl -n exhib exec deploy/exhib -- ls -a /data/incoming
```

To retry: fix the cause in your local folder, delete the failed copy, upload again.

```nu
kubectl -n exhib exec deploy/exhib -- rm -rf /data/incoming/.failed-2026-11
just publish path/to/2026-11
```

Common reasons:

- `date` written as a string (`"2026-11-07"`).
- Slug with uppercase or underscores.
- `thumbnail` names a file not in the upload.
- An album without media or a piece without media or text.
- A piece with several `.md` files or front matter in the body.
- `[[media]]` uses `weight` or `order` instead of `position`.

## 9. How the pipeline works

There is no uploader sidecar. It was a busybox container that slept. Its only job was to be an `exec` target with a writable `/data`. It did no conversion. Conversion, Hugo and front matter are in the processor. The pod is now one container, and `just publish` execs into it.

The container runs `exhib serve` (the `exhib` package, Python 3.15). The supervisor (`src/exhib/supervisor.py`) creates the `/data` directories, then starts three children:

- `static-web-server`: serves `/data/public` on `8080`, `/health` for probes, `Cache-Control: no-cache` on all responses.
- `exhib watch`: the ingest loop.
- `exhib web`: the gallery editor on `8081` (`exhib.internal`, §1.1).

If one child exits, the supervisor stops the others and exits with its code (a signal N gives `128 + N`). Kubernetes then restarts the pod.

Upload path, step by step:

1. **Transfer** (`just publish`, on your machine). Checks slug and `manifest.toml`. Refuses if `/data/incoming/<slug>` is already queued. Streams the folder as tar (no macOS xattrs, no `.DS_Store`) through `kubectl exec` into `/data/incoming/.upload-<slug>-<epoch>`. Then `mv` to `/data/incoming/<slug>`. The hidden name hides the partial copy from the processor. The `mv` is atomic, so the processor sees only complete folders.
2. **Detect** (`exhib/watch.py`). Every 3 s, takes non-hidden folders in `/data/incoming`, sorted, one at a time.
3. **Validate** (`exhib/bundle.py: read_manifest`, `publish_bundle`). Slug format, `kind`, `title`, TOML datetime `date`, no existing `/data/originals/<kind>/<slug>`.
4. **Write the bundle** in `/data/content/<section>/<slug>/`:
   - Mixtape (`write_mixtape`): checks `source` and the `[[tracks]]`, builds the polyphony share link and `qr.svg`, converts the cover (if any) like a piece, then writes `index.md` with the tracks in the front matter.
   - Album or piece (`write_media_bundle`): converts images and videos, copies audio and adds the optional Markdown body to a piece.
     - Images: `cwebp -lossless -exact -m 4 -q 50` to WebP (the pixels are exact at any effort; this one is faster than `-m 6` and not larger). HEIC/HEIF decode first with `heif-convert`; AVIF via `ffmpeg`. Then `exhib/metadata.py` replaces all metadata with the kept set from the source (camera, lens, exposure, flash, dates, GPS, orientation, ICC profile) and adds XMP City and Country from the GPS (`exhib/places.py`, offline GeoNames table).
     - Video: `ffmpeg` to WebM. Quality-targeted VP9 (`-crf 32 -b:v 0 -deadline good -cpu-used 4 -row-mt 1`): camera footage defeats lossless compression, and a 10 MB clip became 550 MB. The long side is capped at 1920 px (never upscaled; current phone clips are 1080p, so nothing is scaled). 10-bit HLG sources stay 10-bit VP9, so HDR clips keep their look; 8-bit sources become `yuv420p`. Only the first decodable audio track is mapped: phone clips carry audio tracks with no decoder (Apple spatial sound, `apac`), sometimes first. Opus 128k audio, metadata kept. Poster: frame at 1 s (falls back to frame 0) from the converted WebM, to lossless WebP, with its orientation reset so its dimensions match the served pixels.
     - Small copies (`exhib/variants.py`): after conversion, each image gets lossy WebP copies (480/960/1920/2880 px, q80) and a 24 px blur, named `<stem>.<hash>.w<width>.webp`. Templates link the copies; Hugo resizes nothing at build time.
     - Reuse: when an item is published again, a file with the same bytes, `rotate` and `crop` as the published original is not converted: the new bundle hard-links its published output. A changed caption, order, title or cover converts nothing. To force one file, change it or its edit; to force all, delete the item (§7) and publish it as new.
     - Order: images run in parallel, one per CPU of the pod limit and one per GiB of its memory limit (1 GiB stays free); 2 CPU and 3 GiB give two. `EXHIB_WORKERS` overrides. Videos, and images above 36 Mpx, run one at a time afterwards. The log prints `[23/67] name (seconds)`, the web editor's list shows `publishing… 23/67`. Two files with the same stem (`a.jpg` and `a.png`) are refused: both would become `a.webp`.
     - Video facts: `ffprobe` (JSON) for resolution, frame rate, duration, capture date (`com.apple.quicktime.creationdate`, else `creation_time`). Falls back to parsing the `ffmpeg -i` banner. The converted WebM dimensions also provide the stored aspect ratio. Format is fixed `WebM · VP9`.
5. **Front matter** (`build_front_matter`). TOML `+++` block: `title`, `date` (UTC offset), optional `description`, `tags`, `thumbnail` (mapped to the converted file; a video maps to its poster), `thumbnail_focus`. Media bundles get one `[[resources]]` per output file with `params.position` and `params.kind`. Videos also get `format`, `resolution`, `framerate`, `duration`, `ratio`, `poster`. Each poster is its own resource with `role = "poster"`, so templates hide it from the grid.
6. **Keep original.** Copies the upload folder to `/data/originals/<kind>/.<slug>.pending`.
7. **Build** (`build_and_publish`). `hugo --source /app --contentDir /data/content --destination /data/.public-next --minify`. Templates come from the image; content from the PVC. Hugo reads EXIF from the WebP files at build time for the metadata list and ordering.
8. **Swap.** Renames `public` to `.public-previous`, `.public-next` to `public`, deletes the old one. SWS never serves a half-written site. On a failed rename it restores the old one.
9. **Commit.** Renames the pending original to `/data/originals/<kind>/<slug>` and deletes the inbox folder.

Any error in steps 3 to 8 removes the bundle and pending original and parks the upload as `.failed-<slug>` (§8).

`just admin rebuild` runs steps 7 and 8 only (`exhib rebuild`).

Generated front matter for an album with one image and one video. With `sort = "date"` the block also has `sort = "date"`; a video with a capture date gets `date = "…"` in its params:

```toml
+++
title = "November 2026"
date = 2026-11-30T12:00:00+00:00
tags = ["evergrowing"]
thumbnail = "IMG_4002.webp"

[[resources]]
src = "IMG_4002.webp"
title = "IMG 4002"
[resources.params]
position = 1
kind = "image"

[[resources]]
src = "IMG_4003.webm"
title = "IMG 4003"
[resources.params]
position = 2
kind = "video"
format = "WebM · VP9"
resolution = "1920×1080"
framerate = "30 fps"
duration = "12 s"
ratio = "1.777777778"
poster = "IMG_4003-poster.webp"

[[resources]]
src = "IMG_4003-poster.webp"
title = "IMG 4003"
[resources.params]
position = 2
kind = "image"
role = "poster"
+++
```

Generated `index.md` for a text piece:

```markdown
+++
piece_type = "essay"
title = "Field notes"
date = 2026-11-08T12:00:00+00:00
description = "Optional summary. *Markdown* is supported."
tags = ["essay"]
+++

First line
Second line

A new stanza.
```

## 10. Develop and release

Python is 3.15, managed by uv. One uv project at the repo root: the package `exhib` in `src/exhib/`, no third-party dependencies, one command `exhib`:

| Command          | Runs where   | Does                                                                                                   |
| ---------------- | ------------ | ------------------------------------------------------------------------------------------------------ |
| `exhib serve`    | image        | the supervisor (image `ENTRYPOINT`)                                                                    |
| `exhib watch`    | image        | the ingest loop                                                                                        |
| `exhib rebuild`  | image        | rebuild the site once (`just admin rebuild`)                                                           |
| `exhib variants` | image        | missing small copies, then rebuild (`just admin variants`)                                             |
| `exhib metadata` | image        | published images to the kept metadata (`just admin metadata`)                                          |
| `exhib upright`  | image        | published images with a rotation tag turned upright; lists edited ones to check (`just admin upright`) |
| `exhib web`      | image        | the gallery editor on the PVC (`exhib.internal`)                                                       |
| `exhib edit`     | your machine | the manifest editor on `uploads/` (`just new`)                                                         |

Modules: `rules` (extensions, kinds, slug rule, default titles: shared by the processor and the editor), `paths`, `media`, `variants`, `bundle`, `watch`, `supervisor`, `web`, and `editor/` (`index.html`, `manifest`, `server`, `local`). `docs/` is not in the image (`.dockerignore`).

```nu
just check                       # ruff format check, ruff lint, Hugo build
just build --image               # the image for this machine (smoke test)
$env.EXHIB_DATA = (mktemp -d); uv run exhib rebuild   # needs hugo
```

The image is `python:3.15-alpine3.25` plus uv, Hugo extended, SWS, FFmpeg, libwebp, libheif and exiftool. `uv sync --frozen` installs the package into `/app/.venv` at build time; `/app/.venv/bin` is on `PATH`, so `kubectl exec deploy/exhib -- exhib rebuild` works.

Release: commit and push, then `just release --patch` (or `--minor`, `--major`). It tags the next version. CI publishes `ghcr.io/bfeitknecht/exhib:latest` and `:<tag>`. Keel sees the new digest and restarts the pod. On boot the processor rebuilds `/data/public` with the new templates. Content on the PVC is untouched.

Infra contract (`bfeitknecht/infra`, `kubernetes/applications/exhib/`): one container, image `ENTRYPOINT` (no `command`), port `8080`, probes on `/health`, `/data` read-write. Keep these stable, or change infra in step.

## 11. Known gaps

- Uploaded videos get no animated `preview` WebP. Grid tiles fall back to an autoplaying `<video>`. The placeholder previews were made by hand.
- No in-place update of an uploaded item; delete and re-upload (§7).
- No k8up Schedule for exhib. `/data/originals` holds the only copy of uploaded originals and Markdown bodies.
