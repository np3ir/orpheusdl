"""Apple's ALAC must become a FLAC with exactly the same music. ffmpeg says what the music is."""
import shutil
import subprocess

import pytest
from mutagen.flac import FLAC

import alac

pytestmark = pytest.mark.skipif(not shutil.which('ffmpeg'), reason='needs ffmpeg')


def ffmpeg(*args):
    return subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', *map(str, args)], check=True, capture_output=True).stdout


def music(path):
    """The samples of a file, as ffmpeg reads them."""
    return ffmpeg('-i', path, '-map', '0:a:0', '-f', 's32le', '-c:a', 'pcm_s32le', '-')


def make(path, bits=16, rate=44100, channels=2, seconds=2.37, source=None):
    source = source or f'anoisesrc=r={rate}:a=0.7:d={seconds}:seed=3[a];sine=f=997:r={rate}:d={seconds}[b];[a][b]amerge'
    ffmpeg('-f', 'lavfi', '-i', source, '-ac', channels, '-sample_fmt', {16: 's16p', 24: 's32p'}[bits], '-c:a', 'alac', path)
    return path


@pytest.mark.parametrize('bits', (16, 24))
@pytest.mark.parametrize('rate', (44100, 48000, 88200, 96000, 176400, 192000))
def test_the_same_samples(tmp_path, bits, rate):
    source, target = make(tmp_path / 'a.m4a', bits, rate), tmp_path / 'a.flac'
    alac.to_flac(str(source), str(target))
    info = FLAC(target).info
    assert (info.bits_per_sample, info.sample_rate, info.channels) == (bits, rate, 2)
    wanted = music(source)
    assert len(wanted) > 100_000 and music(target) == wanted
    assert info.total_samples * 8 == len(wanted)
    assert info.md5_signature  # what players and the PC tools check


@pytest.mark.parametrize('source', ('anullsrc=r=44100:d=3', 'sine=f=440:r=44100:d=3'))
@pytest.mark.parametrize('channels', (1, 2))
def test_silence_and_one_channel(tmp_path, source, channels):
    m4a, target = make(tmp_path / 'a.m4a', source=source, channels=channels), tmp_path / 'a.flac'
    alac.to_flac(str(m4a), str(target))
    assert FLAC(target).info.channels == channels
    assert music(target) == music(m4a)


@pytest.mark.parametrize('keep', (0.3, 0.7, 0.98))
@pytest.mark.parametrize('first', (True, False))
def test_a_cut_file_leaves_nothing(tmp_path, keep, first):
    source, target = make(tmp_path / 'a.m4a'), tmp_path / 'a.flac'
    if first:  # the description before the music, as gamdl leaves it
        ffmpeg('-i', source, '-c', 'copy', '-movflags', '+faststart', tmp_path / 'b.m4a')
        source = tmp_path / 'b.m4a'
    data = source.read_bytes()
    source.write_bytes(data[:int(len(data) * keep)])
    with pytest.raises(RuntimeError):
        alac.to_flac(str(source), str(target))
    assert not target.exists()


def test_damaged_music_is_not_delivered(tmp_path):
    source, target = make(tmp_path / 'a.m4a'), tmp_path / 'a.flac'
    data = bytearray(source.read_bytes())
    middle = len(data) // 2
    data[middle:middle + 60_000] = b'\xff' * 60_000
    source.write_bytes(data)
    with pytest.raises(RuntimeError):
        alac.to_flac(str(source), str(target))
    assert not target.exists()


def test_something_else_is_refused(tmp_path):
    source, target = tmp_path / 'a.m4a', tmp_path / 'a.flac'
    ffmpeg('-f', 'lavfi', '-i', 'sine=d=1', '-c:a', 'aac', source)
    with pytest.raises(RuntimeError):
        alac.to_flac(str(source), str(target))
    with pytest.raises(RuntimeError):
        alac.to_flac(str(tmp_path / 'none.m4a'), str(target))
    assert not target.exists()
