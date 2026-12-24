"""Everything that is only true for Deezer. The same names as service_qobuz.py."""
import threading

import bridge
from bridge import both, error_kind

TITLE = 'Deezer'
KINDS = ('track', 'album', 'playlist', 'artist')
GONE = both('Deezer no la tiene en FLAC', 'Deezer does not have it in FLAC')
_SECONDS = 240  # an artist's list says how many songs an album has, not how long they are
_PAGE = 500
_module = None
_lock = threading.Lock()


def parse(host, parts, _query=''):
    if host not in ('deezer.com', 'www.deezer.com'):
        return None
    if len(parts) > 2 and len(parts[0]) == 2:  # the language
        parts = parts[1:]
    if len(parts) >= 2 and parts[0] in KINDS and parts[1].isdecimal():
        return parts[0], parts[1]
    return None


# The account

def has_session():
    return bool(bridge.stored('deezer', 'arl'))


def module():
    """The OrpheusDL module, signed in."""
    global _module
    import requests
    with _lock:
        if _module is None:
            if not has_session():
                raise bridge.NotReady('auth')
            try:
                # Loading the module signs in, and it insists for minutes without a network.
                requests.head('https://www.deezer.com/', timeout=15)
                loaded = bridge.load('deezer')
            except Exception as e:
                raise bridge.NotReady('auth' if 'Invalid arl' in str(e) else 'network') from None
            if 'FLAC' not in loaded.session.available_formats:
                bridge.unload('deezer')
                raise bridge.NotReady('auth')
            bridge.give_up_soon(loaded.session.s)
            _renew_page_token(loaded.session)
            _module = loaded
        return _module


def _renew_page_token(client):
    """The token of the page expires after some hours, and the module does not ask for another."""
    from modules.deezer.dzapi import APIError
    call = client._api_call

    def renewing(method, payload={}):
        try:
            return call(method, payload)
        except APIError as e:
            if e.type != 'VALID_TOKEN_REQUIRED':
                raise
            call('deezer.getUserData')
            return call(method, payload)
    client._api_call = renewing


def _forget():
    global _module
    with _lock:
        _module = None
        bridge.unload('deezer')


def check_session():
    try:
        if module().session._api_call('deezer.getUserData')['USER']['USER_ID']:
            return 'ok'
    except bridge.NotReady as e:
        return e.why
    except Exception:
        return 'network'
    _forget()
    return 'auth'


def sign_in(arl):
    """Take the session of Deezer's own page. '' or the reason why not, never with the session in it."""
    import requests
    bridge.orpheus()
    from modules.deezer.dzapi import DeezerAPI

    class Refused(Exception):
        pass

    client = DeezerAPI(Refused, '', '', '')
    bridge.give_up_soon(client.s)
    try:
        client.login_via_arl(arl)
    except Refused:
        return both('Deezer no aceptó el ingreso', 'Deezer did not accept the sign-in')
    except requests.RequestException:
        return both('No hay conexión con Deezer', 'No connection to Deezer')
    except Exception as e:
        return both(f'Deezer no aceptó el ingreso ({error_kind(e)})', f'Deezer did not accept the sign-in ({error_kind(e)})')
    if 'FLAC' not in client.available_formats:
        return both('Tu cuenta de Deezer no incluye FLAC', 'Your Deezer account does not include FLAC')
    bridge.store('deezer', 'arl', arl)
    _forget()
    return ''


def quality(_asked):
    return 'lossless'  # Deezer has nothing better


def set_quality(_wanted):
    """OrpheusDL passes the quality along with each song."""


# The catalogue. Album and playlist rows are flat; a song's own page keeps them under DATA.

def _data(row):
    data = row.get('DATA') or row
    return data.get('FALLBACK') or data  # the module takes this one too


def single(kind, media_id):
    client = module().session
    if kind == 'track':
        found = song(client.get_track(media_id))
        return found['title'], found['artist'], 1, found['seconds']
    if kind == 'album':
        data = client.get_album(media_id)['DATA']
        return _title(data, 'ALB_TITLE'), data['ART_NAME'], _number(data.get('NUMBER_TRACK')), _number(data.get('DURATION'))
    data = client.get_playlist(media_id, 1, 0)['DATA']
    return data['TITLE'], '', _number(data.get('NB_SONG')), _number(data.get('DURATION'))


def discography(kind, media_id):
    client = module().session
    found, received = {}, 0
    while True:
        page = client._api_call('album.getDiscography', {
            'art_id': media_id, 'start': received, 'nb': _PAGE, 'filter_role_id': [0], 'nb_songs': 0,
            'array_default': ['ALB_ID', 'ALB_TITLE', 'VERSION', 'ART_NAME', 'NUMBER_TRACK', 'PHYSICAL_RELEASE_DATE',
                              'ORIGINAL_RELEASE_DATE', 'EXPLICIT_ALBUM_CONTENT', 'EXPLICIT_LYRICS']})
        rows, total = page.get('data') or [], _number(page.get('total'))
        for row in rows:
            found.setdefault(str(row['ALB_ID']), row)
        received += len(rows)
        if not rows or received >= total:
            return client.get_artist_name(media_id), found, received, total


def album_size(row):
    songs = _number(row.get('NUMBER_TRACK'))
    return songs, songs * _SECONDS


def edition(row, _wanted):
    from utils.models import AlbumInfo
    explicit = (row.get('EXPLICIT_ALBUM_CONTENT') or {}).get('EXPLICIT_LYRICS_STATUS') in (1, 4) or row.get('EXPLICIT_LYRICS') == '1'
    year = (row.get('ORIGINAL_RELEASE_DATE') or row.get('PHYSICAL_RELEASE_DATE') or '')[:4]
    return AlbumInfo(name=_title(row, 'ALB_TITLE'), artist=row.get('ART_NAME') or '', tracks=[], explicit=explicit,
                     release_year=_number(year), quality='FLAC')


def track_row(track_id):
    return module().session.get_track(track_id)


def song(row):
    data = _data(row)
    return {'id': str(data.get('SNG_ID') or ''), 'title': _title(data, 'SNG_TITLE'), 'isrc': data.get('ISRC') or '',
            'seconds': _number(data.get('DURATION')), 'album': data.get('ALB_TITLE') or '',
            'album_artist': data.get('ART_NAME') or '', 'artist': data.get('ART_NAME') or '', 'quality': (16, 44.1),
            'album_id': str(data.get('ALB_ID') or ''), 'artist_id': str(data.get('ART_ID') or '')}


def withdrawn(row):
    """Not in FLAC. Only a song's own page is trusted: a list may leave the size out."""
    if not row or _number(_data(row).get('FILESIZE_FLAC')):
        return False
    if 'DATA' in row:
        return True
    number = str(row.get('SNG_ID') or '')
    if number.startswith('-'):  # an MP3 some user uploaded
        return True
    return withdrawn(track_row(number)) if number else False


def copies(isrc):
    client = module().session
    try:
        row = client.get_track(client.get_track_data_by_isrc(isrc)['SNG_ID'])
    except client.exception as e:
        if 'DataException' in str(e):  # nothing with that ISRC
            return []
        raise
    return [] if withdrawn(row) else [row]


def _title(data, key):
    version = (data.get('VERSION') or '').strip()
    return (data.get(key) or '').strip() + (f' {version}' if version else '')


def _number(value):
    return int(value) if str(value or '').isdecimal() else 0
