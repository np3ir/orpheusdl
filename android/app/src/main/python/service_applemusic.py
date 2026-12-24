"""Everything that is only true for Apple Music. The same names as service_qobuz.py.

gamdl does what the PC's module asks it for as a separate program: here it is called from inside.
"""
import asyncio
import os
import re
import shutil
import tempfile
import threading

import bridge
from bridge import both, error_kind

TITLE = 'Apple Music'
KINDS = ('track', 'album', 'playlist', 'artist')
GONE = both('Apple no la tiene sin pérdida de calidad', 'Apple does not have it in lossless quality')
_OTHER = both('De Apple Music sirven enlaces de canción, álbum, playlist, estación o artista.',
              'From Apple Music, track, album, playlist, station or artist links work.')
_SECONDS = 220  # an artist's list says how many songs an album has, not how long they are
_EDITIONS = 3  # of one recording, as abq
_STATION = 100  # a station never ends: this many songs of it, as abq
_module = None
_lock = threading.Lock()
_search = threading.Lock()  # the module's client keeps what failed of its last search in itself
_account = threading.RLock()  # gamdl refuses to use the account twice at the same time


def parse(host, parts, query=''):
    if host not in ('music.apple.com', 'geo.music.apple.com', 'beta.music.apple.com'):
        return None
    song = re.search(r'(?:^|&)i=(\d+)(?:&|$)', query)  # an album link may name one of its songs
    if song:
        return 'track', song[1]
    number = next((p for p in reversed(parts) if p.isdecimal()), '')
    for word, kind in (('song', 'track'), ('album', 'album'), ('artist', 'artist')):
        if word in parts[:-1] and number:
            return kind, number
    if 'playlist' in parts and parts[-1].startswith(('pl.', 'p.')) or 'station' in parts and parts[-1].startswith('ra.'):
        return 'playlist', parts[-1]
    raise ValueError(_OTHER)


# The account

def _file():
    """What gamdl keeps: this phone as a device of the account, and the session. Never the password."""
    return os.path.abspath(os.path.join('config', 'apple-auth.json'))


def _note():
    """Says that the sign-in ended well. gamdl's file is there before that: a second try must be the same device.
    OrpheusDL's own storage will not do, because it drops at every start what this module did not store."""
    return os.path.join(os.path.dirname(_file()), 'apple-signed-in')


def has_session():
    return os.path.exists(_note())


def module():
    """The OrpheusDL module, with gamdl called from inside."""
    global _module
    with _lock:
        if not has_session():
            raise bridge.NotReady('auth')
        if _module is None:
            loaded = bridge.load('applemusic')
            bridge.give_up_soon(loaded.session.http)
            _use_saved_account(loaded.session)
            _ask_quality_once(loaded.session)
            loaded.get_album_info = lambda album_id, **_: _album(loaded.session, album_id)
            loaded.get_playlist_info = lambda list_id, **_: _playlist(loaded.session, list_id)
            loaded.get_track_download = lambda song_url, hires=True: _download(loaded, song_url, hires)
            _module = loaded
        return _module


def _use_saved_account(client):
    """The module's own one remembers a failure until the program ends, and does not tell a lost connection from a closed session."""
    known = {}

    def headers(refresh=False):
        with _account:
            if refresh or not known:
                known.clear()
                developer, user = _run(_tokens())
                known.update({'Authorization': f'Bearer {developer}', 'Media-User-Token': user, 'Origin': 'https://music.apple.com'})
            return dict(known)
    client.headers = headers


def _ask_quality_once(client):
    """The module's own one answers "no lossless" also when the connection is lost, and abq would remember that."""
    ask = client.alac_quality

    def alac_quality(row):
        if '_quality' not in row:
            found = ask(row)
            if not found and _promised(row):
                state = check_session()
                if state != 'ok':
                    raise bridge.NotReady(state, 'applemusic')
                found = ask(row)
            row['_quality'] = found
        return row['_quality']
    client.alac_quality = alac_quality


def _promised(row):
    data = row.get('attributes') or {}
    return 'lossless' in (data.get('audioTraits') or []) and bool((data.get('extendedAssetUrls') or {}).get('enhancedHls'))


async def _tokens():
    from gamdl.api import AppleMusicApi
    async with await AppleMusicApi.from_apple_auth(_file()) as api:
        return api.credentials.developer_token, api.credentials.media_user_token


def _run(work):
    """Something of gamdl with the saved account. NotReady when the network or the session is to blame."""
    import httpx
    from gamdl.api import AppleStoreError, GamdlAuthenticationError, GamdlRateLimitError, GamdlTransportError
    from gamdl.exceptions import GamdlError
    with _account:
        try:
            return asyncio.run(work)
        except (GamdlTransportError, httpx.TransportError):
            raise bridge.NotReady('network') from None
        except GamdlRateLimitError:
            raise bridge.NotReady('busy') from None
        except (GamdlAuthenticationError, AppleStoreError) as e:
            if isinstance(e, GamdlAuthenticationError) or e.status_code == 401 or 'sign-in is required' in str(e):
                raise bridge.NotReady('auth') from None
            raise RuntimeError(both(f'Apple respondió: {e}', f'Apple answered: {e}')) from None
        except GamdlError as e:
            raise RuntimeError(_explain(e)) from None


def _explain(error):
    """gamdl's own short text, which never carries an address or anything of the account."""
    from gamdl.cli.errors import short_error
    text = short_error(error)[0]
    return both(f'Apple no la entregó ({text})', f'Apple did not deliver it ({text})')


def check_session():
    import requests
    from modules.applemusic.interface import AMP
    try:
        client = module().session
        for refresh in (False, True):  # the tokens expire by themselves
            status = client.http.get(f'{AMP}/me/storefront', headers=client.headers(refresh=refresh), timeout=20).status_code
            if status not in (401, 403):
                break
    except bridge.NotReady as e:
        return e.why
    except requests.RequestException:
        return 'network'
    except RuntimeError:
        return 'ok'  # Apple refused for another reason, which the song's own error tells
    return {401: 'auth', 403: 'auth', 429: 'busy'}.get(status, 'ok' if status < 400 else 'network')


def _forget():
    global _module
    with _lock:
        _module = None
        bridge.unload('applemusic')


def sign_in(email_and_password, ask_code=lambda: ''):
    """'' or the reason why not. `ask_code` waits for the code Apple sends, and gives '' if the owner gives up.
    The password is only handed to gamdl, which signs in to Apple with it."""
    import httpx
    from gamdl.api import AppleMusicApi, AppleStoreError, GamdlTransportError
    email, _, password = email_and_password.partition('\n')
    gave_up = False

    def code():
        nonlocal gave_up
        found = str(ask_code() or '').strip()
        gave_up = not found
        return found

    async def enter():
        async with await AppleMusicApi.from_apple_auth(_file(), get_credentials=lambda: (email, password), get_2fa_code=code,
                                                       sign_in_again=True) as api:
            return api.active_subscription
    bridge.orpheus()
    try:
        with _account:
            active = asyncio.run(enter())
    except (GamdlTransportError, httpx.TransportError):
        return both('No hay conexión con Apple', 'No connection to Apple')
    except Exception as e:
        if gave_up:
            return both('Faltó el código de Apple', "Apple's code was missing")
        if isinstance(e, AppleStoreError) and 'rejected' in str(e):
            return both('Apple no aceptó el correo, la contraseña o el código', 'Apple did not accept the email, the password or the code')
        why = str(e) if isinstance(e, AppleStoreError) else error_kind(e)
        return both(f'Apple no aceptó el ingreso ({why})', f'Apple did not accept the sign-in ({why})')
    if not active:
        return both('Tu cuenta no tiene Apple Music activo', 'Your account has no active Apple Music')
    with open(_note(), 'w'):
        pass
    _forget()
    return ''


def quality(asked):
    return asked


def set_quality(_wanted):
    """OrpheusDL passes the quality along with each song."""


# The catalogue

def single(kind, media_id):
    if kind == 'album':
        client = module().session
        data = client.album(media_id)['attributes']
        lengths = [(row['attributes'].get('durationInMillis') or 0) / 1000 for row in client.album_songs(media_id)]
        return data['name'], data['artistName'], len(lengths), round(sum(lengths))
    found = song(track_row(media_id))
    return found['title'], found['artist'], 1, found['seconds']


def track_row(track_id):
    row = module().session.song(track_id)
    _quality(row)  # here a lost connection is still a pause
    return row


def _listed(rows):
    """The rows as OrpheusDL's pages carry them, with their quality already known."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(8) as several:
        list(several.map(_quality, rows))
    return {'data': {row['id']: row for row in rows}}


def _album(client, album_id):
    from utils.models import AlbumInfo
    data, rows = client.album(album_id)['attributes'], client.album_songs(album_id)
    return AlbumInfo(name=data['name'], artist=data['artistName'], tracks=[row['id'] for row in rows], release_year=_year(data),
                     track_extra_kwargs=_listed(rows))


def _playlist(client, list_id):
    """A playlist of Apple, one of the owner's library ('p.'), or what a station ('ra.') plays now."""
    from utils.models import PlaylistInfo
    abq = _abq()
    base, what = ('/me/library', 'playlists') if list_id.startswith('p.') else (
        f'/catalog/{client.storefront}', 'stations' if list_id.startswith('ra.') else 'playlists')
    name = client.get(f'{base}/{what}/{list_id}')['data'][0]['attributes']['name']
    if list_id.startswith('pl.'):
        found = [row for row in abq._apple_paged(client, f'{base}/{what}/{list_id}/tracks', {'extend': 'extendedAssetUrls', 'limit': 100})
                 if row['type'] == 'songs']
        total = len(found)
    else:
        if what == 'stations':
            ids = _station(client, list_id)
        else:  # it lists the owner's copies: each one says which song of the catalogue it is
            ids = [str((row['attributes'].get('playParams') or {}).get('catalogId') or '') for row in
                   abq._apple_paged(client, f'{base}/{what}/{list_id}/tracks', {'limit': 100}) if row['type'] == 'library-songs']
        known = {row['id']: row for row in abq._apple_catalog_songs(client, list(dict.fromkeys(i for i in ids if i.isdecimal())))}
        found, total = [known[i] for i in ids if i in known], len(ids)
    return PlaylistInfo(name=name, creator='', tracks=[row['id'] for row in found], release_year=0, track_extra_kwargs=_listed(found),
                        num_tracks_from_api=total)


def _station(client, station_id):
    """The first different songs it plays, two at a time. Apple counts this as listening to it."""
    import time
    from modules.applemusic.interface import AMP
    ids, nothing_new, refreshed = [], 0, False
    while len(ids) < _STATION and nothing_new < 5:
        reply = client.http.post(f'{AMP}/me/stations/next-tracks/{station_id}', headers=client.headers(), json={}, timeout=30)
        if reply.status_code == 401 and not refreshed:
            refreshed = True
            client.headers(refresh=True)
            continue
        reply.raise_for_status()
        new = [row['id'] for row in reply.json().get('data') or [] if row['type'] == 'songs' and row['id'] not in ids]
        ids += new
        nothing_new = 0 if new else nothing_new + 1
        time.sleep(0.3)
    return ids[:_STATION]


def _abq():
    import abq
    return abq.tool()


def discography(_kind, media_id):
    """Apple also lists the records where the artist is only a guest: those are left out."""
    client = module().session
    name = client.artist(media_id)['attributes']['name']
    own = {}
    for row in client.artist_albums(media_id):
        credited = [one['id'] for one in ((row.get('relationships') or {}).get('artists') or {}).get('data') or []]
        if not credited or media_id in credited:
            own[row['id']] = row
    return name, own, len(own), len(own)


def album_size(row):
    songs = row['attributes'].get('trackCount') or 0
    return songs, songs * _SECONDS


def edition(row, _wanted):
    from utils.models import AlbumInfo
    data = row['attributes']
    return AlbumInfo(name=data.get('name') or '', artist=data.get('artistName') or '', tracks=[], release_year=_year(data),
                     explicit=data.get('contentRating') == 'explicit', quality='FLAC')


def _year(data):
    date = (data.get('releaseDate') or '')[:4]
    return int(date) if date.isdecimal() else 0


def song(row):
    data = row.get('attributes') or {}
    related = row.get('relationships') or {}
    album = next(iter((related.get('albums') or {}).get('data') or []), {})
    in_link = re.search(r'/album/(?:[^/?]+/)?(\d+)', data.get('url') or '')  # lists do not carry the album apart
    artist = next(iter((related.get('artists') or {}).get('data') or []), {})
    return {'id': str(row.get('id') or ''), 'title': data.get('name') or '', 'isrc': (data.get('isrc') or '').upper(),
            'seconds': (data.get('durationInMillis') or 0) // 1000, 'album': data.get('albumName') or '',
            'album_artist': (album.get('attributes') or {}).get('artistName') or data.get('artistName') or '',
            'artist': data.get('artistName') or '', 'quality': _quality(row) or (16, 44.1), 'sure': bool(row and _quality(row)),
            'album_id': str(album.get('id') or (in_link[1] if in_link else '')), 'artist_id': str(artist.get('id') or '')}


def _quality(row):
    """The real (bits, kHz). It is a question to Apple, so the answer stays with the song."""
    return module().session.alac_quality(row) if row else None


def withdrawn(row):
    data = row.get('attributes') or {}
    return bool(row) and (not data.get('playParams') or 'lossless' not in (data.get('audioTraits') or []))


def copies(isrc):
    client = module().session
    with _search:
        found, failed = client.songs_by_isrc([isrc]).get(isrc.upper(), []), client.isrc_failed
    if failed:
        raise RuntimeError(both('Apple no contestó a la búsqueda', 'Apple did not answer the search'))
    return [row for row in found[:_EDITIONS] if not withdrawn(row) and _quality(row)]


# The music

def _download(loaded, song_url, hires):
    """What the module's get_track_download does, without other programs: Apple's file, turned into a FLAC."""
    from modules.applemusic.interface import _pace, _parse_apple_url
    from utils.models import DownloadEnum, TrackDownloadInfo
    from utils.utils import create_temp_filename
    import alac
    _pace(loaded.download_interval)  # as on the PC, so the account is not hammered
    work = tempfile.mkdtemp(prefix='orpheus-apple-')
    try:
        source = os.path.join(work, 'song.m4a')
        _run(_rip(_parse_apple_url(song_url)[1], hires, source, work))
        flac = create_temp_filename() + '.flac'
        alac.to_flac(source, flac)
        return TrackDownloadInfo(download_type=DownloadEnum.TEMP_FILE_PATH, temp_file_path=flac)
    finally:
        shutil.rmtree(work, ignore_errors=True)


async def _rip(song_id, hires, target, work):
    from gamdl.api import AppleMusicApi
    from gamdl.download import Downloader
    from gamdl.drm import Drm
    from gamdl.media import Song, SongCodec
    async with await AppleMusicApi.from_apple_auth(_file()) as api:
        await Downloader(drm=Drm.from_account(api), temp_path=work).download(
            Song.from_id(song_id, api=api), target, codec=SongCodec.ALAC if hires else SongCodec.ALAC_LOSSLESS,
            tag=False, include_cover=False)
