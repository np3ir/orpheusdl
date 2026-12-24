#!/usr/bin/env bash
# Build ONLY the three Wrapper-v2 executables (wrapperd, worker-launch,
# apple-music-worker) and copy them to dist/<amd64|arm64>/ with SHA256SUMS.
#
# Run privately (owner PC, WSL) with a checkout of glomatico/wrapper-v2
# (audited c87379d) and the pinned Apple Music .apkm (build 1109). The worker
# links dynamically against Apple's libc++_shared.so (-rpath /system/lib64),
# so the APK is needed to LINK, but no Apple file is copied out: only the
# three binaries leave the builder. Never export /opt/wrapper/rootfs.
# The builder always runs on amd64 and cross-compiles arm64 (no emulation).
#
# usage: build_bins.sh <wrapper-v2 dir> <AppleMusic.apkm> [amd64|arm64]
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
src=${1:?wrapper-v2 dir}; apk_in=${2:?AppleMusic .apkm}; arch=${3:-amd64}
case "$arch" in
  amd64) abi=x86_64;    target=x86_64-unknown-linux-gnu ;;
  arm64) abi=arm64-v8a; target=aarch64-unknown-linux-gnu ;;
  *) echo "arch must be amd64 or arm64" >&2; exit 2 ;;
esac
out=$here/dist/$arch
apk=$(realpath -- "$apk_in"); src=$(realpath -- "$src")
[[ -f "$apk" && -f "$src/Dockerfile" ]] || { echo "missing APK or wrapper-v2 Dockerfile" >&2; exit 1; }
sha=$(sha256sum "$apk" | cut -d' ' -f1)

ctx=$(mktemp -d); tag=wrapper-v2-builder:aio-$$; cid=
cleanup() { [[ -n "$cid" ]] && docker rm -f "$cid" >/dev/null 2>&1 || true
            docker rmi "$tag" >/dev/null 2>&1 || true; rm -rf -- "$ctx"; }
trap cleanup EXIT
ln -- "$apk" "$ctx/AppleMusic.package" 2>/dev/null || cp -- "$apk" "$ctx/AppleMusic.package"

# Same named-context scheme as wrapper-v2's tools/build-docker.sh; the
# builder image is local-only and removed on exit (BuildKit cache stays).
(cd "$src" && docker buildx build --load --platform "linux/$arch" --target builder \
   --build-context "apple_apk=$ctx" --build-arg "APPLE_APK_SHA256=$sha" \
   --tag "$tag" --file Dockerfile .)

cid=$(docker create "$tag")
rm -rf -- "$out"; mkdir -p "$out"
docker cp "$cid:/work/target/$target/release/wrapperd" "$out/wrapperd"
docker cp "$cid:/work/build/$abi/host/worker-launch" "$out/worker-launch"
docker cp "$cid:/work/build/$abi/android/apple-music-worker" "$out/apple-music-worker"
chmod 755 "$out"/*
(cd "$out" && sha256sum wrapperd worker-launch apple-music-worker > SHA256SUMS)
cp "$out/SHA256SUMS" "$here/SHA256SUMS.$arch"
cat "$out/SHA256SUMS"
