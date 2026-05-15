"""Sync real-HA controllables into the simulator topology.

The digital-twin's value is that it mirrors the *shape* of the real
home — same entity_ids, same areas, same domains — so the agent can
practice control sequences without touching real hardware. Whenever
the user adds a real device, the twin's topology should grow to match.

This module pulls entity/device/area registries + states from the
real HA (defined in ``.env.real``, regardless of which mode is
currently active), filters to controllable on/off-style domains, and
merges any missing entries into ``<workdir>/.sandcastle/topology.json``.

Sensors are deliberately excluded — they have no actionable state for
agent control loops, and they're already readable from real HA via
MCP in live mode. Mirroring them into the twin would add noise without
adding test coverage.

Public API:

    compute_diff(workdir) -> SyncPlan
        Cheap (<100ms) check for new devices. Used by the mode-switch
        path to decide whether to prompt the user.

    apply(plan) -> int
        Write the topology mutation. Returns count of devices added.
"""

from __future__ import annotations

import asyncio
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .mcp_server.ha_client import HAClient

# Controllable on/off-style domains only. Sensors stay readable in
# real mode via MCP; they don't belong in the twin.
SUPPORTED_DOMAINS = {
    "light", "switch", "lock", "cover", "climate",
    "media_player", "vacuum",
}

# Real-HA platforms whose entities are infrastructure, not user-
# controllable devices. Mirrors mcp_server/server.py's filtering.
INFRA_PLATFORMS = {
    "sun", "weather", "zone", "person", "tts", "stt",
    "conversation", "todo", "event", "update", "number",
    "backup", "input_boolean", "input_number", "input_text",
    "input_select", "input_datetime", "input_button",
    "assist_satellite", "assist_pipeline", "select", "button",
    # Companion-app sensors are diagnostic (battery, storage,
    # connection type, geo). Skip by default — the simulator has no
    # model for them.
    "mobile_app",
}


@dataclass
class SyncPlan:
    """Result of comparing real-HA inventory against twin topology."""
    workdir: Path
    topology_path: Path
    topology: Dict[str, Any]
    additions: List[Dict[str, Any]] = field(default_factory=list)
    # area_id -> name, used to extend area_names when applying.
    new_areas: Dict[str, str] = field(default_factory=dict)

    @property
    def has_changes(self) -> bool:
        return bool(self.additions)

    def entity_ids(self) -> List[str]:
        return [a["entity_id"] for a in self.additions]


def parse_env(path: Path) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def _resolve_area(entry: Dict[str, Any], devices: Dict[str, Any]) -> Optional[str]:
    area = entry.get("area_id")
    if area:
        return area
    device_id = entry.get("device_id")
    if device_id and device_id in devices:
        return devices[device_id].get("area_id")
    return None


def _infer_kind(domain: str, state: Dict[str, Any]) -> Optional[str]:
    attrs = (state or {}).get("attributes") or {}
    if domain == "light":
        modes = attrs.get("supported_color_modes") or []
        if any(m in modes for m in ("hs", "rgb", "rgbw", "xy")):
            return "color"
        if "color_temp" in modes:
            return "color_temp"
        if "brightness" in modes:
            return "dimmable"
        return "on_off"
    if domain == "cover":
        dc = attrs.get("device_class")
        if dc in ("garage", "gate", "blind", "shutter", "curtain", "window", "door"):
            return dc
        return "blinds"
    return None


def _build_entry(
    entity: Dict[str, Any],
    states: Dict[str, Any],
    devices: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    eid = entity.get("entity_id") or ""
    if "." not in eid:
        return None
    domain, slug = eid.split(".", 1)
    if domain not in SUPPORTED_DOMAINS:
        return None
    if (entity.get("platform") or "") in INFRA_PLATFORMS:
        return None
    if entity.get("disabled_by") or entity.get("hidden_by"):
        return None

    state = states.get(eid) or {}
    attrs = state.get("attributes") or {}
    entry: Dict[str, Any] = {
        "slug": slug,
        "area": _resolve_area(entity, devices),
        "name": attrs.get("friendly_name") or entity.get("name") or slug,
    }
    kind = _infer_kind(domain, state)
    if kind:
        entry["kind"] = kind
    return {"domain": domain, "entry": entry, "entity_id": eid}


def _existing_entity_ids(topology: Dict[str, Any]) -> set[str]:
    out: set[str] = set()
    for domain, items in topology.get("devices", {}).items():
        for it in items or []:
            slug = it.get("slug")
            if slug:
                out.add(f"{domain}.{slug}")
    return out


async def _fetch_inventory(url: str, token: str) -> Dict[str, Any]:
    ha = HAClient(url, token)
    await ha.connect()
    try:
        entities, devices, areas, states = await asyncio.gather(
            ha.list_entities(),
            ha.list_devices_registry(),
            ha.list_areas(),
            ha.get_states(),
        )
    finally:
        await ha.close()
    return {
        "entities": entities,
        "devices": {d["id"]: d for d in devices},
        "areas": {a["area_id"]: a for a in areas},
        "states": {s["entity_id"]: s for s in states},
    }


def compute_diff(workdir: Path) -> SyncPlan:
    """Compute what's in real HA but not in the twin topology.

    Pure read; no mutation. Fast enough (<100ms typical) to call on
    every mode switch into twin. Raises ``FileNotFoundError`` if
    presets are missing, ``RuntimeError`` if HA is unreachable.
    """
    env_real = workdir / ".env.real"
    topology_path = workdir / ".sandcastle" / "topology.json"

    if not env_real.is_file():
        raise FileNotFoundError(
            f"Missing {env_real}. Run prod-live (or onboard real HA) first."
        )
    if not topology_path.is_file():
        raise FileNotFoundError(
            f"Missing {topology_path}. Run `sandcastle-sim start` once "
            "to seed it."
        )

    env = parse_env(env_real)
    url, token = env.get("HA_URL"), env.get("HA_TOKEN")
    if not url or not token:
        raise RuntimeError(f"{env_real} missing HA_URL or HA_TOKEN.")

    inv = asyncio.run(_fetch_inventory(url, token))
    topology = json.loads(topology_path.read_text())
    have = _existing_entity_ids(topology)

    plan = SyncPlan(
        workdir=workdir,
        topology_path=topology_path,
        topology=topology,
    )
    for ent in inv["entities"]:
        built = _build_entry(ent, inv["states"], inv["devices"])
        if not built or built["entity_id"] in have:
            continue
        plan.additions.append(built)
        area = built["entry"].get("area")
        if area and area not in topology.get("area_names", {}):
            ar = inv["areas"].get(area)
            plan.new_areas[area] = (ar or {}).get("name") or area.replace("_", " ").title()
    return plan


def apply(plan: SyncPlan) -> int:
    """Write the plan's additions back to ``topology.json``."""
    if not plan.has_changes:
        return 0
    area_names = plan.topology.setdefault("area_names", {})
    devices = plan.topology.setdefault("devices", {})
    for slug, name in plan.new_areas.items():
        area_names.setdefault(slug, name)
    for item in plan.additions:
        devices.setdefault(item["domain"], []).append(item["entry"])
    plan.topology_path.write_text(json.dumps(plan.topology, indent=2) + "\n")
    return len(plan.additions)


def seed_entity_ids() -> set[str]:
    """``{f'{domain}.{slug}'}`` for every device in the bundled seed.

    Used by ``strip_demo_inplace`` to identify "demo" entries — anything
    that originated from ``data/seeds/topology.json`` rather than from a
    sync against real HA.
    """
    from . import floorplan as fp
    seed = json.loads(fp._seed_topology_path().read_text())
    out: set[str] = set()
    for domain, items in seed.get("devices", {}).items():
        for it in items or []:
            slug = it.get("slug")
            if slug:
                out.add(f"{domain}.{slug}")
    return out


def strip_demo_inplace(workdir: Path) -> list[str]:
    """Remove bundled-demo device entries from the workdir topology.

    Returns the ``entity_id`` list of what was stripped. The twin
    should mirror your real home, not the demo apartment alongside
    it. Custom entries you added by hand (whose slug doesn't collide
    with any seed device) survive. No-op if the workdir topology
    doesn't exist yet.

    The caller is responsible for then clearing HA's retained
    discovery for these entities (see ``clear_retained_discovery``),
    otherwise the previously-published MQTT config keeps HA's MQTT
    integration showing them.
    """
    topology_path = workdir / ".sandcastle" / "topology.json"
    if not topology_path.is_file():
        return []
    topology = json.loads(topology_path.read_text())
    demo = seed_entity_ids()
    removed: list[str] = []
    for domain, items in list(topology.get("devices", {}).items()):
        kept = []
        for it in items or []:
            slug = it.get("slug")
            if not slug:
                continue
            if f"{domain}.{slug}" in demo:
                removed.append(f"{domain}.{slug}")
            else:
                kept.append(it)
        topology["devices"][domain] = kept
    if removed:
        topology_path.write_text(json.dumps(topology, indent=2) + "\n")
    return removed


def clear_retained_discovery(
    entity_ids: list[str],
    *,
    host: str = "localhost",
    port: int = 1883,
    timeout: float = 3.0,
) -> int:
    """Send empty-retained MQTT discovery payloads to remove entities.

    HA's MQTT integration treats an empty retained config payload as
    "delete this entity." Without this, stripping demo from topology
    leaves the previously-published discovery on the broker so HA
    keeps the entities visible until ``mosquitto`` itself forgets.

    Mirrors the simulator's topic format: each device uses
    ``homeassistant/<domain>/sim_<slug>/config``. Returns count
    cleared; silently skips on connection failure (the broker might
    be down — non-fatal during a mode switch).
    """
    import aiomqtt

    async def _clear() -> int:
        try:
            async with aiomqtt.Client(host, port, timeout=timeout) as mqtt:
                cleared = 0
                for eid in entity_ids:
                    if "." not in eid:
                        continue
                    domain, slug = eid.split(".", 1)
                    topic = f"homeassistant/{domain}/sim_{slug}/config"
                    await mqtt.publish(topic, payload=b"", retain=True)
                    cleared += 1
                return cleared
        except (aiomqtt.MqttError, OSError):
            return 0

    return asyncio.run(_clear())


async def _list_device_ids(mcp_url: str) -> set[str]:
    """Snapshot the live entity_ids the active HA exposes via MCP."""
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client
    async with streamablehttp_client(mcp_url) as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            res = await s.call_tool("list_devices", {})
            blocks = getattr(res, "content", None) or []
            if not blocks:
                return set()
            txt = getattr(blocks[0], "text", None) or "{}"
            return {
                d["entity_id"] for d in json.loads(txt).get("devices", [])
                if d.get("entity_id")
            }


def topology_entity_ids(workdir: Path) -> set[str]:
    """Set of ``domain.slug`` ids the workdir topology currently
    publishes. Used by eval validation."""
    topology_path = workdir / ".sandcastle" / "topology.json"
    if not topology_path.is_file():
        return seed_entity_ids()  # nothing customized → bundled seed
    topology = json.loads(topology_path.read_text())
    out: set[str] = set()
    for domain, items in topology.get("devices", {}).items():
        for it in items or []:
            slug = it.get("slug")
            if slug:
                out.add(f"{domain}.{slug}")
    return out


# Domains an eval suite would reference. Used by `_walk_entity_ids` to
# tell entity references apart from incidental dotted strings.
_EVAL_REF_DOMAINS = {
    "light", "switch", "lock", "cover", "climate", "vacuum",
    "media_player", "scene", "sensor", "binary_sensor",
}


def _walk_entity_ids(obj) -> set[str]:
    """Pull every plausible entity_id out of a parsed eval suite."""
    found: set[str] = set()
    if isinstance(obj, str):
        # Cheap shape filter — `<lowercase_word>.<word_with_underscores>`
        if "." in obj and " " not in obj:
            head, _, tail = obj.partition(".")
            if head in _EVAL_REF_DOMAINS and tail and all(
                c.isalnum() or c == "_" for c in tail
            ):
                found.add(obj)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            # `final_state` keys are entity_ids; walk the value too.
            found |= _walk_entity_ids(k)
            found |= _walk_entity_ids(v)
    elif isinstance(obj, list):
        for v in obj:
            found |= _walk_entity_ids(v)
    return found


def eval_suite_entity_ids(suite_path: Path) -> set[str]:
    """All entity_ids referenced by an eval YAML.

    Doesn't validate the suite — just extracts. Bad YAML returns an
    empty set rather than raising; validation isn't a hard failure
    path.
    """
    import yaml
    try:
        data = yaml.safe_load(suite_path.read_text())
    except Exception:
        return set()
    return _walk_entity_ids(data)


def validate_eval_suite(suite_path: Path, workdir: Path) -> set[str]:
    """Return entity_ids in the suite that the twin topology doesn't have.

    Empty set means the suite is consistent with the current twin
    inventory. Non-empty means those prompts will fail or hallucinate
    targets — typically when the user is on twin mode after stripping
    demo devices but the bundled eval suite still references them.
    """
    if not suite_path.is_file():
        return set()
    referenced = eval_suite_entity_ids(suite_path)
    have = topology_entity_ids(workdir)
    return referenced - have


def wait_for_discovery(
    mcp_url: str,
    expected: set[str],
    timeout: float = 5.0,
) -> tuple[bool, set[str]]:
    """Poll MCP until every entity in ``expected`` is reachable, or timeout.

    Returns ``(all_present, missing)``. Replaces the old fixed 1.5s
    sleep — under load, MQTT discovery can take longer; on idle, we
    return as soon as we see the expected ids.
    """
    import time
    if not expected:
        return True, set()
    deadline = time.monotonic() + timeout
    last_seen: set[str] = set()
    while time.monotonic() < deadline:
        try:
            last_seen = asyncio.run(_list_device_ids(mcp_url))
        except Exception:
            time.sleep(0.25)
            continue
        if expected.issubset(last_seen):
            return True, set()
        time.sleep(0.25)
    return False, expected - last_seen
