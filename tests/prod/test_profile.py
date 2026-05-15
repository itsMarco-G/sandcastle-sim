"""Unit tests for ``sandcastle_sim.prod.profile``."""

from __future__ import annotations

import stat

import pytest

from sandcastle_sim.prod import profile, paths


@pytest.fixture
def prod_home(tmp_path, monkeypatch):
    monkeypatch.setenv("SANDCASTLE_PROD_HOME", str(tmp_path))
    return tmp_path


# -------------------------------------------------------- version parsing


@pytest.mark.parametrize(
    "version,expected",
    [
        ("2025.1", (2025, 1)),
        ("2025.1.4", (2025, 1, 4)),
        ("2025.10.0", (2025, 10, 0)),
        ("2025.10.0b3", (2025, 10, 0)),  # beta suffix collapses to its leading int
        ("0.0.1", (0, 0, 1)),
    ],
)
def test_parse_version(version, expected):
    assert profile.parse_version(version) == expected


def test_parse_version_rejects_garbage():
    with pytest.raises(profile.ProfileError):
        profile.parse_version("nope")


def test_is_supported_version_threshold():
    assert profile.is_supported_version("2025.1") is True
    assert profile.is_supported_version("2025.1.4") is True
    assert profile.is_supported_version("2025.10.0") is True
    assert profile.is_supported_version("2024.12.5") is False
    assert profile.is_supported_version("2025.0.99") is False


def test_assert_supported_version_raises_on_old():
    with pytest.raises(profile.UnsupportedHAVersionError):
        profile.assert_supported_version("2024.5.0")


def test_assert_supported_version_silent_on_ok():
    profile.assert_supported_version("2025.1")
    profile.assert_supported_version("2026.4.2")


# -------------------------------------------------------- Profile dataclass


def test_profile_validates_label():
    with pytest.raises(paths.InvalidLabelError):
        profile.Profile(
            label="Bad Label",
            ha_url="http://x",
            ha_version="2025.1",
            onboarded_at="2026-05-04T12:00:00+00:00",
        )


def test_profile_validates_tls():
    with pytest.raises(profile.ProfileError):
        profile.Profile(
            label="home",
            ha_url="http://x",
            ha_version="2025.1",
            onboarded_at="2026-05-04T12:00:00+00:00",
            tls="hopeful",
        )


def test_profile_validates_verification():
    with pytest.raises(profile.ProfileError):
        profile.Profile(
            label="home",
            ha_url="http://x",
            ha_version="2025.1",
            onboarded_at="2026-05-04T12:00:00+00:00",
            verification="vibes",
        )


# -------------------------------------------------------- save/load roundtrip


def _make(label="home", **overrides):
    base = dict(
        label=label,
        ha_url="http://homeassistant.local:8123",
        ha_version="2026.4.2",
        onboarded_at="2026-05-04T12:00:00+00:00",
        allowlist_hash="abc123",
        tls=profile.TLS_VERIFY,
        forbidden_patterns_extra=["smart_pot_3"],
        verification=profile.VERIF_ROUND_TRIP,
    )
    base.update(overrides)
    return profile.Profile(**base)


def test_save_load_roundtrip(prod_home):
    p = _make()
    profile.save(p)
    loaded = profile.load("home")
    assert loaded == p


def test_save_writes_chmod_600(prod_home):
    profile.save(_make())
    path = paths.profile_yaml_path("home")
    mode = stat.S_IMODE(path.stat().st_mode)
    assert mode == 0o600


def test_load_missing_raises_with_pointer(prod_home):
    with pytest.raises(profile.ProfileError) as exc:
        profile.load("home")
    assert "prod onboard" in str(exc.value)


def test_load_missing_required_key(prod_home):
    paths.ensure_profile_dir("home")
    paths.profile_yaml_path("home").write_text("ha_url: http://x\n")
    with pytest.raises(profile.ProfileError) as exc:
        profile.load("home")
    assert "missing required key" in str(exc.value)


def test_load_top_level_must_be_mapping(prod_home):
    paths.ensure_profile_dir("home")
    paths.profile_yaml_path("home").write_text("- 1\n- 2\n")
    with pytest.raises(profile.ProfileError):
        profile.load("home")


def test_save_is_atomic_no_partial_file(prod_home, monkeypatch):
    """If the rename step fails, no destination file should appear."""
    p = _make()
    paths.ensure_profile_dir(p.label)
    target = paths.profile_yaml_path(p.label)
    assert not target.exists()

    import os
    real_replace = os.replace

    def boom(*a, **kw):
        raise OSError("simulated rename failure")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        profile.save(p)
    assert not target.exists()
    # Temp files cleaned up
    leftovers = list(target.parent.glob(f"{target.name}.*.tmp"))
    assert leftovers == []
    monkeypatch.setattr(os, "replace", real_replace)
