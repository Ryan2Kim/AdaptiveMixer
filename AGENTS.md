# Project: Adaptive Mixer (EE 250 final project, due Dec 7, 2026)
A music player for the user's own mp3 files that re-mixes stems live. Each song is
prepared once with Demucs (htdemucs, run from the separate environment ~/demucs-env)
into 4 stems: drums, bass, vocals, other (WAVs in stems/htdemucs/<song_id>/). A Python
player mixes the stems with per-stem gains. Gains depend on a context chosen with 4
buttons on an ESP32-S3 (casual, workout, focus, karaoke) or on the website, and on
features of the song computed from its stems. A website (plain HTML/CSS/JS, MQTT over
WebSockets, no Flask) shows and controls everything.

# Architecture (do not change without asking)
- Nodes: ESP32-S3 (ESP-IDF v6.1-beta1, C), laptop (Mosquitto broker, bridge.py,
  stem_player.py), and the browser website.
- Only small JSON/text messages travel over MQTT, never audio. Never commit, upload
  or share audio or stems.
- Stem order everywhere: drums, bass, vocals, other.
- Songs must be prepared before playback (minutes); prepared songs play instantly.
- Song features (tempo_bpm, bass_low_share, drums_share, bass_share, vocal_share,
  brightness) are computed once from the stems at prepare time (FFT) and saved in
  data/song_features.json.

# MQTT contract (single source of truth)
- context/mode     ESP32 or website -> bridge: casual|workout|focus|karaoke (QoS 1, retained)
- mix/gains        bridge -> player: {"drums_db":0,"bass_db":0,"vocals_db":0,"other_db":0}
- player/status    player -> all: {"song":"","playing":true,"position_s":0,"underruns":0}
- player/features  player -> website: level meters and spectrum bins, ~5 Hz
- `player/cmd` (website → player; QoS 1; JSON)
  - `{"cmd":"load","song":"song05"}`: load stems from stems/htdemucs/song05 and start playing
  - `{"cmd":"stop"}`: stop audio and unload the song (the radio eject)
  The player can start with no song (idle). `player/status` then reports
  `{"song":null,"playing":false,...}`. Song ids must match ^[A-Za-z0-9_-]+$.
- library/list     bridge -> website (retained): [{"id":"song01","title":"","state":
                   "not_prepared|preparing|ready"}]
- library/prepare  website -> bridge: {"song":"song01"} (runs Demucs in the background)
- feedback/gains   website -> bridge: slider gains, same JSON as mix/gains
- feedback/label   website -> bridge: save current context + features + gains as a training row
- model/retrain    website -> bridge; bridge replies on model/status
- device/cmd       bridge -> ESP32: plain text status
- device/status    ESP32 -> all: {"rssi":-55} every 5 s
- Python uses paho-mqtt 2.x (CallbackAPIVersion.VERSION2), subscribes in on_connect.
- Incoming messages are untrusted: validate, clamp gains to [-24, +12] dB, log and
  ignore anything malformed.
  - `player/cmd` also accepts `{"cmd":"label"}`: same as typing `label` in the player (publishes feedback/label with the current gains)
- `library/progress` (library service → website; JSON): {"id","stage":"uploading|separating|analyzing|ready|error|cancelled","percent":0-100,"error"}
- `library/list` (retained): [{"id":"song05","title":"My Song","ready":true}]
- `library/cancel` (website → library service): kills the running Demucs job
- HTTP on port 8000 (library service): serves web/, and POST /upload?name=<file>.mp3 takes the raw file body and replies 202 {"id"} immediately. Returns 409 if a song is playing or a job is running; 413 if over 100 MB; 400 if not .mp3.
- Website sliders publish mix/gains directly; "Save this mix" sends player/cmd label.

# Model
- Learned contexts: casual, workout, focus. Karaoke is a fixed rule: vocals -24 dB,
  drums/bass/other +3 dB. Never learned.
- Presets (dB, drums/bass/vocals/other): casual 0/0/0/0, workout +3/+6/0/-2,
  focus -2/-2/-6/0.
- Prediction = preset + learned adjustment (ridge regression on the residual).
  Inputs: 3 context one-hot columns + the 6 song features (standardized).
  Outputs: 4 dB adjustments.
- Training rows come only from "This mix is right": data/mixes.csv, numbers only.
  Synthetic data must be labeled and never used for reported results.
- Evaluate with leave-one-song-out cross-validation vs presets and a per-context average.

# Hardware stages (firmware must support both)
- Stage 1 (now): one button, the board's BOOT button on GPIO0 (active low, the board
  already has a pull-up). Each press cycles casual -> workout -> focus -> karaoke ->
  casual and publishes the new mode.
- Stage 2 (DIRECT): four external buttons wired between GPIO4/16/46/13 and GND
  (internal pull-ups): GPIO4 casual, GPIO16 workout, GPIO46 focus, GPIO13 karaoke.
  Each GPIO is a Kconfig option. Each press selects its mode directly. GPIO46 is a
  strapping pin; log every active button level after input setup and warn on LOW
  (check wiring if no button is pressed).
- Firmware must be table-driven: one array of {gpio, mode}, plus a Kconfig choice
  "Button layout" with CYCLE (one button, default) and DIRECT (four buttons). Moving
  from stage 1 to stage 2 must be a menuconfig change plus wiring, never a rewrite.

  # Feature definitions (compu`ted from the four stem WAVs; mono = mean of left and right)
- drums_share, bass_share, vocal_share: each stem's mean-square energy divided by the
  sum of the four stems' mean-square energies (0 to 1).
- bass_low_share: fraction of the bass stem's power spectrum (scipy.signal.welch,
  nperseg=4096) below 100 Hz.
- brightness: fraction of the summed mix's power spectrum above 4 kHz.
- tempo_bpm: from the drums stem. Onset envelope = positive spectral flux (STFT
  n_fft=1024, hop=512). Autocorrelation of the mean-removed envelope. Strongest peak
  with period between 60/180 s and 60/70 s (70 to 180 BPM); when peaks are close in
  strength prefer the shortest period. Silent or too-short audio returns 0.
- Features are saved in data/song_features.json as {"song01": {"tempo_bpm": ...}}.
- Silence must never crash: return 0.0 for every feature. All values finite floats.

# Training data (data/mixes.csv)
columns: timestamp, song_id, context, tempo_bpm, bass_low_share, drums_share, bass_share,
vocal_share, brightness, drums_db, bass_db, vocals_db, other_db, source
source is "real" (from the label command or website) or "synthetic" (test data only).
Reported results use source == real only. The file holds numbers only, no audio.

# Label flow
- The player command "label" publishes feedback/label: {"song":"song01","gains":
  {"drums_db":..,"bass_db":..,"vocals_db":..,"other_db":..}}. The bridge appends one row
  using its last known context and the song's saved features. The website will send the
  same message later. Karaoke is never labeled or learned.

# Rules
- Native Windows 11, PowerShell, VS Code. No WSL. Use pathlib. Python 3.11+.
- Beginner-readable code with comments. Propose a short plan before writing code.
- Every pure function gets a pytest test. The audio callback never prints or blocks.
- Never commit stems, audio, models, build output, sdkconfig, or credentials.
- Log every AI-assisted file in AI_USAGE.md.