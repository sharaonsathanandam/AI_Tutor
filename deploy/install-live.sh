#!/bin/sh
# Prepare Live, replace the offline stack, and leave paid API access DISABLED.
# Credentials are installed separately; this script never reads the workspace .env.
set -eu
[ "$(id -u)" = 0 ] || { echo 'Run as root.' >&2; exit 1; }
cd "$(dirname "$0")/.."
root=/opt/orangepi-tutor
[ -x "$root/wake-venv/bin/python" ] && [ -d "$root/wake-model" ] || {
    echo 'Install the local wake detector first.' >&2; exit 1;
}
if [ ! -x "$root/live-venv/bin/python" ]; then
    /usr/bin/python3 -m venv --system-site-packages "$root/live-venv"
fi
"$root/live-venv/bin/python" -m pip install --disable-pip-version-check -r requirements-live.txt
"$root/live-venv/bin/python" -c 'import pygame; from google.genai import types; from tutor.live import live_config; types.LiveConnectConfig(**live_config())'

# Save the existing source/config, never the key, before changing the service.
tar --exclude='__pycache__' -czf "$root/pre-live-code.tgz" -C "$root" tutor deploy
systemctl stop orangepi-tutor
trap 'systemctl start orangepi-tutor || true' EXIT
install -m 0644 tutor/*.py tutor/system_instruction.txt tutor/README.md tutor/OFFLINE_ARCHIVE.md "$root/tutor/"
install -d -m 0755 "$root/deploy"
install -m 0644 deploy/orangepi-tutor-live.conf deploy/install-live.sh "$root/deploy/"
install -m 0755 deploy/orangepi-tutor-control /usr/local/bin/orangepi-tutor-control

# Generate the few fixed cues once, before uninstalling local speech synthesis.
if [ -x "$root/voice-venv/bin/python" ] && [ -s "$root/voice-models/hfc_female/en_US-hfc_female-medium.onnx" ]; then
    pack=$(mktemp -d "$root/voice-packs/live-cues.XXXXXXXX")
    PYTHONPATH="$PWD" "$root/voice-venv/bin/python" deploy/build-voice-pack.py \
        --model "$root/voice-models/hfc_female/en_US-hfc_female-medium.onnx" --output "$pack"
    cp "$root/voice-models/hfc_female/MODEL_CARD" "$pack/MODEL_CARD"
    chmod -R a+rX "$pack"
    ln -s "$pack" "$pack.link"
    mv -Tf "$pack.link" "$root/voices"
fi

# Switch safely to the network-blocked Ready screen before uninstalling models.
rm -f /etc/systemd/system/orangepi-tutor.service.d/offline.conf \
      /etc/systemd/system/orangepi-tutor.service.d/live.conf
for unit in orangepi-gemma orangepi-qwen; do
    systemctl disable --now "$unit" 2>/dev/null || true
    rm -f "/etc/systemd/system/$unit.service"
done
# The former one-shot test is replaced by the persistent, wake-triggered mode.
systemctl stop orangepi-tutor-live-test 2>/dev/null || true
rm -f /etc/systemd/system/orangepi-tutor-live-test.service \
      /usr/local/bin/orangepi-tutor-finish-live-test /run/orangepi-tutor-live-test.env
systemctl daemon-reload
systemctl enable orangepi-tutor
systemctl restart orangepi-mic orangepi-tutor
sleep 4
systemctl is-active --quiet orangepi-tutor

# Exact project-owned paths only. USB/audio/Wi-Fi drivers and wake ASR stay installed.
rm -rf "$root/gemma-model" "$root/qwen-model" "$root/llama-runtime" \
       "$root/speech-models" "$root/voice-models" "$root/voice-venv"
for file in bilingual.py duplex.py languages.py offline.py offline_worker.py qwen.py qwen_turn.py; do
    rm -f "$root/tutor/$file"
done
rm -rf "$root/tutor/__pycache__"
rm -f "$root/deploy/orangepi-gemma.service" "$root/deploy/orangepi-qwen.service" \
      "$root/deploy/orangepi-tutor-gemma.conf" "$root/deploy/orangepi-tutor-offline.conf" \
      "$root/deploy/install-gemma.sh" "$root/deploy/restore-qwen.sh"
sync
trap - EXIT
echo 'Google Live prepared, API disabled. Offline model/speech runtimes removed; local wake, saved cues, microphone, display and Wi-Fi retained.'
