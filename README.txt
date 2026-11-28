Context-Adaptive Music Mixer
EE 250 Final Project

Team members
- [Team member name]
- [Team member name]
- [Add more names as needed]

Overview
Songs are split offline into drums, bass, vocals, and other stems.
An ESP32-S3 sends context over MQTT, and a Python player applies four gains.
A server predicts gains and a Flask UI collects slider feedback.

Project folders
stems/   - Local audio stems (ignored by Git)
data/    - Song features and feedback data
esp32/   - ESP32-S3 firmware
player/  - Python playback code
server/  - Model, MQTT, and Flask code
scripts/ - Utility scripts
tests/  - Tests

Setup (Python 3.11+; PowerShell)
1. python -m venv .venv
2. .\.venv\Scripts\python.exe -m pip install -r requirements.txt

Run instructions (to be completed when features are implemented)
- MQTT broker setup: [TODO]
- ESP32 setup and upload: [TODO]
- Offline stem preparation: [TODO]
- Start server: [TODO]
- Start player: [TODO]
- Open feedback UI: [TODO]
- Run tests: [TODO]

Scaffold check (run from the project root; no dependencies needed)
python -c "from pathlib import Path; files = ['.gitignore', 'requirements.txt', 'README.txt', 'AI_USAGE.md'] + [name + '/.gitkeep' for name in ['stems', 'data', 'esp32', 'player', 'server', 'scripts', 'tests']]; assert all(Path(name).is_file() for name in files), 'Missing scaffold file'; print('Scaffold check passed')"

Repository notes
Do not commit stems, audio, or credentials.
Record AI-assisted changes in AI_USAGE.md.
