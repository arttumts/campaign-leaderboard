# Trackmania – live all-time official campaign points

Totals every player's points across **all official campaigns** from the live (open,
Personal_Best) leaderboards, ranks 1–10,000 on every map. Points per map follow Nadeo's tiered
formula (rank 1 = 40,000, top 10 = 4,000, top 100 = 2,000, top 1,000 = 1,000, top 10,000 = 500),
see `map_points` in `fetch.py`.

Features: world ranking (top 10,000), every country's full list with flags, per-campaign and per-style
views, map WR holders with author times and styles, country table and stats.

Map styles (Ice, Dirt, Tech …) come from the map's tags on [Trackmania Exchange](https://trackmania.exchange):
the first run lists every map uploaded by Ubisoft Nadeo (~11 requests), after that only new maps are
looked up. Styles are cached and never fetched twice (not Nadeo's API).

Club tags are shown before player names. Each run checks the tags of players shown on the site
(150 players per request, each player re-checked every 7 days, at most `TAG_REQUESTS` = 300 requests per run;
the first pass over ~40,000 players is ~270 requests). Openplanet notes that this endpoint may only accept
Ubisoft-account tokens: if the dedicated server account is refused, tags are skipped for 30 days and
everything else works as before.

## How fresh is the data

| Ranks | Refreshed | Requests per day |
|---|---|---|
| 1–100, every map | daily | ~650 |
| 101–1,000 | current campaign daily, older maps on a 7-day rotation | ~1,000 |
| 1,001–10,000 | 90-day rotation | ~720 |

With the default depth of 1,000: the first full fetch is ~6,500 Nadeo requests (one run, ~3–3.5 h at
~0.55 requests/second); after that a daily run is ~1,700 requests (~50 min). Each run is capped at
`MAX_REQUESTS` (12,000) and continues where it left off next time.

## Files

- `fetch.py` – fetches leaderboards, computes points, writes `data/`
- `index.html`, `flags/`, `img/` – the site (banner artwork: Trackmania official seasonal campaign art, © Ubisoft Nadeo) (flags from [flag-icons](https://github.com/lipis/flag-icons), MIT)
- `countries.json` – country name → flag code
- `data/` – demo data until the first real run
- `.github/workflows/update.yml` – **Update points**: fetch + deploy (manual for now)
- `.github/workflows/deploy.yml` – **Deploy site**: publishes on every push, no Nadeo requests

Fetched data is stored between runs as assets of a GitHub release named `state`
(not in git history). Don't delete that release, or the next run starts from scratch.

## Secrets (Settings → Secrets and variables → Actions)

`NADEO_LOGIN`, `NADEO_PASSWORD` (dedicated server account), `NADEO_USER_AGENT`
(e.g. `campaign-leaderboard / you@email.com`), `TM_OAUTH_ID`, `TM_OAUTH_SECRET`.

## Running

Actions → **Update points** → Run workflow. To run daily automatically, remove the `#` from the
two `schedule` lines in `update.yml`.

## WR history

Each "Update points" run compares every map's current WR with the last one recorded in `state/wrhist.json`
and appends a new entry when the holder or time changed (no extra requests: it uses the top-100 fetch).
Each new WR is dated with its own record timestamp (one Core request per new WR).
The history starts from the WR that stood when tracking began; that WR is dated by its record timestamp
(one request per map, ~650, once). Older WRs are not reconstructed: a WR that its holder later beat
themselves is no longer in the leaderboard, so a rebuilt history would be incomplete.
The date of every top-100 time is kept too (state/recdates.json.gz): one request per map the first time, then
only for maps whose top 100 changed.
Run these on their own with Actions → Update points → mode "dates".
The history shows in a map's view (Maps tab → click a map, or a campaign's map tabs).

## WR videos

With a `YOUTUBE_API_KEY` secret (YouTube Data API v3, free), each run lists the uploads of the
[Trackmania 2020 World Records](https://www.youtube.com/@Trackmania2020WorldRecords) channel (the whole channel
once, then only new uploads) and links a map's WR to the video whose title has the map's name and the exact WR
time. The ▶ button plays it on the page (youtube-nocookie embed).
