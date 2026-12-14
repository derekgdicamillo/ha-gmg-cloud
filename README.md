<p align="center">
  <img src="gmg.png" alt="Green Mountain Grills" width="200">
</p>

# Green Mountain Grill Cloud (HA Fork)

A custom [Home Assistant](https://www.home-assistant.io/) integration that monitors and controls [Green Mountain Grills](https://greenmountaingrills.com/) (GMG) via the GMG cloud API — the same API used by the official **GMG Prime** mobile app.

This repository is a maintained fork of [`c0ryd/ha-gmg-cloud`](https://github.com/c0ryd/ha-gmg-cloud), focused on reliability for long cooks on Home Assistant Container (tested target: **2026.12.x**).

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
- Food probe temperatures and target controls
- Grill status, fire state, warnings, cook profile
- Climate entity for temp setpoints and power on/off
- Preferred grill mode selection (grill / smoke / pizza)
- Low pellets and component problem binary sensors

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

Optional: configure the default power-on mode (grill / smoke / pizza) in the integration options.

YAML configuration with a password is **not** supported.

## Entities

### Climate

| Entity | Description |
|--------|-------------|
| *(device name)* | Current/target grill temp. Heat/Off only. Turn-on uses the preferred mode. |

### Sensors

| Entity | Description |
|--------|-------------|
| Grill temp / Food probes / Targets | Temperature readings |
| Status | off, grilling, smoking, fan_mode, offline |
| Warning / Fire state / Cook profile | Operational detail |
| Probe ETA | Estimate based on ~15 minutes of samples |
| Firmware / Last updated | Diagnostic |

### Number / Select

| Entity | Description |
|--------|-------------|
| Probe 1/2 target temp | Set food probe targets (100–250°F) |
| Grill mode | Preferred power-on mode only (does not restart a cook) |

### Binary sensors

| Entity | Description |
|--------|-------------|
| Low pellets | warningCode == low pellets |
| Fan / Auger / Ignitor problem | Component disconnect warnings |
| Connectivity | Grill reachable via cloud state endpoint |
| Probe 1/2 connected | Heuristic from reported probe temp (> 0) |

## Temperature units

The grill reports Fahrenheit. Home Assistant converts to your unit system. Override per-entity in entity settings if needed.

## How it works

Authenticates with AWS Cognito (same as GMG Prime) and polls:

- `GET /grill` — discover grills
- `GET /grill/{connectionType}|{grillId}/state` — temperatures and status
- `PUT /grill/{connectionType}|{grillId}/command` — plaintext commands (`UT…`, `UK00x!`, `UN!`, etc.)

Polling is adaptive: about **12 seconds** while any grill is on, **60 seconds** when idle, and a short **5-second** burst after commands.

A TCP real-time endpoint (`remote.gmgserver.net:8061`) exists in GMG’s ecosystem but is **not** used here — it was not verified against a live grill.

## Limitations

- Cloud-only (no local/Bluetooth control)
- Polling-based (not true real-time)
- Probe “connected” sensors are heuristic from reported temperatures
- Mode changes while cooking only update the preferred next power-on mode

## Disclaimer

This integration is not affiliated with, endorsed by, or connected to Green Mountain Grills. Use at your own risk. The authors are not responsible for any damage to your grill or food.

## License

[MIT](LICENSE)
