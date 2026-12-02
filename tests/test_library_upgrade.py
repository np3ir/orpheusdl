"""Quality upgrades: a strictly better copy replaces the worse one, nothing else is touched."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from orpheus.audio_evidence import inspect_audio
from orpheus.isrc_library_index import IsrcLibraryIndex
from orpheus.library_dedup import register_completed
from utils import stage_publish as sp
from artist_best_quality import offers_upgrade
from tests.test_isrc_library import audio

ISRC = 'TEST00000001'
quiet = lambda *a, **k: None   # noqa: E731


@pytest.fixture
def lib(tmp_path, monkeypatch):
    settings = tmp_path / 'test-settings.json'
    settings.write_text('{"global":{"codecs":{"flac_only":true}}}', encoding='utf-8')
    monkeypatch.setattr('utils.audio_policy.SETTINGS_PATH', settings)
    root = tmp_path / 'library'
    root.mkdir()
    index = IsrcLibraryIndex(str(root), str(tmp_path / 'index'))
    yield root, index
    index.close()


def bits_of(path):
    return inspect_audio(str(path)).bits


def indexed(index):
    return sorted(Path(c.path).name for c in index.candidates(ISRC))


def test_better_copy_replaces_the_worse_file_in_place(lib, tmp_path):
    root, index = lib
    old = audio(root / 'A' / 'Art' / '01. Song.wav', bits=16)
    index.add(ISRC, old)
    stage = tmp_path / 'stage'
    audio(stage / 'A' / 'Art' / '01. Song.wav', bits=24)
    st = sp.publish_dir(str(stage), str(root), index, log=quiet, upgrade=True)
    assert st['upgraded'] == 1 and st['moved'] == 1
    assert bits_of(old) == 24
    assert sorted(p.name for p in (root / 'A' / 'Art').iterdir()) == ['01. Song.wav']   # no "(2)"
    assert indexed(index) == ['01. Song.wav']


def test_better_copy_in_another_folder_deletes_the_worse_one(lib, tmp_path):
    root, index = lib
    old = audio(root / 'A' / '(2019) Single' / '01. Song.wav', bits=16)
    index.add(ISRC, old)
    stage = tmp_path / 'stage'
    audio(stage / 'A' / '(2020) Album' / '05. Song.wav', bits=24)
    st = sp.publish_dir(str(stage), str(root), index, log=quiet, upgrade=True)
    assert st['upgraded'] == 1
    assert not Path(old).exists()
    new = root / 'A' / '(2020) Album' / '05. Song.wav'
    assert bits_of(new) == 24 and indexed(index) == ['05. Song.wav']


def test_equal_quality_is_dropped_and_the_library_is_untouched(lib, tmp_path):
    root, index = lib
    old = audio(root / 'A' / '01. Song.wav', bits=24)
    index.add(ISRC, old)
    stage = tmp_path / 'stage'
    audio(stage / 'B' / '01. Song.wav', bits=24)
    st = sp.publish_dir(str(stage), str(root), index, log=quiet, upgrade=True)
    assert st['skipped'] == 1 and st['upgraded'] == 0
    assert Path(old).exists() and not (root / 'B').exists()


def test_without_the_setting_a_better_copy_is_still_dropped(lib, tmp_path):
    root, index = lib
    old = audio(root / 'A' / '01. Song.wav', bits=16)
    index.add(ISRC, old)
    stage = tmp_path / 'stage'
    audio(stage / 'A' / '01. Song.wav', bits=24)
    st = sp.publish_dir(str(stage), str(root), index, log=quiet)
    assert st['skipped'] == 1 and bits_of(old) == 16


def test_a_different_recording_with_the_same_isrc_is_never_deleted(lib, tmp_path):
    root, index = lib
    radio = audio(root / 'A' / '01. Song (Radio Edit).wav', bits=16, duration=3)
    index.add(ISRC, radio)
    stage = tmp_path / 'stage'
    audio(stage / 'A' / '02. Song (Extended).wav', bits=24, duration=9)
    st = sp.publish_dir(str(stage), str(root), index, log=quiet, upgrade=True)
    assert st['moved'] == 1 and st['upgraded'] == 0
    assert Path(radio).exists() and len(indexed(index)) == 2


def test_direct_download_upgrade_keeps_the_plain_name(lib):
    root, index = lib
    old = audio(root / 'A' / '01. Song.wav', bits=16)
    index.add(ISRC, old)
    new = audio(root / 'A' / '01. Song (24bit-8000Hz).wav', bits=24)
    info = SimpleNamespace(tags=SimpleNamespace(isrc=ISRC))
    final = register_completed(index, info, new, upgrade=True)
    assert final == old and bits_of(old) == 24 and not Path(new).exists()
    assert indexed(index) == ['01. Song.wav']


def test_direct_download_that_is_not_better_is_removed(lib):
    root, index = lib
    old = audio(root / 'A' / '01. Song.wav', bits=24)
    index.add(ISRC, old)
    extra = audio(root / 'A' / '01. Song (24bit-8000Hz).wav', bits=24)
    info = SimpleNamespace(tags=SimpleNamespace(isrc=ISRC))
    register_completed(index, info, extra, upgrade=True)
    assert Path(old).exists() and not Path(extra).exists()
    assert indexed(index) == ['01. Song.wav']


def test_offers_upgrade_compares_the_catalog_quality():
    have16 = SimpleNamespace(rank=(1, 16, 44100, 0))
    have24 = SimpleNamespace(rank=(1, 24, 96000, 0))
    assert offers_upgrade(have16, ('id', 24, 96.0))
    assert offers_upgrade(have16, ('id', 16, 48.0))
    assert not offers_upgrade(have16, ('id', 16, 44.1))
    assert not offers_upgrade(have24, ('id', 24, 48.0))
    assert not offers_upgrade(have16, ('id', None, None))
