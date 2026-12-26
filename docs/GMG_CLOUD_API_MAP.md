# GMG Cloud API map

Inventory of the Green Mountain Grills **Server Mode / GMG Prime cloud** surface as known from this fork (`derekgdicamillo/ha-gmg-cloud`), upstream `c0ryd/ha-gmg-cloud`, and public reverse-engineering / local-protocol projects. Local UDP (`:8080`) is cited only where it shares command strings or clarifies cloud field names.

**Last updated:** 2026-12-24 (integration version 2.4.1)

### Status legend

| Status | Meaning |
|--------|---------|
| **implemented_tested** | Wired in this integration and covered by mocked unit tests (not live grill) |
| **implemented_unverified** | Wired in this integration; behavior on a real Peak / live Cognito not confirmed here |
| **known_not_implemented** | Documented publicly or present in state/constants, but not exposed as control/entity |
| **unknown** | Mentioned in app/marketing or hostnames only; no usable protocol detail |

### Column notes

- **Exposed in integration** — entity / service / event / attribute / config / `none`
- **Source** — primary reference (this repo path, upstream, or public project)

---

## 1. Authentication (AWS Cognito)

| Item | Detail | Exposed in integration | Status | Source |
|------|--------|------------------------|--------|--------|
| User pool ID | `us-east-1_i4HRNwzTt` | config (hardcoded) | implemented_unverified | `custom_components/gmg_cloud/const.py`; APK extract note in upstream |
| Client ID | `2me003sbd4ouslkekf2uco2cna` | config (hardcoded) | implemented_unverified | same |
| Region | `us-east-1` | config (hardcoded) | implemented_unverified | same |
| Username | GMG Prime email (lowercased on setup) | config entry `email` | implemented_unverified | `config_flow.py` |
| Password login | Cognito SRP via `pycognito.Cognito.authenticate` | config flow / reauth (password not kept when refresh token available) | implemented_unverified | `api.py` |
| Refresh token | `Cognito.renew_access_token()` after storing `refresh_token` | config entry `refresh_token` | implemented_unverified | `api.py`, `__init__.py` |
| ID token use | HTTP header `Authorization: <id_token>` (**no** `Bearer` prefix) | API client | implemented_unverified | `api.py` |
| Access token lifetime | Not published for this pool | capture `auth_claims.exp` when capture on | unknown | searched; clients refresh on 401/403; capture logs JWT exp/iat only |
| Refresh token lifetime | Not published for this pool | none | unknown | same |
| Reauth trigger | `GMGAuthError` → `ConfigEntryAuthFailed` | config reauth flow | implemented_tested | `__init__.py`, `config_flow.py`, tests |
| Auth / refresh capture | Redacted JSONL events `auth` / `auth_refresh` | options `capture_mode` | implemented_tested | `capture.py`, `api.py` |

---

## 2. REST endpoints

Base URL: `https://prime-api.gmgserver.net/v1`

| Method | Path | Request | Response / notes | Exposed in integration | Status | Source |
|--------|------|---------|------------------|------------------------|--------|--------|
| `GET` | `/grill` | Auth header | JSON array of grill objects | setup + periodic refresh (~300s) + discovery | implemented_unverified | `api.py`, `coordinator.py` |
| `GET` | `/grill/{connectionType}\|'{grillId}/state` | Auth; path segment URL-encoded (`remote%7C…`) | JSON state object; **404** = offline | coordinator poll; raw-state sensor; capture | implemented_unverified | `api.py` |
| `PUT` | `/grill/{connectionType}\|'{grillId}/command` | Auth; `Content-Type: application/octet-stream`; body = raw ASCII command bytes | Success `200`/`201`/`202` | command helpers + services + capture | implemented_unverified | `api.py` |
| Other REST (profiles CRUD, history, timers, devices) | — | — | — | none (not guessed) | unknown | not found in public clients |

### Behaviour notes (verified read-only against a live Peak/Prime account, 2026-12-14)

- `GET /grill` returns the same grill twice (`connectionType` `local` and `remote`); only `remote` has `encKey`. State records are separate per type: `sk` is `GRILLSTATE|{type}|{grillId}`, `pk` is the account.
- `GET /grill/remote|{id}/state` → `{"status":"pending","message":"Grill has not connected to the server yet"}` when no state record exists (no `pk`/`sk` in the body). The `local` state record can exist with only `appCommands` + `pk`/`sk` after a `PUT .../command` to it.
- Unknown ids (objectId, localId, other connection types) return 404 `{"message":"Grill not found"}`.
- Other routes seen on the same host: `GET /account`, `/time`, `/firmware`, `/profile`, `/grill/{id}/logs` (empty `[]` for a pending grill). The Prime APK strings show only these REST calls plus Cognito; no websocket/MQTT/Firebase-DB state channel.
- `remote.gmgserver.net` is also embedded in the app; it is most likely the server address the app writes to the grill over Bluetooth during Server Mode provisioning, not a channel the app reads state from.
- Per the app's FAQ strings, power-on is only sent over Bluetooth ("for safety reasons").

### Grill list object fields (as used by this integration)

| Field | Meaning | Exposed in integration | Status | Source |
|-------|---------|------------------------|--------|--------|
| `grillId` | Grill identifier | device identifier | implemented_unverified | fixtures / entities |
| `grillName` | Display name | device name | implemented_unverified | same |
| `connectionType` | Path segment (default `"remote"`) | climate attribute `connection_type` | implemented_unverified | `api._grill_path`, climate attrs |
| `bleName` | BLE / model hint | device model | implemented_unverified | `entity.gmg_device_info` |
| *(any other key)* | Unmapped grill-list fields | discovery repair + diagnostics `info_keys` | implemented_tested (discovery) | `discovery.py` |

### Related hosts

| Host | Role | Exposed | Status | Source |
|------|------|---------|--------|--------|
| `remote.gmgserver.net:8061` | Suspected realtime channel | capture-only **passive TCP connect probe** (no bytes sent); protocol unknown | known_not_implemented (protocol) / implemented_tested (probe helper) | `tcp_probe.py`, `coordinator.py` |
| `server.gmgserver.net` | Appears in grill local web UI “Remote Domain” | none | unknown | HA community thread |
| `sharing.gmgserver.net` | Profile sharing links (compressed payload in URL) | none | known_not_implemented | public profile-sharing pages |

---

## 3. Command strings (cloud `/command`)

Cloud path uses plaintext ASCII ending in `!`. The GMG Prime app builds every command in `GrillMessage._getMessageString` from the `GrillProtocol` enum (decompiled with Blutter): `getId`=`UL!`, `getFirmware`=`UN!`, `powerOnPizza`=`UK003!`, `powerOnGrill`=`UK001!`, `powerOnSmoke`=`UK002!`, `powerOff`=`UK004!`. **`UN!` is a firmware query, not power off** (2.3.0 and earlier wrongly used it for Off).

| Command | Parameters | Effect (cloud clients) | Exposed in integration | Status | Source |
|---------|------------|------------------------|------------------------|--------|--------|
| `UT{NNN}!` | Grill °F, zero-padded 3 digits; clamped 150–550 | Set grill target | climate `set_temperature`; service `gmg_cloud.set_grill_temperature` | implemented_tested | `api.py`, tests |
| `UF{NNN}!` | Probe 1 °F; clamped 100–250 | Set food probe 1 target | number entity; service `set_probe_target` probe=1 | implemented_tested | same |
| `Uf{NNN}!` | Probe 2 °F; clamped 100–250 | Set food probe 2 target | number entity; service probe=2 | implemented_tested | same |
| `UK001!` | none | Power on **grill** mode | climate heat (preferred grill); service `set_power_mode` mode=grill; select preferred | implemented_unverified | `api.py` |
| `UK002!` | none | Power on **smoke** mode | climate / service / preferred mode smoke | implemented_unverified | same |
| `UK003!` | none | Power on **pizza** mode | climate / service / preferred mode pizza | implemented_unverified | same (cloud clients; uncommon in local libs) |
| `UK004!` | none | **Power off** (grill runs its own cool-down) | climate off; service mode=off | implemented_unverified (2.3.1; confirmed in app code, not yet sent from HA) | `api.py`; app `GrillProtocol.powerOff` (index 6) → `UK004!`; the home-page "Power off" dialog confirm builds `GrillMessage(powerOff)` |
| `UN!` | none | Firmware query (`getFirmware`), read-only. Not used | none | known_not_implemented | app `GrillProtocol.getFirmware` (index 1) |
| `UR001!` | none | Local status poll | none | known_not_implemented | local UDP only |
| `UL!` | none | Local grill ID | none | known_not_implemented | local UDP only |
| `UH…!` | Wi‑Fi setup payload | Local Wi‑Fi client config | none | known_not_implemented | FeatherKing/grillsrv |
| Profile start/pause/resume/stop | unknown | unknown | none | unknown | not found |
| Timer set/clear | unknown | unknown | none | unknown | not found |

---

## 4. State / telemetry fields (`GET …/state`)

Temperatures are Fahrenheit unless noted.

| Field | Meaning | Units / notes | Exposed in integration | Status | Source |
|-------|---------|---------------|------------------------|--------|--------|
| `grillTemp` | Current pit/grill temp | °F | `sensor.*_grill_temp`; climate current | implemented_unverified | `sensor.py`, `climate.py` |
| `setGrillTemp` | Grill setpoint; `0` = unset | °F | `sensor.*_target_grill_temp`; climate target | implemented_unverified | same |
| `foodTemp` | Probe 1 current | °F | `sensor.*_food_probe_1`; probe connected / target-reached / ETA | implemented_unverified | same |
| `foodTemp2` | Probe 2 current | °F | probe 2 entities | implemented_unverified | same |
| `setFoodTemp` | Probe 1 target; `0` = unset | °F | target sensor; number; ETA; target-reached | implemented_unverified | same |
| `setFoodTemp2` | Probe 2 target | °F | probe 2 counterparts | implemented_unverified | same |
| `grillState` | Operating state enum | int §5 | `sensor.*_status`; climate HVAC; select; services guards | implemented_unverified | app decompilation notes in upstream |
| `grillMode` | Mode detail (pizza heuristic) | int §5 | climate attr; select pizza branch | implemented_unverified | integration inference |
| `fireState` | Fire/ignition enum | int §5 | `sensor.*_fire_state` + attrs | implemented_unverified | brandenco table via upstream |
| `fireStateProgress` | Progress within fire state | int (local observations: 0/25/50/75/100 style) | fire_state attributes | implemented_unverified | y3klab local↔cloud naming |
| `warningCode` | Warning enum | int §5 | `sensor.*_warning`; binary sensors; events | implemented_unverified | Prime `warningItemBuilder` (upstream) |
| `firmwareVersion` | Firmware string | string | `sensor.*_firmware_version` | implemented_unverified | state JSON |
| `softwarePath` | Software path | string | firmware sensor attribute | implemented_unverified | state JSON |
| `lastUpdated` | Cloud update timestamp | ISO-8601 (may include ns) | `sensor.*_last_updated` | implemented_unverified | state JSON |
| `curProfileId` | Active profile id; `0` = none | int | cook profile sensors | implemented_unverified | state JSON |
| `curProfileStepId` | Current step | int | `sensor.*_cook_profile_step` | implemented_unverified | state JSON |
| `numProfileSteps` | Step count | int | attributes | implemented_unverified | state JSON |
| `curProfilePaused` | Paused flag | 0/1 | cook profile status `paused` | implemented_unverified | state JSON |
| `profileRemainingTime` | Remaining time; `4294967295` = none/infinite | treated as **seconds** here | `sensor.*_cook_profile_remaining` | implemented_unverified | state JSON; unit assumed |
| `profileEndMode` | End-of-profile behavior | int; value table unknown | profile attributes + raw-state | known_not_implemented (enum) | field read, enum unknown |
| *(any other key)* | Unmapped `/state` fields | — | raw-state attrs + disabled dynamic sensors + repair | implemented_tested (discovery) | `sensor.py`, `discovery.py` |
| Pellet fill % | Continuous hopper level | — | none | unknown | not in known cloud state |
| Timer remaining / timer id | App marketing feature | — | none | unknown | not in known cloud state |

Local↔cloud naming bridge (y3klab/gmg-local): e.g. `mWarnCode`→`warningCode`, `mGrillMode`→`grillMode`, `mCurveRemainTime`→`profileRemainingTime`, `mProfileEnd`→`profileEndMode`.

---

## 5. Enumerations

### `grillState`

| Code | Label (this integration) | Exposed | Status | Source |
|------|--------------------------|---------|--------|--------|
| 0 | off | status sensor; climate OFF | implemented_unverified | upstream app decompilation notes |
| 1 | grilling | status; climate HEAT | implemented_unverified | same |
| 2 | fan_mode (cool-down) | status; climate OFF (not controllable FAN) | implemented_unverified | same |
| 3 | smoking | status; climate HEAT | implemented_unverified | same |

### `grillMode`

| Code | Label | Exposed | Status | Source |
|------|-------|---------|--------|--------|
| 3 (with grillState 1/2) | treated as **pizza** | select entity | implemented_unverified | integration heuristic only |
| other values | unknown | attr raw | unknown | — |

### `fireState`

| Code | Label | Exposed | Status | Source |
|------|-------|---------|--------|--------|
| 0 | default | fire_state sensor | implemented_unverified | brandenco / community |
| 1 | off | same | implemented_unverified | same |
| 2 | startup | same | implemented_unverified | same |
| 3 | running | same | implemented_unverified | same |
| 4 | cool_down | same | implemented_unverified | same |
| 5 | fail | same | implemented_unverified | same |
| 198 | cold_smoke | same | implemented_unverified | same |
| 255 | cooldown | same | implemented_unverified | included in maps; live cloud samples scarce |

### `warningCode` (cloud)

Upstream note: from GMG Prime app `warningItemBuilder`. Treated as an **enum** (one active code), not a bitmask — no combined cloud values have been observed.

| Code | Label | Exposed | Status | Source |
|------|-------|---------|--------|--------|
| 0 | none | warning sensor | implemented_unverified | upstream |
| 1 | fan_mode | warning sensor | implemented_unverified | upstream |
| 2 | low_pellets | warning sensor; `binary_sensor.*_low_pellets`; event `gmg_cloud_low_pellets` | implemented_unverified | upstream |
| 3 | ignitor_disconnect | warning; `binary_sensor.*_ignitor_problem` | implemented_unverified | upstream |
| 4 | auger_disconnect | warning; `binary_sensor.*_auger_problem` | implemented_unverified | upstream |
| 5 | fan_disconnect | warning; `binary_sensor.*_fan_problem` | implemented_unverified | upstream |
| 128 (`0x80`) | low_pellets (alias) | same as code `2` | implemented_tested | live JB cloud (`softwarePath` JB020002, `apiVersion` 5, firmware 1.2); coincided with `alertFlags.warning` "Low on pellets…" |

**Caveat:** Local UDP historically used bit encodings (low pellets `0x80`). Most cloud firmwares use the Prime enum (`2` for low pellets), but some JB builds emit `128` over cloud for the same alert. Map both to low pellets; do not assume other local bits appear on cloud without evidence.

### Power-on modes (commands)

| Mode | Command | Exposed | Status |
|------|---------|---------|--------|
| grill | `UK001!` | select, options, climate, service | implemented_unverified |
| smoke | `UK002!` | same | implemented_unverified |
| pizza | `UK003!` | same | implemented_unverified |
| off | `UK004!` | climate, service | implemented_unverified |

---

## 6. Profile surface

| Item | Detail | Exposed | Status | Source |
|------|--------|---------|--------|--------|
| Profile status | none / active / paused from `curProfileId` + `curProfilePaused` | `sensor.*_cook_profile` | implemented_unverified | state JSON |
| Profile ID | `curProfileId` | `sensor.*_cook_profile_id` | implemented_unverified | state JSON |
| Profile step | `curProfileStepId` (+ `numProfileSteps` attr) | `sensor.*_cook_profile_step` | implemented_unverified | state JSON |
| Remaining | `profileRemainingTime` (sentinel `0xFFFFFFFF`) | `sensor.*_cook_profile_remaining` (seconds) | implemented_unverified | state JSON |
| End mode | `profileEndMode` raw | attribute only | known_not_implemented | enum unknown |
| Start / pause / resume / stop / skip | command payloads | none | unknown | not found in public RE |
| Profile list/download REST | — | none | unknown | sharing host only |

---

## 7. Timer surface

| Item | Detail | Exposed | Status | Source |
|------|--------|---------|--------|--------|
| App “timers and alarms” marketing | Play Store / Prime manual | none | unknown | app store copy |
| State fields | — | none | unknown | not in known `/state` |
| Commands | — | none | unknown | not found |

---

## 8. Realtime server (`remote.gmgserver.net:8061`)

| Item | Detail | Exposed | Status | Source |
|------|--------|---------|--------|--------|
| Host | `remote.gmgserver.net` | `TCP_SERVER` constant | known_not_implemented (protocol) | `const.py` |
| Port | `8061` | `TCP_PORT` constant | known_not_implemented (protocol) | `const.py` |
| TLS / plaintext | unknown | none | unknown | — |
| Auth (token? grill id?) | unknown | none | unknown | — |
| Framing / message types | unknown | **not attempted** | unknown | no public client |
| Passive connect probe | `asyncio.open_connection` then close; `bytes_sent=0` | capture mode only; diagnostics `tcp_probe` | implemented_tested | `tcp_probe.py` |
| Relation to REST polling | suspected push alternate | polling remains control path | known_not_implemented | fork README |

**Not attempted:** any application-layer frames, auth handshake, or speculative writes to `:8061`.

Server Mode qualitative note (FeatherKing): once in Server Mode, LAN UDP control stops and traffic goes through GMG cloud.

---

## 8b. Capture / discovery (integration tooling)

| Item | Detail | Exposed | Status |
|------|--------|---------|--------|
| Options toggle | `capture_mode` (default off) | options flow | implemented_tested |
| JSONL path | `config/gmg_cloud_captures/capture_<entry_id>.jsonl` (rotating) | filesystem | implemented_tested |
| Redaction | tokens, passwords, emails, Authorization; serials masked; JWT exp/iat kept | capture + diagnostics | implemented_tested |
| Export | `gmg_cloud.export_capture` | service | implemented_tested |
| Diagnostics | recent capture tail + discovery summary | download diagnostics | implemented_tested |
| Unknown fields/enums | repair issues `unknown_field` / `unknown_enum` | repairs + logs | implemented_tested |
| Raw state sensor | full payload attributes | diagnostic entity | implemented_unverified |
| Dynamic field sensors | disabled-by-default per unmapped key | diagnostic entities | implemented_unverified |

---

## 9. Limits & client clamps

| Limit | Value | Exposed | Status | Source |
|-------|-------|---------|--------|--------|
| Grill setpoint (this cloud client) | 150–550 °F | climate min/max; service schema; `UT` clamp | implemented_tested | `const.py`, `api.py`, tests |
| Probe setpoint (this cloud client) | 100–250 °F | number entities; service; `UF`/`Uf` clamp | implemented_tested | same |
| Climate UI step | 5 °F | climate entity | implemented_tested | `climate.py` |
| Local UDP grill max (many clients) | often 500 °F | none | known_not_implemented | y3klab et al. |
| Pizza attachment guidance | do not exceed ~350 °F | none (manual only) | known_not_implemented | GMG Prime app manual PDF |
| Cold smoke guidance | ~70–90 °F | none (manual only) | known_not_implemented | same |
| HTTP timeout (this client) | 30 s | API client | implemented_tested | `const.API_TIMEOUT` |
| Poll active / idle / burst | 12 s / 60 s / 5 s | coordinator | implemented_tested | `const.py` |
| Auth retry on 401/403 | single retry | API client | implemented_tested | `api.py`, tests |

---

## 10. Integration-derived features (not GMG API)

These are computed in Home Assistant from polled state:

| Feature | Behavior | Exposed | Status |
|---------|----------|---------|--------|
| Probe ETA | Linear regression over ~15 min samples + EMA smooth | `sensor.*_probe_*_eta` | implemented_tested (math) / implemented_unverified (grill) |
| Probe connected | `foodTemp* > 0` heuristic | binary sensors | implemented_unverified |
| Probe target reached | current ≥ target and target > 0 | binary sensors; event `gmg_cloud_probe_target_reached` | implemented_tested (logic) |
| Connectivity | `/state` not 404 | `binary_sensor.*_connectivity` | implemented_unverified |
| Preferred mode | stored in runtime / options; used on turn-on | select + options | implemented_unverified |
| Raw / dynamic diagnostics | full payload + unmapped keys | sensors | implemented_unverified |
| Capture / discovery | redacted JSONL + repairs | options, service, diagnostics | implemented_tested |

---

## 11. Count summary

| Category | Items catalogued | implemented_* | known_not_implemented | unknown |
|----------|-----------------:|--------------:|----------------------:|--------:|
| Auth | 10 | 8 | 0 | 2 |
| REST endpoints (+ related hosts) | 6 | 3 | 1 | 2 |
| Grill list fields | 5 | 5 | 0 | 0 |
| Commands | 13 | 7 | 4 | 2 |
| State / telemetry fields | 23 | 19 | 1 | 3 |
| Enum values (grill/fire/warn/mode) | 27 | 25 | 0 | 2 |
| Profile control / timer / realtime protocol | 11 | 5 (read-only profile + TCP probe) | 2 | 4 |
| Capture / discovery tooling | 8 | 8 | 0 | 0 |
| Limits | 9 | 6 | 3 | 0 |

Exact row counts overlap categories; use tables above as the source of truth.

---

## 12. Gaps that need a real-grill capture

1. **Cognito token TTLs** — log `exp` claims from id/access tokens after login and after idle refresh failures.
2. **Full `/state` JSON** — capture online, offline (404), grilling, smoking, pizza, cool-down, profile active/paused, low pellets, and fault warnings; diff unexpected keys.
3. **`profileRemainingTime` units** — compare cloud value to the Prime app countdown during a known step length.
4. **`grillMode` / `profileEndMode` enums** — exercise pizza mode and profile end options in the app; record raw integers.
5. **Profile control commands** — with a test profile only, mitm or app debug logging of `PUT …/command` bodies when starting/pausing/stopping (never guess payloads on a live cook).
6. **Timer API** — create/cancel a timer in the app; watch REST and/or TCP.
7. **`remote.gmgserver.net:8061`** — optional: capture whether the app opens TCP/TLS after login; record handshake only first; do not send speculative frames to a cooking grill.
8. **`UK004!` cloud power-off** — confirmed as the app's `powerOff` string; still confirm in HA that the cloud relays it and the grill enters cool-down (integration refuses to send it unless the grill is on).
9. **Probe connected heuristic** — unplug/plug probes; record reported temps for disconnected state.

### Safe capture guidance

- Prefer a **cold grill** or dedicated short test cook; never fuzz commands mid-cook.
- Enable integration **Capture mode** (options), then use **Download diagnostics** and/or `gmg_cloud.export_capture`.
- Capture with the **official Prime app** as ground truth; compare fields this integration already reads before adding new commands.
- Files under `config/gmg_cloud_captures/` are already redacted; still avoid sharing if unsure.
- Do **not** send unknown binary/ASCII to `/command` or `:8061` until the exact payload is observed from the official app. The optional TCP probe is connect-only.

---

## 13. Source index

| Source | Role |
|--------|------|
| This repo `custom_components/gmg_cloud/*` | Implemented cloud client + HA mapping |
| [c0ryd/ha-gmg-cloud](https://github.com/c0ryd/ha-gmg-cloud) | Upstream cloud RE (Cognito, REST, commands, warning codes) |
| [brandenco/green-mountain-grill](https://github.com/brandenco/green-mountain-grill) (aka brandenc40) | Local UDP; fire/power enums |
| [FeatherKing/grillsrv](https://github.com/FeatherKing/grillsrv) | Early APK/sniff; Server Mode LAN blackout; `UH` |
| [y3klab/gmg-local](https://github.com/y3klab/gmg-local) | Local↔cloud field-name bridge; warning encoding split |
| [Aenima4six2/gmg](https://github.com/Aenima4six2/gmg) | Local UDP captures |
| [jwhitby91/gmg_home_assistant](https://github.com/jwhitby91/gmg_home_assistant) | Local HA; shared `UT`/`UF`/`UK` strings |
| [HA community GMG thread](https://community.home-assistant.io/t/green-mountain-grill/149007) | Server Mode notes; `server.gmgserver.net` mention |
| GMG Prime app manual / Play Store | Feature marketing (profiles, timers); not protocol |
