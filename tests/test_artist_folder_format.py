"""Artist (discography) downloads file albums where the album format does:
"{artist_initials}/{album_artist}/..." -> "<base>/M/Music Room 29/", like abq."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from orpheus.music_downloader import Downloader


def _dl(album_format, base='Z:/'):
    dl = object.__new__(Downloader)
    dl.path = base
    dl.service_name = None
    dl.global_settings = {'general': {'create_platform_folder': False},
                          'formatting': {'album_format': album_format}}
    return dl


def _norm(p):
    return os.path.normpath(p)


@pytest.mark.parametrize('artist, expected', [
    ('Music Room 29', 'Z:/M/Music Room 29'),
    ('Ángela Carrasco', 'Z:/A/Ángela Carrasco'),
    ('2Pac', 'Z:/#/2Pac'),
])
def test_artist_folder_follows_album_format_initials(artist, expected):
    dl = _dl('{artist_initials}/{album_artist}/({release_year}) {name}')
    assert _norm(dl._artist_container_path(artist)) == _norm(expected)


def test_artist_folder_without_artist_in_album_format_is_plain():
    dl = _dl('{name}')
    assert _norm(dl._artist_container_path('Heart')) == _norm('Z:/Heart')


def test_artist_folder_plain_album_artist_format():
    dl = _dl('{album_artist}/{name}')
    assert _norm(dl._artist_container_path('Heart')) == _norm('Z:/Heart')


@pytest.mark.parametrize('flac_only, expected', [(True, 'FLAC'), (False, 'AAC')])
def test_apple_album_without_lossless_badge_label(monkeypatch, flac_only, expected):
    """Apple albums whose catalog row has no lossless badge: with FLAC only the files
    are FLAC (ALAC -> FLAC), so the folder label must not say AAC (Karina "Renacer")."""
    import orpheus.music_downloader as md
    from utils.models import AlbumInfo
    monkeypatch.setattr(md, 'flac_only', lambda: flac_only)
    dl = _dl('{artist_initials}/{album_artist}/({release_year}) {name}')
    dl.service_name = 'applemusic'
    dl.global_settings['general']['download_quality'] = 'lossless'
    album = AlbumInfo(name='Renacer', artist='Karina', tracks=[], release_year=1996, quality='')
    assert dl._resolve_album_quality_source(album) == expected
