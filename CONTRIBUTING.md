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
