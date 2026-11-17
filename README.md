# Intern Radar

One dashboard for internship listings from several GitHub repos and the
[@zero2sudo](https://www.instagram.com/zero2sudo/) Instagram stories, deduplicated, hosted free on
GitHub Pages.

```
GitHub Action (hourly)                         Home server (always on)
  sources.yaml → adapters → dedupe               poll IG stories every 6–12 min
  → web/data/jobs.json → GitHub Pages            → vision model reads the jobs
              ▲                                  → instagram.json on the `data` branch
              └──── repository_dispatch ─────────┘  + phone push via ntfy

Browser: jobs.json + instagram.json (both served by Pages), filters, stars/applied/hidden in localStorage
```

## Layout

| Path | What |
|---|---|
| `sources.yaml` | Every source, in priority order. Add, remove or `enabled: false` here. |
| `radar/` | Shared Python: listing model, normalization, dedupe, source adapters, `build.py`. |
| `web/` | The static dashboard (no build step). |
| `homeserver/radar_ig/` | Instagram poller, extraction, publisher and review page. |
| `.github/workflows/build.yml` | Hourly build + Pages deploy. |

## Adding a source

- Another Simplify-format repo (`.github/scripts/listings.json`): copy the `vansh` entry.
- A README with a Markdown table: copy the `sndsh` entry and map `columns` to its header names.
- Anything else: write a `fetch_x(cfg, client) -> list[Listing]` in `radar/adapters/` and register
  it in `ADAPTERS`.

Viewers can also switch sources on and off with the chips at the top of the dashboard.

## How dedupe works

1. Listings with the same ATS posting id (Greenhouse, Lever, Ashby, Workday, …) or canonical URL
   merge. vansh's `go.vansh.nyc` shortlinks are resolved first, and the results are cached.
2. Across sources, listings from the same company with a near-identical normalized title
   (`rapidfuzz` ≥ 90, terms compatible) merge, best match first. A cluster never holds two
   different postings from the same source, so one fuzzy match can't chain unrelated jobs together.

The merged job keeps every source's link, the earliest posted date, and the direct ATS link over
a shortlink.

## Run locally

```sh
uv venv && uv pip install -e '.[ig,dev]'
.venv/bin/python -m radar.build          # writes web/data/jobs.json
python3 -m http.server -d web 8000       # open http://localhost:8000
.venv/bin/python -m pytest
```

## Home server (Instagram)

Uses a burner Instagram account through instagrapi. Scraping breaks Instagram's terms, so expect
the account to get banned eventually.

```sh
cp homeserver/.env.example homeserver/.env      # fill it in
.venv/bin/python -m radar_ig login              # once; handles 2FA, saves the session
.venv/bin/python -m radar_ig extract story.png  # test the vision model on any image
./homeserver/install.sh                         # launchd agent, restarts on crash and at login
```

The review page is at `http://localhost:8787` (from another machine: `ssh -L 8787:localhost:8787 air`).
Extractions below `AUTO_PUBLISH_CONFIDENCE` wait there for approval.

Extraction uses `nvidia/nemotron-3.5-super-vl:free` on OpenRouter by default. Change `RADAR_MODEL`
to switch models.
