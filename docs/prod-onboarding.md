# Prod onboarding — for first-time HA users

This walks you from "I have no smart home" to "sandcastle-sim agent is
talking to a real Home Assistant on my LAN, under the guard rails
described in `docs/security.md`."

The doc is in **two parts**:

1. **Part 1 — Set up HA and add a device.** Get HA running on a small
   computer, then create five virtual entities through HA's UI. No
   purchases, no yaml editing.
2. **Part 2 — Onboard sandcastle-sim.** Generate a token, run the
   wizard. **This part is identical whether you came from Part 1 or
   already had HA** — if you've got HA + at least one entity, skip
   straight to Part 2.

> [!NOTE]
> This work is on the `prod-profile-design` branch and not yet merged
> to `main`. Run `git checkout prod-profile-design` before starting.
> The `prod onboard` command is implemented; most other `prod`
> subcommands (status, dev, allowlist edit, audit, etc.) are scaffolded
> in the design doc but not yet built. See
> [What's next](#whats-next-and-whats-not-yet-built) for the honest
> state of things.

**Estimated time:** ~1.5 hours of actual hands-on work, plus shipping
if you order an HA host.
**Estimated cost:** £100 one-off for the HA host, or £0 if you repurpose
a spare machine. No smart-device purchases required.

---

## What you'll need

### Hardware (pick one path)

| Path | Best for | Approx. cost (UK) |
|---|---|---|
| **Home Assistant Green** | Absolute beginners. Plug-and-play. Made by the HA team. | ~£100 |
| **Raspberry Pi 5 (8GB) + power supply + SSD or microSD + case** | Slightly cheaper, more flexible later. | ~£100–£120 |
| **An old laptop / NUC / mini-PC running 24/7** | Free if you have one lying around. Slightly more setup. | £0 |
| **A VM on your main computer** | Cheapest. Big caveat below. | £0 |

> [!WARNING]
> If you put HA in a VM on your main computer, **the VM has to stay
> running** for the agent to do anything. Most laptops sleep when the
> lid closes. This is fine for testing but unsuitable as a permanent
> home — eventually move to dedicated hardware.

### Devices to verify against

The wizard's first-run verification needs at least one safe entity in
HA. **No purchases needed** — Phase 2 walks you through creating five
virtual entities through HA's Helpers UI in about five minutes.
Optional hardware and template-light upgrades are described under
[Going further](#going-further) at the end.

### A network

HA needs to be on the same LAN as the machine you'll run sandcastle-sim
from. Wired ethernet is preferred for the HA host; Wi-Fi is fine for
your laptop.

---

# Part 1 — Set up HA and add a device

End of Part 1: you have HA running on its own machine and five virtual
entities visible in HA's UI. From the system's POV you are now an
"existing HA user with one device", and Part 2 is the same for you as
for someone who skipped Part 1.

## Phase 1: Get Home Assistant running

> [!IMPORTANT]
> sandcastle-sim **does not install or manage HA**. We point you at the
> official HA install path and meet you on the other side.

### Phase 1a — Install HAOS

Follow the official HA install guide. It's authoritative and updated
every release; we won't duplicate it here:

- <https://www.home-assistant.io/installation/>

Pick **Home Assistant Operating System (HAOS)** if at all possible. If
you're on a Pi, the page walks you through writing HAOS to an SD card
with the Raspberry Pi Imager. If you bought HA Green, plug it into
ethernet and power, and that's it.

### Phase 1b — First-boot wizard

After 5–10 minutes, HA boots. From your laptop, browse to:

    http://homeassistant.local:8123

If `homeassistant.local` doesn't resolve (some routers don't do mDNS),
find the device's IP in your router's admin page and use that instead.

The first-boot wizard asks you to:

- Create your account (username + password — this is your HA admin login).
- Set your location, timezone, and units.
- Optionally: name your home and pick a system of measurement.

When you reach the dashboard, HA will scan your network and may detect
devices automatically. For now, click "Skip" or "Finish" — we'll add a
device deliberately in Phase 2.

> [!NOTE]
> Bookmark `http://homeassistant.local:8123` (or the IP). You'll come
> back to it for the token step.

### Phase 1c — Confirm version

In HA, go to **Settings → About** (bottom of the sidebar, then About).
Note the version number. sandcastle-sim's prod profile requires
**HA 2025.1 or newer**. Anything older will be refused at onboarding —
better to upgrade now (HA → Settings → System → Updates) than to be
stuck later.

---

## Phase 2: Add virtual devices

The wizard refuses to complete onboarding without at least one safe
entity in HA. We give it five — all virtual, all togglable, no
purchases — through HA's built-in Helpers UI.

In HA, go to **Settings → Devices & Services → Helpers tab**. Click
**Create Helper** and choose **Toggle** for each of the following.
Use these names exactly so the wizard's verification picks something
sensible and the allowlist examples later in this doc match your
install:

| Helper name           | Entity ID it creates              |
|-----------------------|-----------------------------------|
| `Kitchen lights`      | `input_boolean.kitchen_lights`    |
| `Living room lights`  | `input_boolean.living_room_lights`|
| `Bedroom lights`      | `input_boolean.bedroom_lights`    |
| `Hall lights`         | `input_boolean.hall_lights`       |
| `Away mode`           | `input_boolean.away_mode`         |

That's it. Five entities, all togglable, none of them real, none of
them dangerous. The wizard will pick one of them for a read-only
verification round-trip — proving your token, the REST API, and the
WebSocket all work, without touching any physical hardware.

> [!NOTE]
> "Read-only verification" sounds weaker than it is. It proves every
> security-critical part of the connection: token authenticates, REST
> reads succeed, WebSocket subscribes. The only thing it doesn't prove
> is that you can *see* a physical state change — and for a virtual
> entity, there's nothing physical to see anyway. Hardware and
> template-light upgrades are described under [Going further](#going-further)
> at the end.

You're done with Part 1. From here, the rest of the doc is the same
for everyone — first-time tester or seasoned HA user alike.

---

# Part 2 — Onboard sandcastle-sim

You're here either because you finished Part 1, or because you already
had HA running with at least one entity. Either way, this part is the
same.

## Phase 3: Create an access token

In HA:

1. Click your username in the bottom-left corner.
2. Choose the **Security** tab.
3. Scroll to **Long-Lived Access Tokens**.
4. Click **Create Token**.
5. Name it `sandcastle-sim` (or whatever helps you remember).
6. **Copy the token immediately** — HA only shows it once. If you lose
   it you can revoke and create a new one, but you can't see this one
   again.

> [!WARNING]
> This token is bearer-equivalent. Anyone holding it can control your
> HA fully. Don't paste it into chats, screenshots, git commits, or
> public log files. The wizard stores it at `~/.sandcastle/<label>/.env`
> with `chmod 600` and refuses to start if those perms are loosened.

Keep the token on your clipboard for Phase 4.

---

## Phase 4: Run `sandcastle-sim prod onboard`

On the laptop you'll run sandcastle-sim from (must be on the same LAN
as HA):

```bash
git clone https://github.com/itsMarco-G/sandcastle-sim.git
cd sandcastle-sim
git checkout prod-profile-design
python -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/sandcastle-sim prod onboard
```

The wizard runs you through these prompts:

### URL

```
URL of your Home Assistant [http://homeassistant.local:8123]:
```

Press Enter to accept the default, or type your HA's URL/IP. The wizard
hits `/api/` unauthenticated and expects a 401 back — that's HA saying
"I'm here, please authenticate". If you get an error here, see
[Troubleshooting](#troubleshooting) below.

### Token

```
Token: ••••••••
```

Paste your token (input is hidden). The wizard hits `/api/` with the
token, expects a 200, then reads the version from `/api/config`. Token
rejected, version too old, or some other failure: clear error message,
prompt to retry or abort.

### Label

```
Give this house a short label (lowercase, no spaces) [home]:
```

This is the directory name under `~/.sandcastle/`. Press Enter to use
`home`, or pick something like `cottage` if you'll have multiple HA
instances later.

### Verification

If your HA contains only virtual entities (the Part 1 default), the
wizard does a read-only round-trip:

```
Quick verification: confirm the full read/write path works.
  No safe writable lights found; doing a read-only round-trip
  against input_boolean.kitchen_lights.
OK to proceed? [Y/n]:
```

If your HA contains at least one `light.*` entity (because you
followed one of the upgrade paths under [Going further](#going-further),
or because you already had a real bulb), the wizard does a full
toggle/revert against that light. Either path is enough to complete
onboarding.

### Files written

```
Done. Wrote:
  ~/.sandcastle/home/.env                  (chmod 600)
  ~/.sandcastle/home/profile.yaml
  ~/.sandcastle/home/prod-allowlist.yaml   (empty — default-deny)
  ~/.sandcastle/home/prod-floorplan.yaml
  ~/.sandcastle/home/state.json            (mode: locked)
  ~/.sandcastle/home/README.md
```

Read `~/.sandcastle/home/README.md` — it's autogenerated and summarises
this profile.

---

## Phase 5: Edit your allowlist

Onboarding writes a **default-deny** allowlist. Until you edit it,
nothing is permitted to write through the agent — that's the design.
Open it:

```bash
$EDITOR ~/.sandcastle/home/prod-allowlist.yaml
```

The file is heavily commented. To allow the five entities you created
in Phase 2, scroll to the `entities:` section and replace it with:

```yaml
entities:
  input_boolean.kitchen_lights:
    services: [turn_on, turn_off, toggle]
  input_boolean.living_room_lights:
    services: [turn_on, turn_off, toggle]
  input_boolean.bedroom_lights:
    services: [turn_on, turn_off, toggle]
  input_boolean.hall_lights:
    services: [turn_on, turn_off, toggle]
  input_boolean.away_mode:
    services: [turn_on, turn_off, toggle]
```

Save. The agent can now toggle that one specific light, and only that
one. Add more entities as you decide to trust them.

> [!IMPORTANT]
> **Do not allowlist locks, alarms, garages, or covers on day 1.**
> They're Tier-2 danger domains: even adding them to `entities:`
> requires also setting `i_understand_<domain>: true` at the top of
> the file. Live with lights for a week or two before considering it.
> See `docs/security.md` §5.2 for the rationale.

---

## What's next (and what's not yet built)

Honest status as of this branch:

| Component | Status |
|---|---|
| `prod onboard` (the wizard) | **Implemented** — what you just ran. |
| Forbidden-heat detector (Tier 1) | **Implemented** as a pure detector. Not yet wired into a runtime guard, because the guard doesn't exist yet. |
| Allowlist file format | **Implemented** as a starter template. Loader / validator not yet written. |
| `prod status` | Not yet built. |
| `prod dev` / `prod lock` (mode model) | State file exists, CLI surface not yet built. |
| `prod token rotate` | Not yet built. Workaround: re-run `prod onboard --reonboard`. |
| `prod audit` | Not yet built. |
| `prod refresh` | Not yet built. |
| Authorization stack (forbidden → danger → allowlist → rate limit → first-touch) | Detector + state primitives exist. The runtime guard composing them is the next iteration. |
| Agent / chat / MCP / GUI talking to real HA | **Implemented** via `sandcastle-sim prod-live` (wires MCP + simulator at the active HA). The runtime authorization guard above is what's still missing — live mode forwards tool calls without it today. |
| Twin mode (Docker HA mirroring real HA's inventory) | **Implemented** via `sandcastle-sim prod-digital-twin` + `prod-sync`. |

So: the onboarding works end-to-end, the agent does reach real HA
in live mode, but it does so without the safety-guard composition
layer. That's deliberate ordering — detector + state primitives
first; the composing guard is the next iteration.

After onboarding, the next move is usually `sandcastle-sim prod-digital-twin`
(safe sandbox against your home's inventory). See [`modes.md`](modes.md)
for the lifecycle and current state of each layer.

If you want to see the design end-state, read:

- `docs/prod-profile-design.md` — full design.
- `docs/security.md` — threat model and security review.

---

## Troubleshooting

### "Couldn't reach <url>: …"

- DNS failure: try the LAN IP from your router admin page instead of
  `homeassistant.local`.
- Connection refused: HA isn't running, or it's on a different port.
  Check the device is powered on and you can browse to the URL from a
  web browser.
- Timeout: HA is starting up. Wait a minute, retry.

### "this doesn't look like Home Assistant"

You hit something else listening on that port. Common causes: a router
admin page, another web service, or HA's setup page (which redirects
non-API paths). Confirm the URL by opening it in a browser — you
should see the HA login page.

### "HA rejected the token"

- Did you copy the whole thing? Tokens are ~180 chars and start with
  `eyJ`.
- Was the token revoked? Make a new one in HA → Profile → Security.

### "HA reports version 2024.x; minimum supported is 2025.1"

Upgrade HA: **Settings → System → Updates**. HAOS upgrades are usually
one click; HA Container needs a `docker pull` + restart. Then re-run
the wizard.

### "No safe entities found for verification"

You have no `light.*`, `sensor.*`, `binary_sensor.*`, `switch.*`,
`input_boolean.*`, `scene.*`, or `person.*` entities that pass the
forbidden check. Add at least one (Phase 2) and re-run.

### "Verification did not complete: …"

The token works, but the round-trip failed (e.g. WebSocket dropped,
state didn't change). Onboarding still completes; the failure is
recorded as `verification: failed_warn` in `profile.yaml`. Common
causes: HA is mid-restart, a real bulb (if you added one via "Going
further") is offline, or a template light's underlying
`input_boolean` doesn't exist. Re-run `prod onboard --reonboard` once
the underlying issue is fixed.

### "Self-signed cert" / TLS errors

If your HA is behind a reverse proxy with a self-signed cert and you
trust the LAN, run `prod onboard --insecure`. The wizard records
`tls: insecure` in `profile.yaml`; every command that talks to HA will
print a warning. The proper fix is a real cert via HA's `http:` config
or your reverse proxy.

### Re-running onboard

```
✗ A profile already exists at ~/.sandcastle/home/
```

Use `prod onboard --reonboard` to redo the wizard (preserves
`prod-allowlist.yaml` and `audit.log`; replaces `.env`, `profile.yaml`,
`state.json`). Or use `--label cottage` to add a second profile.

---

## Safety reminders

- **High-heat devices** (heaters, ovens, kettles, fireplaces, irons,
  electric blankets, climate, water heaters) are forbidden in code.
  No allowlist edit can permit them. If you have one of these named
  ambiguously (e.g. a smart plug labelled `switch.kitchen_iron` that's
  actually a fan), the agent will refuse it — rename it in HA.
- **Locks, alarms, garages, covers, vacuums** are Tier-2 danger
  domains. They require *two* explicit opt-ins (entity ID listed AND
  `i_understand_<domain>: true`). Don't grant these on day 1.
- **The token in `~/.sandcastle/<label>/.env` is bearer-equivalent.**
  If your laptop is compromised, the token is too. Standard hygiene:
  full-disk encryption, screen lock, separate user accounts.
- **Audit log** at `~/.sandcastle/<label>/audit.log` is append-only and
  never auto-pruned. When the audit subcommand lands, you'll be able
  to tail/grep it; until then, `cat` works fine.

---

## You're set up

If you got through Phase 4 with either `verification: round_trip` or
`verification: read_only`, the security-critical parts of the
integration are working: token storage, REST + WebSocket auth,
forbidden-pattern detection, atomic state writes, and the file layout
the future authorization stack will read from. The rest is incremental
wiring — none of it changes the shape of what you just set up.

Next time you want a new feature on this profile, see the open
questions in `docs/security.md` §16 — your answers there steer the
implementation.

---

## Going further

Optional upgrades, in order of friction. None of these are required;
the default Part 1 setup is sufficient for everything sandcastle-sim
does today.

### See an HA tile flick under agent control (one yaml edit)

Add a *template light* wired to one of your `input_boolean` helpers,
so the wizard can do a full toggle/revert that you can watch in HA's
UI. In HA, install the **File Editor** add-on (Settings → Add-ons →
Add-on Store → File Editor → Install → Start), open
`configuration.yaml`, and append:

```yaml
light:
  - platform: template
    lights:
      virtual_kitchen:
        friendly_name: "Virtual Kitchen Light"
        value_template: "{{ states('input_boolean.kitchen_lights') }}"
        turn_on:
          service: input_boolean.turn_on
          target:
            entity_id: input_boolean.kitchen_lights
        turn_off:
          service: input_boolean.turn_off
          target:
            entity_id: input_boolean.kitchen_lights
```

**Settings → Developer Tools → YAML → Check Configuration**, then
restart HA. You now have `light.virtual_kitchen` wired to
`input_boolean.kitchen_lights`. Re-run `prod onboard --reonboard` and
the wizard will pick the light for round-trip verification. Add it to
your allowlist with `services: [turn_on, turn_off]`.

### See a real bulb flick (£10–£15)

Pick up a TP-Link Tapo L530E (~£10–£12) or Wiz A60 (~£12–£15). Both
are auto-discovered by HA's first-party integrations and appear as
`light.*` after pairing. Add the integration via **Settings →
Devices & Services → Add Integration**, follow its pairing flow, and
re-run `prod onboard --reonboard`.

> [!WARNING]
> Avoid bulbs whose name contains heat words ("heater", "oven",
> "kettle", "iron", "fireplace", "radiator", etc.) — sandcastle-sim's
> Tier-1 forbidden check refuses them regardless of allowlist, by
> design. See `docs/security.md` §5.1.

### Populate a richer simulated home (future)

The staging profile's simulator publishes to MQTT. Pointing it at the
user's HA's MQTT integration would let it furnish a full simulated
home in your real HA — same agent → HA → entity path as today, just
with the simulator behind HA. Not yet wired; flag in the issue tracker
if you want it.
