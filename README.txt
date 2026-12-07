Context-Adaptive Music Mixer
EE 250 Final Project

Team members
- Ryan Kim
- Yu Dong

Overview
Songs are split offline into drums, bass, vocals, and other stems.
An ESP32-S3 sends context over MQTT, and a Python player applies four gains.
A server predicts gains and a Flask UI collects slider feedback.

EXTERNAL LIBRARIES:
paho-mqtt
numpy
scipy
soundfile
sounddevice
scikit-learn
pandas
flask
joblib
Demucs(not a library, it is a subprocess called in the library service for the separation)

INSTRUCTIONS ON HOW TO RUN:

LOCAL VERSION

1. Install Mosquitto (MQTT Broker) then add this to mosquitto.conf: 
listener 1883
listener 9001
protocol websockets
allow_anonymous true

2. Restart the Mosquitto service from an Administrator PowerShell: Restart-Service mosquitto
Allow it through the firewall. Set the Wi-Fi network profile to Private, then allow inbound TCP ports 1883, 9001 and 8000.

3. Install Python packages from project folder:
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

4. Install Demucs in a separate environment
python -m venv $HOME\demucs-env
$HOME\demucs-env\Scripts\pip install demucs

5. Flash the ESP (ESP-IDF terminal, main is in esp32\mixer_node)
idf.py set-target esp32s3
idf.py menuconfig

Set: Wi-Fi SSID and password, MQTT broker URI mqtt://<laptop IPv4>:1883 (find it with ipconfig; localhost won't work, 
it would mean the ESP32 itself), and Button layout: DIRECT. Then run idf.py -p COMx flash monitor.

6. Run these three commans in three separate terminals with venv activated for all
python server\bridge.py
python player\stem_player.py --broker localhost
python server\library_service.py --broker localhost

Open http://locatlhost:8000 in your browser. Upload new songs(take a couple minutes to upload if new). Your library is found 
to the right. You can use sliders to save a custom setting and press Save this mix to record it, then press Retrain to update the model.


VERSION 2 (Cloud Version)

1. Unzip Adaptive_mixer_Windows.zip in a new folder
2. Press Install.bat, the Launch.bat. This starts a local server on a random port, and opens in the browser.
3. In the app's Settings page, the defaults are broker localhost, port 1883, no TLS, and an empty topic prefix. Leave them for a local broker. In this setup you still need 
Mosquitto running on 1883, so you can skip the Mosquitto WebSocket listener on 9001 and the three Python terminals. The app replaces them.
4. Flash ESP32s3 same as Version 1. The broker address and prefix on the ESP32 must match the app's Settings. Empty username, password and prefix reproduce the old behavior.
5. Upload a song in page and play!



