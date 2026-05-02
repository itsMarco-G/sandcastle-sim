# Smart Home Demo

A simulated 2-bed-1-bath home that an LLM agent drives in natural
language, with a live floor-plan that reflects every state change in
real time. The agent runs in
[`home_agent_perf`](https://github.com/itsMarco-G/home_agent_perf);
this repository is everything between the agent and the (simulated)
hardware: Home Assistant, an MQTT broker, twenty-three simulated
devices, an MCP server exposing the smart-home tool surface, and the
floor-plan UI.

The smart-home tool layer is **MCP-native** (Model Context Protocol,
streamable HTTP). It's the first MCP citizen in `home_agent_perf`,
which keeps its existing three custom-HTTP backends (workout, robot,
vision) untouched — so the demo shows two protocols side by side
inside one agent.

```
+---------------------+      MCP (streamable HTTP)
|   home_agent_perf   |  +------> tools/smart_home_mcp  -+
|     LLM agent       |  |          (FastMCP server)     |
|                     |  |                               | HA WS
|                     |  +<-- SSE /events --------+      |
+---------------------+                           |      v
                                            +-----+--+   +---------------+
                                            | Home   |   | Home          |
                                            | Agent  |   | Assistant     |
                                            | (push  |   | (Docker)      |
                                            |  alerts|   +-------+-------+
                                            |  to UI)|           | MQTT
                                            +--------+           v
                                                          +-------------+
                                                          |  Mosquitto  |
                                                          |  (Docker)   |
                                                          +------+------+
                                                                 ^
                                                                 |
                                          +----------------------+-----+
                                          |  simulator/  (Python)      |
                                          |  - 23 simulated devices    |
                                          |  - behaviours (motion,     |
                                          |    temperature drift,      |
                                          |    vacuum movement,        |
                                          |    power-meter sum)        |
                                          |  - control HTTP server +   |
                                          |    floor-plan GUI on :8766 |
                                          +----------------------------+
```

## Quick start

You'll need Docker (for Mosquitto + HA), Python 3.10+, and the
[`home_agent_perf`](https://github.com/itsMarco-G/home_agent_perf)
agent installed and able to reach Ollama.

```bash
# 1. Bring up Mosquitto + Home Assistant
make up

# 2. Onboard HA, mint a long-lived token, create areas, set up MQTT
#    integration (writes .env)
make bootstrap

# 3. Set up the Python venv and install the simulator + MCP server
make venv

# 4. Run the MCP server (in one terminal)
make run-mcp                       # http://127.0.0.1:8765/mcp/

# 5. Run the simulator + floor-plan GUI (in another terminal)
make run-sim                       # http://127.0.0.1:8766
```

Then point the agent at the MCP server. In `home_agent_perf/.env`:

```
SMART_HOME_MCP_URL=http://127.0.0.1:8765/mcp/
```

Restart the agent. It auto-registers all eleven tools alongside its
existing tool families.

```bash
make help                          # all targets, one line each
```

## Components and ports

| Process               | Port  | Where    | Purpose                                                |
| --------------------- | ----- | -------- | ------------------------------------------------------ |
| Mosquitto             | 1883  | Docker   | MQTT broker                                            |
| Home Assistant        | 8123  | Docker   | Entity registry, service registry, WebSocket API       |
| Smart-home MCP server | 8765  | Native   | 11 control + discovery tools + `/events` SSE push     |
| Simulator + GUI       | 8766  | Native   | 23 simulated devices, floor-plan UI, demo-trigger API |
| `home_agent_perf`     | 7000  | Native   | The LLM agent (separate repo)                          |

Mosquitto and HA bind to `127.0.0.1` — LAN-trust default, like the
rest of the agent's backends.

## Tool surface (v0.1)

Eleven tools the agent can call, plus an event-buffer tool. Full
contract — descriptions, parameters, return shapes, error conventions
— lives in [`docs/tool-contract.md`](docs/tool-contract.md).

| Category | Tools |
| --- | --- |
| Discovery | `list_areas`, `list_devices`, `get_device_state` |
| Control   | `turn_on`, `turn_off`, `set_light`, `lock`, `unlock`, `set_cover_position`, `set_climate`, `vacuum_control` |
| Events    | `list_recent_events` |

Real-time event push (door / window / leak / smoke / lock / vacuum
state changes) goes through `/events` SSE on the MCP server. The
agent's chat UI renders these as system bubbles, and Piper TTS
speaks them when voice mode is on. Motion is intentionally excluded
from agent-facing alerts — the GUI still renders motion visually.

Media (`media_control`) is reserved but not implemented in v0.1 —
HA's MQTT integration doesn't support `media_player` natively.

## Try these prompts

Open the chat UI (`http://127.0.0.1:7000`) and the floor plan
(`http://127.0.0.1:8766`) side by side, then try:

- *"What devices do I have in the kitchen?"*
- *"Turn on the kitchen counter light."*
- *"Set every light in the living room to a warm yellow at 70%."*
- *"Make the bedroom mood light a deep red."*
- *"Set the temperature to the lowest setting."*
- *"Open the living room blind halfway."*
- *"Unlock the front door."*
- *"Start the vacuum."*
- Click the kitchen leak sensor on the floor plan, then ask: *"What just happened?"*

You can also drive any device by clicking it on the floor plan —
the click goes through HA's service registry, the same path the
agent uses.

## Repo layout

```
smart-home-demo/
├── README.md
├── Makefile                       # up/down/wait-ha/bootstrap/run-mcp/run-sim/...
├── docker-compose.yml             # mosquitto + HA
├── docs/
│   ├── architecture.md            # system design, layering principles
│   ├── tool-contract.md           # canonical MCP tool surface (v0.1)
│   └── adding-matter.md           # runbook for adding a real Matter device
├── ha-config/                     # HA bootstrap config (only configuration.yaml is checked in)
├── mosquitto/config/mosquitto.conf
├── scripts/
│   ├── bootstrap_ha.py            # idempotent HA onboarding (areas, MQTT integration, LLT)
│   ├── normalize_entity_ids.py    # defensive: forces entity_ids to contract slugs
│   ├── smoketest_mcp.py           # MCP discovery tools end-to-end
│   ├── test_light_control.py      # milestone-4 acceptance: light round-trip
│   └── test_milestone7.py         # milestone-7 acceptance: control + behaviours
├── simulator/                     # MQTT device simulator + control HTTP server + GUI host
│   └── src/smart_home_simulator/
│       ├── topology.py            # 23-device source of truth
│       ├── behaviors.py           # motion, temp drift, vacuum movement, power sum
│       ├── control.py             # aiohttp: serves the GUI + /api/demo/trigger
│       └── {lights,switches,locks,covers,climate,sensors,vacuum,...}.py
├── tools/smart_home_mcp/          # FastMCP server
│   └── src/smart_home_mcp/
│       ├── server.py              # 11 tools + /events SSE
│       ├── ha_client.py           # async HA WebSocket client
│       └── events.py              # significant-event classifier + buffer
└── gui/index.html                 # single-file architectural floor plan
```

## Read first

- [`docs/architecture.md`](docs/architecture.md) — what runs where,
  why, and how it extends to Matter and beyond
- [`docs/tool-contract.md`](docs/tool-contract.md) — the canonical
  MCP tool surface (entity ID format, eleven tools, notification
  shapes, error conventions)
- [`docs/adding-matter.md`](docs/adding-matter.md) — runbook for
  swapping in a real Matter device

## Status

| Milestone | What | State |
| --- | --- | --- |
| 1 | `home_agent_perf` audit + tool-contract design | Done |
| 2 | Architecture doc + canonical contract | Done |
| 3 | Mosquitto + HA running, MCP server + discovery tools | Done |
| 4 | Simulator publishing 23 devices, light control E2E | Done |
| 5 | Agent drives lights via natural language | Done |
| 6 | Floor-plan GUI (light glow, every device interactable) | Done |
| 7 | Behaviours + remaining control tools | Done |
| 8 | `list_recent_events` + real-time event push (SSE) | Done |
| — | `media_player` / `media_control` | Deferred (HA limitation) |
| — | Matter device commissioning runbook | See `adding-matter.md` |

## Troubleshooting

| Symptom | Try |
| --- | --- |
| `make up` succeeds but HA is unreachable | `make wait-ha` (HA's first boot is slow) |
| HA's onboarding wizard appears in the browser | `make bootstrap` already ran the wizard via API; ignore the UI prompt |
| Entity IDs in HA have suffixes you didn't write | `make normalize-entities` (defensive cleanup if HA's registry held stale entries) |
| Simulator entities don't show in HA | Check `make logs` for `Invalid config` lines from MQTT discovery |
| Agent boots but doesn't see smart-home tools | Check `SMART_HOME_MCP_URL` is set; the agent retries on every chat turn so wait one prompt |
| Reset everything | `make clean-ha && make down && make up && make bootstrap && make run-mcp && make run-sim` |
