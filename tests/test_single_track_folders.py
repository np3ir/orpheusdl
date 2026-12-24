"""Folders of a song downloaded on its own (what abq does), when a detail is missing or has a slash."""
import os

import pytest

from orpheus.music_downloader import Downloader
from utils.models import CodecEnum, DownloadTypeEnum, Tags, TrackInfo


def location(tmp_path, template, genres, discs=1):
    d = Downloader.__new__(Downloader)
    d.path, d.download_mode = str(tmp_path), DownloadTypeEnum.track
    d.global_settings = {'formatting': {'single_full_path_format': template, 'enable_zfill': True}, 'general': {}}
    d.print = lambda *a, **k: None
    d.service_name = 'qobuz'
    d._platform_folder_name = lambda: ''
    track = TrackInfo(name='Song', album='Album', album_id='1', artists=['Artist'], cover_url='', codec=CodecEnum.FLAC,
                      release_year=2000, tags=Tags(album_artist='Artist', track_number=1, total_tracks=2, disc_number=2, total_discs=discs, genres=genres))
    return os.path.relpath(d._create_track_location(str(tmp_path), track), tmp_path).replace(os.sep, '/')


@pytest.mark.parametrize('template, genres, expected', [
    ('{genre}/{name}', ['Rock', 'Pop'], 'Rock/Song.flac'),
    ('{genre}/{name}', ['Hip-Hop/Rap'], None),                       # one folder, whatever the slash becomes
    ('{genre}/{name}', [], 'Song.flac'),                             # never the root of the disk
    ('{genre}/{album_artist}/{name}', [], 'Artist/Song.flac'),
    ('{name}', [], 'Song.flac'),
])
def test_missing_or_slashed_genre(tmp_path, template, genres, expected):
    got = location(tmp_path, template, genres)
    assert got == expected if expected else (got.count('/') == 1 and got.startswith('Hip-Hop') and got.endswith('/Song.flac'))


def test_disc_folder_only_with_several_discs(tmp_path):
    template = '{album}/{cd}/{name}'
    assert location(tmp_path, template, [], discs=1) == 'Album/Song.flac'
    assert location(tmp_path, template, [], discs=2) == 'Album/CD 2/Song.flac'
