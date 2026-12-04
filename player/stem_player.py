"""Play a stem folder or start idle for player/cmd: python player/stem_player.py [stem_folder]."""

import argparse
import logging
from pathlib import Path
import sys
import threading

import numpy as np
import sounddevice as sd
import soundfile as sf

# Direct script execution starts in player/, so add the root for shared imports.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from player.mixer import mix_block, smooth_gains, soft_limit
from player.mqtt_control import PlayerMQTT
from player.playback import PlaybackController
from scripts.check_stems import inspect_song
from server.presets import GAIN_KEYS, validate_gains

STEM_NAMES = ("drums", "bass", "vocals", "other")


class GainState:
    """Protect four target dB gains so another thread can safely change them."""

    def __init__(self):
        """Start all stems at 0 dB and create a lock for short updates."""
        self._target = np.zeros(4, dtype=np.float32)
        self._lock = threading.Lock()

    def snapshot(self):
        """Copy a stable target array without waiting for the writers lock."""
        # Writers replace arrays instead of changing the published array in place.
        target = self._target
        return target.copy()

    def set_gain(self, stem, db):
        """Set one named stem in dB, clamping it to the mixer's supported range."""
        if stem not in STEM_NAMES:
            raise ValueError("stem must be drums, bass, vocals, or other")
        db = float(db)
        if not np.isfinite(db):
            raise ValueError("gain must be a finite number")
        index = STEM_NAMES.index(stem)
        with self._lock:
            target = self._target.copy()
            target[index] = np.clip(db, -24.0, 12.0)
            self._target = target

    def reset(self):
        """Restore all four target gains to 0 dB in a single locked update."""
        with self._lock:
            self._target = np.zeros(4, dtype=np.float32)


    def replace_gains(self, payload_dict):
        """Validate and clamp a complete gain dict before swapping all four targets."""
        validated = validate_gains(payload_dict)
        if validated is None:
            raise ValueError("expected four finite numeric dB gains")
        target = np.array([validated[key] for key in GAIN_KEYS], dtype=np.float32)
        with self._lock:
            self._target = target


def load_stems(folder):
    """Load matching, nonempty stereo WAV files as float32 before playback starts."""
    folder = Path(folder)
    metadata, problems = inspect_song(folder)
    for name, info in metadata.items():
        if info.frames == 0:
            problems.append(f"{name}: audio is empty")
    if problems:
        raise ValueError("; ".join(problems))
    blocks = []
    sample_rate = None
    for stem in STEM_NAMES:
        path = Path(folder) / f"{stem}.wav"
        audio, rate = sf.read(str(path), dtype="float32", always_2d=True)
        if audio.shape[1] != 2:
            raise ValueError(f"{path.name}: expected stereo audio (2 channels)")
        if audio.shape[0] == 0:
            raise ValueError(f"{path.name}: audio is empty")
        if blocks and rate != sample_rate:
            raise ValueError(f"{path.name}: sample rate {rate} differs from {sample_rate}")
        if blocks and audio.shape[0] != blocks[0].shape[0]:
            raise ValueError(f"{path.name}: frame count differs from drums.wav")
        blocks.append(audio)
        sample_rate = rate
    return np.stack(blocks), sample_rate

class StemPlayer:
    """Keep playback progress and callback state separate from terminal commands."""

    def __init__(self, stems, sample_rate, gains):
        """Keep the loaded audio in memory and start smoothing from 0 dB."""
        self.stems = stems
        self.sample_rate = sample_rate
        self.gains = gains
        self.position = 0
        self.current = np.zeros(4, dtype=np.float32)
        self.underruns = 0
        self.finished = threading.Event()
        self.error = None

    def callback(self, outdata, frames, time_info, status):
        """Fill one output buffer without printing, reading files, or using input."""
        if status.output_underflow:
            self.underruns += 1
        outdata.fill(0)

        # Mix only real song samples; the final buffer's unused part stays silent.
        try:
            count = min(frames, self.stems.shape[1] - self.position)
            if count > 0:
                ramp, self.current = smooth_gains(
                    self.current, self.gains.snapshot(), count, self.sample_rate
                )
                block = self.stems[:, self.position:self.position + count, :]
                outdata[:count] = soft_limit(mix_block(block, ramp))
                self.position += count
        except Exception as error:
            # Hand errors to the main thread instead of printing from the callback.
            self.error = error
            outdata.fill(0)
            raise sd.CallbackAbort from error

        # The controller catches CallbackStop; its main loop drains the final buffer.
        if self.position >= self.stems.shape[1]:
            raise sd.CallbackStop


def load_player(folder, gains):
    """Construct a fully loaded renderer in the worker, without opening an audio device."""
    stems, sample_rate = load_stems(folder)
    return StemPlayer(stems, sample_rate, gains)


def handle_command(command, gains, publish_label=None):
    """Apply one typed command; return False when the user asks to quit."""
    words = command.lower().split()
    if not words:
        return True
    if words == ["quit"]:
        return False
    if words == ["label"]:
        if publish_label is not None and publish_label():
            print("Label queued; the bridge will validate and save it. Check its log.")
        else:
            print("Label not sent; check the MQTT connection.")
    elif words == ["reset"]:
        gains.reset()
        print("All target gains reset to 0 dB.")
    elif words == ["status"]:
        print(", ".join(
            f"{name}: {db:+.1f} dB" for name, db in zip(STEM_NAMES, gains.snapshot())
        ))
    elif len(words) == 2 and words[0] in STEM_NAMES:
        try:
            gains.set_gain(words[0], float(words[1]))
        except ValueError as error:
            print(f"Invalid gain: {error}")
        else:
            index = STEM_NAMES.index(words[0])
            print(f"{words[0]} target: {gains.snapshot()[index]:+.1f} dB")
    else:
        print("Commands: drums DB, bass DB, vocals DB, other DB, reset, status, label, quit")
    return True


def read_command(finished, on_poll=None):
    """Poll the Windows console so song completion can interrupt a partial command."""
    # input() could block forever after playback ends, so read one key at a time.
    if sys.platform != "win32" or not sys.stdin.isatty():
        # A background/redirected process can still receive MQTT commands without a keyboard.
        while not finished.wait(0.02):
            if on_poll is not None:
                on_poll()
        return None
    import msvcrt

    characters = []
    print("> ", end="", flush=True)
    while not finished.wait(0.02):
        if on_poll is not None:
            on_poll()  # Main-thread status scheduling continues while waiting for keys.
        if not msvcrt.kbhit():
            continue
        key = msvcrt.getwch()
        if key in ("\x00", "\xe0"):
            msvcrt.getwch()  # Discard the second code of an arrow or function key.
        elif key == "\x03":
            raise KeyboardInterrupt
        elif key in ("\x04", "\x1a"):
            print()
            return "quit"
        elif key in ("\r", "\n"):
            print()
            return "".join(characters)
        elif key == "\b":
            if characters:
                characters.pop()
                print("\b \b", end="", flush=True)
        elif key.isprintable():
            characters.append(key)
            print(key, end="", flush=True)
    return None


def main(argv=None):
    """Start idle or play the positional folder, keeping control work in the main loop."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stem_folder", type=Path, nargs="?")
    parser.add_argument("--list-devices", action="store_true", help="list devices and exit")
    parser.add_argument("--device", type=int, help="output device number")
    parser.add_argument("--blocksize", type=int, default=1024)
    parser.add_argument("--broker", default="localhost", help="MQTT broker host")
    args = parser.parse_args(argv)
    if args.blocksize <= 0:
        parser.error("--blocksize must be positive")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    player = None
    connection = None
    try:
        if args.list_devices:
            print(sd.query_devices())
            return 0
        gains = GainState()
        player = PlaybackController(gains, load_player, device=args.device, blocksize=args.blocksize)
        connection = PlayerMQTT(player)
        connection.start(args.broker)
        if args.stem_folder is not None:
            player.request_initial(args.stem_folder)
        else:
            print("Idle: waiting for player/cmd load or stop.")
        print("Commands: drums DB, bass DB, vocals DB, other DB, reset, status, label, quit")

        def label_current_song():
            """Give a queued MQTT label exactly the same behavior as typing label."""
            handle_command("label", gains, publish_label=connection.publish_label)

        def poll():
            """Install worker results, manage streams, and publish status outside audio work."""
            player.poll(on_label=label_current_song)
            connection.tick()

        while not player.finished.is_set():
            poll()
            if player.finished.is_set():
                break
            command = read_command(player.finished, on_poll=poll)
            if command is None or not handle_command(command, gains, publish_label=connection.publish_label):
                break
        return 1 if player.finished.is_set() and player.error is not None else 0
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0
    except (OSError, RuntimeError, ValueError, sd.PortAudioError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    finally:
        try:
            if player is not None:
                player.close()
        finally:
            try:
                if connection is not None:
                    connection.stop()
            finally:
                if player is not None:
                    print(f"Underruns: {player.status_snapshot()['underruns']}")

if __name__ == "__main__":
    raise SystemExit(main())
