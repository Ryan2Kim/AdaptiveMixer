# AI Usage

| date | file | what AI did | 
| --- | --- | --- | --- |
| 2026-11-27 | .gitignore | Added ignore rules for stems, Python caches, the virtual environment, and audio files. 
| 2026-11-27 | requirements.txt | Listed the eight requested Python dependencies.
| 2026-11-27 | README.txt | Added team placeholders, folder descriptions, setup commands, run placeholders, and a runnable scaffold check. 
| 2026-11-27 | AI_USAGE.md | Created this table and recorded all files created during scaffolding. 
| 2026-11-27 | stems/.gitkeep | Added an empty placeholder; the stems folder remains ignored by Git. t
| 2026-11-27 | data/.gitkeep | Added an empty folder placeholder. t
| 2026-11-27 | esp32/.gitkeep | Added an empty folder placeholder.  
| 2026-11-27 | player/.gitkeep | Added an empty folder placeholder.  
| 2026-11-27 | server/.gitkeep | Added an empty folder placeholder.  
| 2026-11-27 | scripts/.gitkeep | Added an empty folder placeholder.  
| 2026-11-27 | tests/.gitkeep | Added an empty folder placeholder.  
| 2026-11-27 | scripts/check_stems.py | Added a commented metadata-only stem checker with per-song results and failure exit codes.  
| 2026-11-27 | tests/test_check_stems.py | Added unittest coverage using temporary WAV files for matching stems, missing or unreadable files, mismatched metadata, and collection errors.  
| 2026-11-27 | AI_USAGE.md | Recorded the stem checker and test additions.  
| 2026-11-28 | player/mixer.py | Added commented NumPy helpers for clamped dB conversion, soft limiting, exponential dB smoothing with linear ramps, and stereo stem mixing.  
| 2026-11-28 | tests/test_mixer.py | Added pytest checks for gain levels, limiter bounds, monotonic ramps, timing, block continuity, and invalid inputs.  
| 2026-11-28 | AI_USAGE.md | Recorded the mixer and pytest test additions.  
| 2026-11-28 | player/stem_player.py | Added a commented stereo stem loader and sounddevice callback player with locked gain targets, main-thread console commands, underrun counts, and clean completion.  
| 2026-11-28 | tests/test_stem_player.py | Added temporary WAV and simulated stream tests for validation, commands, gain updates, callback mixing, underruns, final padding, and stream cleanup.  
| 2026-11-28 | AI_USAGE.md | Recorded the stem player and playback test additions.  
| 2026-11-29 | PROJECT_DOCUMENTATION.md | Wrote a beginner-friendly guide covering the current files, development stages, audio math, playback threads, connections, tests, run commands, and planned adaptive components.  
| 2026-11-29 | AI_USAGE.md | Recorded the project documentation addition and this usage-log update.  
| 2026-11-29 | server/presets.py | Added the confirmed context presets and pure-Python gain validation with clamping and rejection of malformed values.  
| 2026-11-29 | server/bridge.py | Added Paho callback API v2 context-to-gain publishing, device commands, input rejection, logging, and automatic reconnect.  
| 2026-11-29 | tests/test_presets.py | Added 29 pytest cases for preset values, unknown modes, clamping, copies, required fields, and invalid input.  
| 2026-11-29 | tests/test_bridge.py | Added 22 tests using fake MQTT clients for payload handling, callbacks, reconnect configuration, logging, and shutdown.  
| 2026-11-29 | requirements.txt | Restricted paho-mqtt to versions >=2,<3 to match the requested callback API.  
| 2026-11-29 | AGENTS.md | Added the user-confirmed starting preset table and the ongoing documentation-update rule while preserving the pre-existing MQTT contract.  
| 2026-11-29 | PROJECT_DOCUMENTATION.md | Updated existing status sections and added preset validation, MQTT function explanations, reconnect behavior, contract details, tests, and broker demo instructions.  
| 2026-11-29 | AI_USAGE.md | Recorded all files assisted during the preset and bridge work.  
| 2026-11-29 | player/stem_player.py | Added the broker option, shared gain validation, whole-array target replacement, nonblocking snapshots, MQTT lifecycle, and main-thread status polling; preserved the audio callback source.  
| 2026-11-29 | player/mqtt_control.py | Added the Paho API v2 background gain subscriber, reconnect logging, periodic status output, and stopped-status cleanup.  
| 2026-11-29 | tests/test_stem_player.py | Isolated playback tests from MQTT and added three cases for broker forwarding, console status polling, and startup-error cleanup.  
| 2026-11-29 | tests/test_player_mqtt.py | Added 23 cases for MQTT parsing, clamping, whole-array concurrency, nonblocking snapshots, in-memory bridge routing, status timing, and cleanup.  
| 2026-11-29 | PROJECT_DOCUMENTATION.md | Updated file roles, three-thread playback flow, gain sharing, MQTT functions, telemetry, test results, connected demo steps, and remaining work.  
| 2026-11-29 | AI_USAGE.md | Recorded all files assisted during player MQTT integration.  
| 2026-12-03 | esp32/mixer_node/main/station_example_main.c | Preserved Kconfig Wi-Fi setup, removed credential logs, added beginner comments, and started mixer services only after an IP is acquired.  
| 2026-12-03 | esp32/mixer_node/main/mixer_node.c | Added table-driven CYCLE/DIRECT buttons, a queue-only ISR, per-button 50 ms debounce, managed MQTT events/publishing, command logs, and five-second RSSI status.  
| 2026-12-03 | esp32/mixer_node/main/mixer_node.h | Declared the mixer startup function connecting station initialization to the new module.  
| 2026-12-03 | esp32/mixer_node/main/Kconfig.projbuild | Added broker URI, the default CYCLE/DIRECT layout choice, fixed BOOT GPIO0, and configurable DIRECT pins.  
| 2026-12-03 | esp32/mixer_node/main/CMakeLists.txt | Registered the new source and explicit GPIO, timer, network, FreeRTOS, and managed-MQTT dependencies.  
| 2026-12-03 | esp32/mixer_node/README.md | Replaced upstream example instructions with configuration, build/flash commands for the user, wiring, layout switching, local API verification, and a hardware acceptance demo.  
| 2026-12-03 | tests/test_esp32_config.py | Added 14 static source/config checks that do not compile or flash the firmware.  
| 2026-12-03 | PROJECT_DOCUMENTATION.md | Added the hardware-stage walkthrough and updated current/planned architecture, file roles, MQTT contract status, and the pending Python karaoke integration.  
| 2026-12-03 | AI_USAGE.md | Recorded all nine files assisted during the firmware implementation; no build or flash was performed.  
| 2026-12-03 | server/features.py | Added pure NumPy/SciPy feature calculations, one helper per feature, input validation, silence handling, and numerically safe energy/spectral ratios.  
| 2026-12-03 | scripts/compute_features.py | Added float32 WAV loading and mono conversion, matching-stem checks, cached/forced extraction, table output, and atomic JSON merging.  
| 2026-12-03 | tests/test_features.py | Added 34 synthetic cases covering each helper, tempo, spectral/energy fractions, silence, validation, and numerical limits.  
| 2026-12-03 | tests/test_compute_features.py | Added 19 temporary-file cases covering WAV validation, mono conversion, cache reuse/force, merges, failures, and atomic replacement.  
| 2026-12-03 | data/song_features.json | Generated six finite numeric features for each of five local real-song stem folders; saved no audio or training labels.  
| 2026-12-03 | PROJECT_DOCUMENTATION.md | Updated file roles, SciPy use, run commands, cache/model integration status, 191-test results, and a full feature-formula/helper walkthrough.  
| 2026-12-03 | AI_USAGE.md | Recorded all seven files assisted during offline feature extraction.  
| 2026-12-03 | server/model.py | Added nine-value vectors, residual StandardScaler/Ridge prediction, fixed karaoke, row-count fallback, baseline helpers, and joblib persistence.  
| 2026-12-03 | server/training.py | Added the shared CSV schema, real-only default filtering, explicit synthetic inclusion, karaoke exclusion, numeric validation, warnings, and context/song counts.  
| 2026-12-03 | scripts/train_model.py | Added alpha=10 offline training, eligible-row summaries, and separate default paths for real and synthetic model artifacts.  
| 2026-12-03 | scripts/evaluate_model.py | Added LeaveOneGroupOut comparison of presets, context means, and ridge, fold-local scaling, MAE breakdowns, fold audits, and a sensitivity-only alpha sweep.  
| 2026-12-03 | scripts/make_synthetic_mixes.py | Added a disclosed linear-rule-plus-noise generator that labels all rows synthetic and protects the real feedback CSV.  
| 2026-12-03 | tests/test_model.py | Added 19 cases covering fallbacks, fixed karaoke, clamping, vector order, baselines, persistence, synthetic learning, and actual training/scaler isolation.  
| 2026-12-03 | tests/test_model_scripts.py | Added 18 temporary-data cases for provenance, CSV validation, CLI outputs, safe destinations, generator behavior, and non-tuning sweep labels.  
| 2026-12-03 | data/mixes_synthetic.csv | Generated 75 explicitly synthetic demo labels for five cached songs; not real feedback and not reported project results.  
| 2026-12-03 | data/model_synthetic.joblib | Generated a local synthetic-only demo model with n_rows=75; ignored by Git and not a real-feedback model.  
| 2026-12-03 | requirements.txt | Declared joblib as a direct dependency used by model persistence.  
| 2026-12-03 | .gitignore | Added *.joblib so generated model artifacts are excluded from normal Git additions.  
| 2026-12-03 | PROJECT_DOCUMENTATION.md | Updated the implementation status and added the complete residual-model, provenance, baseline, validation, CLI, and synthetic-demo walkthrough.  
| 2026-12-03 | AI_USAGE.md | Recorded all thirteen files assisted during the offline model work.  
| 2026-12-03 | server/feedback.py | Added pure folder/status/feature validation, context-and-song gain selection, and strict source=real label-row building without clamping invalid labels.  
| 2026-12-03 | server/bridge.py | Added saved-file loading/reloading, persistent context/song state, model/karaoke/preset selection, feedback CSV appends, model/status replies, heartbeat deduplication, and normal restart resynchronization.  
| 2026-12-03 | player/stem_player.py | Added the typed label command and MQTT publisher wiring while preserving the audio callback source.  
| 2026-12-03 | player/mqtt_control.py | Added non-retained QoS 1 approval publishing with the folder name and one complete target-dB snapshot, plus offline/error reporting.  
| 2026-12-03 | tests/test_feedback.py | Added 33 pure cases for gain selection, exact row schema, missing features, context rules, invalid gains, and nonmutation.  
| 2026-12-03 | tests/test_bridge.py | Updated and expanded to 43 cases for stateful callbacks, subscriptions, reload-only behavior, model status, heartbeats, restarts, and temporary CSV handling.  
| 2026-12-03 | tests/test_player_mqtt.py | Adapted the bridge route to persistent state and added target-label payload/offline/error cases; 26 cases total.  
| 2026-12-03 | tests/test_stem_player.py | Added command feedback and main-loop label wiring tests; 27 cases total.  
| 2026-12-03 | PROJECT_DOCUMENTATION.md | Updated the current behavior and added the full live model/approval/CSV/reload walkthrough, protocol semantics, and 288-test results.  
| 2026-12-03 | esp32/mixer_node/README.md | Replaced the stale karaoke-bridge limitation with the now-implemented fixed-rule selection and label exclusion status.  
| 2026-12-03 | AI_USAGE.md | Recorded all eleven files assisted during live model and label integration.  
| 2026-12-04 | player/commands.py | Added standard-library-only ID checks and clear ValueError parsing for load/stop JSON.  
| 2026-12-04 | player/playback.py | Added worker loading, generation-based cancellation, complete-session swaps, stream lifecycle, stop/unload, and progress/error snapshots.  
| 2026-12-04 | player/stem_player.py | Added optional idle startup, shared metadata validation, worker renderer construction, controller polling, and cleanup while preserving typed/label commands and mixing math.  
| 2026-12-04 | player/mqtt_control.py | Added player/cmd subscriptions and queued control/errors, dynamic-song labels, nullable song/position/error status, and prompt state updates.  
| 2026-12-04 | scripts/check_stems.py | Extracted inspect_song for shared metadata checks while retaining standalone checker output.  
| 2026-12-04 | server/feedback.py | Added only null-song status compatibility so bridge state clears when the player stops; model and label-selection logic unchanged.  
| 2026-12-04 | tests/test_commands.py | Added 28 cases for exact song-ID characters, valid load/stop, malformed JSON, and useful validation errors.  
| 2026-12-04 | tests/test_playback.py | Added 16 fake-device/temporary-WAV cases for worker IO, atomic replacement, cancellation, failed loads, stream rates, unloading, EOF, and callback restrictions.  
| 2026-12-04 | tests/test_player_mqtt.py | Adapted live snapshots/subscriptions and added queued load/stop, bad-command errors, dynamic labels, and prompt idle/error status; 31 cases total.  
| 2026-12-04 | tests/test_stem_player.py | Adapted main lifecycle tests for worker loading and added idle/headless polling coverage; retained renderer/typed-label coverage; 29 cases total.  
| 2026-12-04 | tests/test_feedback.py | Verified idle JSON null clears the current song without changing model tests or data.  
| 2026-12-04 | PROJECT_DOCUMENTATION.md | Updated current file roles, thread/EOF behavior, MQTT topics, examples, troubleshooting, and complete remote-loading walkthrough; recorded 339 passing tests.  
| 2026-12-04 | AI_USAGE.md | Recorded all thirteen files assisted during remote song command work.  
| 2026-12-04 | server/library_service.py | Added standard-library/Paho static HTTP and raw uploads, pure validation/IDs, title metadata, one-job/player gating, Demucs/feature subprocesses, progress, cancellation, retained ready lists, and graceful HTTP rejection cleanup.  
| 2026-12-04 | player/commands.py | Added pure validation for player/cmd label while retaining load/stop behavior.  
| 2026-12-04 | player/playback.py | Added a main-loop on_label hook for queued label commands without changing audio rendering.  
| 2026-12-04 | player/stem_player.py | Wired remote labels to the existing typed label handler from normal-loop polling.  
| 2026-12-04 | tests/test_library.py | Added 71 pure, temporary-file, loopback HTTP, fake-process, cancellation/concurrency, framing, retained-list, MQTT, and CLI cases.  
| 2026-12-04 | tests/test_commands.py | Added parsing coverage for label without a song argument; 29 cases total.  
| 2026-12-04 | tests/test_playback.py | Verified remote labels wait for main-loop polling and preserve song position/target gains; 17 cases total.  
| 2026-12-04 | tests/test_player_mqtt.py | Verified remote label is enqueued without publishing from the MQTT callback; 32 cases total.  
| 2026-12-04 | tests/test_stem_player.py | Verified actual main-loop remote-label wiring reaches the typed command handler; 30 cases total.  
| 2026-12-04 | PROJECT_DOCUMENTATION.md | Documented service setup, raw upload contract, ID/title files, process/thread roles, ready lists, cancellation, bridge cache reload, remote labels, and 419 passing tests.  
| 2026-12-04 | AI_USAGE.md | Recorded all eleven files assisted during library-service and remote-label implementation.  
| 2026-12-04 | web/README.md | Documented the required separately running idle player, explained broker connection versus player availability, and recorded actual local MQTT stop confirmations after starting the missing process.  
| 2026-12-04 | PROJECT_DOCUMENTATION.md | Recorded the runtime eject diagnosis, player startup/lifecycle, and two fresh live idle-stop status messages (27.2 ms and 24.6 ms), without changing source, firmware, models, or project data.  
| 2026-12-04 | AI_USAGE.md | Recorded the three documentation files assisted during live eject diagnosis and recovery.  
| 2026-12-04 | AGENTS.md | Aligned the DIRECT hardware definition with the requested configurable GPIO4/16/46/13 pin map and startup diagnostics.  
| 2026-12-04 | esp32/mixer_node/main/Kconfig.projbuild | Updated DIRECT GPIO defaults and beginner wiring/help text, including the GPIO46 strapping note; retained CYCLE as default.  
| 2026-12-04 | esp32/mixer_node/main/mixer_node.c | Added per-button startup input-level logs, conditional LOW warnings, and a GPIO46 strapping notice after pull-up setup; preserved ISR, debounce, and MQTT behavior.  
| 2026-12-04 | tests/test_esp32_config.py | Updated expected DIRECT pins and added menu placement/startup diagnostic regression checks; all 17 static tests passed, no build or flash.  
| 2026-12-04 | esp32/mixer_node/README.md | Updated wiring/menu instructions, saved-config guidance, rebuild commands, startup log examples, and GPIO46 reset-time limitations.  
| 2026-12-04 | PROJECT_DOCUMENTATION.md | Updated the firmware walkthrough, pin map, input diagnostics, file roles, and static-check coverage.  
| 2026-12-04 | AI_USAGE.md | Recorded the seven AI-assisted files in this firmware pin and startup-log update.

AI is also used including when making the app, while there may be some additional uses such as providing ideas
