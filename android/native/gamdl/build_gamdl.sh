#!/bin/bash
# gamdl 5.0 for the phone: its native part built for Android, and all of it packed as a wheel in ../../wheels.
# Next to this file it needs:
#   gamdl/      https://pypi.org/project/gamdl/5.0/ gamdl-5.0.tar.gz, unpacked, plus android.patch
#               sha256 fec6f1bf8ce0f9e58e8660b04ff430a2dee78737c7d30d04476a39a7ffc3ef1c
#   pyandroid/  com.chaquo.python:target 3.12 for arm64-v8a, unpacked, for its libpython3.12.so
set -e
cd "$(dirname "$0")"; R=$(cygpath -m "$PWD")
SDK=C:/Android/Sdk; NDK=$SDK/ndk/28.2.13676358; BIN=$NDK/toolchains/llvm/prebuilt/windows-x86_64/bin
export PATH="$(cygpath -u $SDK/cmake/4.1.2/bin):$PATH"
export ANDROID_NDK=$NDK ANDROID_NDK_HOME=$NDK ANDROID_NDK_ROOT=$NDK CMAKE_GENERATOR=Ninja
export CMAKE_TOOLCHAIN_FILE_aarch64_linux_android=$NDK/build/cmake/android.toolchain.cmake ANDROID_ABI=arm64-v8a ANDROID_PLATFORM=android-29
export CC_aarch64_linux_android=$BIN/aarch64-linux-android29-clang.cmd CXX_aarch64_linux_android=$BIN/aarch64-linux-android29-clang++.cmd
export AR_aarch64_linux_android=$BIN/llvm-ar.exe CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER=$BIN/aarch64-linux-android29-clang.cmd
PYLIB=$R/pyandroid/jniLibs/arm64-v8a
export PYO3_CROSS=1 PYO3_CROSS_PYTHON_VERSION=3.12 CARGO_TARGET_DIR=$R/target
# No build-machine paths inside the result.
HERE=$(cygpath -w "$PWD"); CARGO_DIR=$(cygpath -w "${CARGO_HOME:-$USERPROFILE/.cargo}"); RUST_DIR=$(cygpath -w "$(rustc --print sysroot)")
export CFLAGS_aarch64_linux_android="-ffile-prefix-map=$CARGO_DIR=cargo -ffile-prefix-map=$HERE=src" CXXFLAGS_aarch64_linux_android="-ffile-prefix-map=$CARGO_DIR=cargo -ffile-prefix-map=$HERE=src"
export CARGO_TARGET_AARCH64_LINUX_ANDROID_RUSTFLAGS="--remap-path-prefix=$CARGO_DIR=cargo --remap-path-prefix=$RUST_DIR=rust --remap-path-prefix=$HERE=src -L native=$PYLIB -C link-arg=-lpython3.12 -C link-arg=-Wl,--no-undefined"
cargo build --release --locked --target aarch64-linux-android --manifest-path gamdl/native/Cargo.toml
$BIN/llvm-strip.exe --strip-unneeded -o target/_native.abi3.so target/aarch64-linux-android/release/lib_native.so
$BIN/llvm-readelf.exe -d -l target/_native.abi3.so | grep -E "NEEDED|LOAD"
py -3.12 pack_wheel.py
cp wheels/*.whl ../../wheels/
