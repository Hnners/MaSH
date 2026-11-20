"""Talking to Home Assistant through the Supervisor proxy (homeassistant_api: true)."""
import logging
import os
from datetime import datetime, timedelta, timezone

import httpx

log = logging.getLogger("mash.ha")

TOKEN = os.environ.get("SUPERVISOR_TOKEN") or os.environ.get("HA_TOKEN")
BASE = os.environ.get("HA_URL", "http://supervisor/core") .rstrip("/") + "/api"


def available():
    return bool(TOKEN)


def _client():
    return httpx.AsyncClient(base_url=BASE, headers={"Authorization": f"Bearer {TOKEN}"}, timeout=15)


async def get_state(entity_id):
    if not available() or not entity_id:
        return None
    try:
        async with _client() as c:
            r = await c.get(f"/states/{entity_id}")
            if r.status_code == 200:
                return r.json()
    except httpx.HTTPError as e:
        log.warning("get_state %s failed: %s", entity_id, e)
    return None


async def all_states():
    if not available():
        return []
    try:
        async with _client() as c:
            r = await c.get("/states")
            r.raise_for_status()
            return r.json()
    except httpx.HTTPError as e:
        log.warning("all_states failed: %s", e)
        return []


async def set_state(entity_id, state, attributes):
    if not available():
        return
    try:
        async with _client() as c:
            await c.post(f"/states/{entity_id}", json={"state": state, "attributes": attributes})
    except httpx.HTTPError as e:
        log.warning("set_state %s failed: %s", entity_id, e)


async def delete_state(entity_id):
    if not available():
        return
    try:
        async with _client() as c:
            await c.delete(f"/states/{entity_id}")
    except httpx.HTTPError:
        pass


async def call_service(domain, service, data):
    if not available():
        log.info("(no HA) would call %s.%s %s", domain, service, data)
        return False
    try:
        async with _client() as c:
            r = await c.post(f"/services/{domain}/{service}", json=data)
            if r.status_code >= 400:
                log.warning("%s.%s -> %s %s", domain, service, r.status_code, r.text[:200])
                return False
            return True
    except httpx.HTTPError as e:
        log.warning("call_service %s.%s failed: %s", domain, service, e)
        return False


async def fire_event(event_type, data):
    if not available():
        return
    try:
        async with _client() as c:
            await c.post(f"/events/{event_type}", json=data)
    except httpx.HTTPError as e:
        log.warning("fire_event failed: %s", e)


async def mileage_rate(entity_id, days=60):
    """Average miles per day from the recorder history of an odometer sensor."""
    if not available() or not entity_id:
        return None
    start = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    try:
        async with _client() as c:
            r = await c.get(f"/history/period/{start}", params={
                "filter_entity_id": entity_id, "minimal_response": "", "no_attributes": ""})
            r.raise_for_status()
            data = r.json()
    except httpx.HTTPError as e:
        log.warning("history for %s failed: %s", entity_id, e)
        return None
    pts = []
    for s in (data[0] if data else []):
        try:
            v = float(s["state"])
            t = datetime.fromisoformat(s.get("last_changed") or s.get("last_updated"))
            pts.append((t, v))
        except (ValueError, KeyError, TypeError):
            continue
    if len(pts) < 2:
        return None
    (t0, v0), (_, v1) = pts[0], pts[-1]
    span = (datetime.now(timezone.utc) - t0).total_seconds() / 86400
    if span < 3 or v1 <= v0:
        return None
    return (v1 - v0) / span
