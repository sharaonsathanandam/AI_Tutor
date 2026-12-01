#!/bin/sh
# Upgrade the existing offline installation; never reads .env or calls an API.
set -eu
[ "$(id -u)" = 0 ] || { echo 'Run as root.' >&2; exit 1; }
cd "$(dirname "$0")/.."
root=/opt/orangepi-tutor
[ -x "$root/voice-venv/bin/python" ] && [ -x "$root/llama-runtime/llama-b11960/llama-server" ] || {
    echo 'Install the offline tutor first with deploy/install-offline.sh.' >&2; exit 1;
}
fetch() {
    destination="$root/$1"; expected="$2"; url="$3"
    mkdir -p "$(dirname "$destination")"
    if [ -f "$destination" ] && echo "$expected  $destination" | sha256sum -c - >/dev/null 2>&1; then return; fi
    curl -fL --retry 3 --max-time 1200 -C - "$url" -o "$destination.partial"
    echo "$expected  $destination.partial" | sha256sum -c -
    mv "$destination.partial" "$destination"
}
gemma=https://huggingface.co/google/gemma-4-E2B-it-qat-q4_0-gguf/resolve/675cff42a74c774d6cb76f76d8eacb49b48c9b93
fetch gemma-model/model.gguf fa401b55b07ee70a54c6dae3903c783a6e65064312529ea57175cb5f8dec6634 "$gemma/gemma-4-E2B_q4_0-it.gguf"
whisper=https://huggingface.co/csukuangfj/sherpa-onnx-whisper-small/resolve/8f3c18b358db4d1f2fc1eae49d75cd20989e4309
fetch speech-models/whisper-small/small-encoder.int8.onnx 4cbe7b22fa9026b843b60a68640c747de05bafb1a11b57edc0e66c232d9f33a9 "$whisper/small-encoder.int8.onnx"
fetch speech-models/whisper-small/small-decoder.int8.onnx acad50b5c782696e91b55914cc5ab4f756f1532f76e22aa6fc615f39fb69a8ee "$whisper/small-decoder.int8.onnx"
fetch speech-models/whisper-small/small-tokens.txt b34b360dbb493e781e479794586d661700670d65564001f23024971d1f2fa126 "$whisper/small-tokens.txt"
ta_asr=https://huggingface.co/ippocode/indic-asr-onnx/resolve/1f6243ec6dffc4de2db84fe1446576d1ff52c252/models/whisper-small-ta
fetch speech-models/whisper-tamil/encoder.int8.onnx c5564b49e9c89d66da59f9a4d4e957be6658c141e766ba72113034123f660b05 "$ta_asr/encoder.int8.onnx"
fetch speech-models/whisper-tamil/decoder.int8.onnx 672e9a3e19b1f150b4e8ba854ed11454b7e6543423ff15e482c0a150c4c2f5e3 "$ta_asr/decoder.int8.onnx"
fetch speech-models/whisper-tamil/tokens.txt b34b360dbb493e781e479794586d661700670d65564001f23024971d1f2fa126 "$ta_asr/tokens.txt"
voice=https://huggingface.co/tinisoft/piper-ta_IN-rasa_female-medium/resolve/89e15edafc8b31e66ddf25f2adbe3bd3f20a9496
fetch voice-models/tamil/ta_IN-rasa_female-medium.onnx 1befd7c4034429cecf3143d5eab4810b29833420aedb951bef4092779d074d59 "$voice/ta_IN-rasa_female-medium.onnx"
fetch voice-models/tamil/ta_IN-rasa_female-medium.onnx.json e49a5f947bfe64bc232d9f900a163b3b771b812780fd8efe0d411a3d8f4b4ee2 "$voice/ta_IN-rasa_female-medium.onnx.json"
fetch speech-models/vad/silero_vad.onnx 9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6 https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx
curl -fsSL "$gemma/README.md" -o "$root/gemma-model/MODEL_CARD.md"
curl -fsSL "$voice/README.md" -o "$root/voice-models/tamil/MODEL_CARD.md"
curl -fsSL https://www.apache.org/licenses/LICENSE-2.0.txt -o "$root/gemma-model/LICENSE"
curl -fsSL https://raw.githubusercontent.com/openai/whisper/v20250625/LICENSE -o "$root/speech-models/whisper-small/LICENSE"
curl -fsSL https://huggingface.co/ippocode/indic-asr-onnx/raw/1f6243ec6dffc4de2db84fe1446576d1ff52c252/README.md -o "$root/speech-models/whisper-tamil/MODEL_CARD.md"
cp "$root/gemma-model/LICENSE" "$root/speech-models/whisper-tamil/LICENSE"
"$root/voice-venv/bin/python" -m pip install --disable-pip-version-check 'sherpa-onnx==2.0.1'
tar --exclude='__pycache__' -czf "$root/pre-gemma-code.tgz" -C "$root" tutor
systemctl stop orangepi-tutor
activated=no
rollback() {
    if [ "$activated" = no ]; then
        systemctl disable --now orangepi-gemma 2>/dev/null || true
        install -m 0644 deploy/orangepi-tutor-offline.conf /etc/systemd/system/orangepi-tutor.service.d/offline.conf
        systemctl daemon-reload
        systemctl enable --now orangepi-qwen
        systemctl start orangepi-tutor
        sync
        echo 'Gemma activation failed; Qwen restored.' >&2
    fi
}
trap rollback EXIT
install -m 0644 tutor/*.py "$root/tutor/"
install -m 0644 tutor/README.md "$root/tutor/README.md"
install -m 0644 deploy/orangepi-gemma.service /etc/systemd/system/
systemctl disable --now orangepi-qwen
systemctl daemon-reload
systemctl enable --now orangepi-gemma
healthy=no
for attempt in $(seq 1 60); do
    if curl -fsS http://127.0.0.1:8081/health >/dev/null 2>&1; then healthy=yes; break; fi
    sleep 1
done
if [ "$healthy" != yes ]; then
    exit 1
fi
install -m 0644 deploy/orangepi-tutor-gemma.conf /etc/systemd/system/orangepi-tutor.service.d/offline.conf
systemctl daemon-reload
systemctl restart orangepi-mic orangepi-tutor
activated=yes
sync
echo 'Gemma with local English/Tamil speech installed. Google Live remains disabled.'
