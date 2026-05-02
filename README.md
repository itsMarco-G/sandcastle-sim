# Sandcastle Sim

> **A pip-installable smart-home sandbox for AI agents.**
> Twenty-three simulated devices, real Home Assistant + MQTT, a
> sixteen-tool MCP server, real-time event push, a built-in
> CLI agent — and you can drive it with one command.

```
pip install sandcastle-sim

sandcastle-sim up           # Mosquitto + Home Assistant (Docker)
sandcastle-sim bootstrap    # idempotent HA onboarding
sandcastle-sim mcp &        # MCP server  (port 8765)
sandcastle-sim sim &        # simulator + GUI (port 8766)

sandcastle-sim "turn off the kitchen counter light"
```

> *"The kitchen counter light is now off."*

That last command is the dev-friendly path: pip-install the kit,
run any prompt, see it land. Open `http://localhost:8766` in your
browser to watch the floor plan react in real time.

Built for **general developers building smart-home AI agents**.
Runs on your dev machine (Linux, macOS, WSL2) and is tuned for
**Raspberry Pi 4 (8 GB) / Pi 5** if you want a dedicated home for
it. Same commands either way.

---

## Two ways to use it

**1. With the built-in CLI agent (one command, Ollama-backed):**

```bash
sandcastle-sim "set up movie night"
sandcastle-sim "save the current state as my evening scene"
sandcastle-sim "what happened in the home recently?"
```

The built-in agent is intentionally minimal — ~150 lines wrapping
Ollama's tool-use API around the MCP server. Read it as a reference
for "how do I wire MCP to my LLM?" — the source is at
[`src/sandcastle_sim/agent/one_shot.py`](src/sandcastle_sim/agent/one_shot.py).
For real-world agent work, see option 2 below.

**2. Point your own agent at the MCP server:**

```python
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

async with streamablehttp_client("http://localhost:8765/mcp/") as (r, w, _):
    async with ClientSession(r, w) as session:
        await session.initialize()
        tools = await session.list_tools()  # 16 tools
        # ... wire to Claude / GPT / Gemma / your own model
```

Full integration guide with code samples for the Anthropic SDK,
OpenAI SDK, raw streamable-HTTP, and the SSE event stream:
[`docs/integrating-your-agent.md`](docs/integrating-your-agent.md).

---

## What you get

### The agent's tool surface (v0.2)

| Category | Tools |
| --- | --- |
| Discovery | `list_areas`, `list_devices`, `get_device_state` |
| Control | `turn_on`, `turn_off`, `set_light`, `lock`, `unlock`, `set_cover_position`, `set_climate`, `vacuum_control` |
| Scenes | `apply_scene`, `apply_states`, `save_scene`, `delete_scene` |
| Events | `list_recent_events` (poll) + `/events` SSE (push) |

Full signatures, return shapes, and error conventions in
[`docs/tool-contract.md`](docs/tool-contract.md). The contract is
versioned so you can pin against a known surface.

### Twenty-three simulated devices

Across six rooms (master bedroom, second bedroom, bathroom, hallway,
kitchen, living room): dimmable + RGB lights, locks, blinds,
thermostat, motion / contact / leak / smoke sensors, smart plug,
robot vacuum, power meter. Plus four curated scenes
(`movie_night`, `cozy_bedroom`, `morning_kitchen`, `goodnight`).

Devices have realistic behaviour: motion fires on schedules,
temperature drifts toward the thermostat target, the vacuum cycles
rooms while cleaning, the power meter sums active devices. Enough
variability to test agent reasoning without making demos
unreproducible (`BEHAVIOR_SEED` env var pins the random walk).

### Live visual feedback

A single-file architectural floor plan
([`src/sandcastle_sim/data/gui/index.html`](src/sandcastle_sim/data/gui/index.html))
renders every device with state-bound visuals: lights glow with
their brightness and RGB color, locks animate, blinds slide, sensor
icons pulse on alerts. A side panel shows the last 10 significant
events as they happen. Devices are clickable for manual demo
control — the click goes through HA's service registry, the same
path your agent uses.

### Real-time event push

When a door opens, a leak fires, or a lock changes state, the MCP
server pushes a `home_event` SSE frame to subscribed consumers
within ~150 ms. Motion is intentionally excluded from this stream
to avoid alert fatigue. Full payload shape and consumption code
samples in `docs/integrating-your-agent.md`.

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
- **Set the model** via env var so the bare CLI invocation picks it up:
  `export SANDCASTLE_MODEL=gemma3:2b`.

---

## CLI reference

```
sandcastle-sim "<prompt>"           # bare invocation = run a prompt
sandcastle-sim agent "<prompt>"     # explicit agent subcommand

sandcastle-sim up                   # docker compose up -d
sandcastle-sim down                 # docker compose down
sandcastle-sim bootstrap            # idempotent HA onboarding
sandcastle-sim sim                  # simulator + GUI (foreground)
sandcastle-sim mcp                  # MCP server (foreground)
sandcastle-sim status               # what's running on the demo's ports

sandcastle-sim --help               # everything
```

Agent subcommand options:

```
--mcp-url URL          MCP server (default: http://localhost:8765/mcp/)
--ollama-base-url URL  Ollama OpenAI-compat endpoint (default: localhost:11434/v1)
--model NAME           model id (default: gemma3:4b; or SANDCASTLE_MODEL env var)
--max-iterations N     LLM iteration ceiling (default: 6)
-q, --quiet            don't print the live tool-call trace
-v, --verbose          print iteration / tool count after the response
```

---

## Try these prompts

With the kit running and Ollama serving a tool-use model:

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

You can also drive any device by clicking it on the floor plan —
the click goes through HA's service registry, the same path your
agent uses.

---

## Repo layout

```
sandcastle-sim/
├── pyproject.toml                          ← top-level package
├── README.md                               ← this file
├── AGENTS.md                               ← orientation for coding assistants
├── Makefile                                ← convenience targets (delegate to CLI)
├── docker-compose.yml                      ← Mosquitto + HA
├── docs/
│   ├── architecture.md                     ← system design, layering principles
│   ├── tool-contract.md                    ← canonical MCP tool surface (v0.2)
│   ├── integrating-your-agent.md           ← code samples for any MCP client
│   ├── extending-the-simulator.md          ← add devices / scenes / tools
│   └── adding-matter.md                    ← swap in a real Matter device
├── ha-config/                              ← HA bootstrap + curated scenes
├── mosquitto/config/mosquitto.conf
├── src/sandcastle_sim/
│   ├── cli.py                              ← entry point for `sandcastle-sim`
│   ├── agent/                              ← built-in Ollama+MCP one-shot agent
│   ├── simulator/                          ← MQTT device simulator + behaviours
│   ├── mcp_server/                         ← FastMCP server + SSE event push
│   └── data/
│       ├── gui/index.html                  ← floor plan
│       └── seeds/                          ← config seeds for pip-installed users
└── scripts/
    ├── bootstrap_ha.py                     ← idempotent HA onboarding
    ├── normalize_entity_ids.py             ← defensive entity-id cleanup
    ├── smoketest_mcp.py                    ← MCP discovery test
    ├── test_light_control.py               ← acceptance: light round-trip
    └── test_milestone7.py                  ← acceptance: control + behaviours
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
| `pip install sandcastle-sim` | v0.3 |
| MCP tool surface (control + scenes + events) | v0.2, stable |
| 23 simulated devices + behaviours | stable |
| Floor-plan GUI | stable |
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
