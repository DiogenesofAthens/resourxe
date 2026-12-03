from __future__ import annotations

import logging
import os
import sys
import threading
import time

import requests
from dotenv import load_dotenv

# Allow running as a script from the project root or directly
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import geocodes

load_dotenv()

logger = logging.getLogger(__name__)

_USERNAME = os.getenv("WATTTIME_USERNAME")
_PASSWORD = os.getenv("WATTTIME_PASSWORD")
_BASE_URL = "https://api.watttime.org"

# Per-call timeout: a query makes a few dozen of these calls, so one slow
# upstream must not hold it up for long
_TIMEOUT = 5

# One session for all calls, so parallel lookups reuse open connections
# instead of paying a new TLS handshake each (in testing that took a call
# from ~0.55 s to ~0.15 s)
_session = requests.Session()

# Simple in-process token cache; re-auth after 29 min (tokens last 30 min).
# The lock stops parallel lookups from all logging in at once (/login
# allows 20 requests a minute).
_token: str | None = None
_token_expiry: float = 0.0
_token_lock = threading.Lock()

# In-process caches. Coordinates and regions don't change, so they're kept
# for the life of the process; the signal index updates every 5 minutes, so
# it's kept for a minute.
_coords: dict[str, tuple[float, float] | None] = dict(geocodes.KNOWN)
_regions: dict[tuple[float, float], str | None] = {}
_signals: dict[str, tuple[float, dict | None]] = {}
_SIGNAL_TTL = 60

# Nominatim allows one request a second; live geocodes queue on this lock
_nominatim_lock = threading.Lock()
_nominatim_last: float = 0.0


def is_configured() -> bool:
    return bool(_USERNAME and _PASSWORD)


def get_token() -> str:
    """Return a cached WattTime token, logging in (GET /login, HTTP Basic) when needed."""
    global _token, _token_expiry
    with _token_lock:
        if _token and time.time() < _token_expiry:
            return _token
        if not is_configured():
            raise RuntimeError("WATTTIME_USERNAME / WATTTIME_PASSWORD not set in environment")
        resp = _session.get(
            f"{_BASE_URL}/login",
            auth=(_USERNAME, _PASSWORD),
            timeout=_TIMEOUT,
        )
        resp.raise_for_status()
        _token = resp.json()["token"]
        _token_expiry = time.time() + 60 * 29
        return _token


def _headers() -> dict:
    return {"Authorization": f"Bearer {get_token()}"}


def geocode(location_str: str) -> tuple[float, float] | None:
    """Convert a location string to (lat, lon) via OpenStreetMap Nominatim (1 req/s max)."""
    global _nominatim_last
    with _nominatim_lock:
        time.sleep(max(0.0, _nominatim_last + 1.0 - time.time()))
        _nominatim_last = time.time()
        resp = _session.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": location_str, "format": "json", "limit": 1},
            headers={"User-Agent": "ResourXe/1.0 (compute-routing-engine)"},
            timeout=_TIMEOUT,
        )
    resp.raise_for_status()
    hits = resp.json()
    if not hits:
        return None
    return float(hits[0]["lat"]), float(hits[0]["lon"])


def get_coords(location_str: str) -> tuple[float, float] | None:
    """Coordinates from engine/geocodes.py or the cache, else a live geocode (cached)."""
    if location_str not in _coords:
        logger.info("Geocoding %r live; add it to engine/geocodes.py", location_str)
        _coords[location_str] = geocode(location_str)
    return _coords[location_str]


def get_region(lat: float, lon: float) -> str | None:
    """Return the WattTime balancing-authority region abbreviation for a coordinate."""
    if (lat, lon) in _regions:
        return _regions[(lat, lon)]
    resp = _session.get(
        f"{_BASE_URL}/v3/region-from-loc",
        params={"latitude": lat, "longitude": lon, "signal_type": "co2_moer"},
        headers=_headers(),
        timeout=_TIMEOUT,
    )
    if resp.status_code == 404:
        region = None
    else:
        resp.raise_for_status()
        region = resp.json().get("region")
    _regions[(lat, lon)] = region
    return region


def get_signal_index(region: str) -> dict | None:
    """
    Return the current carbon signal index for a region.
    'percent' is 0–100 where lower = cleaner (free-tier metric).
    Returns None when the region has no WattTime coverage.
    """
    cached = _signals.get(region)
    if cached and time.time() < cached[0]:
        return cached[1]
    resp = _session.get(
        f"{_BASE_URL}/v3/signal-index",
        params={"region": region, "signal_type": "co2_moer"},
        headers=_headers(),
        timeout=_TIMEOUT,
    )
    if resp.status_code in (403, 404):
        result = None
    else:
        resp.raise_for_status()
        data = resp.json().get("data", [])
        result = None
        if data:
            latest = data[0]
            result = {
                "region": region,
                "percent": latest.get("value"),   # 0 = cleanest, 100 = dirtiest
                "point_time": latest.get("point_time"),
            }
    _signals[region] = (time.time() + _SIGNAL_TTL, result)
    return result


def get_location_region(location_str: str) -> str | None:
    """Location string → coordinates → WattTime region; None outside coverage."""
    coords = get_coords(location_str)
    if not coords:
        return None
    return get_region(*coords)


def get_carbon_index(location_str: str) -> dict | None:
    """
    Full pipeline: location string → coordinates → region → signal index.
    Returns None when the location is outside WattTime coverage.
    """
    region = get_location_region(location_str)
    if not region:
        return None
    return get_signal_index(region)


def main() -> None:
    test_locations = [
        "Washington, US",
        "Texas, US",
        "California, US",
        "Germany, DE",
        "South Korea, KR",
        "Mexico, MX",
    ]
    print(f"{'Location':<25} {'Region':<22} {'Carbon %':>8}  Point time (UTC)")
    print("-" * 80)
    for loc in test_locations:
        result = get_carbon_index(loc)
        if result:
            print(
                f"{loc:<25} "
                f"{result['region']:<22} "
                f"{result['percent']:>8}  "
                f"{result['point_time']}"
            )
        else:
            print(f"{loc:<25} {'(no coverage)'}")


if __name__ == "__main__":
    main()
