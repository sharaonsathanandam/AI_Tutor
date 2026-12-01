#!/bin/sh
# Install a pinned local Qwen runtime; no account, API key, or paid service.
set -eu
[ "$(id -u)" = 0 ] || { echo 'Run as root.' >&2; exit 1; }
[ "$(uname -m)" = aarch64 ] || { echo 'This installer targets ARM64 Orange Pi.' >&2; exit 1; }
cd "$(dirname "$0")/.."
root=/opt/orangepi-tutor
sh deploy/install-tutor.sh
if [ ! -x "$root/voice-venv/bin/python" ]; then
    sh deploy/install-voice.sh
fi
"$root/voice-venv/bin/python" -m pip install --disable-pip-version-check 'vosk==0.3.45'
install -d "$root/llama-runtime" "$root/qwen-model"
archive="$root/llama-runtime/runtime.tgz"
if [ ! -f "$archive" ]; then
    curl -fL --retry 3 --max-time 600 https://github.com/ggml-org/llama.cpp/releases/download/b11960/llama-b11960-bin-ubuntu-arm64.tar.gz -o "$archive.partial"
    mv "$archive.partial" "$archive"
fi
echo "0065ecfbffe8a790bb0d28059a3320cdc8f723b7f3f248cdc8bfc04790927715  $archive" | sha256sum -c -
tar -xzf "$archive" -C "$root/llama-runtime"
model="$root/qwen-model/model.gguf"
base=https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF
revision=91cad51170dc346986eccefdc2dd33a9da36ead9
if [ ! -f "$model" ]; then
    curl -fL --retry 3 --max-time 900 "$base/resolve/$revision/qwen2.5-1.5b-instruct-q4_k_m.gguf" -o "$model.partial"
    mv "$model.partial" "$model"
fi
echo "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e  $model" | sha256sum -c -
curl -fsSL "$base/raw/$revision/LICENSE" -o "$root/qwen-model/LICENSE"
install -m 0644 deploy/orangepi-qwen.service /etc/systemd/system/
systemctl stop orangepi-tutor-live-test.service 2>/dev/null || true
rm -f /run/orangepi-tutor-live-test.env
systemctl daemon-reload
systemctl enable --now orangepi-qwen.service
healthy=no
for attempt in $(seq 1 60); do
    if curl -fsS http://127.0.0.1:8081/health >/dev/null 2>&1; then healthy=yes; break; fi
    sleep 1
done
[ "$healthy" = yes ] || { echo 'Qwen failed to become ready. Standby kept.' >&2; exit 1; }
install -d /etc/systemd/system/orangepi-tutor.service.d
install -m 0644 deploy/orangepi-tutor-offline.conf /etc/systemd/system/orangepi-tutor.service.d/offline.conf
if [ -d /opt/orangepi-wifi/wifi_setup ]; then
    install -m 0644 wifi_setup/display.py /opt/orangepi-wifi/wifi_setup/display.py
fi
systemctl daemon-reload
systemctl restart orangepi-tutor
sync
echo 'Offline Qwen conversation installed. External networking remains blocked.'
