"""Deliveries go into the artist/album folders the library already has."""
import json
from pathlib import Path

import pytest

from orpheus.audio_evidence import inspect_audio
from orpheus.isrc_library_index import IsrcLibraryIndex
from utils import stage_publish as sp
from utils.folder_match import FolderResolver, album_norm, load_aliases
from tests.test_song_key import song

quiet = lambda *a, **k: None   # noqa: E731


@pytest.fixture
def lib(tmp_path, monkeypatch):
    settings = tmp_path / 'test-settings.json'
    settings.write_text('{"global":{"codecs":{"flac_only":true}}}', encoding='utf-8')
    monkeypatch.setattr('utils.audio_policy.SETTINGS_PATH', settings)
    root = tmp_path / 'library'
    root.mkdir()
    index = IsrcLibraryIndex(str(root), str(tmp_path / 'index'))
    yield root, index, tmp_path
    index.close()


def test_album_norm():
    assert album_norm('(2024) LAST OF A DYING BREED') == album_norm('(2025) Last of a Dying Breed')
    assert album_norm('(2011) Inténtalo') == album_norm('(2011) Inténtalo (Deluxe Edition)')
    assert album_norm("(1999) Salsa Pa' Vacilar") == album_norm('(1999) Salsa Pa´Vacilar')
    assert album_norm('(1987) Move Somethin\'') != album_norm('(1987) Move Somethin\' (clean)')
    assert album_norm('(2015) Void Dance') != album_norm('(2015) Void Dance (Remastered)')
    assert album_norm('(2010) Hits') != album_norm('(2012) Hits (Live)')


def two_songs(folder, isrcs, artist='DEZY'):
    return [song(folder / f'01-0{i}. Song {i}.wav', isrc, artist, f'Song {i}') for i, isrc in enumerate(isrcs, 1)]


def test_same_album_other_year_goes_into_the_existing_folder(lib):
    root, index, tmp = lib
    for p in two_songs(root / 'D' / 'DEZY' / '(2024) LAST OF A DYING BREED', ['ISRC00000001', 'ISRC00000002']):
        index.add(inspect_audio(p).isrc, p)
    stage = tmp / 'stage'
    song(stage / 'D' / 'DEZY' / '(2025) Last of a Dying Breed' / '01-01. Song 1.wav', 'ISRC00000009', 'DEZY', 'Song 1')
    song(stage / 'D' / 'DEZY' / '(2025) Last of a Dying Breed' / '01-02. Song 2.wav', 'ISRC00000008', 'DEZY', 'Song 2')
    song(stage / 'D' / 'DEZY' / '(2025) Last of a Dying Breed' / '01-03. Song 3.wav', 'ISRC00000003', 'DEZY', 'Song 3')
    resolver = FolderResolver(str(root), index, {}, quiet)
    st = sp.publish_dir(str(stage), str(root), index, log=quiet, resolver=resolver)
    assert st['skipped'] == 2 and st['moved'] == 1          # Songs 1-2 already there, Song 3 joins them
    assert not (root / 'D' / 'DEZY' / '(2025) Last of a Dying Breed').exists()
    assert (root / 'D' / 'DEZY' / '(2024) LAST OF A DYING BREED' / '01-03. Song 3.wav').exists()


def test_same_name_without_shared_songs_gets_its_own_folder(lib):
    root, index, tmp = lib
    p = song(root / 'A' / 'Artist' / '(1990) Greatest Hits' / '01-01. Old.wav', 'ISRC00000001', 'Artist', 'Old')
    index.add('ISRC00000001', p)
    stage = tmp / 'stage'
    song(stage / 'A' / 'Artist' / '(2010) Greatest Hits' / '01-01. New.wav', 'ISRC00000002', 'Artist', 'New')
    st = sp.publish_dir(str(stage), str(root), index, log=quiet, resolver=FolderResolver(str(root), index, {}, quiet))
    assert st['moved'] == 1 and (root / 'A' / 'Artist' / '(2010) Greatest Hits' / '01-01. New.wav').exists()


def test_artist_alias_from_the_nightly_job(lib):
    root, index, tmp = lib
    (tmp / 'cfg').mkdir()
    (tmp / 'cfg' / 'folder_aliases.json').write_text(
        json.dumps({'artists': {'J\Javier Solís': 'J\Javier Solis'}}), encoding='utf-8')
    (root / 'J' / 'Javier Solis').mkdir(parents=True)
    stage = tmp / 'stage'
    song(stage / 'J' / 'Javier Solís' / '(1960) Album' / '01-01. Song.wav', 'ISRC00000001', 'Javier Solís', 'Song')
    resolver = FolderResolver(str(root), index, load_aliases(str(tmp / 'cfg')), quiet)
    sp.publish_dir(str(stage), str(root), index, log=quiet, resolver=resolver)
    assert (root / 'J' / 'Javier Solis' / '(1960) Album' / '01-01. Song.wav').exists()
    assert not (root / 'J' / 'Javier Solís').exists()
