# Changelog

## 0.1.5
- README screenshots are served from jsDelivr, so they also show on networks that block raw.githubusercontent.com.

## 0.1.4
- Example dashboard (`examples/dashboard.yaml`): automation switches, one line per collar with buttons, and a map.

## 0.1.3
- New setting: dashboard to open when a notification is tapped.

## 0.1.2
- README screenshots use full URLs so they show in the Home Assistant Marketplace.

## 0.1.1
- README: Marketplace install badge; GitHub-only install steps hidden in the Marketplace.

## 0.1.0
First release, for the Home Assistant Marketplace (and HACS on older versions) of Weenect Plus, based on hass-weenect 5.1.x by @eifinger.

- Uses Weenect's v5 API, with a live event stream and a slow safety poll; request budgeting avoids HTTP 429 lockouts.
- Built-in dog automations, each with an on/off switch: Escape Alarm, Collar Alerts, Walk Mode, Battery Saver and
  Automatic Update Mode. All are driven by the geofences set up in the Weenect app.
- New entities:
  - Escaped, Weenect Zone and Collar Status
  - Distance, Top Speed and Average Speed Today
  - Airplane Mode on Wi-Fi
  - Weenect notification settings
  - Alert Contacts
  - Ring / Vibrate / Flashlight / Super Live buttons, with durations
- Walk tracks API at `/api/weenect_plus/track/<id>`, plus an optional map tile relay.
