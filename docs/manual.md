# exhib manual

What is special about this gallery. The rest is in
[the museum manual](https://github.com/bfeitknecht/museum/blob/main/docs/manual.md).
Commands are nushell. `just` uses `../infra/kubeconfig`.

## Editor on the web

`exhib.internal` opens from the LAN or Tailscale, for the authentik user `bf`.

## Upload a folder

```nu
just new uploads/2026-11       # edit manifest.toml in the browser
just publish uploads/2026-11   # send it to the gallery
just admin logs                # wait for "Published album 2026-11"
```

`just new` writes only `manifest.toml` and `body.md`, and never changes media. A slug can be uploaded
once. To change a published item, use the web editor.

If an upload fails, it goes to the drafts of the web editor with the reason. If a draft of that name exists, it
goes to `/data/incoming/.failed-<slug>`.

## Mixtapes

Share the mixtape in polyphony and copy the link:

```nu
just new uploads/night-drive --mixtape "https://polyphony.0xbf.ch/Abcd1234"
just publish uploads/night-drive
```

Use your own short link. The command reads the tracks from polyphony. Publishing stores the
playlist in polyphony and puts its short link in the QR code. Run `just new --mixtape` again
on the folder to update the tracks. The title, date, description and tags stay.

## Large images

The pod has 3 GiB. Keep images at or below about 35 megapixels (A2 at 300 dpi):

```nu
sips --resampleHeightWidth 7016 4961 uploads/bw/abriss.png
```

## Delete an item

```nu
$env.KUBECONFIG = ("../infra/kubeconfig" | path expand)
kubectl -n exhib exec deploy/exhib -- rm -r /data/content/albums/2026-11 /data/originals/album/2026-11
just admin rebuild
```

## Live commands

`just admin logs | rebuild | variants | metadata | upright`. The museum manual explains them.

## Release

`just release --patch` tags a version. CI publishes `ghcr.io/bfeitknecht/exhib`. Keel restarts the pod, and
museum builds the pages again. Content on the volume does not change.
