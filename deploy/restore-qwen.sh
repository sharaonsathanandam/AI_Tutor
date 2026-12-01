#!/bin/sh
set -eu
[ "$(id -u)" = 0 ] || { echo 'Run as root.' >&2; exit 1; }
cd "$(dirname "$0")/.."
systemctl stop orangepi-tutor
systemctl disable --now orangepi-gemma
install -m 0644 deploy/orangepi-tutor-offline.conf /etc/systemd/system/orangepi-tutor.service.d/offline.conf
systemctl daemon-reload
systemctl enable --now orangepi-qwen
systemctl start orangepi-tutor
sync
echo 'Qwen and English speech restored. Downloaded Gemma files retained.'
