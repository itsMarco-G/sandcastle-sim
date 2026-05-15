"""Unit tests for ``sandcastle_sim.prod.state``.

All time-aware functions take an explicit ``now`` so these tests
never touch the wall clock.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from sandcastle_sim.prod import state, paths


@pytest.fixture
def prod_home(tmp_path, monkeypatch):
    monkeypatch.setenv("SANDCASTLE_PROD_HOME", str(tmp_path))
    return tmp_path


T0 = datetime(2026, 5, 4, 12, 0, 0, tzinfo=timezone.utc)


# -------------------------------------------------------- defaults / save / load


def test_default_state_is_locked():
    s = state.State()
    assert s.mode == state.MODE_LOCKED
    assert s.expires_at is None


def test_save_load_roundtrip(prod_home):
    s = state.enter_dev(state.State(), duration=timedelta(minutes=30), now=T0)
    state.save("home", s)
    loaded = state.load("home")
    assert loaded == s


def test_load_missing_returns_default_locked(prod_home):
    s = state.load("home")
    assert s.mode == state.MODE_LOCKED


def test_load_invalid_json_raises(prod_home):
    paths.ensure_profile_dir("home")
    paths.state_path("home").write_text("{not json")
    with pytest.raises(state.StateError):
        state.load("home")


def test_state_validates_mode():
    with pytest.raises(state.StateError):
        state.State(mode="hax")


def test_state_dev_requires_expires_at():
    with pytest.raises(state.StateError):
        state.State(mode=state.MODE_DEV, expires_at=None)


# -------------------------------------------------------- enter_dev


def test_enter_dev_sets_expiry(prod_home):
    s = state.enter_dev(state.State(), duration=timedelta(minutes=30), now=T0)
    assert s.mode == state.MODE_DEV
    assert s.entered_dev_at is not None
    assert s.expires_at is not None
    # Expires at exactly now + duration
    expires = datetime.fromisoformat(s.expires_at)
    assert expires == T0 + timedelta(minutes=30)


def test_enter_dev_rejects_over_ceiling():
    with pytest.raises(state.DevDurationTooLongError):
        state.enter_dev(state.State(), duration=timedelta(hours=5), now=T0)


def test_enter_dev_rejects_zero_or_negative():
    with pytest.raises(ValueError):
        state.enter_dev(state.State(), duration=timedelta(0), now=T0)
    with pytest.raises(ValueError):
        state.enter_dev(state.State(), duration=timedelta(seconds=-1), now=T0)


def test_enter_dev_at_max_duration_ok():
    s = state.enter_dev(state.State(), duration=state.MAX_DEV_DURATION, now=T0)
    assert s.mode == state.MODE_DEV


# -------------------------------------------------------- extend_dev


def test_extend_dev_bumps_expiry():
    s = state.enter_dev(state.State(), duration=timedelta(minutes=30), now=T0)
    s2 = state.extend_dev(s, additional=timedelta(minutes=15), now=T0 + timedelta(minutes=20))
    new_expiry = datetime.fromisoformat(s2.expires_at)
    assert new_expiry == T0 + timedelta(minutes=45)


def test_extend_dev_capped_at_4h_from_entry():
    """Repeated extensions cannot push expiry beyond entered_dev_at + 4h."""
    s = state.enter_dev(state.State(), duration=timedelta(hours=2), now=T0)
    # Try to add another 3h — would push to T0+5h, but ceiling is T0+4h.
    s2 = state.extend_dev(s, additional=timedelta(hours=3), now=T0 + timedelta(hours=1))
    expires = datetime.fromisoformat(s2.expires_at)
    assert expires == T0 + state.MAX_DEV_DURATION


def test_extend_dev_refuses_when_locked():
    with pytest.raises(state.StateError):
        state.extend_dev(state.State(), additional=timedelta(minutes=10), now=T0)


def test_extend_dev_refuses_if_new_expiry_already_past():
    s = state.enter_dev(state.State(), duration=timedelta(hours=1), now=T0)
    # Caller is at T0+5h with a tiny extension; ceiling pulls expiry
    # back to T0+4h, which is still in the past relative to now.
    with pytest.raises(state.StateError):
        state.extend_dev(s, additional=timedelta(seconds=1), now=T0 + timedelta(hours=5))


# -------------------------------------------------------- expire_if_needed


def test_expire_if_needed_locked_passthrough():
    s = state.State()
    s2, transitioned = state.expire_if_needed(s, now=T0)
    assert s2 is s and transitioned is False


def test_expire_if_needed_dev_unexpired_passthrough():
    s = state.enter_dev(state.State(), duration=timedelta(minutes=30), now=T0)
    s2, transitioned = state.expire_if_needed(s, now=T0 + timedelta(minutes=10))
    assert s2 == s and transitioned is False


def test_expire_if_needed_dev_expired_transitions():
    s = state.enter_dev(state.State(), duration=timedelta(minutes=30), now=T0)
    s2, transitioned = state.expire_if_needed(s, now=T0 + timedelta(minutes=31))
    assert s2.mode == state.MODE_LOCKED
    assert transitioned is True
    # Forensic trail: entered_dev_at preserved on the locked state.
    assert s2.entered_dev_at == s.entered_dev_at


def test_expire_if_needed_at_exact_expiry_transitions():
    s = state.enter_dev(state.State(), duration=timedelta(minutes=30), now=T0)
    s2, transitioned = state.expire_if_needed(s, now=T0 + timedelta(minutes=30))
    assert transitioned is True


# -------------------------------------------------------- time_remaining


def test_time_remaining_locked_is_none():
    assert state.time_remaining(state.State(), now=T0) is None


def test_time_remaining_dev():
    s = state.enter_dev(state.State(), duration=timedelta(minutes=30), now=T0)
    remaining = state.time_remaining(s, now=T0 + timedelta(minutes=12))
    assert remaining == timedelta(minutes=18)


def test_time_remaining_past_expiry_is_none():
    s = state.enter_dev(state.State(), duration=timedelta(minutes=30), now=T0)
    assert state.time_remaining(s, now=T0 + timedelta(hours=1)) is None


# -------------------------------------------------------- lock


def test_lock_clears_expiry_keeps_entered():
    s = state.enter_dev(state.State(), duration=timedelta(minutes=30), now=T0)
    s2 = state.lock(s)
    assert s2.mode == state.MODE_LOCKED
    assert s2.expires_at is None
    assert s2.entered_dev_at == s.entered_dev_at
