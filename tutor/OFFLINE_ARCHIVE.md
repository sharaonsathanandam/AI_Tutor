# Little Discoveries

Native 640×480 Pygame implementation of `../Specs/Specs_v1.md`, with warm visuals and spoken
interaction for an early reader. The installed mode is **offline Gemma 4 E2B with
English and Tamil speech**. The earlier Qwen model remains available for rollback.
Say “Hey Lib”, wait for “I'm here”, then start talking. You can chat about your day,
likes, feelings, pretend games, or learning questions, and continue without repeating
the wake phrase. It says “Let me think” if an answer takes more than two seconds.
Ordinary conversation defaults to a calm ring; helpful illustrations remain available.
The installed session returns to Ready after 45 seconds idle or ten minutes total.
The screen stays on. These are local sessions, with no API connection.

Speak English or Tamil after the English wake phrase. Lib normally matches your
language. **“Speak Tamil” / “தமிழில் பேசு”** requests Tamil replies; **“Speak English” /
“ஆங்கிலத்தில் பேசு”** requests English replies. **“Match my language”** restores automatic
reply selection. These choices last until the session ends. Recognition still accepts
either language. Short, clear sentences work best; spontaneous child speech and
mixed English/Tamil sentences need household testing.

- **“Just talk” / “no pictures”** keeps only the calm ring for this conversation.
- **“Show pictures”** allows illustrations again when helpful.
- **“Stop” / “wait”** stops the current reply and keeps listening.
- **“Go to sleep” / “goodbye”** ends the conversation with a spoken goodbye.
- **“Set up Wi-Fi”** requests the phone setup screen.

With the paired echo-cancel devices available, speech recognition continues while
Lib thinks or speaks. Recognized speech cancels the current reply and clears its
visual; the complete new utterance becomes the next turn. An interrupted answer
is not stored as though the child heard it fully. Recognition takes time, so barge-in
is not instantaneous. Room noise, speaker volume, placement and children's speech
can affect it. If echo cancellation is unavailable, capture ignores playback and a
short echo tail to prevent self-conversation; wait until speech finishes in that case.
The short initial “I'm here” greeting finishes before conversational listening begins.

## Installed bilingual backend

- Official Google Gemma 4 E2B instruction model, QAT Q4_0 GGUF, 3.35 GB download,
  revision `675cff42a74c774d6cb76f76d8eacb49b48c9b93`, Apache 2.0. llama.cpp b11960
  runs it on the Pi CPU at `127.0.0.1:8081`, with thinking disabled and a 2048-token
  context. `orangepi-gemma.service` replaces `orangepi-qwen.service` at startup.
  Both the model and app deny external network access. This is downloaded Gemma,
  not Gemini/Google Live; no API key, account, or billable inference is used.
- Whisper small INT8 via sherpa-onnx 2.0.1 recognizes English and detects Tamil.
  Tamil/related-language detections receive a second pass with Vasista's Tamil-tuned
  Whisper small, using the pinned ippocode ONNX conversion. Model paths and hashes
  are in `deploy/install-gemma.sh`. The decoder's six-token-per-audio-second limit
  cut off Tamil words during validation. Bounded in-memory silence padding on the
  Tamil pass expands that budget without recording more audio. Input is capped at
  16 seconds and the padded buffer at 28 seconds. This is a workaround for this
  pinned decoder version, not a guarantee of accurate transcription.
- Silero VAD detects speech while a separate thread transcribes completed utterances.
  One second of in-memory pre-roll preserves words spoken before VAD confirms speech.
  A new speech start interrupts output/inference and invalidates old recognition.
  Only one pending utterance is retained. The existing paired WebRTC echo filter is
  used for listening during playback, with turn-taking fallback if unavailable.
- English keeps the preferred Piper Hi-Fi-CAPTAIN female voice. Tamil uses tinisoft's
  Piper Rasa female medium model, revision `89e15edafc8b31e66ddf25f2adbe3bd3f20a9496`,
  released under CC BY 4.0 with attribution to AI4Bharat's Rasa dataset. English
  spans in mixed replies use the English voice, so a mixed reply can change voice.
  Tamil voice quality still needs the family's listening feedback.
- Initial text-only Gemma tests took 22.70 seconds in English and 12.35/13.83 seconds
  for Tamil questions. Speech recognition and synthesis add time. Tamil decoding
  with the two-thread diagnostic took about 10–12 seconds after padding; production
  uses four threads. This setup prioritizes bilingual capability over response speed
  and is not an instant conversational system.
- Standby, ten-minute hard session limit, 45-second idle limit, warm display,
  phone Wi-Fi setup, and “Hey Lib” remain. No child audio, transcripts or generated
  reply files are saved. Public synthetic test phrases are used for validation.

Install on the existing offline Pi setup with `sudo sh deploy/install-gemma.sh`.
It verifies every model/config/token checksum before activation and restores Qwen
if activation fails. For manual rollback on the Pi:

```sh
sudo sh /opt/orangepi-tutor/deploy/restore-qwen.sh
```

This restores Qwen with the earlier English Vosk recognizer and voice; it does not
enable Google Live. The downloaded Gemma/Tamil files remain for future use.

Sources and attribution: [Gemma official quantized model](https://huggingface.co/google/gemma-4-E2B-it-qat-q4_0-gguf),
[Whisper](https://github.com/openai/whisper),
[Tamil Whisper model](https://huggingface.co/vasista22/whisper-tamil-small),
[ONNX conversion](https://huggingface.co/ippocode/indic-asr-onnx),
[Tamil Piper voice and Rasa attribution](https://huggingface.co/tinisoft/piper-ta_IN-rasa_female-medium),
[decoder token limit](https://github.com/k2-fsa/sherpa-onnx/blob/v2.0.1/sherpa-onnx/csrc/offline-whisper-greedy-search-decoder.cc).

## Previous Qwen backend (rollback)

- Qwen2.5-1.5B-Instruct Q4_K_M, official Qwen GGUF, approximately 1.1 GB. A compact
  model was selected for the Pi's CPU; this is less capable than a large cloud model.
  Early measurements were 18 seconds for the first answer and 8 seconds for a
  follow-up. Response times vary with question length and context. Factual mistakes
  are still possible; the system prompt is guidance, not a correctness guarantee.
- llama.cpp b11960 serves only `127.0.0.1:8081`. Its service and the tutor have
  external network access denied. No Google key or SDK is used for offline replies.
  The model stays loaded in RAM but generates only when asked; there is no idle
  conversation or demo loop. The normal Wi-Fi setup and badge still work.
  With no Wi-Fi, the tutor stays visible. Say “Hey Lib”, then “set up Wi-Fi” to show
  the phone setup QR for up to two minutes when disconnected. The hotspot and phone
  page remain available in the background. The Wi-Fi display controller suppresses
  automatic QR popups while the offline tutor configuration is installed.
- Vosk recognizes speech locally. Piper generates new replies with the preferred
  `en_US-hfc_female-medium` voice. Audio, recognized text, conversation history, and
  generated reply audio stay in memory and are discarded; no conversation files
  are written. The model server's request logging and core dumps are disabled.
- Qwen chooses among eleven bounded illustrations, or a new outline of up to eight
  points. The local renderer validates the result and uses a breathing ring for
  unsupported visuals. This is generated speech with simple animated diagrams,
  not rendered video. There is no generated-code execution.
- The voice loop runs in a separate process so a native ASR/TTS failure cannot
  take down the display. Cancellation terminates its process group, including audio
  capture/playback. Wake listening resumes after the conversation ends.
- Install/reproduce with `sudo sh deploy/install-offline.sh`. It verifies pinned
  runtime/model SHA-256 hashes, retains licenses, installs Vosk in the existing
  voice environment, enables `orangepi-qwen`, and sets an offline systemd override.
  Both services start automatically after reboot. Downloads need internet during
  installation; normal use needs neither internet nor an API account.

Sources: [Qwen model and license](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF),
[llama.cpp server](https://github.com/ggml-org/llama.cpp/tree/master/tools/server).

To return to wake-only standby, remove
`/etc/systemd/system/orangepi-tutor.service.d/offline.conf`, run
`sudo systemctl daemon-reload`, then `sudo systemctl restart orangepi-tutor`.
This does not enable Google. The optional Google adapter remains disabled; its
earlier one-session test crashed and was superseded by this offline implementation.

## Installed behavior

- Startup shows a gently moving warm ring and a small “Ready” status. No demo scenes
  or narration loop. The display stays on, with screen blanking and DPMS disabled.
  The app reasserts those settings once a minute to handle desktop startup timing.
- Say **“Hey Lib”**, then pause. In offline mode the local voice says **“I'm here.”**
  and listens for a question. The optional wake-only `--mode standby` instead gives
  the acknowledgement and returns to quiet standby without answering questions.
- Vosk runs in a separate local process using a small English model. Microphone
  audio and temporary recognition results are discarded, never logged or uploaded.
  Only wake/ready/unavailable events leave the detector. The UI reports an unavailable
  microphone instead of implying it is ready, and the detector retries after recovery.
- Fullscreen is explicitly restored after Wi-Fi setup and if the desktop minimizes
  the app. On this XFCE image, login can also remove fullscreen and reposition a
  still-visible SDL window off-screen. The app checks the window manager's actual
  `_NET_WM_STATE_FULLSCREEN` property every two seconds, then forces a new fullscreen
  transition from position (0,0) when needed. SDL's cached visibility alone missed
  that boot-time failure.
  A subsequent real reboot verified automatic startup, a viewable fullscreen window
  at (0,0), zero service restarts, and the visible Ready screen with the Wi-Fi badge.
- A dark brown canvas, muted warm shapes, and no narration captions or lesson titles.
  Even white/blue hex colors from model output are locally dimmed and warmed.
- Short spoken demo phrases generated by Piper's local neural voice, with no cloud
  requests. The installed voice is `en_US-hfc_female-medium`, at 1.12× normal duration
  and 65% synthesis volume. Only public demo and wake-response clips are saved; microphone
  recordings are not. These are not Gemini speech.
- A single optional number, symbol, or tiny word (up to four characters). Sentences
  and long words are rejected. The small footer is parent-facing operational status.
- Incremental vector outlines, translation/rotation/scale, orbits, waves and flaps;
  a bounded particle field; and a volume-responsive ambient ring as the fallback.
- Existing top-right Wi-Fi badge and phone-based Wi-Fi setup remain available.
  The tutor minimizes and pauses narration while the setup QR screen is needed.
- Software rendering avoids the image's broken accelerated GL path. The observed
  tutor CPU use fell from about 102% to 11% after this change (one brief sample).

Optional `--mode demo` scenes advance every 16 seconds. They are examples, not a
child-led lesson, and are no longer used at startup.
The Live system instruction instead follows the child's pace, invites one action,
uses short familiar spoken phrases, and waits before advancing a three-period lesson.
Ordinary mistakes lead to a safe visual demonstration and self-correction.

Validation: 77 automated tests pass, including Tamil voice routing, local language
commands, bounded Tamil decoder padding, second-pass recognition routing, stale
recognition rejection, Gemma request configuration, conversation interruption, cancellation
of obsolete inference, completed-answer history, voice-mode commands, paired echo
device selection, disconnected-Wi-Fi display behavior,
bounded offline visuals and history,
loopback-only inference requests, invalid-response rejection, a single Live attempt exiting
after failure without retry, quiet startup, spoken wake
acknowledgement without a cloud call, the off-screen/fullscreen
regression, no session at startup, and
closing a fake Live connection after inactivity. A synthetic “Hey Tutor” clip was
recognized, while two unrelated clips were ignored; an earlier synthetic attempt
missed, so this is not a recognition-accuracy benchmark. The speaker-to-microphone
test did not trigger a wake event. The user subsequently confirmed that their child
saying the phrase triggered “I'm here” on the display. Say the phrase alone and pause briefly.
No Google session was opened for these checks.
The 0.82-second neural wake clip was generated on the Pi. Triggering the app's wake
action with a simulated Space key produced audio on the HDMI output monitor; this
checks app playback, while the user's earlier voice test confirmed wake detection.
An on-device offline end-to-end test synthesized a question in memory, recognized
it with Vosk, generated a Qwen answer, played it with Piper, and captured the real
falling-ball canvas. It returned to standby without a cloud call. This verifies the
pipeline with synthetic speech; the child's spontaneous questions and room acoustics
still need testing. Warm inference samples took about 5–8 seconds; the first was
about 18 seconds. A follow-up answer assumed an unspecified push direction even
after prompt guidance, so the small model's reasoning remains a limitation.

Conversation update checks on the Pi: a speaker-only phrase produced no recognized
speech through the echo-cancel microphone. Injected synthetic “wait” through a local
test audio source was recognized by Vosk and cancelled actual speaker playback about
1.02 seconds after injection, while keeping the conversation open. Direct cancellation
completed in 0.004 seconds after the controller event. This verifies the recognition
and playback path, not far-field child speech or all room acoustics. Two canned chat
turns selected the voice-only ring; before prompt trimming they took 27.88 and 9.74
seconds. Offline chat currently has noticeable gaps and is not low-latency streaming.
After trimming the prompt, “I like cats” and the contextual follow-up “What sound do
they make?” took 6.78 and 7.21 seconds and both kept the ring. These short samples do
not establish latency for longer questions. The updated worker also passed the full
synthetic Vosk → cancellable Qwen subprocess → Piper → display test with a falling
ball illustration. Removing the echo module verified automatic recreation within
seven seconds. Final checks found all services active/enabled, zero automatic
restarts, Google Live inactive, and the Ready screen with the Wi-Fi badge visible.

Gemma update: English and Tamil canned text questions produced language-appropriate
answers. The full synthetic Tamil audio → VAD → recognition → Gemma → Piper → display
path completed. A question about a cat was transcribed with an incorrect Tamil word,
and Gemma asked for clarification; this validates operation, not recognition accuracy.
The Tamil-tuned decoder recovered a complete canned sentence about a cat meowing
after the token-budget workaround. The new VAD's speaker-only probe produced zero
speech events. Real child speech, mixed-language recognition and voice quality remain
household acceptance checks. No real Google inference was used in these checks.

## USB microphone and speakers

The connected **G22 SF-560** (`ff01:000f`) is already supported by the kernel's
`snd-usb-audio` driver. Its capture interface supports stereo PCM16 at 44.1/48 kHz.
No third-party driver is needed. On this vendor image, PulseAudio did not expose
the device automatically and selected the HDMI playback monitor as its input.

`orangepi-mic.service` provides `Tutor_USB_Mic` using stable ALSA ID
`hw:CARD=SF560,DEV=0` at 48 kHz stereo, then selects it as the default input.
PulseAudio converts it to the Live adapter's 16 kHz mono PCM format when requested.
The setup process checks every five seconds and recreates a missing source after
USB or PulseAudio recovery. It never records audio itself. The separate standby
detector uses that source locally for wake detection. A newly created source
gets 65% input gain and is unmuted; existing user volume/mute choices are preserved.
The mic reports an unusual gain range, so its advertised dB mapping is ignored.

The same setup service also maintains PulseAudio's local WebRTC echo-cancel module,
with source `Tutor_Echo_Mic` and sink `Tutor_Echo_Speaker`, paired to `Tutor_USB_Mic`
and `HDMI-Playback`. Offline conversation explicitly uses both filter devices;
wake detection continues using the raw microphone. The filter is restored after
boot or PulseAudio recovery. It does not change the desktop's default output.

A four-second local capture check succeeded: approximately 55,192 samples after
discarding startup, RMS 63.73, peak 318, zero clipped samples. Only statistics were
printed; speech was not stored, transcribed or uploaded. This verifies capture, not
speech recognition or far-field voice quality. Real conversation still needs an
audible speaker, appropriate placement, and acoustic testing.

After the device restart, capture passed again (RMS 54.93, peak 210, no clipping).
Removing the PulseAudio microphone module also verified that the background setup
service recreates and reselects it automatically. A 20-second HDMI monitor check
detected the demo narration (peak 12,315); this verifies the software output path,
not whether a physical speaker can be heard in the room. The on-device screenshot
confirmed the warm canvas and visible top-right `Oliviabi-5G` network badge.

Output currently follows the desktop's default **HDMI-Playback** sink. The USB
SF-560 is input-only. HDMI software output does not establish that the display has
an actual speaker. A separate speaker must be selected as the default output (or
passed through `--sink`) if the display has no speaker.

## No-spend boundary

The offline installer does not copy `.env`, install the optional Google SDK, or make
any Google API request. The deployed tutor service uses `--mode offline`; the base
installation without the offline override uses `--mode standby`.
External network access is denied by its systemd unit and by a Python audit guard;
only local IPC and the local Wi-Fi status endpoint are needed. Piper generation and
clip playback run locally; package/model downloads happen only during installation.

Live mode refuses to start unless both `--mode live` and `--allow-billable-api`
are explicitly supplied, with an explicit model and a session limit of 10–300
seconds. Even when enabled, it starts in standby and creates no client or connection
until a deliberate wake event. The key is read only after that event, the cost gate,
and microphone validation. Wake detection pauses during a cloud conversation.
After **30 seconds without speech activity** (configurable 10–60 seconds), or the hard
session limit (120 seconds by default), the connection and microphone stream close,
the illustration clears, and local standby resumes. Space starts/stops a session
for optional keyboard testing. Wi-Fi setup also closes an active session.
Sessions close on error and never reconnect without another wake event. A time limit is **not a
spending guarantee**, and free-tier availability must never be assumed. Do not
enable Live under the current no-spend instruction. The installed service's network
restriction would also need deliberate reconfiguration before it could reach Google.

## Data and timing

### Prepared single-session Live test

The Pi has a separate `live-venv` with the optional Google SDK, validated without
connecting to Google. `orangepi-tutor-live-test.service` is installed but inactive
and is not enabled at boot. It must only be started after explicit authorization
for potentially billable use and provisioning its temporary credential.
It waits for “Hey Lib”, opens at most one session (including a failed attempt),
and plays the local “I'm here” cue after connection, before microphone streaming.
The session ends after 30 seconds of inactivity or 120 seconds total. The entire
test service also has a 600-second limit, including time spent waiting for wake.
On exit its cleanup removes the temporary credential from `/run` and starts the
normal network-blocked standby service. Reboot also returns to normal standby.
The first authorized Live test on October 30 exited with SIGSEGV and correctly
restored standby and removed its credential. The existing logs do not establish
whether Google connected before that crash. Subsequent local checks passed: the
full UI/audio/animation flow using a fake session, real SDK WebSocket transport
against a local server, and a TLS-only handshake without any API request.
The cause is not yet isolated. Live test crash tracing and stage-only logs are
now enabled (no transcripts, raw audio, provider error text, or keys). Core dumps
are disabled. A further billable test requires fresh authorization because the
original approval was for one session only.

`vector_canvas` accepts JSON data only. Nothing is evaluated as code, opened as a
URL, or executed as a command. Bounds: 64 commands, 24 objects, 15 points per path,
240 particles, 32 KiB payload, 60-second animation timeline. Bad shapes are discarded
individually and trigger the ambient ring while valid shapes remain.

Coordinates are absolute logical canvas coordinates. The spec's illustrative key
example includes a negative coordinate; that example must be translated inside the
canvas before use, or the validator safely rejects it. Paths reveal incrementally,
transforms interpolate and hold their end pose, and runtime bounds are checked.

Animation starts relative to first PCM playback with an estimated 40 ms output
latency. This is approximate synchronization, not guaranteed word alignment. Tool
scenes are staged per speech turn and interruption flushes pending audio/visuals.
Particles and orbits are illustrations, not a quantitative physics solver.

## Installation and maintenance

On this Debian Orange Pi image with the `orangepi` autologin desktop:

```sh
sudo sh deploy/install-tutor.sh
systemctl status orangepi-tutor orangepi-mic
journalctl -u orangepi-tutor -u orangepi-mic -n 30
pactl get-default-source
pactl list short sources
```

The installer adds only missing `python3-pygame`, `espeak-ng`, `pulseaudio-utils`,
`alsa-utils`, and `x11-utils` packages. App files live in `/opt/orangepi-tutor/tutor`.
On first installation it also runs `install-wake.sh`, which installs Vosk 0.3.45 in
`/opt/orangepi-tutor/wake-venv` and downloads `vosk-model-small-en-us-0.15` under
`wake-model/`. The model uses Apache 2.0; its license is retained in the downloaded
directory. [Official model details](https://alphacephei.com/vosk/models).
Both services start automatically; no keyboard, touchscreen or SSH is needed for
ordinary startup. Credentials and Wi-Fi profiles are not changed by this installer.
The tutor waits for both the user's X display and an initialized window manager
before launching, through `/usr/local/bin/orangepi-tutor-wait-display`. This avoids
opening its window before XFCE can manage it. The installer flushes writes to
disk before finishing because this image uses a long filesystem commit interval.

To stop the tutor and local wake listening while preserving Wi-Fi and microphone setup:

```sh
sudo systemctl disable --now orangepi-tutor
```

## Manual microphone test

In a terminal on the Pi, run `sudo orangepi-mic-test`. From another computer,
run `ssh -t orangepi@10.0.0.52 'sudo orangepi-mic-test'`.
Watch the attached Pi display: a seven-second countdown is followed by eight seconds
of recording and then playback. A level meter shows input activity. The recording
stays in memory, is discarded afterward, and is never uploaded. The tutor pauses
during the test and resumes afterward if it was previously running. Press Escape
on the Pi or Ctrl+C in the terminal to cancel. `sudo orangepi-mic-test --check`
checks display/microphone availability without recording.

## Neural demo voice

Run `sudo sh deploy/install-voice.sh` after installing the app to install/rebuild the
voice pack. Piper 1.8.0 lives in its own `/opt/orangepi-tutor/voice-venv`; the desktop
Python environment remains unchanged. The installer generates all eleven demo cues
and the short wake acknowledgement
with network access blocked during inference, validates each WAV, and switches the
`/opt/orangepi-tutor/voices` symlink only after generation succeeds. Playback loads
these small clips, avoiding model-loading delays or neural inference during lessons.

Clip filenames are hashes of their exact spoken text. Rebuild the pack after editing
demo cues. A missing or corrupt clip falls back to the old local eSpeak voice so the
display continues working. The manifest records the voice, model checksum, speaking
settings and clip durations. No API key is involved in this installation.

The voice uses the **Hi-Fi-CAPTAIN** female US English dataset from NICT, released
under **CC BY-NC-SA 4.0**. This installation is for personal, noncommercial use.
The model card is retained beside the model and generated clips.
[Voice model card](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/hfc_female/medium/MODEL_CARD),
[dataset and attribution](https://ast-astrec.nict.go.jp/en/release/hi-fi-captain/),
[license](https://creativecommons.org/licenses/by-nc-sa/4.0/),
[Piper source and GPL license](https://github.com/OHF-Voice/piper1-gpl).

Development checks (no real Google calls):

```sh
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m tutor.app --headless --duration 1 --screenshot /tmp/tutor.png
sh -n deploy/install-tutor.sh
```

Tests cover unsafe/malformed payloads, bounds, animation, warm colors, rejection of
reading-heavy text, microphone setup/recovery, local narration, fake Live stream
events, interruption, and the no-spend gate. Real SDK configuration validation is
local only and skips if `requirements-live.txt` has not been installed.

References: [PulseAudio source modules](https://wiki.freedesktop.org/www/Software/PulseAudio/Documentation/User/Modules/),
[eSpeak NG guide](https://github.com/espeak-ng/espeak-ng/blob/master/docs/guide.md).
