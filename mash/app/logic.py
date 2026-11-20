"""Due-date maths: time and/or mileage intervals, whichever comes first."""
import calendar
import re
from datetime import date, timedelta

UNIT_DAYS = {"days": 1, "weeks": 7, "months": 30.44, "years": 365.25}


def parse_date(s):
    if not s:
        return None
    try:
        return date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


def add_interval(d, value, unit):
    if value is None:
        return None
    value = int(value)
    if unit == "days":
        return d + timedelta(days=value)
    if unit == "weeks":
        return d + timedelta(weeks=value)
    months = value * 12 if unit == "years" else value
    y = d.year + (d.month - 1 + months) // 12
    m = (d.month - 1 + months) % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def interval_days(value, unit):
    if not value:
        return None
    return value * UNIT_DAYS.get(unit or "months", 30.44)


def slugify(s):
    return re.sub(r"[^a-z0-9]+", "_", (s or "").lower()).strip("_")[:60] or "item"


def next_fixed_after_done(task, done):
    """For fixed-date tasks (e.g. MOT), work out the next due date after completing it.

    Done within a month before the due date keeps the anniversary (like the MOT rule);
    otherwise the clock restarts from the date it was done.
    """
    fixed = parse_date(task.get("fixed_due_date"))
    val, unit = task.get("interval_value"), task.get("interval_unit")
    if not val:
        return task.get("fixed_due_date")  # no interval: leave the date for the user to update
    if fixed and fixed - timedelta(days=31) <= done <= fixed:
        return add_interval(fixed, val, unit).isoformat()
    return add_interval(done, val, unit).isoformat()


def compute_task(task, mileage=None, miles_per_day=None, today=None, soon_days=30, soon_miles=1000):
    today = today or date.today()
    out = dict(task)
    due_date = parse_date(task.get("fixed_due_date"))
    last = parse_date(task.get("last_done_date"))
    if not due_date and last and task.get("interval_value"):
        due_date = add_interval(last, task["interval_value"], task.get("interval_unit"))

    days_left = (due_date - today).days if due_date else None
    due_miles = miles_left = est_date = None
    if task.get("interval_miles") and task.get("last_done_mileage") is not None:
        due_miles = task["last_done_mileage"] + task["interval_miles"]
        if mileage is not None:
            miles_left = due_miles - mileage
            if miles_per_day and miles_per_day > 0:
                est_date = today + timedelta(days=int(max(miles_left, 0) / miles_per_day)) if miles_left > 0 else today

    # effective countdown: whichever comes first
    candidates = []
    if days_left is not None:
        candidates.append(("date", days_left, due_date))
    if est_date is not None:
        candidates.append(("mileage", (est_date - today).days if miles_left > 0 else min(-1, int(miles_left / (miles_per_day or 1))), est_date))
    basis, eff_days, eff_date = (None, None, None)
    if candidates:
        basis, eff_days, eff_date = min(candidates, key=lambda c: c[1])
    elif miles_left is not None:
        basis = "mileage"

    # fraction of the interval remaining (for rings/bars)
    fracs = []
    idays = interval_days(task.get("interval_value"), task.get("interval_unit"))
    if days_left is not None and idays:
        fracs.append(days_left / idays)
    elif days_left is not None:
        fracs.append(min(days_left / 365, 1))
    if miles_left is not None and task.get("interval_miles"):
        fracs.append(miles_left / task["interval_miles"])
    pct = max(0.0, min(1.0, min(fracs))) if fracs else None

    if (eff_days is not None and eff_days < 0) or (miles_left is not None and miles_left < 0):
        status = "overdue"
    elif (eff_days is not None and eff_days <= soon_days) or (miles_left is not None and miles_left <= soon_miles):
        status = "soon"
    elif eff_days is not None or miles_left is not None:
        status = "ok"
    else:
        status = "unknown"
    if status == "overdue":
        pct = 0.0

    out.update(
        due_date=due_date.isoformat() if due_date else None,
        days_left=days_left,
        due_miles=due_miles,
        miles_left=round(miles_left) if miles_left is not None else None,
        est_mileage_date=est_date.isoformat() if est_date else None,
        effective_days=eff_days,
        effective_date=eff_date.isoformat() if eff_date else None,
        basis=basis,
        status=status,
        pct=pct,
    )
    return out


def compute_warranty(w, today=None, soon_days=30):
    today = today or date.today()
    exp = parse_date(w.get("expiry_date"))
    start = parse_date(w.get("start_date"))
    days_left = (exp - today).days if exp else None
    pct = None
    if exp and start and exp > start:
        pct = max(0.0, min(1.0, (exp - today).days / (exp - start).days))
    status = "unknown"
    if days_left is not None:
        status = "expired" if days_left < 0 else ("soon" if days_left <= soon_days else "ok")
    return dict(w, days_left=days_left, pct=pct, status=status)


# Suggested tasks offered when you add an asset. (name, value, unit, miles)
PRESETS = {
    "vehicle": [
        ("MOT", 12, "months", None),
        ("Annual service", 12, "months", 16000),
        ("Tyre check / rotation", 6, "months", 6000),
        ("Brake fluid change", 24, "months", None),
        ("Cabin / pollen filter", 12, "months", None),
        ("Wiper blades", 12, "months", None),
        ("12V battery check", 12, "months", None),
        ("Insurance renewal", 12, "months", None),
        ("Vehicle tax (VED)", 12, "months", None),
        ("Breakdown cover renewal", 12, "months", None),
    ],
    "boiler": [
        ("Annual service", 12, "months", None),
        ("Gas safety check", 12, "months", None),
        ("Pressure check", 1, "months", None),
        ("Bleed radiators", 12, "months", None),
    ],
    "house": [
        ("Smoke & CO alarm test", 1, "months", None),
        ("Clear gutters", 6, "months", None),
        ("Extractor / cooker hood filters", 3, "months", None),
        ("EICR (electrical inspection)", 5, "years", None),
        ("Home insurance renewal", 12, "months", None),
        ("Chimney sweep", 12, "months", None),
        ("Check stopcock", 12, "months", None),
    ],
    "energy": [
        ("Solar panel clean", 12, "months", None),
        ("Inverter / battery check", 12, "months", None),
        ("EV charger inspection", 12, "months", None),
    ],
    "appliance": [
        ("Filter clean", 1, "months", None),
        ("Descale", 3, "months", None),
        ("Deep clean / maintenance wash", 1, "months", None),
    ],
    "garden": [
        ("Mower service / blade sharpen", 12, "months", None),
        ("Hedge trim", 4, "months", None),
        ("Treat fence / decking", 24, "months", None),
    ],
    "tech": [
        ("NAS drive health check", 3, "months", None),
        ("Backup restore test", 6, "months", None),
        ("Replace robot vacuum brushes / filter", 6, "months", None),
    ],
    "other": [],
}

CATEGORIES = {
    "vehicle": "Vehicle",
    "boiler": "Heating",
    "house": "House",
    "energy": "Solar & EV",
    "appliance": "Appliance",
    "garden": "Garden",
    "tech": "Tech",
    "other": "Other",
}
