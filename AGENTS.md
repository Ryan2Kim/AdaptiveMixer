# Project: Adaptive Mixer (EE 250 final project, due Dec 7, 2026)
A live music mixer. Audio from a local player is routed through a virtual cable
(VB-Cable) into Python, split into 4 stems in real time by a pretrained HS-TasNet
ONNX model (44.1 kHz stereo), re-mixed with per-stem gains, and played to the
speakers. Gains depend on a context chosen with 4 buttons on an ESP32-S3 (casual,
workout, focus, karaoke) and on live features of the music. A website (plain
HTML/CSS/JS, MQTT over WebSockets, no Flask) shows and controls everything.

# Architecture (do not change without asking)
- Nodes: ESP32-S3 (ESP-IDF v6.1-beta1, C), laptop (Mosquitto broker, bridge.py,
  live_player.py), and the browser website.
- Only small JSON/text messages travel over MQTT, never audio. Never save audio.
- Stem order everywhere: drums, bass, vocals, other.
- The old file-based player (player/stem_player.py) stays as an offline fallback.

# MQTT contract (single source of truth)
- context/mode      ESP32 or website -> bridge: casual|workout|focus|karaoke (QoS 1, retained)
- mix/gains         bridge -> player: {"drums_db":0,"bass_db":0,"vocals_db":0,"other_db":0}
- player/status     player -> all: {"song":"","playing":true,"underruns":0,"rtf":0.0}
- player/features   player -> bridge, website: tempo_bpm, bass_low_share, drums_share,
                    bass_share, vocal_share, brightness, spectrum bins, stem levels (~5 Hz)
- feedback/gains    website -> bridge: manual slider gains, same JSON as mix/gains
- feedback/label    website -> bridge: save current context + features + gains as a training row
- model/retrain     website -> bridge: refit the model; bridge replies on model/status
- device/cmd        bridge -> ESP32: plain text status
- device/status     ESP32 -> all: {"rssi":-55} every 5 s
- Python uses paho-mqtt 2.x (CallbackAPIVersion.VERSION2), subscribes in on_connect.
- Incoming messages are untrusted: validate, clamp gains to [-24, +12] dB, log and
  ignore anything malformed.

# Model
- Learned contexts: casual, workout, focus. Karaoke is a fixed rule: vocals -24 dB,
  drums/bass/other +3 dB. Never learned.
- Presets (dB, drums/bass/vocals/other): casual 0/0/0/0, workout +3/+6/0/-2,
  focus -2/-2/-6/0.
- Prediction = preset + learned adjustment (ridge regression on the residual).
  Inputs: 3 context one-hot columns + features tempo_bpm, bass_low_share, drums_share,
  bass_share, vocal_share, brightness (standardized). Outputs: 4 dB adjustments.
- Training rows come only from "This mix is right": data/mixes.csv, numbers only.
  Synthetic test data must be labeled as such and never used for reported results.
- Evaluate with leave-one-song-out cross-validation vs presets and a per-context average.

# Rules
- Native Windows 11, PowerShell, VS Code. No WSL. Use pathlib. Python 3.11+.
- Beginner-readable code with comments. Propose a short plan before writing code.
- Every pure function gets a pytest test. The audio callback never prints or blocks.
- Never commit stems, audio, models, build output, sdkconfig, or credentials.
- Log every AI-assisted file in AI_USAGE.md.