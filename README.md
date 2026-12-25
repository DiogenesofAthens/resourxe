# ResourXe

GPU compute routing engine. Queries cloud GPU marketplaces and scores available instances by price and carbon intensity — find the cheapest compute, the greenest, or any blend in between.

**Live demo:** https://resourxe.vercel.app/ &nbsp;·&nbsp; **GitHub:** https://github.com/DiogenesofAthens/resourxe

---

## How It Works

Each provider integration is an independent Python module that queries its marketplace API and returns a normalized record. A composite scorer ranks results by a configurable weight between pure price minimization (0.0) and pure carbon minimization (1.0).

GPU providers:
- **Vast.ai** — GPU cloud marketplace, ordered by hourly price
- **Lambda Labs** — on-demand GPU instances with capacity available now
- **RunPod** — on-demand GPU types (spot price when there is no on-demand price)

Carbon data:
- **WattTime** — real-time marginal carbon intensity by grid region

A provider that has no key or doesn't respond is skipped. The live demo currently returns Vast.ai results only.

---

## Tech Stack

- **Python 3.12** — modular provider architecture
- **FastAPI** — web application and API
- **Vast.ai, Lambda Labs and RunPod APIs** — GPU instance availability and pricing
- **WattTime API** — real-time grid carbon intensity

---

## Setup

**1. Install dependencies**

```bash
pip install -r requirements.txt
```

**2. Configure environment variables**

```bash
cp .env.example .env   # then fill in your values
```

| Variable | Description |
|---|---|
| `VAST_API_KEY` | Vast.ai API key |
| `LAMBDA_LABS_API_KEY` | Lambda Labs API key |
| `RUNPOD_API_KEY` | RunPod API key |
| `WATTTIME_USERNAME` | WattTime account username |
| `WATTTIME_PASSWORD` | WattTime account password |

Set at least one provider key. Without the WattTime login, every result gets a neutral carbon score.

**3. Run**

```bash
python app.py    # http://localhost:8000
```

---

## Architecture

```
engine/
  vast.py         — Vast.ai integration: queries rentable GPU instances
  lambda_labs.py  — Lambda Labs integration: instance types with capacity
  runpod.py       — RunPod integration: GPU types and prices
  geocodes.py     — Known coordinates for provider locations
  watttime.py     — WattTime integration: fetches carbon intensity by location
  scorer.py       — Composite scorer: blends price and carbon index
app.py            — FastAPI web app and API
public/index.html — Web page
```

---

## Scorer

```bash
python engine/scorer.py       # balanced score (default weight: 0.5)
python engine/scorer.py 0.0   # price only
python engine/scorer.py 1.0   # carbon only
```

The scorer normalizes the combined results onto a 0–1 scale for both price and carbon index, then computes a weighted average. Results are sorted by composite score ascending.

---

## Provider Record Schema

All provider modules return a normalized record:

```python
{
    "provider":        str,    # "vast", "lambda" or "runpod"
    "gpu_model":       str,
    "price_per_hour":  float,
    "available_units": int,
    "location":        str,    # city/country
    "reliability":     float,  # 0–1
    "raw":             dict    # full original API response
}
```
