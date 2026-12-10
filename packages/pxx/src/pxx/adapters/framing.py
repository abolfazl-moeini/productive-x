"""Length-prefixed framing shared by Native Messaging hosts and local IPC.

Chrome Native Messaging: 32-bit native-endian length + UTF-8 JSON.
"""
from __future__ import annotations

import json
import struct
from typing import Any, BinaryIO

MAX_FRAME_BYTES = 256 * 1024
_HEADER = struct.Struct("=I")


class FrameError(ValueError):
    pass


def _no_duplicate_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise FrameError(f"duplicate JSON key: {key!r}")
        obj[key] = value
    return obj


def encode_frame(payload: Any) -> bytes:
    if isinstance(payload, (bytes, bytearray)):
        data = bytes(payload)
    else:
        data = json.dumps(payload, separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(data) > MAX_FRAME_BYTES:
        raise FrameError("frame exceeds 256 KiB cap")
    return _HEADER.pack(len(data)) + data


def write_frame(stream: BinaryIO, payload: Any) -> None:
    stream.write(encode_frame(payload))
    stream.flush()


def _read_exactly(stream, count: int) -> bytes:
    chunks = []
    remaining = count
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            raise FrameError("unexpected EOF mid-frame")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def read_frame(stream) -> Any:
    header = _read_exactly(stream, _HEADER.size)
    (length,) = _HEADER.unpack(header)
    if length > MAX_FRAME_BYTES:  # reject before allocating/decoding the body
        raise FrameError("frame exceeds 256 KiB cap")
    body = _read_exactly(stream, length)
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise FrameError("frame is not valid UTF-8") from exc
    try:
        return json.loads(text, object_pairs_hook=_no_duplicate_keys)
    except (json.JSONDecodeError, FrameError) as exc:
        raise FrameError(f"malformed JSON frame: {exc}") from exc


def read_frame_eof_ok(stream) -> Any | None:
    """Return None on clean EOF at a frame boundary, else delegate."""
    first = stream.read(1)
    if not first:
        return None
    rest = _read_exactly(stream, _HEADER.size - 1)
    (length,) = _HEADER.unpack(first + rest)
    if length > MAX_FRAME_BYTES:
        raise FrameError("frame exceeds 256 KiB cap")
    body = _read_exactly(stream, length)
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise FrameError("frame is not valid UTF-8") from exc
    try:
        return json.loads(text, object_pairs_hook=_no_duplicate_keys)
    except (json.JSONDecodeError, FrameError) as exc:
        raise FrameError(f"malformed JSON frame: {exc}") from exc
