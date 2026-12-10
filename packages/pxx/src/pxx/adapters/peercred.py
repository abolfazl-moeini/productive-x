"""Local peer credential checks for Unix sockets (Linux SO_PEERCRED,
macOS LOCAL_PEERCRED via ctypes). Best-effort by platform."""
from __future__ import annotations

import ctypes
import os
import socket
import struct
import sys


def peer_uid(conn: socket.socket) -> int | None:
    try:
        if sys.platform.startswith("linux"):
            creds = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED,
                                    struct.calcsize("iII"))
            _pid, uid, _gid = struct.unpack("iII", creds)
            return int(uid)
        if sys.platform == "darwin":
            # struct xucred { u_int xu_ngroups; uid? ... } — pid is first
            # ucred field on Darwin: pid_t cr_pid; then uid_t cr_uid.
            buf = ctypes.create_string_buffer(72)
            length = ctypes.c_int(ctypes.sizeof(buf))
            libc = ctypes.CDLL(None, use_errno=True)
            local_peercred = 1  # LOCAL_PEERCRED
            rc = libc.getsockopt(conn.fileno(), 0, local_peercred, buf,
                                 ctypes.byref(length))
            if rc != 0:
                return None
            _pid, _uid = struct.unpack_from("iI", buf.raw, 0)
            return int(_uid)
    except (OSError, struct.error, AttributeError):
        return None
    return None


def peer_is_owner(conn: socket.socket) -> bool:
    uid = peer_uid(conn)
    if uid is None:
        # Unsupported platform query: fail closed unless explicitly allowed.
        return os.environ.get("PXX_ALLOW_UNVERIFIED_PEER") == "1"
    return uid == os.getuid()
