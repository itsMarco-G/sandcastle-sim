"""Prod profile — thin client over an existing Home Assistant install.

The prod profile is documented in detail under ``docs/prod-profile-design.md``
and ``docs/security.md``. This package contains the runtime modules that
implement the design.

Boundaries this package owns:

* ``paths`` — on-disk layout under ``~/.sandcastle/<label>/``, label
  validation, env-file permission checks.
* ``profile`` — ``profile.yaml`` (HA URL, version, allowlist hash,
  ``tls`` mode, deployment-extended ``forbidden_patterns``).
* ``state`` — ``state.json`` (mode, dev expiry). All transitions are
  audit-logged; this module only persists the data.
* ``ha_client`` — the only mouth this profile has to the user's HA.
  REST + WebSocket; **no direct MQTT**, by design (see ``docs/security.md`` §8).
* ``guard`` — the authorization stack. Pure function over
  ``(call, allowlist, mode, state)`` so the security-critical path is
  unit-testable without HA.
* ``onboard`` — the wizard.

Boundaries this package does **not** own:

* The simulator and the staging stack. Anything under ``--profile prod``
  refuses to touch the simulator.
* The HA install itself. We never modify HA config; we only call services.
"""

from __future__ import annotations
