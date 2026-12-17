# 🚚 Weather-Aware Truck Routing

Pick the safest of three truck routes using the **forecast at the truck's ETA** at every checkpoint, the **load weight**, and **travel time**.

**[Live demo](https://weather-truck-routing-khni.onrender.com)** · **[Walkthrough video](https://www.loom.com/share/2817a5abcd844e05be973bfb144abb65)** · React 19 · TypeScript · Leaflet · Django 5 · DRF

---

## Features

- **3 distinct routes**: OSRM alternatives plus via-points placed *beside* the fastest route, where parallel highways are (e.g. M-4 / N-5 next to M-5). Candidates are screened with lightweight requests in parallel; full detail is fetched only for the 3 winners. Near-duplicates (≥ 85 % shared path), out-and-back spurs and routes slower than 1.6× the fastest are dropped.
- **Checkpoints every 10 / 25 / 50 mi**, each scored against the hourly forecast for the moment the truck reaches it.
- **Truck-realistic ETAs**: 65 mph speed cap, plus FMCSA Hours-of-Service breaks (30 min after 8 h of driving, 10 h rest after 11 h).
- **Explained recommendation**: shows which criterion decided against each other route.
- **Map**: the selected route is colored by risk, alternatives stay visible, and every checkpoint has a tooltip with ETA, weather and the reason for its level.
- **Corridor heatmap, 0–48 h**: risk, wind, rain and snow layers, a play button, and truck markers showing where each route's truck is at that hour.

## Risk model

| Condition | Low | Moderate | High | Severe | No Travel |
|---|---|---|---|---|---|
| Wind (mph) | < 25 | 25–34 | 35–44 | 45–54 | ≥ 55 |
| Rain (in/hr) | < 0.10 | 0.10–0.25 | 0.25–0.50 | 0.50–1.00 | > 1.00 |
| Snow (in/hr) | < 0.5 | 0.5–1.0 | 1.0–2.0 | 2.0–3.0 | > 3.0 |

**Load rules** (they only ever raise risk): ≥ 55 mph → No Travel at any weight · 45–54 mph with > 30,000 lb → No Travel · 35–44 mph with > 40,000 lb → Severe.

**Ranking** (lexicographic): No-Travel miles → Severe miles → High miles → average risk → travel time.

**Interpretation choices**
- A value exactly on a boundary (35 mph, 0.25 in/hr) goes to the **higher** band, which is the conservative reading.
- A checkpoint's level is the worst of wind (after the load rules), rain and snow.
- The stretch between two checkpoints takes the worse of its two endpoints.
- Wind is the sustained 10 m wind. Gusts are shown but not scored.
- Open-Meteo's hourly precipitation is the total for the preceding hour, so we read the hour that contains the ETA. Wind is interpolated between hours.

## Architecture

```
frontend/  React + Vite + Leaflet
  App.tsx · components/ (TripForm, RouteCards, MapView, HeatmapLayer, TimeSlider, …)
backend/planner/
  risk.py          rule table → risk level                 (pure, fully tested)
  timing.py        car time → truck time + HOS              (pure)
  planning.py      checkpoints · ETAs · miles per level · ranking
  alternatives.py  3 distinct routes
  heatmap.py       adaptive corridor grid × 49 hourly frames
  providers/       OSRM · Open-Meteo · Photon/Nominatim (retries, batching, cache)
```

**Performance**
- Weather for every checkpoint on every route comes from one batched, cached request.
- The heatmap returns all 49 frames in one response. Each frame is turned into an image once, so moving the slider only swaps the image.
- Map lines and markers are drawn on a canvas.

## Run locally

```bash
make setup     # Python venv + npm install
make api       # Django  → http://localhost:8000
make web       # Vite    → http://localhost:5173
make test      # 255 backend tests
make offline   # API with synthetic routes and a moving storm (no internet needed)
```

No API keys are needed: OSRM, Open-Meteo and Photon are all keyless.

## API

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/api/plan/` | `{origin, destination, departure, load_weight_lb, interval_mi}` → routes, checkpoints, recommendation |
| `POST` | `/api/heatmap/` | `{paths, departure, load_weight_lb}` → corridor grid × 49 hourly frames |
| `GET` | `/api/geocode/?q=` | Place autocomplete |

Errors always have the shape `{"error": {"code", "message", "details?"}}`. Status codes: 400 for invalid input, 422 when no route exists, 502 when an upstream provider is down.

## Deploy

The repo builds into one Docker image: React is compiled and served by Django/WhiteNoise. To host on Render, choose **New → Blueprint**, select this repo, and it uses `render.yaml`.

## Trade-offs and next steps

- The public OSRM and Open-Meteo services are rate-limited. Production would self-host OSRM with a truck profile and set `OPEN_METEO_API_KEY`.
- The HOS model leaves out the 14-hour on-duty window and the 70-hour/8-day limit.
- Next feature: suggest the **best departure window** by re-scoring the routes over the next 24 h using the forecast that's already cached.
