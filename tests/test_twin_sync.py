"""Unit tests for `sandcastle_sim.twin_sync`.

Pure-logic tests — the WS fetch (`_fetch_inventory`) is exercised
by end-to-end flow, not here. We poke `_build_entry`, `apply`, and
the existing-entity filter directly.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from sandcastle_sim import twin_sync as ts


def _entity(entity_id: str, *, platform: str = "tplink",
            device_id: str = "dev-1",
            disabled_by: Any = None) -> Dict[str, Any]:
    return {
        "entity_id": entity_id,
        "platform": platform,
        "device_id": device_id,
        "area_id": None,
        "disabled_by": disabled_by,
        "hidden_by": None,
    }


def _state(entity_id: str, **attrs) -> Dict[str, Any]:
    return {"entity_id": entity_id, "attributes": {"friendly_name": "X", **attrs}}


def test_build_entry_skips_sensors():
    """Sensors don't belong in the twin — they're readable from real
    HA via MCP in live mode. The twin is for control logic only."""
    ent = _entity("sensor.flex_voltage")
    out = ts._build_entry(ent, {ent["entity_id"]: _state("sensor.flex_voltage")}, {})
    assert out is None


def test_build_entry_includes_controllable_domains():
    for domain in ("light", "switch", "lock", "cover", "climate",
                   "media_player", "vacuum"):
        eid = f"{domain}.kitchen_x"
        ent = _entity(eid)
        out = ts._build_entry(ent, {eid: _state(eid)}, {})
        assert out is not None, f"{domain} should be a controllable"
        assert out["domain"] == domain
        assert out["entry"]["slug"] == "kitchen_x"


def test_build_entry_skips_infra_platforms():
    """Companion-app, input_*, button etc. are infra — never mirror."""
    for plat in ("mobile_app", "input_boolean", "button", "person"):
        ent = _entity("switch.thing", platform=plat)
        out = ts._build_entry(ent, {"switch.thing": _state("switch.thing")}, {})
        assert out is None, f"platform={plat} must be filtered"


def test_build_entry_skips_disabled():
    ent = _entity("switch.thing", disabled_by="user")
    out = ts._build_entry(ent, {"switch.thing": _state("switch.thing")}, {})
    assert out is None


def test_build_entry_resolves_area_via_device():
    """area_id on entity wins; falls back to its device's area_id."""
    ent = _entity("switch.flex", device_id="dev-flex")
    ent["area_id"] = None
    devices = {"dev-flex": {"id": "dev-flex", "area_id": "kitchen"}}
    out = ts._build_entry(ent, {"switch.flex": _state("switch.flex")}, devices)
    assert out["entry"]["area"] == "kitchen"


def test_build_entry_infers_light_kind_from_color_modes():
    ent = _entity("light.bulb")
    state = _state("light.bulb", supported_color_modes=["rgb"])
    out = ts._build_entry(ent, {"light.bulb": state}, {})
    assert out["entry"].get("kind") == "color"

    state2 = _state("light.bulb", supported_color_modes=["brightness"])
    out2 = ts._build_entry(ent, {"light.bulb": state2}, {})
    assert out2["entry"].get("kind") == "dimmable"


def test_existing_entity_ids_collects_across_domains():
    topology = {
        "devices": {
            "switch": [{"slug": "coffee", "area": "kitchen"}],
            "light":  [{"slug": "bedroom_main", "area": "bedroom"}],
        }
    }
    have = ts._existing_entity_ids(topology)
    assert have == {"switch.coffee", "light.bedroom_main"}


def test_apply_adds_missing_and_extends_areas(tmp_path: Path):
    topology = {
        "area_names": {"kitchen": "Kitchen"},
        "devices": {"switch": [{"slug": "coffee", "area": "kitchen"}]},
    }
    plan = ts.SyncPlan(
        workdir=tmp_path,
        topology_path=tmp_path / "topology.json",
        topology=topology,
        additions=[
            {"domain": "switch", "entity_id": "switch.flex",
             "entry": {"slug": "flex", "area": "kitchen", "name": "Flex"}},
            {"domain": "light", "entity_id": "light.garage_main",
             "entry": {"slug": "garage_main", "area": "garage", "name": "Garage"}},
        ],
        new_areas={"garage": "Garage"},
    )
    n = ts.apply(plan)
    assert n == 2

    written = json.loads((tmp_path / "topology.json").read_text())
    # New area auto-extended.
    assert written["area_names"]["garage"] == "Garage"
    # Existing entry preserved alongside the addition.
    slugs = [d["slug"] for d in written["devices"]["switch"]]
    assert "coffee" in slugs and "flex" in slugs
    assert written["devices"]["light"][0]["slug"] == "garage_main"


def test_apply_no_changes_is_noop(tmp_path: Path):
    """apply() must not write when there's nothing to add — keeps
    `prod-live` re-runs cheap and avoids gratuitous file-mtime churn."""
    target = tmp_path / "topology.json"
    target.write_text('{"already": "here"}')
    plan = ts.SyncPlan(
        workdir=tmp_path,
        topology_path=target,
        topology={"already": "here"},
    )
    n = ts.apply(plan)
    assert n == 0
    assert target.read_text() == '{"already": "here"}'  # untouched


def test_strip_demo_inplace_removes_seeds_keeps_custom(tmp_path: Path):
    """The function should remove anything matching the bundled seed
    and leave user-curated entries alone. Match is by (domain, slug),
    so a custom entry whose slug collides with a seed light is still
    safe if its domain differs."""
    # Pick a seed switch so the demo entry below collides cleanly.
    demo_eid = next(eid for eid in ts.seed_entity_ids() if eid.startswith("switch."))
    demo_slug = demo_eid.split(".", 1)[1]
    topo = {
        "area_names": {"kitchen": "Kitchen"},
        "devices": {
            "switch": [
                {"slug": demo_slug, "area": "kitchen"},   # seed → strip
                {"slug": "flex",     "area": "kitchen"},   # custom → keep
            ],
        },
    }
    target = tmp_path / ".sandcastle" / "topology.json"
    target.parent.mkdir()
    target.write_text(json.dumps(topo))
    removed = ts.strip_demo_inplace(tmp_path)
    assert removed == [demo_eid]
    written = json.loads(target.read_text())
    slugs = [d["slug"] for d in written["devices"]["switch"]]
    assert slugs == ["flex"]


def test_strip_demo_inplace_returns_empty_when_nothing_to_strip(tmp_path: Path):
    """No-op without writing when topology has no seed devices left."""
    target = tmp_path / ".sandcastle" / "topology.json"
    target.parent.mkdir()
    target.write_text('{"devices": {"switch": [{"slug": "flex"}]}}')
    before = target.read_text()
    removed = ts.strip_demo_inplace(tmp_path)
    assert removed == []
    assert target.read_text() == before  # no file mutation


def test_walk_entity_ids_picks_up_obvious_refs():
    suite = [
        {"prompt": "turn off light",
         "expect": {
             "tool_calls": [{"name": "turn_off",
                             "args": {"entity_id": "light.kitchen_counter"}}],
             "final_state": {"light.kitchen_counter": {"state": "off"}},
         }},
        {"prompt": "scene",
         "expect": {"tool_calls": [{"name": "apply_scene",
                                    "args": {"scene_id": "scene.movie_night"}}]}},
    ]
    found = ts._walk_entity_ids(suite)
    assert "light.kitchen_counter" in found
    assert "scene.movie_night" in found


def test_walk_entity_ids_ignores_incidental_dots():
    """Things like '0.5' or '2024.01.01' or 'home.assistant' must not
    register as entity refs — the domain prefix filter handles it."""
    suite = {"a": "0.5", "b": "2024.01.01", "c": "user.name", "d": "switch.flex"}
    found = ts._walk_entity_ids(suite)
    assert found == {"switch.flex"}


def test_validate_eval_suite_flags_missing_devices(tmp_path: Path):
    """A bundled suite referencing demo devices should flag them when
    the workdir topology has only user-mirrored devices."""
    # Workdir topology: just one custom switch (no demo).
    (tmp_path / ".sandcastle").mkdir()
    (tmp_path / ".sandcastle" / "topology.json").write_text(json.dumps({
        "devices": {"switch": [{"slug": "flex", "area": "kitchen"}]}
    }))
    # Suite referencing a demo light + the user's switch.
    suite = tmp_path / "suite.yaml"
    suite.write_text(
        "- name: c1\n"
        "  prompt: 'turn off kitchen counter'\n"
        "  expect:\n"
        "    final_state:\n"
        "      light.kitchen_counter: {state: 'off'}\n"
        "      switch.flex: {state: 'off'}\n"
    )
    missing = ts.validate_eval_suite(suite, tmp_path)
    assert missing == {"light.kitchen_counter"}


def test_validate_eval_suite_empty_when_all_present(tmp_path: Path):
    (tmp_path / ".sandcastle").mkdir()
    (tmp_path / ".sandcastle" / "topology.json").write_text(json.dumps({
        "devices": {"switch": [{"slug": "flex", "area": "kitchen"}]}
    }))
    suite = tmp_path / "suite.yaml"
    suite.write_text(
        "- name: c1\n  prompt: 'flex on'\n"
        "  expect:\n    final_state:\n      switch.flex: {state: 'on'}\n"
    )
    assert ts.validate_eval_suite(suite, tmp_path) == set()


def test_seed_entity_ids_returns_expected_format():
    """Spot-check the seed-id helper returns `domain.slug` strings."""
    ids = ts.seed_entity_ids()
    assert len(ids) > 0
    for eid in ids:
        assert "." in eid
        domain, slug = eid.split(".", 1)
        assert domain in {
            "light", "switch", "lock", "cover", "climate",
            "sensor", "binary_sensor", "media_player", "vacuum", "scene",
        }
        assert slug
