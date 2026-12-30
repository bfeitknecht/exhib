# exhib

GitHub is `origin`. Push there. The knot is a mirror. Run `just release` only on request.

## Boundaries

- The software is [museum](https://github.com/bfeitknecht/museum). Here are only the settings, the icons and the
  commands of one gallery. Change pages, styles and conversion in museum.
- Content lives on the server volume. Never commit media from `uploads/`.
- `just publish` and `just admin` use the live gallery. `just new` writes in `uploads/`. Run them only on request.
- This gallery shows GPS on purpose (`gps = true`).
- Infra needs: one container without a `command`, ports 8080 and 8081, `/health`, `/data` writable for user 1000.

## Finish

- Run `just fmt`, then `just check`. CI runs the same checks.
- Look at changes with `just serve`.
