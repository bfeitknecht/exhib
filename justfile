# The commands for this repository.

# Folder paths are relative to the directory you run `just` from.
# kubectl uses the cluster kubeconfig in the infra repo root, next to this repo.
export KUBECONFIG := justfile_directory() / ".." / "infra" / "kubeconfig"

# List the recipes
default:
    @just --list

# Open the manifest editor on uploads/ (or on one slug folder in it). Flags: --port N, --no-browser.
manifest folder="uploads" *flags:
    #!/usr/bin/env bash
    set -euo pipefail
    cd "{{ invocation_directory() }}"
    FOLDER="{{ folder }}"
    # Run from anywhere: fall back to uploads/ next to this justfile.
    [[ -d "$FOLDER" ]] || FOLDER="{{ justfile_directory() }}/{{ folder }}"
    [[ -d "$FOLDER" ]] || { echo "Not a folder: {{ folder }}" >&2; exit 2; }
    exec uv run --quiet --project "{{ justfile_directory() }}" \
      exhib edit "$(cd "$FOLDER" && pwd)" {{ flags }}

# Write the manifest of a mixtape from a polyphony share link. Run again to update the tracks.
mixtape link folder:
    #!/usr/bin/env bash
    set -euo pipefail
    cd "{{ invocation_directory() }}"
    exec uv run --quiet --project "{{ justfile_directory() }}" exhib mixtape "{{ link }}" "{{ folder }}"

# Upload a slug folder (manifest.toml plus media or a Markdown body). Needs kubectl for the cluster.
upload folder:
    #!/usr/bin/env bash
    set -euo pipefail
    cd "{{ invocation_directory() }}"
    PACKAGE="{{ folder }}"
    if [[ ! -d "$PACKAGE" ]]; then
      echo "Usage: just upload path/to/slug-folder" >&2
      exit 2
    fi
    PACKAGE="$(cd "$PACKAGE" && pwd)"
    SLUG="$(basename "$PACKAGE")"
    [[ -f "$PACKAGE/manifest.toml" ]] || { echo "manifest.toml is required. Run: just manifest {{ folder }}" >&2; exit 2; }
    [[ "$SLUG" =~ ^[a-z0-9]+(-[a-z0-9]+)*$ ]] || { echo "Folder name must be a lowercase slug (letters, numbers, hyphens)." >&2; exit 2; }
    command -v kubectl >/dev/null || { echo "kubectl is required." >&2; exit 1; }
    [[ -f "$KUBECONFIG" ]] || { echo "No kubeconfig at $KUBECONFIG (infra repo root)." >&2; exit 1; }

    POD="$(kubectl -n exhib get pods -l app.kubernetes.io/name=exhib -o jsonpath='{.items[0].metadata.name}')"
    [[ -n "$POD" ]] || { echo "No exhib pod found in namespace exhib." >&2; exit 1; }
    REMOTE="/data/incoming/.upload-${SLUG}-$(date +%s)"
    DEST="/data/incoming/${SLUG}"
    if ! kubectl -n exhib exec "$POD" -- test ! -e "$DEST"; then
      echo "An upload with slug '$SLUG' is already queued." >&2
      exit 1
    fi
    kubectl -n exhib exec "$POD" -- mkdir -p "$REMOTE"
    COPYFILE_DISABLE=1 tar -C "$PACKAGE" --no-xattrs --exclude=.DS_Store -cf - . | kubectl -n exhib exec -i "$POD" -- tar -xf - -C "$REMOTE"
    kubectl -n exhib exec "$POD" -- mv "$REMOTE" "$DEST"
    echo "Queued $SLUG. Follow with: just logs"

# Follow the processor and web server logs.
logs:
    kubectl -n exhib logs deploy/exhib -f

# Rebuild the live site from /data/content (after a manual edit on the PVC).
rebuild:
    kubectl -n exhib exec deploy/exhib -- exhib rebuild

# Format every file (treefmt.toml). `just fmt --check` only reports.
fmt *flags:
    treefmt {{ if flags == "--check" { "--ci" } else { flags } }}

# Lint (ruff)
lint:
    ruff check src

# Build the site in a temporary directory
test:
    #!/usr/bin/env bash
    set -euo pipefail
    tmp="$(mktemp -d)"
    trap 'rm -rf "${tmp}"' EXIT
    hugo --quiet --destination "${tmp}"

# Everything CI runs: format check, lint, site build
check: (fmt "--check") lint test

# Build the image for the local architecture (smoke test before a release).
image:
    docker buildx build --load -t exhib:dev .

# Tag vX.Y.Z from pyproject.toml and push (CI publishes the image). --check only validates.
release *flags:
    #!/usr/bin/env bash
    set -euo pipefail
    version="$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -1)"
    tag="v${version}"
    [[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "release: pyproject.toml version '$version' is not X.Y.Z" >&2; exit 1; }
    ! git rev-parse -q --verify "refs/tags/$tag" >/dev/null || { echo "release: tag $tag exists; bump pyproject.toml" >&2; exit 1; }
    [[ -z "$(git status --porcelain)" ]] || { echo "release: working tree is not clean; commit first" >&2; exit 1; }
    git fetch -q origin
    [[ "$(git rev-parse HEAD)" == "$(git rev-parse @{u})" ]] || { echo "release: HEAD differs from upstream; push or pull first" >&2; exit 1; }
    just check
    if [[ "{{ flags }}" == *--check* ]]; then echo "$tag is ready"; exit 0; fi
    git tag -a "$tag" -m "Release $version"
    git push origin "$tag"
    echo "release: pushed $tag; CI publishes ghcr.io/bfeitknecht/exhib"

# Make the small lossy copies for every image that lacks them, then rebuild. Safe to re-run.
variants:
    kubectl -n exhib exec deploy/exhib -- exhib variants

# Reduce every published image to the kept metadata, add place names, then rebuild. Safe to re-run.
metadata:
    kubectl -n exhib exec deploy/exhib -- exhib metadata

# Turn published images with a rotation tag upright (small copies lay sideways), then rebuild. Safe to re-run.
upright:
    kubectl -n exhib exec deploy/exhib -- exhib upright

# Preview the site with the repository content and live reload on http://127.0.0.1:8080
[arg("port", long)]
serve port="8080":
    hugo server --bind 127.0.0.1 --port {{ quote(port) }}
