<p align="center">
  <img src="gmg.png" alt="Green Mountain Grills" width="200">
</p>

# Green Mountain Grill Cloud (HA Fork)

A custom [Home Assistant](https://www.home-assistant.io/) integration that monitors and controls [Green Mountain Grills](https://greenmountaingrills.com/) (GMG) via the GMG cloud API — the same API used by the official **GMG Prime** mobile app.

This repository is a maintained fork of [`c0ryd/ha-gmg-cloud`](https://github.com/c0ryd/ha-gmg-cloud), focused on reliability for long cooks on Home Assistant Container (tested target: **2026.12.x**).

## What’s new in 2.4.1

- **Recognize `warningCode=128` as low pellets.** Some JB cloud firmwares emit the local UDP low-pellets bit (`0x80` / 128) instead of Prime enum `2`. The warning sensor, `low_pellets` binary sensor, and repair/discovery tables now treat 128 as the same warning (no more "Unknown GMG warningCode value: 128").

## What’s new in 2.4.0

- **Fire progress** sensor (%): the grill's `fireStateProgress` for startup and cool-down, 0–100. Unknown while the grill is off.
- **Cook profile paused** binary sensor (`curProfilePaused`).

## What’s new in 2.3.2

- Climate uses Home Assistant's native temperature API (`native_current_temperature`, `native_target_temperature`, `native_temperature_unit`); the old members stop working in HA 2027.11. (This was hot-fixed in the live install as "2.3.1"; 2.3.2 is the released version with it plus everything in 2.3.1.)

## What’s new in 2.3.1

- **Fixed the Off flicker after power-on.** The cloud takes tens of seconds to report `grillState 1` after `UK001!`; Heat is now held for up to 3 minutes (or until the cloud reports the grill on) instead of flipping back to Off. The same hold protects a just-set grill/probe target temperature from snapping back to the old value.
- **Off now really shuts the grill down.** 2.3.0 sent `UN!`, which in the GMG Prime app is *getFirmware* (a read), so Off did nothing. Off now sends `UK004!` (the app's `GrillProtocol.powerOff`), and the grill runs its own cool-down; it is never a hard power cut. Off is only sent while the grill is on (`grillState` 1 or 3), never during startup-before-it-reports or cool-down.
- The climate entity shows a clear `hvac_action` (heating / fan during cool-down / off) and `phase` attribute: `off`, `starting`, `heating`, `smoking`, `shutting_down`, `cooling_down`, `fault`, plus `fire_state_label` and `fire_state_progress`.

## What’s new in 2.3.0

- All fields a live Peak/Prime returns in Server Mode are now known (no more "Unknown GMG cloud field" Repairs); leftover unknown-field issues are cleared on setup.
- `encKey`, `encPayload`, `pk`, `sk`, `objectId` and `grillIp` are redacted everywhere (attributes, diagnostics, captures).
- Unplugged food probes (GMG sends 613, ~601 or 0) now show as unavailable instead of a fake temperature; probe ETA, "connected" and "target reached" follow the same rule.
- Firmware sensor attributes add grill type, API version and the grill/probe calibration offsets.
- Sends `x-auth-type: cognito` like the Prime app and shows the account sign-in type (status sensor while waiting for the grill, and diagnostics).

## What’s new in 2.2.3

- **Commands are refused while a grill is pending or offline.** GMG queues every command in the cloud (`appCommands`) even if the grill is not listening, and a queued command, including power-on, can run when the grill next checks in. The integration now raises/logs an error and sends nothing in that state.
- The status sensor and diagnostics show any command backlog found on the grill's *other* (`local`) record, which state polling never sees. A one-time warning is logged if a backlog exists. (Versions before 2.2.2 sent commands to the `local` record because entities bound to the first of the duplicate list entries.)
- README troubleshooting for `waiting_for_grill` / "Grill has not connected to the server yet".

## What’s new in 2.2.0

- Every known cloud endpoint is polled/used: periodic `GET /grill`, state, commands, Cognito auth/refresh
- Diagnostic **raw cloud state** sensor with the full `/state` payload as attributes
- Auto-created **disabled-by-default** diagnostic sensors for any unmapped state keys (nothing returned is dropped)
- Opt-in **capture mode** (options toggle, off by default): redacted request/response JSONL under `config/gmg_cloud_captures/`, including JWT `exp`/`iat` metadata (never tokens/passwords/emails/serials)
- Service `gmg_cloud.export_capture` plus recent captures in the diagnostics download
- Repair issues / warnings when new field names or enum values appear
- Optional passive TCP connect probe to `remote.gmgserver.net:8061` **only when capture is on** (no application bytes sent; protocol still unknown)

## What’s new in 2.1.0

- Domain services: set grill temp, set probe targets, set power mode (grill/smoke/pizza/off), refresh
- Probe **target reached** binary sensors + `gmg_cloud_probe_target_reached` event
- `gmg_cloud_low_pellets` event when warning code 2 asserts
- Dedicated cook profile sensors: status, profile ID, step, remaining time (read-only from cloud state)
- Smoothed probe ETA (EMA over the ~15 minute regression window)
- Sample dashboard card + example automations below

## What’s new in 2.0.0

- Automatic setup retry when the cloud/internet is down; reauth flow for bad credentials
- Entities go **unavailable** on API failures instead of showing stale values
- Bounded single retry on 401/403 token refresh
- Shared Home Assistant aiohttp session with request timeouts
- Safer polling (~12s while cooking, 60s idle, short 5s burst after commands)
- Mode changes never power-cycle a running/cooling grill; climate turn-on uses preferred mode
- Diagnostics with redacted credentials; refresh token preferred over storing the password
- Extra binary sensors (fan/auger/ignitor problems, connectivity, probe connected)
- Pytest coverage and GitHub Actions for hassfest + HACS validation

## Features

- Grill temperature monitoring (current and target)
- Food probe temperatures, targets, connected + target-reached sensors
- Grill status, fire state, warnings, cook profile monitoring
- Climate entity for temp setpoints and power on/off
- Preferred grill mode selection (grill / smoke / pizza)
- Low pellets and component problem binary sensors
- Services for automations (temperature, probes, power mode)

## Prerequisites

- A Green Mountain Grill with Wi-Fi connectivity in **Server Mode** (cloud-connected)
- A GMG Prime app account (email + password)
- Home Assistant **2024.12** or newer (recommended: 2026.12.x)

## Repository maintainers

For full HACS default-repo compliance (beyond custom-repository use), enable **Issues** on GitHub and add topics such as `home-assistant`, `hacs`, `custom-component`, and `integration`.

## Installation via custom repository (HACS / Marketplace)

1. Open **HACS** (or the built-in Marketplace custom repository UI)
2. Add custom repository: `https://github.com/derekgdicamillo/ha-gmg-cloud`
3. Category: **Integration**
4. Download / install **Green Mountain Grill Cloud**
5. Restart Home Assistant
6. Go to **Settings → Devices & Services → Add Integration** and search for **Green Mountain Grill Cloud**

### Manual installation

1. Copy `custom_components/gmg_cloud` into your Home Assistant `config/custom_components/` directory
2. Restart Home Assistant
3. Add the integration from the UI

## Configuration

Enter your GMG Prime email and password once. After a successful login the integration stores a Cognito refresh token and removes the plaintext password from the config entry when possible. If the token later fails, Home Assistant prompts for reauthentication.

Optional (integration options):

- Default power-on mode (grill / smoke / pizza)
- **Capture mode** (off by default) — see below

YAML configuration with a password is **not** supported.

### Capture mode (sharing results)

Use this during a real cook (or a cold test) to discover unknown fields such as profile/timer/mode values:

1. **Settings → Devices & Services → Green Mountain Grill Cloud → Configure**
2. Enable **Capture mode** and submit (the entry reloads)
3. Run your cook / exercise the Prime app features you care about
4. Download **Download diagnostics** for the integration, and/or call service `gmg_cloud.export_capture`
5. Files live under Home Assistant `config/gmg_cloud_captures/` (rotating `capture_<entry>.jsonl` and timestamped snapshots)
6. Turn capture **off** when finished

Captures redact Authorization tokens, passwords, emails, and mask serials. Auth metadata such as JWT expiry (`exp`/`iat`) is kept. Prefer sharing the diagnostics JSON or a snapshot from a cold grill / short test cook — never paste live tokens.

## Entities

### Climate

| Entity | Description |
|--------|-------------|
| *(device name)* | Current/target grill temp. Heat/Off only. Heat powers on in the preferred mode and stays Heat while the grill starts. Off sends the grill's shutdown (`UK004!`) and it cools down by itself. Attributes `phase`, `fire_state_label`, `fire_state_progress`; `hvac_action` is heating, fan (cool-down) or off. |

### Sensors

| Entity | Description |
|--------|-------------|
| Grill temp / Food probes / Targets | Temperature readings |
| Status | off, grilling, smoking, fan_mode, offline |
| Warning / Fire state / Fire progress | Operational detail; Fire progress is startup/cool-down % (unknown when off) |
| Cook profile / ID / Step / Remaining | Profile monitoring from cloud state (plus binary sensor **Cook profile paused**) |
| Probe ETA | Smoothed estimate using ~15 minutes of samples |
| Raw cloud state | Diagnostic; full `/state` JSON as attributes + unmapped key list |
| Cloud field *name* | Disabled-by-default diagnostics auto-created for unmapped keys |

### Number / Select

| Entity | Description |
|--------|-------------|
| Probe 1/2 target temp | Set food probe targets (100–250°F) |
| Grill mode | Preferred power-on mode only (does not restart a cook) |

### Binary sensors

| Entity | Description |
|--------|-------------|
| Low pellets | `warningCode` is `2` or `128` (JB cloud alias) |
| Fan / Auger / Ignitor problem | Component disconnect warnings (`5` / `4` / `3`) |
| Connectivity | Grill reachable via cloud state endpoint |
| Probe 1/2 connected | Heuristic from reported probe temp (`> 0`) |
| Probe 1/2 target reached | Current ≥ target when a target is set |

## Services

Target a GMG device from Developer Tools → Services or automations:

| Service | Purpose |
|---------|---------|
| `gmg_cloud.set_grill_temperature` | `UT{NNN}!` (150–550°F) |
| `gmg_cloud.set_probe_target` | `UF…!` / `Uf…!` for probe 1/2 |
| `gmg_cloud.set_power_mode` | `UK001!` / `UK002!` / `UK003!` / `UK004!` (off; refuses cool-down fights) |
| `gmg_cloud.refresh` | Force an immediate poll |
| `gmg_cloud.export_capture` | Copy redacted capture JSONL to a timestamped snapshot |

## Events

| Event | When |
|-------|------|
| `gmg_cloud_probe_target_reached` | Probe target-reached binary sensor turns on |
| `gmg_cloud_low_pellets` | Low pellets binary sensor turns on |

Event data includes `grill_id`, `grill_name`, and probe/warning details.

## Warning codes (pellets)

From GMG Prime app decompilation. Continuous hopper percentage is **not** exposed by the cloud state API used here.

| Code | Meaning |
|------|---------|
| 0 | none |
| 1 | fan_mode |
| 2 | low_pellets |
| 3 | ignitor_disconnect |
| 4 | auger_disconnect |
| 5 | fan_disconnect |
| 128 | low_pellets (JB / local-bit alias `0x80`; same alert as `2`) |

Cloud `warningCode` is treated as an enum (including the 128 alias), not a bitmask — combined flag values have not been observed.

## Sample dashboard card

Replace entity IDs with yours (Settings → Devices → your grill):

```yaml
type: entities
title: GMG Peak
entities:
  - entity: climate.peak
  - entity: sensor.peak_grill_temp
  - entity: sensor.peak_food_probe_1
  - entity: sensor.peak_probe_1_eta
  - entity: binary_sensor.peak_probe_1_target_reached
  - entity: binary_sensor.peak_low_pellets
  - entity: binary_sensor.peak_connectivity
  - entity: sensor.peak_cook_profile
  - entity: sensor.peak_cook_profile_remaining
  - entity: select.peak_grill_mode
```

## Example automations

```yaml
automation:
  - alias: GMG probe done notification
    trigger:
      - platform: event
        event_type: gmg_cloud_probe_target_reached
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: Probe target reached
          message: >-
            {{ trigger.event.data.grill_name }} probe
            {{ trigger.event.data.probe }} hit
            {{ trigger.event.data.target_temp }}°F

  - alias: GMG grill offline alert
    trigger:
      - platform: state
        entity_id: binary_sensor.peak_connectivity
        to: "off"
        for: "00:05:00"
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: Grill offline
          message: Peak has been unreachable via GMG cloud for 5 minutes.

  - alias: GMG low pellets alert
    trigger:
      - platform: event
        event_type: gmg_cloud_low_pellets
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: Low pellets
          message: "{{ trigger.event.data.grill_name }} reports low pellets."
```

## Temperature units

The grill reports Fahrenheit. Home Assistant converts to your unit system. Override per-entity in entity settings if needed.

## API map

See **[docs/GMG_CLOUD_API_MAP.md](docs/GMG_CLOUD_API_MAP.md)** for the full cloud surface inventory (auth, endpoints, commands, state fields, enums, gaps).

## How it works

Authenticates with AWS Cognito (same as GMG Prime) and polls:

- `GET /grill` — discover grills
- `GET /grill/{connectionType}|{grillId}/state` — temperatures and status
- `PUT /grill/{connectionType}|{grillId}/command` — plaintext commands (`UT…`, `UK00x!`, etc.)

Polling is adaptive: about **12 seconds** while any grill is on, **60 seconds** when idle, and a short **5-second** burst after commands.

## Troubleshooting: "Grill has not connected to the server yet"

The status sensor shows `waiting_for_grill` when GMG's cloud has a grill registered for your account but holds **no state record** for it (`GET /grill/remote|{grillId}/state` returns `{"status":"pending",...}`, `/logs` is empty). This is decided by GMG's server, not by this integration: the Prime app appears to use the same REST endpoint (its APK is a Dio/REST client against `prime-api.gmgserver.net/v1`).

- A grill with a lit red server-mode LED and an open TCP connection to `remote.gmgserver.net:8061` can still be pending if the server never associated it with the account record (for example after a board reset or re-provisioning).
- **Likely cause: a different GMG account.** When the Prime app sets up or "recovers" a grill in Server Mode it writes its own account's USER ID and `encKey` to the grill over Bluetooth (message `UE…` with `remote.gmgserver.net`/`8061`). The grill then reports only to that account. The app signs in with email/password (`x-auth-type: cognito`) or Google/Apple/Facebook; each is a separate GMG account even with the same email. If the status sensor's `account_sign_in_type` is `cognito` but you sign in to the app with Google/Apple, this integration is looking at the wrong account.
- Possible fix on the GMG side (untested): in the Prime app remove the grill and add it again in Server Mode (this re-creates the cloud record). Then reload this integration.
- Per GMG's own FAQ, the app only sends **power-on** over Bluetooth for safety. Cloud power-on may be accepted and queued but not honoured; don't rely on it.

## Intentionally not implemented (yet)

- **Cook profile start/pause/resume/stop** — cloud state fields are monitored; write command payloads are **not guessed**
- **Grill timers** — not present in the known state payload / command set used here
- **Realtime TCP protocol** (`remote.gmgserver.net:8061`) — framing/auth unknown; capture mode may run a **passive connect-only** probe (no data written). Polling remains the control path
- **Pellet fill percentage** — only the low-pellets warning code is available from cloud state

## Limitations

- Cloud-only (no local/Bluetooth control)
- Polling-based (not true real-time)
- Probe “connected” sensors are heuristic from reported temperatures
- Mode changes while cooking only update the preferred next power-on mode

## Disclaimer

This integration is not affiliated with, endorsed by, or connected to Green Mountain Grills. Use at your own risk. The authors are not responsible for any damage to your grill or food.

## License

[MIT](LICENSE)
