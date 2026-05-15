"""Atomic file writes for prod-profile state.

``state.json`` and ``profile.yaml`` are read and written by multiple
processes (CLI invocations, the MCP server, the GUI) and must never
be observed half-written. POSIX guarantees ``os.replace`` is atomic
when source and destination are on the same filesystem; we rely on
that and ensure the temp file is created in the destination's
directory.

We do **not** call ``fsync`` on the file before rename. Durability
across power loss isn't a meaningful threat for this data — the
worst case is "user re-runs the command", and an fsync per write
is measurably expensive when chained with other IO. Atomic visibility
is the property we need; persistence is best-effort.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def atomic_write_text(path: Path, content: str, *, mode: int = 0o600) -> None:
    """Write ``content`` to ``path`` atomically with the given mode.

    The temp file is created in ``path.parent`` so the rename stays
    on one filesystem. Mode is applied to the temp file before the
    rename so the destination is never observed with default 0644.
    """
    parent = path.parent
    parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(content)
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except BaseException:
        # Best-effort cleanup if the rename never happened. Swallow
        # exceptions on cleanup itself — the original error is what
        # the caller needs to see.
        try:
            os.unlink(tmp_name)
        except FileNotFoundError:
            pass
        raise
