#!/usr/bin/env bash
# Fetch the pinned module and Wrapper-v2 sources listed in modules.lock into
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
  if [[ $name == wrapper-v2 ]]; then
    mkdir -p "$out/wrapper/vendor/android-system"
    cp -r "$tmp/src/tools" "$tmp/src/profiles" "$tmp/src/LICENSE" "$tmp/src/THIRD_PARTY_NOTICES.md" "$out/wrapper/"
    cp -r "$tmp/src/vendor/android-system/x86_64" "$tmp/src/vendor/android-system/arm64-v8a" "$out/wrapper/vendor/android-system/"
    rm -f "$out/wrapper/tools/"build*.sh
  else
    rm -rf "$tmp/src/.git"; mv "$tmp/src" "$out/modules/$name"
  fi
  rm -rf "$tmp"; echo "fetched $name @ $commit"
done
