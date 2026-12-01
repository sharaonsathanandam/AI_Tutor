# Little Discoveries / Lib

The Orange Pi uses `gemini-3.8-live` for conversation and Aoede speech.
Drawing lessons use **Nano Banana 2 Lite** (`gemini-3.1-flash-lite-image`) for image
creation and **Gemini 3.8 Flash** for independent review and grounded research.
The backend checks an approved cache first, then generates and reviews a drawing.
On rejection it researches a simpler method, generates one replacement and reviews
again. Live only starts lessons, speaks returned steps and handles confirmations.

One AI-generated image encodes six groups of strokes. The Pi reveals them
progressively in the warm display palette, keeping earlier parts fixed. No
object-specific geometry or templates are hardcoded. Accepted images and progress
are saved in PostgreSQL; related tutorial links found on reference pages are saved
separately as unreviewed leads. Failed reviews never become lessons.

See [Drawing guide](../Specs/Drawing_guide.md) for the pipeline, storage and limits.
`deploy/check-image-lessons.py` tests generation/research/review;
`deploy/check-image-live.py` tests spoken step handling with rollback-only database
transactions. Both require `--allow-billable-api`. Local evidence is under
`design-previews/image-rebuild/`. The old `drawing_planner.py` and grounded-vector
report scripts are historical experiments, not the live drawing implementation.

## Using the device after enabling Live

The whole display is Lib's face: two round amber eyes with warm highlights, a
little curved smile and soft peach cheeks on the warm dark background. Gentle
idle breathing and a small peach tongue during speech give it a playful expression.
The physical screen edges provide its outline;
there is no separate head, ears, nose or character border. It is drawn locally.
It blinks occasionally while ready, looks attentive while listening, glances upward
while connecting/waiting for a reply, and moves its mouth with playback volume.
Silence and interruption restore the resting smile. Saved wake/error audio also drives it.
Learning sketches replace the face; ordinary voice-only chat uses the character.
There are no background videos or camera tracking. Cloud drawing review adds API
calls when a plan lacks an approval for the configured reviewer. It does not change
wake, billing, session limits or Wi-Fi behavior.

1. Power on. The fullscreen warm Ready screen, Wi-Fi badge and local wake detector
   start automatically. No cloud connection is opened at startup or in standby.
2. Say **“Libby”**. After a connection succeeds, the saved **“I'm here”** cue plays.
   Then speak in English or Tamil. Follow-up turns do not need the wake phrase.
3. Interrupt by speaking. The paired PulseAudio echo-cancel microphone and speaker
   reduce feedback; Gemini's voice activity detector cancels the old reply. Room
   acoustics, microphone placement and network quality still affect interruption.
4. Say **“go to sleep” / “goodbye” / “தூங்கு”** to end the session. The device closes
   the connection, plays a saved farewell and returns to Ready.

Wake detection runs locally using Vosk, separately from Google's conversation
recognition. It requires the exact word “Libby” with at least 0.65 confidence
on each word. The threshold was reduced from 0.80 to accept less confident exact
matches; recognition for the child's pronunciation still needs an on-device try.
The detector's `--min-confidence` option can override this threshold for testing.
Wake audio and transcripts are not saved.

During a conversation, the bottom of the screen shows observed progress: Hearing
you, Google heard speech, Preparing picture, Waiting for speech, and Reply audio
received. While waiting, animated dots and an elapsed-seconds counter remain
visible, including during long replies; after eight seconds the footer also says
“still waiting.” These labels describe microphone, server and playback events,
not Google's internal reasoning. They do not display questions, API keys or raw
provider messages. A waiting indicator does not change the inactivity timeout.

Visuals are local vector illustrations and animations. The visual tools are
non-blocking, so speech can continue while a picture is
prepared. Animations start when a scene arrives; delayed audio does not freeze
the scene, and a late scene starts at its first frame. Quick local illustrations
are available for rain, the water cycle, a cat, house, tree, flower, fish and sun.
Other subjects use validated model-supplied vector scenes. Drawing requests use
simple outlines and one small spoken drawing invitation at a time.

A visual-only result requests a spoken continuation (`WHEN_IDLE`). Results use
`SILENT` only after audio has already arrived for that turn, to avoid repetition.
An acknowledged question has up to 30 seconds to receive first audio. While that
reply is pending, the ordinary idle farewell is suppressed; if audio never arrives,
the app closes the session with a distinct local “My reply didn't come through”
notice. Pictures do not extend this deadline, and there is no automatic retry.

Logs report accepted/rejected visual command counts with validation reasons and
first audio arrival per turn (`after_transcript_ms`, measured from the most recent
server input transcript; -1 means none was received). These timings do not measure
the child's complete speech-to-speaker latency. They contain no question text.

Lib follows the child's language, including English/Tamil mixing, and honors
“speak Tamil” or “speak English” for that conversation. Ordinary chats use Lib's
animated face. Illustrations are optional: **“just talk” / “no pictures” /
“படம் வேண்டாம்”** suppresses drawings; **“show pictures” / “படம் காட்டு”** allows
helpful sketches again. Visual commands are validated data, never executable code.
The child does not need to read or use a keyboard. The existing phone Wi-Fi setup
returns automatically when disconnected; the top-right badge shows the network.

## Session and cost controls

- A new connection requires a new wake event. There is no automatic reconnect.
- Disconnect after **30 seconds without detected user activity**, or **one hour
  total**, including connection setup (`--max-session-seconds 3600`). Playback
  alone does not reset inactivity. Say “go to sleep” to end a conversation sooner.
  Google or network conditions can still close a connection.
- A failed handshake times out after 20 seconds. Failures close the audio/client
  and play a saved, local error cue. A fresh wake is needed to try again.
- Audio is sent to Google only during an active session. Local audio buffers and
  temporary transcripts are held in memory, not saved by this app. Google account
  data-handling rules still apply to cloud use.
- Session limits reduce unattended usage; they are **not a dollar cap** or a
  guarantee of free usage. Account tier and current pricing determine charges.
- Google generates conversational speech. The old Piper voice is retained only
  as saved WAV files for “I'm here” and session notices; no local TTS runtime runs.

## Parent terminal commands

Connect with `ssh orangepi@10.0.0.71` on the current network. On the Pi:

```sh
orangepi-tutor-control status
sudo orangepi-tutor-control sleep
sudo orangepi-tutor-control disable-live
# Only after accepting potentially billed usage:
sudo orangepi-tutor-control enable-live --allow-billable-api
```

`sleep` ends the current session and restores Ready while preserving the selected
mode. `disable-live` persistently returns to network-blocked local standby, including
after a reboot. `enable-live` persistently enables wake-triggered sessions; it does
not connect immediately. No SSH is needed for everyday wake, chat and sleep.

## Installation and credentials

`sudo sh deploy/install-live.sh` migrates an existing Orange Pi tutor installation.
It installs the pinned Google SDK and current app, generates fixed local cues,
switches to network-blocked standby, then uninstalls project-owned offline components:
Gemma/Qwen weights, llama.cpp, Whisper/Silero assets, Piper/sherpa runtime and dynamic
voice models. It removes the Gemma/Qwen services and old one-shot Live test service.
The USB microphone driver, echo cancellation, HDMI/display setup, Wi-Fi app,
small Vosk wake model/runtime, and saved cue pack remain.

The Google key is stored separately as a single `api_key=...` entry in
`/etc/orangepi-tutor/google.env` (root-owned directory 0700, file 0600). Only this key
is transferred from the workspace `.env`; SSH passwords and other entries are not
copied. Do not source `.env` as shell code or put keys in command-line arguments.
Enabled mode uses systemd `LoadCredential` to give the service a private credential
file. Disabled standby has no credential mount and denies non-loopback traffic.

The staged Live configuration is
`/opt/orangepi-tutor/deploy/orangepi-tutor-live.conf`. The control command installs
it as `/etc/systemd/system/orangepi-tutor.service.d/live.conf` only on explicit
enablement. Service `orangepi-tutor` starts at boot and remains the display service.

Previous offline source and experiments are retained in this workspace; the Pi
has a small pre-migration source archive, not offline model backups. Historical
implementation notes are in [OFFLINE_ARCHIVE.md](OFFLINE_ARCHIVE.md); those do not
describe the currently installed backend.

## Verification

Tests use fake sessions and local audio. They cover the no-API startup gate,
credential access gate, multiple speech turns, visual validation, interruption,
bounded playback queues, English/Tamil controls, sleep cleanup and idle shutdown.
The real SDK configuration can be validated locally without connecting.
Current authorized drawing checks and measured results are recorded in
`Specs/Drawing_guide.md` and `design-previews/`. Synthetic text tests do not verify
microphone recognition, physical speaker playback or English/Tamil child-speech quality.

Migration validation (2026-11-02): all 89 workspace tests passed. The Pi also passed
41 relevant tests inside a transient systemd service denying external network
access. Its real paired audio devices, saved cue files and SDK configuration passed
local checks. Gemma, Qwen and the old Live test units are absent. Startup initially
used network-blocked standby; wake-triggered Live was enabled after parent approval.
The real connection test stopped on Google's billing rejection without retrying.
The tutor installation is approximately 166 MB after
removing the offline model and speech runtimes.

Reference: [Google Live SDK guide](https://aistudio.google.com/docs/live-api/get-started-sdk),
[Live capabilities](https://aistudio.google.com/docs/live-api/capabilities),
[model details](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-live),
[pricing](https://ai.google.dev/gemini-api/docs/pricing).

Drawing alternatives: say “show me another way,” “make this easier,” or describe
a desired change. Live passes the request to a fresh generation with preferences;
approved versions and their progress are kept separately. Ask questions or request
an explanation freely without advancing the drawing. The v3 policy prefers basic
shapes over long, difficult outlines.

### Local monitoring and interrupted stories

The Pi records private, bounded diagnostics in `/var/lib/orangepi-tutor/monitor/`.
`orangepi-tutor-monitor` shows current health and recent session outcomes;
`orangepi-tutor-monitor --follow` follows live events. Run these as `orangepi`
(or with sudo). `journalctl -u orangepi-tutor -f` also includes major events.

Session records include a correlation ID, model, connection stage, first-reply
wait, interruptions, audio chunks played, queue high-water mark, and the end
reason (`idle`, `sleep`, `limit`, `response_timeout`, `stopped`, `cancelled`, or
`error`). Errors include the failing component, exception class, and numeric
API/WebSocket code when available. Raw exception messages, conversation text,
recordings, drawings, and credentials are not written by this monitor.
A `session_started` without `session_ended` can indicate abrupt process death;
check the service journal and restart count in that case.

`orangepi-tutor-health.timer` samples service state, restart count, load,
available memory, disk space, and maximum thermal-zone temperature every 30
seconds, independently of the app. It flags inactive service, under 250 MB
available RAM, under 500 MB disk space, or temperature at least 85 C. These are
local diagnostic flags, not external notifications. Each stream rotates at
2 MB with four backups (about 20 MB total). Retention is size-based; oldest
records eventually expire. No cloud calls or additional packages are needed.
Automatic service restarts are also flagged; this counter lasts until an
explicit service restart. Python's fatal-error handler is enabled so native
crashes can leave stack diagnostics (without local variable values) in the
service journal. The journal's retention is managed separately by journald.

The conversation's inactivity timer now resets on played audio as well as
child speech, so listening to a long story does not count as inactivity. Quiet
time after playback still ends the session after the configured idle interval.
The one-hour maximum and first-response timeout remain effective. Monitoring
diagnoses network/API/audio failures; it does not automatically resume a
failed cloud session or replay an unfinished story.

Install the monitor alongside the live application: copy
`deploy/orangepi-tutor-monitor.conf` to the service's drop-in directory, the
health service/timer to `/etc/systemd/system/`, and the executable monitor
wrapper to `/usr/local/bin/`. Reload systemd, enable/start the health timer,
and restart `orangepi-tutor` to apply the writable state directory.
`sudo sh deploy/install-monitor.sh` installs these units and performs that
restart from the deployed source tree.

### Live operations dashboard

Open **http://10.0.0.71:8091/** on the home network. The read-only dashboard
refreshes once per second and is served by `orangepi-tutor-dashboard.service`,
a separate process with a 192 MB memory limit and 25% CPU quota. It shows the
current session, configured model roles, active drawing calls with running
durations, recent stages, reply timings, review verdicts, numeric API errors,
interruptions and device health. Session filtering and pausing are available.
Only events recorded after instrumentation contain detailed stage timing.
A stale heartbeat is shown as unconfirmed rather than continuing to claim
that Libby is listening. Device health is sampled separately every 30 seconds.

Current production request paths:

| Request | Model / local operation | Checks that can delay output |
| --- | --- | --- |
| Conversation or story | `gemini-3.8-live`, streaming audio | Local audio validation; 20-second connection timeout; 30-second first-response timeout; 30-second quiet timer; one-hour session maximum |
| New drawing: plan | `gemini-3.8-flash` | Exactly six beginner additions |
| Drawing image | `gemini-3.1-flash-lite-image` | Local image decoding and six color-group validation |
| Blind recognition and lesson review | Two separate calls to `gemini-3.8-flash` | Recognizability, simple strokes, proportions, consistency and requested changes |
| Rejected drawing fallback | `gemini-3.8-flash` with Google Search and URL Context | Retrieved references, reference-method review, new image, then both image reviews again |
| Saved drawing | PostgreSQL lookup and approval/digest validation | No new drawing-model calls for an ordinary cache hit |

Ordinary stories do **not** pass through the drawing reviewer or grounded search.
The story prompt now explicitly permits a complete short story despite the
ordinary one/two-sentence conversation rule. The visual timing limit does not
apply to spoken stories. Interruptions still stop playback immediately.

Drawing preparation has a 240-second overall budget, up to 60 seconds per image
call and 35 seconds per text/review call, and at most two image attempts. Calls
are sequential where later stages need earlier outputs; these checks can make
a new drawing much slower than ordinary speech. They are visible in the timeline.
No additional LLM calls are made by monitoring. The UI does not expose model
internal reasoning or infer why an ordinary completed model turn ended.

Reply `wait_s` now runs from the **first observed input transcription** to first
reply audio; `since_last_transcript_s` reports time since its latest fragment.
Neither is an exact end-of-microphone-speech measurement. Earlier monitor records
used a resettable timer and can understate delays. `generation_complete`,
`turn_complete`, `playback_drained`, `interrupted`, and provider `go_away` warnings
are recorded separately. Monitoring does not automatically reconnect sessions.

`http://10.0.0.71:8091/metrics` exposes Prometheus-compatible gauges. They represent
the retained log window, not lifetime counters. The dashboard reads bounded
local JSON logs; it does not require Grafana, Prometheus, or Loki. Those servers
are not installed by this change. The systemd unit restricts access to localhost
and the current home subnet (`10.0.0.0/24`); adjust that allowlist after a subnet
change. There are no app control or file-download endpoints. The built-in UI
shows no conversation text or recordings.

Drawing lessons are limited to two new starts per device per day, resetting at
midnight America/Chicago time. Cached starts and new variants count; continuing,
repeating or resuming an unfinished lesson does not. PostgreSQL `image_attempts`
records `started_at`; check before generation and again under a transaction lock
when starting. Apply `deploy/drawing-guide.sql` before updating the app. Historical
attempts retain NULL start times, so accounting begins at feature activation.
