"""``profile.yaml`` — per-profile metadata.

Contents:

* HA URL and detected HA version (recorded at onboarding; refreshed by
  ``prod refresh``).
* ``onboarded_at`` ISO-8601 timestamp.
* ``allowlist_hash`` — SHA-256 of ``prod-allowlist.yaml`` at last
  acknowledged read. Mismatch on next command surfaces a diff and
  requires explicit ack before the next write.
* ``tls`` — ``verify`` (default) or ``insecure`` for self-signed LAN HA.
  The choice is made once at onboarding and persisted; every command
  that talks to HA prints a one-line warning when ``tls=insecure``.
* ``forbidden_patterns_extra`` — deployment-specific name patterns the
  user wants forbidden in addition to the in-code list. **Additive
  only.** There is no ``forbidden_patterns_remove`` and there will not
  be one (see ``docs/security.md`` §5.1).
* ``verification`` — outcome of the first-run walkthrough:
  ``round_trip``, ``read_only``, ``skipped``, ``failed_warn``.

Min HA version is a code constant. We refuse to onboard against an HA
older than this because we don't promise the API surface is stable
behind that point — better a clear refusal at onboard than a silent
KeyError later.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Tuple

import yaml

from . import paths
from ._atomic import atomic_write_text


# Floor for HA versions we agree to talk to. Bump deliberately when
# we drop support for older API shapes; never silently.
MIN_HA_VERSION = "2025.1"

# tls values
TLS_VERIFY = "verify"
TLS_INSECURE = "insecure"
TLS_VALUES = {TLS_VERIFY, TLS_INSECURE}

# verification values
VERIF_ROUND_TRIP = "round_trip"
VERIF_READ_ONLY = "read_only"
VERIF_SKIPPED = "skipped"
VERIF_FAILED_WARN = "failed_warn"
VERIF_VALUES = {VERIF_ROUND_TRIP, VERIF_READ_ONLY, VERIF_SKIPPED, VERIF_FAILED_WARN}


class ProfileError(ValueError):
    """Raised when ``profile.yaml`` is malformed or inconsistent."""


class UnsupportedHAVersionError(ProfileError):
    """Raised when HA reports a version below ``MIN_HA_VERSION``."""


@dataclass
class Profile:
    label: str
    ha_url: str
    ha_version: str
    onboarded_at: str
    allowlist_hash: str = ""
    tls: str = TLS_VERIFY
    forbidden_patterns_extra: List[str] = field(default_factory=list)
    verification: str = VERIF_SKIPPED

    def __post_init__(self) -> None:
        paths.validate_label(self.label)
        if self.tls not in TLS_VALUES:
            raise ProfileError(f"tls must be one of {sorted(TLS_VALUES)}, got {self.tls!r}")
        if self.verification not in VERIF_VALUES:
            raise ProfileError(
                f"verification must be one of {sorted(VERIF_VALUES)}, got {self.verification!r}"
            )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def parse_version(version: str) -> Tuple[int, ...]:
    """Best-effort parse of an HA version string into a comparable tuple.

    HA versions look like ``2025.1.4`` or ``2025.10.0b3``. We split on
    ``.``, take the leading run of digits in each segment, and skip
    segments with no digits at all. So ``2025.10.0b3`` collapses to
    ``(2025, 10, 0)`` — the beta suffix is dropped, which means a beta
    compares equal to its release. Acceptable for a floor check; if
    we ever care about beta ordering we'd swap in ``packaging.version``.
    """
    parts: List[int] = []
    for segment in version.split("."):
        m = re.match(r"(\d+)", segment)
        if not m:
            continue
        parts.append(int(m.group(1)))
    if not parts:
        raise ProfileError(f"could not parse HA version {version!r}")
    return tuple(parts)


def is_supported_version(version: str, *, minimum: str = MIN_HA_VERSION) -> bool:
    return parse_version(version) >= parse_version(minimum)


def assert_supported_version(version: str, *, minimum: str = MIN_HA_VERSION) -> None:
    if not is_supported_version(version, minimum=minimum):
        raise UnsupportedHAVersionError(
            f"HA reports version {version}; minimum supported is {minimum}. "
            "Upgrade HA, then re-run onboarding."
        )


def load(label: str) -> Profile:
    """Read and parse ``profile.yaml`` for ``label``."""
    path = paths.profile_yaml_path(label)
    if not path.is_file():
        raise ProfileError(f"no profile at {path}; run `sandcastle-sim prod onboard`")
    raw = yaml.safe_load(path.read_text())
    if not isinstance(raw, dict):
        raise ProfileError(f"{path}: expected a mapping at top level")
    try:
        return Profile(
            label=raw["label"],
            ha_url=raw["ha_url"],
            ha_version=raw["ha_version"],
            onboarded_at=raw["onboarded_at"],
            allowlist_hash=raw.get("allowlist_hash", ""),
            tls=raw.get("tls", TLS_VERIFY),
            forbidden_patterns_extra=list(raw.get("forbidden_patterns_extra", [])),
            verification=raw.get("verification", VERIF_SKIPPED),
        )
    except KeyError as e:
        raise ProfileError(f"{path}: missing required key {e.args[0]!r}") from e


def save(profile: Profile) -> Path:
    """Write ``profile.yaml`` atomically. Returns the path written."""
    path = paths.profile_yaml_path(profile.label)
    paths.ensure_profile_dir(profile.label)
    body = yaml.safe_dump(profile.to_dict(), sort_keys=False, default_flow_style=False)
    # profile.yaml itself isn't sensitive (no token), but 0600 keeps
    # the whole profile dir's posture uniform and avoids surprises if
    # we ever add sensitive fields here.
    atomic_write_text(path, body, mode=0o600)
    return path
