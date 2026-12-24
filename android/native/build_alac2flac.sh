#!/bin/bash
# The ALAC to FLAC converter: for the phone (jniLibs) and, with "pc", for the tests on Windows.
set -e
cd "$(dirname "$0")/alac2flac"
SDK=C:/Android/Sdk; NDK=$SDK/ndk/28.2.13676358; BIN=$NDK/toolchains/llvm/prebuilt/windows-x86_64/bin
export PATH="$(cygpath -u $SDK/cmake/4.1.2/bin):$PATH"
if [ "$1" = pc ]; then exec cargo build --release --locked; fi
export ANDROID_NDK=$NDK ANDROID_NDK_ROOT=$NDK ANDROID_NDK_HOME=$NDK CMAKE_GENERATOR=Ninja ANDROID_ABI=arm64-v8a ANDROID_PLATFORM=android-29
export CMAKE_TOOLCHAIN_FILE_aarch64_linux_android="$(cygpath -m "$PWD")/android.cmake"
export CXX_aarch64_linux_android=$BIN/aarch64-linux-android29-clang++.cmd
export CC_aarch64_linux_android=$BIN/aarch64-linux-android29-clang.cmd AR_aarch64_linux_android=$BIN/llvm-ar.exe
export CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER=$BIN/aarch64-linux-android29-clang.cmd
# No build-machine paths inside the result.
HERE=$(cygpath -w "$PWD"); CARGO_DIR=$(cygpath -w "${CARGO_HOME:-$USERPROFILE/.cargo}"); RUST_DIR=$(cygpath -w "$(rustc --print sysroot)")
export CFLAGS_aarch64_linux_android="-ffile-prefix-map=$CARGO_DIR=cargo -ffile-prefix-map=$HERE=src" CXXFLAGS_aarch64_linux_android="-ffile-prefix-map=$CARGO_DIR=cargo -ffile-prefix-map=$HERE=src"
export CARGO_TARGET_AARCH64_LINUX_ANDROID_RUSTFLAGS="--remap-path-prefix=$CARGO_DIR=cargo --remap-path-prefix=$RUST_DIR=rust --remap-path-prefix=$HERE=src -C link-arg=-Wl,--no-undefined -C link-arg=-Wl,-soname,libalac2flac.so -C link-arg=-Wl,-z,max-page-size=16384"
cargo build --release --locked --target aarch64-linux-android --target-dir target/android
OUT=../../app/src/main/jniLibs/arm64-v8a; mkdir -p $OUT
cp target/android/aarch64-linux-android/release/libalac2flac.so $OUT/
$BIN/llvm-readelf.exe -d -l $OUT/libalac2flac.so | grep -E "NEEDED|SONAME|LOAD"
$BIN/llvm-readelf.exe -h $OUT/libalac2flac.so | grep Machine
