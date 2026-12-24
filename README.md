# exhib

The gallery at [gallery.0xbf.ch](https://gallery.0xbf.ch): albums, pieces,
mixtapes and tags. Hugo builds static pages. The only JavaScript is a small keyboard
script for the viewer.

```mermaid
flowchart LR
  up[just upload or web editor] --> inbox[(incoming)]
  inbox --> proc[processor: convert, read metadata]
  proc --> orig[(originals, private)]
  proc --> bundle[(Hugo page bundles)]
  bundle --> hugo[Hugo] --> public[(public)] --> sws[static-web-server]
```

One container runs the server, the processor and the editor. New content does
not need a new image.

## Publish

Put the media or Markdown body in a folder with a lowercase slug name. Add `manifest.toml`:

```toml
kind = "album" # or "piece" or "mixtape"
title = "Evening walks"
date = 2026-11-07T18:30:00Z
```

Pieces accept a free-text `piece_type`, such as `"poem"` or `"graphic design"`.

```sh
just manifest path/to/folder   # edit the manifest in a browser
just upload path/to/folder     # send it to the cluster
```

> [!WARNING]
> The site publishes the kept metadata, **GPS included**. Remove private fields
> from the file before the upload: `exiftool -GPS:all= photo.jpg`. Examine XMP too.

## Develop

```sh
just serve     # preview with the repository content
just check     # format, lint, Hugo build
just image     # build the image locally
just release   # tag the version from pyproject.toml
```

You need Hugo Extended, `uv` and `just`.

## Layout

```text
content/     sample content and placeholders
layouts/     Hugo templates
static/      CSS, fonts, icons, keyboard script
src/exhib/   processor, editor, supervisor (Python)
sws.toml     web server configuration
```

## Documentation

- [docs/manual.md](docs/manual.md): uploads, manifest keys, failures, releases
- [docs/design.md](docs/design.md): templates, styling, content model, metadata, hosting
- Deployment: [infra](https://github.com/bfeitknecht/infra), `kubernetes/applications/exhib`

## Credits

Place names: [GeoNames](https://www.geonames.org), CC BY 4.0. To refresh them,
see `src/exhib/places.py`.
