#!/usr/bin/env bash
# Saved state lives as assets of the release "state". The repo is public, so the assets are encrypted
# with the STATE_KEY secret (AES-256, openssl). Files saved before encryption are still read as they are.
#
#   bash .github/state.sh get <asset>   download and decrypt <asset> to ./<asset>
#                                       (exit 1: nothing has ever been saved, exit 4: the release has no such asset,
#                                       exit 3: it couldn't be read; only after 1 is it right to start from empty)
#   bash .github/state.sh put <file>    encrypt <file> and upload it as an asset of the same name
#
# A new file is uploaded as "<name>.new" and takes the old one's place only once it's all there, so a broken upload never
# touches the saved one. state.tar.gz also has a second copy, "backup-state.tar.gz": the saved file of a day ago, renewed
# once it's a day old. "get" uses it by itself when the saved file is missing or can't be opened. To go back to it by
# hand: delete state.tar.gz from the release, and the next run starts from the backup.
set -euo pipefail
cmd="$1"; name="$2"; backup="backup-$name"
retry() { local n; for n in 1 2 3 4 5; do "$@" && return 0; echo "attempt $n failed: $1 $2 $3" >&2; sleep $((n * ${RETRY_WAIT:-10})); done; return 1; }
# no release at all = a new repo; any other failure is trouble with GitHub
no_release() { local out; out="$(gh release view state 2>&1 || true)"; [[ "${out,,}" == *"release not found"* ]]; }
# one asset's value: asset <name> <field>, empty when there's no such (complete) asset
asset() { gh api "repos/$GITHUB_REPOSITORY/releases/tags/state" -q ".assets[] | select(.name == \"$1\" and .state == \"uploaded\") | $2"; }
arrived() { [ "$(asset "$1" .size)" = "$2" ]; }
# download <asset> and open it into ./$name; 5 = it came down whole but can't be opened
fetch_asset() {
  retry gh release download state --pattern "$1" -O "$name.raw" --clobber || { echo "::error::Could not download $1"; return 3; }
  if [ "$(head -c 8 "$name.raw" | tr -d '\0')" = "Salted__" ]; then
    [ -n "${STATE_KEY:-}" ] || { echo "$1 is encrypted but STATE_KEY is not set"; rm -f "$name.raw"; return 3; }
    openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass env:STATE_KEY -in "$name.raw" -out "$name" || { rm -f "$name.raw" "$name"; return 5; }
    rm -f "$name.raw"
  else
    mv "$name.raw" "$name"
  fi
  if [[ "$name" == *.gz ]] && ! gzip -t "$name"; then rm -f "$name"; return 5; fi
}

if [ "$cmd" = get ]; then
  if ! retry gh release view state --json assets -q '.assets[] | select(.state == "uploaded") | .name' > assets.txt; then
    if no_release; then rm -f assets.txt; exit 1; fi
    echo "::error::Could not read the saved state's release"; rm -f assets.txt; exit 3
  fi
  # the saved file, a new one left waiting for its name by an interrupted run, the backup
  found=""
  for a in "$name" "$name.new" "$backup"; do
    grep -qxF "$a" assets.txt || continue
    found=1; rc=0; fetch_asset "$a" || rc=$?
    if [ $rc = 0 ]; then
      [ "$a" = "$name" ] || echo "::warning::$name could not be used, going on from $a"
      rm -f assets.txt; exit 0
    fi
    [ $rc = 5 ] || { rm -f assets.txt; exit 3; }
    echo "::error::Could not open $a"
  done
  rm -f assets.txt
  [ -n "$found" ] && exit 3
  echo "$name is not in the release \"state\"" >&2; exit 4
elif [ "$cmd" = put ]; then
  if no_release; then gh release create state --title "Saved state" --notes "Encrypted cache used by the workflows. Do not delete."; fi
  # a file less than half the size of the saved one means that something went wrong: keep the saved one
  old="$(asset "$name" .size 2>/dev/null || true)"
  new="$(wc -c < "$name")"
  if [ -n "$old" ] && [ "$old" -gt 1000000 ] && [ $((new * 2)) -lt "$old" ]; then
    echo "::error::$name is only $new bytes, the saved one $old: not replacing it"; exit 1
  fi
  if [ -n "${STATE_KEY:-}" ]; then
    openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass env:STATE_KEY -in "$name" -out "$name.new"
    rm -f "$name"
  elif [ "$(gh api "repos/${GITHUB_REPOSITORY}" -q .private)" != "true" ]; then
    echo "STATE_KEY is not set: not saving $name (the repo is public, it would be readable by anyone)"; exit 1
  else
    echo "STATE_KEY is not set: saving $name unencrypted (the repo is private)"; mv "$name" "$name.new"
  fi
  # a run was cut off before its new file got its name: that file is the saved one, keep it until this one is in
  if [ -z "$old" ] && [ -n "$(asset "$name.new" .size 2>/dev/null || true)" ]; then
    gh api -X PATCH "$(asset "$name.new" .url)" -f name="$name" --silent || true
  fi
  retry gh release upload state "$name.new" --clobber
  if ! retry arrived "$name.new" "$(wc -c < "$name.new")"; then echo "::error::$name.new did not arrive whole: the saved $name stays"; exit 1; fi
  # the old one: into the backup's place when that one is a day old, otherwise away
  url="$(retry asset "$name" .url)"
  if [ -n "$url" ]; then
    kept=""
    if [ "$name" = state.tar.gz ]; then
      made="$(retry asset "$backup" .created_at)"
      if [ -z "$made" ] || [ $(($(date +%s) - $(date -d "$made" +%s))) -ge 86400 ]; then
        [ -z "$made" ] || gh api -X DELETE "$(asset "$backup" .url)" --silent || true
        gh api -X PATCH "$url" -f name="$backup" --silent && kept=1 || echo "::warning::$backup could not be renewed"
      fi
    fi
    [ -n "$kept" ] || retry gh api -X DELETE "$url" --silent || true
  fi
  if ! retry gh api -X PATCH "$(retry asset "$name.new" .url)" -f name="$name" --silent; then      # the plain way
    mv "$name.new" "$name"; retry gh release upload state "$name" --clobber
  fi
  rm -f "$name.new"
else
  echo "usage: state.sh get|put <name>"; exit 2
fi
