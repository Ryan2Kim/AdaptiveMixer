# Adaptive Mixer website

This folder is the complete plain HTML/CSS/JS interface. No framework, CDN, remote font, or extra library is required. The existing vendor/mqtt.min.js is used unchanged.

## Run the demo

From the project root, serve this folder locally:

```powershell
python -B -m http.server 8002 --bind 127.0.0.1 --directory web
```

Open http://localhost:8002/?demo=1. Demo mode uses fake songs, progress, player status, model status, and ESP32 heartbeats. Its simulated ESP32 cycles the mood every 20 seconds. Choose a prepared song or drop an MP3 to exercise the flow; demo files are never uploaded or played. No MQTT connection is opened and no fetch is made in demo mode.

## Run with the project services

Run the existing Mosquitto broker, Python player, bridge, and library service as described in the project documentation. Mosquitto must have its MQTT-over-WebSockets listener enabled on port 9001. The library service serves this folder on HTTP port 8000 and accepts raw uploads at /upload.

Open http://localhost:8000/ (or the library service computer's hostname). app.js connects to ws://<the page's hostname>:9001. It uses the same hostname as the page, so localhost on another device means that other device. Serve the live page through the library service, rather than the demo-only static server, so POST /upload reaches the real endpoint.

This task only changes web/. It does not enable the broker listener, start live project services, or change backend behavior. The bridge's existing model/retrain handler reloads saved artifacts; the button sends that request and reports model/status rather than claiming to fit a model in the browser.

## Files and responsibilities

| File | Purpose |
| --- | --- |
| index.html | Semantic page structure, fixed IDs, native form controls, and the library-row template. Loads only local style.css, vendor/mqtt.min.js, and app.js. |
| style.css | All colors, spacing, typography, responsive layout, visibility, drag feedback, and state appearance. Deliberately plain. |
| app.js | All application behavior, MQTT handlers, upload/eject state transitions, slider throttling, validation, status expiry, and fake demo services. |
| app.test.cjs | Dependency-free Node tests with a small DOM/clock/MQTT stand-in; never loaded by the page. |
| vendor/mqtt.min.js | User-supplied local MQTT browser client; unchanged. |
| AI_USAGE.md | AI assistance record scoped to this folder because the task forbids changes outside web/. |

app.js changes presentation with textContent, classes, and data-state, without inline styles or generated HTML strings. The dynamic library clones the row template from index.html. Native input values and disabled flags are also updated to implement the requested slider synchronization and interlocks. Structural markup stays in HTML and every visual rule stays in CSS.

## The one-song radio

The main element is #radio. Its data-state is always empty, preparing, or playing. A loaded song still occupies the slot after playback finishes; it must be ejected before choosing another.

- Empty: choose one ready library entry or one nonempty MP3 of at most 100 * 1024 * 1024 bytes.
- Upload: send the File directly as POST /upload?name=<encoded filename>, with application/octet-stream. The browser supplies Content-Length. No multipart body is built.
- Preparing: remember the 202 response ID and follow only that ID's library/progress messages. Progress received before the HTTP response is cached and matched after the ID arrives.
- Ready: publish player/cmd with {"cmd":"load","song":"songNN"} once. The ready retained library list can recover a missed ready event. Wait for player/status to confirm playback.
- Playing: show the confirmed song and rendered position. Other uploads and library buttons stay disabled.
- Eject: the button and dragging the slot outside the radio call the same function. It sends player/cmd stop, sends library/cancel if preparing, and immediately changes data-state to empty. Late progress cannot restart the ejected song.

After eject, selection remains disabled until the player reports song=null and any active upload/cancellation settles. This matches the upload service's non-null-song guard. Ejecting before HTTP acceptance also cancels again once the accepted ID becomes known. An unconfirmed cancellation times out visibly rather than silently blocking forever. A disconnected command reports an error; reconnect retries pending stop/cancel requests.

Drag is an additional gesture. Native Choose an MP3 and Eject buttons provide a keyboard/touch route. Escape cancels a drag. Errors use a visible role=alert region; status and action messages use text, never HTML interpretation of song titles.

## MQTT and controls

| Topic | Browser behavior |
| --- | --- |
| library/list | Subscribe; render valid unique ready IDs and titles from the retained list. |
| library/progress | Subscribe; match stage/percent/error to the pending upload ID. |
| context/mode | Subscribe; show casual, workout, focus, or karaoke read-only. No live context publications or mood buttons. |
| player/status | Subscribe; show the actual song, playing/finished state, position, and optional error. Idle heartbeats do not erase a pending load. |
| device/status | Subscribe; show Online and RSSI. After 15 seconds without a heartbeat, show Offline and clear stale RSSI text. |
| mix/gains | Subscribe and publish the four dB keys. Ignore updates for a held slider; update other native values/text after full validation and clamping. |
| player/cmd | Publish load, stop, or label JSON with QoS 1 and retain=false. |
| library/cancel | Publish an empty non-retained QoS 1 cancellation request. |
| model/retrain | Publish an empty non-retained QoS 1 request. |
| model/status | Subscribe; show trained/presets and n_rows. Missing replies produce a visible timeout. |

Sliders use -24 to +12 dB, step 0.5. A shared monotonic timer spaces outgoing mix/gains publications at least 100 ms apart, including the final value. Gain telemetry uses QoS 0, retain=false. All subscriptions are restored after reconnecting. Offline controls are disabled and unsent slider work is discarded.

Save this mix sends player/cmd {"cmd":"label"}; it never writes training rows directly. If a final slider update is waiting for its throttle deadline, that gain message is sent before the label on the same connection. An older broker echo cannot replace the unsent value. Save is disabled with no loaded song, no known mood, no connection, or karaoke. The bridge still validates the label and controls persistence.

## Verification

From the project root:

```powershell
node --check web/app.js
node --test web/app.test.cjs
```

Result: 22 tests passed, none failed. They cover local assets, MQTT URL/subscriptions, demo isolation, one-slot gating, raw uploads and error codes, early progress, late/ejected jobs, drag-out/Escape, player errors, karaoke, gain validation and 10 Hz throttling, final-gain-before-label ordering, RSSI expiry, model replies, and library validation.

Local headless Chrome also rendered the desktop view and a 390 px mobile viewport without horizontal overflow. In the actual demo page it exercised selecting a song, changing bass, saving, model status, ejecting, and a synthetic-file upload through preparation to playback. The browser requested only the three local assets; demo mode opened no broker connection and made no upload. Live broker/audio/ESP32 integration remains unverified during this website task.
