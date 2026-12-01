# AI Tutor and Orange Pi Wi-Fi setup

The Google Live English/Tamil conversation app is documented in
[tutor/README.md](tutor/README.md). The offline Gemma/Qwen conversation runtimes have
been removed from the deployed device for wake-triggered cloud speech, with local
wake, audio cues, display, microphone and Wi-Fi retained. The tutor uses Gemini
3.8 Live for conversation and Gemini 3.8 Flash for drawing review. Live access is
enabled with parent approval. Say “Libby”, wait for “I'm here”, then chat. Say “just talk”
for the friendly animated face, “show pictures” to allow sketches, or “go to sleep” to disconnect.
Internet is required for conversation; startup and standby do not open an API session.

## Repository layout

- `tutor/`: app, face, audio, drawing generation/review and storage. The optional
  offline mode is still connected to the CLI and covered by tests; its historical
  setup is documented in `tutor/OFFLINE_ARCHIVE.md`.
- `wifi_setup/`: phone Wi-Fi setup, display controller and network badge.
- `deploy/`: installers, services, database schema and opt-in diagnostic tools.
  Cloud evaluation scripts require explicit permission for billable API use.
- `tests/`: local validation, with optional Pi/PostgreSQL integration checks.
- `Specs/`: product and drawing requirements.
- `design-previews/`: retained database drawing and butterfly test evidence,
  including generated images, step sequences and measured results.

## Portable Wi-Fi setup

A phone-operated Wi-Fi setup app for the Orange Pi 4 Pro. The attached non-touch display shows a QR code and connection status. No SSH, keyboard, touchscreen, or internet connection is needed for normal setup.

## Use the device

1. Power on the Orange Pi and its display. It first tries saved Wi-Fi networks.
2. If Wi-Fi is unavailable for about 30 seconds, the display shows a setup QR code. Scan it with your phone, or manually join the setup network using the password shown on the display.
3. Stay connected if the phone warns that this network has no internet. Open **http://10.42.0.1** in the phone's browser. Use `http`, not `https`.
4. Select a nearby network, enter its password, and tap **Connect to Wi-Fi**. You can also enter a network name manually and mark it as hidden.
5. The display briefly confirms the connection, then **closes the setup window automatically after about five seconds**, returning to the desktop or your other application. No keyboard or touch input is needed. The app saves a successful connection for subsequent boots and closes the setup hotspot after 60 seconds. A failed attempt leaves setup available so you can try again.

On subsequent boots with working saved Wi-Fi, the setup window stays hidden. With
the offline tutor installed, Wi-Fi loss also leaves the tutor visible: say “Libby”,
then “set up Wi-Fi” to request the QR screen when disconnected. Without the offline
tutor, the QR screen reopens automatically. The background display controller closes
only its own dedicated browser process; it does not stop Wi-Fi or close other applications.

A small **top-right Wi-Fi indicator** remains visible after the setup screen closes. It shows the connected network name with a green dot, or an amber connection/setup status when disconnected. It refreshes automatically, starts with the desktop, and does not take keyboard focus or intercept clicks. Long network names are shortened to fit the display.

Installed device: setup network **OrangePi-Setup-7E21**. Its randomly generated password is shown only on the local display, in its join QR code, and in root-owned configuration files. It is not committed to this repository or included in the phone page's API response.

To use a hotspot on the **same phone**, enter that phone's hotspot name and password in the setup form, tap Connect, then leave the page and enable the phone hotspot immediately. Check the Orange Pi display for the result. If it fails, disable the phone hotspot, rejoin the Orange Pi setup network, and retry. A second phone can make this easier.

The setup hotspot automatically returns when the current Wi-Fi connection is lost. A Wi-Fi connection can be usable without internet; the app does not disconnect it just because internet access is unavailable. To change networks while the old one remains available, disable the old hotspot/router temporarily or use the desktop's network settings with a keyboard/mouse.

## Installed components

- `/opt/orangepi-wifi/wifi_setup/`: Python service and offline HTML/CSS/JavaScript.
- `orangepi-wifi.service`: starts automatically with NetworkManager.
- `/var/lib/orangepi-wifi/config.json`: stable setup SSID, random WPA2 password, and profile UUID; root-only, mode `0600`.
- `/etc/NetworkManager/system-connections/opi-*.nmconnection`: setup and successful client Wi-Fi profiles, mode `0600`.
- `/usr/local/bin/orangepi-wifi-display`: background controller that shows or closes the dedicated Chromium setup window based on Wi-Fi state.
- `/usr/local/bin/orangepi-network-badge`: GTK corner indicator, started through `orangepi-network-badge.desktop` in the user's autostart directory. It uses the image's existing Python GObject/GTK libraries.
- `/home/orangepi/.config/autostart/orangepi-wifi-display.desktop`: opens the status screen when the desktop logs in. The existing image already logs in as `orangepi` automatically.

The existing AIC8800 driver (`aicwf_sdio` / `aic8800_fdrv`) and firmware already worked and support simultaneous station and AP interfaces. No replacement driver was installed. The installer checks for Python 3, NetworkManager, wpa_supplicant, iw, dnsmasq-base, qrencode, and Chromium and installs only missing packages. These dependencies were already present on this board.

## How it works

`wlan0` connects to your Wi-Fi. A separate virtual interface, `opisetup`, provides a WPA2 setup hotspot on 2.4 GHz. Keeping these separate allows your phone to stay on the setup page while the Pi tries the destination network.

NetworkManager owns both connection profiles. The setup interface uses `10.42.0.1/24`; a dedicated DHCP-only dnsmasq instance leases addresses on that interface. The image's existing DNS service remains in place. Setup is a local configuration network, not an internet-sharing hotspot or automatic captive portal.

The writable HTTP app binds only to `10.42.0.1:80` while setup is active. Requests require the setup subnet, expected Host/Origin, and a per-process token for mutations. The display endpoint binds to `127.0.0.1:8090`, is read-only, and is not available over Ethernet or client Wi-Fi. No external fonts, scripts, QR services, or cloud APIs are used.

Wi-Fi passwords are written atomically to root-only NetworkManager keyfiles. They are not passed in process arguments, written to app logs, or returned by the setup API. Failed candidate profiles are removed and the prior connection is reactivated when possible. The service needs root privileges for interface creation and NetworkManager profiles; systemd restricts writable paths and applies additional process protections.

## Installation and maintenance

Copy `wifi_setup/` and `deploy/` to the board, then run:

```sh
sudo sh deploy/install.sh
```

The installer is for this Debian-based Orange Pi image, the `orangepi` desktop account, and the `wlan0` adapter. It preserves an existing setup password/configuration on reinstall. It does not reboot the device or disconnect Ethernet.

Useful maintenance commands on the board:

```sh
systemctl status orangepi-wifi
journalctl -u orangepi-wifi -n 50
nmcli device status
sudo systemctl restart orangepi-wifi
```

To disable the app while preserving saved Wi-Fi profiles:

```sh
sudo systemctl disable --now orangepi-wifi
mv ~/.config/autostart/orangepi-wifi-display.desktop ~/.config/autostart/orangepi-wifi-display.desktop.disabled
```

Then close the Wi-Fi display window or log out. NetworkManager continues managing saved Wi-Fi normally.

## Supported networks and limits

- WPA/WPA2 Personal, WPA3 Personal, hidden networks, and open networks are supported.
- Enterprise/802.1X networks and hotel/café web sign-in flows need additional configuration. These are not implemented by this app.
- This implementation requires an IPv4 address before declaring a connection successful.
- The setup subnet `10.42.0.0/24` must not overlap the destination network.
- Phones may switch away from Wi-Fi without internet. Choose to stay connected and use the numeric HTTP address.
- The QR/status screen needs a working desktop/display connection; the phone setup service itself does not depend on the display.

## Development and validation

The app uses the Python standard library, with no pip dependencies. Run:

```sh
.venv/bin/python -m unittest discover -s tests -v
node --check wifi_setup/static/app.js
node --check wifi_setup/static/display.js
sh -n deploy/install.sh deploy/orangepi-wifi-display
```

Tests cover credential validation and escaping, permissions, scan parsing, failed-connection recovery, operation locking, and HTTP access/CSRF restrictions. Live checks on the board verified AP creation, phone DHCP leases, scanning while the AP is active, a successful Wi-Fi connection, persistent autoconnect, automatic AP shutdown, and gateway reachability bound to `wlan0`.

NetworkManager references: [nmcli](https://www.networkmanager.dev/docs/api/latest/nmcli.html), [keyfile profiles](https://www.networkmanager.dev/docs/api/latest/nm-settings-keyfile.html), [wireless settings](https://www.networkmanager.dev/docs/api/latest/settings-802-11-wireless.html).
