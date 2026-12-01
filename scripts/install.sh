#!/bin/sh
# Prepare a checkout; never start a camera or send a message automatically.
set -eu

usage() {
    echo "Usage: sh scripts/install.sh [--with-llm]"
}

case "${1:-}" in
    '') with_llm=no ;;
    --with-llm) with_llm=yes ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
esac
[ "$#" -le 1 ] || exit 2
cd "$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)"

fail() { echo "$*" >&2; exit 1; }
[ "$(uname -s)" = Linux ] || fail "This installer targets Linux."
[ "$(id -u)" -ne 0 ] || fail "Run this as your normal user, not root."
case "$(uname -m)" in
    x86_64) ;;
    aarch64) echo "Note: arm64 runtime support has not been verified." >&2 ;;
    *) fail "Unsupported CPU architecture: $(uname -m)" ;;
esac
for tool in docker curl sha256sum python3; do
    command -v "$tool" >/dev/null || fail "Please install $tool first."
done
version=$(docker compose version --short) || fail "Install Docker Compose v2.24 or later."
printf '%s\n' "$version" | awk -F '[v.]' '
    { offset = ($1 == ""); major = $(1+offset); minor = $(2+offset) }
    END { exit !(major+0 > 2 || (major+0 == 2 && minor+0 >= 24)) }
' || fail "Docker Compose v2.24 or later is required (found $version)."
docker info --format '{{.ServerVersion}}' >/dev/null || fail "Your user cannot reach the Docker daemon."

if [ "$with_llm" = yes ]; then
    awk '/^MemTotal:/ { if ($2 < 7000000) print "Warning: a machine with 8 GB RAM is recommended for descriptions." }' /proc/meminfo >&2
fi

umask 077
mkdir -p data
if [ ! -e .env ]; then
    # noclobber also protects a config created by another installer invocation.
    (
        set -C
        sed '/^COMPOSE_PROFILES=/d; /^DESCRIBE=/d' .env.example
        printf '\nPUID=%s\nPGID=%s\n' "$(id -u)" "$(id -g)"
        if [ "$with_llm" = yes ]; then
            printf 'COMPOSE_PROFILES=llm\nDESCRIBE=true\n'
        else
            printf 'DESCRIBE=false\n'
        fi
    ) > .env
else
    echo "Keeping your existing .env unchanged."
fi

docker compose --profile llm config --format json | python3 scripts/check-resources.py

if [ "$with_llm" = yes ]; then
    sh scripts/download-models.sh --with-llm
else
    sh scripts/download-models.sh
fi
docker compose config -q
docker compose build watcher

cat <<'EOF'
Checkout prepared. Nothing has been started.
1. Export the detector as described in deploy/models.md.
2. Set the camera and Telegram credentials in .env.
3. Once the camera source is running:
   docker compose run --rm watcher python -m housewatch --doctor
4. When the checks pass: docker compose up -d
EOF
