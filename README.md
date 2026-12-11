# ha-sigenergy

Home Assistant custom integration for a Sigenergy system through SigenCloud (the API the mySigen app uses). No Modbus TCP needed.

## Setup

Settings → Devices & services → Add integration → Sigenergy, then enter:

- API base URL (`https://api-aus.sigencloud.com` for Australia)
- Access token and refresh token from your mySigen login (the refresh token lets the integration renew the access token itself; without it you'll be asked to log in again when the token expires)
- Station ID

## Entities

Battery SOC, battery power, PV power, load, grid power (export positive), grid export, grid import, EV power, PV energy today. Polled every 30 seconds.

## Action: `sigenergy.set_mode`

Overrides the battery for 30, 60, 90 or 120 minutes: `charge`, `discharge` (optional `power` in kW, 0.5–16), `hold`, `self_consume`, or `stop` to end the override. Returns the API's `code` and `msg`.
