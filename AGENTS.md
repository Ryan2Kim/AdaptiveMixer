# Project context
EE 250 final project: a context-adaptive music mixer. Songs are split offline
into 4 stems (drums, bass, vocals, other) with Demucs. At playback, a Python
player applies 4 gains. An ESP32-S3 button sets context (workout/focus/casual),
published over MQTT. A server turns context + song features into gains using a
small scikit-learn model, and a Flask UI collects slider feedback.

# Architecture (do not change without asking)
- MQTT topics: context/mode, mix/gains, player/status, feedback/adjust, device/cmd
- Only gain numbers travel over MQTT, never audio.
- Model inputs: 3 one-hot context columns + 4 song features. Outputs: 4 dB gains.

# Rules
- Python 3.11+, keep code simple and commented; I am a beginner and must be
  able to explain every line.
- Propose a short plan before writing code. Make small, reviewable changes.
- Add or update a test or a runnable demo for what you build.
- Never commit stems, audio, or credentials.
- Note every AI-assisted file in AI_USAGE.md.
- Platform: native Windows 11 with PowerShell and VS Code. No WSL. Use pathlib
  for paths and avoid Linux-only commands.
- Audio: sounddevice + soundfile + numpy. Stems are float32, shape (frames, 2),
  44.1 kHz. The audio callback must be fast: no printing, no file I/O.
- Gains are in dB at the API boundary; convert with 10 ** (dB / 20).