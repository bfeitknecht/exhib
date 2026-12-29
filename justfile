# The commands for this repository.

# kubectl uses the cluster kubeconfig in the infra repo root, next to this repo.
export KUBECONFIG := justfile_directory() / ".." / "infra" / "kubeconfig"

# List the commands
default:
    @just --list

# Serve the site with the repository content and live reload on http://127.0.0.1:8080
[arg("port", long)]
serve port="8080":
    hugo server --bind 127.0.0.1 --port {{ quote(port) }}

# Build the site in public/. --image: build the container image.
[arg("image", long, value="yes")]
build image="":
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ -z "{{ image }}" ]]; then
        hugo --quiet
        exit
    fi
    docker buildx build --load -t exhib:dev .

# Create or edit a gallery folder: opens the manifest editor. --mixtape LINK: write it from a polyphony link. Editor flags: --port N, --no-browser after --
[arg("mixtape", long)]
new folder="uploads" mixtape="" *flags:
    #!/usr/bin/env bash
    set -euo pipefail
    cd "{{ invocation_directory() }}"
    if [[ -n {{ quote(mixtape) }} ]]; then
        exec uv run --quiet --project "{{ justfile_directory() }}" exhib mixtape {{ quote(mixtape) }} "{{ folder }}"
    fi
    FOLDER="{{ folder }}"
    # Run from anywhere: fall back to uploads/ next to this justfile.
    [[ -d "$FOLDER" ]] || FOLDER="{{ justfile_directory() }}/{{ folder }}"
    [[ -d "$FOLDER" ]] || { echo "Not a folder: {{ folder }}" >&2; exit 2; }
    exec uv run --quiet --project "{{ justfile_directory() }}" \
      exhib edit "$(cd "$FOLDER" && pwd)" {{ flags }}

# Format every file (treefmt.toml). --check only reports.
[arg("check", long, value="--ci")]
fmt check="":
    treefmt {{ check }}

# Build the site in a temporary directory
test:
    #!/usr/bin/env bash
    set -euo pipefail
    tmp="$(mktemp -d)"
    trap 'rm -rf "${tmp}"' EXIT
    hugo --quiet --destination "${tmp}"

# Everything CI runs: format, lint, site build
check: (fmt "--ci") _lint test

# Remove build output
clean:
    rm -rf public resources .hugo_build.lock hugo_stats.json

# Tag the next version and push. CI publishes ghcr.io/bfeitknecht/exhib. --check only validates. Pre-release: --pre rc
[arg("check", long, value="yes")]
[arg("major", long, value="major")]
[arg("minor", long, value="minor")]
[arg("patch", long, value="patch")]
[arg("pre", long)]
[group("on request")]
release major="" minor="" patch="" pre="" check="":
    #!/usr/bin/env bash
    set -euo pipefail
    # The tags on origin count. '~' sorts a pre-release before its version.
    current="$(git ls-remote --tags --refs origin 'v[0-9]*' | sed 's|.*/v||; s|-|~|' | sort -V | tail -n 1 | tr '~' '-')"
    version="$(just _next "${current:-0.0.0}" "{{ major + minor + patch }}" {{ quote(pre) }})"
    tag="v${version}"
    stop() { echo "release: $1" >&2; exit 1; }
    git fetch -q origin
    head="$(git rev-parse HEAD)"
    [[ -z "$(git status --porcelain)" ]] || stop "the working tree is not clean; commit first"
    [[ "${head}" == "$(git rev-parse origin/main)" ]] || stop "HEAD differs from origin/main; push or pull first"
    just check
    [[ -z "$(git status --porcelain)" && "${head}" == "$(git rev-parse HEAD)" ]] || stop "the checkout changed during the checks"
    if [[ -n "{{ check }}" ]]; then echo "release: ${tag} is ready"; exit; fi
    git tag -a --cleanup=whitespace "${tag}" "${head}" -m "Release ${version}"
    git push origin "refs/tags/${tag}"
    echo "release: pushed ${tag}; CI publishes ghcr.io/bfeitknecht/exhib"

# Upload a slug folder (manifest.toml plus media or a Markdown body). Needs kubectl for the cluster.
[group("on request")]
publish folder:
    #!/usr/bin/env bash
    set -euo pipefail
    cd "{{ invocation_directory() }}"
    PACKAGE="{{ folder }}"
    if [[ ! -d "$PACKAGE" ]]; then
      echo "Usage: just publish path/to/slug-folder" >&2
      exit 2
    fi
    PACKAGE="$(cd "$PACKAGE" && pwd)"
    SLUG="$(basename "$PACKAGE")"
    [[ -f "$PACKAGE/manifest.toml" ]] || { echo "manifest.toml is required. Run: just new {{ folder }}" >&2; exit 2; }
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
    echo "Queued $SLUG. Follow with: just admin logs"

# Manage the live gallery: logs, rebuild, variants, metadata, upright
[group("on request")]
[positional-arguments]
admin *command:
    #!/usr/bin/env bash
    set -euo pipefail
    case "${1:-}" in
        logs) exec kubectl -n exhib logs deploy/exhib -f ;;
        rebuild | variants | metadata | upright) exec kubectl -n exhib exec deploy/exhib -- exhib "$1" ;;
        *) echo "admin: logs, rebuild, variants, metadata, upright" ;;
    esac

# Lint (ruff)
_lint:
    ruff check src

# Print the version after `current`. A level ends a pre-release: 0.3.0-rc.1, minor, gives 0.3.0.
[positional-arguments]
_next current level pre="":
    #!/usr/bin/env bash
    set -euo pipefail
    [[ "$1" =~ ^([0-9]+)\.([0-9]+)\.([0-9]+)(-([a-z]+)\.([0-9]+))?$ ]] || { echo "version '$1' is not X.Y.Z or X.Y.Z-name.N" >&2; exit 1; }
    major="${BASH_REMATCH[1]}" minor="${BASH_REMATCH[2]}" patch="${BASH_REMATCH[3]}" name="${BASH_REMATCH[5]}" number="${BASH_REMATCH[6]}"
    [[ "$3" =~ ^[a-z]*$ ]] || { echo "--pre takes a name such as rc, alpha or preview" >&2; exit 1; }
    end=""
    if [[ -n "$name" && -z "$3" ]]; then end=yes; fi
    case "$2" in
        major) if [[ -z "$end" || "$minor.$patch" != 0.0 ]]; then major=$((major + 1)); fi; minor=0 patch=0 ;;
        minor) if [[ -z "$end" || "$patch" != 0 ]]; then minor=$((minor + 1)); fi; patch=0 ;;
        patch) if [[ -z "$end" ]]; then patch=$((patch + 1)); fi ;;
        "") [[ -n "$name" && -n "$3" ]] || { echo "choose one: --major, --minor or --patch" >&2; exit 1; } ;;
        *) echo "choose only one: --major, --minor or --patch" >&2; exit 1 ;;
    esac
    if [[ -z "$3" ]]; then echo "$major.$minor.$patch"
    elif [[ -z "$2" && "$name" == "$3" ]]; then echo "$major.$minor.$patch-$3.$((number + 1))"
    else echo "$major.$minor.$patch-$3.1"; fi
