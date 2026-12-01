#!/bin/sh
# Download upstream artifacts; do not overwrite existing files with bad checksums.
set -eu
case "${1:-}" in
    '') with_llm=no ;;
    --with-llm) with_llm=yes ;;
    *) echo "Usage: $0 [--with-llm]" >&2; exit 2 ;;
esac
[ "$#" -le 1 ] || exit 2
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
mkdir -p "$root/models"
cd "$root/models"
tmp=
trap '[ -z "$tmp" ] || rm -f -- "$tmp"' EXIT
trap 'exit 1' HUP INT TERM

download() {
    file=$1
    url=$2
    expected=$(awk -v name="$file" '$2==name {print $1}' "$root/deploy/models.sha256")
    if [ -f "$file" ]; then
        printf '%s  %s\n' "$expected" "$file" | sha256sum -c -
        return
    fi
    tmp=$(mktemp ".${file}.XXXXXX")
    curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
        --retry 3 --connect-timeout 15 --output "$tmp" "$url"
    printf '%s  %s\n' "$expected" "$tmp" | sha256sum -c -
    chmod 644 "$tmp"
    mv -- "$tmp" "$file"
    tmp=
}

download yolo26n.pt https://github.com/ultralytics/assets/releases/download/v8.4.0/yolo26n.pt
if [ "$with_llm" = yes ]; then
    base=https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/f6d5376be1edb4d416d56da11e5397a961aca8ae
    download Qwen3.5-2B-Q4_K_M.gguf "$base/Qwen3.5-2B-Q4_K_M.gguf"
    download mmproj-F16.gguf "$base/mmproj-F16.gguf"
fi
