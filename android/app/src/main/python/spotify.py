"""Reads Spotify's public page: links and lists, never audio and never an account.

Not a service_<name>.py: nothing is downloaded from here. matching.py finds the same songs elsewhere.
"""
import logging
import re

import bridge
from bridge import both

_KINDS = ('track', 'album', 'playlist', 'artist')
_ID = r'[A-Za-z0-9]{22}'
_PAGE = 1000
_client = None


def parse(host, parts):
    if host != 'open.spotify.com':
        return None
    kind, media_id = ([None, None] + parts)[-2:]
    return (kind, media_id) if kind in _KINDS and re.fullmatch(_ID, media_id) else None


def parse_uri(text):
    """spotify:track:<id>, as its desktop app copies it."""
    found = re.search(rf'\bspotify:({"|".join(_KINDS)}):({_ID})\b', text)
    return found.groups() if found else None


def read(kind, media_id):
    """What the page lists. `listed` and `total` differ when Spotify cut the list short;
    `unreadable` are podcasts, files of the owner's computer and songs that no longer exist."""
    import requests
    from utils.spotify_embed_api import SpotifyEmbedError
    try:
        return {'kind': kind, 'id': media_id, 'artist': '', 'unreadable': 0, 'listed': 1, 'total': 1,
                **globals()[f'_{kind}'](media_id)}
    except (SpotifyEmbedError, requests.RequestException) as e:
        cause = e if isinstance(e, requests.RequestException) else e.__context__
        code = getattr(getattr(cause, 'response', None), 'status_code', None)
        if code == 429:
            raise ValueError(both('Spotify pide esperar unos minutos', 'Spotify asks to wait a few minutes')) from None
        if code or not isinstance(cause, requests.RequestException):
            raise _changed(code or type(e).__name__) from None
        raise ValueError(both('No hay conexión con Spotify', 'No connection to Spotify')) from None
    except (KeyError, TypeError, AttributeError, IndexError) as e:
        raise _changed(type(e).__name__) from None


def _changed(why):
    return ValueError(both(f'Spotify cambió su página y no la pude leer ({why}). Hace falta actualizar elvigilante.',
                           f'Spotify changed its page and it could not be read ({why}). elvigilante needs an update.'))


def _ask(operation, root, uri, **variables):
    global _client
    if _client is None:
        from utils.spotify_embed_api import SpotifyEmbedClient
        silent = logging.getLogger('spotify')
        silent.disabled = True  # it writes part of its token
        _client = SpotifyEmbedClient(silent)
    # The client's own get_playlist_metadata stops quietly when a page comes short.
    data = _client._graphql_query(operation, {'uri': f'spotify:{uri}', **variables})['data'][root]
    if not data or data.get('__typename') in ('NotFound', 'GenericError'):
        raise ValueError(both('Spotify no muestra este enlace: no existe o es privado',
                              'Spotify does not show this link: it does not exist or it is private'))
    return data


def _pages(operation, root, uri, field, **variables):
    """(first page, all the items, how many Spotify promised)"""
    first, items = None, []
    while True:
        data = _ask(operation, root, uri, offset=len(items), limit=_PAGE, **variables)
        first = first or data
        page, total = data[field]['items'], data[field]['totalCount']
        items += page
        if not page or len(items) >= total:
            return first, items, total


def _song(row, position, album=''):
    artists = (row.get('artists') or {}).get('items')
    if 'firstArtist' in row and artists is None:
        artists = row['firstArtist']['items'] + row['otherArtists']['items']
    if not artists:
        raise KeyError('artists')
    return {'id': row['uri'].split(':')[-1], 'title': row['name'], 'artists': [a['profile']['name'] for a in artists],
            'album': (row.get('albumOfTrack') or {}).get('name') or album,
            'seconds': (row.get('trackDuration') or row.get('duration'))['totalMilliseconds'] / 1000,
            'explicit': (row.get('contentRating') or {}).get('label') == 'EXPLICIT', 'position': position}


def _track(media_id):
    song = _song(_ask('getTrack', 'trackUnion', f'track:{media_id}'), 1)
    return {'title': song['title'], 'artist': song['artists'][0], 'songs': [song]}


def _album(media_id):
    data, items, total = _pages('getAlbum', 'albumUnion', f'album:{media_id}', 'tracksV2', locale='')
    return {'title': data['name'], 'artist': data['artists']['items'][0]['profile']['name'], 'listed': len(items), 'total': total,
            'songs': [_song(item['track'], n, data['name']) for n, item in enumerate(items, 1)]}


def _playlist(media_id):
    data, items, total = _pages('fetchPlaylist', 'playlistV2', f'playlist:{media_id}', 'content', enableWatchFeedEntrypoint=False)
    songs, odd = [], None
    for n, item in enumerate(items, 1):
        row = (item.get('itemV2') or {}).get('data') or {}
        if row.get('__typename') == 'Track':
            try:
                songs.append(_song(row, n))
            except (KeyError, TypeError, AttributeError) as e:  # one odd entry does not spoil the list
                odd = e
    if odd and not songs:
        raise odd
    return {'title': data['name'], 'songs': songs, 'unreadable': len(items) - len(songs), 'listed': len(items), 'total': total}


def _artist(media_id):
    """Only the songs of theirs that tell who they are: the albums come from the other service."""
    data = _ask('queryArtistOverview', 'artistUnion', f'artist:{media_id}', locale='')
    rows = [item['track'] for item in data['discography']['topTracks']['items']]
    own = [row for row in rows if row['artists']['items'][0]['uri'] == f'spotify:artist:{media_id}']
    return {'title': data['profile']['name'], 'artist': data['profile']['name'],
            'songs': [_song(row, n) for n, row in enumerate(own, 1)]}
