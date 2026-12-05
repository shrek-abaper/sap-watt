"""Local, append-only governance events without source or credential payloads."""
from __future__ import annotations

import json
import os
import stat
import uuid
from datetime import datetime, timezone
from pathlib import Path


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def new_run_id() -> str:
    return uuid.uuid4().hex


def append_change_set_event(path, *, run_id, plan_sha256, event, target,
                            operation_id=None, stage=None, status=None,
                            error_code=None, transports=None):
    """Append one bounded change-set event; callers never pass full evidence."""
    if not path:
        return
    record = {
        "schema_version": 1,
        "timestamp": utc_now(),
        "run_id": run_id,
        "plan_sha256": plan_sha256,
        "event": event,
        "target": {key: target.get(key) for key in (
            "profile", "environment", "client", "fingerprint")},
    }
    for key, value in (("operation_id", operation_id), ("stage", stage),
                      ("status", status), ("error_code", error_code)):
        if value is not None:
            record[key] = value
    if transports is not None:
        record["transports"] = sorted(transports)
    raw = (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    if len(raw) > 16384:
        raise ValueError("audit event exceeds 16 KiB")
    destination = Path(path)
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(destination, flags, 0o600)
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("audit destination is not a regular file")
        with os.fdopen(fd, "ab", closefd=False) as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
    finally:
        os.close(fd)
