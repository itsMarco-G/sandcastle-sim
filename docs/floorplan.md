# Floor-plan reference

The file `floorplan.json` shapes the GUI's view of the home. There
are two storage locations:

- **Bundled seed:** `src/sandcastle_sim/data/seeds/floorplan.json`.
  Read-only from the user's perspective; updated by `git pull` and
  `pip install --upgrade`. This is the demo six-room apartment.
- **Your home:** `<workdir>/.sandcastle/floorplan.json`. Editable;
  survives package updates. Written by `sandcastle-sim floorplan auto`
  (or by hand) for prod-live, prod-digital-twin, or any customised
  demo.

The control server resolves the active path on every request:
workdir copy if it exists, else the seed.

---

## 1. Which fields drive which view

The same schema serves two renderers. Which fields matter depends
on which path the control server resolves to:

| Renderer                       | When                                                                    | Uses                                                                                          |
| ------------------------------ | ----------------------------------------------------------------------- | --------------------------------------------------------------------------------------------- |
| **SVG floor plan**             | Active file is the bundled seed (no workdir copy)                       | `viewbox`, `rooms.<key>.{x,y,w,h}`, `rooms.<key>.name`, `devices.<eid>.{area,type,x,y}`       |
| **Cards (one section / room)** | Active file is the workdir copy (prod-live, prod-digital-twin, custom)  | `rooms.<key>.name`, `devices.<eid>.{area,type}`. Rectangles still validated but not rendered. |

Both renderers need each device's `area` to point at a key that
exists in `rooms`. The schema validator enforces that and the
bounds checks regardless of which renderer will pick up the file
— so `floorplan auto` keeps writing valid coordinates even though
the cards view ignores them.

---

## 2. Schema

```jsonc
{
  "version": 1,
  "viewbox": [0, 0, 1100, 720],     // SVG canvas — match if you change the demo's room layout
  "rooms": {
    "kitchen": {
      "x": 0, "y": 330,             // top-left in canvas coords
      "w": 350, "h": 270,           // size
      "name": "Kitchen"             // section heading (cards) / on-plan label (SVG)
    }
    // ... one entry per room
  },
  "devices": {
    "light.kitchen_counter": {
      "area": "kitchen",            // must match a key in `rooms`
      "type": "light",              // see table in §3
      "x": 100, "y": 80             // room-local pixels (SVG view only)
    },
    "climate.home_thermostat": {
      "area": null, "type": "climate"   // whole-home — render in the info bar
    }
    // ... one entry per device
  }
}
```

Optional fields:

- `backdrop` (string filename) — historical; only honoured by the
  SVG renderer. Leave unset.
- `view` is **not** a field you set. The endpoint computes it
  per-request from which path was resolved.

Validation happens server-side on every `/api/floorplan` fetch. If
the file is malformed, the GUI shows an error banner. The validator
enforces:

- every device's `area` exists in `rooms` (or is `null`)
- every room device has numeric `x` and `y`
- `(x, y)` lies inside the device's room rect
- rooms have positive `w` / `h`

Quick parse check:

```bash
.venv/bin/python -c "
from sandcastle_sim.floorplan import load_floorplan, resolve_floorplan_path
data = load_floorplan(resolve_floorplan_path())
print('OK —', len(data['devices']), 'devices')
"
```

---

## 3. Auto-layout: `sandcastle-sim floorplan auto`

```bash
sandcastle-sim floorplan auto            # places only new devices
sandcastle-sim floorplan auto --force    # re-lays out everything
```

Reads the live device inventory from the MCP server, maps each
entity to a floor-plan type, assigns its `area` from HA's area
registry, and writes coordinates from deterministic priors:

| Type                          | Default placement                                   |
| ----------------------------- | --------------------------------------------------- |
| `light`                       | spread along the upper third of the room            |
| `temp`                        | low-left interior wall                              |
| `motion`                      | mid-room, spread horizontally                       |
| `contact`                     | along the bottom edge (typically a door / window)   |
| `leak`                        | low-right corner                                    |
| `smoke`                       | top edge, spread horizontally                       |
| `lock`                        | mid-height, near the entry wall                     |
| `cover`                       | top edge of the room (windows are usually high)     |
| `switch`                      | mid-height, near a side wall                        |
| `climate` / `power` / `vacuum`| not placed; render in the info bar                  |

For the bundled-demo workflow these coordinates govern where the
icon appears on the SVG floor plan; for cards-view setups the
coordinates are written for schema parity but the GUI doesn't read
them — it groups devices by `area` and renders a wrap-grid per
room.

---

## 4. Persistence

| Location                                       | Role                                                                       | Persists across `git pull` / `pip upgrade` |
| ---------------------------------------------- | -------------------------------------------------------------------------- | ------------------------------------------ |
| `data/seeds/floorplan.json` (in the package)   | Bundled demo, read-only.                                                   | n/a — gets updated.                        |
| `<workdir>/.sandcastle/floorplan.json`         | Your home. Written by `floorplan auto` or hand-edited.                     | yes — outside the package.                 |
| `<workdir>/.sandcastle/images/<file>`          | Backdrop image directory (historical; only the SVG renderer reads from it).| yes.                                       |

The control server picks the workdir copy if it exists, else the
bundled seed:

- Fresh install, no customisation → workdir empty → SVG floor plan
  renders the demo.
- After `floorplan auto` (or any prod-mode switch) → workdir copy
  exists → cards view renders.
- Reset to demo? `rm <workdir>/.sandcastle/floorplan.json` and the
  next request falls back to the seed.

**The package is never written to** by any sandcastle command. The
demo is, by construction, indelible. Your home is, by construction,
durable.

(Same model applies to `topology.json` — see
[`your-devices.md`](your-devices.md) for adding device instances.)

---

## See also

- [`your-floorplan.md`](your-floorplan.md) — user-facing walkthrough
  for the cards view's room headings and device→area mapping.
- [`extending-the-simulator.md`](extending-the-simulator.md) — adding
  new device *types* (renderers, simulator classes).
- [`adding-matter.md`](adding-matter.md) — the Matter onboarding flow,
  which uses `floorplan auto` to place new real devices.
- [`AGENTS.md`](../AGENTS.md) — coding-agent orientation for the repo
  as a whole.
