"""Check command parsing without importing audio or MQTT packages."""

import pytest

from player.commands import parse_command, valid_song_id


@pytest.mark.parametrize("song", ["song01", "A_Z-19", "x", "_", "-"])
def test_valid_ids(song):
    """Allow the exact ASCII alphabet used by prepared song folders."""
    assert valid_song_id(song)


@pytest.mark.parametrize("song", ["", "../x", "..", "a/b", "a\\b", "C:x", "a b", "x\n", "é", None, 123])
def test_invalid_ids(song):
    """Reject traversal, whitespace, Unicode, and values that are not strings."""
    assert not valid_song_id(song)


def test_load_and_stop():
    """Return only validated fields needed by the player."""
    assert parse_command(b'{"cmd":"load","song":"song_01-A"}') == {"cmd": "load", "song": "song_01-A"}
    assert parse_command(b'{"cmd":"stop"}') == {"cmd": "stop"}


@pytest.mark.parametrize("payload,problem", [
    (b"{", "JSON"), (b"\xff", "JSON"), (b"", "JSON"),
    (b"[]", "object"), (b"null", "object"),
    (b"{}", "unknown cmd"), (b'{"cmd":"play"}', "unknown cmd"),
    (b'{"cmd":"load"}', "missing song"),
    (b'{"cmd":"load","song":"../x"}', "invalid song id"),
    (b'{"cmd":"load","song":null}', "invalid song id"),
    ("not bytes", "bytes"),
])
def test_invalid_commands(payload, problem):
    """Explain malformed messages with ValueError instead of crashing the network thread."""
    with pytest.raises(ValueError, match=problem):
        parse_command(payload)

def test_label_command():
    """A remote label needs no song argument because the player uses its current song."""
    assert parse_command(b'{"cmd":"label"}') == {"cmd": "label"}
