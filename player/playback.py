"""Worker loading and main-thread stream control; callbacks only render complete sessions."""

import logging
from pathlib import Path
import queue
import threading

import sounddevice as sd

from player.commands import valid_song_id

LOGGER = logging.getLogger(__name__)
STEMS_ROOT = Path(__file__).resolve().parents[1] / "stems" / "htdemucs"


class _Stream:
    """Keep one stream's identity and callback-owned underrun counter together."""

    def __init__(self, sample_rate):
        """Create metadata before the audio API can invoke this stream's callback."""
        self.sample_rate = sample_rate
        self.stream = None
        self.underruns = 0
        self.closed = False


class _Session:
    """Bundle all audio and progress for one fully loaded song."""

    def __init__(self, player, song, slot):
        """Prepare every field before installing this object as the active session."""
        self.player = player
        self.song = song
        self.slot = slot
        self.done = False
        self.reported = False


class PlaybackController:
    """Serialize commands in the main loop and read WAVs only in one loader worker."""

    def __init__(self, gains, loader, device=None, blocksize=1024, stems_root=STEMS_ROOT):
        """Start idle without opening hardware; loader(folder, gains) returns a renderer."""
        self.gains = gains
        self.loader = loader
        self.device = device
        self.blocksize = blocksize
        self.stems_root = Path(stems_root)
        self.finished = threading.Event()
        self.error = None
        self.status_version = 0
        self.pending = False
        self._active = None
        self._retired_underruns = 0
        self._generation = 0
        self._oneoff = False
        self._closing = False
        self._events = queue.Queue()
        self._jobs = queue.Queue()
        self._worker = threading.Thread(target=self._worker_loop, name="stem-loader", daemon=True)
        self._worker.start()

    def request_initial(self, folder):
        """Queue the optional positional folder, preserving its one-song exit behavior."""
        self._events.put(("initial", Path(folder)))

    def request_command(self, command):
        """Only enqueue from MQTT; do not touch streams, files, or the current song here."""
        self._events.put(("command", dict(command)))

    def report_error(self, message):
        """Bring a parsing/network-thread error back to normal-loop status publishing."""
        self._events.put(("error", str(message)))

    def _set_error(self, message):
        """Record and log a main-thread error while leaving the active session alone."""
        self.error = " ".join(str(message).split())
        self.status_version += 1
        LOGGER.warning("Player error: %s", self.error)

    def _schedule(self, value, remote):
        """Invalidate older loads so a late result cannot undo a newer load or stop."""
        self._generation += 1
        self.pending = True
        self._jobs.put((self._generation, value, remote))

    def _worker_loop(self):
        """Process load jobs serially; keep large arrays out of long-lived loop locals."""
        while True:
            job = self._jobs.get()
            if job is None:
                return
            self._load_in_worker(*job)

    def _load_in_worker(self, generation, value, remote):
        """Validate paths/read all stems, then return a complete renderer to the main loop."""
        if self._closing or generation != self._generation:
            return
        try:
            if remote:
                root = self.stems_root.resolve()
                folder = (root / value).resolve()
                if folder.parent != root:
                    raise ValueError("song path escapes stems/htdemucs")
            else:
                folder = value.resolve()
            if not folder.is_dir():
                raise ValueError(f"song folder does not exist: {folder.name}")
            player = self.loader(folder, self.gains)
            if not self._closing and generation == self._generation:
                self._events.put(("loaded", generation, player, folder.name, remote))
        except Exception as error:
            # Store text only: exception tracebacks could retain partly loaded arrays.
            self._events.put(("load_error", generation, str(error), remote))

    def _render(self, slot, outdata, frames, time_info, status):
        """Read one session reference; never wait, print, queue, read files, or publish."""
        if status.output_underflow:
            slot.underruns += 1
        session = self._active
        if session is None or session.slot is not slot or session.done:
            outdata.fill(0)
            return
        try:
            session.player.callback(outdata, frames, time_info, status)
        except (sd.CallbackStop, sd.CallbackAbort):
            session.done = True  # A plain flag; the main loop closes/drains the stream.
        except Exception as error:
            session.player.error = error
            session.done = True
            outdata.fill(0)

    def _open_stream(self, sample_rate):
        """Start a silent candidate stream before committing a rate change or initial load."""
        slot = _Stream(sample_rate)
        try:
            slot.stream = sd.OutputStream(
                samplerate=sample_rate, channels=2, dtype="float32", device=self.device,
                blocksize=self.blocksize,
                callback=lambda *args: self._render(slot, *args),
            )
            slot.stream.start()
        except Exception:
            if slot.stream is not None:
                slot.stream.close()
            raise
        return slot

    def _close_stream(self, slot):
        """Drain and close from the main thread, then retain only the final counter."""
        if slot.closed:
            return
        try:
            slot.stream.stop()
        finally:
            try:
                slot.stream.close()
            finally:
                slot.closed = True
                self._retired_underruns += slot.underruns

    def _install(self, player, song, remote):
        """Install a complete session with one assignment after any stream startup succeeds."""
        old = self._active
        if old is not None and not old.slot.closed and old.slot.sample_rate == player.sample_rate:
            slot = old.slot  # Same-rate replacement needs no second device stream.
        else:
            slot = self._open_stream(player.sample_rate)
        player.current = self.gains.snapshot()
        session = _Session(player, song, slot)
        self._active = session  # The audio callback sees either the whole old or new session.
        self._oneoff = not remote
        self.error = None
        self.status_version += 1
        print(f"Loaded {len(player.stems[0]) / player.sample_rate:.2f} seconds at {player.sample_rate} Hz.")
        if old is not None and old.slot is not slot:
            self._close_stream(old.slot)

    def _stop(self, clear_error=True):
        """Invalidate pending loads and release this controller's only active audio reference."""
        self._generation += 1
        self.pending = False
        self._oneoff = False
        old = self._active
        self._active = None
        if clear_error:
            self.error = None
        self.status_version += 1
        if old is not None:
            self._close_stream(old.slot)

    def _completion(self):
        """Handle end-of-song/errors outside audio work; command mode remains available."""
        session = self._active
        if session is None:
            return
        if not session.done and not session.slot.closed and not session.slot.stream.active:
            session.player.error = RuntimeError("audio stream stopped unexpectedly")
            session.done = True
        if not session.done:
            return
        if not session.reported:
            session.reported = True
            self._close_stream(session.slot)
            session.player.finished.set()
            self.status_version += 1
            if session.player.error is not None:
                self._set_error(f"Audio callback failed: {session.player.error}")
                session.player.error = None
            else:
                print("\nSong finished.")
        if self._oneoff and not self.pending:
            self.finished.set()

    def poll(self, on_label=None):
        """Process one event per poll so each error can reach status before later success."""
        try:
            event = self._events.get_nowait()
        except queue.Empty:
            try:
                self._completion()
            except Exception as error:
                self._set_error(error)
            return
        try:
            if event[0] == "initial":
                self._oneoff = True
                self._schedule(event[1], remote=False)
            elif event[0] == "error":
                self._set_error(event[1])
            elif event[0] == "command":
                command = event[1]
                if command.get("cmd") == "label":
                    if on_label is not None:
                        on_label()  # The main loop reuses the typed label handler.
                elif command.get("cmd") == "stop":
                    self._stop()
                elif command.get("cmd") == "load" and valid_song_id(command.get("song")):
                    self._schedule(command["song"], remote=True)
                else:
                    raise ValueError("invalid player command")
            elif event[0] == "loaded" and event[1] == self._generation:
                self.pending = False
                self._install(event[2], event[3], event[4])
            elif event[0] == "load_error" and event[1] == self._generation:
                self.pending = False
                self._set_error(event[2])
                if not event[3] and self._active is None:
                    self.finished.set()
        except Exception as error:
            self.pending = False
            self._set_error(error)
            if self._oneoff and self._active is None:
                self.finished.set()

    def status_snapshot(self):
        """Return coherent metadata without copying audio or acquiring callback locks."""
        session = self._active
        slot = session.slot if session is not None else None
        underruns = self._retired_underruns + (slot.underruns if slot is not None and not slot.closed else 0)
        snapshot = {
            "song": session.song if session is not None else None,
            "playing": bool(session is not None and not session.done and not slot.closed),
            "position_s": float(session.player.position / session.player.sample_rate) if session is not None else 0.0,
            "underruns": underruns,
        }
        if self.error is not None:
            snapshot["error"] = self.error
        return snapshot

    def close(self):
        """Eject audio and invalidate worker results before shutting down outside callbacks."""
        self._closing = True
        try:
            self._stop(clear_error=False)
        finally:
            self.finished.set()
            self._jobs.put(None)
            self._worker.join(timeout=1.0)
            while True:
                try:
                    self._events.get_nowait()
                except queue.Empty:
                    break
