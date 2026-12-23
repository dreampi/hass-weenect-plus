# Weenect Plus for Home Assistant

A Home Assistant integration for [Weenect](https://www.weenect.com/) GPS dog trackers, with live updates and a
built-in escape alarm.

It is based on [hass-weenect](https://github.com/eifinger/hass-weenect) by @eifinger (MIT), reworked for Weenect's
current API:

- **Live updates.** The collar's position arrives the moment Weenect receives it, through Weenect's event stream,
  without polling every few seconds. A slow safety poll runs in the background.
- **No rate-limit lockouts.** Requests are budgeted, so the account isn't blocked by Weenect's limit (HTTP 429).
- **Built-in dog automations** that use the geofences you draw in the Weenect app. Each one has an on/off switch.

> Not affiliated with Weenect. Uses the same API as Weenect's own web app. Community-made: like everything in the
> Marketplace, it is not tested or supported by Home Assistant.

## Screenshots

| Sensors | Controls | Diagnostics |
|:---:|:---:|:---:|
| <img src="https://raw.githubusercontent.com/dreampi/hass-weenect-plus/main/docs/images/sensors.png" alt="Sensors: average and top speed today, collar status, distance today, Weenect zone" width="260"> | <img src="https://raw.githubusercontent.com/dreampi/hass-weenect-plus/main/docs/images/configuration.png" alt="Controls: super live, airplane mode on Wi-Fi, flashlight, ring, vibrate, durations and update mode" width="260"> | <img src="https://raw.githubusercontent.com/dreampi/hass-weenect-plus/main/docs/images/diagnostic.png" alt="Diagnostics: battery, charging, deep sleep, GSM strength, online, last message, subscription" width="260"> |

<!-- ha-marketplace:exclude-start -->
## Installation

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=dreampi&repository=hass-weenect-plus&category=integration)

### Marketplace (recommended, Home Assistant 2026.11+)
1. *Settings → Marketplace* (accept the community-content notice the first time).
2. Search for **Weenect Plus**. If it isn't listed yet, add `https://github.com/dreampi/hass-weenect-plus` as a
   custom repository (type **Integration**) from the Marketplace menu.
3. Install it and restart Home Assistant.

On Home Assistant older than 2026.11, add the same repository in HACS as a custom repository.
3. *Settings → Devices & services → Add integration → Weenect Plus*, and sign in with your Weenect account.

### Manual
Copy `custom_components/weenect_plus` into your `config/custom_components/` folder and restart Home Assistant.

> Don't run this alongside the original `weenect` integration on the same account: the two would compete for
> the same API allowance.
<!-- ha-marketplace:exclude-end -->

## Set up your geofences first

Everything below uses the **geofences on each collar**, set up in the Weenect app:
*Tracker → Zones → add a zone*. Circles and polygons both work, and a collar can have several (home, farm, a
friend's garden...).

- A dog counts as **escaped** when it is outside **every** geofence on its collar.
- A collar with **no** geofences never counts as escaped.
- Geofences are re-read every 10 minutes, so changes made in the app are picked up automatically.

## Dog automations

All of them are **off by default** except *Collar Alerts*. Turn them on with their switches, and adjust the
settings under *Devices & services → Weenect Plus → Configure*.

| Switch | Where | What it does |
|---|---|---|
| **Escape Alarm** | each collar | When the dog leaves its geofences: starts super live at once, then waits for the *false-alarm check* (30 s); GPS drift near the edge usually corrects itself in that time. If the dog is still out, it notifies the phones and flashes the collar light through a 60 s countdown, then alternates **ring** and **buzz**, with the light and super live renewed every 30 min, until the dog is back inside a geofence or *Walk Mode* is turned on. After 10 min it sends a **critical alert**, which sounds even on silent. If the collar drops offline during the false-alarm check, nobody is told until it reconnects and is still out. |
| **Collar Alerts** | each collar | Notifies when a collar has been offline for 5 min (with Weenect's reason, e.g. *out of GSM network*), when it is back online, and when its battery is low (20%). |
| **Walk Mode** | Weenect Plus device | You're out with the dogs: pauses the escape alarms and puts the collars on the walk update mode. It turns off by itself **2 min after every dog is back inside**, or after 30 min if no dog ever left. |
| **Battery Saver** | Weenect Plus device | Puts the collars on *eco* (5 min updates). It turns off by itself once every dog is back inside. |
| **Automatic Update Mode** | Weenect Plus device | Sets each collar's update mode: *smart* at home, *active* on walks, *eco* with Battery Saver. It never touches a collar while its alarm is running, and skips the change if the collar is already on that mode. |

**Notification buttons.** Long-press the escape notification on your phone (Home Assistant Companion app) to get:
- **Out with dogs**: turns on Walk Mode, which stops the alarm.
- **Sound alarm now**: skips the countdown.

**Phones.** By default every phone with the Home Assistant app is notified. To change this, pick specific
`notify.*` services in the settings.

### Settings

| Setting | Default |
|---|---|
| Phones to notify | every phone with the HA app |
| Dashboard to open from notifications | none (opens the app) |
| Escape delay (time outside before a dog counts as escaped) | 15 s |
| False-alarm check | 30 s |
| Countdown before the alarm | 60 s |
| Critical alert after | 10 min (0 = off) |
| Update mode at home / on walks | smart / active |
| Walk Mode turns off if no dog left within | 30 min |
| Collar offline alert after | 5 min |
| Low battery alert at | 20% (0 = off) |

## Example dashboard

[`examples/dashboard.yaml`](examples/dashboard.yaml) is a compact dog page:
- a centred row of the automation switches (Walk mode, Battery saver, each dog's alarm), which light up when on
- one line per collar with its status, battery and **Ring / Light / Super live / Stop ring** buttons
- a map with the collars' recent trails

Paste it in *Edit dashboard → ⋮ → Raw configuration editor*, then replace `rex` / `bella` with your collars'
names.

## Entities (per collar)

- `device_tracker`: the collar's position (Home Assistant zones decide home/away).
- **Escaped** (binary sensor), with `weenect_zone` and `alarm_running` attributes.
- **Weenect Zone**: which geofence the collar is in, `outside`, or `none set`. The geofences and Wi-Fi zones are
  in its attributes.
- **Collar Status**: Weenect's own states: *Connected*, *Power saving area*, *Airplane mode*, *Out of GSM
  network*, *No more battery*, ...
- **Battery**, **GSM Strength**, **Location Accuracy**, **Offline Reason**, **Last Message Received**, plus
  **Charging**, **Deep Sleep** and **Is Online** binary sensors.
- **Distance Today**, **Top Speed Today**, **Average Speed Today**: from Weenect's position history.
- **Update Mode** (select). **Ring / Vibrate / Flashlight / Super Live** buttons, with duration selects.
- **Airplane Mode on Wi-Fi** (switch): lets the collar sleep while it is on a Wi-Fi battery-saver zone.
- **Weenect … Alerts by App / Email / SMS** (switches): Weenect's own notification settings. Email and SMS
  are hidden by default.
- **Alert Contacts**: the number of SOS contacts (names only), and the button messages.

## Services

| Service | |
|---|---|
| `weenect_plus.ring`, `vibrate` | with an optional `duration` in seconds |
| `weenect_plus.flashlight` | `duration` in minutes, `mode` (steady / flashing) |
| `stop_ring`, `stop_vibrate`, `flashlight_off` | |
| `activate_super_live`, `stop_super_live` | super live with an optional `duration`, 1–30 min |
| `refresh_location`, `set_update_interval` | |
| `add_geofence`, `remove_geofence` | create or delete a circular Weenect geofence |

## Walk tracks API

`GET /api/weenect_plus/track/<tracker id>?hours=3` (Home Assistant login required) returns the collar's positions
for the last 1–72 hours, plus distance and speed statistics, for use in your own map cards.

## Credits and licence

MIT. Original integration © 2021 Kevin Stillhammer (@eifinger). See [LICENSE](LICENSE).
