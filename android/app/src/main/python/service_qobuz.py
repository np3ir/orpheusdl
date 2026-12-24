"""Everything that is only true for Qobuz. The other service_*.py files offer the same names."""
import re
import threading

import bridge
from bridge import both, error_kind

TITLE = 'Qobuz'
KINDS = ('track', 'album', 'playlist', 'artist', 'label')
GONE = both('Qobuz ya no ofrece esta canción', 'Qobuz no longer offers this song')
_WORDS = {**{k: k for k in KINDS}, 'interpreter': 'artist'}
_PAGE = 500  # the most Qobuz returns at once
_module = None
_lock = threading.Lock()


def parse(host, parts, _query=''):
    """The (kind, id) of a link, or None when it is not one of ours."""
    if not (host == 'qobuz.com' or host.endswith('.qobuz.com')):
        return None
    kind = next((_WORDS[p] for p in parts[:-1] if p in _WORDS), None)
    if kind and (kind == 'album' and re.fullmatch(r'\w+', parts[-1]) or parts[-1].isdecimal()):
        return kind, parts[-1]
    return None


# The account

def module():
    """The OrpheusDL module, set to give up on a dead connection in seconds, not minutes."""
    global _module
    with _lock:  # the screen and the download worker may both get here first
        if _module is None:
            loaded = bridge.load('qobuz')
            bridge.give_up_soon(loaded.session.s)
            _module = loaded
        return _module


def has_session():
    return module().is_authenticated()


def check_session():
    """Ask Qobuz why something failed: 'network', 'auth', or 'ok' when neither is the cause."""
    import requests
    try:
        module().session.api_call('user/get', signed=True)
    except requests.RequestException:
        return 'network'
    except Exception as e:
        if re.search(r'"code":\s*401', str(e)) or 'authentication' in str(e).lower():
            return 'auth'
    return 'ok'


def sign_in(open_url, stopping=lambda: False):
    """Sign-in in the phone's browser. Waits up to 3 minutes for the browser.

    Returns '' when signed in, or the reason why not."""
    import modules.qobuz.interface as interface
    qobuz = module()
    session = qobuz.session
    # OrpheusDL takes any stored token as good, even an expired one.
    if qobuz.is_authenticated() and not session.validate_token():
        session.auth_token = None
        qobuz.module_controller.module_settings['auth_token'] = ''

    # It also only prints why a sign-in failed, so note the step that broke. The
    # error text can carry the one-time code: neither show it nor let it be printed.
    failures = []

    def watch(es, en, call):
        def watched(*args, **kwargs):
            try:
                return call(*args, **kwargs)
            except Exception as e:
                failures.append(both(f'{es}: {error_kind(e)}', f'{en}: {error_kind(e)}'))
                raise RuntimeError(failures[-1]) from None
        return watched

    originals = session.get_bundle_info, session.login_with_oauth_code
    session.get_bundle_info = watch('No se pudo leer la página de Qobuz', 'Could not read the Qobuz page', originals[0])
    session.login_with_oauth_code = watch('Qobuz no aceptó el ingreso', 'Qobuz did not accept the sign-in', originals[1])
    interface.open_url_in_browser = watch('No se pudo abrir el navegador', 'Could not open the browser', open_url)
    try:
        qobuz.ensure_can_download()  # returns True even when the sign-in failed
    finally:
        session.get_bundle_info, session.login_with_oauth_code = originals
    if failures:
        session.auth_token = None  # a half-finished sign-in leaves a useless token
        return failures[-1]
    if qobuz.is_authenticated():
        return ''
    return both('No llegó la respuesta del navegador', 'The browser did not answer')


def quality(asked):
    """What this service can give of the quality asked for."""
    return asked


def set_quality(wanted):
    from utils.models import QualityEnum
    module().quality_tier = QualityEnum[wanted.upper()]


# The catalogue. A row is an album or song as the service itself describes it.

def single(kind, media_id):
    """(title, artist, songs, seconds) of one track, album or playlist."""
    session = module().session
    if kind == 'track':
        data = session.get_track(media_id)
        return data['title'], (data.get('performer') or {}).get('name') or '', 1, data.get('duration') or 0
    if kind == 'album':
        data = session.get_album(media_id)
        title = data['title'].rstrip() + (f" ({data['version']})" if data.get('version') else '')
        return title, data['artist']['name'], data.get('tracks_count') or 0, data.get('duration') or 0
    data = session.get_playlist(media_id, limit=1)
    return (data['name'], '', (data.get('tracks') or {}).get('total') or data.get('tracks_count') or 0,
            data.get('duration') or 0)


def discography(kind, media_id):
    """(name, {album id: row}, received, promised). OrpheusDL reads only the first page; this reads them all."""
    found, offset, received = {}, 0, 0
    while True:
        data = module().session.api_call(f'{kind}/get', {
            f'{kind}_id': media_id, 'extra': 'albums', 'limit': str(_PAGE), 'offset': str(offset)}, signed=True)
        page = (data.get('albums') or {}).get('items') or []
        total = (data.get('albums') or {}).get('total') or 0
        for album in page:
            found.setdefault(str(album['id']), album)
        received += len(page)
        offset += len(page)
        if not page or offset >= total:
            return data['name'], found, received, total


def album_size(row):
    """(songs, seconds)"""
    return row.get('tracks_count') or 0, row.get('duration') or 0


def edition(row, wanted):
    """The AlbumInfo OrpheusDL compares editions with, without asking for each album."""
    from utils.models import AlbumInfo, QualityEnum
    qobuz = module()
    tier, qobuz.quality_tier = qobuz.quality_tier, QualityEnum[wanted.upper()]  # only labels the quality
    try:
        return qobuz._album_info_from_page({**row, 'tracks': {'items': []}})
    except (KeyError, TypeError, AttributeError):  # incomplete entry: keep it under its own name
        return AlbumInfo(name=row.get('title') or str(row['id']), artist=(row.get('artist') or {}).get('name') or '',
                         tracks=[], release_year=0)
    finally:
        qobuz.quality_tier = tier


def track_row(track_id):
    return module().session.get_track(track_id)


def song(row):
    album = row.get('album') or {}
    return {'id': str(row.get('id') or ''), 'title': row.get('title') or '', 'isrc': row.get('isrc') or '',
            'seconds': row.get('duration') or 0, 'album': album.get('title') or '',
            'album_artist': (album.get('artist') or {}).get('name') or '',
            'artist': (row.get('performer') or {}).get('name') or '',
            'album_id': str(album.get('id') or ''), 'artist_id': str((row.get('performer') or {}).get('id') or ''),
            'quality': _quality(row), 'sure': 'maximum_bit_depth' in row}


def _quality(row):
    """(bits, kHz)"""
    bits = row.get('maximum_bit_depth') or 16
    if bits <= 16 or not row.get('hires_streamable', True):
        return 16, 44.1
    return bits, row.get('maximum_sampling_rate') or 44.1


def withdrawn(row):
    return row.get('streamable') is False


def copies(isrc):
    """Songs of the catalogue that may be this same recording."""
    return [row for row in module().session.search('track', isrc, 30)['tracks']['items'] if row.get('streamable')]
