"""Unit tests for ``sandcastle_sim.prod.forbidden`` (Tier 1)."""

from __future__ import annotations

import pytest

from sandcastle_sim.prod import forbidden as f


# --------------------------------------------------------------- domain match


@pytest.mark.parametrize(
    "entity_id",
    [
        "climate.living_room",
        "climate.thermostat_main",
        "water_heater.boiler",
    ],
)
def test_forbidden_by_domain(entity_id):
    assert f.is_forbidden(entity_id)
    reason = f.forbidden_reason(entity_id)
    assert reason and reason.startswith("domain ")


@pytest.mark.parametrize(
    "entity_id",
    [
        "light.kitchen_ceiling",
        "switch.lamp",
        "sensor.temperature",
        "scene.movie_night",
    ],
)
def test_safe_neutral_entities_pass(entity_id):
    assert not f.is_forbidden(entity_id)
    assert f.forbidden_reason(entity_id) is None


# --------------------------------------------------------------- pattern match


@pytest.mark.parametrize(
    "entity_id",
    [
        "switch.bedroom_heater",
        "switch.oven_main",
        "light.kettle_corner",  # the documented false-positive direction
        "switch.electric_blanket",
        "switch.towel_rail",
        "switch.underfloor_kitchen",
        "switch.bathroom_radiator",
        "switch.sauna",
        "switch.fireplace_living",
    ],
)
def test_forbidden_by_pattern_in_id(entity_id):
    assert f.is_forbidden(entity_id)


def test_forbidden_by_pattern_in_friendly_name():
    # entity_id is benign; the heat pattern lives in the friendly name.
    assert f.is_forbidden("switch.dev_03", friendly_name="Bathroom Heater")


def test_pattern_match_is_case_insensitive():
    assert f.is_forbidden("switch.MAIN_HEATER")
    assert f.is_forbidden("switch.main", friendly_name="The OVEN")


def test_reason_format_pattern_vs_domain():
    domain_reason = f.forbidden_reason("climate.x")
    pattern_reason = f.forbidden_reason("switch.bedroom_heater")
    assert domain_reason.startswith("domain ")
    assert pattern_reason.startswith("pattern ")


# --------------------------------------------------------------- extra_patterns


def test_extra_patterns_are_additive():
    extra = ["smart_pot_3"]
    assert not f.is_forbidden("switch.smart_pot_3")  # without extras
    assert f.is_forbidden("switch.smart_pot_3", extra_patterns=extra)


def test_extra_patterns_apply_to_friendly_name():
    assert f.is_forbidden(
        "switch.dev_99",
        friendly_name="My Brand Hotpot",
        extra_patterns=["hotpot"],
    )


def test_extra_patterns_case_insensitive():
    assert f.is_forbidden("switch.SMART_POT_3", extra_patterns=["smart_pot_3"])
    assert f.is_forbidden("switch.smart_pot_3", extra_patterns=["SMART_POT_3"])


def test_empty_extras_are_ignored():
    # An accidental empty string in extras should not match every entity.
    assert not f.is_forbidden("light.kitchen", extra_patterns=["", None])


# --------------------------------------------------------------- domain helper


def test_domain_of():
    assert f.domain_of("light.kitchen_ceiling") == "light"
    assert f.domain_of("water_heater.boiler") == "water_heater"
    assert f.domain_of("no_dot_here") == ""
    assert f.domain_of("") == ""


# --------------------------------------------------------------- documented false positive


def test_kettle_corner_lamp_is_refused():
    """Per docs/security.md §5.1: a lamp in 'the kettle corner' is refused.

    This isn't a bug — it's the explicit safe-side trade. The remediation
    is renaming the entity in HA, not adding a code exception. This test
    exists to prevent a 'helpful' future PR from softening the check.
    """
    assert f.is_forbidden("light.kettle_corner")
    assert f.is_forbidden("light.lamp", friendly_name="Lamp by the kettle")
