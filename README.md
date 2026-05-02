# Smart Home Demo

LLM-driven smart home: an agent (running in
[`home_agent_perf`](https://github.com/itsMarco-G/home_agent_perf))
controls a simulated home through Home Assistant + MQTT, with a live
floor-plan view that reflects the agent's actions and the home's
own activity.

The smart-home tool surface is **MCP-native** (Model Context
Protocol, streamable HTTP). The agent uses the official MCP Python
SDK to discover and call tools. Other tool families in the agent
(workout, robot, vision) keep their existing custom-HTTP transport;
smart-home is the first MCP citizen, deliberately, so the demo
shows three protocols side by side.

## Status

Work in progress. See `docs/architecture.md` and
`docs/tool-contract.md` for the design. Code lands in milestones.

## Read first

- `docs/architecture.md` — what runs where, why, and how it
  extends to Matter and beyond
- `docs/tool-contract.md` — the canonical MCP tool surface
  (entity ID format, twelve tools, notification shapes, error
  conventions)

## Layout

```
smart-home-demo/
├── README.md
├── docker-compose.yml     # mosquitto + HA (planned, milestone 3)
├── Makefile               # start/stop everything (planned, milestone 3)
├── ha-config/             # HA bootstrap config (planned, milestone 3)
├── simulator/             # MQTT device simulator (planned, milestone 4+)
├── tools/                 # MCP server (planned, milestone 3)
│   └── smart_home_mcp/
├── gui/                   # Single-file floor plan (planned, milestone 6)
└── docs/
    ├── architecture.md
    ├── tool-contract.md
    ├── adding-matter.md   # planned, milestone 5+
    └── demo-script.md     # planned, milestone 9
```
