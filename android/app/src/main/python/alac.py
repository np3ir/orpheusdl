"""Apple's lossless music (ALAC in an .m4a) to FLAC, with the native part made by native/build.sh."""
import ctypes
import os

_library = None


def to_flac(source, target):
    """The same samples in a FLAC, without tags. If anything is wrong there is no target, and a RuntimeError."""
    global _library
    if _library is None:
        _library = ctypes.CDLL(os.environ.get('ALAC2FLAC', 'libalac2flac.so'))
    why = ctypes.create_string_buffer(300)
    if _library.alac2flac(os.fsencode(source), os.fsencode(target), why, ctypes.c_size_t(len(why))):
        if os.path.exists(target):
            os.remove(target)
        raise RuntimeError(f"Apple's music could not be converted: {why.value.decode(errors='replace')}")
