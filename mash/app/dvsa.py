"""DVSA MOT History API (https://documentation.history.mot.api.gov.uk/).

Needs a free API registration: client id, client secret, API key and tenant id.
"""
import logging
import time

import httpx

log = logging.getLogger("mash.dvsa")

API = "https://history.mot.api.gov.uk/v1/trade/vehicles/registration/{reg}"
SCOPE = "https://tapi.dvsa.gov.uk/.default"
_token = {"value": None, "exp": 0}


class DVSAError(Exception):
    pass


def configured(opts):
    return all(opts.get(k) for k in ("dvsa_client_id", "dvsa_client_secret", "dvsa_api_key", "dvsa_tenant_id"))


async def _get_token(opts):
    if _token["value"] and _token["exp"] > time.time() + 60:
        return _token["value"]
    url = f"https://login.microsoftonline.com/{opts['dvsa_tenant_id']}/oauth2/v2.0/token"
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.post(url, data={
            "grant_type": "client_credentials",
            "client_id": opts["dvsa_client_id"],
            "client_secret": opts["dvsa_client_secret"],
            "scope": SCOPE,
        })
    if r.status_code != 200:
        raise DVSAError(f"DVSA sign-in failed ({r.status_code}). Check the client id, secret and tenant id.")
    j = r.json()
    _token.update(value=j["access_token"], exp=time.time() + int(j.get("expires_in", 3000)))
    return _token["value"]


async def lookup(opts, registration):
    if not configured(opts):
        raise DVSAError("DVSA API credentials are not set in the add-on configuration.")
    reg = "".join(registration.split()).upper()
    token = await _get_token(opts)
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.get(API.format(reg=reg), headers={
            "Authorization": f"Bearer {token}", "X-API-Key": opts["dvsa_api_key"]})
    if r.status_code == 404:
        raise DVSAError(f"No MOT record found for {reg}.")
    if r.status_code != 200:
        raise DVSAError(f"DVSA lookup failed ({r.status_code}): {r.text[:200]}")
    return parse(r.json())


def parse(j):
    """Normalise the response into what M.A.S.H. needs."""
    tests = []
    for t in j.get("motTests", []) or []:
        defects = [d.get("text", "") for d in (t.get("defects") or []) if d.get("text")]
        tests.append({
            "test_number": str(t.get("motTestNumber") or t.get("completedDate")),
            "completed_date": (t.get("completedDate") or "")[:10] or None,
            "result": t.get("testResult"),
            "expiry_date": (t.get("expiryDate") or "")[:10] or None,
            "odometer": _num(t.get("odometerValue")),
            "odometer_unit": (t.get("odometerUnit") or "").upper(),
            "defects": "\n".join(defects),
        })
    tests.sort(key=lambda t: t["completed_date"] or "", reverse=True)
    passed = [t for t in tests if (t["result"] or "").upper() == "PASSED"]
    due = None
    if passed and passed[0]["expiry_date"]:
        due = passed[0]["expiry_date"]
    elif j.get("motTestDueDate"):
        due = j["motTestDueDate"][:10]
    return {
        "make": j.get("make", ""),
        "model": j.get("model", ""),
        "due_date": due,
        "last_pass": passed[0] if passed else None,
        "tests": tests,
    }


def miles(value, unit):
    if value is None:
        return None
    return value * 0.621371 if unit in ("KM", "KILOMETRES") else value


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None
