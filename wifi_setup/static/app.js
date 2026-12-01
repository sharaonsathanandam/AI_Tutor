'use strict';
const $ = (id) => document.getElementById(id);
let state = null, lastNetworks = '', submitted = false;
function choose(network) {
  $('ssid').value = network.ssid;
  $('security').value = network.security;
  $('password').value = '';
  $('password-group').hidden = network.security === 'open';
  $('form-error').textContent = '';
  for (const button of document.querySelectorAll('.network')) button.classList.toggle('selected', button.dataset.ssid === network.ssid);
  $('password').focus();
}
function render(data) {
  state = data;
  $('status-title').textContent = data.busy ? 'Connecting to your network' : data.connected ? 'Wi-Fi connected' : 'Ready to set up';
  $('status').textContent = data.connected ? `Connected to ${data.network} · ${data.ip}. ${data.hotspot ? 'Setup Wi-Fi closes shortly. Your device will reconnect automatically next time.' : ''}` : data.message;
  $('submit').disabled = data.busy;
  $('refresh').disabled = data.busy;
  if (!data.busy) submitted = false;
  const signature = JSON.stringify(data.networks);
  if (signature === lastNetworks) return;
  lastNetworks = signature;
  $('networks').replaceChildren();
  if (!data.networks.length) {
    const empty = document.createElement('p'); empty.className = 'muted';
    empty.textContent = 'No networks found yet. Refresh, or enter a network name below.';
    $('networks').append(empty);
  }
  for (const network of data.networks) {
    const button = document.createElement('button'); button.type = 'button'; button.className = 'network'; button.dataset.ssid = network.ssid;
    const text = document.createElement('span'), name = document.createElement('span'), detail = document.createElement('small'), strength = document.createElement('span');
    name.className = 'network-name'; name.textContent = network.ssid;
    detail.textContent = network.label;
    strength.className = 'signal'; strength.textContent = network.signal >= 70 ? 'Strong' : network.signal >= 40 ? 'Good' : 'Weak';
    text.append(name, detail); button.append(text, strength);
    button.disabled = !['wpa-psk', 'sae', 'open'].includes(network.security);
    if (button.disabled) detail.textContent += ' · requires additional setup';
    button.classList.toggle('selected', $('ssid').value === network.ssid);
    button.addEventListener('click', () => choose(network)); $('networks').append(button);
  }
}
async function poll() {
  try {
    const response = await fetch('/api/status', {cache:'no-store'});
    if (!response.ok) throw new Error('offline');
    render(await response.json());
  } catch {
    $('status').textContent = state?.connected ? 'The setup hotspot has closed. Check the Orange Pi display for its Wi-Fi connection.' : 'Waiting for the Orange Pi. Stay on its setup Wi-Fi, or check the attached display.';
  }
}
async function post(path, body) {
  if (!state) throw new Error('Wait for the device to load, then try again.');
  const response = await fetch(path, {method:'POST', headers:{'Content-Type':'application/json','X-Setup-Token':state.token}, body:JSON.stringify(body)});
  const data = await response.json(); if (!response.ok) throw new Error(data.error || 'Please try again.'); return data;
}
$('connect').addEventListener('submit', async (event) => {
  event.preventDefault(); if (submitted || state?.busy) return;
  submitted = true; $('submit').disabled = true; $('form-error').textContent = '';
  const payload = {ssid:$('ssid').value,password:$('password').value,security:$('security').value,hidden:$('hidden').checked};
  try {
    await post('/api/connect', payload); $('password').value = ''; await poll();
  } catch (error) { $('form-error').textContent = error.message; submitted = false; $('submit').disabled = false; }
  finally { payload.password = ''; }
});
$('refresh').addEventListener('click', async () => {
  $('refresh').disabled = true;
  try { await post('/api/scan', {}); } catch (error) { $('form-error').textContent = error.message; }
  setTimeout(poll, 4000);
});
$('security').addEventListener('change', () => { $('password-group').hidden = $('security').value === 'open'; });
$('show-password').addEventListener('click', () => { const show = $('password').type === 'password'; $('password').type = show ? 'text' : 'password'; $('show-password').textContent = show ? 'Hide' : 'Show'; });
poll(); setInterval(poll, 3000);
