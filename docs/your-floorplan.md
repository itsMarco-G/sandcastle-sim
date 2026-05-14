# Your home in the GUI

Companion to [`your-devices.md`](your-devices.md). That doc was
about *what's in* your home (devices). This is about *how the GUI
groups them*: the room headings, friendly names, and which device
lands under which heading.

By the end of this walkthrough your GUI will show one section per
room in your home, with your devices grouped under each — every
card labelled and live-clickable.

## Two GUI views, picked automatically

The GUI has two layouts. You don't pick — it picks based on which
floor plan you're running:

| Setup | View | Why |
| --- | --- | --- |
| Bundled demo (six curated rooms) | **Floor plan** — SVG, walls and furniture drawn | The demo's layout is fixed, so a pretty plan is worth the effort |
| `prod-live`, `prod-digital-twin`, or any customised setup | **Cards** — one section per room, devices in a wrap-grid | Real homes have ten to forty devices and arbitrary areas; a card grid scales without a spatial design pass |

This walkthrough only covers the **cards view** — what you'll see
the moment you switch out of the bundled demo. A nicer customised
floor-plan rendering may return later as an explicit opt-in; for
now, customised setups always render as cards.

---

## Prerequisites

Same as `your-devices.md`:

- `sandcastle-sim status` shows everything `● UP`.
- A coding agent open in the project root, with
  [`AGENTS.md`](../AGENTS.md) loaded into context.
- The customise-your-devices walkthrough done at least once (so you
  know the prompt-and-refresh rhythm).

You're already in a customised mode if any of these are true:

- You're on `prod-live` or `prod-digital-twin` (run `sandcastle-sim status`
  to check the active mode).
- `<workdir>/.sandcastle/floorplan.json` exists.

If you're still on the bundled demo, switch to `prod-digital-twin`
first (see [`prod-onboarding.md`](prod-onboarding.md)) — the rest
of this doc assumes you're seeing the cards view.

---

## What you control

The cards view reads `<workdir>/.sandcastle/floorplan.json` and the
HA entity registry. Three things you can tune:

1. **Which rooms appear** — every distinct `area` referenced by a
   device becomes a section. Devices with no area land in the
   trailing whole-home strip (climate, vacuum, power).
2. **Each room's heading** — `rooms.<key>.name` is the display
   label. The `<key>` itself stays stable (HA's area registry uses
   it); the display can be anything.
3. **Which device goes where** — every device's `area` field
   chooses its section.

You do **not** need to position devices spatially. Room rectangles
(`x`/`y`/`w`/`h`) are still validated for backwards compatibility,
but the cards view ignores them. Use whatever values
`sandcastle-sim floorplan auto` writes.

---

## Re-laying out

For `prod-live` and `prod-digital-twin`, HA is the source of truth
for areas. When you add a device in HA, assign it to an area there
first, then mirror into the twin or refresh the live view:

```sh
# Twin: sync new real-HA devices into the twin topology
sandcastle-sim prod-sync

# Either mode: redo device → area mapping from the live entity list
sandcastle-sim floorplan auto --force
```

`--force` re-runs the placement for every device, including ones
already in `floorplan.json`. Without it, only new devices get
placed — handy when you're nudging a single addition without
disturbing what you already have.

Refresh the GUI (`http://localhost:8766`, **Ctrl+Shift+R** /
**Cmd+Shift+R**) and the new sections appear.

---

## Renaming a room heading

The display label for a room comes from `rooms.<key>.name`. Ask
your agent:

> In `.sandcastle/floorplan.json`, change the `hallway` room's
> display name to "Entryway".

(or edit the file directly). Hard-refresh; the heading updates.

Don't change the **key**. Keys are what HA's area registry and the
agent's `list_devices` rely on; renaming a key requires
re-registering the area in HA and re-routing every device — a
bigger flow than this walkthrough covers.

---

## Moving a device to a different room

In the cards view, this is purely a question of which area the
device's HA entity sits in.

For `prod-live` and `prod-digital-twin`: change the area in HA
(Settings → Devices → pick the device → Area), then
`sandcastle-sim floorplan auto --force` and refresh. The card
moves to the new section.

For a customised demo (workdir floorplan.json edited by hand): edit
the device's `area` field in `floorplan.json` directly, then
refresh — no HA round-trip needed since you're not in prod mode.

---

## Config sub-entities

Some HA integrations (notably Tapo lights) expose multiple
entities per physical device — the user-facing one (`light.x`)
plus a handful of internal switches (`switch.x_auto_update_enabled`,
`switch.x_smooth_transitions`). The cards view renders them all,
which clutters a room with a single physical bulb.

If they bother you, ask your agent to strip them from
`floorplan.json`:

> Remove every device in `.sandcastle/floorplan.json` whose
> entity_id matches `*_auto_update_enabled`, `*_smooth_transitions`,
> or `*_led`.

The simulator and the agent's tool surface still see them in HA;
they just don't render as cards.

---

## Reset to the demo

```sh
rm .sandcastle/floorplan.json
```

Hard-refresh the browser. The bundled demo's floor-plan view
returns.

---

## Where to go next

- **Add devices** to your home — see Task 3 of
  [`your-devices.md`](your-devices.md). `floorplan auto` slots
  them into the right room sections automatically.
- **Plug in real devices.** Now that the GUI mirrors your home's
  rooms, [`adding-matter.md`](adding-matter.md) wires real Matter
  hardware onto it.
- **Add a curated scene.** A "movie night" that dims the right
  lights for *your* devices, not the demo's.

---

## Troubleshooting

| Symptom | Likely cause |
| --- | --- |
| A device is in the wrong section | Its HA `area` doesn't match where you expected. For prod modes, fix in HA → `floorplan auto --force` → refresh. For a hand-edited workdir, edit the device's `area` in `floorplan.json` directly. |
| A room is missing | No device references that area. The cards view only renders sections that have devices; empty rooms are skipped. |
| GUI still shows the SVG floor plan | The workdir copy doesn't exist yet — you're being served the bundled seed. `prod-digital-twin` / `prod-live` writes one on first run; for a hand-customised demo, copy `floorplan.json` into `<workdir>/.sandcastle/`. |
| Cards say "MQTT" but a device is Matter/Zigbee | The protocol badge defaults to MQTT unless the integration surfaces a `protocol` attribute. Cosmetic only. |
| Cluster of cards per physical bulb | Tapo-style multi-entity integration. See "Config sub-entities" above. |

---

## See also

- [`your-devices.md`](your-devices.md) — adding and moving devices.
- [`floorplan.md`](floorplan.md) — schema reference, vocabulary,
  persistence model.
- [`AGENTS.md`](../AGENTS.md) — the agent's runbook for both modes.
