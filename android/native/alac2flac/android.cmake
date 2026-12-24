# The NDK takes armv7 when nobody says otherwise, and the cmake crate does not say.
set(ANDROID_ABI arm64-v8a)
set(ANDROID_PLATFORM android-29)
include($ENV{ANDROID_NDK}/build/cmake/android.toolchain.cmake)
