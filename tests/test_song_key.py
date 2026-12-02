"""Same song under another ISRC (re-release / other edition) is caught by the song key."""
from pathlib import Path

import pytest
from mutagen.id3 import TIT2, TPE1, TXXX
from mutagen.wave import WAVE

from orpheus.audio_evidence import inspect_audio, song_key
from orpheus.isrc_library_index import IsrcLibraryIndex
from utils import stage_publish as sp
from tests.test_isrc_library import audio

quiet = lambda *a, **k: None   # noqa: E731


def song(path, isrc, artist, title, advisory=None, **kw):
    p = audio(path, isrc=isrc, **kw)
    mf = WAVE(p)
    mf.tags.add(TPE1(encoding=3, text=[artist]))
    mf.tags.add(TIT2(encoding=3, text=[title]))
    if advisory is not None:
        mf.tags.add(TXXX(encoding=3, desc='ITUNESADVISORY', text=[advisory]))
    mf.save()
    return p


def test_explicit_and_clean_versions_are_both_kept(lib, tmp_path):
    root, index = lib
    old = song(root / 'B' / 'Bad Bunny' / '01-03. HOY COBRÉ (explicit).wav', 'ISRC00000001',
               'Bad Bunny', 'HOY COBRÉ', advisory='1')
    index.add('ISRC00000001', old)
    stage = tmp_path / 'stage'
    song(stage / 'B' / 'Bad Bunny' / '01-03. HOY COBRÉ.wav', 'ISRC00000002',
         'Bad Bunny', 'HOY COBRÉ', advisory='2', bits=24)
    st = sp.publish_dir(str(stage), str(root), index, log=quiet, upgrade=True)
    assert st['moved'] == 1 and st['upgraded'] == 0 and Path(old).exists()
    assert inspect_audio(old).key == 'bad bunny|hoy cobre|e'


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


@pytest.mark.parametrize('a, b', [
    (('Boy George', 'Life'), ('Boy George & Culture Club', 'Life')),
    (('Bad Bunny feat. Drake', 'MIA'), ('Bad Bunny', 'MIA (feat. Drake)')),
    (('Ñengo Flow', 'Explícita (Clean)'), ('ÑENGO FLOW', 'Explicita')),
    (('Ñengo Flow', 'Explícita (Explicit)'), ('Ñengo Flow', 'Explicita', True)),
    (('Alejandro Fernández ／ Sebastián Yatra', 'Contigo Siempre'), ('Alejandro Fernandez', 'Contigo Siempre')),
])
def test_same_song_same_key(a, b):
    assert song_key(*a) and song_key(*a) == song_key(*b)


@pytest.mark.parametrize('a, b', [
    (('Queen', 'Bohemian Rhapsody'), ('Queen', 'Bohemian Rhapsody (Live)')),
    (('Queen', 'Bohemian Rhapsody'), ('Queen', 'Bohemian Rhapsody (2011 Remaster)')),
    (('Queen', 'Bohemian Rhapsody'), ('Queen', 'Bohemian Rhapsody - Remastered 2011')),
    (('Bad Bunny', 'MIA'), ('Bad Bunny', 'MIA [Remix]')),
    (('Boy George', 'More Than Silence'), ('Boy George', 'More Than Silence (Rerecorded)')),
    (('A', 'Song'), ('A', 'Song - Radio Edit')),
    (('Daddy Yankee', 'Gasolina'), ('Daddy', 'Gasolina')),
    (('Bad Bunny', 'HOY COBRÉ', True), ('Bad Bunny', 'HOY COBRÉ', False)),
    (('Bad Bunny', 'HOY COBRÉ (Explicit)'), ('Bad Bunny', 'HOY COBRÉ (Clean)')),
])
def test_versions_stay_different(a, b):
    assert song_key(*a) != song_key(*b)


def test_missing_artist_or_title_gives_no_key():
    assert song_key('', 'Life') == '' and song_key('Boy George', '') == ''


def test_other_isrc_same_song_is_dropped_at_delivery(lib, tmp_path):
    root, index = lib
    old = song(root / 'B' / 'Boy George' / '(2018) Life' / '01-11. Life.wav', 'GB5KW1802096', 'Boy George', 'Life')
    index.add('GB5KW1802096', old)
    stage = tmp_path / 'stage'
    song(stage / 'B' / 'Boy George' / '(2018) Life' / '01-11. Life.wav', 'GB5KW1802060',
         'Boy George & Culture Club', 'Life')
    st = sp.publish_dir(str(stage), str(root), index, log=quiet)
    assert st['skipped'] == 1 and st['moved'] == 0
    assert sorted(p.name for p in Path(old).parent.iterdir()) == ['01-11. Life.wav']   # no "(2)"


def test_other_isrc_better_copy_replaces_the_worse_one(lib, tmp_path):
    root, index = lib
    old = song(root / 'B' / 'Boy George' / '(2018) Life' / '01-11. Life.wav', 'GB5KW1802060',
               'Boy George', 'Life', bits=16)
    index.add('GB5KW1802060', old)
    stage = tmp_path / 'stage'
    song(stage / 'B' / 'Boy George' / '(2018) Life [Deluxe]' / '01-11. Life.wav', 'GB5KW1802096',
         'Boy George', 'Life', bits=24)
    st = sp.publish_dir(str(stage), str(root), index, log=quiet, upgrade=True)
    assert st['upgraded'] == 1 and not Path(old).exists()
    assert [c.isrc for c in index.candidates('GB5KW1802096')] == ['GB5KW1802096']


def test_other_isrc_with_another_duration_is_kept(lib, tmp_path):
    root, index = lib
    old = song(root / 'A' / '01. Song.wav', 'ISRC00000001', 'A', 'Song', duration=3)
    index.add('ISRC00000001', old)
    stage = tmp_path / 'stage'
    song(stage / 'A' / '02. Song.wav', 'ISRC00000002', 'A', 'Song', duration=9)
    st = sp.publish_dir(str(stage), str(root), index, log=quiet, upgrade=True)
    assert st['moved'] == 1 and Path(old).exists()


def test_index_stores_and_finds_by_key(lib):
    root, index = lib
    p = song(root / 'A' / '01. Song.wav', 'ISRC00000001', 'A feat. B', 'Song (feat. B)')
    index.add('ISRC00000001', p)
    key = inspect_audio(p).key
    assert key == 'a|song'
    assert [c.path for c in index.candidates('OTHER0000001', key)] == [p]
    assert index.candidates('OTHER0000001') == []


def test_live_takes_are_not_matched_by_title(lib, tmp_path):
    root, index = lib
    old = song(root / 'P' / 'Pearl Jam' / '(2000) 2000.10.21 - Phoenix, Arizona (Live)' / '01-01. Corduroy.wav',
               'ISRC00000001', 'Pearl Jam', 'Corduroy')
    index.add('ISRC00000001', old)
    stage = tmp_path / 'stage'
    song(stage / 'P' / 'Pearl Jam' / '(2000) 2000.11.05 - Seattle, Washington (Live)' / '01-01. Corduroy.wav',
         'ISRC00000002', 'Pearl Jam', 'Corduroy')
    st = sp.publish_dir(str(stage), str(root), index, log=quiet, upgrade=True)
    assert st['moved'] == 1 and Path(old).exists()


def test_studio_song_is_not_matched_with_its_acoustic_version(lib, tmp_path):
    root, index = lib
    old = song(root / '#' / '3030' / '(2016) Acústico 3030' / '01-01. Song.wav', 'ISRC00000001', '3030', 'Song')
    index.add('ISRC00000001', old)
    stage = tmp_path / 'stage'
    song(stage / '#' / '3030' / '(2015) Entre a Carne e a Alma' / '01-01. Song.wav', 'ISRC00000002', '3030', 'Song')
    st = sp.publish_dir(str(stage), str(root), index, log=quiet)
    assert st['moved'] == 1
