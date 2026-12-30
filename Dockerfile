# museum (https://github.com/bfeitknecht/museum) with the settings and icons of this
# gallery. The volume at /data holds the media. This image does not contain media.
FROM ghcr.io/bfeitknecht/museum:v0.1.0
COPY museum.toml /app/museum.toml
COPY static/ /app/static/
