"""Tier 1 of the prod authorization stack — high-heat devices.

This module is the single source of truth for "the prod profile must
never call this entity, no opt-in path exists". It is deliberately
*not* config-driven: the base list lives in code so an allowlist edit
or a creative LLM-generated YAML cannot bypass it. See
``docs/security.md`` §5.1.

The only configurable surface is ``extra_patterns`` — additive, never
subtractive. The user can extend the list (e.g. add a brand-specific
device name); they cannot shrink it.

Detection has two arms:

1. **Domain match.** ``climate.*`` and ``water_heater.*`` are forbidden
   regardless of name. HA's ``device_class`` attribute is *not* used
   here — it's user-configurable in HA, and this check has to survive
   a malicious or buggy HA-side change.
2. **Substring match on entity_id and friendly_name.** Case-insensitive.
   False-positive direction is intentional: a ``light.kettle_corner``
   (a lamp) is refused. The escape hatch is renaming the entity in HA,
   not adding code exceptions.

What this module does **not** do: enforce. It is a pure detector. The
guard layer (``prod.guard``, future module) calls ``is_forbidden`` as
the first check and raises a refusal with a ``FORBIDDEN_HEAT`` audit
tag. Keeping detection separate from enforcement lets onboarding,
status, and refresh all use the same logic to *report* on forbidden
entities without duplicating the rules.
"""

from __future__ import annotations

from typing import Iterable, Optional, Tuple


# Domains forbidden in their entirety, regardless of name.
FORBIDDEN_DOMAINS = frozenset({"climate", "water_heater"})

# Substrings (case-insensitive) that mark an entity as forbidden when
# matched against entity_id or friendly_name. Order doesn't matter;
# this is a set of substring patterns, not a regex.
FORBIDDEN_PATTERNS: Tuple[str, ...] = (
    "heater",
    "oven",
    "stove",
    "cooker",
    "hob",
    "range",
    "grill",
    "kettle",
    "iron",
    "fireplace",
    "radiator",
    "sauna",
    "kiln",
    "hot_plate",
    "towel_rail",
    "underfloor",
    "electric_blanket",
)

# Audit tag emitted on refusals. Distinct so incident response can
# grep for fire-relevant denials specifically.
AUDIT_TAG = "FORBIDDEN_HEAT"


def domain_of(entity_id: str) -> str:
    """Return the HA domain part of an entity_id (text before the first dot)."""
    if "." not in entity_id:
        return ""
    return entity_id.split(".", 1)[0]


def forbidden_reason(
    entity_id: str,
    friendly_name: str = "",
    *,
    extra_patterns: Iterable[str] = (),
) -> Optional[str]:
    """Return a human-readable reason if ``entity_id`` is forbidden, else None.

    The reason string is suitable for audit-log payloads and CLI output.
    Format is intentionally stable so callers can assert on prefixes
    (``"domain"`` vs ``"pattern"``) without parsing the whole sentence.
    """
    domain = domain_of(entity_id)
    if domain in FORBIDDEN_DOMAINS:
        return f"domain {domain!r} is forbidden"

    haystacks = [entity_id.lower()]
    if friendly_name:
        haystacks.append(friendly_name.lower())

    extras = tuple(p for p in extra_patterns if isinstance(p, str) and p)
    all_patterns = tuple(FORBIDDEN_PATTERNS) + extras
    for pattern in all_patterns:
        p = pattern.lower()
        for hay in haystacks:
            if p in hay:
                return f"pattern {pattern!r} matched in {hay!r}"
    return None


def is_forbidden(
    entity_id: str,
    friendly_name: str = "",
    *,
    extra_patterns: Iterable[str] = (),
) -> bool:
    """Boolean form of ``forbidden_reason``."""
    return forbidden_reason(
        entity_id, friendly_name, extra_patterns=extra_patterns
    ) is not None
