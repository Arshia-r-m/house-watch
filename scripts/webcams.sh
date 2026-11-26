#!/bin/sh
# Inspect device metadata only. This does not open the camera.
set -eu

show() {
    device=$1
    [ -c "$device" ] || return 1
    printf 'CAMERA_DEVICE=%s\n' "$device"
    printf 'CAMERA_GID=%s\n\n' "$(stat -Lc '%g' -- "$device")"
}

if [ "$#" -gt 1 ]; then
    echo "Usage: sh scripts/webcams.sh [/dev/videoN or stable device path]" >&2
    exit 2
fi
if [ "$#" -eq 1 ]; then
    show "$1" || { echo "Not a character device: $1" >&2; exit 1; }
    exit
fi

found=no
for device in /dev/v4l/by-id/* /dev/v4l/by-path/*; do
    if show "$device"; then found=yes; fi
done
if [ "$found" = no ]; then
    for device in /dev/video[0-9]*; do
        if show "$device"; then found=yes; fi
    done
fi
[ "$found" = yes ] || { echo "No V4L2 webcam device found." >&2; exit 1; }
echo 'Copy the pair for the capture node into .env. A webcam may have several nodes.' >&2
