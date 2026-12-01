#!/bin/sh
set -eu
[ "$(id -u)" = 0 ] || { echo 'Run this installer as root.' >&2; exit 1; }
cd "$(dirname "$0")/.."
[ -d /sys/class/net/wlan0 ] || { echo 'No wlan0 interface found. Install the board vendor Wi-Fi driver first.' >&2; exit 1; }
packages=''
for package in python3 python3-gi gir1.2-gtk-3.0 network-manager iw wpasupplicant dnsmasq-base qrencode chromium; do
    if ! dpkg-query -W -f='${Status}' "$package" 2>/dev/null | /bin/grep -q 'install ok installed'; then
        packages="$packages $package"
    fi
done
if [ -n "$packages" ]; then
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y $packages
fi
systemctl is-active --quiet NetworkManager || { echo 'NetworkManager must already manage this board.' >&2; exit 1; }
install -d -m 0755 /opt/orangepi-wifi/wifi_setup/static
install -m 0644 wifi_setup/app.py wifi_setup/display.py wifi_setup/badge.py wifi_setup/__init__.py /opt/orangepi-wifi/wifi_setup/
install -m 0644 wifi_setup/static/* /opt/orangepi-wifi/wifi_setup/static/
install -d -m 0700 /var/lib/orangepi-wifi
install -m 0644 deploy/orangepi-wifi.service /etc/systemd/system/orangepi-wifi.service
install -m 0755 deploy/orangepi-wifi-display /usr/local/bin/orangepi-wifi-display
install -m 0755 deploy/orangepi-network-badge /usr/local/bin/orangepi-network-badge
install -d -o orangepi -g orangepi -m 0755 /home/orangepi/.config/autostart
install -o orangepi -g orangepi -m 0644 deploy/orangepi-wifi-display.desktop /home/orangepi/.config/autostart/orangepi-wifi-display.desktop
install -o orangepi -g orangepi -m 0644 deploy/orangepi-network-badge.desktop /home/orangepi/.config/autostart/orangepi-network-badge.desktop
install -m 0644 deploy/orangepi-wifi-display.desktop /usr/share/applications/orangepi-wifi-display.desktop
systemctl daemon-reload
systemctl enable orangepi-wifi.service
systemctl restart orangepi-wifi.service
echo 'Installed Orange Pi Wi-Fi Setup. The setup hotspot should appear in about 30 seconds.'
