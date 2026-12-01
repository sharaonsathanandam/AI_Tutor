#!/bin/sh
set -eu
[ "$(id -u)" = 0 ] || { echo 'Run this installer as root.' >&2; exit 1; }
cd "$(dirname "$0")/.."
missing_packages=""
for package in python3-pygame espeak-ng pulseaudio-utils alsa-utils x11-utils; do
    if ! dpkg-query -W -f='${Status}' "$package" 2>/dev/null | grep -q 'install ok installed'; then
        missing_packages="$missing_packages $package"
    fi
done
if [ -n "$missing_packages" ]; then
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends $missing_packages
fi
install -d -m 0755 /opt/orangepi-tutor/tutor
install -m 0644 tutor/*.py tutor/system_instruction.txt /opt/orangepi-tutor/tutor/
install -m 0644 deploy/orangepi-tutor.service /etc/systemd/system/orangepi-tutor.service
install -m 0644 deploy/orangepi-mic.service /etc/systemd/system/orangepi-mic.service
install -m 0755 deploy/orangepi-mic-test /usr/local/bin/orangepi-mic-test
install -m 0755 deploy/orangepi-tutor-wait-display /usr/local/bin/orangepi-tutor-wait-display
if [ ! -x /opt/orangepi-tutor/wake-venv/bin/python ] || [ ! -d /opt/orangepi-tutor/wake-model/vosk-model-small-en-us-0.15 ]; then
    sh deploy/install-wake.sh
fi
systemctl daemon-reload
systemctl enable orangepi-tutor.service
systemctl enable orangepi-mic.service
systemctl restart orangepi-mic.service
systemctl restart orangepi-tutor.service
sync
echo 'Installed quiet standby with local wake. No API key was copied and Google Live is disabled.'
