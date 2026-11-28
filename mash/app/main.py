"""M.A.S.H. — Maintenance And Servicing Helper. Home Assistant add-on backend."""
import asyncio
import hashlib
import json
import logging
import mimetypes
import os
import time
import uuid
from datetime import date, datetime, timedelta
from typing import List, Optional

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import db, dvsa, ha
from .logic import (CATEGORIES, PRESETS, compute_task, compute_warranty, next_fixed_after_done,
                    parse_date, slugify)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("mash")

VERSION = "0.1.3"
HERE = os.path.dirname(__file__)


def _assets_fingerprint():
    """A short hash of the page's script and styles, put on their URLs so a browser
    fetches them again whenever they change, whatever the version number says."""
    digest = hashlib.sha1()
    for name in ("style.css", "app.js"):
        with open(os.path.join(HERE, "static", name), "rb") as f:
            digest.update(f.read())
    return digest.hexdigest()[:10]


ASSETS = _assets_fingerprint()
OPTIONS_PATH = os.path.join(db.DATA_DIR, "options.json")
DEFAULTS = {
    "soon_days": 30,
    "soon_miles": 1000,
    "notify_services": [],
    "notify_days": [30, 7, 1, 0],
    "notify_time": "09:00",
    "overdue_repeat_days": 7,
    "persistent_notifications": True,
    "dvsa_client_id": "",
    "dvsa_client_secret": "",
    "dvsa_api_key": "",
    "dvsa_tenant_id": "",
    "max_upload_mb": 25,
}


def options():
    o = dict(DEFAULTS)
    try:
        with open(OPTIONS_PATH) as f:
            o.update({k: v for k, v in json.load(f).items() if v is not None})
    except (OSError, ValueError):
        pass
    return o


app = FastAPI(title="M.A.S.H.", version=VERSION, docs_url=None, redoc_url=None)


def user_of(request: Request):
    return (request.headers.get("X-Remote-User-Display-Name")
            or request.headers.get("X-Remote-User-Name") or "")


# --------------------------------------------------------------------------- mileage

_mileage_cache = {}  # asset_id -> (value, ts)
_rate_cache = {}     # asset_id -> (rate, ts)


async def current_mileage(asset):
    if asset.get("odometer_entity"):
        hit = _mileage_cache.get(asset["id"])
        if hit and time.time() - hit[1] < 60:
            return hit[0]
        st = await ha.get_state(asset["odometer_entity"])
        if st:
            try:
                v = float(st["state"])
                unit = (st.get("attributes", {}).get("unit_of_measurement") or "mi").lower()
                if unit in ("km", "kilometers", "kilometres"):
                    v *= 0.621371
                _mileage_cache[asset["id"]] = (v, time.time())
                return v
            except (TypeError, ValueError):
                pass
        if hit:
            return hit[0]
    return asset.get("manual_mileage")


def _history_points(con, asset_id):
    pts = []
    for l in db.rows(con, "SELECT date, mileage FROM logs WHERE asset_id=? AND mileage IS NOT NULL", (asset_id,)):
        d = parse_date(l["date"])
        if d:
            pts.append((d, l["mileage"]))
    for t in db.rows(con, "SELECT completed_date, odometer, odometer_unit FROM mot_tests WHERE asset_id=? AND odometer IS NOT NULL", (asset_id,)):
        d = parse_date(t["completed_date"])
        if d:
            pts.append((d, dvsa.miles(t["odometer"], t["odometer_unit"])))
    return sorted(pts)


async def mileage_rate(con, asset, mileage):
    hit = _rate_cache.get(asset["id"])
    if hit and time.time() - hit[1] < 3600:
        return hit[0]
    rate = None
    today = date.today()
    pts = _history_points(con, asset["id"])
    if mileage is not None:
        pts.append((today, mileage))
    window = [p for p in pts if p[0] >= today - timedelta(days=730)]
    if len(window) >= 2:
        (d0, v0), (d1, v1) = window[0], window[-1]
        if (d1 - d0).days >= 30 and v1 > v0:
            rate = (v1 - v0) / (d1 - d0).days
    if rate is None and asset.get("odometer_entity"):
        rate = await ha.mileage_rate(asset["odometer_entity"])
    _rate_cache[asset["id"]] = (rate, time.time())
    return rate


# --------------------------------------------------------------------------- building views

async def build(include_archived=False):
    o = options()
    today = date.today()
    out = []
    with db.connect() as con:
        assets = db.rows(con, "SELECT * FROM assets" + ("" if include_archived else " WHERE archived=0") + " ORDER BY name COLLATE NOCASE")
        for a in assets:
            mileage = await current_mileage(a) if a["category"] == "vehicle" or a.get("odometer_entity") else a.get("manual_mileage")
            rate = await mileage_rate(con, a, mileage) if mileage is not None else None
            tasks = db.rows(con, "SELECT * FROM tasks WHERE asset_id=? ORDER BY name COLLATE NOCASE", (a["id"],))
            a["mileage"] = round(mileage) if mileage is not None else None
            a["miles_per_day"] = round(rate, 1) if rate else None
            a["tasks"] = [compute_task(t, mileage, rate, today, o["soon_days"], o["soon_miles"]) for t in tasks]
            a["tasks"].sort(key=_sort_key)
            a["warranties"] = [compute_warranty(w, today, o["soon_days"]) for w in
                               db.rows(con, "SELECT * FROM warranties WHERE asset_id=? ORDER BY expiry_date", (a["id"],))]
            a["category_label"] = CATEGORIES.get(a["category"], "Other")
            out.append(a)
    return out


def _sort_key(t):
    order = {"overdue": 0, "soon": 1, "ok": 2, "unknown": 3}[t["status"]]
    d = t["effective_days"]
    if d is None and t.get("miles_left") is not None:
        d = t["miles_left"] / 30
    return (order, d if d is not None else 10 ** 6)


def summarise(assets):
    tasks = [t for a in assets for t in a["tasks"]]
    counts = {s: sum(1 for t in tasks if t["status"] == s) for s in ("overdue", "soon", "ok", "unknown")}
    year = str(date.today().year)
    with db.connect() as con:
        spent = db.row(con, "SELECT COALESCE(SUM(cost),0) AS s FROM logs WHERE substr(date,1,4)=?", (year,))["s"]
    return {**counts, "spent_this_year": round(spent, 2), "year": int(year)}


def all_tasks_flat(assets):
    flat = []
    for a in assets:
        for t in a["tasks"]:
            flat.append(dict(t, asset_name=a["name"], asset_category=a["category"], asset_mileage=a["mileage"]))
    flat.sort(key=_sort_key)
    return flat


# --------------------------------------------------------------------------- API: overview & views

@app.get("/api/overview")
async def overview():
    assets = await build()
    flat = all_tasks_flat(assets)
    next_up = next((t for t in flat if t["status"] in ("overdue", "soon")), flat[0] if flat else None)
    warranties = sorted([dict(w, asset_name=a["name"]) for a in assets for w in a["warranties"]],
                        key=lambda w: w["days_left"] if w["days_left"] is not None else 10 ** 6)
    return {"summary": summarise(assets), "assets": assets, "next_up": next_up,
            "warranties_soon": [w for w in warranties if w["status"] in ("soon",)][:5]}


@app.get("/api/tasks")
async def list_tasks():
    return all_tasks_flat(await build())


@app.get("/api/timeline")
async def timeline(months: int = 12):
    assets = await build()
    today = date.today()
    end = today + timedelta(days=int(months * 30.44))
    events = []
    for a in assets:
        for t in a["tasks"]:
            d = parse_date(t["effective_date"])
            if d and d <= end:
                events.append({"date": d.isoformat(), "type": "task", "title": t["name"], "asset": a["name"],
                               "asset_id": a["id"], "task_id": t["id"], "status": t["status"], "basis": t["basis"],
                               "overdue": d < today})
        for w in a["warranties"]:
            d = parse_date(w["expiry_date"])
            if d and today - timedelta(days=30) <= d <= end:
                events.append({"date": d.isoformat(), "type": "warranty", "title": f"{w['name']} warranty ends",
                               "asset": a["name"], "asset_id": a["id"], "status": w["status"], "overdue": d < today})
    events.sort(key=lambda e: e["date"])
    return events


@app.get("/api/costs")
async def costs():
    with db.connect() as con:
        by_year = db.rows(con, "SELECT substr(date,1,4) AS year, ROUND(SUM(cost),2) AS total, COUNT(*) AS jobs FROM logs WHERE cost IS NOT NULL GROUP BY year ORDER BY year DESC")
        by_asset = db.rows(con, """SELECT a.id, a.name, a.category, substr(l.date,1,4) AS year, ROUND(SUM(l.cost),2) AS total
                                   FROM logs l JOIN assets a ON a.id=l.asset_id WHERE l.cost IS NOT NULL
                                   GROUP BY a.id, year ORDER BY year DESC, total DESC""")
        by_category = db.rows(con, """SELECT a.category, substr(l.date,1,4) AS year, ROUND(SUM(l.cost),2) AS total
                                      FROM logs l JOIN assets a ON a.id=l.asset_id WHERE l.cost IS NOT NULL
                                      GROUP BY a.category, year ORDER BY year DESC, total DESC""")
        recent = db.rows(con, """SELECT l.*, a.name AS asset_name FROM logs l JOIN assets a ON a.id=l.asset_id
                                 ORDER BY l.date DESC, l.id DESC LIMIT 50""")
        lifetime = db.rows(con, """SELECT a.id, a.name, ROUND(COALESCE(SUM(l.cost),0),2) AS total, COUNT(l.id) AS jobs
                                   FROM assets a LEFT JOIN logs l ON l.asset_id=a.id GROUP BY a.id ORDER BY total DESC""")
    for c in by_category:
        c["label"] = CATEGORIES.get(c["category"], "Other")
    return {"by_year": by_year, "by_asset": by_asset, "by_category": by_category, "recent": recent, "lifetime": lifetime}


@app.get("/api/meta")
async def meta(request: Request):
    o = options()
    return {
        "version": VERSION,
        "categories": CATEGORIES,
        "presets": {k: [{"name": n, "interval_value": v, "interval_unit": u, "interval_miles": m} for n, v, u, m in p]
                    for k, p in PRESETS.items()},
        "dvsa_configured": dvsa.configured(o),
        "ha_connected": ha.available(),
        "soon_days": o["soon_days"],
        "soon_miles": o["soon_miles"],
        "notify_services": o["notify_services"],
        "hostname": os.environ.get("HOSTNAME", ""),
        "user": user_of(request),
    }


@app.get("/api/ha/odometers")
async def odometer_entities():
    out = []
    for s in await ha.all_states():
        a = s.get("attributes", {})
        if s["entity_id"].startswith("sensor.") and (a.get("device_class") == "distance" or "odometer" in s["entity_id"] or "mileage" in s["entity_id"]):
            out.append({"entity_id": s["entity_id"], "name": a.get("friendly_name", s["entity_id"]),
                        "state": s["state"], "unit": a.get("unit_of_measurement", "")})
    return sorted(out, key=lambda x: ("odometer" not in x["entity_id"], x["entity_id"]))


# --------------------------------------------------------------------------- API: assets

class AssetIn(BaseModel):
    name: str
    category: str = "other"
    description: str = ""
    make: str = ""
    model: str = ""
    registration: str = ""
    odometer_entity: str = ""
    manual_mileage: Optional[float] = None
    purchase_date: Optional[str] = None
    notes: str = ""
    archived: bool = False
    tasks: List[dict] = []  # presets chosen when creating


ASSET_FIELDS = ["name", "category", "description", "make", "model", "registration", "odometer_entity",
                "manual_mileage", "purchase_date", "notes", "archived"]


@app.get("/api/assets/{asset_id}")
async def get_asset(asset_id: int):
    assets = await build(include_archived=True)
    a = next((x for x in assets if x["id"] == asset_id), None)
    if not a:
        raise HTTPException(404, "Asset not found")
    with db.connect() as con:
        a["logs"] = _logs(con, "WHERE l.asset_id=?", (asset_id,))
        a["documents"] = db.rows(con, "SELECT * FROM documents WHERE asset_id=? ORDER BY uploaded_at DESC", (asset_id,))
        a["mot_tests"] = db.rows(con, "SELECT * FROM mot_tests WHERE asset_id=? ORDER BY completed_date DESC", (asset_id,))
    return a


@app.post("/api/assets")
async def create_asset(body: AssetIn):
    data = body.model_dump()
    with db.connect() as con:
        cur = con.execute(
            "INSERT INTO assets(name,category,description,make,model,registration,odometer_entity,manual_mileage,manual_mileage_date,purchase_date,notes) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (data["name"], data["category"], data["description"], data["make"], data["model"],
             data["registration"].upper().strip(), data["odometer_entity"], data["manual_mileage"],
             date.today().isoformat() if data["manual_mileage"] is not None else None, data["purchase_date"], data["notes"]))
        aid = cur.lastrowid
        for t in data["tasks"]:
            _insert_task(con, aid, data["name"], t)
    return {"id": aid}


@app.put("/api/assets/{asset_id}")
async def update_asset(asset_id: int, body: AssetIn):
    data = body.model_dump()
    data["registration"] = data["registration"].upper().strip()
    with db.connect() as con:
        old = db.row(con, "SELECT * FROM assets WHERE id=?", (asset_id,))
        if not old:
            raise HTTPException(404, "Asset not found")
        sets = ", ".join(f"{f}=?" for f in ASSET_FIELDS)
        vals = [data[f] for f in ASSET_FIELDS]
        if data["manual_mileage"] != old["manual_mileage"]:
            sets += ", manual_mileage_date=?"
            vals.append(date.today().isoformat())
        con.execute(f"UPDATE assets SET {sets} WHERE id=?", (*vals, asset_id))
    _mileage_cache.pop(asset_id, None)
    _rate_cache.pop(asset_id, None)
    asyncio.create_task(push_sensors())
    return {"ok": True}


@app.delete("/api/assets/{asset_id}")
async def delete_asset(asset_id: int):
    with db.connect() as con:
        docs = db.rows(con, "SELECT stored_name FROM documents WHERE asset_id=?", (asset_id,))
        con.execute("DELETE FROM documents WHERE asset_id=?", (asset_id,))
        con.execute("DELETE FROM assets WHERE id=?", (asset_id,))
    for d in docs:
        _remove_file(d["stored_name"])
    asyncio.create_task(push_sensors())
    return {"ok": True}


# --------------------------------------------------------------------------- API: tasks

class TaskIn(BaseModel):
    name: str
    interval_value: Optional[int] = None
    interval_unit: str = "months"
    interval_miles: Optional[int] = None
    fixed_due_date: Optional[str] = None
    last_done_date: Optional[str] = None
    last_done_mileage: Optional[float] = None
    notify: bool = True
    notes: str = ""


def _unique_slug(con, base):
    slug, n = base, 2
    while db.row(con, "SELECT 1 FROM tasks WHERE entity_slug=?", (slug,)):
        slug, n = f"{base}_{n}", n + 1
    return slug


def _insert_task(con, asset_id, asset_name, t):
    slug = _unique_slug(con, f"{slugify(asset_name)}_{slugify(t.get('name'))}")
    cur = con.execute(
        "INSERT INTO tasks(asset_id,name,interval_value,interval_unit,interval_miles,fixed_due_date,last_done_date,last_done_mileage,notify,source,entity_slug,notes) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (asset_id, t.get("name"), t.get("interval_value") or None, t.get("interval_unit") or "months",
         t.get("interval_miles") or None, t.get("fixed_due_date") or None, t.get("last_done_date") or None,
         t.get("last_done_mileage"), 1 if t.get("notify", True) else 0, t.get("source", "manual"), slug, t.get("notes", "")))
    return cur.lastrowid


@app.post("/api/assets/{asset_id}/tasks")
async def create_task(asset_id: int, body: TaskIn):
    with db.connect() as con:
        a = db.row(con, "SELECT name FROM assets WHERE id=?", (asset_id,))
        if not a:
            raise HTTPException(404, "Asset not found")
        tid = _insert_task(con, asset_id, a["name"], body.model_dump())
    asyncio.create_task(push_sensors())
    return {"id": tid}


@app.put("/api/tasks/{task_id}")
async def update_task(task_id: int, body: TaskIn):
    d = body.model_dump()
    with db.connect() as con:
        if not db.row(con, "SELECT 1 FROM tasks WHERE id=?", (task_id,)):
            raise HTTPException(404, "Task not found")
        con.execute("""UPDATE tasks SET name=?, interval_value=?, interval_unit=?, interval_miles=?, fixed_due_date=?,
                       last_done_date=?, last_done_mileage=?, notify=?, notes=? WHERE id=?""",
                    (d["name"], d["interval_value"] or None, d["interval_unit"], d["interval_miles"] or None,
                     d["fixed_due_date"] or None, d["last_done_date"] or None, d["last_done_mileage"],
                     1 if d["notify"] else 0, d["notes"], task_id))
    asyncio.create_task(push_sensors())
    return {"ok": True}


@app.delete("/api/tasks/{task_id}")
async def delete_task(task_id: int):
    with db.connect() as con:
        con.execute("DELETE FROM tasks WHERE id=?", (task_id,))
    asyncio.create_task(push_sensors())
    return {"ok": True}


# --------------------------------------------------------------------------- API: service log

class LogIn(BaseModel):
    asset_id: int
    date: str
    title: str = ""
    task_ids: List[int] = []
    mileage: Optional[float] = None
    cost: Optional[float] = None
    provider: str = ""
    notes: str = ""


def _logs(con, where, params):
    logs = db.rows(con, f"""SELECT l.*, a.name AS asset_name FROM logs l JOIN assets a ON a.id=l.asset_id
                            {where} ORDER BY l.date DESC, l.id DESC""", params)
    for l in logs:
        l["tasks"] = db.rows(con, "SELECT t.id, t.name FROM log_tasks lt JOIN tasks t ON t.id=lt.task_id WHERE lt.log_id=?", (l["id"],))
        l["documents"] = db.rows(con, "SELECT id, title, kind, filename, mime, size FROM documents WHERE log_id=?", (l["id"],))
    return logs


@app.get("/api/logs")
async def list_logs(asset_id: Optional[int] = None):
    with db.connect() as con:
        if asset_id:
            return _logs(con, "WHERE l.asset_id=?", (asset_id,))
        return _logs(con, "", ())


@app.post("/api/logs")
async def create_log(body: LogIn, request: Request):
    d = body.model_dump()
    done = parse_date(d["date"])
    if not done:
        raise HTTPException(400, "Invalid date")
    with db.connect() as con:
        asset = db.row(con, "SELECT * FROM assets WHERE id=?", (d["asset_id"],))
        if not asset:
            raise HTTPException(404, "Asset not found")
        tasks = [db.row(con, "SELECT * FROM tasks WHERE id=? AND asset_id=?", (tid, d["asset_id"])) for tid in d["task_ids"]]
        tasks = [t for t in tasks if t]
        title = d["title"].strip() or ", ".join(t["name"] for t in tasks) or "Service"
        cur = con.execute("INSERT INTO logs(asset_id,date,title,mileage,cost,provider,notes,user) VALUES(?,?,?,?,?,?,?,?)",
                          (d["asset_id"], done.isoformat(), title, d["mileage"], d["cost"], d["provider"], d["notes"], user_of(request)))
        lid = cur.lastrowid
        for t in tasks:
            con.execute("INSERT INTO log_tasks(log_id,task_id) VALUES(?,?)", (lid, t["id"]))
            last = parse_date(t["last_done_date"])
            if last and last > done:
                continue  # logging an older job: don't move the countdown backwards
            fixed = next_fixed_after_done(t, done) if t["fixed_due_date"] else None
            con.execute("UPDATE tasks SET last_done_date=?, last_done_mileage=COALESCE(?, last_done_mileage), fixed_due_date=? WHERE id=?",
                        (done.isoformat(), d["mileage"], fixed, t["id"]))
        if d["mileage"] is not None and not asset["odometer_entity"] and (asset["manual_mileage"] or 0) < d["mileage"]:
            con.execute("UPDATE assets SET manual_mileage=?, manual_mileage_date=? WHERE id=?", (d["mileage"], done.isoformat(), asset["id"]))
    _rate_cache.pop(d["asset_id"], None)
    asyncio.create_task(push_sensors())
    return {"id": lid}


@app.put("/api/logs/{log_id}")
async def update_log(log_id: int, body: LogIn):
    d = body.model_dump()
    with db.connect() as con:
        if not db.row(con, "SELECT 1 FROM logs WHERE id=?", (log_id,)):
            raise HTTPException(404, "Log not found")
        con.execute("UPDATE logs SET date=?, title=?, mileage=?, cost=?, provider=?, notes=? WHERE id=?",
                    (d["date"], d["title"] or "Service", d["mileage"], d["cost"], d["provider"], d["notes"], log_id))
    return {"ok": True}


@app.delete("/api/logs/{log_id}")
async def delete_log(log_id: int):
    with db.connect() as con:
        linked = [r["task_id"] for r in db.rows(con, "SELECT task_id FROM log_tasks WHERE log_id=?", (log_id,))]
        con.execute("DELETE FROM logs WHERE id=?", (log_id,))
        # roll each task's "last done" back to its most recent remaining log
        for tid in linked:
            prev = db.row(con, """SELECT l.date, l.mileage FROM log_tasks lt JOIN logs l ON l.id=lt.log_id
                                  WHERE lt.task_id=? ORDER BY l.date DESC LIMIT 1""", (tid,))
            con.execute("UPDATE tasks SET last_done_date=?, last_done_mileage=? WHERE id=? AND source!='dvsa'",
                        (prev["date"] if prev else None, prev["mileage"] if prev else None, tid))
    asyncio.create_task(push_sensors())
    return {"ok": True}


# --------------------------------------------------------------------------- API: warranties

class WarrantyIn(BaseModel):
    asset_id: Optional[int] = None
    name: str
    provider: str = ""
    start_date: Optional[str] = None
    expiry_date: str
    notes: str = ""


@app.get("/api/warranties")
async def list_warranties():
    o = options()
    with db.connect() as con:
        ws = db.rows(con, """SELECT w.*, a.name AS asset_name FROM warranties w LEFT JOIN assets a ON a.id=w.asset_id
                             ORDER BY w.expiry_date""")
        for w in ws:
            w["documents"] = db.rows(con, "SELECT id, title, kind, filename, mime FROM documents WHERE warranty_id=?", (w["id"],))
    return [compute_warranty(w, soon_days=o["soon_days"]) for w in ws]


@app.post("/api/warranties")
async def create_warranty(body: WarrantyIn):
    d = body.model_dump()
    with db.connect() as con:
        cur = con.execute("INSERT INTO warranties(asset_id,name,provider,start_date,expiry_date,notes) VALUES(?,?,?,?,?,?)",
                          (d["asset_id"], d["name"], d["provider"], d["start_date"] or None, d["expiry_date"], d["notes"]))
    return {"id": cur.lastrowid}


@app.put("/api/warranties/{wid}")
async def update_warranty(wid: int, body: WarrantyIn):
    d = body.model_dump()
    with db.connect() as con:
        con.execute("UPDATE warranties SET asset_id=?, name=?, provider=?, start_date=?, expiry_date=?, notes=? WHERE id=?",
                    (d["asset_id"], d["name"], d["provider"], d["start_date"] or None, d["expiry_date"], d["notes"], wid))
    return {"ok": True}


@app.delete("/api/warranties/{wid}")
async def delete_warranty(wid: int):
    with db.connect() as con:
        con.execute("DELETE FROM warranties WHERE id=?", (wid,))
    return {"ok": True}


# --------------------------------------------------------------------------- API: documents

DOC_KINDS = ["invoice", "receipt", "warranty", "manual", "certificate", "photo", "other"]


def _remove_file(stored):
    try:
        os.remove(os.path.join(db.FILES_DIR, stored))
    except OSError:
        pass


@app.get("/api/documents")
async def list_documents(asset_id: Optional[int] = None):
    with db.connect() as con:
        q = """SELECT d.*, a.name AS asset_name, l.title AS log_title, l.date AS log_date, w.name AS warranty_name
               FROM documents d LEFT JOIN assets a ON a.id=d.asset_id LEFT JOIN logs l ON l.id=d.log_id
               LEFT JOIN warranties w ON w.id=d.warranty_id"""
        if asset_id:
            return db.rows(con, q + " WHERE d.asset_id=? ORDER BY d.uploaded_at DESC", (asset_id,))
        return db.rows(con, q + " ORDER BY d.uploaded_at DESC")


@app.post("/api/documents")
async def upload_document(request: Request, file: UploadFile = File(...), title: str = Form(""),
                          kind: str = Form("other"), asset_id: Optional[int] = Form(None),
                          log_id: Optional[int] = Form(None), warranty_id: Optional[int] = Form(None)):
    limit = int(options()["max_upload_mb"]) * 1024 * 1024
    ext = os.path.splitext(file.filename or "")[1].lower()[:10]
    stored = f"{uuid.uuid4().hex}{ext}"
    path = os.path.join(db.FILES_DIR, stored)
    size = 0
    with open(path, "wb") as f:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                f.close()
                _remove_file(stored)
                raise HTTPException(413, f"File is larger than {limit // (1024 * 1024)} MB")
            f.write(chunk)
    mime = file.content_type or mimetypes.guess_type(file.filename or "")[0] or "application/octet-stream"
    with db.connect() as con:
        if log_id and not asset_id:
            l = db.row(con, "SELECT asset_id FROM logs WHERE id=?", (log_id,))
            asset_id = l["asset_id"] if l else None
        if warranty_id and not asset_id:
            w = db.row(con, "SELECT asset_id FROM warranties WHERE id=?", (warranty_id,))
            asset_id = w["asset_id"] if w else None
        cur = con.execute("""INSERT INTO documents(asset_id,log_id,warranty_id,title,kind,filename,stored_name,mime,size,user)
                             VALUES(?,?,?,?,?,?,?,?,?,?)""",
                          (asset_id, log_id, warranty_id, title.strip() or file.filename or "Document",
                           kind if kind in DOC_KINDS else "other", file.filename or stored, stored, mime, size, user_of(request)))
    return {"id": cur.lastrowid}


@app.get("/api/documents/{doc_id}/file")
async def get_document_file(doc_id: int, download: bool = False):
    with db.connect() as con:
        d = db.row(con, "SELECT * FROM documents WHERE id=?", (doc_id,))
    if not d:
        raise HTTPException(404, "Document not found")
    path = os.path.join(db.FILES_DIR, d["stored_name"])
    if not os.path.exists(path):
        raise HTTPException(404, "File missing")
    return FileResponse(path, media_type=d["mime"], filename=d["filename"],
                        content_disposition_type="attachment" if download else "inline")


class DocUpdate(BaseModel):
    title: str
    kind: str = "other"
    asset_id: Optional[int] = None


@app.put("/api/documents/{doc_id}")
async def update_document(doc_id: int, body: DocUpdate):
    with db.connect() as con:
        con.execute("UPDATE documents SET title=?, kind=?, asset_id=? WHERE id=?",
                    (body.title, body.kind if body.kind in DOC_KINDS else "other", body.asset_id, doc_id))
    return {"ok": True}


@app.delete("/api/documents/{doc_id}")
async def delete_document(doc_id: int):
    with db.connect() as con:
        d = db.row(con, "SELECT stored_name FROM documents WHERE id=?", (doc_id,))
        con.execute("DELETE FROM documents WHERE id=?", (doc_id,))
    if d:
        _remove_file(d["stored_name"])
    return {"ok": True}


# --------------------------------------------------------------------------- DVSA

async def dvsa_refresh(asset_id):
    o = options()
    with db.connect() as con:
        a = db.row(con, "SELECT * FROM assets WHERE id=?", (asset_id,))
    if not a or not a["registration"]:
        raise dvsa.DVSAError("This vehicle has no registration set.")
    info = await dvsa.lookup(o, a["registration"])
    with db.connect() as con:
        for t in info["tests"]:
            con.execute("""INSERT INTO mot_tests(asset_id,test_number,completed_date,result,expiry_date,odometer,odometer_unit,defects)
                           VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(asset_id,test_number) DO UPDATE SET
                           result=excluded.result, expiry_date=excluded.expiry_date, odometer=excluded.odometer, defects=excluded.defects""",
                        (asset_id, t["test_number"], t["completed_date"], t["result"], t["expiry_date"],
                         t["odometer"], t["odometer_unit"], t["defects"]))
        if not a["make"] and info["make"]:
            con.execute("UPDATE assets SET make=?, model=? WHERE id=?", (info["make"].title(), (info["model"] or "").title(), asset_id))
        mot = db.row(con, "SELECT * FROM tasks WHERE asset_id=? AND (source='dvsa' OR lower(name)='mot') ORDER BY source='dvsa' DESC LIMIT 1", (asset_id,))
        lp = info["last_pass"]
        vals = (info["due_date"], lp["completed_date"] if lp else None,
                dvsa.miles(lp["odometer"], lp["odometer_unit"]) if lp else None)
        if mot:
            con.execute("UPDATE tasks SET fixed_due_date=?, last_done_date=COALESCE(?, last_done_date), last_done_mileage=COALESCE(?, last_done_mileage), source='dvsa', interval_value=COALESCE(interval_value,12) WHERE id=?",
                        (*vals, mot["id"]))
        elif info["due_date"]:
            _insert_task(con, asset_id, a["name"], {"name": "MOT", "interval_value": 12, "interval_unit": "months",
                                                     "fixed_due_date": vals[0], "last_done_date": vals[1],
                                                     "last_done_mileage": vals[2], "source": "dvsa"})
    _rate_cache.pop(asset_id, None)
    return info


@app.post("/api/assets/{asset_id}/dvsa")
async def dvsa_endpoint(asset_id: int):
    try:
        info = await dvsa_refresh(asset_id)
    except dvsa.DVSAError as e:
        raise HTTPException(400, str(e))
    except Exception as e:  # network etc.
        log.exception("DVSA refresh failed")
        raise HTTPException(502, f"DVSA lookup failed: {e}")
    asyncio.create_task(push_sensors())
    return {"due_date": info["due_date"], "tests": len(info["tests"])}


# --------------------------------------------------------------------------- calendar feed

def _ics_escape(s):
    return (s or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


@app.get("/calendar.ics")
async def calendar_feed():
    events = await timeline(months=24)
    stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//MASH//Maintenance And Servicing Helper//EN",
             "X-WR-CALNAME:M.A.S.H. maintenance", "CALSCALE:GREGORIAN"]
    for e in events:
        d = parse_date(e["date"])
        uid = f"mash-{e['type']}-{e.get('task_id') or e['asset_id']}-{_ics_escape(e['title'])[:20]}@mash"
        summary = f"{e['asset']}: {e['title']}" + (" (by mileage estimate)" if e.get("basis") == "mileage" else "")
        lines += ["BEGIN:VEVENT", f"UID:{uid.replace(' ', '')}", f"DTSTAMP:{stamp}",
                  f"DTSTART;VALUE=DATE:{d.strftime('%Y%m%d')}",
                  f"DTEND;VALUE=DATE:{(d + timedelta(days=1)).strftime('%Y%m%d')}",
                  f"SUMMARY:{_ics_escape(summary)}", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return Response("\r\n".join(lines) + "\r\n", media_type="text/calendar")


# --------------------------------------------------------------------------- HA sensors & notifications

async def push_sensors():
    try:
        assets = await build()
    except Exception:
        log.exception("build failed")
        return
    pushed = set()
    for a in assets:
        for t in a["tasks"]:
            eid = f"sensor.mash_{t['entity_slug'] or t['id']}"
            state = t["effective_days"] if t["effective_days"] is not None else (
                "overdue" if t["status"] == "overdue" else "unknown")
            await ha.set_state(eid, state, {
                "friendly_name": f"{a['name']} {t['name']}",
                "unit_of_measurement": "d" if isinstance(state, int) else None,
                "icon": "mdi:car-wrench" if a["category"] == "vehicle" else "mdi:wrench-clock",
                "status": t["status"],
                "due_date": t["effective_date"] or t["due_date"],
                "due_basis": t["basis"],
                "miles_left": t["miles_left"],
                "due_at_miles": t["due_miles"],
                "last_done": t["last_done_date"],
                "asset": a["name"],
                "task": t["name"],
                "attribution": "M.A.S.H.",
            })
            pushed.add(eid)
    flat = all_tasks_flat(assets)
    for status, eid, name in (("overdue", "sensor.mash_overdue", "M.A.S.H. overdue"),
                              ("soon", "sensor.mash_due_soon", "M.A.S.H. due soon")):
        items = [f"{t['asset_name']}: {t['name']}" for t in flat if t["status"] == status]
        await ha.set_state(eid, len(items), {"friendly_name": name, "icon": "mdi:wrench-clock", "items": items})
        pushed.add(eid)
    previous = set(json.loads(db.get_meta("pushed_entities", "[]")))
    for gone in previous - pushed:
        await ha.delete_state(gone)
    db.set_meta("pushed_entities", json.dumps(sorted(pushed)))


def _already(key):
    with db.connect() as con:
        return db.row(con, "SELECT 1 FROM notifications_sent WHERE key=?", (key,)) is not None


def _mark(*keys):
    with db.connect() as con:
        for k in keys:
            con.execute("INSERT OR IGNORE INTO notifications_sent(key) VALUES(?)", (k,))


async def _notify(title, message, tag, data):
    o = options()
    for svc in o["notify_services"]:
        svc = svc.replace("notify.", "", 1)
        await ha.call_service("notify", svc, {"title": title, "message": message, "data": {"tag": tag}})
    if o["persistent_notifications"]:
        await ha.call_service("persistent_notification", "create",
                              {"title": title, "message": message, "notification_id": tag})
    await ha.fire_event("mash_task_due", {**data, "title": title, "message": message})


def _when(days):
    if days < 0:
        return f"{-days} day{'s' if days != -1 else ''} overdue"
    if days == 0:
        return "due today"
    return f"due in {days} day{'s' if days != 1 else ''}"


async def run_notifications():
    o = options()
    thresholds = sorted(set(int(x) for x in o["notify_days"]))
    assets = await build()
    for a in assets:
        for t in a["tasks"]:
            if not t["notify"]:
                continue
            # mileage estimates drift daily, so key those on the due mileage to avoid repeat reminders
            due_key = t["due_miles"] if t["basis"] == "mileage" else (t["effective_date"] or t["due_miles"])
            base = f"task:{t['id']}:{due_key}"
            days = t["effective_days"]
            msg = None
            keys = []
            if days is not None and days < 0:
                rep = int(o["overdue_repeat_days"]) or 10 ** 6
                k = f"{base}:over:{(-days) // rep}"
                if not _already(k):
                    msg, keys = f"{a['name']}: {t['name']} is {_when(days)}", [k]
            elif days is not None:
                hit = [th for th in thresholds if days <= th]
                if hit and not _already(f"{base}:{hit[0]}"):
                    msg, keys = f"{a['name']}: {t['name']} is {_when(days)}", [f"{base}:{th}" for th in hit]
            elif t["miles_left"] is not None and t["miles_left"] <= o["soon_miles"]:
                k = f"{base}:miles:{'over' if t['miles_left'] < 0 else 'soon'}"
                if not _already(k):
                    left = t["miles_left"]
                    msg = f"{a['name']}: {t['name']} is " + (f"{-left:,} miles overdue" if left < 0 else f"due in {left:,} miles")
                    keys = [k]
            if msg and t.get("miles_left") is not None and days is not None:
                msg += f" ({t['miles_left']:,} miles left)" if t["miles_left"] >= 0 else ""
            if msg:
                await _notify("M.A.S.H. maintenance reminder", msg, f"mash_task_{t['id']}",
                              {"asset": a["name"], "task": t["name"], "days_left": days,
                               "miles_left": t["miles_left"], "status": t["status"]})
                _mark(*keys)
        for w in a["warranties"]:
            days = w["days_left"]
            if days is None or days < 0:
                continue
            hit = [th for th in thresholds if days <= th]
            base = f"warranty:{w['id']}:{w['expiry_date']}"
            if hit and not _already(f"{base}:{hit[0]}"):
                await _notify("M.A.S.H. warranty reminder", f"{a['name']}: {w['name']} warranty ends {_when(days).replace('due ', '')}",
                              f"mash_warranty_{w['id']}", {"asset": a["name"], "warranty": w["name"], "days_left": days})
                _mark(*[f"{base}:{th}" for th in hit])


async def daily_jobs():
    o = options()
    if dvsa.configured(o):
        with db.connect() as con:
            vehicles = db.rows(con, "SELECT id FROM assets WHERE category='vehicle' AND registration!='' AND archived=0")
        for v in vehicles:
            try:
                await dvsa_refresh(v["id"])
            except Exception as e:
                log.warning("DVSA refresh for asset %s failed: %s", v["id"], e)
    await run_notifications()


async def background_loop():
    await asyncio.sleep(5)
    last_push = 0
    while True:
        try:
            now = datetime.now()
            if time.time() - last_push > 300:
                await push_sensors()
                last_push = time.time()
            hh, mm = (int(x) for x in options()["notify_time"].split(":"))
            today = now.date().isoformat()
            if (now.hour, now.minute) >= (hh, mm) and db.get_meta("daily_run") != today:
                db.set_meta("daily_run", today)
                await daily_jobs()
                await push_sensors()
        except Exception:
            log.exception("background loop error")
        await asyncio.sleep(60)


@app.post("/api/notify/test")
async def notify_test():
    await _notify("M.A.S.H. test", "Notifications from M.A.S.H. are working.", "mash_test", {"test": True})
    return {"ok": True, "services": options()["notify_services"]}


@app.post("/api/run-daily")
async def run_daily_now():
    await daily_jobs()
    await push_sensors()
    return {"ok": True}


@app.on_event("startup")
async def startup():
    db.init()
    asyncio.create_task(background_loop())
    log.info("M.A.S.H. %s started (HA API %s)", VERSION, "connected" if ha.available() else "not available")


# --------------------------------------------------------------------------- frontend

@app.get("/")
async def index():
    with open(os.path.join(HERE, "static", "index.html")) as f:
        html = f.read().replace("{{VERSION}}", ASSETS)
    return Response(html, media_type="text/html", headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static")


@app.get("/healthz", response_class=PlainTextResponse)
async def healthz():
    return "ok"
