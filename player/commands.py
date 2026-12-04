"""Validate player commands with the standard library only."""

import json
import re


def valid_song_id(s):
    """Allow only letters, digits, underscores, and hyphens in a song ID."""
    return isinstance(s, str) and re.fullmatch(r"[A-Za-z0-9_-]+", s) is not None


def parse_command(payload: bytes) -> dict:
    """Read a load/stop/label JSON command and return only its validated fields."""
    if not isinstance(payload, bytes):
        raise ValueError("player/cmd payload must be bytes")
    try:
        command = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise ValueError(f"bad player/cmd JSON: {error}") from error
    if not isinstance(command, dict):
        raise ValueError("player/cmd must be a JSON object")
    if command.get("cmd") in ("stop", "label"):
        return {"cmd": command["cmd"]}
    if command.get("cmd") != "load":
        raise ValueError("unknown cmd; expected load, stop, or label")
    if "song" not in command:
        raise ValueError("load command is missing song")
    if not valid_song_id(command["song"]):
        raise ValueError("invalid song id; use only A-Z, a-z, 0-9, underscore, or hyphen")
    return {"cmd": "load", "song": command["song"]}
