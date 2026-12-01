#!/bin/sh
# Run as root from the deployed source tree after updating tutor/monitor.py,
# tutor/live.py, and tutor/audio.py.
set -eu
DEPLOY_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
install -d -m 0755 /etc/systemd/system/orangepi-tutor.service.d
install -m 0644 "$DEPLOY_DIR/orangepi-tutor-monitor.conf" /etc/systemd/system/orangepi-tutor.service.d/monitor.conf
install -m 0644 "$DEPLOY_DIR/orangepi-tutor-health.service" /etc/systemd/system/
install -m 0644 "$DEPLOY_DIR/orangepi-tutor-health.timer" /etc/systemd/system/
install -m 0644 "$DEPLOY_DIR/orangepi-tutor-dashboard.service" /etc/systemd/system/
install -m 0755 "$DEPLOY_DIR/orangepi-tutor-monitor" /usr/local/bin/
systemd-analyze verify /etc/systemd/system/orangepi-tutor-health.service /etc/systemd/system/orangepi-tutor-health.timer /etc/systemd/system/orangepi-tutor-dashboard.service
systemctl daemon-reload
systemctl enable --now orangepi-tutor-health.timer
systemctl enable --now orangepi-tutor-dashboard.service
systemctl restart orangepi-tutor
systemctl start orangepi-tutor-health.service
