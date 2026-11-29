# Trackmania – all-time official campaign points

A site that totals every player's points across **all official campaigns** using the open
(Personal_Best) leaderboard. The top 1000 of every map is fetched and each rank is converted to
points with Nadeo's tiered formula (ranks 1–10 = 40,000 / rank, top 100 = 2,000,
top 1000 = 1,000, linear in between). The formula lives in `map_points` in `fetch.py`.

`data/data.json` ships with **made-up demo data** so you can try the page right away.
The first real run replaces it.

## Setup (GitHub Pages, free)

1. Create a new GitHub repo and upload these files.
2. **Credentials:** create a dedicated server account at
   <https://www.trackmania.com/player/dedicated_servers> (login + password). A Ubisoft account also
   works, but a server account doesn't trigger two-factor authentication.
3. **Display names (recommended):** create an app at <https://api.trackmania.com/manager> to get a
   client id and secret. Without it, the page shows the start of each accountId instead of names.
4. Repo → *Settings → Secrets and variables → Actions* → add:
   - `NADEO_LOGIN`, `NADEO_PASSWORD` (or `UBI_EMAIL`, `UBI_PASSWORD`)
   - `NADEO_USER_AGENT`, e.g. `tm-points / you@email.com` (Nadeo requires contact info)
   - `TM_OAUTH_ID`, `TM_OAUTH_SECRET`
5. *Settings → Pages* → Source: **GitHub Actions**.
6. *Actions → Update points → Run workflow*.

The first run fetches ~650 maps × 10 pages ≈ 6,500 requests and takes about an hour.
After that the workflow runs every Monday: the current campaign is always refreshed, older maps
only when their cache is more than 30 days old (`OLD_MAP_MAX_AGE_DAYS`).

## Running locally

```bash
pip install requests
export NADEO_LOGIN=... NADEO_PASSWORD=... NADEO_USER_AGENT="tm-points / you@email.com"
python fetch.py
python -m http.server 8000     # open http://localhost:8000
```

`index.html` can't be opened directly as a file, because browsers won't load `data.json` from a `file://` URL.

## Settings (environment variables)

| Variable | Default | Description |
|---|---|---|
| `TOP_N` | 1000 | ranks fetched per map (max 10,000) |
| `OLD_MAP_MAX_AGE_DAYS` | 30 | refresh interval for older maps |
| `REQUEST_DELAY` | 0.4 | pause between requests (s) |
| `MAX_MAPS_PER_RUN` | – | split the first fetch across several runs |
| `PLAYERS_IN_OUTPUT` | 10000 | players included on the page |

## Limitations

- Only ranks inside the top 1000 count; a player at rank 1001+ on a map gets 0 points for it.
- Country is derived from the player's Nadeo zone (World → continent → country → region).
