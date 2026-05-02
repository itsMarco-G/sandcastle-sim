# Sandcastle Sim

> **Build smart-home AI agents without buying any hardware.**
> A complete simulated smart home — Home Assistant, MQTT broker,
> twenty-three devices across six rooms, a sixteen-tool MCP surface,
> real-time event push, a live floor-plan view — that you can drive
> with natural language in one command.

```bash
pip install sandcastle-sim
sandcastle-sim start                   # brings up the whole kit
# Open http://localhost:8766 in your browser. Click around.
sandcastle-sim "turn off the kitchen counter light"
```

That's the whole getting-started flow. After `start` returns, the
floor plan is in your browser, every device is clickable, and any
agent that speaks MCP — including the built-in one — can drive the
home.

---

## What it gives you

A target your agent can talk to that **looks and behaves like a real
home**:

- **Real Home Assistant + Mosquitto** running in Docker. Not a
  toy mock — the actual production-grade stack a smart-home dev
  would deploy. Your agent's tool calls become genuine HA service
  calls; entity state lives in HA's registry; events fire on HA's
  WebSocket.
- **Twenty-three simulated devices** across six rooms. Dimmable +
  RGB lights, locks, blinds, thermostat, motion / contact / leak /
  smoke sensors, smart plug, robot vacuum, power meter. Devices
  *behave*: motion fires on schedules, temperature drifts toward
  the thermostat target, the vacuum cycles rooms while cleaning,
  the power meter sums active devices.
- **A sixteen-tool MCP surface** built for agents — discovery,
  control, scenes, event history. Versioned, documented, designed
  to be ergonomic for tool-using LLMs (one-shot multi-device
  writes, name-resolved scene IDs, embedded device cheat sheets).
- **Real-time event push** via Server-Sent Events. Door opens, a
  leak fires, a lock changes — your agent gets pushed an event in
  ~150 ms. No polling.
- **A live floor-plan UI** (single HTML file) showing every device
  with state-bound visuals. Lights glow with their actual brightness
  and color. Locks animate. Blinds slide. Sensors pulse on alerts.
  Click any device to control it manually — useful for setting up
  test scenarios.
- **A built-in CLI agent** so you can drive the kit before writing
  any of your own code: `sandcastle-sim "<prompt>"` runs through a
  local Ollama model. Use it to verify the kit, debug your own
  agent, or just demo the thing.

The intended audience: developers building smart-home AI agents who
want to iterate without rigging up real hardware. Runs on your
laptop, a desktop, or a Raspberry Pi 4/5.

---

## Quickstart

You'll need:

- Docker with Compose v2 (Docker Desktop on macOS / Windows;
  `docker.io` from apt on Linux)
- Python 3.10+
- A browser
- (Optional, for the built-in agent) [Ollama](https://ollama.com)
  serving a tool-use model — `ollama pull gemma3:4b` works well

```bash
pip install sandcastle-sim     # one package, one command
sandcastle-sim start           # everything comes up: Mosquitto, HA,
                               #   bootstrap, simulator, MCP server
```

When `start` returns (4–5 s on warm boot, ~30 s on first-ever run
while HA initialises its DB), open the floor plan:

> **http://localhost:8766**

You'll see twenty-three devices laid out across six rooms. Click any
device to toggle it manually — the click goes through HA's service
registry, the same path your agent uses.

When you're ready to drive it with natural language:

```bash
sandcastle-sim "turn off the kitchen counter light"
sandcastle-sim "set up movie night"
sandcastle-sim "make the bedroom mood light a deep red"
sandcastle-sim "save the current state as my evening scene"
sandcastle-sim "what happened in the home recently?"
```

Stop the kit:

```bash
sandcastle-sim stop            # gracefully shuts everything down
```

---

## Two ways to use it

**1. With the built-in CLI agent.** The bare invocation
`sandcastle-sim "<prompt>"` runs through a minimal Ollama + MCP
loop. Source is at
[`src/sandcastle_sim/agent/one_shot.py`](src/sandcastle_sim/agent/one_shot.py)
— ~150 lines, deliberately minimal. Use it to verify the kit
works, debug your own agent, demo the thing, or as a copy-paste
reference for "how do I wire any LLM to MCP tools?"

**2. Point your own agent at the MCP server.** The kit ships a
clean MCP streamable-HTTP endpoint at `http://localhost:8765/mcp/`
plus a sibling SSE event stream at `http://localhost:8765/events`.
Anything that speaks MCP works:

```python
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

async with streamablehttp_client("http://localhost:8765/mcp/") as (r, w, _):
    async with ClientSession(r, w) as session:
        await session.initialize()
        tools = await session.list_tools()  # 16 tools
        # ... wire to Claude / GPT / Gemma / your own model
```

Full integration guide with Anthropic SDK, OpenAI SDK, and raw
streamable-HTTP samples:
[`docs/integrating-your-agent.md`](docs/integrating-your-agent.md).

---

## The agent's tool surface (v0.2)

| Category | Tools |
| --- | --- |
| Discovery | `list_areas`, `list_devices`, `get_device_state` |
| Control | `turn_on`, `turn_off`, `set_light`, `lock`, `unlock`, `set_cover_position`, `set_climate`, `vacuum_control` |
| Scenes | `apply_scene`, `apply_states`, `save_scene`, `delete_scene` |
| Events | `list_recent_events` (poll) + `/events` SSE (push) |

Full signatures, return shapes, and error conventions in
[`docs/tool-contract.md`](docs/tool-contract.md). The contract is
versioned so you can pin against a known surface.

---

## CLI reference

```
sandcastle-sim start                 # bring everything up (the headline command)
sandcastle-sim stop                  # gracefully stop everything
sandcastle-sim status                # show what's running
sandcastle-sim logs [sim|mcp|ha|all] # tail logs

sandcastle-sim "<prompt>"            # bare invocation = run a prompt
sandcastle-sim agent "<prompt>"      # explicit agent subcommand
```

Power-user subcommands for running components individually:

```
sandcastle-sim up        # docker compose up only
sandcastle-sim down      # docker compose down only
sandcastle-sim bootstrap # idempotent HA onboarding
sandcastle-sim sim       # simulator + GUI (foreground)
sandcastle-sim mcp       # MCP server (foreground)
```

Full help: `sandcastle-sim --help`.

---

## Hardware

### Dev machine (laptop or desktop)
The default target. Anything from the last decade with Docker and
Python 3.10+ runs the full stack comfortably:

- **Linux**: native Docker, native Python — fastest path
- **macOS** (Intel or Apple Silicon): Docker Desktop runs HA + MQTT,
  native Python runs the simulator + MCP server
- **Windows**: WSL2 with Docker Desktop's WSL integration
- **Memory budget**: Mosquitto + HA + simulator + MCP server is
  ~750 MB resident. Add ~3.5 GB for a local LLM (Ollama).
- **Cloud agents** (Claude API, OpenAI, anything that speaks MCP)
  sidestep the LLM cost — point your existing agent at this kit's
  MCP URL and you're done.

### Raspberry Pi 5 (8 GB)
A nice second home for it. Everything runs natively:

- Docker Desktop or `docker.io` from apt (~150 MB working set)
- Mosquitto + HA Core: ~600 MB RAM combined
- Simulator + MCP server: ~150 MB
- Optional Ollama with a 4B model (~3.5 GB) for fully-local agents
- **Total**: ~5 GB on a fully-local 8 GB Pi 5, leaving headroom

Tested on Raspberry Pi OS Bookworm 64-bit.

### Raspberry Pi 4 (8 GB)
Workable. Use a smaller model (Gemma 2B, Qwen 1.5B) if running the
LLM locally — Pi 4's CPU is the bottleneck for token throughput.
Cloud agents (Claude API, OpenAI) sidestep this entirely.

### Raspberry Pi 4 (4 GB)
Tight but usable for non-local agents. Skip local LLMs; point a
cloud agent at this kit instead.

---

## Pi-specific notes

- **Headless setup** is the default. The floor-plan GUI is in your
  browser, not on the Pi — point any laptop's browser at the Pi's
  IP. Replace `localhost` with the Pi's address everywhere.
- **SSD / USB boot recommended.** The HA + MQTT containers do
  ~50 MB/h of writes. microSD will work but expect to replace the
  card every couple of years if you leave it running 24/7.
- **Ollama on Pi** runs natively. Install with the standard `curl`
  script; it auto-detects ARM64. Pull a small model first
  (`ollama pull gemma3:2b`) before reaching for the larger ones.
- **Set the model** via env var: `export SANDCASTLE_MODEL=gemma3:2b`.

---

## Try these prompts

```bash
sandcastle-sim "what devices do I have in the kitchen?"
sandcastle-sim "turn on the kitchen counter light"
sandcastle-sim "set every light in the living room to a warm yellow at 70%"
sandcastle-sim "make the bedroom mood light a deep red"
sandcastle-sim "set the temperature to the lowest setting"
sandcastle-sim "open the living room blind halfway"
sandcastle-sim "unlock the front door"
sandcastle-sim "set up movie night"
sandcastle-sim "set the kitchen for cooking — counter light bright and the coffee machine on"
sandcastle-sim "save the current state as my evening scene"
sandcastle-sim "what happened in the home recently?"
```

---

## Repo layout

```
sandcastle-sim/
├── README.md                                ← this file
├── AGENTS.md                                ← orientation for coding assistants
├── pyproject.toml
├── Makefile                                 ← convenience targets (delegate to CLI)
├── docker-compose.yml                       ← Mosquitto + HA
├── docs/
│   ├── architecture.md                      ← system design
│   ├── tool-contract.md                     ← canonical MCP tool surface (v0.2)
│   ├── integrating-your-agent.md            ← code samples for any MCP client
│   ├── extending-the-simulator.md           ← add devices / scenes / tools
│   └── adding-matter.md                     ← swap in a real Matter device
├── ha-config/                               ← HA bootstrap + curated scenes
├── mosquitto/config/mosquitto.conf
├── src/sandcastle_sim/
│   ├── cli.py                               ← entry point for `sandcastle-sim`
│   ├── runtime.py                           ← background-process management
│   ├── agent/                               ← built-in Ollama+MCP one-shot agent
│   ├── simulator/                           ← MQTT device simulator + behaviours
│   ├── mcp_server/                          ← FastMCP server + SSE event push
│   └── data/
│       ├── gui/index.html                   ← floor plan
│       └── seeds/                           ← config seeds for fresh installs
└── scripts/                                 ← bootstrap, normalize, smoke tests
```

---

## Read more

- [`AGENTS.md`](AGENTS.md) — orientation for coding assistants
- [`docs/architecture.md`](docs/architecture.md) — what runs where, why, how it extends
- [`docs/tool-contract.md`](docs/tool-contract.md) — canonical MCP tool surface
- [`docs/integrating-your-agent.md`](docs/integrating-your-agent.md) — connect any MCP-speaking agent
- [`docs/extending-the-simulator.md`](docs/extending-the-simulator.md) — add devices, tools, scenes
- [`docs/adding-matter.md`](docs/adding-matter.md) — swap in real Matter hardware

---

## Status

| Feature | State |
| --- | --- |
| One-command bring-up + graceful shutdown | v0.3 |
| MCP tool surface (control + scenes + events) | v0.2, stable |
| 23 simulated devices + behaviours | stable |
| Floor-plan GUI with click controls | stable |
| Real-time event push (`/events` SSE) | stable |
| Built-in CLI agent (Ollama + MCP) | v0.3 |
| Topology as YAML config | planned (v0.4) |
| Built-in agent testing harness | planned (v0.4) |
| Multiple home presets | planned (v0.4) |
| Matter integration (real hardware) | runbook in `docs/adding-matter.md` |
| `media_player` (speaker control) | reserved name, not implemented |

---

## License

MIT. Hack it. If you build something interesting on top, open an
issue or PR with what you wish was different.
