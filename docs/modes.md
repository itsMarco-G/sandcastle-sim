# Modes

Sandcastle runs in one of three modes. The active mode is whichever
HA URL is set in `<workdir>/.env`; the mode-switching CLI just swaps
that file and restarts MCP + the simulator against it. The browser
tab stays open across switches — hard-refresh to see the new entity
list.

```
sandcastle-sim status     # tells you the current mode + active HA URL
```

---

## demo

Default after `sandcastle-sim start`. The agent talks to the bundled
Docker HA, which receives the simulator's ~22 MQTT-discovered
devices. No real-world side effects.

Use when:

- You're learning the kit.
- You're running `sandcastle-sim eval` (the eval command always
  switches into demo for the duration of the run and restores your
  mode at the end).
- You don't have HA running on real hardware yet.

---

## digital-twin

```
sandcastle-sim prod-digital-twin
```

The agent talks to the same Docker HA, but the topology has been
replaced with a mirror of your real HA's inventory. Same friendly
names, same areas, same domains as your real home — driven by
simulator code so toggles can't reach anything physical.

Use when:

- You want to exercise an agent against your real home's *shape*
  without risk of toggling real devices.
- You've added a new real device and want to see how the agent
  handles it before going live.
- You're tuning prompts, tool descriptions, scene logic, or
  comparing agent behaviour across model swaps.

`prod-digital-twin` runs `prod-sync` automatically on every switch
(suppress with `--no-sync`), so the twin stays close to real HA
without manual fuss.

---

## live

```
sandcastle-sim prod-live
```

The agent talks to your real Home Assistant. Tool calls hit real
devices.

Use when:

- The agent has been validated against the twin.
- You're driving it hands-on with a kill switch handy.

**The planned safety-guard stack isn't fully wired yet.** Today,
live mode forwards the agent's tool calls without a runtime guard
composing forbidden-heat / allowlist / rate-limit / first-touch
checks. The forbidden-heat detector exists as a pure detector; the
allowlist file format exists as a starter template — the composition
layer is the next iteration. Personal interactive use is fine;
leaving an autonomous agent in live mode unattended is not yet
recommended.

See [`prod-profile-design.md`](prod-profile-design.md) and
[`security.md`](security.md) for the full design and threat model.

---

## Lifecycle

```
sandcastle-sim start             # comes up in demo
sandcastle-sim prod onboard      # one-time: connect to real HA, mint token
sandcastle-sim prod-digital-twin # switch — agent now drives the twin mirror
sandcastle-sim prod-live         # switch — agent now drives real HA
sandcastle-sim prod-digital-twin # switch back any time; twin survives
```

Each switch is a few seconds: MCP + the simulator restart against a
different env. The Docker stack (HA + Mosquitto) stays up the whole
time.

---

## `prod-sync`

```
sandcastle-sim prod-sync             # apply
sandcastle-sim prod-sync --dry-run   # see what would change
```

Brings new real-HA controllable devices into the twin's topology.
Without it, the twin's entity list freezes at the moment you last
synced — adding a real bulb in HA later doesn't make it appear in
the twin.

The check is cheap (~80 ms) and runs automatically on every switch
into twin or live, so you'll rarely call `prod-sync` directly. Reach
for it when:

- You want to dry-run what would be added.
- You're staying in twin mode and want to refresh the topology
  without a mode switch.

`prod-sync` only *adds*. It never removes a device that exists in
the twin but no longer in real HA, and twin mode strips the bundled
demo's 22 devices on the first switch so the topology is a clean
mirror of just your home.

---

## Mode-switching mechanics

Three env files live in the workdir:

| File | Points at | Owner |
| --- | --- | --- |
| `.env` | The currently active HA. The simulator and MCP read this. | Whichever mode you last switched into. |
| `.env.real` | Your real HA (URL + long-lived token). | Written by `prod onboard`. |
| `.env.twin` | The Docker HA (URL + bootstrap-minted token). | Written by `bootstrap` / `start`. |

`prod-digital-twin` copies `.env.twin` to `.env`; `prod-live` copies
`.env.real` to `.env`. `sandcastle-sim status` reads `.env`'s URL
and matches it against the others to display the current mode.

---

## Returning to demo

There's no `sandcastle-sim demo` command. To go back to the bundled
22-device demo from twin or live, remove the workdir copies that
make the customised topology the source of truth, and restart:

```sh
rm <workdir>/.sandcastle/floorplan.json
rm <workdir>/.sandcastle/topology.json
sandcastle-sim stop && sandcastle-sim start
```

The next `start` reseeds from the read-only bundled defaults. Your
`.env.real` / `.env.twin` are not touched, so a subsequent
`prod-digital-twin` will pull your real-HA inventory back in.

---

## Current state of each layer

Honest status as of the `digital-twin-modes` branch:

| Layer                                                            | Status                                                                                                |
| ---------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| `prod onboard` wizard                                            | **Implemented.**                                                                                      |
| Demo + twin + live mode switching (MCP + simulator + GUI)        | **Implemented.** All three modes reach the right HA.                                                  |
| `prod-sync` (mirror real HA into twin)                           | **Implemented.** Auto-runs on every switch; manual + dry-run also work.                               |
| Cards view in the GUI for any customised setup                   | **Implemented.** SVG floor plan stays as the bundled-demo look.                                       |
| Forbidden-heat detector (Tier 1)                                 | **Implemented** as a pure detector. Not yet wired into the runtime guard.                             |
| Allowlist file format                                            | **Starter template only.** Loader / validator not yet written.                                        |
| Runtime authorization guard (forbidden → danger → allowlist → rate limit → first-touch) | **Not yet built.** Detector + state primitives exist; the composition layer is the next iteration.    |
| `prod status` / `prod dev` / `prod lock` (mode model)            | **Not yet built.** State file exists, CLI surface not yet wired.                                      |
| `prod token rotate`                                              | **Not yet built.** Workaround: re-run `prod onboard --reonboard`.                                     |
| `prod audit`                                                     | **Not yet built.**                                                                                    |

The headline: onboarding works end-to-end, the agent reaches real
HA via live mode, but it does so without the safety-guard
composition layer. That's deliberate ordering — we built the
detector and state primitives first; the guard that composes them
is the next iteration.

---

## See also

- [`prod-onboarding.md`](prod-onboarding.md) — first-time HA +
  sandcastle wizard walkthrough.
- [`prod-profile-design.md`](prod-profile-design.md) — full design
  of the prod profile.
- [`security.md`](security.md) — threat model.
- [`your-floorplan.md`](your-floorplan.md) — how the GUI reflects
  whichever mode you're in.
