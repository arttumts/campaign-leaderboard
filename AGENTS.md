# AGENTS.md: TMPOINTS

Instructions for any coding agent (Codex, Claude, Gemini…) working on this repo. Claude-only notes are in CLAUDE.md.

All-time campaign-points leaderboard for Trackmania 2020 (official seasonal campaigns, plus Discovery, Training and Learn
as separate sets). Owner: arttumts. Reply to the owner in **Finnish**, briefly.

## How it works
- **One repo:** `arttumts/campaign-leaderboard` (public; was `-src` until 17.12.2026, the separate site repo was deleted then).
  Branch `main` is live. The workflows build `_site/` and deploy it with GitHub Pages (Actions source) to
  **tmpoints.com** (since 31.12.2026; arttumts.github.io/campaign-leaderboard leads there). `.github/build-site.sh` puts `_site/` together (both workflows) and takes comments and extra
  spaces out of `index.html` (`tools/minify.mjs`, esbuild); if that fails, the page goes out as it is.
- **Frontend:** `index.html` is the whole frontend: one file with CSS and JS, around 5,900 lines. It reads the JSON files in `data/`.
  `?set=discovery|training|learn` (or `/training/` and the other set folders, which use a `<base href="../">` copy) switch the set.
- **What loads when** (25.12.2026; phone on slow 4G: front page ready in about 5 s instead of 16):
  - `meta.json` (maps, campaigns, countries, the front page's standings `stand`) is enough for the whole front page; it and `top.json` are asked for
    by the first script in `<head>` (`EARLY`), before the rest of the page has arrived.
  - `top.json` has the part of each of the 10,000 rows that the ranking and the search need. The rest (`ROW_LATER`: campaign points and ranks, top 100 times,
    map bits) follows in `top-more.json`; in `index.html` `FULL` tells it's in, `whenFull(f)` / `later(f)` wait for it, and a row without it has `0` there.
    A profile opened from a link gets its own row's part first (`rw/`, `RW_ROWS` players a file). The other sets' `top.json` have whole rows.
  - Tabs are drawn when they're opened and again only after a change: call `redraw("maps")` etc., not `renderMaps()`, when their data changes.
  - Points per style are added up in the browser from the ranks (`styleTotals`: `top-pos.json`, `c/<code>p.json`, a profile's own `tt/`), so they're exact.
  - Inter comes from `img/fonts/` (the same files as Google Fonts), not from Google.
- **Fetching:** `fetch.py` fetches the leaderboards from Nadeo's live services with a dedicated server account, then builds `data/`.
  - Points count the top 1000 of each map.
  - Ranks 1001–10,000 are fetched only to show a player's position on maps where they are outside the top 1000.
  - Segments: A (ranks 1–100): the current campaign and Learn every hour, every map nightly; B (101–1000): every map in the weekly run, the
    current campaign every night, and a new campaign an hour after its start and then every ~6 hours for two days (`NEW_B_DAYS`, hourly runs; the owner's wish,
    25.12.2026), Learn's about every 6 hours; C (1001–10k) on a 90-day rotation, `C_PER_RUN` maps per run. A campaign ending within 21 days (`C_WAIT_DAYS`) is skipped in C
    until a day after its end, and is then fetched first (the owner's wish for Fall 2026, which ends 1.1.2027).
  - A is newer than B most of the time. `settle` (1.1.2027) joins them without a request: those pushed out of the top 100 by a new time go on to 101+, the ones who have moved up leave, and the ranks below are counted again.
    Before it a pushed-out player had no time and no points on the map until the next fetch of 101–1000 (up to a week), and a rank was missing there.
  - Trophy echelons (0–9) for the players on the site: daily and weekly runs, 100 players a request, `ECH_PER_RUN` requests a run,
    each player refreshed monthly (`state/echelons.json.gz`, row field 21). Shown before the flag on the profile; icons in `img/echelon/`.
  - Dates of ranks 101–1000 (`update_far_dates`, `state/recdates2.json.gz`, `DATE_REQUESTS` a run): 30 requests an hourly run, 300 nightly,
    900 weekly; first fill from 24.12.2026 on, about four days. Shown in the map pages' Driven column (`camp/<n>d.json`, loaded with "Show more").
  - It also fetches record dates, WR history, display names (api.trackmania.com OAuth), TMX info, WR videos (YouTube API),
    speedrun.com records, and the campaign WR comparison videos.
- **Saved state:** fetched data lives in `state/` and is not in git. It is stored as **encrypted** assets of the GitHub
  release `state` (`.github/state.sh get|put`, AES-256 with the `STATE_KEY` secret). `data/` is also saved there as `site-data.tar.gz`.
  A new file is uploaded beside the old one and takes its name once it's all there. `backup-state.tar.gz` is a second copy, renewed once it's a day old:
  a run uses it by itself when `state.tar.gz` is missing or can't be opened (to go back to it by hand, delete `state.tar.gz` from the release).
  A run stops before saving if the saved state exists but can't be read, and an asset less than half the size of the saved one isn't
  uploaded. State files are written whole or not at all, and a damaged one that can't be fetched again (`KEEP`) stops the run.
- **When something fails:** a map that can't be fetched keeps its times and is due again next run (three in a row stop the run), an empty answer never
  replaces saved times, and the extra steps (dates, videos, speedruns, names) are skipped until the next run. A failed run leaves the site as it was.
- **`rebuild.py`:** rebuilds `data/` from the saved state without any requests. `deploy.yml` runs it on every push,
  so a change to the frontend or the data format goes live without a new fetch.
- **`thumbs.py`:** makes small map thumbnails into `state/thumbs` (216×128) and `state/thumbs-m` (560×330). The build copies them to `data/th` and `data/tm`.
- **Workflows** (`.github/workflows/`):
  - **`update.yml` (Update points):** started by the clock in the server (`startRun` in `worker/src/index.js`, 31.12.2026; the owner's wish), as GitHub's own schedule came hours late and left most runs out
    (24 a day → 4). The clock's runs have `timer: true`, others "(by hand)" in their name. An hourly one isn't started while another run is going or waiting. When a run hasn't come, `backup-timer.yml` starts it
    (`tools/backup_timer.py`, on GitHub's schedule; e.g. the server's token `GITHUB_KEY` has expired).
    - Hourly at :07 UTC: the current campaign, `RANKS=current`.
    - Daily at 00:17 UTC, every night except Sunday→Monday: `top100`, about 4 h while the 1001–10k first fill is running.
    - Weekly on Sunday at 22:17 UTC: `all`, about 3 h.
    - Manual modes: daily, weekly, hourly, full and dates; a one-player refresh is also possible (`player`, and `player_maps` = one campaign's maps, "Spring 2022:19-19"; start it in the `hourly` mode, about 6 minutes).
      Don't start one while the nightly run waits in the queue: only the newest waiting run is kept.
  - **`deploy.yml` (Deploy site):** runs on push to main.
  - **Both share** the concurrency group `site`: a deploy queued behind a long nightly run can be cancelled by a newer one.
    The next Update run then deploys the current main anyway.
  - **Manual tool:** `probe.yml` runs `tools/probe_map.py` (a map's records with their dates). The other one-off tools were removed on 25.12.2026 (in git history).
- **The server** (`worker/`, from 31.12.2026; Cloudflare Workers on the owner's account, api.tmpoints.com): a visitor's press on a map page's refresh button fetches the map's top 100 from Nadeo right away.
  Its addresses, answers and limits are at the top of `src/index.js` (the owner's limits: a map once in 30 minutes, 10 presses an hour and 30 a day for a visitor, 500 a day in all, two requests a press, 10 s between presses,
  10 minutes' rest when Nadeo is in trouble). A visitor is a hash of their address that changes every day; everything is kept in the storage, as the memory is emptied within minutes. It has a dedicated server account of its own, whose login the owner keeps in Cloudflare
  (secrets `NADEO_LOGIN`, `NADEO_PASSWORD`). It's also the clock of the runs (see Workflows; crons in `wrangler.jsonc`, secret `GITHUB_KEY`: the owner's fine-grained GitHub token,
  only this repo, Actions: read and write). Cloudflare puts it online by itself on a push to main (root directory `worker`). Tests with a made-up Nadeo: `cd worker && npm install && node test.mjs`.
- **Files added by hand:**
  - `campaign-videos.json`: WR comparison video per campaign. The running campaign's video is added by hand after the season.
  - `videos-manual.json`: WR videos by map uid, used while that time is still the WR.
  - `champion-manual.json`: champion-medal times typed in by the owner.
  - `map-tags.json`: the maps with a cut, a trick or an undone cut, by map uid, with the owner's own mark (`kind`: cut, trick, undone cut, reactor…); Cut, Trick and Undone cut in the style filters come from it
    (`trick` = Trick, `undone cut` = Undone cut, every other kind = Cut). `gone` = no longer possible, and why (`wood`, `water`).
  - `broken-maps.json`: the maps where a physics update made a top 1000 time impossible (`since` = the update; the physics check below and the owner's word: one may be possible on Fall 2020 - 03 (`maybe`), and is on Summer 2022 - 24, which isn't there, 1.1.2027).
    The build writes `meta.maps[].imp` (the update's day) as long as nobody has driven a top 1000 time there since, so a map drops out by itself (the owner's wish); a `maybe` map gets `maybe` instead, for its tag only. Used by the Timeline (`imp: 1` = that update's maps)
    and by "Impossible left" on Campaign completion's card (Highest completion until 31.12.2026) (in place of the average rank: only six numbers fit), with the maps in its hover.
  - `physics.json`: the maps whose WR was driven on physics that has changed since: `update` = the change that counts there (`ice`: ice and water, since 1.7.2023, the owner's choice; `tires`: 18.6.2021; `dirt` and `wood`: days when it
    was different, and the old physics came back), `impossible` = the WR (ms) that is out of reach, `maybe` = the same where it isn't sure (the sheet's Not sure), `best` = by hand, the fastest time on the current physics where nobody has one in the top 1000 (`probe.yml`; nine maps on 1.1.2027, ranks 1,179–9,991. Summer 2020 - 10 and Winter 2021 - 10 have none in the top 10,000). The build (`current_physics` in
    fetch.py) writes `meta.maps[].phys`: that fastest time with its rank, player and day, and `x` for an impossible WR, `q` for a maybe. They drop out by themselves once the WR is driven on the current physics.
  - `countries.json`, `flags/`, `img/` (season art, Training art).

## Key places in index.html
- **Season colours and art:**
  - `SEASON_ART` and `SEASON_RGB`: fall 232,92,23 · winter 78,128,206 · spring 196,92,116 · summer 191,208,60.
  - `seasonOf(ci)`.
- **Icons:**
  - `ICON` holds crown, podium (3 lines), ranks (a winners' podium, the top 100 cards), fall (the owner's own maple SVG, viewBox 0 0 238 218), winter (snowflake),
    spring (cherry blossom) and summer (sun).
  - `seasonIcon(ci)`.
  - Icons are shown in the card titles, the campaign page title and the Campaigns grid. **Not in the home carousel**: the owner rejected that.
- **Training and other sets:**
  - `campTitle(c)` adds a dimmed `(2020)` for Training.
  - `tmioPath(c)` builds the trackmania.io links.
  - `SET_PLAYLIST` holds the WR video playlists (Training, Learn). A map's own video is found by the title of the WR channel's uploads (`_title_names` in fetch.py: Learn's
    "01 - The Basics" is "Learn - 01 The Basics" there), so new ones come by themselves.
- **Button corners** (`--br` 10 px, `--brs` 8 px for the ones under some 32 px high; the owner's choice over all of them fully round, 27.12.2026): every button, tab, filter and field uses these, so a new one
  does too. The front page's big button has 12 px. Labels that aren't buttons (WR, #5, NEW, BETA, days ago) stay round.
- **Card edges:** shared system using `--bc` / `--ba` / `--ga`: a gradient edge from the top-left corner plus a corner glow.
  Gold for Latest WRs, silver for TOP 10s, the season colour (`--cc`) for campaigns. Used by `.lk-card`, `.campinfo` and `.hcard.hc`.
- **Theme:** dark only. The owner switched the light mode off on 22.12.2026 (it may come back if someone asks). Its CSS is
  still there but dormant; new work doesn't need light-mode rules or checks.
  - `html[data-theme="light"]` overrides the CSS variables.
  - `--ink` is "255, 255, 255" in dark and "24, 24, 27" in light, so white tints are written `rgba(var(--ink), x)`.
  - The toggle (footer) and the early head script that applied the saved theme were removed; see the commit "Dark theme only".
- **Page titles** (`setTitle`; 25.12.2026): every page has its own name in the browser's tab and history ("Maps · TMPOINTS"). A new page calls it after
  its `pushState`. The icon: `img/icon.svg` (the owner's pick), with `icon-48.png` and `icon-180.png` (phones) for the browsers that need a picture.
- **A player's campaign view** (`playerCampaign`, `.pcampinfo`; the owner's wish, 26.12.2026): the player's name is the card's title with Full profile beside it, the campaign's name is on the picture with the season's icon in white (`.pc-camp`; the owner's pick over the season's colour, 31.12.2026).
  No world and country rank there: they're on the full profile.
- **Maps on phones** (760 px and below): two lines a map, no thumbnails, AT or styles, no sideways scrolling; Rank and To WR in a column of their own, so they line up (the owner's wish).
  A profile's other lists are the same on phones (`.pcmaps`; 1.1.2027): a player's campaign, World records / Top 10… (`.pl`) and a filtered ranking's maps (`.fm`), the rank under the map's name and the second time under the first.
- **Cards above a map's top 100** (`mapLists`, `.mh-grid`, `mhTab`; 26.12.2026, the owner's choice): WR history (gold) and Latest top 10s (silver: the times in the top 10 now, newest first)
  side by side, five rows in sight and the rest by scrolling, with the Stats cards' fade and blur (`fadeLists`). Below 1000 px one card with tabs to switch; it opens on WR history only when
  there's more than one WR (most maps have one, and it's on the map's card already), and a pick stays from map to map. A short list goes on as empty rows whose lines fade out
  (the owner's choice over a skeleton and a faint crown); in campaigns from before `WR_SINCE` (1.12.2026, about when the site began to follow WRs) the title has a * and the fifth row (or the end of a longer list) says why there are no older ones (the owner's wish). A WR followed by a slower one was taken off the
  leaderboard and is left out (here and in `recap`). Tried first: the lists as tables with an arrow to open them.
- **Going back** (`spots`, `keepSpot`, `returning`, `landAt`, `cameFrom`, `goBack`; the owner's wish, 26. and 28.12.2026): each page's scroll and number of rows ("Show 100 more") are kept as it's left, by `showPage` and `showTab`; the back buttons
  (`goBack`) and the browser's own land in the same place with the same rows. Opened any other way, a page starts from the top. A back button leads to the page its page was opened from, not to the tab: a map opened from
  a campaign's page, a profile or its Missing list goes back there (`cameFrom`: a chain of pages, also in the history entries; `pview` / `setView`: the profile's open view with its filters and sorting). A new view of the
  profile calls `setView`. Only at the chain's end does it lead to the tab or the Stats page (`goBackToTab`, `fromStat`).
- **Opening in a new tab** (`OPENS`, `inTab`, `toTab`; the owner's wish, 28.12.2026): a middle click or Ctrl / Cmd + click on anything that opens a page (rows, map squares, cards, tabs, search results). The element's own click
  runs with `inTab` on, and the function that opens the page (`openCampaign`, `openPlayer`, `openStat`…) sends its address to a new tab instead. Add a new kind of element to `OPENS`, and `if (inTab) return toTab(…)` to a new
  opener. The copy inside Claude opens the live site. `&c=<campaign>` in a player's address opens their results in that campaign (it waits for `top-more.json` with that page's skeleton).
- **Lists inside a card** (`.hs-box` / `.hs-scroll`, `fadeLists`; the owner's wish, 26.12.2026): no "Show more" in cards; five rows and a bit of the sixth in sight, the rest by scrolling. Also the profile's
  Latest top 10s / 1000s and Most points to gain (`pkBox`, `pkFill`, `PK_ROWS` = 20 rows; a wide card in two columns) the Maps tab's Latest WRs and Latest top 10s (20 each, following the filters; two cards like a campaign's: the owner's wish, 28.12.2026) and a campaign's
  Latest WRs (every map's) and Latest top 10s (25; `.cl-box`). A WR's gain in
  the profile's lists loads its campaign's file (some 400 kB) only once the row is in sight (`wrGains`).
- **Top 100 in a card** (`.lk-card.tb-card`; the owner's wish, 26.12.2026): the campaign pages, the map pages and the Stats card pages, all in a neutral grey with the
  winners' podium icon (`ICON.ranks`; the owner's choice over the season's colour and icon, bronze, mint and violet), with "Show 100 more" (and the trackmania.io link after rank 1,000) on the card's bottom edge, half over it (the owner's choice over inside and below the card). Its edge and glow are measured in pixels, as percents would stretch over a card this tall. The owner wants the front page's ranking, the Maps tab and the Discovery page's list left as tables without a card.
- **Refresh button on a map's top 100** (`refHtml`, `wireRef`, `refApply`, `refDraw`; the owner's wish, 31.12.2026): in the card's top right corner the time since the last update and an icon button (the owner's pick of three; the map's upper card has
  no "Last update" any more). A press asks the server (`API`, see "The server" above) and puts the new times into the open campaign's data: the list, WR history, Latest top 10s and the map's card change at once, everything counted from all
  maps (points, profiles, Stats) in the next normal run. Opening a map asks without a press whether another visitor has fetched newer times than the site's (`?since=`, no request to Nadeo). Half an hour between presses on a map.
  In the copy inside Claude a press opens the live site. A campaign's TOP 100 has nothing in that corner, as a whole campaign can't be refreshed: its "Last update" is on the card above, and the "Next update in…" countdown was taken off (the owner's wish).
  The same button is on the **Speedruns** page's first row (31.12.2026; the owner's wish): one press fetches speedrun.com's five best runs of every campaign (about 30 requests to speedrun.com, once in 6 hours for everyone;
  `loadSpeedruns` in `worker/src/index.js`, also a new campaign's leaderboard), and the site's next hourly run takes them from the server (`speedrun_records` in fetch.py). `wireRef(B, path, since, apply, draw)` is shared by both.
- **Discovery's card** (`renderSetCard`, `DISC_AT`; 26.12.2026): with two cars on, both show whole. `img/disc-<car>-tall.jpg` are the card's pictures with the sky continued upwards (+150 px)
  and a little more on the left (+72 px, mirrored); the places in `DISC_AT` were calculated from the cars' outlines.
- **Speedruns** (`#speedruns`, `renderSpeedruns`, in the Leaderboards menu; the owner's wish, 26.12.2026): speedrun.com's leaderboards of whole campaigns as cards like the Campaigns tab's, the five best runs of
  each (`data/speedruns.json`). Training is among 2020's; the last row is Learn, then the Discovery cars as they came out (the owner's order). Free places up to the fifth are numbered lines fading out (not on phones), and every card ends with "All WRs combined" (the owner's choice; not how far behind it the run is). `speedrun_records` in fetch.py asks speedrun.com's API every two weeks (`SPEEDRUN_DAYS`, the owner's choice: new runs are rare), about 35 requests; `speedrun_target` tells which campaign a leaderboard is of
  (seasonal, Discovery's cars, Training, Learn). A runner's flag is this site's player of the same name first (BrenTM: Australia; `SR_SAME` = runners with another name here, from the owner), then speedrun.com's country. The WR is also on each campaign's card (`srTile`), and on Discovery's for every car that's on.
- **Maps as campaign cards** (`mapView`, `renderMapCards`, `.mq-grid`; the owner's wish, 28.12.2026): the switch beside the search changes the list (the default on every visit) to a card per campaign with a square per
  map, in the place of the Latest cards and the table. The squares have the maps' difficulty colours; with styles picked, the maps that have one take its colour from TMX (several: the square is split) and the rest go
  dim. The other filters dim too; the campaign filter and the search leave out whole cards. With a country picked, the maps where one of its players is in the top 100 stay lit.
- **Cut, Trick and Undone cut in the style filter** (`MARKS`, `stylesOf`, `withMarks`; `meta.maps[].mark` from `map-tags.json`; the owner's wish, 28.12.2026): Cut (orange), Trick (pink) and Undone cut (violet: a cut nobody has done yet)
  are styles to pick on the Maps page, in Ranking and on Favorites, and light their maps in the campaign cards; a map is in one of them only. They aren't a map's styles anywhere else (Styles column, points per style, Style masters).
  In the lists the maps' names have no label (tried first, the owner didn't want it); the map's own page has the tag after its name (`markTag`, `.marktag`: Cut's scissors and orange edge are the owner's pick of six,
  Trick has a light bulb, the owner's pick of eight, and Undone cut small scissors with a dashed line in the same style). A press on it opens the Maps page with only
  that style picked (`openMark`; the owner's wish, 30.12.2026); in a new tab the address is `#maps&style=trick`.
  On the maps with `gone` (the wood bug's two and Spring 2022 - 03; the owner's wish, 28.12.2026) the tag also says "No longer possible", with a ? that tells why (`GONE`; checked from the times' dates: the two wood cuts were driven only
  between 21.11.2023 and 9.1.2024, and 999 of Spring 2022 - 03's top 1000 times are from before 1.10.2022). (`m.cut` is another thing: the #1000 time.)
- **Current physics WR and Impossible WR** (`physNow`, `pin`, `PHYS`, `MARKS.impwr`; `physics.json`; the owner's wish, 1.1.2027): on a map whose WR is from before its physics changed, the fastest time on the current physics is first on the
  map's TOP 100, in a block of its own above rank 1 with its real rank and one line that says what it is (his idea; a number beside the World record on the map's card was tried first: not clear enough). A press goes to its place in the
  list and lights the row for a moment. 42 WRs that are out of reach have the tag Impossible WR, which is also a pick in the style filters like Cut and Trick (a map can have both). Picked from the dates of the top 1000 times
  (`/home/claude/physics/ev.py` in the Claude workspace): nobody has come even a third of the way from rank 1,000 to the WR on the current physics, which only a tenth of the old maps without any physics change shows. The owner goes
  through the list himself later: his word goes before the numbers. The tag's ? names the same update and day as the list's row (ice and water: 1 Jul 2023; the owner's wish, 1.1.2027). The block is a `tbody.pin` before the list's own: code for the list's rows asks for `tbody:not(.pin)`.
- **Impossible TOP 1000** (`MARKS.imptop`, `marksOf`, `m.imp` from `broken-maps.json`; the owner's wish, 1.1.2027): a tag and a style filter's pick like Impossible WR, in a deeper red with a crossed-out list, on the eight maps
  that a physics update broke; it goes by itself once somebody drives a top 1000 time there. Beside Impossible WR when a map has both (`marksOf` = all marks of a map). Its ? has the same day as Impossible WR's (`physOf`: the two maps of the
  frozen tires fix have that update's).
- **Maybe possible WR** (25) **and Maybe possible TOP 1000** (Fall 2020 - 03) (`MARKS.maywr`, `maytop`; the owner's wish and words, 1.1.2027): the same tags and filters in yellow with a question mark, where it isn't sure.
  The WRs are the ones that are Not sure in the owner's sheet.
- **"Show 100 more"** (`moreHook`, `wireMore`): the campaign's and a map's list grow to the top 1,000; at a map's end the button becomes a link to its trackmania.io leaderboard
  (the owner's wish, 26.12.2026). Showing ranks 1,001–10,000 here too fits together with the points from those ranks (below): they're up to 90 days old until then.
- **Time needed for the top 1000** (`needTime`; 26.12.2026): one thousandth under the #1000 time (`m.cut`), on the map's card (a press opens the list to rank 1,000 and goes there: `.mi-go`; the owner's wish) and in the completion page's Missing list (the profile's completion opens on it: the owner's wish, 30.12.2026; with nothing missing on Completed). Of equal times the
  earlier one is ahead (18,707 of 18,709 ties checked), so matching #1000 gives 1,001 or worse on every map; on 549 of 765 maps the #1000 time is shared inside the top 1000 too.
- **Text and filters:**
  - `capsTop` (MutationObserver) writes "top N" as "TOP N" everywhere.
  - The campaign, style and track filters (`campPick`, `stylePick`, `trackPick`) are the same in Ranking, on Favorites and on the Maps page: several picks, only them or all but them, any or all of the styles, a button per
    difficulty (the owner's wish, 26.–27.12.2026). `pickHas` / `styleHas` tell what a filter lets through. The Maps card's art shows the picked campaigns' seasons. `popSide` keeps a filter's list on the screen.
  - `RESETS` / `syncResets()` show "↻ Reset" buttons while a filter is set.
- **Hover tips** (`data-tip`, `tipLines`): short, no sentences. With several lines (`\n`) the first is a bold heading; a `label|value` line becomes two
  columns. Don't repeat what the title or the element already says (the owner's wish, 22.12.2026).
  A card's ? (`helpQ`, `info` of `STATS`) has a bold heading that says what the number is and, only when it adds something, one plain line under it (the owner's wish, 31.12.2026): nothing the card shows already
  ("Out of 650"), no totals like "24 styles in total", no two columns. A line break at the end of a one-line tip makes it a heading; `infoHtml` = the same with colours (cuts, tricks).
- **Skeletons** (26.12.2026; the owner's wish: the loading view looks like the open page, every element of it): made of each page's own classes, so places and sizes match at every
  width, with grey bars for the texts (`skT(em)`), pictures and icons (`skB`), buttons and tags (`skP`). `SK_TABS` / `skTab(tab)` = the tabs', `skCamp`, `skStat`, `skPlayer`, `skPlCamp` and the others the pages'.
  **Change a page's layout: change its skeleton too.** Real from the start: the top bar, the front page's title and button, back buttons and what is already known. `[data-sk]` marks the parts until the page
  is drawn over them; `skFail` puts a message there when the data can't be loaded. The filters are drawn grey by CSS (`body.loading`, taken off at the end of `init`). Only the open page's
  skeleton is made, and it pulses by opacity alone: a moving gradient in every bar took all of a phone's time. Nothing moves on any page when the data comes (layout shift 0, checked at 1440 and 390 px).
- **Front page background** (`#homeBg`; 26.12.2026): the owner's own picture behind the title, dimmed and fading into the page (`img/home.webp`, phones `img/home-s.webp`: crops of a
  1920×1080 original). `--fx` / `--fy` = the spot in the picture (between the two nearest cars) that stays under the button at `--py`; set them again for a new picture. The sides fade out too (`--side`, wider than 760 px): the owner didn't want it edge to edge, nor an edge to show. Not on other tabs or sets.
- **Snow** (`#snow`, `#snowBtn`; the owner's wish, 26.12.2026): light snow behind the elements of every page (not over cards or tables: the owner's wish; `COVER` = the see-through ones it
  is left out from) from December to February, and a snowflake button in the bottom left corner that turns it off with one press (and back on; `localStorage` "snow"). Off at first for those who have asked for less motion. The rest of the year neither is there.
  **Fireworks** take the snow's place over New Year, 30.12.–2.1. in the visitor's own time (the owner's wish, 27.12.2026): same canvas, button and rules, one pick for both. `?fireworks` in the address shows them on any day.
  Each opens where the page shows most (`clear`), and the colours are the site's own (`RGB`).
  Both are left out under the `COVER` elements only as much as the element itself shows, frame by frame: the front page's map cards fade out and in at the ends of their row, and flakes there used to blink with them.
  Bursts are balls of sparks, no rings (the owner's wish).
- **Name and logo** (27.12.2026; the owner's): the site is **TMPOINTS** everywhere (NADEO CAMPAIGN POINTS before that). The logo is an inline SVG in the top bar's `h1` (redrawn from his PNG), BETA beside it (its hover text is the owner's own, 31.12.2026);
  the footer and the Share picture take it from there (`LOGO`), and the link previews' pictures have it from `tools/logo.png` (the same SVG, 136 px high: make it again if the logo changes).
- **Newest release in the top bar** (`navNew`, `#navCamp`, `.navnew`; the owner's wish, 25.12.2026): Learn with its NEW tag has the first place until the next seasonal
  campaign is in the data (Winter 2027, 1.1.2027), then always the newest campaign ("Winter 2027 NEW", `#campaign=new`), and Learn moves into the Leaderboards menu. By the data,
  not the calendar: releases can be weeks late. From a day before its release the coming campaign has the first place already (`nextSoon`; the owner's wish, 1.1.2027) and opens its own page (`#upcoming`) until it's in the data. NEW is in the season's colour (`#navCamp[data-s]`; the owner's wish, 1.1.2027), green only for Learn. `.github/build-site.sh` writes the name into `data-new` of `#tabs`, so it's there before any data has loaded, in the other sets too.
- **Link previews and addresses** (26.12.2026; `tools/share_pages.py`, `pageUrl` in index.html): a chat (Discord) doesn't see what is after the # of an address, so on the published site every page's address
  has a folder of its own before the hash: `/fall-2026/#campaign=25`, `/fall-2026/16/`, `/player/<id>/`, `/stats/wr/`, `/learn/05/`, `/discovery/snow/05/`. The folder holds a small page with the title, text and
  picture for the chat; a person is led on to the site with the same hash, which alone tells what is open (the routing is as before). `build-site.sh` runs it last. Pictures: for now the small logo beside the text
  (`ICON`, `summary`; the owner's pick over no picture, a placeholder and the logo's colours the other way round, 1.1.2027) for the front page, campaigns, tabs and Stats pages, until he has finished their cards (season art + name: `art_card`, `PICTURES = True` takes them back); the map's own picture, a card for the first 1,000 players (like the Share picture) and the echelon for the rest of the 10,000. `slug` / `pageUrl` and the script must give the same
  addresses; a new tab needs a line in `TABS` there, a new Stats card one in `STATS`. Each page has one line of text that says what opens, no top 3 lists (his wish, 1.1.2027); a campaign has its days (`dates`), and the next one too from a day before it starts. No flag emojis in the texts (the owner's wish, 1.1.2027): they show as letters on a computer. No coloured line at the pictures' top edge either (his wish, 1.1.2027; the same in the Share picture): a message has its colour on the left already. `404.html` leads an address without a folder to the site. `tools/flags.png` = `flags/` as one picture, 64×48 each in the order of the codes, 16 a row: make it again when a flag is added.
- **The domain** (tmpoints.com, bought 31.12.2026 from Cloudflare, the owner's account): set in the repo's Pages settings (and verified in the owner's GitHub account); the DNS records are at Cloudflare: four A records to GitHub Pages and
  `www` as a CNAME to arttumts.github.io, all "DNS only". The workflows give the address from the Pages settings (`SITE_URL`), and `data-site` on `<html>`, written by `build-site.sh`, tells the page it's the published one (`LIVE`).
  GitHub leads the old addresses to the new one. What visitors had saved in their browser at the old address (favorites, the calculator, snow off) didn't move. Written out in `index.html` (`toTab`, the Share picture) and `tools/`.
- **Favorites** (`#favorites`, `FAV`, `favBtn`, `favSet`, `renderFav`, `skFav`; More menu; the owner's wish, 26.12.2026): players starred in this browser (`localStorage` "fav"). The star is on the profile, on the ranking's
  rows (with the pointer; not on phones until pressed) and on the page's cards; players are also added there with the search field. Under the cards their Latest WRs and Latest TOP 10s like on a campaign's page (25 each; the owner's wish, 27.12.2026),
  then the front page's ranking with only them in it (the owner's wish, 27.12.2026, in place of a list of their newest times): places 1–n, the same filters without the search (the owner's wish), and only their countries in the country filter.
  `renderRanking(X)` draws both rankings: `RK` = the front page's players, filters, order and table, `FR` = Favorites'. A change to the ranking shows on both.
  The first star puts a gold dot on More (on phones the menu button) and on Favorites in it until the page is opened (`favDot`, `localStorage` "favSeen"; the owner's wish).
  On the profile the star's button is gold and Compare's is Compare's violet, in the style of the trackmania.io button beside them (the owner's wish).
- **Rows by keyboard** (`ROWS`, `rowStops`): every row that opens something gets a Tab stop as it appears, and Enter does what a click does. Add new kinds of rows to `ROWS`.
- **Top bar menus:** Leaderboards (`#lbMenu`; Ranking there leads to the front page's ranking, which has no page of its own) and More (`#moreMenu`: Timeline first (the owner's wish), Favorites, Compare, Calculator); both `.tabmenu`, one script for all.
- **Calculator** (`#calculator`, `renderCalc`, `calcSum`): without a player, 25 generic maps (01–25, a column per difficulty): a rank gives
  its points (`mapPts`, any rank), the total and, once a campaign is chosen (none at first; the field lights up when all 25 are filled), the rank it would give there (`calcCamp`, `calcPlace`); under the maps
  (number, rank field, points at the right edge; no map pictures: the owner found them unclear) `calcBoard` shows that place on the campaign's leaderboard and the points its top places take. With a player chosen (`calcPl`) it starts from their ranks (`playerRanks`: `top-pos.json` + `pd/`, `rk/` below the world list, `dp/`)
  and lists all their campaigns, each opening to its 25 maps, under a card with the totals. There points count as on the site (`M.depth`);
  without a player every rank counts. Players passed on a map drop one rank there and lose its points (`calcPush`), so ranks, the board and its
  goals use everyone's changed points. The ? beside Home (`calcHow`) holds the instructions and the points formulas (a click anywhere else closes it).
  The empty player field shows no list (a top 3 there was tried and dropped). Kept in the browser (`localStorage` "calc"). The preview has no `rk/`.
- **Search in the top bar** (`#gsBtn`, `#gs`, `gs*` functions; also "/" and Ctrl+K). A round button that opens into a field towards the left, the
  results under it (not a window in the middle: the owner's choice). It finds every player of the open ranking (those below the 10,000 of `top.json`
  come from `players.json`; `openFar` fetches their row from the country's file or `nocc.json`), players with ranks 1,001–10,000 only
  (seasonal; found by the start of any word in the name, `data/dn/`, small profile `openDeep` from `data/dp/`, both written by `build_deep`;
  nightly runs fetch their names, best rank first), and campaigns
  and maps of every set (the other sets' `meta.json` load when it is first opened).
- **Stats card pages** (`#stat=wr|single|completion|t10|consistent|versatile|cuts|careers|longmaps`: the cards' order, `STAT_IDS`, is the owner's, 31.12.2026; "Most top 100 times" was replaced on 25.12.2026 by the last four, `openStat`, `spRender`, `spData`; 24.12.2026): a header card like a campaign's
  (a graphic: a bar per campaign with the missing maps in red, the top 5's campaign ranks as lines, or the 25 maps of a campaign), numbers, and the top 5 (picking one changes the
  graphic and their numbers), two smaller cards, then the top 100. The numbers are tiles (the owner's choice; a tile's label says the whole thing, "New top 10s in 30 days", and isn't finished in its hover: his wish, 31.12.2026), the title is in the same
  place and the card is as high as the campaign cards on every page (246 px, 452 px at 1100 px and below; the owner's wish). Most WRs, Most top 10 times and Filthy cuttahs have no graphic (the owner found the map squares unnecessary) and no picking: a press opens
  the profile. Most versatile counts the styles with a WR (the owner's wish, 31.12.2026; a top 3 time until then, now on its second card) and leaves out the same tags as Style masters (`LEADER_SKIP`); **Filthy cuttahs** (`cuts`; the owner's name and wish, 31.12.2026, in place of Old map masters) has the points from the maps with a cut or a trick (`cutTotals`, from the ranks like Style masters', `statsPos`); its numbers of cuts, tricks and undone cuts open the Maps page. The other sets have no such maps and keep Old map masters (`oldmaps`) there; careers ("Unc still got it", the owner's meme title; no limit
  for how new the latest one is, and its list has the campaigns of the first and the latest time (`camps`, `campCell`; not on phones) in place of the number of top 10 times: his wishes, 31.12.2026), streaks and old maps know only the times still in the top 10. Rejected: players with one WR, countries, the top 5's share, completion by difficulty. `meta.maps[].t10` / `t100` = the times of ranks 10 and 100. Most consistent's second card is Best median ranks (whole ranks, players with 75 % of the campaigns like the page's
  list; the owner's choice, 26.12.2026): top 10 streaks were misleading, as today's ranks can come from times driven long after the season. Real streaks need the season-end leaderboards. Best single campaigns: a neutral card (no season colour, the owner's
  wish), white ranks, and the campaign beside the points in their colour (`.li-x`). They follow the country filter and work in the other sets. `meta.holders` = exact
  numbers of players and countries with a top 10 / top 100 time. A map or player opened from there goes back there (`fromStat`).
  The numbers of the last four tell their maps in a hover tip (`tip` / `tipC` of the items, `mapsTip`, `endsTip`; the owner's wish).
- **"This week" / "This month"** (front page, above the three cards; `.wk`, `wkPart`, `wkShow`, `meta.week` / `meta.month`, `recap` in fetch.py; remade 26.12.2026 with the owner): one line,
  the two take turns every `WK_SEC` seconds. The last 7 / 30 days' new WRs with the newest maps' pictures (hover: all of them), most points gained, the closest WR (beaten by the
  least; of equal ones the newest that beat another player) and the oldest WR beaten; a press opens the map or the player. Points are saved from 25.12.2026 on (`p<day>` in
  `state/mapcount_month.npz`, `period_changes`), so the week's come about 1.1.2027 and the month's about 23.1.; until then the week shows the most new maps and the month the most WRs.
  When points from ranks 1,001–10,000 are added, start them again (every total jumps that day). The owner turned down: hottest map, "biggest WR cut" (a cut is a shortcut), most TOP 10s.
  Seasonal only. No pictures in the preview (map pictures are left out there).
- **Compare** (`#compare=<id>,<id>`, `renderCompare`, `CMP`; 25.12.2026; More menu and a button on the profile): two players side by side, left mint, right violet.
  "Maps ahead" = the better rank on a map, also when only one has a time. The styles' card opens to all of them and closes again (`.cmp-all`; the owner's wish, 30.12.2026). Works for every player the search finds. `playerField` is the player field it
  shares with the Calculator (Random picks two players from the world's top 100, 1,000 or 10,000: `cmpRandom`), `findRow` a player's row by id, `playerRanks` their ranks (`.t` = the times below the top 1,000).
- **Most points to gain** (profile; `gainCard`, `fillGain`, `points_to_gain` in fetch.py, `data/gn/`): per player the 20 maps with the most points for a small
  improvement (at most 15 % of their gap to the WR), shown by points. Points as on the site, so ranks 1,001+ gain 1,000 by reaching the top 1000.
- **A player's own top 1000 times** (`data/tt/`, `topTimes`, `own` in fetch.py): rank, time and when driven, `meta.tt` players a file, the players below the world list
  in `f<n>.json`. Used by the profile's **Latest TOP 1000s** (`fillLatest`; only dated times) and the completion page (its **Driven** column, and the exact ranks and times).
- **Share as an image** (profile, the Share button in the row above the card, the owner's choice; `shareProfile`, `profileCanvas`): draws a 1200×630 picture in the browser; campaign bars in the season colours, art from the best campaign.
- **Ranking history** (profile; `histCards`, `fillHist`, `drawHist`; `update_history`, `build_history` in fetch.py, `data/hs/`): saved from 1.1.2027 on (`HISTORY_START`, the owner's choice: no earlier years), and the card
  appears by itself once there are two days (`meta.hist` = the first one). `state/history.npz` = the top 12,000 of each day, kept daily for 90 days, then weekly. When points from ranks 1,001–10,000 are added, the
  points line jumps that day: mark it or start the line again.
- **Event achievements on the profile** (`EVENTS`, `playerEvents`, `evIcon`; 25.12.2026): hand-kept results in the achievements strip, one tile per series (the owner's choice)
  with every year in the hover; the bubble counts the best place. World Cup: top 8; tournaments: at least those who played the final; Kacky: top 10; Deep Dip: finishers.
  Top 3 = gold / silver / bronze shield with a laurel, others a grey shield. EWC has two tiles: participant, and the place of the best eight (top 3 = the EWC key, `img/events/ewc-key-1..3.png`,
  from the owner's picture). Players are matched by the 10-character id (row field 19), so a name change doesn't matter. Add new events here and to `TIMELINE`.
  Checked against Liquipedia, tmgames.gearfive.org/nations (in-game names) and kacky.gg on 25.12.2026. Kacky = only the TM2020 events, Reloaded 1–7 and Remixed 2–4
  (kacky.gg/event/<6–11, 26, 202–204>?view=players; Kackiest Kacky is TMNF: leave it out; Remixed 1 has no results on kacky.gg either); Trackmania Games = medals, without Mapping.
  No account on the site found (or not sure which): Ant1socialik0_o (Kacky Remixed 4 winner), JabTM, B.l.u.r.s, pdrook.-. and shen.TM (Kacky top 10), Lain (Trackmania Games Trial gold), Snow and Tricky (ZrT 2021, 2022),
  Hugo220 (XPEvo 2023 4th, ZrT 2022), cll0ver (Deep Dip 12th), EnerValencia (Tech Team silver).
  BrenTM keeps the Australian flag: he is French but lives in Australia (the owner, 25.12.2026).
- **Preview mode** (for the Claude preview only): detected when the page isn't a published one (`LIVE`) and the hostname is not localhost or 127.*; a fetch shim answers requests for bundled data files. Leave it in place.

## Working setup
- **Local preview:** double-click `preview.bat` (Windows) or run `python tools/local_preview.py`, then open the address it prints (default http://localhost:8000/, or the next free port; `?set=training|discovery|learn` for
  the other sets). It serves `index.html`, `img/` and `flags/` from disk and fetches `data/` from the live site, since
  `data/` is built by the workflows and is not in git. Check changes at about 1440, 820 and 390 px wide.
- **Syntax check** for the inline scripts: `node -e 'const s=require("fs").readFileSync("index.html","utf8");for(const m of s.matchAll(/<script>([\s\S]*?)<\/script>/g))new Function(m[1]);console.log("ok")'`
- **Going live:** commit to `main` and push. `deploy.yml` rebuilds and deploys the site in a few minutes (it can wait
  behind a long nightly Update run; see Workflows). Pull first: other tools also push to this repo.
- Never commit `data/`, `state/` or `_site/` (gitignored) or any secret.

## Rules from the owner
- **Push every change live** unless the owner says to test first ("testataan", "only locally first"), or asks for
  images or a sketch ("kuvina", "luonnos"). Then make images or a local preview only.
- **When the owner asks a question** ("onko mahdollista…", "miltä näyttäisi…"), answer first and wait. Make no change before answering.
- **Design options** go out as images at the site's real size first, and the owner picks one.
- **No small caption, subtitle or helper texts** unless asked.
- **English everywhere in the repo** (UI, code, comments, file names, commit messages); the owner writes prompts and
  wants replies in Finnish.
- **Be careful with load on Nadeo:** keep `REQUEST_DELAY` and the request caps.
- **Accounts and secrets:**
  - Use a separate Ubisoft or Nadeo account without 2FA. Never type passwords for the owner.
  - Never show private keys or secrets in chat or screenshots.
  - The owner created `STATE_KEY` themselves: never ask for it or print it.
- **champion-medals.com** asks not to be scraped. The owner supplies those times by hand, and the site credits them with a link.

## Tried and rejected / failed
- **All-time ranks beyond 10,000 (tested 22.12.2026):** not available with the server account. "Positions by time" answers `[]`,
  "surround" answers `{}`, and the map leaderboard stops at 10,000. What does work: a player's times on any map (`record_times`,
  ~150 players a request), and `leaderboard/group/{seasonUid}?accountId=` = one player's official points and world rank in one
  season's own leaderboard, all ranks counted (one request per player and campaign; `{}` for some players).
- **Club tags:** the Ubisoft login was refused for both accounts, so club tags were removed from the site entirely.
- **Thumbnails through an image proxy (wsrv.nl):** slow and sometimes empty. Replaced by `thumbs.py`.
- **Activity calendar on the profile** (a square a day, by the maps with a new top 1000 time): made 25.12.2026, taken out on 31.12.2026 before its first day (the owner: only times in the top 1000 are known).
- **Liquid metal on the logo's POINTS:** live 27.–30.12.2026 (commit 84eb5f5), then the owner had it taken off: plain white.
- **Card styles the owner rejected:**
  - A full gold border, which looked "selected".
  - A left-to-right linear gradient.
  - An animated drifting gold glow.
  - What stayed: a thin gradient edge plus the corner glow.
- **Season icons in the home carousel instead of the map-colour dot:** variants were made, including outline versions
  for black maps. The owner said "don't touch these". The dot stays.
- **Theme toggle in the top bar:** it squeezed the phone menu (burger) off screen, so it moved to the footer.
- **Learn tab shimmer:** with background-clip, the active state looked thinner. A real colour is used for `.on`.
- **Row and header alignment** between the Countries → country ranking views needed many fixes:
  - sticky top 0
  - `--hdrH` from `getBoundingClientRect`
  - 40 px fields and 48 px table heads
  - `alignRank()` to whole pixels
  - Check these when touching the header or tables.

## Unfinished / open
- **Idea the owner picked for later (25.12.2026):** maybe a daily "guess the map" game.
- **Later (owner, 25.12.2026):** add the Kacky players whose account wasn't found on the site (Ant1socialik0_o, JabTM, B.l.u.r.s, pdrook.-., shen.TM) to `EVENTS`.
- **"This week" on the front page:** once `state/history.npz` has a week of days (from about 8.1.2027), the week's biggest climb in the ranking could join it.
- **Season-end (frozen) leaderboards:** started 20.12.2026 with the owner's OK. The nightly run fetches each ended
  seasonal campaign's own leaderboard group (`seasonUid`), ranks 1–10,000, once per map (`F_PER_RUN` = 60 maps a night,
  into `state/frozen/`; Discovery, Training and Learn are not included). Shown on the Status page as "Season-end
  leaderboards". **Next, once all are in:** a switch on the site that shows every leaderboard as it was at each season's end.
- **Agreed 22.12.2026, to do once the season-end leaderboards are all fetched (~1.1.2027):** points from ranks 1,001–10,000 too
  (`map_points` already covers them: 950 at 1,001, 500 at 10,000), everywhere points are counted: the all-time list, campaigns,
  countries, styles, the other sets, weekly changes. About 326,000 players instead of 40,000, so the country files need splitting.
  Shorten the C rotation from 90 days to about 10–14 with the freed night time. Top 100 players move about 3 places, #100–1,000 about 140.
- **Maybe later, only if the owner asks:** estimated points beyond 10,000. Sample ~1,500 known players' times per map (~6,500 requests)
  to turn a time into a rough rank, plus the top 10,000 players' missing times (~43,000 requests). Ranks come out too good, since
  players without any top 10,000 rank are unknown; mark such points as estimates.
- **Planned, after the season-end leaderboards (no work yet):** Weekly Shorts and Weekly Grands leaderboards.
- **Map tags, the rest** (22.12.2026): Cut, Trick and Undone cut are in the style filters (28.12.2026). Left: telling the other kinds apart (reactor, wood…; the owner: not for now).
  (Impossible WRs and maps where a top 1000 time is no longer possible have tags since 1.1.2027.)
  - The owner's sheet: https://claude.ai/artifact/2xi29yfdn7Z9bA2EoLoQEn (in English): 100 candidates with a clear gap in the times at the top (the owner's idea; Claude workspace: `/home/claude/physics/cuts-src`,
    `cuts.py`) and the maps the owner added. Result "No" = neither, "Trick" = Trick, "undone cut" = Undone cut, everything else = Cut. A new one goes both there and into `map-tags.json`. Summer 2025 - 16 is only in the sheet:
    probably not an undone cut, but the owner wants it remembered (31.12.2026).
  - No list of the maps with a cut was found anywhere (27.12.2026; Wuffeli's "TRICKS and CUTS" videos are the best source).
- **Put off (22.12.2026, probably not needed):** an "add me" button in the search for players without any top 10,000 rank. The server
  (`worker/`) could take the requests; their times would come in the nightly run
  (`record_times`, one request a map for about 150 players). The owner thinks the ~326,000 players on the site are enough: don't start it unasked.
- **Physics check (24.12.2026, finished 27.12.2026):** on which older maps (Summer 2020 – Summer 2022) a top 1000 time is still possible, from the dates of their top 1000 times (all in now). The owner's
  sheet: https://claude.ai/artifact/2UY48XBuW3z4ZE1ZjSC66s (in English, keep it so; Claude workspace: `/home/claude/physics`, `make3.py` writes the whole sheet). Every map has a result now. Input for the map tags.
  - **No** top 1000 time since 1.10.2022 (8): Summer 2020 - 03, 10; Winter 2021 - 03, 10; Fall 2021 - 01; Winter 2022 - 07; Summer 2022 - 01, 14. **Close** (1): Fall 2020 - 03.
    Winter 2022 - 08 and 12 were "close" too, until the owner drove their first ones on 27.12.2026 (27.153, #948; 31.706, #858). So "close" doesn't mean impossible.
    Summer 2022 - 24 is possible by the owner's word (28.12.2026): "Yes" in the sheet, though nobody has a top 1000 time there since the update yet (checked that day; the closest is 55.223, #1,208, and 55.024 is needed).
    Changed by hand in the sheet only: `make3.py` would still write "Close".
  - One top 1000 time since the update is enough for "Yes" (the owner's rule, 27.12.2026; "Barely" was tried and dropped). The weakest is Spring 2021 - 24 (#993).
  - By update: 18.6.2021 (frozen tyres, bounces) probably broke Summer 2020 - 10 and Winter 2021 - 10, and nearly Spring 2021 - 24 (two top 1000 times since; new times stopped that day) and 15; the rest are from 1.10.2022
    15:00 UTC (ice, bobsleigh, water). 1.7.2021, 1.10.2021 and 9.1.2024 (wood) broke none. None of the 167 older maps without Ice/Water/Bobsleigh/Wood tags is impossible (1–157 new times each, median 17).
  - The WR of five maps is from the day of the changed dirt physics (8.–9.9.2022): Spring 2022 - 02, 06; Summer 2022 - 03, 06, 10.
- **Impossible WRs, to check** (1.1.2027): the owner goes through the list (the tab "Impossible WRs" of the physics sheet above; "Impossible WR grid" beside it shows the same marks as campaigns × maps and follows the list by itself; WR possible? No = Impossible WR on the site, Not sure = Maybe possible WR. His own words so far, 1.1.2027: Not sure Winter 2022 - 18; possible Winter 2022 - 21, Spring 2022 - 06,
  Summer 2022 - 13, Fall 2022 - 15, Winter 2023 - 12, Spring 2023 - 15; impossible Fall 2020 - 03, Spring 2021 - 08, Summer 2021 - 08, 23, Fall 2021 - 09, 22, Winter 2022 - 11, Spring 2022 - 02, 14, 18, 21) and says which marks are wrong or missing; then change `impossible` and `maybe` in `physics.json`.
- **Link previews' pictures** (owner, 1.1.2027): the cards of the front page, campaigns, tabs and Stats pages, and the players' cards. He designs them in his own editor (Claude's "Esikatselukuvien editori"; see CLAUDE.md); until then the
  small logo is in their place. The texts are done.
- **Known truncation:** a few long player names (e.g. ComplexStatics_, OwlsAreVeryCool) are cut with an ellipsis in the
  campaign page's Latest cards.
