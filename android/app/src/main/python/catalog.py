"""What a link is, and everything it holds."""
from urllib.parse import urljoin, urlparse

import bridge
import spotify

NAMES = ('qobuz', 'tidal', 'deezer', 'applemusic')
_SHORT = ('link.deezer.com', 'deezer.page.link', 'dzr.page.link', 'spotify.link', 'spotify.app.link')
_BYTES_PER_SECOND = {'lossless': 110_000, 'hifi': 360_000}  # typical FLAC


def parse(text):
    """The (service, kind, id) of the first link in a text. The service may be 'spotify', which only lists."""
    if found := spotify.parse_uri(text):
        return 'spotify', *found
    link = bridge.extract_link(text)
    if urlparse(link).hostname in _SHORT:
        link = _follow(link)
    url = urlparse(link)
    parts = [p for p in url.path.split('/') if p]
    for name in NAMES:
        found = parts and bridge.service(name).parse(url.hostname or '', parts, url.query)
        if found:
            return name, *found
    if found := spotify.parse(url.hostname, parts):
        return 'spotify', *found
    raise ValueError(bridge.both(
        'Sirven enlaces de Spotify, Qobuz, TIDAL, Deezer y Apple Music: canción, álbum, playlist o artista. Los sellos, solo de Qobuz.',
        'Spotify, Qobuz, TIDAL, Deezer and Apple Music links work: track, album, playlist or artist. Labels, only from Qobuz.'))


def _follow(link):
    """Where a short link leads. Only the address is read, never the page."""
    import requests
    for _ in range(5):
        if urlparse(link).scheme != 'https' or urlparse(link).hostname not in _SHORT:
            break
        try:
            with requests.get(link, allow_redirects=False, timeout=15, stream=True) as answer:
                target = answer.headers.get('Location')
        except requests.RequestException:
            raise ValueError(bridge.both('No hay conexión para abrir el enlace corto',
                                         'No connection to open the short link')) from None
        if not target:
            break
        link = urljoin(link, target)
    return link


def expand(name, kind, media_id, quality):
    def read(service):
        if kind in ('artist', 'label'):
            return _discography(name, kind, media_id, quality)
        found, artist, songs, seconds = service.single(kind, media_id)
        return _result(kind, found, artist, songs, seconds, quality)
    return _reading(name, read)


def songs(name, kind, media_id):
    """The songs of a track, album or playlist link. The errors are for the owner."""
    return _reading(name, lambda _: list_songs(name, kind, media_id))


def list_songs(name, kind, media_id):
    """As spotify.read gives them, with their ISRC. `own` is the song as this service has it."""
    service = bridge.service(name)
    if kind == 'track':
        row = service.track_row(media_id)
        found, artist = service.song(row)['title'], service.song(row)['artist']
        ids, rows, total = [media_id], {str(media_id): row}, 1
    else:
        module = service.module()
        info = (module.get_album_info if kind == 'album' else module.get_playlist_info)(media_id)
        ids = [str(getattr(i, 'id', i)) for i in info.tracks]
        rows = {str(k): v for k, v in ((info.track_extra_kwargs or {}).get('data') or {}).items()}
        found, artist = info.name, info.artist if kind == 'album' else ''
        total = info.expected_track_count if kind == 'album' else info.num_tracks_from_api
    listed = []
    for n, i in enumerate(ids, 1):
        own = {**service.song(rows.get(i) or {}), 'id': i, 'service': name}
        own['album'] = own['album'] or (found if kind == 'album' else '')
        listed.append({'id': i, 'title': own['title'] or i, 'artists': [own['artist'] or artist], 'album': own['album'],
                       'seconds': own['seconds'], 'explicit': False, 'position': n, 'isrc': own['isrc'].upper(), 'own': own})
    return {'kind': kind, 'id': media_id, 'title': found, 'artist': artist, 'songs': listed, 'unreadable': 0,
            'listed': len(ids), 'total': max(total or 0, len(ids))}


def _reading(name, read):
    service = bridge.service(name)
    title = service.TITLE
    if not service.has_session():
        raise ValueError(bridge.both(f'Primero entra en {title}', f'Sign in to {title} first'))
    try:
        return read(service)
    except Exception as e:
        state = e.why if isinstance(e, bridge.NotReady) else service.check_session()
        if state != 'ok':
            raise not_ready(name, state) from None
        why = bridge.error_kind(e)
        raise ValueError(bridge.both(f'{title} no encontró este enlace ({why})',
                                     f'{title} did not find this link ({why})')) from None


def not_ready(name, state):
    """The error that tells the owner why a service cannot be used now."""
    title = bridge.service(name).TITLE
    if state == 'network':
        return ValueError(bridge.both(f'No hay conexión con {title}', f'No connection to {title}'))
    if state == 'busy':
        return ValueError(bridge.both(f'{title} pide esperar unos minutos', f'{title} asks to wait a few minutes'))
    bridge.expired.add(name)  # so the screen offers to sign in
    return ValueError(bridge.both(f'{title} cerró tu sesión. Entra otra vez.', f'{title} closed your session. Sign in again.'))


def size(seconds, quality):
    return int(seconds * _BYTES_PER_SECOND[quality])


def _result(kind, title, artist, songs, seconds, quality, albums=(), listed=1, total=1):
    return {'kind': kind, 'title': title, 'artist': artist, 'songs': songs, 'albums': list(albums),
            'listed': listed, 'total': total, 'bytes': size(seconds, quality)}


def _discography(name, kind, media_id, quality):
    service = bridge.service(name)
    title, found, received, total = service.discography(kind, media_id)
    sizes = {i: service.album_size(row) for i, row in found.items()}
    editions = _choose_editions(name, found, quality)
    # Singles last, so one that repeats a song of an album is recognised after it.
    editions.sort(key=lambda pair: (sizes[pair[0]][0] == 1, -pair[1].release_year))
    albums = [{'id': i, 'title': info.name, 'artist': info.artist, 'tracks': sizes[i][0], 'seconds': sizes[i][1]}
              for i, info in editions]
    return _result(kind, title, '', sum(a['tracks'] for a in albums), sum(a['seconds'] for a in albums),
                   quality, albums, received, total)


def _choose_editions(name, found, quality):
    """OrpheusDL's own edition rules, fed from the list so no album is requested one by one."""
    from orpheus.core import oprinter
    from orpheus.music_downloader import Downloader
    session, service = bridge.orpheus(), bridge.service(name)
    settings = session.get_merged_global_settings()
    settings['general']['download_quality'] = quality
    chooser = Downloader(settings, session.module_controls, oprinter, '', {}, False)
    chooser.service, chooser.service_name = service.module(), name
    cache = chooser._discography_album_info_cache
    for album_id, row in found.items():
        cache[album_id] = service.edition(row, quality)
    return [(i, cache[i]) for i in chooser._select_discography_albums(list(found))]
