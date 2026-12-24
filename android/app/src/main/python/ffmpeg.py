"""Stands in for the ffmpeg package in the only thing OrpheusDL's TIDAL module asks of it:
taking a FLAC out of a fragmented MP4 without touching the music.

    ffmpeg.input(source).output(target).run()
"""
import os
import struct


def input(path, **_options):
    return _Conversion(path)


class _Conversion:
    def __init__(self, source):
        self.source, self.target = source, None

    def output(self, path, **_options):
        self.target = path
        return self

    def run(self, cmd=None, **_options):
        try:
            with open(self.source, 'rb') as source, open(self.target, 'wb') as target:
                _extract(source, os.path.getsize(self.source), target)
        except (RuntimeError, OSError, struct.error, ValueError) as e:
            if os.path.exists(self.target):
                os.remove(self.target)
            raise RuntimeError(f'Not a complete FLAC in MP4: {e}') from None


def _boxes(f, start, end):
    """(name, start of its content, end) of each MP4 box. The file is never read whole."""
    while start < end:
        f.seek(start)
        size, name = struct.unpack('>I4s', f.read(8))
        content = start + 8
        if size == 1:
            size, content = struct.unpack('>Q', f.read(8))[0], start + 16
        stop = end if size == 0 else start + size
        if stop > end or stop < content:
            raise ValueError('cut box')
        yield name, content, stop
        start = stop


def _find(f, start, end, *path):
    for name, a, b in _boxes(f, start, end):
        if name == path[0]:
            if len(path) == 1:
                yield a, b
            else:
                yield from _find(f, a, b, *path[1:])


def _extract(f, size, out):
    samples, default, timescale, streaminfo = 0, 0, 0, None
    for name, start, end in _boxes(f, 0, size):
        if name == b'moov':
            f.seek(start)
            moov = f.read(end - start)
            at = moov.find(b'dfLa')
            if at < 4:
                raise ValueError('no FLAC inside')
            length = struct.unpack('>I', moov[at - 4:at])[0]
            blocks = moov[at + 8:at - 4 + length]  # after the name, version and flags
            if len(blocks) < 38 or blocks[0] & 127:
                raise ValueError('no stream information')
            out.write(b'fLaC' + _close(blocks))
            streaminfo = blocks[4:38]
            for a, _ in _find(f, start, end, b'trak', b'mdia', b'mdhd'):
                f.seek(a)
                version = f.read(1)[0]
                f.seek(a + (20 if version else 12))
                timescale = struct.unpack('>I', f.read(4))[0]
            for a, _ in _find(f, start, end, b'mvex', b'trex'):
                f.seek(a + 12)
                default = struct.unpack('>I', f.read(4))[0]
        elif name == b'moof':
            samples += _samples(f, start, end, default)
        elif name == b'mdat':
            if not streaminfo:
                raise ValueError('music before its description')
            f.seek(start)
            if end - start < 2 or f.read(2)[0:2] not in (b'\xff\xf8', b'\xff\xf9'):
                raise ValueError('the music is not FLAC')
            f.seek(start)
            _copy(f, out, end - start)
    if not streaminfo or not out.tell() > 42:
        raise ValueError('no music')
    rate = int.from_bytes(streaminfo[10:13], 'big') >> 4
    total = int.from_bytes(streaminfo[13:18], 'big') & 0xFFFFFFFFF
    if not total and samples and timescale:
        total = samples * rate // timescale
        out.seek(4 + 4 + 13)
        out.write(((streaminfo[13] & 0xF0) << 32 | total).to_bytes(5, 'big'))


def _close(blocks):
    """The same metadata blocks, with only the last one marked as last."""
    data, at = bytearray(blocks), 0
    while at + 4 <= len(data):
        after = at + 4 + int.from_bytes(data[at + 1:at + 4], 'big')
        data[at] = data[at] & 127 | (128 if after >= len(data) else 0)
        if after > len(data):
            raise ValueError('cut description')
        at = after
    return bytes(data)


def _samples(f, start, end, default):
    """How long a fragment lasts, in time units."""
    total = 0
    for a, b in _find(f, start, end, b'traf'):
        each = default
        for h, _ in _find(f, a, b, b'tfhd'):
            f.seek(h)
            flags = struct.unpack('>I', f.read(4))[0] & 0xFFFFFF
            f.seek(h + 8 + (8 if flags & 1 else 0) + (4 if flags & 2 else 0))
            if flags & 8:
                each = struct.unpack('>I', f.read(4))[0]
        for r, _ in _find(f, a, b, b'trun'):
            f.seek(r)
            flags, count = struct.unpack('>II', f.read(8))
            flags &= 0xFFFFFF
            f.seek(r + 8 + (4 if flags & 1 else 0) + (4 if flags & 4 else 0))
            if flags & 0x100:
                words = bin(flags & 0xF00).count('1')
                table = struct.unpack(f'>{count * words}I', f.read(count * words * 4))
                total += sum(table[::words])
            else:
                total += count * each
    return total


def _copy(source, target, length):
    while length:
        data = source.read(min(length, 1 << 20))
        if not data:
            raise ValueError('cut music')
        target.write(data)
        length -= len(data)
