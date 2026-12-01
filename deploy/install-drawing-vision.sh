#!/bin/sh
# Run as root from the project root on the Orange Pi 4 Pro.
set -eu
[ "$(id -u)" = 0 ] || { echo 'Run as root'; exit 1; }
[ "$(uname -m)" = aarch64 ] || { echo 'This installer requires ARM64'; exit 1; }
getent passwd orangepi >/dev/null
mkdir -p /opt/tutor-vision/runtime /opt/tutor-vision/models
if [ ! -x /opt/tutor-vision/runtime/bin/ollama ]; then
    apt-get install -y zstd curl
    curl --fail --location --retry 2 https://ollama.com/download/ollama-linux-arm64.tar.zst \
        -o /opt/tutor-vision/runtime/ollama.tar.zst
    tar --zstd -xf /opt/tutor-vision/runtime/ollama.tar.zst -C /opt/tutor-vision/runtime
fi
chown orangepi:orangepi /opt/tutor-vision/models
install -m 644 deploy/orangepi-tutor-vision.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now orangepi-tutor-vision
# The server writes models as orangepi; no separate CLI home/config is needed.
curl --fail --silent --show-error --retry 3 --retry-connrefused \
    --max-time 1200 http://127.0.0.1:11434/api/pull \
    -d '{"model":"qwen3.5:4b","stream":false}'
curl --fail --silent http://127.0.0.1:11434/api/version
curl --fail --silent http://127.0.0.1:11434/api/tags
