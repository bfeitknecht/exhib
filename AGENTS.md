# exhib

GitHub is `origin`. Push there. The knot is a mirror. Release only on request.

## Boundaries

- The image holds code and templates. Content lives on the server volume. Never commit media from `uploads/`.
- `manifest`, `upload`, `logs`, `rebuild`, `variants`, `metadata` and `upright` use the live gallery or its data. Run them only on request.
- Originals stay private. Keep the metadata rules in [docs/design.md](docs/design.md).
- The pages work without JavaScript. Only the viewer has a keyboard script.

## Finish

- Run `just fmt`, then `just check`. CI runs the same checks.
- Look at changes with `just serve`. Check a phone width and the keyboard.
- Update [docs/manual.md](docs/manual.md) when an upload step or a manifest key changes.
