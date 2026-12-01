#!/bin/sh
set -eu
[ "$(id -u)" = 0 ] || { echo 'Run as root.' >&2; exit 1; }
root=/opt/orangepi-tutor
missing=''
for package in python3-venv curl unzip; do
    if ! dpkg-query -W -f='${Status}' "$package" 2>/dev/null | grep -q 'install ok installed'; then missing="$missing $package"; fi
done
if [ -n "$missing" ]; then
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends $missing
fi
if [ ! -x "$root/wake-venv/bin/python" ]; then /usr/bin/python3 -m venv "$root/wake-venv"; fi
"$root/wake-venv/bin/python" -m pip install --disable-pip-version-check 'vosk==0.3.45'
install -d -m 0755 "$root/wake-model"
if [ ! -d "$root/wake-model/vosk-model-small-en-us-0.15" ]; then
    work=$(mktemp -d /tmp/tutor-wake.XXXXXXXX)
    trap 'rm -rf "$work"' EXIT
    curl --fail --location --retry 3 --max-time 240 https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip -o "$work/model.zip"
    unzip -q "$work/model.zip" -d "$work"
    mv "$work/vosk-model-small-en-us-0.15" "$root/wake-model/"
fi
sync
echo 'Local wake recognition installed. No cloud speech service is used.'
