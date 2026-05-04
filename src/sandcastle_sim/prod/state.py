"""``state.json`` — mode + dev-window expiry.

The single source of truth for whether the prod profile is currently
in ``locked`` (default) or ``dev`` mode. Every prod command checks
this *before* doing anything else; if dev has expired, the command
transitions the profile back to locked, audit-logs the transition,
and proceeds — so a long-running headless agent cannot outlive its
window.

Concurrency: writes are atomic (temp + rename in the same
directory). Two processes racing produces last-writer-wins on the
file but never a half-written file.

Time: every public function takes an explicit ``now`` so unit tests
can drive time without monkeypatching. Default is
``datetime.now(timezone.utc)``.

We do **not** record a per-day dev budget here yet; ``docs/security.md``
§16 has it as an open review question. Adding it later means a new
field with sensible defaults — no migration drama because we use
``.get()`` for optional fields.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from . import paths
from ._atomic import atomic_write_text


MODE_LOCKED = "locked"
MODE_DEV = "dev"
MODE_VALUES = {MODE_LOCKED, MODE_DEV}

# Hard ceiling on a single dev window. A code constant, not a config
# knob, so it can't be raised without a code change.
MAX_DEV_DURATION = timedelta(hours=4)
DEFAULT_DEV_DURATION = timedelta(minutes=30)


class StateError(ValueError):
    """Raised when ``state.json`` is malformed."""


class DevDurationTooLongError(ValueError):
    """Raised when a dev request exceeds ``MAX_DEV_DURATION``."""


@dataclass
class State:
    mode: str = MODE_LOCKED
    expires_at: Optional[str] = None  # ISO-8601 UTC, only set when mode=dev
    entered_dev_at: Optional[str] = None  # ISO-8601 UTC, set on every dev entry

    def __post_init__(self) -> None:
        if self.mode not in MODE_VALUES:
            raise StateError(f"mode must be one of {sorted(MODE_VALUES)}, got {self.mode!r}")
        if self.mode == MODE_DEV and not self.expires_at:
            raise StateError("dev mode requires expires_at")
        if self.mode == MODE_LOCKED and self.expires_at:
            # Allowed to keep a stale expires_at for forensics, but
            # don't let a brand-new locked state carry one.
            pass

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso(s: str) -> datetime:
    # fromisoformat in 3.10 doesn't accept trailing 'Z'; normalise.
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return datetime.fromisoformat(s)


def _fmt_iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def load(label: str) -> State:
    """Read ``state.json``. Missing file returns a default locked state."""
    path = paths.state_path(label)
    if not path.is_file():
        return State()
    try:
        raw = json.loads(path.read_text() or "{}")
    except json.JSONDecodeError as e:
        raise StateError(f"{path}: invalid JSON: {e}") from e
    if not isinstance(raw, dict):
        raise StateError(f"{path}: expected a JSON object")
    return State(
        mode=raw.get("mode", MODE_LOCKED),
        expires_at=raw.get("expires_at"),
        entered_dev_at=raw.get("entered_dev_at"),
    )


def save(label: str, state: State) -> Path:
    path = paths.state_path(label)
    paths.ensure_profile_dir(label)
    atomic_write_text(path, json.dumps(state.to_dict(), indent=2) + "\n", mode=0o600)
    return path


def enter_dev(state: State, *, duration: timedelta, now: Optional[datetime] = None) -> State:
    """Return a new ``State`` reflecting entry into dev mode for ``duration``.

    Pure: does not touch disk. Caller is responsible for ``save`` and
    for emitting an audit-log entry. Raises ``DevDurationTooLongError``
    if ``duration`` exceeds ``MAX_DEV_DURATION``.
    """
    if duration > MAX_DEV_DURATION:
        raise DevDurationTooLongError(
            f"requested dev duration {duration} exceeds hard ceiling {MAX_DEV_DURATION}"
        )
    if duration <= timedelta(0):
        raise ValueError("duration must be positive")
    now = now or _now_utc()
    expires = now + duration
    return State(
        mode=MODE_DEV,
        expires_at=_fmt_iso(expires),
        entered_dev_at=_fmt_iso(now),
    )


def extend_dev(state: State, *, additional: timedelta, now: Optional[datetime] = None) -> State:
    """Bump ``expires_at`` by ``additional``, capped at ``MAX_DEV_DURATION`` from entry.

    Refuses to extend if not currently in dev mode. The cap is computed
    from ``entered_dev_at``, not from ``now``, so repeated extensions
    cannot indefinitely prolong a single dev session.
    """
    if state.mode != MODE_DEV or not state.expires_at or not state.entered_dev_at:
        raise StateError("cannot extend: not currently in dev mode")
    now = now or _now_utc()
    entered = _parse_iso(state.entered_dev_at)
    current_expiry = _parse_iso(state.expires_at)
    proposed = current_expiry + additional
    ceiling = entered + MAX_DEV_DURATION
    new_expiry = min(proposed, ceiling)
    if new_expiry <= now:
        raise StateError("extend would put expiry in the past; enter dev again instead")
    return State(
        mode=MODE_DEV,
        expires_at=_fmt_iso(new_expiry),
        entered_dev_at=state.entered_dev_at,
    )


def lock(state: State) -> State:
    """Return a locked state. Preserves ``entered_dev_at`` for forensics if set."""
    return State(mode=MODE_LOCKED, expires_at=None, entered_dev_at=state.entered_dev_at)


def expire_if_needed(
    state: State, *, now: Optional[datetime] = None
) -> Tuple[State, bool]:
    """If ``state`` is dev-mode and past expiry, return ``(locked_state, True)``.

    Otherwise return ``(state, False)``. Pure; caller persists and
    audit-logs the transition when the bool is True.
    """
    if state.mode != MODE_DEV or not state.expires_at:
        return state, False
    now = now or _now_utc()
    if now >= _parse_iso(state.expires_at):
        return lock(state), True
    return state, False


def time_remaining(state: State, *, now: Optional[datetime] = None) -> Optional[timedelta]:
    """Time left in the current dev window, or None if not in dev / expired."""
    if state.mode != MODE_DEV or not state.expires_at:
        return None
    now = now or _now_utc()
    remaining = _parse_iso(state.expires_at) - now
    return remaining if remaining > timedelta(0) else None
