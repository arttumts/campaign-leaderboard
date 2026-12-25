#!/usr/bin/env bash
# Puts the site together in _site/ from the repo's files, data/ and the map thumbnails (state/). Used by both workflows.
set -euo pipefail
mkdir _site
cp -r index.html flags img data _site/
# comments and extra spaces out of the page (a fifth of its size); without npm the page goes out as it is
if (mkdir -p /tmp/min && cd /tmp/min && npm i --silent --no-audit --no-fund --prefix . esbuild@0.28.2 && node "$OLDPWD/tools/minify.mjs" "$OLDPWD/index.html" "$OLDPWD/_site/min.html"); then
  mv _site/min.html _site/index.html
else
  echo "::warning::index.html could not be made smaller; publishing it as it is"; rm -f _site/min.html
fi
# Discovery, Training and Learn at their own addresses (…/discovery/ …): the same page, files read from the folder above
for s in discovery training learn; do mkdir -p "_site/$s"; sed '0,/<head>/s||<head><base href="../">|' _site/index.html > "_site/$s/index.html"; done
# small map thumbnails made by thumbs.py (kept in the saved state)
for d in thumbs:th thumbs-m:tm; do
  if [ -d "state/${d%%:*}" ]; then mkdir -p "_site/data/${d##*:}"; find "state/${d%%:*}" -name '*.jpg' -exec cp -t "_site/data/${d##*:}/" {} +; fi
done
