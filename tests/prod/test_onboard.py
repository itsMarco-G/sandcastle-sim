"""Unit tests for ``sandcastle_sim.prod.onboard``.

Pure helpers and the orchestrator. Real HTTP/WS interaction is not
unit-tested here — that's integration territory. The orchestrator is
tested with a fake ``Console``, an injected verification function, and
``httpx.MockTransport`` driving the HAClient via a context-manager
patch (see ``_install_fake_ha``).
"""

from __future__ import annotations

import contextlib
from datetime import datetime, timezone
from typing import List, Optional

import httpx
import pytest

from sandcastle_sim.prod import onboard, paths, profile, state
from sandcastle_sim.prod import ha_client as ha


# --------------------------------------------------------------- fixtures


@pytest.fixture
def prod_home(tmp_path, monkeypatch):
    monkeypatch.setenv("SANDCASTLE_PROD_HOME", str(tmp_path))
    return tmp_path


class FakeConsole:
    """Drive the wizard with canned input and capture output for assertions."""

    def __init__(self, *, lines: Optional[List[str]] = None,
                 secrets: Optional[List[str]] = None,
                 confirms: Optional[List[bool]] = None) -> None:
        self.lines = list(lines or [])
        self.secrets = list(secrets or [])
        self.confirms = list(confirms or [])
        self.output: List[str] = []

    def print(self, msg: str = "") -> None:
        self.output.append(msg)

    def read_line(self, prompt: str, *, default=None) -> str:
        if not self.lines:
            raise AssertionError(f"no canned line for prompt {prompt!r}")
        val = self.lines.pop(0)
        return val if val != "" else (default or "")

    def read_secret(self, prompt: str) -> str:
        if not self.secrets:
            raise AssertionError(f"no canned secret for prompt {prompt!r}")
        return self.secrets.pop(0)

    def confirm(self, prompt: str, *, default=False) -> bool:
        if not self.confirms:
            raise AssertionError(f"no canned confirm for prompt {prompt!r}")
        return self.confirms.pop(0)


def _ha_handler_default(version="2026.4.2", token="t", states=None):
    """A handler that mimics a healthy HA: 401 unauth, 200 with token."""
    states = states if states is not None else [
        {"entity_id": "light.kitchen_ceiling",
         "state": "off",
         "attributes": {"friendly_name": "Kitchen ceiling"}},
        {"entity_id": "sensor.outside_temp",
         "state": "12",
         "attributes": {"friendly_name": "Outside temperature"}},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        auth = request.headers.get("authorization", "")
        path = request.url.path
        if path == "/api/":
            if auth != f"Bearer {token}":
                return httpx.Response(401)
            return httpx.Response(200, json={"message": "API running."})
        if path == "/api/config":
            return httpx.Response(200, json={"version": version})
        if path == "/api/states":
            return httpx.Response(200, json=states)
        return httpx.Response(404)

    return handler


@contextlib.contextmanager
def _install_fake_ha(monkeypatch, handler):
    """Patch HAClient so any constructor uses our MockTransport.

    This bypasses real network calls inside ``run_onboard``. The
    transport ignores ``verify_tls`` so insecure-mode paths are
    exercised without TLS gymnastics.
    """
    real_init = ha.HAClient.__init__

    def fake_init(self, url, token=None, *, verify_tls=True, timeout=5.0,
                  transport=None):
        real_init(
            self, url, token,
            verify_tls=verify_tls, timeout=timeout,
            transport=httpx.MockTransport(handler),
        )

    monkeypatch.setattr(ha.HAClient, "__init__", fake_init)
    yield


# --------------------------------------------------------------- pick_verification_entity


def test_pick_prefers_writable_light():
    states = [
        {"entity_id": "sensor.foo", "attributes": {"friendly_name": "Foo"}},
        {"entity_id": "light.kitchen", "attributes": {"friendly_name": "Kitchen"}},
        {"entity_id": "light.living", "attributes": {"friendly_name": "Living"}},
    ]
    pick = onboard.pick_verification_entity(states)
    assert pick is not None
    assert pick.entity_id == "light.kitchen"
    assert pick.mode == "round_trip"


def test_pick_skips_forbidden_lights():
    """A light called 'kettle_corner' is forbidden — fall through to next safe."""
    states = [
        {"entity_id": "light.kettle_corner", "attributes": {"friendly_name": "Kettle Corner"}},
        {"entity_id": "light.living", "attributes": {"friendly_name": "Living"}},
    ]
    pick = onboard.pick_verification_entity(states)
    assert pick.entity_id == "light.living"


def test_pick_falls_back_to_read_only_when_no_light():
    states = [
        {"entity_id": "sensor.outside_temp", "attributes": {"friendly_name": "Temp"}},
        {"entity_id": "binary_sensor.door", "attributes": {"friendly_name": "Door"}},
    ]
    pick = onboard.pick_verification_entity(states)
    assert pick is not None
    assert pick.mode == "read_only"
    assert pick.entity_id in ("sensor.outside_temp", "binary_sensor.door")


def test_pick_skips_danger_domains_entirely():
    states = [
        {"entity_id": "lock.front_door", "attributes": {"friendly_name": "Front Door"}},
        {"entity_id": "alarm_control_panel.house", "attributes": {"friendly_name": "Alarm"}},
        {"entity_id": "cover.garage", "attributes": {"friendly_name": "Garage"}},
    ]
    assert onboard.pick_verification_entity(states) is None


def test_pick_skips_forbidden_domains():
    states = [
        {"entity_id": "climate.thermostat", "attributes": {}},
        {"entity_id": "water_heater.boiler", "attributes": {}},
    ]
    assert onboard.pick_verification_entity(states) is None


def test_pick_returns_none_for_empty_states():
    assert onboard.pick_verification_entity([]) is None


def test_pick_handles_missing_attributes_gracefully():
    states = [{"entity_id": "light.kitchen"}]  # no attributes key
    pick = onboard.pick_verification_entity(states)
    assert pick is not None
    assert pick.entity_id == "light.kitchen"


def test_pick_extra_forbidden_propagates():
    states = [
        {"entity_id": "light.smart_pot_3", "attributes": {"friendly_name": "Smart Pot 3"}},
        {"entity_id": "light.living", "attributes": {"friendly_name": "Living"}},
    ]
    pick = onboard.pick_verification_entity(states, extra_forbidden=["smart_pot_3"])
    assert pick.entity_id == "light.living"


# --------------------------------------------------------------- starter texts


def test_starter_allowlist_is_default_deny_and_documented():
    text = onboard.starter_allowlist_text()
    assert "wildcards: false" in text
    assert "i_understand_lock: false" in text
    assert "i_understand_alarm_control_panel: false" in text
    # Examples are commented out.
    assert "# entities:" in text
    assert "entities: {}" in text  # active config is empty


def test_starter_floorplan_is_empty():
    text = onboard.starter_floorplan_text()
    assert "areas: {}" in text
    assert "entities: {}" in text


def test_readme_includes_label_and_url():
    p = profile.Profile(
        label="cottage",
        ha_url="http://192.168.1.5:8123",
        ha_version="2026.4.2",
        onboarded_at="2026-05-04T12:00:00+00:00",
    )
    text = onboard.readme_text(p)
    assert "cottage" in text
    assert "192.168.1.5" in text
    assert "2026.4.2" in text
    assert "prod-allowlist.yaml" in text


# --------------------------------------------------------------- file writers


def test_write_env_chmod_600(prod_home):
    onboard.write_env("home", "http://x", "abc")
    p = paths.env_path("home")
    assert p.read_text() == "HA_URL=http://x\nHA_TOKEN=abc\n"
    import stat
    mode = stat.S_IMODE(p.stat().st_mode)
    assert mode == 0o600


def test_write_starter_allowlist_creates_when_missing(prod_home):
    assert onboard.write_starter_allowlist_if_missing("home") is True
    assert paths.allowlist_path("home").is_file()


def test_write_starter_allowlist_preserves_when_present(prod_home):
    # Simulate user-edited allowlist surviving a --reonboard.
    paths.ensure_profile_dir("home")
    paths.allowlist_path("home").write_text("user content")
    assert onboard.write_starter_allowlist_if_missing("home") is False
    assert paths.allowlist_path("home").read_text() == "user content"


# --------------------------------------------------------------- run_onboard happy path


def _stub_verify(pick, url, token, *, verify_tls):
    return profile.VERIF_ROUND_TRIP


def test_run_onboard_happy_path_writes_all_files(prod_home, monkeypatch):
    handler = _ha_handler_default(version="2026.4.2", token="goodtoken")
    console = FakeConsole(
        lines=["http://homeassistant.local:8123", "home"],
        secrets=["goodtoken"],
        confirms=[True],  # OK to proceed with verification
    )
    opts = onboard.OnboardOptions(verify_func=_stub_verify)
    with _install_fake_ha(monkeypatch, handler):
        rc = onboard.run_onboard(console, opts)
    assert rc == 0

    # All expected files written.
    assert paths.env_path("home").is_file()
    assert paths.profile_yaml_path("home").is_file()
    assert paths.state_path("home").is_file()
    assert paths.allowlist_path("home").is_file()
    assert paths.floorplan_path("home").is_file()
    assert paths.readme_path("home").is_file()

    # Profile content reflects the wizard's output.
    p = profile.load("home")
    assert p.ha_url == "http://homeassistant.local:8123"
    assert p.ha_version == "2026.4.2"
    assert p.tls == profile.TLS_VERIFY
    assert p.verification == profile.VERIF_ROUND_TRIP

    # State starts locked.
    s = state.load("home")
    assert s.mode == state.MODE_LOCKED


def test_run_onboard_old_ha_refused(prod_home, monkeypatch):
    handler = _ha_handler_default(version="2024.1.0", token="goodtoken")
    console = FakeConsole(
        lines=["http://homeassistant.local:8123", "home"],
        secrets=["goodtoken"],
        confirms=[],
    )
    opts = onboard.OnboardOptions(verify_func=_stub_verify)
    with _install_fake_ha(monkeypatch, handler):
        rc = onboard.run_onboard(console, opts)
    assert rc == 1
    # No files written for an aborted onboard.
    assert not paths.profile_yaml_path("home").is_file()


def test_run_onboard_records_skipped_verification(prod_home, monkeypatch):
    handler = _ha_handler_default(token="goodtoken")
    console = FakeConsole(
        lines=["http://homeassistant.local:8123", "home"],
        secrets=["goodtoken"],
        confirms=[False],  # decline verification
    )
    opts = onboard.OnboardOptions(verify_func=_stub_verify)
    with _install_fake_ha(monkeypatch, handler):
        rc = onboard.run_onboard(console, opts)
    assert rc == 0
    p = profile.load("home")
    assert p.verification == profile.VERIF_SKIPPED


def test_run_onboard_records_failed_warn_when_verify_raises(prod_home, monkeypatch):
    handler = _ha_handler_default(token="goodtoken")

    def raising_verify(pick, url, token, *, verify_tls):
        raise RuntimeError("WS dropped")

    console = FakeConsole(
        lines=["http://homeassistant.local:8123", "home"],
        secrets=["goodtoken"],
        confirms=[True],
    )
    opts = onboard.OnboardOptions(verify_func=raising_verify)
    with _install_fake_ha(monkeypatch, handler):
        rc = onboard.run_onboard(console, opts)
    # Onboarding completes (non-aborting failure surfaces as a warning).
    assert rc == 0
    p = profile.load("home")
    assert p.verification == profile.VERIF_FAILED_WARN


def test_run_onboard_existing_profile_refused_without_reonboard(prod_home, monkeypatch):
    # Pre-create a profile.
    p_existing = profile.Profile(
        label="home",
        ha_url="http://old",
        ha_version="2025.1",
        onboarded_at="2026-01-01T00:00:00+00:00",
    )
    profile.save(p_existing)

    handler = _ha_handler_default(token="goodtoken")
    console = FakeConsole(
        lines=["http://homeassistant.local:8123", "home"],
        secrets=["goodtoken"],
        confirms=[],
    )
    opts = onboard.OnboardOptions(verify_func=_stub_verify, reonboard=False)
    with _install_fake_ha(monkeypatch, handler):
        rc = onboard.run_onboard(console, opts)
    assert rc == 1
    # Existing profile preserved untouched.
    assert profile.load("home").ha_url == "http://old"


def test_run_onboard_reonboard_preserves_allowlist(prod_home, monkeypatch):
    # Pre-create a profile with a user-edited allowlist.
    p_existing = profile.Profile(
        label="home",
        ha_url="http://old",
        ha_version="2025.1",
        onboarded_at="2026-01-01T00:00:00+00:00",
    )
    profile.save(p_existing)
    paths.allowlist_path("home").write_text("user_custom: true\n")

    handler = _ha_handler_default(token="goodtoken")
    console = FakeConsole(
        lines=["http://homeassistant.local:8123", "home"],
        secrets=["goodtoken"],
        confirms=[True],
    )
    opts = onboard.OnboardOptions(verify_func=_stub_verify, reonboard=True)
    with _install_fake_ha(monkeypatch, handler):
        rc = onboard.run_onboard(console, opts)
    assert rc == 0
    # New token + URL written (.env + profile.yaml updated)
    p_new = profile.load("home")
    assert p_new.ha_url == "http://homeassistant.local:8123"
    # Allowlist preserved
    assert "user_custom: true" in paths.allowlist_path("home").read_text()


def test_run_onboard_records_insecure_tls(prod_home, monkeypatch):
    handler = _ha_handler_default(token="goodtoken")
    console = FakeConsole(
        lines=["https://homeassistant.local:8123", "home"],
        secrets=["goodtoken"],
        confirms=[True],
    )
    opts = onboard.OnboardOptions(verify_func=_stub_verify, insecure=True)
    with _install_fake_ha(monkeypatch, handler):
        rc = onboard.run_onboard(console, opts)
    assert rc == 0
    p = profile.load("home")
    assert p.tls == profile.TLS_INSECURE


def test_run_onboard_label_arg_skips_prompt(prod_home, monkeypatch):
    handler = _ha_handler_default(token="goodtoken")
    # Only one line needed (URL) — label is supplied via flag.
    console = FakeConsole(
        lines=["http://homeassistant.local:8123"],
        secrets=["goodtoken"],
        confirms=[True],
    )
    opts = onboard.OnboardOptions(label_arg="cottage", verify_func=_stub_verify)
    with _install_fake_ha(monkeypatch, handler):
        rc = onboard.run_onboard(console, opts)
    assert rc == 0
    assert paths.profile_yaml_path("cottage").is_file()


def test_run_onboard_invalid_label_arg_fails_fast(prod_home, monkeypatch):
    handler = _ha_handler_default(token="goodtoken")
    console = FakeConsole(
        lines=["http://homeassistant.local:8123"],
        secrets=["goodtoken"],
        confirms=[],  # we don't expect to reach verification
    )
    opts = onboard.OnboardOptions(label_arg="Bad Label", verify_func=_stub_verify)
    with _install_fake_ha(monkeypatch, handler):
        rc = onboard.run_onboard(console, opts)
    assert rc == 1
