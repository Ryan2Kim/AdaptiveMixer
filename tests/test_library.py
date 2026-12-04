"""Test library helpers, HTTP uploads, and preparation with temporary files and fake processes."""

import ast
from email.message import Message
import http.client
import io
import json
from pathlib import Path
import socket
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from server import library_service as library


@pytest.mark.parametrize("name,expected", [
    ("My Song.mp3", "My Song.mp3"), ("../Song.mp3", "Song.mp3"),
    ("/outside/Track.MP3", "Track.MP3"), (r"C:\fakepath\Track.mp3", "Track.mp3"),
    (r"..\..\Track.mp3", "Track.mp3"), ("音楽.mp3", "音楽.mp3"),
])
def test_sanitize_name(name, expected):
    """Strip client paths while keeping a readable MP3 filename for the title."""
    assert library.sanitize_name(name) == expected


@pytest.mark.parametrize("name", [None, 12, "", "song.wav", "song.mp3.exe", ".mp3", "folder/", "x\x00.mp3", "x\n.mp3", "song.mp3:other"])
def test_invalid_name(name):
    """Reject missing names, wrong extensions, and invalid filename characters."""
    with pytest.raises(library.UploadError) as error:
        library.sanitize_name(name)
    assert error.value.status == 400


@pytest.mark.parametrize("raw,stems,expected", [
    ([], [], "song01"), (["song02.mp3"], ["song09"], "song10"),
    (["song99.mp3"], [], "song100"), (["SONG007.MP3"], ["song03"], "song08"),
    (["song01.mp3", "song03.mp3", "readme"], ["song02", "song55.tmp"], "song04"),
])
def test_id_allocation(raw, stems, expected):
    """Skip gaps and choose above the highest ID in either input, with at least two digits."""
    assert library.allocate_song_id(raw, stems) == expected


@pytest.mark.parametrize("size", ["1", str(library.MAX_UPLOAD_BYTES), "00012"])
def test_valid_upload_checks(size):
    """Accept raw bodies within the limit while idle and return an integer byte count."""
    assert library.check_upload("../Track.mp3", size, False, None) == ("Track.mp3", int(size))


@pytest.mark.parametrize("size,status", [
    (None, 400), ("", 400), ("-1", 400), ("1.5", 400), ("+1", 400),
    (" 12", 400), ("0", 400), ("١", 400),
    (str(library.MAX_UPLOAD_BYTES + 1), 413), ("9" * 5000, 413),
])
def test_invalid_upload_lengths(size, status):
    """Reject missing/invalid lengths and oversized bodies before reading any audio."""
    with pytest.raises(library.UploadError) as error:
        library.check_upload("Track.mp3", size, False, None)
    assert error.value.status == status


@pytest.mark.parametrize("busy,song", [(True, None), (False, "song01"), (True, "song01"), (False, "")])
def test_upload_conflicts(busy, song):
    """A running job or any non-null last song blocks uploads, independent of playing flags."""
    with pytest.raises(library.UploadError) as error:
        library.check_upload("Track.mp3", "10", busy, song)
    assert error.value.status == 409


@pytest.mark.parametrize("text,expected", [("no progress", None), (" 0%|", 0), ("72.9%|", 72), ("100%", 100), ("120%", 100)])
def test_stderr_percent(text, expected):
    """Understand typical tqdm percentage text while tolerating non-progress log lines."""
    assert library.stderr_percent(text) == expected


def write_ready(root, song, features=True):
    """Create placeholder stem files and an optional feature entry in a temporary library."""
    folder = root / "stems" / "htdemucs" / song
    folder.mkdir(parents=True, exist_ok=True)
    for name in library.STEM_NAMES:
        (folder / name).write_bytes(b"fake WAV for path/list tests")
    if features:
        path = root / "data" / "song_features.json"
        cache = library.read_object(path)
        cache[song] = {"tempo_bpm": 120}
        library.write_object(path, cache)
    return folder


@pytest.fixture
def service(tmp_path):
    """Keep all writes in a temporary root and replace broker communication with a mock."""
    client = Mock()
    client.publish.return_value = SimpleNamespace(rc=library.mqtt.MQTT_ERR_SUCCESS)
    client.subscribe.return_value = (library.mqtt.MQTT_ERR_SUCCESS, 1)
    client.loop_start.return_value = library.mqtt.MQTT_ERR_SUCCESS
    result = library.LibraryService(client=client, root=tmp_path, demucs="demucs-test.exe")
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "index.html").write_text("<h1>Mixer</h1>")
    try:
        yield result
    finally:
        job = result.job
        result.cancel()
        if job is not None and job.worker is None:
            result.finish_job(job, "cancelled")
        result.close()


def wait_for(predicate):
    """Wait briefly for asynchronous worker activity with a bounded failure timeout."""
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.001)
    pytest.fail("timed out waiting for library worker")


def messages(service, topic):
    """Decode publications on one topic from the fake MQTT client."""
    return [json.loads(item.args[1]) for item in service.client.publish.call_args_list if item.args[0] == topic]


@pytest.fixture
def http_server(service):
    """Run a real threaded HTTP listener on a temporary loopback port, without port 8000 conflicts."""
    server = library.create_http_server(service, host="127.0.0.1", port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        service.cancel()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def post(server, target="/upload?name=Track.mp3", body=b"raw mp3", headers=None, end_early=False):
    """Send exact headers/body bytes, allowing tests of missing lengths or an early EOF."""
    connection = http.client.HTTPConnection(*server.server_address, timeout=3)
    try:
        connection.putrequest("POST", target)
        for key, value in (headers if headers is not None else [("Content-Length", str(len(body)))]):
            connection.putheader(key, value)
        connection.endheaders(body)
        if end_early:
            connection.sock.shutdown(socket.SHUT_WR)
        response = connection.getresponse()
        return response.status, json.loads(response.read())
    finally:
        connection.close()


class FakeProcess:
    """Simulate stderr, exit status, and kill without launching Demucs or numeric code."""

    def __init__(self, stderr="", code=0, blocked=False):
        """Optionally hold stderr open until a test releases or cancels the process."""
        self.code = code
        self.returncode = None
        self.killed = False
        self.release = threading.Event()
        self.stderr = self if blocked else io.StringIO(stderr)
        if not blocked:
            self.release.set()

    def __enter__(self):
        """Behave like the context manager used for a subprocess stderr pipe."""
        return self

    def __exit__(self, *args):
        """Leave the fake stream without swallowing exceptions."""
        return False

    def __iter__(self):
        """Supply one progress update, then simulate a long separation job."""
        yield " 25%| separating\n"
        if not self.release.wait(timeout=3):
            raise RuntimeError("fake process was not released")

    def poll(self):
        """Report a running process until wait or kill marks it finished."""
        return self.returncode

    def wait(self):
        """Record the configured exit code when the worker reaps this process."""
        if self.returncode is None:
            self.returncode = self.code
        return self.returncode

    def kill(self):
        """Unblock stderr and expose a failed exit code, just as terminating a child would."""
        self.killed = True
        self.returncode = -9
        self.release.set()


def fake_pipeline(service, monkeypatch, blocked=False, code=0, stderr="50%| separating\n"):
    """Replace both child processes; fake their outputs only in the temporary root."""
    processes = []
    arguments = []

    def launch(command, **kwargs):
        """Create fake stem output for Demucs and a feature record for the analyzer."""
        assert kwargs["cwd"] == service.root
        assert kwargs["stderr"] == library.subprocess.PIPE
        assert kwargs["stdout"] == library.subprocess.DEVNULL
        arguments.append(command)
        song = service.job.song_id
        separating = command[0] == service.demucs
        write_ready(service.root, song, features=not separating)
        process = FakeProcess(stderr=stderr, code=code if separating else 0, blocked=blocked and separating)
        processes.append(process)
        return process

    monkeypatch.setattr(library.subprocess, "Popen", launch)
    return processes, arguments


def test_json_objects_and_scan_require_all_stems_and_features(service):
    """Only complete prepared songs appear, using saved titles or the folder ID as fallback."""
    root = service.root
    assert library.read_object(root / "missing.json") == {}
    assert library.scan_library(root) == []
    write_ready(root, "song01")
    write_ready(root, "song02", features=False)
    write_ready(root, "song03")
    (root / "stems" / "htdemucs" / "song03" / "other.wav").unlink()
    library.write_object(root / "data" / "library.json", {"song01": "My Song"})
    service.refresh_library()
    assert messages(service, "library/list")[-1] == [{"id": "song01", "title": "My Song", "ready": True}]
    publication = service.client.publish.call_args
    assert publication.kwargs == {"qos": 1, "retain": True}


@pytest.mark.parametrize("text", ["{broken", "[]"])
def test_bad_title_json_is_not_overwritten(service, text):
    """An invalid existing title file must not be silently replaced by an upload."""
    path = service.root / "data" / "library.json"
    path.parent.mkdir()
    path.write_text(text)
    job = service.reserve_upload("Title.mp3", "3")
    with pytest.raises(ValueError):
        service.receive_upload(job, io.BytesIO(b"mp3"))
    service.finish_job(job, "error", "bad library JSON")
    assert path.read_text() == text
    assert not (service.raw_root / f"{job.song_id}.mp3").exists()


def test_atomic_json_write_failure_preserves_original(service, monkeypatch):
    """A failed atomic replacement leaves the previous mapping intact and removes its temporary file."""
    path = service.root / "data" / "library.json"
    library.write_object(path, {"song01": "old"})
    monkeypatch.setattr(Path, "replace", Mock(side_effect=OSError("replace failed")))
    with pytest.raises(OSError):
        library.write_object(path, {"song01": "new"})
    assert library.read_object(path) == {"song01": "old"}
    assert list(path.parent.glob("*.tmp")) == []


def test_raw_upload_returns_202_before_demucs_finishes(service, http_server, monkeypatch):
    """Stream raw bytes to the allocated path, respond promptly, then finish both background stages."""
    processes, arguments = fake_pipeline(service, monkeypatch, blocked=True)
    payload = b"ID3" + b"audio" * 20000
    status, response = post(http_server, "/upload?name=..%2FMy%20Song.mp3", payload)
    assert status == 202 and response == {"id": "song01"}
    wait_for(lambda: processes and service.job.process is not None)
    job = service.job
    assert not job.done.is_set()
    assert (service.raw_root / "song01.mp3").read_bytes() == payload
    assert library.read_object(service.root / "data" / "library.json") == {"song01": "My Song"}
    assert not (service.root / "My Song.mp3").exists()
    assert post(http_server)[0] == 409
    processes[0].release.set()
    assert job.done.wait(timeout=3)
    assert service.job is None
    assert arguments[0] == [service.demucs, "-n", "htdemucs", "-o", "stems", "songs_raw/song01.mp3"]
    assert arguments[1] == [library.sys.executable, str(service.root / "scripts" / "compute_features.py"), "--song", "song01", "--force"]
    stages = messages(service, "library/progress")
    assert {item["stage"] for item in stages} == {"uploading", "separating", "analyzing", "ready"}
    assert any(item["stage"] == "separating" and item["percent"] == 25 for item in stages)
    assert stages[-1] == {"id": "song01", "stage": "ready", "percent": 100}
    assert messages(service, "library/list")[-1] == [{"id": "song01", "title": "My Song", "ready": True}]


def test_cancel_kills_job_and_removes_only_its_partial_stems(service, http_server, monkeypatch):
    """Cancellation kills Demucs, deletes its output, retains the uploaded original, and republishes the list."""
    write_ready(service.root, "song02")
    processes, arguments = fake_pipeline(service, monkeypatch, blocked=True)
    assert post(http_server)[1] == {"id": "song03"}
    wait_for(lambda: processes and service.job.process is not None)
    job = service.job
    library.on_message(service.client, service, SimpleNamespace(topic="library/cancel", payload=b""))
    assert job.done.wait(timeout=3)
    assert processes[0].killed
    assert len(arguments) == 1
    assert not (service.stems_root / "song03").exists()
    assert (service.stems_root / "song02" / "other.wav").exists()
    assert (service.raw_root / "song03.mp3").exists()
    assert messages(service, "library/progress")[-1]["stage"] == "cancelled"
    assert [item["id"] for item in messages(service, "library/list")[-1]] == ["song02"]
    assert service.job is None


@pytest.mark.parametrize("stderr", ["no percentages here\n", "50%| separating\n"])
def test_demucs_failure_reports_error_and_releases_slot(service, http_server, monkeypatch, stderr):
    """A failed child reports an error, removes partial stems, and allows another upload."""
    fake_pipeline(service, monkeypatch, code=2, stderr=stderr)
    assert post(http_server)[0] == 202
    wait_for(lambda: service.job is None)
    final = messages(service, "library/progress")[-1]
    assert final["stage"] == "error" and "exited 2" in final["error"]
    assert not (service.stems_root / "song01").exists()
    assert messages(service, "library/list")[-1] == []
    if "%" not in stderr:
        assert all(item["percent"] == 0 for item in messages(service, "library/progress") if item["stage"] == "separating")


def test_missing_demucs_is_a_background_error(service, http_server, monkeypatch):
    """A missing configured executable cannot crash the HTTP service or leave it permanently busy."""
    monkeypatch.setattr(library.subprocess, "Popen", Mock(side_effect=FileNotFoundError("Demucs not installed")))
    assert post(http_server)[0] == 202
    wait_for(lambda: service.job is None)
    assert "Demucs not installed" in messages(service, "library/progress")[-1]["error"]
    assert messages(service, "library/list")[-1] == []


@pytest.mark.parametrize("target,headers,status", [
    ("/missing", [("Content-Length", "1")], 404),
    ("/upload", [("Content-Length", "1")], 400),
    ("/upload?name=x.wav", [("Content-Length", "1")], 400),
    ("/upload?name=x.mp3", [], 400),
    ("/upload?name=x.mp3", [("Content-Length", "abc")], 400),
    ("/upload?name=x.mp3", [("Content-Length", str(library.MAX_UPLOAD_BYTES + 1))], 413),
    ("/upload?name=x.mp3&name=y.mp3", [("Content-Length", "1")], 400),
    ("/upload?name=x.mp3", [("Content-Length", "1"), ("Content-Type", "multipart/form-data")], 400),
])
def test_http_upload_errors_before_saving(service, http_server, target, headers, status):
    """Reject bad requests before creating raw files or changing library data."""
    response_status, payload = post(http_server, target, body=b"x", headers=headers)
    assert response_status == status
    assert isinstance(payload["error"], str)
    assert service.job is None
    assert not service.raw_root.exists()


def test_short_http_body_is_rejected_and_removed(service, http_server):
    """An early EOF must not feed a truncated MP3 into Demucs."""
    status, payload = post(http_server, body=b"abc", headers=[("Content-Length", "10")], end_early=True)
    assert status == 400 and "Content-Length" in payload["error"]
    assert service.job is None
    assert list(service.raw_root.glob("*.mp3")) == []


def test_status_blocks_loaded_player_until_null_and_ignores_malformed(service, http_server, monkeypatch):
    """Even playing=false blocks while song is non-null; malformed status cannot clear that guard."""
    for payload in (b'{"song":"song01","playing":false}', b"{", b"{}", b'{"song":42}'):
        library.on_message(service.client, service, SimpleNamespace(topic="player/status", payload=payload))
        assert post(http_server)[0] == 409
        assert service.player_song == "song01"
    library.on_message(service.client, service, SimpleNamespace(topic="player/status", payload=b'{"song":null}'))
    fake_pipeline(service, monkeypatch)
    assert post(http_server)[0] == 202
    wait_for(lambda: service.job is None)


def test_static_files_are_served_only_from_web(service, http_server):
    """GET uses web/ as its document root and cannot expose a sibling project file."""
    (service.root / "private.txt").write_text("private")
    connection = http.client.HTTPConnection(*http_server.server_address, timeout=3)
    try:
        connection.request("GET", "/")
        response = connection.getresponse()
        assert response.status == 200 and b"Mixer" in response.read()
        connection.request("GET", "/../private.txt")
        response = connection.getresponse()
        assert response.status == 404
        response.read()
    finally:
        connection.close()


def test_simultaneous_uploads_reserve_only_one_job(service):
    """The busy check and ID reservation must be atomic across HTTP request threads."""
    barrier = threading.Barrier(2)
    outcomes = []

    def reserve():
        """Attempt the same upload at the same instant as a second request."""
        barrier.wait(timeout=2)
        try:
            outcomes.append(service.reserve_upload("Song.mp3", "3"))
        except library.UploadError as error:
            outcomes.append(error.status)

    workers = [threading.Thread(target=reserve) for _ in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=2)
        assert not worker.is_alive()
    assert outcomes.count(409) == 1
    assert sum(isinstance(item, library._Job) for item in outcomes) == 1


def test_cancel_during_process_creation_is_not_lost(service, monkeypatch):
    """A cancellation between Popen and assigning job.process must still kill that child."""
    job = service.reserve_upload("Song.mp3", "3")
    process = FakeProcess()

    def launch(*args, **kwargs):
        """Deliver cancellation just before the new process becomes visible to Paho."""
        service.cancel()
        return process

    monkeypatch.setattr(library.subprocess, "Popen", launch)
    with pytest.raises(library.Cancelled):
        service._run_process(job, [service.demucs])
    assert process.killed
    assert job.process is None


def test_paho_v2_reconnect_subscriptions_and_ready_list(service, monkeypatch):
    """Subscribe in each on_connect and reassert the cached retained list after reconnecting."""
    client = service.client
    monkeypatch.setattr(library.mqtt, "Client", Mock(return_value=client))
    assert library.create_client(service) is client
    library.mqtt.Client.assert_called_once_with(callback_api_version=library.mqtt.CallbackAPIVersion.VERSION2,
                                               reconnect_on_failure=True, userdata=service)
    service.ready = [{"id": "song01", "title": "Song", "ready": True}]
    for _ in range(2):
        library.on_connect(client, service, None, SimpleNamespace(is_failure=False), None)
    assert client.subscribe.call_args_list == [call("player/status", qos=1), call("library/cancel", qos=1)] * 2
    assert messages(service, "library/list") == [service.ready, service.ready]
    assert client.publish.call_args.kwargs["retain"] is True
    library.on_message(client, service, SimpleNamespace(topic="library/cancel", payload=b""))


def test_listener_defaults_and_only_allowed_imports(service, monkeypatch):
    """Default binding is the requested address/port and this service imports no audio/model packages."""
    factory = Mock()
    monkeypatch.setattr(library, "ThreadingHTTPServer", factory)
    library.create_http_server(service)
    assert factory.call_args.args[0] == ("0.0.0.0", 8000)
    source = ast.parse(Path(library.__file__).read_text())
    modules = {node.names[0].name.split(".")[0] if isinstance(node, ast.Import) else node.module.split(".")[0]
               for node in ast.walk(source) if isinstance(node, (ast.Import, ast.ImportFrom))}
    assert modules <= set(library.sys.stdlib_module_names) | {"paho"}

@pytest.mark.parametrize("headers", [
    [("Content-Length", "1"), ("Transfer-Encoding", "chunked")],
    [("Content-Length", "1"), ("Content-Length", "1")],
])
def test_ambiguous_body_headers_are_rejected_directly(service, headers):
    """Test invalid HTTP framing directly without sending ambiguous requests through Windows networking."""
    handler = object.__new__(library.LibraryHandler)
    handler.service = service
    handler.path = "/upload?name=x.mp3"
    handler.headers = Message()
    for key, value in headers:
        handler.headers[key] = value
    handler.reply_json = Mock()
    handler.do_POST()
    assert handler.reply_json.call_args.args[0] == 400
    assert service.job is None
    assert not service.raw_root.exists()


def test_cancellation_before_final_commit_wins_over_ready(service):
    """The final-state lock closes the race between the last feature check and completion."""
    job = service.reserve_upload("Song.mp3", "3")
    folder = write_ready(service.root, job.song_id)
    job.cancelled.set()
    service.finish_job(job, "ready")
    assert job.done.is_set() and service.job is None
    assert not folder.exists()
    assert messages(service, "library/progress")[-1]["stage"] == "cancelled"
    assert messages(service, "library/list")[-1] == []


def test_main_configures_http_thread_and_background_mqtt(monkeypatch):
    """Exercise CLI startup/cleanup without using the real library root, broker, or port."""
    service, client, httpd = Mock(), Mock(), Mock()
    client.loop_start.return_value = library.mqtt.MQTT_ERR_SUCCESS
    thread = Mock()
    thread.is_alive.return_value = False
    service_factory = Mock(return_value=service)
    thread_factory = Mock(return_value=thread)
    monkeypatch.setattr(library, "LibraryService", service_factory)
    monkeypatch.setattr(library, "create_client", Mock(return_value=client))
    monkeypatch.setattr(library, "create_http_server", Mock(return_value=httpd))
    monkeypatch.setattr(library.threading, "Thread", thread_factory)
    assert library.main(["--broker", "test-broker", "--demucs", "custom.exe"]) == 0
    service_factory.assert_called_once_with(demucs="custom.exe")
    service.refresh_library.assert_called_once()
    client.connect_async.assert_called_once_with("test-broker", port=1883, keepalive=60)
    thread_factory.assert_called_once_with(target=httpd.serve_forever, name="library-http", daemon=True)
    thread.start.assert_called_once()
    service.close.assert_called_once()
    httpd.server_close.assert_called_once()
    client.disconnect.assert_called_once()
    client.loop_stop.assert_called_once()
