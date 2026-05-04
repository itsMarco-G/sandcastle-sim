# Prod onboarding — for first-time HA users

This walks you from "I have no smart home" to "sandcastle-sim agent is
talking to a real Home Assistant on my LAN, against my own devices,
under the guard rails described in `docs/security.md`."

If you already have HA running and at least one entity, skip to
[Phase 4](#phase-4-run-sandcastle-sim-prod-onboard).

> [!NOTE]
> This work is on the `prod-profile-design` branch and not yet merged
> to `main`. Run `git checkout prod-profile-design` before starting.
> The `prod onboard` command is implemented; most other `prod`
> subcommands (status, dev, allowlist edit, audit, etc.) are scaffolded
> in the design doc but not yet built. See
> [What's next](#whats-next-and-whats-not-yet-built) for the honest
> state of things.

---

## What you're about to do

1. Buy or repurpose a small computer to run Home Assistant.
2. Install Home Assistant on it.
3. Add one device (or a virtual entity) so we have something to verify against.
4. Generate a Long-Lived Access Token.
5. Run `sandcastle-sim prod onboard` and let it wire everything up.

End state: a `~/.sandcastle/<your-label>/` directory holding your token
(chmod 600), a default-deny allowlist, and a verified read/write path
to one specific device of your choosing.

**Estimated time:** 2–3 hours of actual hands-on work, plus shipping if
you order hardware.
**Estimated cost:** £100 one-off if you're starting from scratch, or
£0 if you're willing to repurpose an old machine and use a virtual entity.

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

### One device to verify against

The wizard's first-run verification needs at least one safe entity in HA.
Easiest options, cheapest first:

1. **An `input_boolean` virtual entity** (free). You create this through
   HA's UI; it appears as a togglable switch with no real hardware
   behind it. The wizard will use it for a *read-only* round-trip
   (token + REST + WebSocket all proven, but no toggle).
2. **A single smart bulb** (~£10–£15). A TP-Link Tapo L530E or a Wiz
   bulb plugged into any lamp. Both are auto-discovered by HA's Tapo
   and Wiz integrations and appear as `light.*` entities — that lets
   the wizard do a *full read/write/revert* round-trip, which is the
   stronger verification.

Buy the bulb if you can. Visually seeing your light flick on then off
under agent control is a great "yes, this works" moment.

### A network

HA needs to be on the same LAN as the machine you'll run sandcastle-sim
from. Wired ethernet is preferred for the HA host; Wi-Fi is fine for
your laptop.

---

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

## Phase 2: Add at least one device

The wizard refuses to complete onboarding without something to verify
against. Pick one of these.

### Option A — A real smart bulb (recommended)

1. Plug the bulb into a lamp, power on, and put it in pairing mode per
   its instructions (usually: turn on, turn off, on, off, on — until
   it pulses).
2. In HA: **Settings → Devices & Services → Add Integration**.
3. Search for "Tapo" (or "Wiz", or whatever brand you bought).
4. Follow the integration's pairing flow. You'll typically log into
   the brand's cloud account once, after which HA finds your bulb
   automatically.
5. Verify: under **Devices & Services**, your bulb appears as a
   `light.*` entity. Note the entity ID — something like
   `light.living_room_lamp`. You can rename it under the device
   settings if you want.

> [!TIP]
> Avoid bulbs whose entity_id or friendly name contains the words
> "heater", "oven", "kettle", "iron", "fireplace", "radiator", etc.
> sandcastle-sim's Tier-1 forbidden check will refuse to control them
> regardless of allowlist — this is intentional fire safety, see
> `docs/security.md` §5.1. A `light.kettle_corner` lamp **will be
> refused** until renamed.

### Option B — A virtual `input_boolean` (free)

1. In HA: **Settings → Devices & Services → Helpers tab → Create Helper**.
2. Choose **Toggle** (which creates an `input_boolean`).
3. Name it something like "Sandcastle Test". The entity_id becomes
   `input_boolean.sandcastle_test`.
4. Done — it shows up as a togglable switch in HA's UI.

This is enough for the wizard's read-only verification (proves token,
REST, and WebSocket all work). The wizard won't toggle it — it only
toggles `light.*` entities for round-trip verification.

---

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

```
Quick verification: confirm the full read/write path works.
  Will toggle light.living_room_lamp (Living Room Lamp) on then off.
OK to proceed? [Y/n]:
```

The wizard picks a safe writable light (Tier-1 forbidden entities are
filtered out before this list is shown). If you have only sensors or
input_booleans, it falls back to a read-only round-trip and tells you
so. Confirm, watch your bulb flick on/off, and you're done.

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

The file is heavily commented. To allow your verification bulb, scroll
to the `entities:` section and uncomment + adapt:

```yaml
entities:
  light.living_room_lamp:
    services: [turn_on, turn_off]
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
| Agent / chat / MCP / GUI talking to real HA | Not yet wired through the (unbuilt) guard. Today, the agent surface still operates against staging only. |

So: the onboarding works end-to-end, but the *agent* doesn't yet talk
to your real HA through the prod profile. That's deliberate — we built
the safety primitives first. Wiring the agent in without the guard
would be the wrong order.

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
recorded as `verification: failed_warn` in `profile.yaml`. Most often
this means the bulb is offline. Power-cycle it and re-run
`prod onboard --reonboard`.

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

If you got through Phase 4 with a `verification: round_trip` outcome,
the security-critical parts of the integration are working: token
storage, REST + WebSocket auth, forbidden-pattern detection, atomic
state writes, and the file layout the future authorization stack will
read from. The rest is incremental wiring — none of it changes the
shape of what you just set up.

Next time you want a new feature on this profile, see the open
questions in `docs/security.md` §16 — your answers there steer the
implementation.
