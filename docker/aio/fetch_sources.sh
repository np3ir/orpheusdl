#!/usr/bin/env bash
# Fetch the pinned module sources listed in modules.lock into
# docker/aio/build/ (git-ignored build context). Run before `docker build`.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); out=$here/build
rm -rf "$out"; mkdir -p "$out/modules"
grep -v '^\s*#' "$here/modules.lock" | while read -r name repo commit; do
  [[ -n "${name:-}" ]] || continue
  tmp=$(mktemp -d)
  git -c core.autocrlf=false -c advice.detachedHead=false clone -q "$repo" "$tmp/src"
  git -C "$tmp/src" -c advice.detachedHead=false checkout -q "$commit"
  git -C "$tmp/src" submodule -q update --init --recursive
  rm -rf "$tmp/src/.git"; mv "$tmp/src" "$out/modules/$name"
  rm -rf "$tmp"; echo "fetched $name @ $commit"
done
