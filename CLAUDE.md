# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this project is

ResourXe is a GPU compute routing engine. It queries compute marketplaces and scores results by price and/or carbon intensity to recommend the cheapest or greenest option for a given AI workload.

## Running the code

```bash
# Install dependencies
pip3 install -r requirements.txt

# Start the web app (http://localhost:8000)
python3 app.py

# Smoke-test individual engine modules
python3 engine/vast.py        # top 10 cheapest Vast.ai instances
python3 engine/watttime.py    # carbon index for 6 test locations
python3 engine/scorer.py      # balanced score (default)
python3 engine/scorer.py 0.0  # price only
python3 engine/scorer.py 1.0  # carbon only
```

Python 3.9 is the local runtime, so keep code compatible with it. All modules use `from __future__ import annotations` where `X | Y` union syntax is needed.

## Architecture

The engine is built as independent provider modules that each expose a normalized record schema; `engine/scorer.py` combines and ranks them.

**Provider record schema** (output of each provider module):
```python
{
  "provider": str,         # "vast", "lambda" or "runpod"
  "gpu_model": str,
  "price_per_hour": float,
  "available_units": int,
  "location": str,         # city/country string from provider
  "reliability": float,    # 0–1
  "raw": dict              # full original API response
}
```

**`engine/vast.py`** — Vast.ai integration
- Auth: API key in an `Authorization: Bearer` header (never in the URL: HTTPError messages include the URL)
- Endpoint: `GET https://cloud.vast.ai/api/v0/bundles/` (note: v0, not v1 — v1 returns 404)
- Filter query passed as JSON-serialized `q` param; filters to rentable+not-rented, orders by `dph_total` asc
- Key raw fields: `gpu_name`, `dph_total`, `num_gpus`, `geolocation`, `reliability2`

**`engine/lambda_labs.py`** — Lambda Labs integration
- Auth: HTTP Basic, API key as username with an empty password
- Endpoint: `GET https://cloud.lambdalabs.com/api/v1/instance-types`; types with no capacity in any region are skipped
- `location` comes from `_REGION_MAP` (first region with capacity); `reliability` is a hardcoded 0.99, and `available_units` is the number of regions with capacity

**`engine/runpod.py`** — RunPod integration
- Auth: `Authorization: Bearer` header; GraphQL at `https://api.runpod.io/graphql`
- Uses the on-demand price, falling back to spot when there is none
- RunPod exposes no location or unit count, so `location` (Ashburn, Virginia), `reliability` (0.90) and `available_units` (1) are placeholders

**`engine/watttime.py`** — Carbon intensity integration
- Auth: GET `/login` with HTTP Basic → JWT token, cached in-process for 29 min (POST returns 404)
- Pipeline for a location string: `get_coords()` → `get_region()` → `get_signal_index()`
- Coordinates come from the table in `engine/geocodes.py`; a location missing there is geocoded live via OpenStreetMap Nominatim (no key required), which `geocode()` rate-limits to 1 req/s, then cached for the process
- Caches in-process: token 29 min, coordinates and regions for the process's life, signal index 60 s; every call has a 5 s timeout
- Region lookup: `GET /v3/region-from-loc` (not `/v3/region` — that path redirects to docs)
- Signal index: `GET /v3/signal-index` returns `value` 0–100 percentile, **lower = cleaner**
- Free tier covers real-time signal index only; historical and raw MOER require paid tier
- Returns `None` for locations outside WattTime coverage (graceful degradation expected)

**`engine/scorer.py`** — combines provider records with carbon data into a ranked list
- Deduplicates locations, looks up their regions in parallel, then each distinct region's signal index once (8 workers; WattTime allows 6,000 data requests/min)
- All of a query's WattTime calls share a 6 s budget; lookups still running then get the neutral score, so a slow WattTime can't stall the query
- Min-max normalizes price and carbon independently across the result set
- Instances without WattTime coverage, or whose carbon lookup fails, get a neutral `carbon_score` of 0.5
- `composite_score = (1 - carbon_weight) * price_score + carbon_weight * carbon_score`
- Exposes `score(instances, carbon_weight)` and `fetch_and_score(limit, carbon_weight, providers=None)`
- `fetch_and_score` tries all three providers by default; one that fails or has no key is logged and skipped, and it raises only if none returns anything

**`app.py`** — FastAPI web app (entry point)
- `GET /` — serves `public/index.html`
- `GET /robots.txt`, `/sitemap.xml`, `/llms.txt` — served from `static/`
- `POST /api/query` — accepts `{carbon_weight, limit, top_n, demo, providers}`, returns ranked results (strips `raw` field). `demo: true` ranks a fixed May 2026 snapshot without live calls; the page has no button for it. Upstream failures return a generic 502, with the redacted detail in the server log
- `GET /api/health` — health check: `{status, vast_configured, watttime_configured}` (booleans only, no secrets)
- Run with `python3 app.py`; hot-reloads on file changes

**`public/index.html`** — single-page frontend (Tailwind CSS via CDN, vanilla JS). The only copy: Vercel serves it at `/`, and `app.py` serves the same file locally
- Provider text goes through `esc()` before it reaches `innerHTML`; keep it that way
- Slider controls `carbon_weight` 0–1; sends POST to `/api/query`
- Animated loading steps with timed labels, paced to the ~1–3 s query (all five show by 2 s); results replace them as soon as the response arrives, never held for the animation
- Color-coded carbon badge: green <34, yellow 34–66, red >66

## Deployment

A push to `main` deploys to Vercel (https://resourxe.vercel.app). There is no `vercel.json`: Vercel detects `app.py` and routes requests to it, so API changes belong there. `api/index.py` is an older duplicate of the API without the `providers` filter; the live site doesn't answer from it. Don't add a rewrite to `/api/index`: the old one made every `/api` call return 404.

## Environment

Copy `.env.example` to `.env`. At least one provider key is needed; without the WattTime login, every result gets the neutral carbon score.
```
VAST_API_KEY=
LAMBDA_LABS_API_KEY=
RUNPOD_API_KEY=
WATTTIME_USERNAME=
WATTTIME_PASSWORD=
```
