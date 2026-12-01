#!/bin/sh
# Free, local neural speech. No API credentials or cloud synthesis.
set -eu
[ "$(id -u)" = 0 ] || { echo 'Run this installer as root.' >&2; exit 1; }
cd "$(dirname "$0")/.."
if ! dpkg-query -W -f='${Status}' python3-venv 2>/dev/null | grep -q 'install ok installed'; then
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3-venv
fi
root=/opt/orangepi-tutor
if [ ! -x "$root/voice-venv/bin/python" ]; then
    /usr/bin/python3 -m venv "$root/voice-venv"
fi
"$root/voice-venv/bin/python" -m pip install --disable-pip-version-check 'piper-tts==1.8.0'
model_dir="$root/voice-models/hfc_female"
install -d -m 0755 "$model_dir" "$root/voice-packs"
base=https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/hfc_female/medium
for file in en_US-hfc_female-medium.onnx en_US-hfc_female-medium.onnx.json MODEL_CARD; do
    if [ ! -s "$model_dir/$file" ]; then
        curl --fail --location --retry 3 --max-time 240 "$base/$file" -o "$model_dir/$file.partial"
        mv "$model_dir/$file.partial" "$model_dir/$file"
    fi
done
pack=$(mktemp -d "$root/voice-packs/hfc_female.XXXXXXXX")
PYTHONPATH="$PWD" "$root/voice-venv/bin/python" deploy/build-voice-pack.py \
    --model "$model_dir/en_US-hfc_female-medium.onnx" --output "$pack"
cp "$model_dir/MODEL_CARD" "$pack/MODEL_CARD"
chmod -R a+rX "$pack"
ln -s "$pack" "$pack.link"
mv -Tf "$pack.link" "$root/voices"
systemctl restart orangepi-tutor
sync
echo 'Installed Piper hfc_female neural demo voice. All speech is generated locally.'
