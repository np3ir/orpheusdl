"""TIDAL sends some FLAC songs in pieces of MP4. The app takes the FLAC out by itself."""
import pytest
from mutagen.flac import FLAC

from conftest import FIXTURES


def convert(source, target):
    import ffmpeg
    ffmpeg.input(str(source), hide_banner=None, y=None).output(
        str(target), acodec='copy', loglevel='error', map_metadata='-1').run(cmd='ffmpeg')


def frames(path):
    """What follows the metadata: the music itself."""
    data, at, last = path.read_bytes(), 4, False
    while not last:
        last, at = bool(data[at] & 128), at + 4 + int.from_bytes(data[at + 1:at + 4], 'big')
    return data[at:]


@pytest.mark.parametrize('bits,rate', [(16, 44100), (24, 96000)])
def test_the_music_is_the_same_byte_by_byte(tmp_path, bits, rate):
    out = tmp_path / 'out.flac'
    convert(FIXTURES / f'dash{bits}.mp4', out)
    original, got = FLAC(FIXTURES / f'noise{bits}.flac').info, FLAC(out).info
    assert (got.bits_per_sample, got.sample_rate, got.total_samples) == (bits, rate, original.total_samples)
    assert frames(out) == frames(FIXTURES / f'noise{bits}.flac')


def test_missing_length_is_filled_in(tmp_path):
    data = bytearray((FIXTURES / 'dash16.mp4').read_bytes())
    at = data.index(b'dfLa') + 4 + 4 + 4 + 13  # box name, version, block header, up to the sample count
    data[at] &= 0xF0
    data[at + 1:at + 5] = bytes(4)
    (tmp_path / 'in.mp4').write_bytes(data)
    convert(tmp_path / 'in.mp4', tmp_path / 'out.flac')
    assert FLAC(tmp_path / 'out.flac').info.total_samples == FLAC(FIXTURES / 'noise16.flac').info.total_samples


@pytest.mark.parametrize('broken', ['aac', 'cut', 'scrambled'])
def test_anything_else_is_refused_and_leaves_nothing(tmp_path, broken):
    data = (FIXTURES / ('aac.mp4' if broken == 'aac' else 'dash16.mp4')).read_bytes()
    if broken == 'cut':
        data = data[:-5000]
    if broken == 'scrambled':
        at = data.index(b'mdat') + 4
        data = data[:at] + bytes(64) + data[at + 64:]
    (tmp_path / 'in.mp4').write_bytes(data)
    with pytest.raises(RuntimeError):
        convert(tmp_path / 'in.mp4', tmp_path / 'out.flac')
    assert not (tmp_path / 'out.flac').exists()
