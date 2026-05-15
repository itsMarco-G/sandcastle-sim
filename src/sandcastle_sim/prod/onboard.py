"""``prod onboard`` — interactive wizard for connecting to a real HA.

Walks the user through:

1. URL prompt + unauthenticated reachability check.
2. Token paste + authenticated ping (and version capture).
3. Version pin against ``MIN_HA_VERSION``.
4. Label prompt (always asked, even on first profile).
5. First-run verification:
   * Pick a safe writable light → full read/write/revert round-trip.
   * No writable light exists → pick any safe entity → read-only round-trip
     (open WS, authenticate, subscribe; don't actually toggle).
   * Nothing safe at all → bail with a clear message; user should add at
     least one entity to HA before re-running.
6. Write ``.env`` (chmod 600), ``profile.yaml``, ``state.json``,
   ``prod-allowlist.yaml`` (default-deny, commented), ``README.md``.

Re-onboarding: ``--reonboard`` over an existing profile preserves
``audit.log`` and ``prod-allowlist.yaml``. State resets to locked so
the user starts in a known posture.

Testability: orchestration uses a ``Console`` protocol so tests can
drive the wizard with canned input without TTY assumptions. Pure
helpers (``pick_verification_entity``, ``starter_allowlist_text``,
``readme_text``) are unit-tested directly.
"""

from __future__ import annotations

import asyncio
import getpass
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable, List, Optional, Protocol, Tuple

from . import paths, profile, state
from . import forbidden as fbd
from ._atomic import atomic_write_text
from .ha_client import (
    HAClient,
    HAUnreachableError,
    HANotHomeAssistantError,
    HAUnauthorizedError,
    HAForbiddenError,
    HAClientError,
    subscribe_state_changes,
)

log = logging.getLogger(__name__)


# --------------------------------------------------------------- console abstraction


class Console(Protocol):
    """Minimal IO surface for the wizard. Implemented by terminal + tests."""

    def print(self, msg: str = "") -> None: ...
    def read_line(self, prompt: str, *, default: Optional[str] = None) -> str: ...
    def read_secret(self, prompt: str) -> str: ...
    def confirm(self, prompt: str, *, default: bool = False) -> bool: ...


class TerminalConsole:
    """Real terminal IO. ``read_secret`` uses ``getpass`` (no echo)."""

    def print(self, msg: str = "") -> None:
        print(msg)

    def read_line(self, prompt: str, *, default: Optional[str] = None) -> str:
        suffix = f" [{default}]" if default else ""
        raw = input(f"{prompt}{suffix}: ").strip()
        return raw or (default or "")

    def read_secret(self, prompt: str) -> str:
        return getpass.getpass(prompt).strip()

    def confirm(self, prompt: str, *, default: bool = False) -> bool:
        suffix = " [Y/n]" if default else " [y/N]"
        raw = input(f"{prompt}{suffix}: ").strip().lower()
        if not raw:
            return default
        return raw in ("y", "yes")


# --------------------------------------------------------------- pure helpers


@dataclass
class VerificationPick:
    entity_id: str
    friendly_name: str
    mode: str  # "round_trip" or "read_only"


def pick_verification_entity(
    states: List[dict],
    *,
    extra_forbidden: Iterable[str] = (),
) -> Optional[VerificationPick]:
    """Choose an entity for the first-run verification round-trip.

    Preference order:

    1. A writable, non-forbidden ``light.*`` entity → full round-trip.
       Lights are safe (can't injure anyone), state is observable, the
       user can confirm the toggle visually.
    2. Any non-forbidden, non-danger-domain entity → read-only round-trip.
       Even a sensor proves token + REST + WS work; we won't toggle it.
    3. Nothing safe found → ``None``. Caller must surface a clear error.

    Danger domains (lock, alarm_control_panel, cover, garage, vacuum)
    are *never* selected for verification, even read-only — accidentally
    bumping into them during onboarding would be confusing.
    """
    DANGER = {"lock", "alarm_control_panel", "cover", "garage", "vacuum"}

    candidates_round_trip: List[VerificationPick] = []
    candidates_read_only: List[VerificationPick] = []

    for s in states:
        eid = s.get("entity_id") or ""
        if not eid or "." not in eid:
            continue
        attrs = s.get("attributes") or {}
        fname = attrs.get("friendly_name") or ""
        domain = fbd.domain_of(eid)

        if fbd.is_forbidden(eid, fname, extra_patterns=extra_forbidden):
            continue
        if domain in DANGER:
            continue

        if domain == "light":
            candidates_round_trip.append(VerificationPick(eid, fname, "round_trip"))
        elif domain in ("sensor", "binary_sensor", "switch", "input_boolean", "scene", "person"):
            # Switches & input_booleans are technically writable, but for
            # *verification* we keep it read-only unless we picked a light.
            # Lights are the only safe round-trip surface; switches might
            # control anything.
            candidates_read_only.append(VerificationPick(eid, fname, "read_only"))

    if candidates_round_trip:
        return candidates_round_trip[0]
    if candidates_read_only:
        return candidates_read_only[0]
    return None


def starter_allowlist_text() -> str:
    """The contents of a fresh ``prod-allowlist.yaml`` after onboarding.

    Default-deny: every example is commented out. The file documents
    its own structure so the user doesn't need to read code to edit it.
    """
    return _STARTER_ALLOWLIST


_STARTER_ALLOWLIST = """\
# prod-allowlist.yaml — what the agent / chat / MCP / GUI is allowed
# to write to via your Home Assistant. Default-deny: anything not
# listed here is refused.
#
# Tier 1 (high-heat) is enforced in code and CANNOT be allowlisted
# here. Tier 2 (locks/alarms/covers/garages/vacuums) requires both
# the entity_id below AND an `i_understand_<domain>: true` flag.
#
# To grant access:
#   1. Set `wildcards: true` only if you actually want `light.*` style
#      entries. Default is explicit entity IDs only.
#   2. List entries under `entities:`.
#
# Edits to this file are surfaced via a hash check — see `prod status`.

wildcards: false
i_understand_lock: false
i_understand_alarm_control_panel: false
i_understand_cover: false
i_understand_garage: false
i_understand_vacuum: false

entities: {}

# Examples (uncomment to grant):
#
# entities:
#   light.kitchen_ceiling:
#     services: [turn_on, turn_off]
#   light.living_room_lamp:
#     services: [turn_on, turn_off]
#   scene.movie_night:
#     services: [turn_on]
"""


def starter_floorplan_text() -> str:
    """Empty floorplan overlay. Coordinates added by `prod floorplan ...`."""
    return _STARTER_FLOORPLAN


_STARTER_FLOORPLAN = """\
# prod-floorplan.yaml — coordinate overlay for the floorplan GUI.
#
# Home Assistant's areas don't carry x/y coordinates. This file maps
# `area_id` and individual `entity_id` entries to coordinates the
# GUI uses. Empty by default — populate via `prod floorplan` commands
# or by hand.

areas: {}
entities: {}
"""


def readme_text(p: profile.Profile) -> str:
    """The autogenerated ``README.md`` written to a profile directory."""
    return f"""\
# sandcastle-sim prod profile — `{p.label}`

This directory holds everything sandcastle-sim needs to talk to your
Home Assistant. If you didn't expect this file to exist, run
`sandcastle-sim prod status` to see what's configured.

## Connection

- HA URL:        {p.ha_url}
- HA version:    {p.ha_version}
- Onboarded at:  {p.onboarded_at}
- TLS:           {p.tls}
- Verification:  {p.verification}

## Files

- `.env`                  — HA URL + token. **chmod 600. Do not commit.**
- `profile.yaml`          — this profile's metadata.
- `prod-allowlist.yaml`   — what writes are permitted. **Default-deny.**
- `prod-floorplan.yaml`   — coordinate overlay for the floorplan GUI.
- `state.json`            — current mode (locked/dev) and dev expiry.
- `audit.log`             — append-only record of every read/write/denial.
- `README.md`             — this file.

## Common commands

    sandcastle-sim prod status                  # health, mode, allowlist
    sandcastle-sim prod allowlist edit          # edit the allowlist
    sandcastle-sim prod audit --tail 50         # recent activity
    sandcastle-sim prod dev --duration 30m      # enter dev mode (time-boxed)
    sandcastle-sim prod lock                    # back to locked
    sandcastle-sim prod kill                    # emergency stop

## Reference

Full design and security docs:

- `docs/prod-profile-design.md`
- `docs/security.md`
"""


# --------------------------------------------------------------- file writers


def write_env(label: str, url: str, token: str) -> None:
    """Write ``.env`` atomically with chmod 600."""
    paths.ensure_profile_dir(label)
    body = f"HA_URL={url}\nHA_TOKEN={token}\n"
    atomic_write_text(paths.env_path(label), body, mode=0o600)


def write_starter_allowlist_if_missing(label: str) -> bool:
    """Write a fresh allowlist if absent. Returns True if written.

    ``--reonboard`` preserves an existing allowlist.
    """
    path = paths.allowlist_path(label)
    if path.exists():
        return False
    paths.ensure_profile_dir(label)
    atomic_write_text(path, starter_allowlist_text(), mode=0o600)
    return True


def write_starter_floorplan_if_missing(label: str) -> bool:
    path = paths.floorplan_path(label)
    if path.exists():
        return False
    paths.ensure_profile_dir(label)
    atomic_write_text(path, starter_floorplan_text(), mode=0o600)
    return True


def write_readme(p: profile.Profile) -> None:
    paths.ensure_profile_dir(p.label)
    atomic_write_text(paths.readme_path(p.label), readme_text(p), mode=0o600)


# --------------------------------------------------------------- verification


async def _verify_round_trip(
    url: str, token: str, entity_id: str, *, verify_tls: bool, timeout: float = 10.0
) -> str:
    """Toggle ``entity_id`` and confirm via the WS event stream.

    Returns a verification status string from ``profile.VERIF_*``.
    Caller is responsible for printing progress; this function is silent
    so tests can call it cleanly.
    """
    with HAClient(url, token=token, verify_tls=verify_tls) as ha:
        current = ha.get_state(entity_id).get("state", "off")
        target_off = current == "on"
        opposite_service = "turn_off" if target_off else "turn_on"
        revert_service = "turn_on" if target_off else "turn_off"

    # Subscribe BEFORE calling the service so we don't race past the event.
    async with subscribe_state_changes(url, token, entity_id, verify_tls=verify_tls) as watcher:
        with HAClient(url, token=token, verify_tls=verify_tls) as ha:
            ha.call_service("light", opposite_service, entity_id=entity_id)
        await watcher.wait(timeout=timeout)
        # Revert
        with HAClient(url, token=token, verify_tls=verify_tls) as ha:
            ha.call_service("light", revert_service, entity_id=entity_id)
        await watcher.wait(timeout=timeout)

    return profile.VERIF_ROUND_TRIP


async def _verify_read_only(
    url: str, token: str, entity_id: str, *, verify_tls: bool, timeout: float = 5.0
) -> str:
    """Open WS + REST without touching state. Proves the auth path works."""
    # WS auth + subscribe, then exit cleanly
    async with subscribe_state_changes(url, token, entity_id, verify_tls=verify_tls):
        pass
    # And one REST read
    with HAClient(url, token=token, verify_tls=verify_tls) as ha:
        ha.get_state(entity_id)
    return profile.VERIF_READ_ONLY


def _run_verification(
    pick: VerificationPick, url: str, token: str, *, verify_tls: bool
) -> str:
    """Sync wrapper around the async verification helpers."""
    if pick.mode == "round_trip":
        return asyncio.run(_verify_round_trip(url, token, pick.entity_id, verify_tls=verify_tls))
    return asyncio.run(_verify_read_only(url, token, pick.entity_id, verify_tls=verify_tls))


# --------------------------------------------------------------- orchestrator


@dataclass
class OnboardOptions:
    label_arg: Optional[str] = None
    reonboard: bool = False
    insecure: bool = False
    verify_func: Optional[object] = None  # tests inject a stub here


def run_onboard(console: Console, opts: OnboardOptions) -> int:
    """Drive the full onboarding wizard. Returns 0 on success, non-zero on abort."""
    console.print("This wizard connects sandcastle-sim to your existing Home Assistant.")
    console.print("We will not install or modify HA itself; we will only ask for its URL")
    console.print("and an access token, and verify the connection with one round-trip.")
    console.print()

    # 1. URL + reachability ----------------------------------------------------

    url = _prompt_for_url(console, insecure=opts.insecure)
    if url is None:
        return 1
    console.print(f"  ✓ Reached {url} — looks like Home Assistant.")
    console.print()

    # 2. Token + authentication -----------------------------------------------

    token, version = _prompt_for_token(console, url, insecure=opts.insecure) or (None, None)
    if not token:
        return 1
    console.print(f"  ✓ Token accepted. HA version {version}.")
    console.print()

    # 3. Version pin -----------------------------------------------------------

    try:
        profile.assert_supported_version(version)
    except profile.UnsupportedHAVersionError as e:
        console.print(f"✗ {e}")
        return 1

    # 4. Label -----------------------------------------------------------------

    label = _prompt_for_label(console, opts)
    if label is None:
        return 1
    console.print(f"  ✓ Will store at {paths.profile_dir(label)}/")
    console.print()

    # 5. First-run verification ------------------------------------------------

    verification_status = _verification_step(
        console, url, token, opts.insecure, opts.verify_func
    )
    if verification_status is None:
        return 1  # user aborted
    console.print()

    # 6. Write files -----------------------------------------------------------

    onboarded_at = datetime.now(timezone.utc).isoformat()
    p = profile.Profile(
        label=label,
        ha_url=url,
        ha_version=version,
        onboarded_at=onboarded_at,
        allowlist_hash="",  # populated by allowlist module on first read
        tls=profile.TLS_INSECURE if opts.insecure else profile.TLS_VERIFY,
        verification=verification_status,
    )
    profile.save(p)
    write_env(label, url, token)
    state.save(label, state.State())  # always reset to locked
    write_starter_allowlist_if_missing(label)
    write_starter_floorplan_if_missing(label)
    write_readme(p)

    # 7. Summary ---------------------------------------------------------------

    d = paths.profile_dir(label)
    console.print("Done. Wrote:")
    console.print(f"  {d}/.env                  (chmod 600)")
    console.print(f"  {d}/profile.yaml")
    console.print(f"  {d}/prod-allowlist.yaml   (empty — default-deny)")
    console.print(f"  {d}/prod-floorplan.yaml")
    console.print(f"  {d}/state.json            (mode: locked)")
    console.print(f"  {d}/README.md")
    console.print()
    console.print("Next steps:")
    console.print(f"  sandcastle-sim prod status --label {label}")
    console.print(f"  $EDITOR {paths.allowlist_path(label)}")
    return 0


# --------------------------------------------------------------- prompt helpers


def _prompt_for_url(console: Console, *, insecure: bool) -> Optional[str]:
    """Loop until the user provides an HA-shaped URL or aborts."""
    default = "http://homeassistant.local:8123"
    while True:
        raw = console.read_line("URL of your Home Assistant", default=default)
        url = raw.strip().rstrip("/")
        if not url:
            console.print("✗ URL cannot be empty.")
            if not console.confirm("Try again?", default=True):
                return None
            continue
        if not (url.startswith("http://") or url.startswith("https://")):
            console.print("✗ URL must start with http:// or https://.")
            if not console.confirm("Try again?", default=True):
                return None
            continue
        try:
            with HAClient(url, token=None, verify_tls=not insecure, timeout=5.0) as ha:
                ha.ping_unauthenticated()
            return url
        except HAUnreachableError as e:
            console.print(f"✗ Couldn't reach {url}: {e}")
            console.print("  If you don't have HA installed yet, see https://www.home-assistant.io/installation/")
        except HANotHomeAssistantError as e:
            console.print(f"✗ {e}")
        except HAClientError as e:
            console.print(f"✗ {e}")
        if not console.confirm("Try again?", default=True):
            return None


def _prompt_for_token(
    console: Console, url: str, *, insecure: bool
) -> Optional[Tuple[str, str]]:
    """Loop until token is accepted by HA. Returns (token, version) or None."""
    console.print("Open this URL in a browser, then go to your profile → Security:")
    console.print(f"  {url}/profile/security")
    console.print()
    console.print('Click "Create Token", name it something like "sandcastle-sim",')
    console.print("and paste the token below. (Input is hidden.)")
    console.print()

    while True:
        token = console.read_secret("Token: ")
        if not token:
            console.print("✗ Token cannot be empty.")
            if not console.confirm("Try again?", default=True):
                return None
            continue
        try:
            with HAClient(url, token=token, verify_tls=not insecure, timeout=5.0) as ha:
                info = ha.ping_authenticated()
            return token, info["version"]
        except HAUnauthorizedError as e:
            console.print(f"✗ {e}")
        except HAForbiddenError as e:
            console.print(f"✗ {e}")
        except HAClientError as e:
            console.print(f"✗ {e}")
        if not console.confirm("Try again?", default=True):
            return None


def _prompt_for_label(console: Console, opts: OnboardOptions) -> Optional[str]:
    """Resolve the profile label. Always prompts if not given via flag."""
    while True:
        if opts.label_arg:
            label = opts.label_arg
        else:
            label = console.read_line(
                "Give this house a short label (lowercase, no spaces)",
                default=paths.DEFAULT_LABEL,
            )

        try:
            paths.validate_label(label)
        except paths.InvalidLabelError as e:
            console.print(f"✗ {e}")
            if opts.label_arg:
                # Bad CLI flag — don't loop.
                return None
            continue

        existing = paths.list_profiles()
        if label in existing and not opts.reonboard:
            console.print(
                f"✗ A profile already exists at {paths.profile_dir(label)}/"
            )
            console.print(
                "  Use `prod token rotate` to replace just the token,"
            )
            console.print(
                "  `prod onboard --reonboard` to redo the wizard"
                " (preserves audit log + allowlist),"
            )
            console.print(
                "  or `--label <new>` for a second profile."
            )
            return None

        return label


def _verification_step(
    console: Console,
    url: str,
    token: str,
    insecure: bool,
    verify_func: Optional[object],
) -> Optional[str]:
    """Run the first-run verification. Returns a ``VERIF_*`` string or None on abort."""
    console.print("Quick verification: confirm the full read/write path works.")

    with HAClient(url, token=token, verify_tls=not insecure) as ha:
        try:
            states = ha.list_states()
        except HAClientError as e:
            console.print(f"✗ Couldn't read entities from HA: {e}")
            return None

    pick = pick_verification_entity(states)
    if pick is None:
        console.print(
            "✗ No safe entities found for verification. Add at least one light "
            "or sensor to HA, then re-run onboarding."
        )
        return None

    if pick.mode == "round_trip":
        console.print(
            f"  Will toggle {pick.entity_id} ({pick.friendly_name or '—'}) on then off."
        )
    else:
        console.print(
            f"  No safe writable lights found; doing a read-only round-trip"
            f" against {pick.entity_id}."
        )
    if not console.confirm("OK to proceed?", default=True):
        console.print("  Verification skipped by user.")
        return profile.VERIF_SKIPPED

    runner = verify_func or _run_verification
    try:
        # The orchestrator passes a verify_func with the same signature
        # for tests; the default uses asyncio.run internally.
        status = runner(pick, url, token, verify_tls=not insecure)
        console.print(f"  ✓ Verified ({status}).")
        return status
    except Exception as e:
        log.exception("verification failed")
        console.print(f"  ⚠ Verification did not complete: {e}")
        console.print(
            "  Onboarding will continue, but `prod status` will flag this. "
            "Run `prod verify` after fixing the issue."
        )
        return profile.VERIF_FAILED_WARN
