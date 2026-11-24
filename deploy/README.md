# Deploying house-watch

`origin/main` is the source of truth. Whatever lands on `main` is what runs on
the server. There is no commit-signature check: protect `main` with a GitHub
ruleset instead (require pull requests, block force-pushes and deletion).

## Two ways to deploy

| How | Command | When it deploys |
|---|---|---|
| Manual | `~/Services/house-watch/deploy/deploy.sh` | Immediately: latest `origin/main` |
| Automatic | systemd timer runs `deploy.sh --if-changed` every 5 min | Only if `main` moved since the last deploy |

Both modes run the same steps:

1. `git fetch origin main`, then fast-forward the local `main`. It stops if
   the checkout isn't on `main`, has uncommitted edits, or `main` was rewritten.
2. It builds the watcher as `house-watch-watcher:candidate` and runs `tests/`
   inside it, with no network. If the tests fail, the running containers
   aren't touched.
3. `docker compose up -d --build` recreates only the services that changed.
4. It waits until every container is `running` (and `healthy` where there's a
   healthcheck) for at least 30 seconds.
   If they aren't, it resets to the previously deployed commit and
   redeploys that commit. The failed commit is remembered, so the timer won't
   retry it until `main` moves again. A manual run always retries.

State is kept in `.git/deploy/`, so it's never committed: `deployed` and
`failed` hold commit IDs, `lock` stops runs overlapping, and `test.log` is the
last test output. Ignored files (`.env`, `data/`, `models/`) are never touched.

## Installing the timer (systemd user units, no root)

systemd is the program that starts and supervises services on Debian. *User*
units run as `unico` and live in `~/.config/systemd/user/`. Lingering is
enabled for `unico` (`loginctl show-user unico -p Linger`), so they also run
after a reboot with nobody logged in.

```sh
mkdir -p ~/.config/systemd/user
ln -s ~/Services/house-watch/deploy/house-watch-deploy.service ~/.config/systemd/user/
ln -s ~/Services/house-watch/deploy/house-watch-deploy.timer   ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now house-watch-deploy.timer
```

The files are symlinked, so updates to them arrive with `main`. Run
`systemctl --user daemon-reload` after a unit file changes.

## Checking on it

```sh
systemctl --user list-timers house-watch-deploy.timer   # next / last run
journalctl --user -u house-watch-deploy -n 50           # deploy log
cat ~/Services/house-watch/.git/deploy/deployed         # running commit
```

## Removing it

```sh
systemctl --user disable --now house-watch-deploy.timer
rm ~/.config/systemd/user/house-watch-deploy.{service,timer}
systemctl --user daemon-reload
```
