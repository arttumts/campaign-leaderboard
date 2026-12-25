#!/usr/bin/env bash
# Saved state lives as assets of the release "state". The repo is public, so the assets are encrypted
# with the STATE_KEY secret (AES-256, openssl). Files saved before encryption are still read as they are.
#
#   bash .github/state.sh get <asset>   download and decrypt <asset> to ./<asset>
#                                       (exit 1: nothing has ever been saved, exit 4: the release has no such asset,
#                                       exit 3: it couldn't be read; only after 1 is it right to start from empty)
#   bash .github/state.sh put <file>    encrypt <file> and upload it as an asset of the same name
set -euo pipefail
cmd="$1"; name="$2"
retry() { local n; for n in 1 2 3 4 5; do "$@" && return 0; echo "attempt $n failed: $1 $2 $3" >&2; sleep $((n * 10)); done; return 1; }
# no release at all = a new repo; any other failure is trouble with GitHub
no_release() { local out; out="$(gh release view state 2>&1 || true)"; [[ "${out,,}" == *"release not found"* ]]; }

if [ "$cmd" = get ]; then
  if ! retry gh release view state --json assets -q '.assets[].name' > assets.txt; then
    if no_release; then rm -f assets.txt; exit 1; fi
    echo "::error::Could not read the saved state's release"; rm -f assets.txt; exit 3
  fi
  if ! grep -qxF "$name" assets.txt; then rm -f assets.txt; echo "$name is not in the release \"state\"" >&2; exit 4; fi
  rm -f assets.txt
  retry gh release download state --pattern "$name" -O "$name.raw" --clobber || { echo "::error::Could not download $name"; exit 3; }
  if [ "$(head -c 8 "$name.raw" | tr -d '\0')" = "Salted__" ]; then
    [ -n "${STATE_KEY:-}" ] || { echo "$name is encrypted but STATE_KEY is not set"; rm -f "$name.raw"; exit 3; }
    openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass env:STATE_KEY -in "$name.raw" -out "$name" || { echo "::error::Could not decrypt $name"; exit 3; }
    rm -f "$name.raw"
  else
    mv "$name.raw" "$name"
  fi
elif [ "$cmd" = put ]; then
  if no_release; then gh release create state --title "Saved state" --notes "Encrypted cache used by the workflows. Do not delete."; fi
  # a file less than half the size of the saved one means that something went wrong: keep the saved one
  old="$(gh release view state --json assets -q ".assets[] | select(.name == \"$name\") | .size" 2>/dev/null || true)"
  new="$(wc -c < "$name")"
  if [ -n "$old" ] && [ "$old" -gt 1000000 ] && [ $((new * 2)) -lt "$old" ]; then
    echo "::error::$name is only $new bytes, the saved one $old: not replacing it"; exit 1
  fi
  if [ -n "${STATE_KEY:-}" ]; then
    openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass env:STATE_KEY -in "$name" -out "$name.enc"
    mv "$name.enc" "$name"
  elif [ "$(gh api "repos/${GITHUB_REPOSITORY}" -q .private)" != "true" ]; then
    echo "STATE_KEY is not set: not saving $name (the repo is public, it would be readable by anyone)"; exit 1
  else
    echo "STATE_KEY is not set: saving $name unencrypted (the repo is private)"
  fi
  retry gh release upload state "$name" --clobber
else
  echo "usage: state.sh get|put <name>"; exit 2
fi
