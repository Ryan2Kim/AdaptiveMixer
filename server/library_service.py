"""Serve web/ and prepare raw MP3 uploads: python server/library_service.py [--broker localhost]."""

import argparse
from collections import deque
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import ntpath
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from urllib.parse import parse_qs, urlsplit

import paho.mqtt.client as mqtt

LOGGER = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DEMUCS = "~/demucs-env/Scripts/demucs.exe"
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
STEM_NAMES = ("drums.wav", "bass.wav", "vocals.wav", "other.wav")


class UploadError(ValueError):
    """Carry the HTTP status needed for an invalid or conflicting upload."""

    def __init__(self, status, message):
        """Keep a readable error and the corresponding HTTP error code together."""
        super().__init__(message)
        self.status = status


def sanitize_name(name):
    """Keep only the filename from either Windows or slash paths, and require an MP3."""
    if not isinstance(name, str) or any(ord(char) < 32 for char in name):
        raise UploadError(400, "name must be an MP3 filename")
    filename = ntpath.basename(name)
    if not filename or Path(filename).suffix.lower() != ".mp3" or ":" in filename:
        raise UploadError(400, "name must end in .mp3")
    return filename


def allocate_song_id(raw_names, stem_names):
    """Choose an ID above every existing songNN.mp3 file and songNN stem folder."""
    highest = 0
    for names, pattern in ((raw_names, r"song([0-9]+)\.mp3"), (stem_names, r"song([0-9]+)")):
        for name in names:
            match = re.fullmatch(pattern, name, re.IGNORECASE)
            if match:
                highest = max(highest, int(match.group(1)))
    return f"song{highest + 1:02d}"


def check_upload(name, content_length, job_running, song):
    """Validate an upload without I/O, returning the clean filename and body byte count."""
    if job_running or song is not None:
        raise UploadError(409, "stop/unload the player and wait for the current job to finish")
    filename = sanitize_name(name)
    if not isinstance(content_length, str) or re.fullmatch(r"[0-9]+", content_length) is None:
        raise UploadError(400, "a valid Content-Length is required")
    digits = content_length.lstrip("0") or "0"
    if len(digits) > len(str(MAX_UPLOAD_BYTES)) or int(digits) > MAX_UPLOAD_BYTES:
        raise UploadError(413, "upload exceeds 100 MB")
    size = int(digits)
    if size == 0:
        raise UploadError(400, "upload body must not be empty")
    return filename, size


def stderr_percent(text):
    """Extract a Demucs progress percentage, or return None when no percentage is present."""
    match = re.search(r"(?<![\d.])(\d{1,3}(?:\.\d+)?)%", text)
    return min(100, max(0, int(float(match.group(1))))) if match else None


def read_object(path):
    """Read a JSON mapping; missing files start empty, while broken files remain untouched."""
    try:
        with path.open(encoding="utf-8") as file:
            value = json.load(file)
    except FileNotFoundError:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} must contain a JSON object")
    return value


def write_object(path, value):
    """Replace JSON atomically so an interrupted title write does not corrupt the library."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         suffix=".tmp", delete=False) as file:
            temporary = Path(file.name)
            json.dump(value, file, indent=2, ensure_ascii=False, allow_nan=False)
            file.write("\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def scan_library(root):
    """List only folders that have four WAVs and a saved feature entry, with saved titles."""
    features = read_object(root / "data" / "song_features.json")
    titles = read_object(root / "data" / "library.json")
    stems = root / "stems" / "htdemucs"
    if not stems.is_dir():
        return []
    ready = []
    for folder in sorted(stems.iterdir()):
        if (folder.is_dir() and re.fullmatch(r"[A-Za-z0-9_-]+", folder.name)
                and folder.resolve().parent == stems.resolve()
                and folder.name in features
                and all((folder / name).is_file() for name in STEM_NAMES)):
            title = titles.get(folder.name, folder.name)
            ready.append({"id": folder.name, "title": title if isinstance(title, str) else folder.name, "ready": True})
    return ready


class Cancelled(Exception):
    """Distinguish a requested cancellation from an actual preparation failure."""


class _Job:
    """Keep the small amount of shared state for the one accepted upload/job."""

    def __init__(self, song_id, filename, size):
        """Create cancellation/completion signals before any worker starts."""
        self.song_id = song_id
        self.title = Path(filename).stem
        self.size = size
        self.cancelled = threading.Event()
        self.done = threading.Event()
        self.process = None
        self.connection = None
        self.worker = None
        self.raw_created = False
        self.uploaded = False
        self.finishing = False


class LibraryService:
    """Share the busy/player state safely between HTTP, Paho, and the preparation worker."""

    def __init__(self, client=None, root=ROOT, demucs=DEFAULT_DEMUCS):
        """Set paths without creating folders or changing any existing library data."""
        self.client = client
        self.root = Path(root).resolve()
        self.raw_root = self.root / "songs_raw"
        self.stems_root = self.root / "stems" / "htdemucs"
        self.demucs = str(Path(demucs).expanduser())
        self.lock = threading.Lock()
        self.job = None
        self.player_song = None
        self.ready = []
        self.stopping = False

    def publish(self, topic, payload, retain=False):
        """Publish only small JSON metadata, logging an unavailable broker without crashing jobs."""
        if self.client is None:
            return
        try:
            result = self.client.publish(topic, json.dumps(payload, allow_nan=False), qos=1, retain=retain)
            if result.rc != mqtt.MQTT_ERR_SUCCESS:
                LOGGER.warning("Publish request for %s returned %s", topic, result.rc)
        except (OSError, RuntimeError, ValueError) as error:
            LOGGER.warning("Cannot publish %s: %s", topic, error)

    def progress(self, job, stage, percent=0, error=None):
        """Report each stage, adding readable error text only when needed."""
        payload = {"id": job.song_id, "stage": stage, "percent": percent}
        if error is not None:
            payload["error"] = " ".join(str(error).split())[-1000:]
        self.publish("library/progress", payload)

    def publish_list(self):
        """Reassert the cached ready list after connection/reconnection without reading files in Paho."""
        with self.lock:
            ready = list(self.ready)
        self.publish("library/list", ready, retain=True)

    def refresh_library(self):
        """Scan at startup/after each job, then publish a retained ready-only list."""
        try:
            ready = scan_library(self.root)
        except (OSError, ValueError, RecursionError) as error:
            LOGGER.warning("Cannot scan library: %s", error)
            ready = []
        with self.lock:
            self.ready = ready
        self.publish_list()

    def reserve_upload(self, name, length):
        """Check player/job state and reserve an ID under one lock to exclude simultaneous uploads."""
        with self.lock:
            filename, size = check_upload(name, length, self.job is not None or self.stopping, self.player_song)
            raw = [p.name for p in self.raw_root.iterdir()] if self.raw_root.exists() else []
            stems = [p.name for p in self.stems_root.iterdir()] if self.stems_root.exists() else []
            job = _Job(allocate_song_id(raw, stems), filename, size)
            self.job = job
        self.progress(job, "uploading")
        return job

    def receive_upload(self, job, body):
        """Read exactly Content-Length bytes in bounded chunks straight into an exclusively created file."""
        self.raw_root.mkdir(parents=True, exist_ok=True)
        path = self.raw_root / f"{job.song_id}.mp3"
        if path.resolve().parent != self.raw_root.resolve():
            raise ValueError("upload path escapes songs_raw")
        with path.open("xb") as output:
            job.raw_created = True
            remaining = job.size
            last_percent = 0
            while remaining:
                if job.cancelled.is_set():
                    raise Cancelled()
                chunk = body.read(min(65536, remaining))
                if not chunk:
                    raise UploadError(400, "body ended before Content-Length bytes arrived")
                output.write(chunk)
                remaining -= len(chunk)
                percent = (job.size - remaining) * 100 // job.size
                if percent != last_percent:
                    self.progress(job, "uploading", percent)
                    last_percent = percent
        if job.cancelled.is_set():
            raise Cancelled()
        titles_path = self.root / "data" / "library.json"
        titles = read_object(titles_path)
        titles[job.song_id] = job.title
        write_object(titles_path, titles)
        job.uploaded = True

    def start_preparation(self, job):
        """Return immediately after handing Demucs/feature extraction to a daemon worker."""
        job.worker = threading.Thread(target=self._prepare, args=(job,), name="library-job", daemon=True)
        job.worker.start()

    def _run_process(self, job, arguments, separating=False):
        """Read stderr continuously to prevent pipe deadlocks and forward Demucs percentages."""
        if job.cancelled.is_set():
            raise Cancelled()
        process = subprocess.Popen(arguments, cwd=self.root, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
        with self.lock:
            job.process = process
            cancelled = job.cancelled.is_set()
        tail = deque(maxlen=6)
        last_percent = 0
        try:
            if cancelled and process.poll() is None:
                process.kill()
            with process.stderr as lines:
                for line in lines:
                    tail.append(line.strip()[-500:])
                    percent = stderr_percent(line) if separating else None
                    if percent is not None and percent != last_percent and not job.cancelled.is_set():
                        self.progress(job, "separating", percent)
                        last_percent = percent
            return_code = process.wait()
        finally:
            # Cleanup also runs if reading stderr raises, so no subprocess is abandoned.
            if process.poll() is None:
                process.kill()
                process.wait()
            with self.lock:
                job.process = None
        if job.cancelled.is_set():
            raise Cancelled()
        if return_code != 0:
            raise RuntimeError(f"{Path(arguments[0]).name} exited {return_code}: {' '.join(tail)}")

    def _prepare(self, job):
        """Separate, analyze with the existing script, and always finish or clean up this job."""
        stage, error = "ready", None
        try:
            self.progress(job, "separating")
            self._run_process(job, [self.demucs, "-n", "htdemucs", "-o", "stems",
                                    f"songs_raw/{job.song_id}.mp3"], separating=True)
            if job.cancelled.is_set():
                raise Cancelled()
            self.progress(job, "analyzing")
            # A child Python process reuses the exact existing numerical/WAV logic.
            self._run_process(job, [sys.executable, str(self.root / "scripts" / "compute_features.py"),
                                    "--song", job.song_id, "--force"])
            if job.cancelled.is_set():
                raise Cancelled()
            if not any(item["id"] == job.song_id for item in scan_library(self.root)):
                raise ValueError("preparation finished without four stems and a feature entry")
        except Cancelled:
            stage = "cancelled"
        except Exception as failure:
            stage, error = "error", str(failure)
            LOGGER.warning("Preparation failed for %s: %s", job.song_id, failure)
        finally:
            self.finish_job(job, stage, error)

    def finish_job(self, job, stage, error=None):
        """Remove incomplete output, publish final state/list, and only then accept another upload."""
        with self.lock:
            if job.finishing:
                return
            job.finishing = True
            if job.cancelled.is_set():
                stage = "cancelled"
        try:
            if stage != "ready":
                folder = self.stems_root / job.song_id
                # Verify the absolute delete target stays under this job's intended parent.
                if folder.is_symlink():
                    folder.unlink()
                elif folder.exists():
                    if folder.resolve().parent != self.stems_root.resolve():
                        raise ValueError("refusing to delete a stem folder outside stems/htdemucs")
                    shutil.rmtree(folder)
                if job.raw_created and not job.uploaded:
                    (self.raw_root / f"{job.song_id}.mp3").unlink(missing_ok=True)
        except (OSError, ValueError) as cleanup_error:
            LOGGER.warning("Partial output cleanup failed: %s", cleanup_error)
            error = f"{error or stage}; cleanup failed: {cleanup_error}"
        finally:
            self.progress(job, stage, 100 if stage == "ready" else 0, error)
            self.refresh_library()
            with self.lock:
                if self.job is job:
                    self.job = None
            job.done.set()

    def cancel(self):
        """Signal cancellation and kill the active child; the worker owns final deletion/status."""
        with self.lock:
            job = self.job
            if job is None or job.finishing:
                return
            job.cancelled.set()
            process, connection = job.process, job.connection
        if process is not None and process.poll() is None:
            try:
                process.kill()
            except OSError as error:
                LOGGER.warning("Could not kill preparation process: %s", error)
        if connection is not None:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # A client may have finished/closed the upload at the same instant.

    def close(self):
        """Prevent new uploads and cancel/join work before disconnecting MQTT at shutdown."""
        with self.lock:
            self.stopping = True
            job = self.job
        self.cancel()
        if job is not None:
            job.done.wait(timeout=5)

class LibraryHandler(SimpleHTTPRequestHandler):
    """Serve only web/ as static files and accept raw upload bodies on the one POST route."""

    def __init__(self, *args, service, **kwargs):
        """Bind a handler to service state and the web folder, never the project root."""
        self.service = service
        super().__init__(*args, directory=str(service.root / "web"), **kwargs)

    def send_head(self):
        """Keep static symlinks from exposing files outside web/."""
        path = Path(self.translate_path(self.path)).resolve()
        if not path.is_relative_to((self.service.root / "web").resolve()):
            self.send_error(403, "static path is outside web")
            return None
        return super().send_head()

    def reply_json(self, status, payload):
        """Close each upload response so rejected, unread bodies cannot become another request."""
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            self.wfile.write(body)
            self.wfile.flush()
            if status >= 400:
                # Send the response before closing the read side. An arriving rejected
                # body can otherwise reset the connection and hide 400/409/413 on Windows.
                self.connection.shutdown(socket.SHUT_WR)
                self.connection.settimeout(0.05)
                remaining = 65536
                while remaining:
                    chunk = self.rfile.read1(min(8192, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
        except OSError:
            # A client disconnect or the short drain timeout is normal during rejection.
            LOGGER.debug("Upload response connection closed or drain timed out")

    def do_POST(self):
        """Save exactly the declared raw bytes, then return 202 without waiting for preparation."""
        job = None
        try:
            url = urlsplit(self.path)
            if url.path != "/upload":
                self.reply_json(404, {"error": "unknown endpoint"})
                return
            names = parse_qs(url.query, keep_blank_values=True, errors="strict").get("name", [])
            if len(names) != 1:
                raise UploadError(400, "provide one name query parameter")
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or "Transfer-Encoding" in self.headers:
                raise UploadError(400, "provide one Content-Length and a raw body")
            if self.headers.get("Content-Type", "").lower().startswith("multipart/"):
                raise UploadError(400, "send the raw MP3 body, not multipart data")
            job = self.service.reserve_upload(names[0], lengths[0])
            job.connection = self.connection
            self.connection.settimeout(30)  # A stalled upload must not hold the only job forever.
            try:
                self.service.receive_upload(job, self.rfile)
            finally:
                job.connection = None
            self.service.start_preparation(job)
        except (UploadError, Cancelled, OSError, ValueError, RuntimeError, RecursionError) as error:
            cancelled = job is not None and job.cancelled.is_set()
            if job is not None:
                self.service.finish_job(job, "cancelled" if cancelled else "error", None if cancelled else error)
            status = error.status if isinstance(error, UploadError) else 409 if cancelled else 500
            if isinstance(error, ValueError) and not isinstance(error, UploadError):
                status = 400
            self.reply_json(status, {"error": "upload cancelled" if cancelled else str(error)})
            return
        self.reply_json(202, {"id": job.song_id})

    def log_message(self, format, *args):
        """Route ordinary HTTP logs through the same logger as MQTT and jobs."""
        LOGGER.info("HTTP %s", format % args)


def create_http_server(service, host="0.0.0.0", port=8000):
    """Create the requested listener; tests can explicitly select loopback and a free port."""
    return ThreadingHTTPServer((host, port), partial(LibraryHandler, service=service))


def on_connect(client, service, flags, reason_code, properties):
    """Restore subscriptions and retained ready-list publication after each MQTT connection."""
    if reason_code.is_failure:
        LOGGER.warning("Library MQTT connection rejected: %s", reason_code)
        return
    LOGGER.info("Library connected to MQTT: %s", reason_code)
    for topic in ("player/status", "library/cancel"):
        result, _ = client.subscribe(topic, qos=1)
        if result != mqtt.MQTT_ERR_SUCCESS:
            LOGGER.warning("Library subscription failed for %s: %s", topic, result)
    service.publish_list()


def on_message(client, service, message):
    """Remember non-null player songs for upload gating, or signal a job cancellation."""
    try:
        if message.topic == "library/cancel":
            service.cancel()
        elif message.topic == "player/status":
            payload = json.loads(message.payload.decode("utf-8"))
            if not isinstance(payload, dict) or "song" not in payload:
                raise ValueError("player/status must contain song")
            song = payload["song"]
            if song is not None and not isinstance(song, str):
                raise ValueError("player/status song must be a string or null")
            with service.lock:
                service.player_song = song
        else:
            raise ValueError("unexpected topic")
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        LOGGER.warning("Ignored library %s message: %s", message.topic, error)


def on_connect_fail(client, service):
    """Log failed attempts while Paho retries in its background thread."""
    LOGGER.warning("Library MQTT connection failed; automatic reconnect is enabled")


def on_disconnect(client, service, flags, reason_code, properties):
    """Log shutdowns and connection loss using Paho callback API v2."""
    LOGGER.info("Library MQTT disconnected: %s", reason_code)


def create_client(service):
    """Build a reconnecting Paho 2.x client and attach the service as callback userdata."""
    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                         reconnect_on_failure=True, userdata=service)
    client.on_connect = on_connect
    client.on_message = on_message
    client.on_connect_fail = on_connect_fail
    client.on_disconnect = on_disconnect
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.enable_logger(LOGGER)
    service.client = client
    return client


def main(argv=None):
    """Start the static/upload HTTP thread and MQTT loop, cancelling work on Ctrl+C."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--broker", default="localhost", help="MQTT broker host")
    parser.add_argument("--demucs", default=DEFAULT_DEMUCS, help="Demucs executable in its separate environment")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    service = LibraryService(demucs=args.demucs)
    client = httpd = thread = None
    try:
        service.refresh_library()
        client = create_client(service)
        httpd = create_http_server(service)
        client.connect_async(args.broker, port=1883, keepalive=60)
        result = client.loop_start()
        if result != mqtt.MQTT_ERR_SUCCESS:
            raise RuntimeError(f"Cannot start library MQTT loop: {result}")
        thread = threading.Thread(target=httpd.serve_forever, name="library-http", daemon=True)
        thread.start()
        LOGGER.info("Serving web/ and raw POST /upload on http://0.0.0.0:8000")
        while thread.is_alive():
            thread.join(timeout=0.5)
        return 0
    except KeyboardInterrupt:
        return 0
    except (OSError, RuntimeError, ValueError) as error:
        LOGGER.error("Library service failed: %s", error)
        return 1
    finally:
        service.close()
        if thread is not None and thread.is_alive():
            httpd.shutdown()
            thread.join(timeout=2)
        if httpd is not None:
            httpd.server_close()
        if client is not None:
            try:
                client.disconnect()
            finally:
                client.loop_stop()


if __name__ == "__main__":
    raise SystemExit(main())
