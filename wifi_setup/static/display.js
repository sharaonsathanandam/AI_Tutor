'use strict';
const $ = (id) => document.getElementById(id);
async function poll() {
  try {
    const response = await fetch('/api/status', {cache:'no-store'});
    if (!response.ok) throw new Error('offline');
    const state = await response.json();
    $('setup').hidden = !state.hotspot || state.connected;
    $('connected').hidden = !state.connected;
    $('starting').hidden = state.hotspot || state.connected;
    $('heading').textContent = state.connected ? 'Ready to go' : state.busy ? 'Connecting to Wi-Fi…' : 'Connect from your phone';
    $('ssid').textContent = state.setup_ssid; $('password').textContent = state.setup_password;
    $('network').textContent = state.network; $('ip').textContent = `Wi-Fi address: ${state.ip}`;
    $('status').textContent = state.message;
  } catch { $('status').textContent = 'Waiting for the Wi-Fi setup service…'; }
}
poll(); setInterval(poll, 2500);
