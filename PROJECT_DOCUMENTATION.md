# Adaptive Mixer: Project Walkthrough

Updated: December 4, 2026. This guide describes the files currently in the repository and the work completed so far. Read it alongside the source code when preparing to explain the project.

## Contents

1. [What the project does](#1-what-the-project-does)
2. [Work completed so far](#2-work-completed-so-far)
3. [Every file and folder](#3-every-file-and-folder)
4. [Audio concepts used in the code](#4-audio-concepts-used-in-the-code)
5. [How the stem checker works](#5-how-the-stem-checker-works)
6. [How the mixer math works](#6-how-the-mixer-math-works)
7. [How playback and commands work](#7-how-playback-and-commands-work)
8. [Why the files connect](#8-why-the-files-connect)
9. [Libraries and their roles](#9-libraries-and-their-roles)
10. [MQTT bridge and the planned adaptive system](#10-mqtt-bridge-and-the-planned-adaptive-system)
11. [How to run the current project](#11-how-to-run-the-current-project)
12. [What the tests prove](#12-what-the-tests-prove)
13. [Current limits and troubleshooting](#13-current-limits-and-troubleshooting)
14. [An explanation you can give aloud](#14-an-explanation-you-can-give-aloud)
15. [ESP32 firmware and hardware stages](#15-esp32-firmware-and-hardware-stages)
16. [Offline song features and cache](#16-offline-song-features-and-cache)
17. [Residual model, provenance, and evaluation](#17-residual-model-provenance-and-evaluation)
18. [Live model selection and label collection](#18-live-model-selection-and-label-collection)
19. [Remote song loading, stopping, and idle mode](#19-remote-song-loading-stopping-and-idle-mode)
20. [HTTP library service and preparation jobs](#20-http-library-service-and-preparation-jobs)

## 1. What the project does

The EE 250 final project is a context-adaptive music mixer. The intended system changes the balance of a song depending on whether someone is working out, focusing, listening casually, or choosing karaoke.

A song is prepared offline using Demucs, which separates it into four **stems**: drums, bass, vocals, and other instruments. During playback, we adjust the volume of each stem independently and add the stems together.

The code currently implements the local playback foundation:

- Check whether separated files exist and have matching timing metadata.
- Convert volume settings from decibels into multipliers.
- Smooth changes so the volume does not jump abruptly.
- Combine the four stereo stems and limit the output amplitude.
- Play a song and accept volume commands in a Windows terminal.
- Translate MQTT context messages into validated starting presets and device commands.
- Compute six offline features from prepared stems and cache numeric results per song.
- Test these behaviors using small generated arrays, temporary WAV files, simulated audio streams, and fake MQTT clients.

The server now includes a model-aware MQTT bridge: it remembers context and song, selects fixed/preset/learned gains, publishes four dB gains and a device command, and saves explicitly approved label rows. The player now subscribes to those gains in a Paho background thread while keeping terminal commands available. It also accepts remote load/stop commands, can start idle, and publishes song, playing, position, underruns, and optional error status about once per second. ESP32 firmware source now supports both hardware stages and RSSI telemetry, but has not been built or flashed during this work. The offline residual-model API, baselines, and song-held-out evaluation now exist. The bridge loads the saved feature/model files and collects label approvals. The HTTP library service now accepts raw MP3 uploads and runs Demucs plus feature extraction in background jobs. Real feedback collection, training/evaluation on those rows, and the browser website remain user/future work.

## 2. Work completed so far

The dates below follow the development records in `AI_USAGE.md`.

| Stage | Work completed | Why it matters |
| --- | --- | --- |
| Initial setup, November 27 | Added ignore rules, dependencies, README placeholders, AI usage records, and empty-folder placeholders. | Established the project structure before implementing features. |
| Stem checker, November 27 | Added `scripts/check_stems.py` and its tests. | Finds missing files or timing mismatches before attempting playback. |
| Mixer math, November 28 | Added `player/mixer.py` and pytest tests. | Keeps audio calculations separate from files, terminal input, and hardware. |
| Stem playback, November 28 | Added `player/stem_player.py` and simulated-playback tests. | Connects the mixer math to local WAV files and an output device. |
| MQTT presets and bridge, November 29 | Added server/presets.py, server/bridge.py, and their tests. Recorded the confirmed preset table in AGENTS.md and required Paho 2.x. | Adds the first context-to-gains network component while keeping playback integration explicit as future work. |
| MQTT player, November 29 | Added player/mqtt_control.py and connected it to stem_player.py. Added whole-array gain replacement, nonblocking snapshots, periodic status, and tests. | Completes the context-to-local-playback software path without adding network work to the audio callback. |
| ESP32 firmware, December 3 | Extended the user's ESP-IDF station copy with table-driven CYCLE/DIRECT buttons, retained mode publishing, command logs, RSSI telemetry, Kconfig, and wiring instructions. | Adds the hardware-side source; 14 source/config checks passed without compiling or flashing. |
| Offline features, December 3 | Added pure numerical helpers, a cached batch extractor, synthetic-signal tests, and data/song_features.json for five local songs. | Gives future model/feedback code reusable song descriptors without processing audio in the playback callback. |
| Residual model and evaluation, December 3 | Added GainModel, CSV source guards, training/evaluation scripts, baselines, and a separately labeled synthetic generator/demo. | Tests the offline learning path without claiming real-feedback performance or changing the live bridge. |
| Live model and label flow, December 3 | Connected saved features/models to bridge state, added strict feedback row logging and the typed label command, and made model/retrain reload saved files with a status reply. | Completes the software approval-to-CSV path while keeping fitting separate from reload and all I/O outside the audio callback. |
| Remote song commands, December 4 | Added JSON validation, worker loading, atomic replacement, idle startup, stop/unload, position/error status, and tests. | Lets future website controls select prepared songs without blocking audio or MQTT. |
| Library service, December 4 | Added HTTP raw uploads/static serving, safe IDs/titles, one-job/player gating, subprocess preparation, cancellation, retained ready lists, and remote labels. | Connects a future website upload button to the existing offline preparation pipeline. |
| Current supporting files | The repository also contains `pytest.ini` and an empty `data/LICENSES.md`. | Test discovery is configured; the license-notes file still needs content. |
| This guide, November 29 | Documents the current implementation, its connections, and planned extensions. | Provides a study and presentation reference. |

Five local song folders, `song01` through `song05`, currently exist under `stems/htdemucs/`. The checker/player use those stems. The new library service runs Demucs for future uploaded MP3s; it was not used to generate or modify these existing local songs during implementation.

## 3. Every file and folder

### Root files

| File | What it does | Connection to the project |
| --- | --- | --- |
| [AGENTS.md](AGENTS.md) | Records the architecture, beginner-friendly coding rules, Windows platform, audio conventions, and AI usage requirements. | Guides changes throughout the repository. It does not run during playback. |
| [.gitignore](.gitignore) | Ignores `stems/`, `__pycache__/`, `.venv/`, `*.wav`, and `*.mp3`. | Keeps local audio, the Python environment, and compiled Python caches out of normal Git additions. |
| [requirements.txt](requirements.txt) | Lists nine Python packages, including the explicitly used joblib dependency. | Installs both libraries used now and libraries reserved for future features. |
| [README.txt](README.txt) | Contains the project overview, team-name placeholders, setup commands, and an initial scaffold check. | Serves as the original introduction. Several run instructions still say TODO; use this guide for current commands. |
| [pytest.ini](pytest.ini) | Sets `pythonpath = .` and `testpaths = tests`. | Lets tests import project modules and tells pytest where to discover tests. |
| [AI_USAGE.md](AI_USAGE.md) | Records the date, affected file, AI contribution, and a space for your own changes. | Tracks assistance with the project. Entries saying "Pending your review" should be updated when you make your own changes. |
| [PROJECT_DOCUMENTATION.md](PROJECT_DOCUMENTATION.md) | This walkthrough. | Explains the code and how its parts work together. |

Ignore rules do not remove files that Git already tracks. Also, ignoring `stems/` means the placeholder inside it is ignored too. The current ignore file has no general credential rule; credentials should never be placed in tracked files.

### Code, tests, and notes

| File | What it does |
| --- | --- |
| [scripts/check_stems.py](scripts/check_stems.py) | Reads metadata for the four required WAV files in every song folder and reports problems. |
| [player/mixer.py](player/mixer.py) | Implements dB conversion, a soft limiter, gain smoothing, and stereo mixing with NumPy. |
| [player/stem_player.py](player/stem_player.py) | Loads a song, runs the audio callback, handles terminal commands, and starts/stops MQTT control. GainState safely shares complete target arrays. |
| [player/mqtt_control.py](player/mqtt_control.py) | Owns PlayerMQTT: gain/command input, label output, reconnect subscriptions, main-thread status timing, and cleanup. |
| [player/commands.py](player/commands.py) | Standard-library-only song-ID and load/stop/label JSON validation; no audio or MQTT imports. |
| [player/playback.py](player/playback.py) | Loader worker, queues, current session, stream lifecycle, progress/status snapshots, and stop/unload. |
| [tests/test_commands.py](tests/test_commands.py) | Exact allowed ID alphabet, load/stop parsing, and malformed-message errors. |
| [tests/test_playback.py](tests/test_playback.py) | Temporary WAV/fake-device tests for worker loading, replacement, cancellation, errors, EOF, and releasing arrays. |
| [tests/test_check_stems.py](tests/test_check_stems.py) | Uses standard-library unittest, temporary WAV files, and captured output to check metadata validation and return codes. |
| [tests/test_mixer.py](tests/test_mixer.py) | Uses pytest and generated arrays to check the mixer math without audio hardware. |
| [tests/test_stem_player.py](tests/test_stem_player.py) | Uses pytest, temporary WAV files, simulated streams, and fake MQTT control to check loading, commands, callback output, polling, broker options, and cleanup. |
| [tests/test_player_mqtt.py](tests/test_player_mqtt.py) | Checks JSON gain input, concurrent complete-array updates, snapshots that do not wait on writer locks, status timing, reconnects, and network cleanup. |
| [server/presets.py](server/presets.py) | Stores the three starting context presets and validates four-field dB gain dictionaries using only Python's standard library. |
| [server/library_service.py](server/library_service.py) | Standard-library/Paho HTTP and MQTT service: raw upload saving, safe IDs, title metadata, subprocess preparation, progress/cancellation, and retained ready lists. |
| [tests/test_library.py](tests/test_library.py) | Pure helpers plus temporary-root HTTP, fake-subprocess, cancellation, concurrency, startup, and MQTT checks. |
| [server/bridge.py](server/bridge.py) | Loads features/model, remembers context/song/playback state, chooses gains, appends validated real labels, and handles reload/status messages over MQTT. |
| [server/feedback.py](server/feedback.py) | Pure folder/status/feature validation, context-and-song gain selection, and strict real-label row construction. |
| [tests/test_presets.py](tests/test_presets.py) | Checks known and unknown modes, independent copies, required gain fields, numeric validation, and clamping. |
| [tests/test_bridge.py](tests/test_bridge.py) | Uses fake MQTT and temporary files to check state changes, model reloads, fallback/status, validation, CSV appends, reconnects, and cleanup. |
| [tests/test_feedback.py](tests/test_feedback.py) | Pure checks for choosing gains and building complete, finite, in-range real-feedback rows without mutating inputs. |
| [esp32/mixer_node/README.md](esp32/mixer_node/README.md) | Firmware file map, verified local API sources, build/flash commands for the user, layout configuration, wiring, and acceptance demo. |
| [esp32/mixer_node/main/station_example_main.c](esp32/mixer_node/main/station_example_main.c) | Original Wi-Fi setup with private Kconfig credentials; starts mixer services only after an IP is acquired. |
| [esp32/mixer_node/main/mixer_node.c](esp32/mixer_node/main/mixer_node.c) | Shared button table, queue-only ISR, worker debounce, MQTT events, publish logs, and five-second RSSI task. |
| [esp32/mixer_node/main/mixer_node.h](esp32/mixer_node/main/mixer_node.h) | Declares the startup function used by station code. |
| [esp32/mixer_node/main/Kconfig.projbuild](esp32/mixer_node/main/Kconfig.projbuild) | Wi-Fi options plus broker URI, CYCLE/DIRECT choice, and GPIO options. |
| [esp32/mixer_node/main/CMakeLists.txt](esp32/mixer_node/main/CMakeLists.txt) | Registers both sources and their explicit ESP-IDF / managed-MQTT dependencies. |
| [tests/test_esp32_config.py](tests/test_esp32_config.py) | Seventeen source/configuration checks, including startup input diagnostics; never compiles or flashes firmware. |
| [server/features.py](server/features.py) | Pure NumPy/SciPy tempo, spectral fractions, and mean-square energy shares, with a standalone helper for each feature. |
| [scripts/compute_features.py](scripts/compute_features.py) | Reads matching WAV files, averages channels, extracts features, prints a table, and atomically merges the JSON cache. |
| [data/song_features.json](data/song_features.json) | Six numeric features per prepared song; generated from five local songs, with no audio samples or training labels. |
| [tests/test_features.py](tests/test_features.py) | Thirty-four synthetic numerical checks covering each helper, click tempo, frequency ratios, energy shares, silence, and validation. |
| [tests/test_compute_features.py](tests/test_compute_features.py) | Nineteen temporary-file checks for mono conversion, timing validation, cache behavior, selection/force, merges, failures, and table output. |
| [server/model.py](server/model.py) | Nine-value input vectors, fixed karaoke, residual ridge pipeline, baseline helpers, fallback behavior, and joblib persistence. |
| [server/training.py](server/training.py) | Shared CSV schema, real/synthetic filtering, karaoke exclusion, numeric validation, warnings, and row-count summaries. |
| [scripts/train_model.py](scripts/train_model.py) | Fits alpha=10 from eligible CSV rows and saves a model, defaulting to real feedback only. |
| [scripts/evaluate_model.py](scripts/evaluate_model.py) | Song-held-out comparison of presets, context means, and ridge, with MAE breakdowns and a diagnostic alpha sweep. |
| [scripts/make_synthetic_mixes.py](scripts/make_synthetic_mixes.py) | Creates a separate source=synthetic CSV from cached features using a disclosed linear rule plus noise. |
| [data/mixes_synthetic.csv](data/mixes_synthetic.csv) | Seventy-five explicitly synthetic demo rows for the five cached songs; not real feedback and not reported results. |
| [tests/test_model.py](tests/test_model.py) | Nineteen cases for vectors, fixed rules, fallbacks, baselines, clamping, persistence, learning, and fold/scaler isolation. |
| [tests/test_model_scripts.py](tests/test_model_scripts.py) | Eighteen temporary-data cases for source filtering, CSV validation, generator behavior, warnings, script reports, and safe model destinations. |
| [data/LICENSES.md](data/LICENSES.md) | Currently empty. It is a place to record audio sources and license notes; it does not currently document any permissions. |

### Folders and generated items

| Folder | Current role |
| --- | --- |
| `stems/htdemucs/<song>/` | Local separated audio. Each song needs drums.wav, bass.wav, vocals.wav, and other.wav. |
| `songs_raw/` | Local folder for source songs before separation. The current checker and player do not read it. |
| `player/` | Playback code and reusable mixer calculations. |
| `scripts/` | Standalone utilities, currently the stem checker. |
| `tests/` | Automated tests. They are development tools, not part of normal playback. |
| `data/` | Contains cached features and the separately labeled synthetic demo CSV. Real mixes.csv is created on the first accepted user label; no real labels were fabricated by this implementation. Generated .joblib models are ignored. |
| `server/` | Contains presets/features/model, shared CSV/feedback helpers, and the live model-aware bridge. |
| `esp32/` | Contains mixer_node, the ESP-IDF 6.1-beta1 / managed-MQTT firmware project. See section 15 and its README for both hardware stages. |
| `.venv/` | Local Python environment containing installed libraries. Generated locally and ignored by Git. |
| `.git/` | Git's version history and repository metadata. |
| `__pycache__/` | Python-generated bytecode caches that may appear when modules are imported. |
| `.pytest_cache/` | Pytest-generated development cache. It is not application code and is not explicitly ignored by the current .gitignore. |

The files `stems/.gitkeep`, `data/.gitkeep`, `esp32/.gitkeep`, `player/.gitkeep`, `server/.gitkeep`, `scripts/.gitkeep`, and `tests/.gitkeep` are empty placeholders created during setup. Git tracks files rather than empty folders, so placeholders let otherwise empty folders appear in the repository. They contain no Python code and have no playback effect.

## 4. Audio concepts used in the code

### Samples, channels, frames, and blocks

A **sample** is one numerical amplitude value for one channel at one moment. Stereo audio has left and right channels. A **frame** contains both channels at one moment.

At 44,100 Hz, there are 44,100 frames per second, each containing two sample values.

| Array shape | Meaning |
| --- | --- |
| `(frames, 2)` | One stereo stem, or the final stereo mix. |
| `(4, frames, 2)` | Four stereo stems, always ordered drums, bass, vocals, other. |
| `(4,)` | One dB gain setting for each stem. |
| `(4, frames)` | One linear multiplier per stem per frame. |

`float32` means each amplitude uses a 32-bit floating-point number. It supports fractional values and takes four bytes per sample.

A **block** is a small group of frames processed together. The default block size is 1,024 frames. At 44.1 kHz, that represents about 23.2 milliseconds of audio. This is the block's duration, not a guarantee of total device latency.

Duration is calculated as:

```text
seconds = number_of_frames / sample_rate
```

Equal frame counts and sample rates let the four arrays advance together. Matching metadata alone cannot prove that the files belong to the same song or are musically aligned.

### dB settings versus linear multipliers

The user-facing volume values are in decibels. Audio samples are multiplied by **linear gains**, calculated as:

```text
linear_gain = 10 ** (dB / 20)
```

| Setting | Approximate multiplier | Meaning |
| --- | --- | --- |
| -24 dB | 0.0631 | About 6.3% of the original amplitude. |
| 0 dB | 1.0 | Leave the stem amplitude unchanged. |
| +6 dB | 1.995 | Almost double the amplitude. |
| +12 dB | 3.981 | Almost four times the amplitude. |

These are amplitude ratios, not percentages of perceived loudness. In particular, 0 dB does not mean silence, and -24 dB is quiet rather than fully muted.

## 5. How the stem checker works

File: [scripts/check_stems.py](scripts/check_stems.py).

`STEMS_ROOT` is calculated from the script's own location. It points to the project's `stems/htdemucs/` directory even when the command is launched from another working directory.

`check_song(song_folder)` does the following:

1. Looks for drums.wav, bass.wav, vocals.wav, and other.wav.
2. Calls `soundfile.info()` for files that exist. This reads metadata without loading all audio samples.
3. Collects missing-file and unreadable-file errors.
4. Compares the readable files' sample rates and frame counts.
5. Prints one line with the song name, sample rate, duration, and either OK or the specific problems.
6. Returns True only when no problems were found.

If some files are invalid, the displayed sample rate and duration come from the first readable stem. Detailed mismatch messages include the individual values. If nothing is readable, the summary displays N/A.

`main()` sorts and checks all song subfolders. It keeps checking after a failure so one bad song does not hide problems in later songs. A missing, unreadable, or empty input directory is an error.

The command exits with code 0 for success and 1 for problems. `raise SystemExit(main())` passes that result to the shell.

The checker does not launch the player and the player does not import the checker. They share the same expected audio layout. The player performs its own checks because someone might skip the checker or select another folder.

The player is stricter about stereo channels and empty audio. The checker currently checks file presence, readability, matching rates, and matching frame counts; it does not reject a matching set merely for being mono or empty.

## 6. How the mixer math works

File: [player/mixer.py](player/mixer.py).

This module imports only NumPy. It does not open audio devices, read files, or handle terminal commands. Separating the math makes it usable and testable without speakers.

### db_to_linear(db)

Accepts one dB value or an array of values, clamps values to the supported range of -24 through +12 dB, and converts them into amplitude multipliers.

Clamping means an input such as +100 dB is treated as +12 dB. This keeps the allowed gain range consistent.

### smooth_gains(current, target, frames, sample_rate, tau=0.15)

Both `current` and `target` contain four dB values. The function returns:

- A `(4, frames)` array of **linear** multipliers for mixing.
- Four updated **dB** values to pass back as current on the next call.

There are two representations because commands and saved gain state use dB, while multiplying audio requires linear values.

For each stem, the smoothing follows:

```text
t = sample_number / sample_rate
smoothed_dB(t) = target_dB + (current_dB - target_dB) * exp(-t / tau)
```

The sample numbers start at 1. The first output sample therefore makes a small amount of progress beyond the saved current value. Saving the last smoothed dB values allows the following block to continue smoothly.

`tau` is a time constant in seconds. With the default 0.15 seconds, about 63% of the dB change is complete after 0.15 seconds. This is an exponential approach, not a fixed-length ramp that must reach the target after exactly 0.15 seconds.

A sudden gain jump can make a click. Spreading the change over samples reduces that abrupt transition. Empty blocks return an empty ramp without advancing the current gains. Invalid shapes or timing values raise ValueError.

### mix_block(stem_blocks, gain_ramp)

Multiplies every stem sample by its corresponding linear gain, then adds the four stems:

```text
mixed[frame, channel] = sum(
    stems[stem, frame, channel] * gain_ramp[stem, frame]
    for each of the four stems
)
```

In NumPy, adding a final dimension to the gain array gives it shape `(4, frames, 1)`. NumPy applies that same multiplier to both stereo channels. This automatic matching of dimensions is called **broadcasting**.

Summing along axis 0 removes the stem dimension and produces stereo output with shape `(frames, 2)`.

At 0 dB, all multipliers are 1, so this function produces the plain sum of the four stems. It does not apply a limiter by itself.

### soft_limit(x, threshold=0.8)

Adding stems can produce values outside the usual playback range of -1 to +1. A limiter bounds that output.

For magnitudes up to the threshold, samples are unchanged. Above it, the function uses this curve and restores the original sign:

```text
headroom = 1 - threshold
limited_magnitude = threshold + headroom * tanh((abs(x) - threshold) / headroom)
```

The tanh function bends toward 1. Scaling it into the remaining headroom produces a smooth transition above the threshold and keeps finite output samples within +/-1.

Limiting is a separate operation because mixing and controlling the final peaks serve different purposes. The player explicitly runs `soft_limit(mix_block(...))`.

The final output can therefore differ from an unchanged sum even with all stems at 0 dB: values above the limiter threshold are softened. Similarly, +6 dB almost doubles a stem before mixing and limiting; it does not guarantee double the final playback amplitude.

## 7. How playback and commands work

File: [player/stem_player.py](player/stem_player.py).

### Imports and the stem order

The script imports NumPy for arrays, soundfile for WAV reading, and sounddevice for playback. Standard-library modules provide argument parsing, paths, locking, events, and console support.

It imports mix_block, smooth_gains, and soft_limit from player.mixer; PlayerMQTT from player.mqtt_control; PlaybackController from player.playback; inspect_song from scripts.check_stems; and GAIN_KEYS/validate_gains from server.presets. Direct script execution adds the project root to Python's module search path so those shared imports also work with `python player/stem_player.py`. Importing the pure preset helper does not start the server or contact a broker.

`STEM_NAMES` fixes the order to drums, bass, vocals, other. File loading, gain positions, and commands all rely on this order.

### load_stems(folder)

Reads the four files with `soundfile.read(dtype="float32", always_2d=True)`. Unlike the metadata checker, this function loads the actual samples because playback needs them.

It verifies two channels, nonempty audio, matching frame counts, and matching sample rates. It then stacks the stems into one array of shape `(4, total_frames, 2)` and returns it with the sample rate.

The project convention is 44.1 kHz. The current loader accepts any sample rate shared by all four stems and passes that rate to the output stream; it does not resample or force 44.1 kHz.

The loader first reuses inspect_song from scripts/check_stems.py for metadata checks. All sample loading runs in the stem-loader worker before installation. An existing song can keep playing during loading; disk reads never run in audio or MQTT callbacks.

### GainState

This small class owns the four **target** gains in dB.

| Method | Purpose |
| --- | --- |
| `__init__()` | Starts all targets at 0 dB and creates a lock. |
| `set_gain(stem, db)` | Validates a stem name and finite number, then clamps and updates its target. |
| `snapshot()` | Copies one stable target array without acquiring the writer lock. |
| `reset()` | Replaces the entire target array with four 0 dB values. |
| `replace_gains(payload_dict)` | Uses shared validation and clamping, builds all four targets, then replaces the whole array in one assignment. |

A **thread** is an independently scheduled sequence of work. The player has four roles: the main thread reads commands, manages streams, installs sessions, and schedules status; Paho's thread handles MQTT; the stem-loader worker reads WAVs; and sounddevice's thread fills output buffers. A short writer lock serializes terminal and MQTT updates.

Every writer prepares a new target array rather than mutating the currently published one. The writer then assigns self._target = target once. A snapshot first takes a local reference to the old or new complete array, then copies it without taking the writer lock. On the project's normal CPython runtime, that reference swap lets a callback see a complete set while an old array remains alive until its reader finishes. Returned copies prevent callers from changing shared data. This avoids a blocking lock in the audio snapshot; it is not a guarantee of hard real-time execution for Python or NumPy.

The GainState targets and the player's current smoothed gains are different: one says where the gain should go, while the other remembers how far smoothing has progressed.

### StemPlayer and its state

| Attribute | Meaning |
| --- | --- |
| `stems` | All four loaded stereo arrays. |
| `sample_rate` | Playback frame rate. |
| `gains` | The shared GainState instance. |
| `position` | Index of the next song frame to render. |
| `current` | The last smoothed dB value for each stem. |
| `underruns` | Count of callback invocations whose status reports an output underflow. |
| `finished` | A threading.Event set by the main loop after draining/closing this song's stream. |
| `error` | A callback failure saved for the main thread to report. |

### The audio callback

The controller callback reads one complete session reference, then calls `StemPlayer.callback(outdata, frames, time_info, status)` when an output buffer is needed. The device library provides the writable stereo array `outdata`; the callback fills it rather than returning an audio array.

Each call:

1. Counts an underrun if `status.output_underflow` is true.
2. Fills the output buffer with zeros.
3. Calculates how many real song frames remain for this block.
4. Takes a snapshot of the target gains.
5. Calls smooth_gains and saves the updated current dB values.
6. Selects the corresponding in-memory stem samples.
7. Calls mix_block, then soft_limit, and copies the result into outdata.
8. Advances the playback position.
9. Raises CallbackStop if the song has reached its end.

The callback never prints, reads files, or asks for input. It must provide audio promptly; delaying it can cause an underrun, heard as a dropout or glitch.

The underrun counter records reported underflow events, not an exact number of lost samples or a complete measure of audio quality.

### The last buffer and failures

If only 200 frames remain in a 1,024-frame block, the callback mixes those 200 and leaves the other 824 frames at zero. This is **zero padding**.

The controller wrapper catches CallbackStop and sets a plain done flag. Later callbacks return silence. The main loop then stops/drains and closes the stream, and sets the finished event. Device operations and event locks stay outside audio work.

If mixing fails, the callback saves the error, clears the output, and raises CallbackAbort. The wrapper catches that signal too; the main thread closes the stream and reports the saved error.

PlaybackController opens, starts, stops, and closes streams in the main thread. Cleanup runs on quit or Ctrl+C and prints lifetime underruns, including earlier songs.

### PlayerMQTT: network and status outside audio

File: [player/mqtt_control.py](player/mqtt_control.py). Keeping this class separate makes the network responsibilities visible without expanding the mixing callback.

| Method | What it does and where it runs |
| --- | --- |
| __init__(player) | Creates a Paho API v2 client, installs callbacks, enables logging, and sets 1-to-30-second reconnect delays. Called by the main thread. |
| start(broker) | Calls connect_async on port 1883, then loop_start. The latter starts Paho's network thread and also retries an unavailable initial broker. |
| on_connect(...) | Runs on Paho's thread; subscribes to mix/gains and player/cmd at QoS 1 after each successful connection. Logs rejected connections or failed subscription requests. |
| on_connect_fail(...) | Logs failed attempts while automatic retries continue. |
| on_disconnect(...) | Logs disconnects; an unexpected loss does not stop the audio stream. |
| on_message(...) | Validates gain JSON or load/stop JSON. Replaces complete gains or queues song commands/errors; never reads WAVs or controls devices. |
| publish_status(playing=None) | Queues a small status JSON from the main thread if connected. Uses QoS 0 and retain=False because status is refreshed periodically. |
| publish_label() | From the main thread, queues the current song/target-gain approval at QoS 1 with retain=False, or reports that it could not be sent. |
| tick() | Uses a monotonic clock to send status once per second, plus prompt state/error updates. Called by the main loop and console polls. |
| stop() | After audio closes, tries a final playing=false status, waits up to one second for its local send, disconnects, and joins Paho's thread. |

The incoming payload must be a JSON object containing all four fields, for example:

```json
{"drums_db":3,"bass_db":6,"vocals_db":0,"other_db":-2}
```

GainState.replace_gains reuses server.presets.validate_gains. Missing fields, strings, booleans, arrays, null, NaN, infinity, broken JSON, and invalid UTF-8 are ignored with a warning. Valid out-of-range numbers are clamped before conversion to a float32 array. No target is replaced until the entire message passes validation.

After validation, the array uses the fixed order drums, bass, vocals, other and is installed in a single assignment. The next audio callback picks up the complete set and uses the existing dB smoothing. The MQTT thread never touches the current smoothed gains or audio position.

Typed commands still work. They and MQTT updates have no separate priority: the latest serialized write determines the target. A terminal reset can therefore be followed by another MQTT message that changes all targets again. The typed status command prints target gains; the MQTT player/status topic reports playback state instead. The new label command queues a separate approval event; it does not change gains or wait for delivery.

A typical telemetry message is:

```json
{"song":"song01","playing":true,"position_s":12.5,"underruns":0}
```

The song is the installed folder's name, or null while idle/ejected. Playing becomes false at EOF or stop. Position counts rendered frames divided by sample rate and can slightly lead audible output because device buffers are queued. An optional error string describes a rejected operation. Status scheduling continues during idle console waits and partial commands; it does not depend on pressing Enter.

Offline status is skipped, avoiding a backlog of stale telemetry. Local playback and typed commands continue with the last targets while Paho reconnects. The final stopped message is best effort if the network disappears. Waiting for its send and joining the network thread happen only after the audio stream has closed.

### read_command(finished, on_poll=None)

The main thread reads keys using the Windows msvcrt console interface. It polls with a 0.02-second wait and checks whether playback has finished. Each poll optionally calls on_poll; the player polls PlaybackController and then PlayerMQTT.tick so loading results, cleanup, and status continue while the user is idle or has only typed part of a command.

Ordinary `input()` could remain blocked waiting for Enter after the song ends. Polling lets the program exit even if the user has only typed part of a command.

The reader supports printable characters, Enter, and Backspace. Arrow/function-key codes are discarded rather than treated as command text. Ctrl+C stops playback; Ctrl+D or Ctrl+Z is treated as quit.

Typed commands use an interactive native Windows terminal. Without interactive stdin, the process keeps polling MQTT commands/status without reading keys; Ctrl+C or process shutdown exits that mode.

### handle_command(command, gains, publish_label=None)

Splits a command into words, handles uppercase or lowercase input, updates gains, and prints feedback from the main thread.

| Command | Effect |
| --- | --- |
| `bass 6` | Sets the bass target to +6 dB. |
| `drums -6` | Sets the drums target to -6 dB. |
| `vocals -12` | Sets the vocals target to -12 dB. |
| `other 3` | Sets the other-instruments target to +3 dB. |
| `reset` | Sets every target to 0 dB. Smoothing still applies. |
| `status` | Prints target gains in dB, rather than the intermediate smoothed values. |
| `label` | Queues feedback/label with the folder name and one complete snapshot of current target dB gains. The bridge validates and saves it. |
| `quit` | Returns False so the main loop exits and closes the stream. |

Invalid gains are rejected without changing the target. Out-of-range finite numbers are clamped. Blank commands do nothing; unknown commands print the supported syntax.

### main(argv=None)

Parses the folder, device number, device-list option, block size, and --broker (default localhost). It can list devices without a song folder and exit without starting MQTT.

It creates GainState, an idle PlaybackController, and PlayerMQTT. A positional folder queues an initial worker load; otherwise no stream opens until a remote load succeeds. Streams remain stereo float32 with the chosen device/block size and the existing smoothing/mixing/limiting math.

A positional song still exits at EOF. Idle/remote mode stays ready for later loads after EOF or stop. The main thread processes typed commands, controller events, and status until that exit condition or quit. After the audio stream closes, cleanup attempts a final stopped-status message, disconnects MQTT, joins its background thread, and prints underruns. Normal completion, quit, and Ctrl+C return 0; handled errors return 1; invalid command-line arguments use argparse's error exit code 2.

## 8. Why the files connect

This diagram shows the implemented local path:

```mermaid
flowchart TD
    WAV["Four local WAV stems"] --> CHECK["scripts/check_stems.py: optional metadata check"]
    WAV --> LOAD["Worker: load_stems + shared metadata check"]
    REMOTE["MQTT player/cmd"] --> PARSE["commands.py: validate + enqueue"]
    PARSE --> CONTROL["Main loop: PlaybackController"]
    CONTROL --> LOAD
    LOAD --> SWAP["Main loop: install complete session"]
    SWAP --> MEMORY["Four stereo float32 arrays in memory"]
    TERMINAL["Main thread: typed commands"] --> STATE["GainState: locked target dB gains"]
    BROKER["MQTT broker: mix/gains"] --> NETWORK["Paho background thread: validate JSON"]
    NETWORK --> STATE
    MAINSTATUS["Main-thread status timer"] --> STATUS["MQTT broker: player/status"]
    STATE --> SMOOTH["mixer.py: smooth_gains"]
    MEMORY --> MIX["mixer.py: mix_block"]
    SMOOTH --> MIX
    MIX --> LIMIT["mixer.py: soft_limit"]
    LIMIT --> OUTPUT["OutputStream callback fills stereo output"]
    OUTPUT --> DEVICE["Selected audio device"]
```

The standalone checker remains an optional preparation step. Its metadata logic is now shared through inspect_song, so the player reuses the same missing-file/rate/frame checks before reading samples. The separate MQTT bridge in section 10 now feeds GainState through PlayerMQTT; network handlers never mix or play audio themselves.

The mixer is shared calculation code. The player handles files and devices and calls those calculations. Tests import the same functions to check their behavior without needing a live song or speakers.

### Following one command: bass 6

1. You type bass 6 and press Enter.
2. read_command returns that text to the main loop.
3. handle_command asks GainState to set the bass target to +6 dB.
4. The next audio callback receives a snapshot containing that new target.
5. smooth_gains moves the bass current value a little closer to +6 dB for each frame.
6. The returned linear multipliers scale the bass samples in mix_block.
7. The bass is added to drums, vocals, and other.
8. soft_limit controls peaks before the buffer goes to the audio device.
9. The next callback continues from the last smoothed dB value.

The WAV files on disk never change. The adjustment exists in playback memory and affects the mixed output.

## 9. Libraries and their roles

| Library | Current use | Role in the overall project |
| --- | --- | --- |
| NumPy | Used by the mixer, player, feature module, and feature script. | Audio arrays, gain calculations, mono conversion, energy ratios, and spectral analysis. |
| soundfile | Used by the checker, player, offline feature script, and tests. | Read WAV metadata/samples and write tiny temporary test files. |
| sounddevice | Used by stem_player.py. | Connect the callback's stereo buffers to an output device. |
| paho-mqtt | Used by server/bridge.py and player/mqtt_control.py; requirements.txt specifies >=2,<3. | MQTT clients, callback API v2, background gain input, status output, and reconnects. |
| SciPy | Used by server/features.py. | Welch power spectra, STFT onset analysis, FFT autocorrelation, and tempo peak selection. |
| scikit-learn | Used by server/model.py and scripts/evaluate_model.py. | StandardScaler/Ridge pipeline and LeaveOneGroupOut splitting. |
| joblib | Used by GainModel.save/load. | Persists local model objects; generated .joblib files are ignored by Git. |
| pandas | No current application imports. | Planned tabular features and feedback data handling. |
| Flask | No current application imports; still listed in requirements.txt from initial setup. | Legacy dependency: current AGENTS.md specifies plain HTML/CSS/JS with MQTT over WebSockets, not Flask. |

Python's standard library supplies pathlib, argparse, threading, sys, msvcrt, json, logging, time, unittest, tempfile, wave, and test helpers.

Pytest is used for development but is not currently listed in requirements.txt. It must be installed separately in a fresh environment. Demucs is also not in requirements.txt; stem separation is an external offline preparation step.

## 10. MQTT bridge and the planned adaptive system

### What is connected now

The implemented server path is:

```text
plain-text context/mode message
    -> server/bridge.py decodes and checks the mode
    -> server/presets.py returns a preset
    -> validate_gains checks and clamps all four values
    -> bridge publishes JSON to mix/gains
    -> bridge publishes mode:<mode> to device/cmd
```

This path does not load or send audio. The player's Paho background thread now receives mix/gains and replaces its complete gain targets, which feed the existing smoother and mixer. The device/cmd output is implemented in the bridge, and the new firmware subscribes and logs its length-delimited messages. Firmware behavior still needs a user-run build and hardware verification.

The bridge now calls GainModel.predict with the current song's saved features when available, uses the preset if features/model learning are unavailable, and always uses the fixed karaoke rule. It does not fit a model inside the MQTT callback. model/retrain reloads saved files only, as explicitly requested.

### Starting presets: server/presets.py

The starting values were supplied on November 29 and are recorded in AGENTS.md:

| Mode | drums_db | bass_db | vocals_db | other_db |
| --- | --- | --- | --- | --- |
| casual | 0 | 0 | 0 | 0 |
| workout | 3 | 6 | 0 | -2 |
| focus | -2 | -2 | -6 | 0 |

Casual preserves the original stem balance before the player's limiter. Workout emphasizes drums and bass, while focus reduces drums, bass, and vocals. These are adjustable starting choices, not model predictions or measured optimal settings.

GAIN_KEYS names the four message fields. PRESET_GAINS stores a dictionary for each context. The module uses only Python's standard library, keeping preset selection testable without Paho, NumPy, or a broker.

The source table and the table in AGENTS.md must be kept consistent when values change. The running code does not parse AGENTS.md.

**gains_for_mode(mode)** returns a separate copy of the selected dictionary, or None for an unknown mode or unexpected input type. Copies keep a caller from accidentally modifying future preset results. Mode names are lowercase and case-sensitive.

**validate_gains(payload_dict)** returns a fresh dictionary of four clamped gains, or None when the input is invalid:

- The input must be a dictionary containing all four required fields.
- Each value must be an int or float. Numeric strings such as "6" are rejected.
- Booleans are rejected explicitly because Python normally treats bool as a kind of int.
- NaN and positive/negative infinity are rejected.
- Finite numbers are clamped to [-24, +12] dB.
- Extra fields are omitted, and the original dictionary is not changed.

For example, a bass value of 50 becomes 12. A missing vocals_db field or a bass value of "loud" rejects the whole payload. Validation does not invent defaults for incomplete messages.

### Message contract and topic roles

AGENTS.md is the project contract. The bridge implements the three topics marked below:

| Required MQTT topic | Payload and purpose | Current implementation |
| --- | --- | --- |
| context/mode | Plain text casual, workout, focus, or karaoke; QoS 1, retained. | Bridge remembers all four and recomputes gains when the context changes. |
| mix/gains | JSON with drums_db, bass_db, vocals_db, and other_db. | Bridge publishes at QoS 1, not retained; player subscribes at QoS 1, validates/clamps JSON, and replaces targets. |
| device/cmd | Plain text such as mode:workout. | Bridge publishes at QoS 1, not retained. Firmware subscribes at each MQTT connection and logs messages. |
| player/status | JSON such as {"song":"song01","playing":true,"position_s":12.5,"underruns":0}. | Bridge tracks song changes and normal stopped-to-playing transitions. Repeated heartbeats do not reset gains. |
| device/status | JSON such as {"rssi":-55}, every five seconds. | Firmware samples AP RSSI and queues non-retained QoS 0 status while connected. |
| feedback/gains | Website slider gain adjustments. | Still planned. |
| feedback/label | JSON with song and four target gains, representing an explicit approval. | Player label command publishes it; bridge validates and appends source=real rows. |
| player/cmd | JSON load/stop/label requests at QoS 1. | Implemented; see sections 19 and 20. |
| player/features | Approximately 5 Hz meters/spectrum. | Planned; not implemented. |
| library/list | Retained array of ready songs with id, title, ready=true. | Published by library_service at connection and after jobs. |
| library/progress | Job ID, stage, percentage, optional error. | Published by library_service during upload/preparation. |
| library/cancel | Cancel the current job. | library_service kills its child and cleans incomplete output. |
| library/prepare | Earlier planned MQTT preparation request. | Uploads now start preparation through HTTP; this topic has no handler in the new service. |
| model/retrain, model/status | Reload request and {"trained":bool,"n_rows":int} reply. | Bridge reloads existing feature/model files and republishes current gains. It does not train on this topic. |

A **broker** routes messages by topic. The project uses Mosquitto on the laptop, port 1883. A **subscriber** asks for a topic; a **publisher** sends data to it.

QoS 1 requests at-least-once delivery, so duplicate messages are possible. Reapplying the same preset has the same target result. The context publisher's retained flag lets a newly connected bridge receive the broker's last stored context without waiting for another button press.

The bridge deliberately leaves outgoing retain=False. It receives the retained context after reconnecting and can publish fresh outputs. It does not enforce the retained flag on incoming messages, so ordinary test publications also work.

Gain messages carry numbers; audio remains local. Context and device messages follow their separate plain-text contracts. The device command indicates the selected mode, not proof that the player has applied it.

### Callback functions and state: server/bridge.py

BridgeState owns the last confirmed context, current song/playback flag, validated feature cache, model, and file paths. main loads the saved files before constructing the MQTT client.

- on_connect(client, state, flags, reason, properties) restores QoS 1 subscriptions to context/mode, player/status, feedback/label, and model/retrain. After reconnecting, it also republishes an active remembered selection.
- on_connect_fail and on_disconnect preserve connection logging and Paho's automatic retry behavior.
- on_message dispatches those four topics. It only changes context after a valid mode, and only selects new gains on changed context/song or a normal stopped-to-playing restart. Repeated heartbeats leave adjustments alone.
- publish_message serializes small JSON/text payloads and logs queued requests or errors without waiting for delivery.
- append_label_row checks/creates the CSV header and appends one completely validated approval.
- create_client(state) passes the state through Paho userdata, uses callback API v2, and keeps the 1-to-30-second reconnect delays.
- main accepts --broker (default localhost), loads data/song_features.json and data/model.joblib, and runs the reconnecting MQTT loop. Missing/incompatible models or feature files are logged and safely fall back to presets.

The initial playback choice is casual if no context has arrived, but labels require an actual valid learned-context message. A label cannot silently acquire an invented training context.

model/retrain reloads the two existing saved files, replies on model/status with trained/n_rows, and refreshes active gains. It does not fit or save a model. First use scripts/train_model.py after collecting labels; then send the reload request.

### The remaining adaptive path

The eventual path is:

```text
ESP32-S3 or website chooses casual / workout / focus / karaoke
    -> context/mode over MQTT
    -> server combines learned context with six song features
    -> ridge model predicts adjustments added to the preset
    -> karaoke instead uses a fixed gain rule
    -> mix/gains over MQTT
    -> player's implemented subscriber updates GainState
    -> existing smoothing, mixing, limiting, and local playback
```

The December 3 AGENTS.md updates the planned model to nine inputs: three one-hot learned contexts plus six standardized features (tempo_bpm, bass_low_share, drums_share, bass_share, vocal_share, brightness). One-hot means one context column is 1 and the others are 0. Ridge regression predicts four residual dB adjustments, which are added to the context preset. Karaoke is never learned: its fixed model-API rule is drums/bass/other +3 dB and vocals -24 dB.

The six features are computed offline and saved in data/song_features.json. The live bridge now loads that cache and data/model.joblib, and selects predictions by context and current song. The label command and bridge can collect real rows after a user approves a mix. Train/evaluate those rows with the offline scripts, then send model/retrain to reload the saved artifacts. Upload-triggered background preparation is now implemented by library_service; the website remains planned.

The current website plan is plain HTML/CSS/JS using MQTT over WebSockets, without Flask. It is intended to control playback, preparation, and feedback. Gain commands adjust live targets; label explicitly asks the bridge to persist an approved row. Model fitting remains an offline script operation.

## 11. How to run the current project

Use native Windows PowerShell, including VS Code's integrated PowerShell terminal. Run the commands below from the project root.

### Set up a fresh environment

Skip environment creation if your existing .venv is already set up.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install pytest
```

Calling the environment's Python directly avoids depending on whether environment activation succeeded. The system Python and the project's Python can have different installed packages.

### Prepare the expected file layout

Stems must already have been separated offline:

```text
stems/
  htdemucs/
    song01/
      drums.wav
      bass.wav
      vocals.wav
      other.wav
```

Each other song gets another folder with the same four filenames.

### Check all songs

```powershell
.\.venv\Scripts\python.exe scripts/check_stems.py
$LASTEXITCODE
```

Example output:

```text
song01 | 44100 Hz | 239.752 s | OK
```

On November 29, the metadata checker reported OK for all five existing song folders. This validates their metadata, not sound quality or device playback.

### Compute and cache offline song features

After preparing matching stems, run from the project root:

```powershell
.\.venv\Scripts\python.exe scripts/compute_features.py
.\.venv\Scripts\python.exe scripts/compute_features.py --song song01
.\.venv\Scripts\python.exe scripts/compute_features.py --song song01 --force
```

The first command handles every song folder. --song selects one folder name. Valid cached records are reused without rereading WAVs; --force recomputes them. Use --force after replacing or re-separating audio because the cache does not fingerprint the WAV files.

Output is a table with song, tempo, bass_low, drums, bass, vocal, and brightness. Displayed numbers use four decimal places; data/song_features.json keeps the full float values. Existing unrelated song records are preserved.

On December 3, extraction succeeded for song01 through song05 and created five real-song records. Those values are descriptors, not training labels or verified tempo ground truth. See section 16 for formulas and failure behavior.

### List output devices

```powershell
.\.venv\Scripts\python.exe player/stem_player.py --list-devices
```

This lists devices and exits. Choose an available output-capable device; its numerical identifier is used by --device.

### Play one song

```powershell
.\.venv\Scripts\python.exe player/stem_player.py stems/htdemucs/song01
```

To select a device and block size, replace 3 with a suitable device number:

```powershell
.\.venv\Scripts\python.exe player/stem_player.py stems/htdemucs/song01 --device 3 --blocksize 1024
```

Type commands such as bass 6, status, reset, and quit while it plays. At the song's end it stops automatically and prints the underrun count.

For command-line help:

```powershell
.\.venv\Scripts\python.exe player/stem_player.py --help
```

### Run and inspect the MQTT bridge

The examples below assume Mosquitto and its command-line tools are already installed and available in PowerShell. They do not install a broker.

If Mosquitto is not already running as a service, start it in its own terminal:

```powershell
mosquitto -v
```

In another terminal, watch both output topics:

```powershell
mosquitto_sub -h localhost -q 1 -v -t mix/gains -t device/cmd -t player/status
```

Start the bridge from the project root in another terminal:

```powershell
.\.venv\Scripts\python.exe server/bridge.py --broker localhost
```

Omitting --broker also selects localhost. Start the player in another terminal and wait for its MQTT connection/subscription log before publishing a context:

```powershell
.\.venv\Scripts\python.exe player/stem_player.py stems/htdemucs/song01 --broker localhost
```

Now publish a retained context from another terminal:

```powershell
mosquitto_pub -h localhost -q 1 -r -t context/mode -m workout
```

The subscriber should show JSON gains numerically equal to drums_db=3, bass_db=6, vocals_db=0, other_db=-2 on mix/gains, followed by mode:workout on device/cmd. The validator converts numbers to floats, so the JSON may show 3.0 rather than 3.

To check rejection, send an unknown mode without replacing the stored retained context:

```powershell
mosquitto_pub -h localhost -q 1 -t context/mode -m sleep
```

The bridge should log that it ignored the message and publish no new outputs. These are runnable integration-demo instructions; automated tests use a fake client instead of a real broker.

Because workout was retained, restarting the bridge can cause that mode to be received and republished. The bridge's gain outputs are not retained. A new song report or normal stopped-to-playing transition causes the bridge to send the current selection again. Bridge reconnects also reassert active state. Steady same-song heartbeats do not continually reset user adjustments.

The song should now move toward the workout balance through the existing smoother. The monitor also shows player/status about once per second. Typed bass 6, reset, status, label, and quit commands remain available. Repeated status heartbeats do not reset targets; changed context/song, a normal playback restart, reconnect resynchronization, or a model reload can replace them.

### Approve a mix, train offline, then reload

Start the bridge and player as above, choose a valid learned context, adjust the mix, and type label in the player's terminal when you approve it. The player prints that the event was queued; look for Saved real feedback in the bridge log to confirm acceptance.

Labels use the message's folder name and a complete snapshot of target dB gains. The bridge supplies its last valid context, saved features, receipt timestamp, and source=real. It rejects karaoke, missing features, incomplete/nonnumeric/nonfinite gains, values outside [-24,12], and retained label events.

After enough genuine approvals, evaluate and fit the real CSV:

```powershell
.\.venv\Scripts\python.exe scripts/evaluate_model.py
.\.venv\Scripts\python.exe scripts/train_model.py
mosquitto_pub -h localhost -q 1 -t model/retrain -m reload
```

The last command reloads saved files only. Watch model/status for {"trained":true,"n_rows":...}; fewer than ten loaded training rows reports trained=false and uses presets. No tests created real project feedback or a real model.

### Run tests without starting playback

```powershell
.\.venv\Scripts\python.exe -m pytest tests -v -p no:cacheprovider
```

The final option disables pytest's optional cache, which is useful if a local .pytest_cache folder has permission problems. Tests still need permission to create temporary fixture files in the operating system's temporary directory.

Run one area at a time:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_mixer.py -v -p no:cacheprovider
.\.venv\Scripts\python.exe -m pytest tests/test_stem_player.py -v -p no:cacheprovider
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_check_stems.py -v
```

## 12. What the tests prove

| Test file | Cases after parametrization | What is checked |
| --- | --- | --- |
| tests/test_library.py | 71 | Pure upload/name/ID/progress helpers, real temporary HTTP, fake child processes, title/list persistence, concurrency, cancellation, framing, player gating, and startup. |
| tests/test_commands.py | 29 | Exact ID alphabet, valid commands, and malformed-message errors. |
| tests/test_playback.py | 17 | Worker loading, atomic replacement, stop/unload, cancellation, rate changes, errors, EOF, and callback restrictions. |
| tests/test_check_stems.py | 9 | Matching metadata, missing or unreadable stems, sample-rate and frame-count mismatches, missing/empty input directories, and continuing after a bad song. |
| tests/test_mixer.py | 17 | Gain conversion and clamping, 0 dB summing, approximately doubled amplitude at +6 dB, quiet output at -24 dB, limiter behavior, monotonic smoothing, time constants, continuity between blocks, empty blocks, and invalid inputs. |
| tests/test_stem_player.py | 30 | Playback/commands, unchanged callback mixing, broker/polling lifecycle, label command results, and main-loop label wiring. |
| tests/test_player_mqtt.py | 32 | Gain input, atomic snapshots, status timing, bridge routing, network cleanup, complete label target payloads, and offline/publish-error reporting. |
| tests/test_presets.py | 29 | Exact preset values, unknown modes, independent copies, clamping without mutation, missing fields, invalid values, extra fields, and large integers. |
| tests/test_bridge.py | 48 | Persistent selection, karaoke, malformed messages, all subscriptions, reconnects, model/file reloads, status replies, heartbeat/restart behavior, and strict temporary CSV handling. |
| tests/test_feedback.py | 33 | Pure gain selection, feature/song validation, row schema, boundaries, nonmutation, server-owned context/source, and rejection of unlabelable approvals. |
| tests/test_esp32_config.py | 17 | Static source/config checks for ISR boundaries, table layouts, GPIO defaults/menu, startup input diagnostics, first cycle mode, debounce, publish flags, subscription placement, RSSI timing, and startup dependencies. |
| tests/test_features.py | 34 | Each numerical helper, 90/120/140 BPM click trains, bass and brightness frequency bands, energy ratios, silence/empty input, cancellation, validation, and large/quiet signals. |
| tests/test_compute_features.py | 19 | Stereo-to-mono WAV loading, mismatched timing, cache creation/reuse/force, selection, merges, malformed caches, failed songs, atomic replacement, and table output. |
| tests/test_model.py | 19 | Presets, karaoke exclusion, stable vectors, threshold fallback, clamping, baselines, joblib round trips, linear-rule learning, and actual fold/scaler isolation. |
| tests/test_model_scripts.py | 18 | CSV provenance/schema checks, explicit synthetic opt-in, separate model outputs, generator behavior, warnings, and sensitivity-table labels. |

A **fixture** supplies repeatable test data. A **mock** stands in for an external dependency, such as an output stream, so a test can observe calls without using hardware. **Parametrization** runs one test function with several inputs, explaining why the case count exceeds the number of test functions.

The checker tests use unittest, which pytest can also discover. Mixer tests use deterministic generated arrays. Player tests write tiny WAV fixtures to temporary directories and simulate sounddevice callbacks and stream completion.

The full suite passed all 124 cases on November 29 after MQTT player integration. This adds 23 MQTT-player cases and 3 player integration cases to the previous 98-case suite. The callback source was also checked to remain unchanged. MQTT tests use fake clients, including an in-memory bridge-to-player route; no live broker, ESP32, or physical audio output was exercised by them.

After offline feature extraction, 191 cases passed; offline modeling increased that to 228. Following the live model/label integration on December 3, all 288 cases passed. After remote song control on December 4, the full suite passed 339 cases in 7.07 seconds using .venv Python 3.11.15 and python -m pytest -v. Firmware checks remain static; no C compilation, firmware flash, live MQTT, or physical audio output was performed by the suite.

Simulated tests confirm the expected code behavior. They do not prove that a particular physical device, driver, or machine will play without glitches. Physical audio output was not verified as part of these implementation checks.

## 13. Current limits and troubleshooting

| Symptom or question | Explanation and next step |
| --- | --- |
| ModuleNotFoundError | Use .venv's Python and install requirements there. Pytest requires its separate development install. |
| The checker cannot find songs | It expects subfolders under stems/htdemucs/. Remote player loads use that root; the positional folder still accepts an explicit path. |
| Checker says OK but playback rejects a file | The player additionally requires stereo, nonempty audio. The checker does not check those properties. |
| Frame-count or rate mismatch | Prepare matching stems before playback. Neither tool trims files or resamples them automatically. |
| No sound or an output-device error | List devices, select an output-capable device, and check the system output settings. Tests use simulated devices. |
| Typed input is unavailable in a background process | Use interactive PowerShell for typed commands. MQTT/status keep running without interactive stdin. |
| Underruns are reported | The device reported output starvation. A larger block size can give the callback more time at the cost of slower responsiveness; actual driver behavior still matters. |
| reset does not mute the song | Reset means 0 dB: the original stem amplitudes, with smoothing and the final limiter still active. |
| +6 dB does not sound exactly twice as loud | It nearly doubles amplitude before mixing; perceived loudness differs, and the limiter can reduce final peaks. |
| Changes take a little time | The default exponential smoothing intentionally approaches the target over time. |
| Targets change after a typed command | MQTT and terminal commands share one GainState; whichever write occurs later supplies the new target. |
| Status is absent while disconnected | Offline telemetry is skipped instead of queued. It resumes after reconnecting; final stopped status is best effort. |
| Memory use is high | The player loads all four stereo stems before playback, and stacking can temporarily require additional memory. It does not stream WAV data from disk in small pieces. |
| Bridge publishes gains but the song does not change | Ensure both processes use the same broker and the player has subscribed. Gain outputs are not retained, so publish the context after the player connects. |
| The bridge or player keeps retrying | Check that Mosquitto is running on the selected host, port 1883. The player's audio and typed controls remain usable while its background client retries. |
| The bridge ignores a context message | Send the lowercase plain text casual, workout, or focus, rather than JSON or a gain dictionary, to context/mode. |
| No feedback page exists | The website remains planned. The typed label command and bridge already support feedback persistence. |
| Karaoke mode is selected | The bridge now sends the fixed drums/bass/other +3 dB, vocals -24 dB rule; karaoke labels are rejected. |
| Training reports no eligible rows | Collect real feedback in data/mixes.csv; synthetic rows require explicit --allow-synthetic and are not reportable results. |
| Ridge matches presets during evaluation | Check fold training counts: fewer than 10 eligible training rows forces the ridge preset fallback within that fold. |

Additional current limits: there is no playlist, seek, pause, or browser website. Upload-triggered Demucs/feature preparation is now implemented by library_service. Real-feedback logging and live model selection are implemented, but actual human feedback collection/training still has to be performed. Firmware source exists but has not been compiled or tested on a board during this change. The bridge uses learned predictions when a usable saved model and song features exist; otherwise it safely uses presets. The local license-notes file is empty, and the README still has setup-era placeholders.

## 14. An explanation you can give aloud

> Our project separates each song offline into drums, bass, vocals, and other instruments. The part we have implemented checks those files, loads them into memory, and plays them while letting us adjust each stem's volume. The player handles files, terminal commands, and the sound device, while a separate NumPy module handles gain conversion, smoothing, mixing, and limiting. A small gain-state object serializes writers and swaps complete arrays, letting the audio callback take a consistent snapshot without waiting for the writer lock. We have tests that simulate playback without requiring speakers. We have also implemented a separate MQTT bridge that turns a context name into four starting preset gains and a device command. The player receives those gains on Paho's background thread and reports playback status once per second while terminal commands remain available. We now also have table-driven ESP32 firmware source for a BOOT-button cycle or four direct buttons, plus five-second RSSI reports. It still needs to be built and verified on the board. We can also compute and cache six song descriptors offline using NumPy and SciPy, so that work stays out of the audio callback. We also have an offline ridge residual model, preset/context-mean comparisons, and song-held-out evaluation with a fresh scaler in every fold. The bridge now loads the saved model/features and records explicit label approvals. Genuine user labels and a real trained model still have to be collected/created; the website remains future work.

Useful follow-up explanations:

- **Why four stems?** They provide independent control over the main musical parts while keeping the model output to four gains.
- **Why matching sample rates and lengths?** The same frame index must represent the same playback time in each stem.
- **Why smoothing?** Sudden amplitude changes can click, so the gain moves gradually toward its target.
- **Why a limiter?** Adding stems and boosting gains can create peaks beyond the playback range.
- **Why a writer lock?** Terminal and MQTT updates can race, so writers serialize their changes. Each publishes a complete new array, letting the audio callback take a snapshot without waiting for that lock.
- **Why load everything first?** The callback must provide the next buffer promptly, and file access can be unpredictable.
- **Why keep the math separate?** It can be explained and tested without files or audio hardware.
- **Why local audio and MQTT control?** WAV arrays stay on the playback computer. The working MQTT path exchanges small gain and status messages while the audio callback only processes memory.


## 15. ESP32 firmware and hardware stages

The project now contains firmware source in [esp32/mixer_node](esp32/mixer_node/README.md), created from the user's copy of ESP-IDF's station example. It targets ESP32-S3 and was checked against the installed ESP-IDF v6.1-beta1 sources and the project's resolved espressif/mqtt 1.1.0 headers.

The exact board model is still the placeholder `<BOARD NAME>`. Pin assignments describe GPIO numbers, not physical header positions. **The firmware has not been built or flashed during this work.**

### Why the firmware is split into two C files

station_example_main.c keeps the original example's network initialization and Kconfig credentials. Its event handler connects/retries the station and signals when an IP has been acquired. wifi_init_sta waits for success or exhausted retries and returns that result. app_main initializes NVS, then starts mixer_node_start only on success.

mixer_node.h is the connection between station startup and the new module. mixer_node.c owns the hardware and MQTT tasks, keeping button logic out of the Wi-Fi setup code.

The original password-printing logs were removed. Wi-Fi success logs now clearly say WiFi connected, without disclosing credentials.

### Hardware stages use configuration, not separate programs

| Layout | Active table entries | What a press does |
| --- | --- | --- |
| CYCLE, default | BOOT GPIO0; its table entry starts from casual. | Advances workout -> focus -> karaoke -> casual, then repeats. |
| DIRECT | GPIO4 casual, GPIO16 workout, GPIO46 focus, GPIO13 karaoke by default. | Selects that button's own mode. |

The CYCLE index begins at casual before any press. The task advances it before choosing the outgoing name, so the first press publishes workout. Startup itself does not publish an initial context.

Kconfig contains a Button layout choice plus pin options. CYCLE's BOOT option is deliberately fixed to GPIO0. DIRECT defaults can be changed under Mixer node, and startup checks for unsupported or duplicated GPIO values. Existing sdkconfig values take precedence over defaults, so review the four numbers in menuconfig when selecting DIRECT. Only the chosen table branch is compiled into the program.

In DIRECT, each normally-open button connects its GPIO to GND. Internal pull-ups make released inputs high and pressed inputs low. CYCLE uses the board's existing BOOT pull-up and also enables the internal pull-up. Both detect falling edges. See the firmware README for the wiring table and menu paths.

At mixer startup (after Wi-Fi gets an IP), buttons_init enables the inputs/pull-ups, waits 20 ms, then logs every active pin's mode and level before attaching handlers. Released buttons should read 1. Every LOW reading produces a warning to check wiring/pull-up if no button is pressed; software cannot distinguish a held button from a wiring fault. These diagnostic reads do not publish a mode.

GPIO46 is a strapping pin. Its startup notice explains that boot strapping was sampled before input setup: a later GPIO read is not the original reset value. Firmware cannot log if reset strapping prevents the application from starting. See the [firmware README](esp32/mixer_node/README.md#startup-levels-and-gpio46) for reset/download behavior, wiring, and the exact configure/rebuild commands. No build or flash was performed for this update.

### From one interrupt to a retained context

```mermaid
flowchart TD
    PIN["Active-low button: falling edge"] --> ISR["button_isr: queue pin only"]
    ISR --> QUEUE["FreeRTOS queue: 32 pin numbers"]
    QUEUE --> WORKER["button_task: per-pin 50 ms debounce"]
    WORKER --> LAYOUT["CYCLE advance or DIRECT table selection"]
    LAYOUT --> OUTBOX["publish_message: managed MQTT outbox"]
    OUTBOX --> MQTT["MQTT task sends context/mode, QoS 1, retained"]
    MQTT --> BRIDGE["Laptop bridge: recognized mode -> gains"]
    BRIDGE --> PLAYER["Player GainState -> smoothing -> stereo output"]
```

The ISR must return quickly. It uses xQueueSendFromISR and may yield to wake the worker; it never calls a network API, logs, sleeps, or reads files.

button_task keeps a last-accepted microsecond timestamp and a first-press flag for each table entry. It ignores further edges for the same button for 50 ms and ignores stale queued edges if the input is no longer low. Debouncing one DIRECT button does not suppress another button's independent timestamp.

This is software lockout debounce. It does not establish a hardware filter or guarantee that arbitrarily short pulses will be recognized. The queue is finite, so extreme bursts can lose edges.

publish_message calls esp_mqtt_client_enqueue with the topic, plain-text mode, QoS 1, retain=1, and store=true. This hands the publish packet to the managed component's task rather than waiting for socket I/O in the button task. It logs either the queued publication or an error result. A queued log is not a broker acknowledgment; MQTT_EVENT_PUBLISHED separately logs QoS acknowledgment IDs.

A mode selected while the broker is disconnected can wait in the managed outbox, subject to its configured limits and expiry. After delivery, the retained context is available to a new subscriber.

### Functions in mixer_node.c

| Function | Role |
| --- | --- |
| mixer_node_start | Creates connection state, initializes MQTT from Kconfig, starts MQTT, installs buttons, and creates the RSSI task. |
| buttons_init | Validates the active pins, creates the queue, enables input pull-ups/falling-edge interrupts, logs startup levels and LOW warnings, creates the worker, and attaches pin handlers. |
| button_isr | Posts the pin and requests a scheduler yield if needed. |
| button_task | Finds the table entry, applies per-button debounce and layout behavior, logs the press, and queues the context message. |
| publish_message | Queues a message through managed MQTT and logs topic, payload, flags, and result. |
| mqtt_event_handler | Tracks connection state, subscribes to device/cmd on every connection, logs acknowledgments, and logs received command fragments. |
| status_task | Runs every five seconds, reads AP RSSI while connected, and queues device/status JSON. |

These functions interact with hardware, task state, logs, queues, or MQTT; there are no standalone pure C calculation helpers in this addition.

### RSSI status and incoming commands

The status task uses xTaskDelayUntil for a five-second schedule and esp_wifi_sta_get_ap_info for the access point's signal strength. It formats a small JSON object such as {"rssi":-55} and queues it to device/status at QoS 0, not retained. Offline intervals are skipped. The first attempt occurs five seconds after the task starts.

MQTT reconnect is enabled with a five-second interval. The MQTT_EVENT_CONNECTED handler always subscribes to device/cmd. Received topic and data buffers use explicit lengths; a long message can arrive as several fragments, and the handler logs each matching fragment safely. Messages are logged only, not executed, and they do not change the local cycle index.

The existing station retry limit still applies to Wi-Fi. If startup exhausts retries, reset after fixing the network/configuration. Wi-Fi reconnection and MQTT reconnection are separate mechanisms.

### Verification and remaining integration work

All seventeen pytest source/configuration checks passed on December 4 after the pin/default and startup-diagnostic update (fourteen checks passed in the original December 3 implementation). They inspect layout definitions, default pins, ISR call boundaries, debounce declarations, topic flags, RSSI timing, and dependency/startup wiring. They do not compile C or exercise ESP32 hardware.

Run only those checks from the repository root:

```powershell
.\.venv\Scripts\python.exe -B -m pytest tests/test_esp32_config.py -q -s -p no:cacheprovider
```

The firmware README contains build/flash commands for the user to run, layout-switch instructions, and a manual serial/Mosquitto acceptance checklist. No idf.py, CMake, compiler, build, or flash command was executed during implementation. Existing sdkconfig, build output, the dependency manifest/lockfile, and managed components were not modified.

The Python bridge now handles all four modes, including the fixed karaoke rule. The board's karaoke selection therefore produces the prescribed gain message, while attempts to label karaoke are rejected. No model, website, or browser telemetry feature is claimed to be implemented by this firmware change.


## 16. Offline song features and cache

The new calculation module is [server/features.py](server/features.py). The file-reading entry point is [scripts/compute_features.py](scripts/compute_features.py). Results are stored in [data/song_features.json](data/song_features.json).

Features are computed before playback, not in the audio callback. The numerical module imports only NumPy and SciPy: it does not read files, use soundfile/sounddevice, open a device, or connect to MQTT. The script owns the file and console work.

### Input and output

compute_features(stems, sample_rate) accepts four finite, equally long, one-dimensional arrays in the order drums, bass, vocals, other. Its output has exactly these six keys, each containing an ordinary finite Python float:

```json
{
  "tempo_bpm": 120.0,
  "bass_low_share": 0.85,
  "drums_share": 0.25,
  "bass_share": 0.30,
  "vocal_share": 0.20,
  "brightness": 0.04
}
```

This is an illustrative format example, not a training row or a reported measurement. The actual cache is a mapping from song folder name to that six-field object.

The module handles empty arrays and silence with zeros. It rejects mismatched lengths, stereo arrays passed directly to the numerical API, complex samples, NaN/infinity, and nonpositive/nonfinite sample rates. Stereo-to-mono conversion belongs to the script.

### Six definitions and standalone helpers

| Output key / helper | Input | Calculation |
| --- | --- | --- |
| tempo_bpm(drums, sample_rate) | Mono drums | Positive spectral-flux onset envelope, followed by autocorrelation peak selection in 70-180 BPM. |
| bass_low_share(bass, sample_rate) | Mono bass | Welch power strictly below 100 Hz divided by all bass Welch power. |
| drums_share(stems) | All four mono stems | Drums mean-square energy divided by the sum of four stem mean-square energies. |
| bass_share(stems) | All four mono stems | The same ratio for bass. |
| vocal_share(stems) | All four mono stems | The same ratio for vocals. |
| brightness(mix, sample_rate) | Already summed mono mix | Welch power strictly above 4,000 Hz divided by all mix Welch power. |

bass_share answers "How much of the stems' total energy is bass?" bass_low_share answers "How much of the bass's own spectral power is below 100 Hz?" They have different denominators.

For a stem x with N samples:

```text
mean_square_energy(x) = sum(x[n] ** 2) / N
drums_share = drums_energy / (drums + bass + vocals + other energies)
```

Twice the amplitude gives four times the energy. If drums are twice as large as three otherwise equal stems, the share is 4/(4+1+1+1) = 4/7. The other stem is included in the denominator even though an other_share feature is not returned.

Brightness is computed from the actual sum of the four mono stems. Phase cancellation therefore matters: two opposite waveforms can cancel in the mix while each still contributes its own stem energy.

### Welch power fractions

Both spectral features use scipy.signal.welch with a 4,096-sample segment for normal-length audio. For clips shorter than 4,096 samples, the segment is shortened to the available length to avoid warnings. SciPy's default window, overlap, and constant detrending are retained.

The bass definition explicitly requires Welch with nperseg=4096. The definition does not specify a separate brightness estimator, so this implementation uses the same Welch setup on the summed mix.

The numerator sums the selected power-density bins and divides by the sum of all bins. Uniform bin spacing cancels in the ratio. These are power fractions, not amplitude fractions or spectral centroids. If there is no spectral power, the result is 0.0. If the sample rate places Nyquist at or below 4 kHz, brightness is zero because no bins are above the cutoff.

### Tempo step by step

1. Normalize the drum amplitude for numerical stability.
2. Use an STFT with n_fft=1024 and hop=512, without boundary padding.
3. Take magnitudes. For each frequency bin, keep only increases between adjacent frames and sum them into an onset envelope.
4. Subtract the envelope mean.
5. Autocorrelate the envelope using SciPy's FFT-based correlation.
6. Find positive local peaks with periods between 60/180 and 60/70 seconds.
7. Treat peaks within 5% of the strongest as close and select the shortest period among them.
8. Refine the selected lag with a parabola through its two neighbors, then convert it to BPM.

The envelope rate is sample_rate/512, so lag positions are in envelope frames rather than audio samples. Interpolation improves estimates when the true beat period lies between those frames.

The function returns 0.0 for silent drums, clips shorter than an STFT frame, envelopes too short to compare two of the longest allowed periods, or an absent positive peak. At the project's 44.1 kHz rate, the minimum useful duration is roughly 1.7-1.8 seconds.

Tempo is an estimate of repeating drum attacks, not musical ground truth. Rhythmic subdivisions and real music can produce half/double-time ambiguity. The 90/120/140 BPM synthetic click tests verify the implementation; they do not measure real-song tempo accuracy.

### Shared numerical helpers and safety

| Internal helper | Purpose |
| --- | --- |
| _mono | Validates a finite, real mono array and converts calculations to float64. |
| _sample_rate | Validates a positive finite rate. |
| _validated_stems | Checks four equal-length mono arrays without stacking another full four-stem copy. |
| _energy_shares | Computes all four energy ratios together. |
| _spectral_share | Shares Welch setup, cutoff selection, silence handling, and ratio calculation. |

The three standalone energy-share functions reuse _energy_shares. compute_features calls that shared calculation once rather than rescanning all four stems three times, then combines its results with tempo, bass spectrum, and mix brightness.

A common amplitude scale prevents overflow when squaring or adding large values. It cancels in energy and spectral ratios, so it does not change their definitions. Zero denominators return zeros. Input arrays are read rather than edited.

### Script processing and cache behavior

| Function in scripts/compute_features.py | Responsibility |
| --- | --- |
| load_mono_stems | Reads drums/bass/vocals/other WAVs with dtype=float32 and always_2d=True; verifies matching rate/frame count; averages channels. |
| load_cache | Loads an existing JSON object or starts with an empty dictionary if missing. |
| valid_cache_entry | Checks that all six required cached fields are finite numbers, excluding booleans. |
| save_cache | Writes JSON to a temporary file beside the destination, then replaces the cache after successful writing. |
| print_row | Prints one song's six results with four decimal places. |
| main | Selects song folders, applies cache/force rules, processes failures independently, and merges successful results. |

Stereo mono conversion is the mean of left and right; mono WAV input is accepted unchanged apart from the array representation. Multichannel audio beyond stereo is rejected. Matching sample rates are used as supplied; this script does not resample or force 44.1 kHz.

With no options, every song folder under stems/htdemucs is considered. --song takes one folder name. --force recomputes the selection even if cached. Otherwise a complete finite record is reused without loading the audio; partial or invalid cached records are recomputed.

The cache has no audio timestamp/hash tracking. After changing WAVs, use --force. Unknown unrelated song entries remain in the merged file.

Malformed JSON or a non-object cache is reported rather than silently discarded. A failed song is logged to stderr while other songs continue. Successful results are saved; a failed recomputation does not remove a previous record. The exit code is 1 if any song or save fails and 0 on success. Invalid command-line usage returns 2.

Atomic replacement reduces the risk of leaving a half-written JSON file. The original cache remains if writing/replacement fails, and the temporary file is cleaned up. The script never rewrites the source WAVs.

### Results and tests so far

The script processed song01 through song05 on December 3 and saved five real-song records. A cached --song song01 run was also checked. Only names and numeric features were saved; no audio, model, or training label was generated.

tests/test_features.py has 34 cases, including 60 Hz versus 1 kHz bass, 90/120/140 BPM clicks at 22.05/44.1/48 kHz, the 4/7 energy ratio, high/low brightness, silence, cancellation, and validators. tests/test_compute_features.py has 19 cases for temporary WAV loading, timing checks, cache selection/force, merging, error handling, and atomic writes.

Synthetic signals stay in memory or temporary test folders. They are not inserted into the real cache or a training CSV. The cache now feeds the synthetic-label demonstration, while training accepts the six feature columns saved with each labeled row. The live bridge now looks up the current song's cached features and calls GainModel; missing or invalid feature records fall back to presets and cannot be labeled.


## 17. Residual model, provenance, and evaluation

The new offline learning code is [server/model.py](server/model.py). It has no MQTT or audio processing. It accepts numerical labeled rows, predicts four dB gains, and can save/load a local joblib model.

The later bridge integration now calls this model API, supports the fixed karaoke rule, collects explicit labels, and listens for reload requests on model/retrain. Model fitting and evaluation remain separate offline operations.

### What the model learns

The model predicts a correction to a preset:

```text
training target = chosen gains - context preset
prediction = clamp(context preset + predicted correction, -24, +12)
```

For example, workout's bass preset is +6 dB. If a user approves +4 dB bass, that training target is -2 dB. A future predicted correction of -1 dB would produce +5 dB bass.

This makes the preset the starting behavior and a useful fallback when there is too little feedback. Outputs always follow drums_db, bass_db, vocals_db, other_db order.

FEATURES is the six-feature tuple already used by extraction. CONTEXTS is exactly casual, workout, focus. make_vector(context, features) produces:

| Positions | Values |
| --- | --- |
| 0, 1, 2 | casual, workout, focus one-hot indicators |
| 3 | tempo_bpm |
| 4 | bass_low_share |
| 5 | drums_share |
| 6 | bass_share |
| 7 | vocal_share |
| 8 | brightness |

It does not depend on dictionary insertion order. Unknown contexts or missing/nonfinite feature values raise ValueError. Karaoke has no learned vector.

### Pipeline, row count, and fixed rules

GainModel.fit(rows) accepts flat dictionaries containing context, six feature fields, and four chosen gain fields. It excludes karaoke before looking at its labels. It fits:

```text
nine raw values -> StandardScaler -> Ridge(alpha=10) -> four residual dB values
```

StandardScaler learns a mean and scale for each of the nine columns, including one-hot columns. It prevents tempo's numerical units from dominating smaller fractional features. Ridge fits four linear output corrections with L2 regularization; alpha=10 is the primary, predeclared setting.

n_rows counts eligible learned-context rows, excluding karaoke. training_sources records provenance supplied with those rows. fit returns the model itself. Nonempty fits create a pipeline even with a small dataset, but predict deliberately returns the preset when n_rows < 10 or no pipeline has been fitted.

Karaoke always returns drums +3, bass +3, vocals -24, other +3 dB. It bypasses features, the pipeline, and residual addition. It is excluded from fitting, row-count thresholds, baselines' learned means, and evaluation.

Prediction adds the learned residual to the preset and clamps all four outputs to [-24, 12]. An unseen learned context in a training fold can still use its preset plus the model's feature correction; the minimum-ten rule is a total-row threshold, not a per-context threshold.

### Functions and methods in server/model.py

| Name | Role |
| --- | --- |
| finite_number | Accept a finite number or numeric CSV string; reject booleans, NaN, infinity, and malformed values. |
| preset_gains | Copy an existing server/presets.py preset, or return the fixed karaoke rule. |
| make_vector | Build the stable nine-value input. |
| chosen_gains | Read four chosen labels in the fixed stem order. |
| learned_rows | Remove karaoke and reject unknown learned contexts. |
| add_residual | Add a four-value correction and clamp the final gains. |
| presets_only | First baseline: return the preset without learning. |
| context_mean_residuals | Fit one average training residual per context; absent contexts get zero corrections. |
| mean_residual_gains | Second baseline: add that context's average residual to the preset and clamp. |
| GainModel.__init__ | Set the default alpha, empty pipeline, zero rows, and source metadata. |
| GainModel.fit / predict | Learn residuals and apply the fixed/fallback/learned prediction rules. |
| GainModel.save / load | Persist/restore a locally generated GainModel using joblib. |

The context-mean baseline can learn a general preference such as "reduce workout bass by 1 dB" but ignores song features. Ridge must improve beyond both preset-only behavior and this simpler learned comparison to demonstrate useful feature-based learning.

save() and GainModel.load() default to data/model.joblib. Saved state includes the fitted scaler, ridge coefficients, n_rows, alpha, and training_sources. Load only trusted locally generated joblib files. All .joblib files are ignored by Git, and joblib is now an explicit dependency.

### Training CSV and provenance checks

[server/training.py](server/training.py) centralizes the CSV rules used by training and evaluation. The header is:

```text
timestamp,song_id,context,tempo_bpm,bass_low_share,drums_share,bass_share,vocal_share,brightness,drums_db,bass_db,vocals_db,other_db,source
```

The numerical columns contain features and dB labels; timestamp, song_id, context, and source are metadata. No audio is stored.

load_rows reads a CSV, validates its schema, normalizes metadata, parses finite values, and returns selected rows plus excluded counts. It requires nonempty song IDs and in-range chosen labels. Out-of-range labels are rejected rather than silently altering the ground truth.

Only source=real rows are selected by default. source=synthetic rows are skipped unless --allow-synthetic is explicitly provided. With that flag, real and synthetic rows may both be included, and a prominent warning says the result is for development only. Unknown source tags are errors. Karaoke is always excluded.

warn_synthetic prints that warning; print_counts reports selected rows, independent song count, excluded rows, and row counts per learned context and song.

The numerical model API itself does not decide whether supplied rows are genuine feedback. The CLI loader is the provenance boundary. Tests sometimes simulate source=real tags in temporary files to exercise filtering; those fixtures are not actual human feedback and are never copied into data/mixes.csv.

### Training and persistence script

[scripts/train_model.py](scripts/train_model.py) defaults to data/mixes.csv, loads eligible rows, prints counts, fits alpha=10, and saves the model. --csv selects another input and --output selects a destination.

Real-only training defaults to data/model.joblib. If synthetic rows are included and no output is specified, it instead saves data/model_synthetic.joblib. Source metadata is retained in the object. Empty selections fail without saving, and fewer than ten rows produce a clear preset-fallback message.

At implementation time, no real data/mixes.csv or real data/model.joblib existed. The label flow now creates the real CSV after the first accepted user approval. Run these commands after collecting actual approved rows:

```powershell
.\.venv\Scripts\python.exe scripts/evaluate_model.py
.\.venv\Scripts\python.exe scripts/train_model.py
```

### Song-held-out evaluation and leakage prevention

[scripts/evaluate_model.py](scripts/evaluate_model.py) uses LeaveOneGroupOut grouped by song_id. All feedback rows for a song, across contexts and repeated labels, are held out together.

For each fold:

1. Select training rows from other songs.
2. Construct a fresh GainModel and fit both StandardScaler and Ridge only on those training rows.
3. Compute context-mean residuals only from those same training rows.
4. Predict the held-out rows with presets, context means, and ridge.
5. Keep training/test row indices and song IDs for an inspectable fold audit.

Extracting each song's raw features before splitting is allowed: extraction does not learn from labels. Learning a scaler from every song before splitting would leak held-out distribution information; this implementation fits it inside the pipeline for each fold.

The ten-row fallback applies separately to each fold. A full dataset of ten rows can therefore produce nine-row training folds in which ridge correctly behaves like the presets baseline. The report prints the number of such folds.

evaluate_rows returns truth, aligned held-out predictions, per-method scores, and fold audits. score_predictions computes absolute dB errors overall, within each learned context, and for each output. print_report displays these measures and fold counts. Missing contexts show n/a.

Overall MAE is row-weighted: it averages all four output errors across all selected held-out rows. Songs with more feedback rows contribute more. The report also states the number of songs and rows so the sample size is clear.

The alpha sweep uses 0.1, 1, 10, and 100 and is explicitly labeled **sensitivity only, not for choosing**. It does not choose a winning alpha or save a different model. The primary comparison and normal training remain alpha=10. Evaluation does not overwrite a saved model.

### Synthetic generator and disclosed hidden rule

[scripts/make_synthetic_mixes.py](scripts/make_synthetic_mixes.py) reads the numerical feature cache and writes data/mixes_synthetic.csv, never the real feedback destination.

hidden_residual defines these demo corrections:

```text
drums:  2 * (drums_share - 0.25)
bass:  -4 * bass_low_share
vocals: (120 - tempo_bpm) / 20
other:  3 * brightness
```

Slower tempo lifts vocals; a 60 BPM song gets +3 dB before noise. A higher low-bass fraction reduces the bass adjustment. The selected context preset is added, independent Gaussian noise is applied, and chosen gains are clamped.

make_rows generates learned-context rows only. Defaults are five repeats per song/context, seed 250, and noise standard deviation 0.5 dB. The script supplies a UTC timestamp. All rows are explicitly source=synthetic even though feature descriptions came from actual songs, because the feedback labels were invented.

The five-song cache produces 75 rows: 25 per context and 15 per song. Repeats do not create more independent songs; cross-validation still has five song groups.

A development-only workflow is:

```powershell
.\.venv\Scripts\python.exe scripts/make_synthetic_mixes.py
.\.venv\Scripts\python.exe scripts/train_model.py --csv data/mixes_synthetic.csv --allow-synthetic
.\.venv\Scripts\python.exe scripts/evaluate_model.py --csv data/mixes_synthetic.csv --allow-synthetic
```

That workflow was run on December 3. It created the separately labeled CSV and an ignored synthetic model, and printed prominent warnings. Its MAE values are not real project performance and must not be used as reported results. The real CSV/model paths were not created or overwritten.

### Verification and remaining connection

tests/test_model.py has 19 cases, including the requested fallback, karaoke, bounds, vector order, linear-rule generalization, and no-song-leakage checks. It also inspects each fitted scaler's actual training statistics and tests baselines/joblib persistence.

tests/test_model_scripts.py has 18 temporary-file cases for filtering, malformed CSV data, explicit synthetic inclusion, safe output paths, count/report formatting, sensitivity labeling, and synthetic generation. The model-only stage passed 228 tests; the live integration brings the full suite to 288.

The live bridge now loads the model and song features, and the player label command can collect approved rows. The remaining work is to gather genuine human labels, evaluate/train the model on them, and build the website/preparation controls. The reload-only model/retrain handler and live prediction path are documented in section 18.

## 18. Live model selection and label collection

The offline model is now connected to [server/bridge.py](server/bridge.py). The player can send explicit approvals, and the bridge can turn them into real feedback rows. Prediction, validation, file loading, and CSV writing all remain outside the audio callback, whose source was checked to remain unchanged.

### State and event flow

BridgeState holds:

| Field | Meaning |
| --- | --- |
| context | Last valid context message, initially unconfirmed. |
| song | Current folder name from player/status. A null (or legacy empty-string) status song clears it. |
| playing | Last supplied playing flag, used to recognize normal player restarts. |
| feature_cache | Validated six-feature records loaded from data/song_features.json. |
| model | A loaded GainModel or an unfitted fallback. |
| features_path / model_path / training_path | Fixed local paths; incoming messages cannot choose file destinations. |

The object is passed as Paho userdata. The bridge's MQTT loop processes these callbacks sequentially; it assumes one bridge process owns the feedback CSV.

At startup, reload_files reads the saved cache and data/model.joblib. Invalid feature records are logged and skipped. Missing/malformed files or incompatible models are logged and replaced with safe fallback state. It never substitutes model_synthetic.joblib for the real model path.

No confirmed context is invented for training. Playback can use casual as its initial default, but feedback is rejected until a valid learned-context message has arrived.

```mermaid
flowchart TD
    CONTEXT["context/mode"] --> STATE["BridgeState: context + song"]
    STATUS["player/status"] --> STATE
    CACHE["Saved song features"] --> CHOOSE["choose_gains"]
    MODEL["Saved GainModel"] --> CHOOSE
    STATE --> CHOOSE
    CHOOSE --> GAINS["mix/gains"]
    GAINS --> TARGETS["Player: whole target array"]
    TARGETS --> AUDIO["Existing smoothing, mixing, limiting"]
    TARGETS --> LABEL["User types label"]
    LABEL --> EVENT["feedback/label: song + target gains"]
    EVENT --> VALIDATE["Bridge: strict row validation"]
    VALIDATE --> CSV["data/mixes.csv, source=real"]
    CSV --> TRAIN["Offline train_model.py"]
    TRAIN --> SAVED["data/model.joblib"]
    SAVED --> RELOAD["model/retrain: reload only"]
    RELOAD --> MODEL
```

### How gains are chosen

The pure choose_gains(context, song, cache, model) helper:

1. Returns fixed karaoke gains immediately, without requiring features.
2. Uses the context preset when the song has no usable saved features or no model object.
3. Otherwise calls GainModel.predict with that song's own six features.

GainModel still applies its unfitted/fewer-than-ten-row fallback and final clamping. BridgeState.publish_gains also validates the resulting four-field gain object and logs/preserves preset behavior if prediction fails.

Changed context or song causes a gain publication and the existing mode device command. Repeated same-context messages and same-song heartbeats do not continuously overwrite manual adjustments. A normal stopped-to-playing transition refreshes a player that reopens the same folder; bridge reconnects also reassert active state. This is based on received status, not a new player session-ID protocol.

A stopped status retains its song name unless the message clears it. Underrun-count changes alone never cause new gains.

### Pure helpers in server/feedback.py

| Helper | What it checks/builds |
| --- | --- |
| song_name | A nonempty folder name rather than a path; optionally maps an empty status string to no song; song_from_status also accepts JSON null. |
| song_from_status | The status object contains a valid song field. |
| features_for_song | Six finite saved features, returned as a separate dictionary. |
| choose_gains | Fixed/preset/model selection without MQTT or file I/O. |
| build_label_row | A complete validated CSV row, using server context, message song, saved features, supplied gains, timestamp, and source=real. |

A missing/unusable cache record is safe for playback because presets exist, but it cannot be used for a training label. The feature values associated with a real approval must be known.

### Player label command

The player command loop now accepts label in addition to the existing gain, reset, status, and quit commands. handle_command receives PlayerMQTT.publish_label as a callback; it does not import bridge/file-writing logic.

PlayerMQTT.publish_label:

- Refuses an already-offline send rather than intentionally storing an approval for later.
- Takes one complete GainState.snapshot of target dB gains.
- Uses the installed folder ID from player/status, including after replacement; refuses labels while idle/ejected.
- Queues feedback/label at QoS 1 with retain=False.
- Returns whether the request was accepted locally, without waiting for delivery.

The payload is:

```json
{"song":"song01","gains":{"drums_db":1.0,"bass_db":6.0,"vocals_db":-8.0,"other_db":0.0}}
```

It contains target dB values, not the smoother's intermediate current values, linear multipliers, or audio samples.

The terminal says Label queued, not Label saved. The bridge may still reject the event; its Saved real feedback log confirms the append. Sending a label never changes the player's current targets.

### Strict label validation

The bridge timestamps receipt in UTC and calls build_label_row. It rejects and logs why when:

- No valid learned context is known, or the context is karaoke.
- Song/gains structure is missing or malformed.
- The explicit message song has no complete valid saved feature record.
- A gain is missing, a string/boolean/nonnumeric value, NaN/infinity, or outside [-24,12].
- The approval is retained, which would risk replaying an old approval after reconnect.

Gain labels are **rejected rather than clamped** when out of range. Clamping an invalid label would change the user's ground truth. Valid boundary values -24 and +12 are accepted.

The label's song field is authoritative for its feature lookup, even if a previous player/status still names another song. Context and source are server-owned: client-supplied fields cannot replace the bridge's last context or source=real.

A valid row contains exactly the CSV_COLUMNS order already used by train/evaluate. append_label_row creates a missing/empty file with one header, checks an existing header before appending, and handles a missing final newline. It does not append partially validated labels.

No labels are generated automatically from a context change, model prediction, heartbeat, or reload. Only an explicit approval message creates a row. Tests use temporary simulated approvals; no fabricated real feedback was written into the project dataset.

QoS 1 can redeliver messages. Retained-event rejection prevents reconnect replay of a stored label, but the current payload has no unique approval ID for exactly-once deduplication. Each valid received event appends one row.

### Reload-only model/retrain

The confirmed behavior of model/retrain is to reload existing files, not train:

1. Read features and model from their fixed saved paths again.
2. Reply on model/status with {"trained":bool,"n_rows":int}.
3. Refresh gains for an active context/song using the reloaded state.

trained means a pipeline is loaded and n_rows >= 10, so learned predictions are enabled. n_rows is the loaded model's training count, not the number of rows currently in mixes.csv. A nine-row saved model reports trained=false,n_rows=9. A missing model reports false,0.

A model may be ready while features for a particular song are absent; that song still uses its preset and cannot be labeled. Missing files do not stop local playback.

Collect labels, run train_model.py separately, then request reload. The reload handler never fits a model, rewrites the artifact, or starts a training subprocess. Synthetic-model metadata, if present in an explicitly supplied local model, is logged as demo-only; no synthetic artifact is silently selected.

### Verification and workflow status

At the December 3 integration stage, all 288 tests passed. The 33 pure-feedback cases cover feature/song lookup, mode-based selection, row schema, bounds, missing values, nonmutation, and server-owned context/source.

The 43 bridge cases cover all subscriptions, invalid messages, state changes, normal restart handling, prediction fallback, saved-file reload/status replies, strict temporary CSV handling, and a proof that reload does not call fit. Player tests cover the target payload, offline errors, typed command, main-loop wiring, and existing callback behavior.

A local startup-file check can load features and report fallback status without connecting to MQTT. Full live broker/board/audio integration has not been exercised by these tests. No new actual human approval or real trained model is claimed.

The software path is ready for the user to choose a learned context, listen and adjust, type label, inspect bridge acceptance logs, evaluate/train real rows offline, and publish model/retrain to apply the saved model. The HTTP preparation service now exists; website controls and automatic retraining remain future work.


## 19. Remote song loading, stopping, and idle mode

Added December 4, 2026. This extends playback control. Firmware, model implementation, and project data were not changed. server/feedback.py only gains JSON-null compatibility so the bridge recognizes an ejected player.

### Commands and folder names

player/commands.py imports only json and re. valid_song_id allows only nonempty ASCII letters, digits, underscores, and hyphens. re.fullmatch checks the entire string, so ../x, slashes, spaces, trailing newlines, and Unicode fail. parse_command decodes UTF-8 bytes, parses an object, and returns a validated load/stop dictionary. Bad input raises ValueError; the MQTT handler logs it and queues a status error.

Start idle:

```powershell
.\.venv\Scripts\python.exe player/stem_player.py --broker localhost
```

In another PowerShell terminal, send a non-retained command at QoS 1. Single-quoted here-strings preserve JSON quotes; -s reads the JSON from stdin:

```powershell
@'
{"cmd":"load","song":"song01"}
'@ | mosquitto_pub -h localhost -t player/cmd -q 1 -s

@'
{"cmd":"stop"}
'@ | mosquitto_pub -h localhost -t player/cmd -q 1 -s
```

Load uses the project's stems/htdemucs/song01 regardless of working directory. The worker checks the resolved folder remains directly under that root, including folder links. Positional folders still accept their previous explicit paths and exit at EOF. A successful remote load switches to persistent command mode; stop also leaves the process waiting for later loads.

### Threads and complete sessions

| Thread | Responsibility |
| --- | --- |
| Paho network | Validate commands and enqueue them or errors; continue receiving complete gain updates. |
| Main loop | Consume events, assign load generation numbers, manage streams, install sessions, handle typed commands, publish status/labels. |
| stem-loader | Resolve folders, reuse inspect_song's soundfile.info checks, load four float32 stereo WAVs, construct a complete renderer. |
| Audio | Read one active session reference, render in-memory samples, update position/counters/plain completion flags. |

Two queues carry jobs to the worker and results/errors back to the main loop. The audio callback uses neither queue, takes no lock, and never prints, loads files, controls a device, or publishes MQTT. The MQTT thread never waits for WAV loading.

inspect_song was extracted from scripts/check_stems.py without changing the checker output. The player additionally rejects empty/non-stereo audio and rechecks the loaded arrays in case files changed after metadata inspection. It does not trim or resample.

A private _Session bundles a complete StemPlayer, folder ID, stream identity, and completion flags. After successful loading/startup, the main loop assigns self._active = session once. Each callback saves that reference locally, so it uses one complete old or new song. Old data stays alive until the last reader finishes.

A replacement starts at frame zero with the latest target gains. The same GainState survives replacements, preserving typed bass 6/reset/status/label commands and MQTT gains. Later gain changes use the existing smoother. Labels use the installed song and complete target-dB snapshot, never a pending song or intermediate smoothed values.

Same-rate replacements reuse the device stream. A different-rate song opens a silent candidate first, then swaps and closes the old stream. A device that rejects a second stream causes a status error and leaves existing playback intact; automatic resampling is not implemented.

Each load receives an increasing generation number. Stop or a later load invalidates older generations, preventing a slow read from undoing an eject or newer request. An in-progress read may finish in the worker, but its obsolete result is discarded. Stop detaches the active session, closes/drains its stream in the main thread, and releases audio arrays after existing readers finish. Shutdown invalidates results too.

### Status, errors, and EOF

```json
{"song":null,"playing":false,"position_s":0.0,"underruns":0}
{"song":"song01","playing":true,"position_s":3.2,"underruns":1}
{"song":"song01","playing":true,"position_s":3.3,"underruns":1,"error":"missing vocals.wav"}
```

Status is published by the normal loop about once per second and promptly after changes/errors, at QoS 0 with retain=false. It continues during partial typed commands and noninteractive operation. Position measures rendered frames, not the exact speaker position. Underruns accumulate across songs/streams for the process lifetime.

A rejected command/load preserves the installed song, position, and target gains; ongoing playback naturally keeps advancing. Status adds an error string. A successful load or stop clears it. Offline telemetry is skipped; the current error is included when publishing resumes. This field is current status, not a reliable event history.

At EOF the wrapper sets done and returns silence on later callbacks; the main loop drains/closes the device. A positional run exits as before. A remote run reports playing=false, keeps the finished song available for labeling, and awaits load/stop. Stop reports song=null and position_s=0; label is refused until a song is installed again.

### Verification

Temporary WAVs, fake Paho clients, and fake streams cover parser errors, worker thread identity, replacement/current gains, missing/corrupt/mismatched stems, preserving playback on failure, stale-job cancellation, successful/failed rate changes, array release, callback restrictions, EOF, idle/headless operation, status errors, and labels after replacement. No live broker or physical audio output is exercised by these tests.

At the remote-playback stage, `.\.venv\Scripts\python.exe -m pytest -v` passed **339 tests in 7.07s**. Hash checks confirmed every project data file and server/model.py, server/features.py, server/presets.py, and server/training.py were unchanged; no ESP32 files were edited.


## 20. HTTP library service and preparation jobs

File: server/library_service.py. It imports only Python's standard library and paho-mqtt. Its feature analysis runs the existing scripts/compute_features.py as a child process, using the same Python interpreter as the service. That child owns the NumPy/SciPy/soundfile work; no numerical/model implementation was copied or changed.

### Starting and uploading

Start Mosquitto separately, then run this in the project's Python environment:

```powershell
.\.venv\Scripts\python.exe server/library_service.py --broker localhost
```

The HTTP listener binds 0.0.0.0:8000 and serves web/ as its document root. This task does not build a website or create web/index.html; until that folder has content, its URL returns 404. The HTTP server runs in a thread, Paho uses loop_start with callback API v2/reconnect, and each accepted preparation runs in a separate worker thread.

The default Demucs executable is ~/demucs-env/Scripts/demucs.exe, expanded to your home directory. Override it with --demucs and a quoted path if your separate Demucs environment lives elsewhere. The service's own Python environment still needs the existing feature-extraction dependencies.

Example upload after ejecting the player (replace the local example path with your own MP3):

```powershell
curl.exe --data-binary '@C:/Music/My Song.mp3' 'http://localhost:8000/upload?name=My%20Song.mp3'
```

The request body is the file itself, without a multipart wrapper. curl supplies Content-Length. The service reads exactly that many bytes in chunks of at most 65,536 bytes directly to disk. It returns 202 with {"id":"song06"} after saving the upload/title and launching background preparation, without waiting for Demucs or features. The actual next ID depends on your existing files.

| Response | Meaning |
| --- | --- |
| 202 | Raw upload accepted; watch MQTT progress to learn when preparation finishes. |
| 409 | A job is already running or the last valid player/status has any non-null song. |
| 413 | Content-Length exceeds 100 * 1024 * 1024 bytes (the configured 100 MB limit). |
| 400 | Missing/invalid MP3 name or length, empty/truncated body, duplicate/ambiguous framing headers, or multipart data. |
| 500 | A filesystem/server failure prevented accepting the upload. |

A loaded song still blocks uploads even if playing=false after EOF. Send player/cmd stop and wait for player/status song=null. Malformed status never clears the last valid guard. Until a status has been received, the initial remembered song is null; this service uses the last message, not a separate player handshake.

### Pure helpers and runtime files

sanitize_name strips Windows/slash path prefixes and requires a .mp3 suffix, case-insensitively. The original filename is used only for a title; audio is always saved under a generated ID. allocate_song_id examines names from songs_raw and stems/htdemucs, finds the highest existing numeric song ID, and adds one with at least two digits: song09 -> song10, song99 -> song100. check_upload checks the job/player guards, MP3 name, and byte limit without accessing files. stderr_percent extracts an integer percentage from tqdm-style stderr text or returns None.

The busy check and ID reservation share one lock, preventing simultaneous HTTP requests from claiming two jobs or the same ID. File creation uses exclusive mode and checks its resolved parent is songs_raw. Static requests stay under web/, including resolved folder links.

| Runtime path | Contents and connection |
| --- | --- |
| songs_raw/songNN.mp3 | Raw uploaded original, saved only when the service is actually used. MP3s are already ignored by .gitignore. |
| data/library.json | ID-to-title mapping, such as {"song06":"My Song"}. Title is the sanitized filename without its extension. Saved atomically; malformed existing JSON is not overwritten. |
| stems/htdemucs/songNN/ | Demucs output containing the four WAVs used by the player and analyzer. |
| data/song_features.json | Existing feature-cache format, updated by the existing feature script for just this song. |

Implementation/testing created no actual project uploads or title/cache records. Tests direct all runtime writes to temporary roots. Firmware, model code/artifacts, and existing project data remain unchanged.

### Preparation, progress, and cancellation

From the project root, the worker runs these argument lists without a shell:

```text
<demucs executable> -n htdemucs -o stems songs_raw/songNN.mp3
<service Python> scripts/compute_features.py --song songNN --force
```

Using lists rather than shell command strings keeps filenames/paths out of shell interpretation. The feature script validates stem timing, converts to mono, computes the existing six features, and atomically merges the result. --force ensures this newly separated song is analyzed. Standard output is discarded and standard error is drained continuously, preventing a full pipe from deadlocking a child.

library/progress sends small JSON messages at QoS 1, retain=false:

```json
{"id":"song06","stage":"uploading","percent":0}
{"id":"song06","stage":"separating","percent":25}
{"id":"song06","stage":"analyzing","percent":0}
{"id":"song06","stage":"ready","percent":100}
```

Stages are uploading, separating, analyzing, ready, error, or cancelled. Upload percent measures received bytes. Separation uses Demucs stderr percentages when present; it remains zero if none appear. Analysis reports zero until ready. Errors add an error string. Demucs exit failures, missing executables, incomplete outputs, and analyzer failures cannot leave the job permanently busy.

Publishing anything to library/cancel sets the active job's cancellation event and kills the current child process, including analysis if that stage has started. Cancellation during upload interrupts the upload connection. The worker/request thread owns cleanup and final status. Before recursively deleting incomplete stems, it verifies the resolved folder is directly under stems/htdemucs; it never recursively deletes the raw collection or another song. Fully received originals/titles are retained after a separation failure/cancel, while truncated raw uploads are removed. An analyzer that wrote a feature entry just before cancellation may leave that unused entry; without its stem folder it does not appear ready.

A final-state lock resolves cancellation/completion races. The job slot remains occupied until cleanup and the library refresh finish. Ctrl+C stops new uploads and cancels active work before the HTTP/MQTT resources close. Only one service process should own this port/library at a time.

### Retained lists and the bridge connection

At startup and after every accepted job ends (ready, error, or cancelled), scan_library checks each stems/htdemucs folder. A folder appears only if all four WAV files exist and its ID has an entry in song_features.json. Titles come from library.json, falling back to the ID for older prepared songs. The service publishes the cached list when MQTT connects/reconnects, and refreshed lists after jobs, at QoS 1 with retain=true:

```json
[{"id":"song06","title":"My Song","ready":true}]
```

This implements the newer AGENTS.md ready-boolean contract. It does not emit the older not_prepared/preparing/ready state objects; in-progress jobs are reported on library/progress. There is no library/prepare handler in this service because the HTTP upload already starts preparation.

The bridge keeps its own feature cache in memory. After preparing new songs, use the existing model/retrain reload request (or restart the bridge) so it sees newly saved features. The service does not fit a model or change feedback/training data. Without a refreshed bridge cache, its existing missing-feature behavior uses the plain context preset.

### Remote label follows the typed command

player/commands.py also accepts {"cmd":"label"}. PlayerMQTT validates/enqueues it, PlaybackController.poll calls an on_label hook in the main thread, and stem_player's hook calls the same handle_command("label", ...) used for typed input. It publishes feedback/label with the currently installed song and a full snapshot of target dB gains. Idle/offline cases are refused by the existing publisher, and bridge validation still decides whether a row may be saved. The audio callback and mixing logic are untouched.

### Verification

The library tests cover pure helpers, real loopback HTTP uploads/static serving, exact body saving, error codes, early EOF, title preservation/atomic writes, one-job concurrency, player gating, configured subprocess arguments, asynchronous 202 responses, stderr progress/fallback, subprocess failures, cancellation races/cleanup, retained lists, Paho reconnects, and CLI startup/cleanup. Demucs and the analyzer are simulated in service tests. Existing numerical feature tests still exercise the real feature implementation. New parser/player tests prove the remote label stays queued until the main loop and shares the typed-command path.

Library-service verification: `.\.venv\Scripts\python.exe -m pytest -v` completed with **419 passed in 16.64s** (Python 3.11.15). This includes 71 library cases and four new remote-label cases. Rejected HTTP requests send their JSON response and briefly drain arriving bytes before closing, preserving error responses on Windows without saving a rejected upload. No actual Demucs job, live-broker test, model training, or real project-data update was performed.


### Live eject confirmation: required player process

A live diagnostic on December 4, 2026 found the local MQTT listeners and library service running, but no stem_player.py process. A read-only subscription received no player/status heartbeats. The library service can still publish a retained ready-song list and serve the website in this state, so a visible catalog and a Connected browser indicator do not prove the audio player is available.

The library service is not a process supervisor: it does not start the player. Run the following separately and keep it running alongside the broker/library service:

```powershell
.\.venv\Scripts\python.exe player/stem_player.py --broker localhost
```

Without a positional stem folder, the player starts idle and opens no audio device until a load command succeeds. It subscribes to player/cmd, handles stop in its normal loop, unloads the song, and publishes player/status with song=null, playing=false, position_s=0.0, and the underrun count. Stop is valid while already idle too.

Starting the missing idle player restored live status. Two diagnostic stop commands each produced a new idle status message, observed after 27.2 ms and 24.6 ms. These checks used the actual local broker, excluded earlier heartbeat messages, and loaded no audio. No player source or MQTT contract change was needed for this runtime fault. The website's bounded wait remains a fallback for a missing/disconnected player; it is not needed for normal stop confirmation while the player is running.
