# M.A.S.H. – Maintenance And Servicing Helper

M.A.S.H. tracks things that need regular servicing (the car, the boiler, the house, appliances)
and shows a countdown to when each job is next due. It runs as a Home Assistant add-on with its
own sidebar panel.

## The panel

- **Overview**: overdue / due soon / OK counts, the most urgent job, and a card for each asset.
- **List**: every task in one table, sorted by what's due first, with category and status filters.
- **Timeline**: the next 12 months, month by month.
- **Documents**: warranties with countdowns, plus every invoice, receipt, manual and photo you've uploaded.
- **Costs**: spend per asset, per category and per year, and recent jobs.

Click an asset name to see its tasks, service history, documents, warranties and MOT history.

### Assets and tasks

When you add an asset you get suggested tasks for its type (vehicle, heating, house, solar & EV,
appliance, garden, tech). Tick the ones you want and add the date each was last done to start
the countdown straight away.

A task can be due:

- **every N days/weeks/months/years** from when it was last done,
- **every N miles** from the mileage when it was last done (vehicles), or both. **Whichever comes
  first** wins. Mileage-based due dates are estimated from your average daily mileage (worked out
  from your logs, MOT history and the odometer sensor),
- on a **fixed date** (MOT, insurance renewal, certificates). When you mark a fixed-date task done
  within a month before it's due, the anniversary is kept (like the MOT rule); otherwise the
  countdown restarts from the date it was done.

### Logging a job

Press **Done** on a task or **+ Log job**. Tick what was done, add the date, mileage, cost, who did
it and notes, and attach invoices, receipts or photos. The countdown for each ticked task resets.
The person logging is recorded from their Home Assistant login.

### Mileage

For vehicles, pick an odometer sensor (for example `sensor.driveway_i_pace_odometer`) and mileage
is read live from Home Assistant. Without a sensor, enter it by hand; logged jobs update it too.

## Configuration

| Option | Default | What it does |
|---|---|---|
| `soon_days` | 30 | A task within this many days counts as "due soon". |
| `soon_miles` | 1000 | A task within this many miles counts as "due soon". |
| `notify_services` | `[]` | Notify services to send reminders to, e.g. `mobile_app_pixel_8`. |
| `notify_days` | 30, 7, 1, 0 | Send a reminder this many days before something is due. |
| `notify_time` | 09:00 | When the daily check (reminders and DVSA refresh) runs. |
| `overdue_repeat_days` | 7 | Repeat the reminder for overdue jobs this often (0 = only once). |
| `persistent_notifications` | true | Also show reminders in Home Assistant's notifications. |
| `dvsa_*` | empty | DVSA MOT History API credentials (see below). |
| `max_upload_mb` | 25 | Largest file you can upload. |

### DVSA MOT lookup

M.A.S.H. can read MOT due dates, results, mileage and advisories from the DVSA's free MOT History API.

1. Register for the API at <https://documentation.history.mot.api.gov.uk/>.
2. DVSA emails you a **client ID**, **client secret**, **API key** and **tenant ID**. Put them in the
   add-on configuration.
3. Give your vehicle its registration in M.A.S.H. and press **DVSA refresh** on the vehicle page.
   After that it refreshes every day at `notify_time`.

The refresh updates (or creates) the vehicle's **MOT** task with the official due date, and imports
the full MOT history. That history also improves the mileage-per-day estimate.

## Home Assistant integration

### Sensors

Every task becomes a sensor, refreshed every 5 minutes and whenever something changes:

- `sensor.mash_<asset>_<task>`: state is the number of days until due (negative when overdue).
  Attributes include `status` (`overdue`, `soon`, `ok`, `unknown`), `due_date`, `due_basis`,
  `miles_left`, `due_at_miles`, `last_done`, `asset` and `task`.
- `sensor.mash_overdue` and `sensor.mash_due_soon`: counts, with the list of items in `items`.

These sensors are pushed by the add-on, so after a Home Assistant restart they reappear within a
few minutes.

### Calendar

Add Home Assistant's **Remote Calendar** integration with the URL
`http://<hostname>:8099/calendar.ics`, where `<hostname>` is shown on the add-on's Info page
(something like `a1b2c3d4-mash`). Every due date and warranty end then appears in the HA calendar.

### Reminders and events

At `notify_time` each day M.A.S.H. sends reminders at the `notify_days` thresholds through your
notify services and/or persistent notifications. It also fires a **`mash_task_due`** event, so you
can do anything else with it, such as a spoken update:

```yaml
alias: Spoken maintenance reminders
triggers:
  - trigger: event
    event_type: mash_task_due
actions:
  - action: tts.speak
    target:
      entity_id: tts.home_assistant_cloud
    data:
      media_player_entity_id: media_player.kitchen
      message: "{{ trigger.event.data.message }}"
```

## Data and backups

Everything (the database and your uploaded files) is stored in the add-on's `/data` folder, so it
is included in Home Assistant backups.
