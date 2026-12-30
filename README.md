# exhib

The gallery at [gallery.0xbf.ch](https://gallery.0xbf.ch): photos, graphic design, writing
and mixtapes. The software is [museum](https://github.com/bfeitknecht/museum). This repository
holds the settings and icons of this one gallery, and the commands for its server.

| File          | Content                                               |
| ------------- | ----------------------------------------------------- |
| `museum.toml` | name, footer, sign-in; GPS and mixtapes are on        |
| `static/`     | icons                                                 |
| `Dockerfile`  | the image: a fixed version of museum with these files |
| `justfile`    | commands for the live gallery                         |

## Publish

Use the editor at `exhib.internal`, or a folder:

```sh
just new uploads/evening-walks       # edit the manifest in a browser
just publish uploads/evening-walks   # send it to the cluster
```

> [!WARNING]
> This gallery publishes the position of each photo. Remove it from the file before the upload
> if it must stay private: `exiftool -GPS:all= photo.jpg`. Examine XMP too.

[docs/manual.md](docs/manual.md) has the details of this gallery.
[The museum manual](https://github.com/bfeitknecht/museum/blob/main/docs/manual.md) has the
manifest keys and formats.

## Develop

```sh
just serve    # the image with a sample album, http://127.0.0.1:8080
just check    # everything CI runs
```

A change in pages, styles or conversion belongs in museum. To use a new museum version, change it
in `Dockerfile`, then release. Deployment: [infra](https://github.com/bfeitknecht/infra),
`kubernetes/applications/exhib`.

## License

[MIT](LICENSE).
