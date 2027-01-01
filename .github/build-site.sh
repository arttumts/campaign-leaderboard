#!/usr/bin/env bash
# Puts the site together in _site/ from the repo's files, data/ and the map thumbnails (state/). Used by both workflows, which give
# the site's address in SITE_URL (from the repo's Pages settings, so a domain of its own needs no changes here).
set -euo pipefail
mkdir _site
cp -r index.html flags img data _site/
# comments and extra spaces out of the page (a fifth of its size); without npm the page goes out as it is
if (mkdir -p /tmp/min && cd /tmp/min && npm i --silent --no-audit --no-fund --prefix . esbuild@0.28.2 && node "$OLDPWD/tools/minify.mjs" "$OLDPWD/index.html" "$OLDPWD/_site/min.html"); then
  mv _site/min.html _site/index.html
else
  echo "::warning::index.html could not be made smaller; publishing it as it is"; rm -f _site/min.html
fi
# the newest seasonal campaign's name for the top bar, once one has come out after Learn; the next one's from a day before its release (navNew, nextSoon in index.html)
python3 - <<'PY' || echo "::warning::the newest campaign's name was not written into the page"
import datetime, json, time
c = json.load(open("_site/data/meta.json"))["campaigns"][-1]
order, (season, year) = ["Winter", "Spring", "Summer", "Fall"], c["name"].split()[:2]
if season in order and c.get("end") and c["end"] - time.time() < 86400:
    k = (order.index(season) + 1) % 4
    c = {"name": f"{order[k]} {int(year) + (k == 0)}", "start": c["end"]}
if (c["start"] or 0) > datetime.datetime(2026, 12, 15, tzinfo=datetime.timezone.utc).timestamp():
    page = open("_site/index.html", encoding="utf-8").read()
    assert page.count('data-new=""') == 1 and '"' not in c["name"]
    open("_site/index.html", "w", encoding="utf-8").write(page.replace('data-new=""', f'data-new="{c["name"]}"'))
PY
# the mark of a published page (LIVE in index.html)
sed -i '0,/<html lang="en"/s//<html lang="en" data-site/' _site/index.html; grep -q '<html lang="en" data-site' _site/index.html
# Discovery, Training and Learn at their own addresses (…/discovery/ …): the same page, files read from the folder above
for s in discovery training learn; do mkdir -p "_site/$s"; sed '0,/<head>/s||<head><base href="../">|' _site/index.html > "_site/$s/index.html"; done
# small map thumbnails made by thumbs.py (kept in the saved state)
for d in thumbs:th thumbs-m:tm; do
  if [ -d "state/${d%%:*}" ]; then mkdir -p "_site/data/${d##*:}"; find "state/${d%%:*}" -name '*.jpg' -exec cp -t "_site/data/${d##*:}/" {} +; fi
done
# link previews: a page of its own for every address people share, and the front page's and the sets' own tags
python3 tools/share_pages.py _site
