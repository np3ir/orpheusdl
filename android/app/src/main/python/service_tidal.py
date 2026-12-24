"""Everything that is only true for TIDAL. The same names as service_qobuz.py."""
import re
import threading
import time
from types import SimpleNamespace

import bridge
from bridge import both, error_kind

TITLE = 'TIDAL'
KINDS = ('track', 'album', 'playlist', 'artist')
GONE = both('TIDAL ya no ofrece esta canción', 'TIDAL no longer offers this song')
_SESSIONS = ('TV', 'MOBILE_DEFAULT', 'MOBILE_ATMOS')  # one sign-in serves the three
_PLANS = ('HIFI', 'PREMIUM', 'TIDAL_PLUS')
_WAIT = 300  # seconds the owner has to approve the sign-in
_module = None
_lock = threading.Lock()


def parse(host, parts, _query=''):
    if host not in ('tidal.com', 'www.tidal.com', 'listen.tidal.com'):
        return None
    # An album link may go on with one of its songs: the last pair is what was shared.
    for kind, media_id in reversed(list(zip(parts, parts[1:]))):
        if kind in KINDS and re.fullmatch(r'[0-9a-fA-F-]{36}' if kind == 'playlist' else r'\d+', media_id):
            return kind, media_id
    return None


# The account

class _Requests:
    """The module asks for its sign-in without a time limit, and a dead connection would hang the queue."""
    def __getattr__(self, name):
        import requests
        return getattr(requests, name)

    def get(self, *args, **kwargs):
        import requests
        return requests.get(*args, **{'timeout': 20, **kwargs})

    def post(self, *args, **kwargs):
        import requests
        return requests.post(*args, **{'timeout': 20, **kwargs})


def _api():
    bridge.orpheus()
    import modules.tidal.tidal_api as api
    api.requests = _Requests()
    return api


def _session(name):
    """An empty session of the module, with its own keys."""
    _api()
    from modules.tidal.interface import ModuleInterface
    return ModuleInterface.init_session(SimpleNamespace(settings={}), name)


def has_session():
    return bool(bridge.stored('tidal', 'sessions'))


def module():
    """The OrpheusDL module. It falls back to a guest account by itself; that one is never used."""
    global _module
    with _lock:
        if _module is None:
            if not has_session():
                raise bridge.NotReady('auth')
            _api()
            try:
                loaded = bridge.load('tidal')
            except (Exception, SystemExit):
                loaded = None
            if loaded is None or loaded._is_guest_only():
                bridge.unload('tidal')
                raise bridge.NotReady(_why_not())
            loaded.session.get_playlist_items = lambda playlist: _playlist_items(loaded.session, playlist)
            _module = loaded
        return _module


def _playlist_items(client, playlist):
    """The module's own one never ends when TIDAL gives fewer songs than it promises."""
    result = None
    while True:
        page = client._get(f'playlists/{playlist}/items', {'offset': len(result['items']) if result else 0, 'limit': 100})
        if result is None:
            result = page
        else:
            result['items'] += page['items']
        if not page['items'] or len(result['items']) >= result['totalNumberOfItems']:
            return result


def _forget():
    global _module
    with _lock:
        _module = None
        bridge.unload('tidal')


def _why_not():
    """The module does not say why it refused the stored session."""
    import requests
    session = _session('TV')
    session.set_storage(bridge.stored('tidal', 'sessions')['TV'])
    try:
        answer = _Requests().post(session.TIDAL_AUTH_BASE + 'oauth2/token', data={
            'refresh_token': session.refresh_token, 'client_id': session.client_id,
            'client_secret': session.client_secret, 'grant_type': 'refresh_token'})
        if answer.status_code in (400, 401, 403):
            return 'auth'
        if answer.status_code == 200:
            session.access_token = answer.json()['access_token']
            if not _has_plan(session):
                return 'auth'
    except (requests.RequestException, ValueError, KeyError):
        pass
    except Exception as e:
        if type(e).__name__ != 'TidalAuthError':
            raise
    return 'network'


def _has_plan(session):
    plan = str(session.get_subscription()).upper()
    return any(word in plan for word in _PLANS)


def check_session():
    """'network', 'auth', 'ok', or 'busy' after too many requests."""
    api = _api()
    if api._tidal_429_guard.tripped():
        api._tidal_429_guard._count = 0  # or it would refuse everything until the app restarts
        return 'busy'
    try:
        client = module().session
        tv = client.sessions['TV']
        client._get(f'users/{tv.user_id}/subscription', session_override=tv)
    except bridge.NotReady as e:
        return e.why
    except api.TidalRequestError as e:
        if e.payload.get('status') in (401, 403):
            _forget()
            return 'auth'
        return 'network'
    except Exception:
        return 'network'
    return 'ok'


def sign_in(open_url, stopping=lambda: False):
    """Sign-in as a TV: the owner approves a link in the browser. '' or the reason why not."""
    import requests
    tv = _session('TV')
    try:
        keys = {'client_id': tv.client_id, 'scope': 'r_usr w_usr'}
        answer = _Requests().post(tv.TIDAL_AUTH_BASE + 'oauth2/device_authorization', data=keys)
        if answer.status_code != 200:
            return both(f'TIDAL no inició el ingreso ({answer.status_code})',
                        f'TIDAL did not start the sign-in ({answer.status_code})')
        device = answer.json()
        open_url('https://link.tidal.com/' + device['userCode'])
        token = _wait_for_approval(tv, {
            **keys, 'device_code': device['deviceCode'], 'client_secret': tv.client_secret,
            'grant_type': 'urn:ietf:params:oauth:grant-type:device_code'},
            max(int(device.get('interval') or 0), 2), min(int(device.get('expiresIn') or _WAIT), _WAIT), stopping)
        if not token:
            return both('El enlace caducó. Toca Entrar otra vez.', 'The link expired. Tap Sign in again.')
        return _keep(tv, token)
    except requests.RequestException:
        return both('No hay conexión con TIDAL', 'No connection to TIDAL')
    except Exception as e:
        return both(f'TIDAL no aceptó el ingreso ({error_kind(e)})', f'TIDAL did not accept the sign-in ({error_kind(e)})')


def _wait_for_approval(tv, data, interval, limit, stopping):
    import requests
    end = time.monotonic() + limit
    while time.monotonic() < end and not stopping():
        time.sleep(interval)
        try:
            answer = _Requests().post(tv.TIDAL_AUTH_BASE + 'oauth2/token', data=data)
        except requests.RequestException:
            continue  # the phone changes network while the browser is in front
        if answer.status_code == 200:
            return answer.json()
        if answer.status_code < 500 and answer.json().get('error') not in ('authorization_pending', 'slow_down'):
            return None
    return None


def _keep(tv, token):
    from datetime import datetime, timedelta
    tv.access_token, tv.refresh_token = token['access_token'], token['refresh_token']
    tv.expires = datetime.now() + timedelta(seconds=token['expires_in'])
    who = _Requests().get('https://api.tidal.com/v1/sessions', headers=tv.auth_headers())
    who.raise_for_status()
    tv.user_id, tv.country_code = who.json()['userId'], who.json()['countryCode']
    if not _has_plan(tv):
        return both('Tu cuenta de TIDAL no tiene suscripción', 'Your TIDAL account has no subscription')
    sessions = {'TV': tv}
    for name in _SESSIONS[1:]:
        other = sessions[name] = _session(name)
        other.refresh_token, other.user_id, other.country_code = tv.refresh_token, tv.user_id, tv.country_code
        if not other.refresh():
            return both('TIDAL aceptó el ingreso solo en parte. Toca Entrar otra vez.',
                        'TIDAL accepted the sign-in only in part. Tap Sign in again.')
    bridge.store('tidal', 'sessions', {name: s.get_storage() for name, s in sessions.items()})
    _forget()
    return ''


def quality(asked):
    return asked


def set_quality(_wanted):
    """OrpheusDL passes the quality along with each song."""


# The catalogue

def single(kind, media_id):
    client = module().session
    if kind == 'track':
        data = client.get_track(media_id)
        return _title(data), _artist(data), 1, data.get('duration') or 0
    if kind == 'album':
        data = client.get_album(media_id)
        return _title(data), _artist(data), data.get('numberOfTracks') or 0, data.get('duration') or 0
    data = client.get_playlist(media_id)
    return data['title'], '', data.get('numberOfTracks') or 0, data.get('duration') or 0


def discography(kind, media_id):
    client = module().session
    name = client.get_artist(media_id)['name']
    pages = client.get_artist_albums(media_id), client.get_artist_albums_ep_singles(media_id)
    rows = [row for page in pages for row in page['items']]
    promised = sum(page.get('totalNumberOfItems') or 0 for page in pages)
    return name, {str(row['id']): row for row in rows}, len(rows), promised


def album_size(row):
    return row.get('numberOfTracks') or 0, row.get('duration') or 0


def edition(row, _wanted):
    from utils.models import AlbumInfo
    modes, tags = row.get('audioModes') or [], (row.get('mediaMetadata') or {}).get('tags') or []
    if modes and 'STEREO' not in modes:
        label = '◗◖ ATMOS'  # there is no FLAC of it
    else:
        label = '🅷 HI-RES' if 'HIRES_LOSSLESS' in tags else 'FLAC'
    year = str(row.get('releaseDate') or row.get('streamStartDate') or '')[:4]
    return AlbumInfo(name=_title(row), artist=_artist(row), tracks=[], explicit=bool(row.get('explicit')),
                     release_year=int(year) if year.isdecimal() else 0, quality=label)


def track_row(track_id):
    return module().session.get_track(track_id)


def song(row):
    album = row.get('album') or {}
    return {'id': str(row.get('id') or ''), 'title': _title(row), 'isrc': row.get('isrc') or '',
            'seconds': row.get('duration') or 0, 'album': album.get('title') or '',
            'album_artist': _artist(album), 'artist': _artist(row),
            'album_id': str(album.get('id') or ''), 'artist_id': str(_main_artist(row).get('id') or ''),
            'quality': (24, 96.0) if 'HIRES_LOSSLESS' in ((row.get('mediaMetadata') or {}).get('tags') or []) else (16, 44.1),
            'sure': bool((row.get('mediaMetadata') or {}).get('tags'))}


def withdrawn(row):
    return row.get('allowStreaming') is False or row.get('streamReady') is False


def copies(isrc):
    return [row for row in module().session.get_tracks_by_isrc(isrc).get('items') or [] if not withdrawn(row)]


def _title(row):
    title = (row.get('title') or '').strip()
    return title + (f" ({row['version']})" if row.get('version') else '')


def _main_artist(row):
    return row.get('artist') or next(iter(row.get('artists') or []), None) or {}


def _artist(row):
    return _main_artist(row).get('name') or ''
