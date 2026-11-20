# M.A.S.H. – Maintenance And Servicing Helper

A Home Assistant add-on for tracking car servicing, MOTs, boiler services and household
maintenance, with countdowns, costs, invoices and warranties, in its own sidebar panel.

![M.A.S.H.](mash/logo.png)

## Features

- Assets (car, boiler, house, appliances…) with suggested maintenance tasks for each type
- Due by time, by mileage, or both (whichever comes first), or on a fixed date
- Live mileage from a Home Assistant odometer sensor
- Service log with costs, who did it and notes, with invoices, receipts and photos attached
- Warranties with expiry countdowns and stored documents
- DVSA MOT History lookup: MOT due date, results, mileage and advisories
- Overview, List, Timeline, Documents and Costs views
- A Home Assistant sensor per task, an iCal feed for the calendar, notifications, and a
  `mash_task_due` event for automations (for example TTS announcements)

## Install

1. In Home Assistant, go to **Settings → Add-ons → Add-on store**, open the **⋮** menu and choose
   **Repositories**.
2. Add `https://github.com/Hnners/M.A.S.H.` and close the dialog.
3. Find **M.A.S.H.** in the store, install it, turn on **Show in sidebar**, and start it.

See [mash/DOCS.md](mash/DOCS.md) for configuration, the DVSA set-up, sensors, the calendar and notifications.

## Development

```bash
cd mash
pip install -r requirements.txt
MASH_DATA=./data HA_URL=http://homeassistant.local:8123 HA_TOKEN=<long-lived token> \
  python -m uvicorn app.main:app --reload --port 8099
```

Then open <http://localhost:8099>. Without `HA_TOKEN` it runs standalone (no sensors or notifications).
