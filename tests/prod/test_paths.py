"""Unit tests for ``sandcastle_sim.prod.paths``.

Pure-logic and filesystem tests. The override hook is the
``SANDCASTLE_PROD_HOME`` env var — we point it at a tmp_path per test
so nothing touches the user's real ``~/.sandcastle/``.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from sandcastle_sim.prod import paths


@pytest.fixture
def prod_home(tmp_path, monkeypatch):
    monkeypatch.setenv("SANDCASTLE_PROD_HOME", str(tmp_path))
    return tmp_path


# -------------------------------------------------------- label validation


@pytest.mark.parametrize(
    "label",
    ["home", "cottage", "h", "home_2", "main-house", "a" + "b" * 31],
)
def test_validate_label_accepts_valid(label):
    assert paths.validate_label(label) == label


@pytest.mark.parametrize(
    "label",
    [
        "",                       # empty
        "Home",                   # uppercase
        "1home",                  # leading digit
        "home cottage",           # space
        "home/cottage",           # path sep
        "../escape",              # traversal
        "a" * 33,                 # too long
        "home.local",             # dot
        "home\x00null",           # NUL
        None,                     # wrong type
        123,                      # wrong type
    ],
)
def test_validate_label_rejects_invalid(label):
    with pytest.raises(paths.InvalidLabelError):
        paths.validate_label(label)


# -------------------------------------------------------- prod_root override


def test_prod_root_uses_env_override(prod_home):
    assert paths.prod_root() == prod_home


def test_prod_root_default_is_under_home(monkeypatch):
    monkeypatch.delenv("SANDCASTLE_PROD_HOME", raising=False)
    root = paths.prod_root()
    assert root == Path.home() / ".sandcastle"


# -------------------------------------------------------- per-profile paths


def test_profile_paths_under_label_dir(prod_home):
    label = "home"
    d = paths.profile_dir(label)
    assert d == prod_home / "home"
    assert paths.env_path(label) == d / ".env"
    assert paths.profile_yaml_path(label) == d / "profile.yaml"
    assert paths.state_path(label) == d / "state.json"
    assert paths.allowlist_path(label) == d / "prod-allowlist.yaml"
    assert paths.floorplan_path(label) == d / "prod-floorplan.yaml"
    assert paths.audit_path(label) == d / "audit.log"
    assert paths.readme_path(label) == d / "README.md"


def test_profile_dir_validates_label(prod_home):
    with pytest.raises(paths.InvalidLabelError):
        paths.profile_dir("Bad Label")


# -------------------------------------------------------- ensure_profile_dir


def test_ensure_profile_dir_creates_with_700(prod_home):
    d = paths.ensure_profile_dir("home")
    assert d.is_dir()
    mode = stat.S_IMODE(d.stat().st_mode)
    assert mode == 0o700


def test_ensure_profile_dir_tightens_existing_loose_perms(prod_home):
    d = prod_home / "home"
    d.mkdir(mode=0o755)
    paths.ensure_profile_dir("home")
    mode = stat.S_IMODE(d.stat().st_mode)
    assert mode == 0o700


# -------------------------------------------------------- list_profiles


def test_list_profiles_empty(prod_home):
    assert paths.list_profiles() == []


def test_list_profiles_finds_only_with_profile_yaml(prod_home):
    (prod_home / "home").mkdir()
    (prod_home / "home" / "profile.yaml").write_text("x: 1")
    (prod_home / "cottage").mkdir()  # no profile.yaml — should be skipped
    (prod_home / "Bad").mkdir()      # invalid label — should be skipped
    (prod_home / "Bad" / "profile.yaml").write_text("x: 1")
    assert paths.list_profiles() == ["home"]


def test_list_profiles_sorted(prod_home):
    for label in ("zebra", "alpha", "midhouse"):
        d = prod_home / label
        d.mkdir()
        (d / "profile.yaml").write_text("x: 1")
    assert paths.list_profiles() == ["alpha", "midhouse", "zebra"]


# -------------------------------------------------------- check_env_perms


def test_check_env_perms_passes_on_strict(prod_home):
    paths.ensure_profile_dir("home")
    p = paths.env_path("home")
    p.write_text("HA_TOKEN=x")
    p.chmod(0o600)
    paths.check_env_perms(p)  # no raise


def test_check_env_perms_missing_file_is_noop(prod_home):
    paths.ensure_profile_dir("home")
    paths.check_env_perms(paths.env_path("home"))


def test_check_env_perms_rejects_world_readable(prod_home):
    paths.ensure_profile_dir("home")
    p = paths.env_path("home")
    p.write_text("HA_TOKEN=x")
    p.chmod(0o644)
    with pytest.raises(paths.InsecureEnvFileError):
        paths.check_env_perms(p)


def test_check_env_perms_rejects_loose_parent(prod_home):
    paths.ensure_profile_dir("home")
    p = paths.env_path("home")
    p.write_text("HA_TOKEN=x")
    p.chmod(0o600)
    p.parent.chmod(0o755)
    try:
        with pytest.raises(paths.InsecureEnvFileError):
            paths.check_env_perms(p)
    finally:
        # Restore so tmp_path teardown doesn't trip
        p.parent.chmod(0o700)
