# Contributing

Keep changes focused. From the repository root, run:

```sh
docker build -t housewatch:test .
docker run --rm --network none -v "$PWD/tests:/tests:ro" \
  -v "$PWD/.env.example:/.env.example:ro" \
  -v "$PWD/compose.yml:/compose.yml:ro" \
  housewatch:test python -m unittest discover -s /tests -v
```

Prefer synthetic fixtures and fake notifier clients. Do not commit model
weights, real camera media, environment files, or personal chat IDs.
Update `.env.example` for new settings and explain changes operators need
to make. See [SECURITY.md](SECURITY.md) for security reports.

Release tags (`vMAJOR.MINOR.PATCH`) trigger a build and publish to GHCR.
Once an image exists and you have permission to pull it, set
`WATCHER_IMAGE=ghcr.io/arshia-r-m/house-watch/watcher:<release-tag>` in
`.env` and run `docker compose pull watcher`. Model files are not included
in the watcher image.
