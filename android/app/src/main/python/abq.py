"""The owner's PC tool, abq (artist_best_quality.py), working inside the app.

It comes unchanged inside orpheus.zip. Here it only gets the app's own sessions, and its steps
for an artist are put in the same order as in its main(), which can only run on a PC.
"""
import threading

import bridge
from bridge import NotReady

PREFER = ('tidal', 'applemusic', 'qobuz', 'deezer')  # the owner's order on the PC, for equal quality
_lock = threading.Lock()  # abq keeps what it learns in globals
_loaded = None


def tool():
    global _loaded
    if _loaded is None:
        bridge.orpheus()
        import artist_best_quality as found
        from modules.tidal.interface import module_information as tidal
        found._TIDAL_GUEST['cfg'] = dict(tidal.global_settings)  # the public catalogue: no account
        found._APPLE['off'] = True
        # The queue already waits for the network: a phone without it should notice in seconds.
        found._TIDAL_RETRY.update(status=(0.5, 8.0, 4), network=(1.0, 4.0, 2), timeout=(2.0, 4.0, 1))
        _loaded = found
    return _loaded


def last_in_cd(service):
    """For sorting: with CD quality Apple goes after everybody. Its file may be bigger, and it waits between songs."""
    return service == 'applemusic'


def real_quality(track_id):
    """(bits, kHz) of a song in TIDAL, or None."""
    return tool().tidal_real_quality(track_id)


class _Core:
    """What abq expects of OrpheusDL: the modules, already signed in."""
    def __init__(self, names):
        self._modules = {}
        for name in names:
            try:
                self._modules[name] = bridge.service(name).module()
            except NotReady as e:
                raise NotReady(e.why, name) from None

    def module(self, name):
        return self._modules[name]

    def session(self, name):
        session = self._modules[name].session
        return _Qobuz(session) if name == 'qobuz' else session


class _Qobuz:
    """The module reads only the first page of an artist's albums."""
    def __init__(self, session):
        self._session = session

    def __getattr__(self, name):
        return getattr(self._session, name)

    def get_artist(self, artist_id):
        name, albums, _, _ = bridge.service('qobuz').discography('artist', artist_id)
        return {'id': artist_id, 'name': name, 'albums': {'items': list(albums.values())}}


def artist(source, media_id, services, quality, check):
    """(songs, albums that could not be read) of an artist, from the albums each service lists: every recording once,
    with `order`, the [service, id, bits, kHz] that have it, the best first. `check` is called along the way and may raise."""
    abq = tool()
    with _lock:
        for known in (abq._ORPHAN_ISRCS, abq._TITLES, abq._FACTS, abq._ISRC_FACTS, abq._CAND_NAMES, abq._SONGS, abq._SONG_ALBUMS,
                      abq._TIDAL_ISRC_CACHE, abq._TIDAL_UNSURE, abq._TIDAL_TRACK_NAMES, abq._DEEZER_ROWS, abq._PRERELEASE,
                      abq._DEEZER_ALBUMS_READ, abq._TIDAL_MANIFEST_CACHE, abq._APPLE_ISRC_CACHE):
            known.clear()
        abq._DEEZER_PUBLIC_FAILS['n'] = 0
        abq._APPLE.update(api=None, off='applemusic' not in services)
        real_call, real_guest = abq.call_timeout, abq._tidal_guest_get

        def call(*args, **kwargs):
            check()
            return real_call(*args, **kwargs)

        def guest(path):
            check()
            return real_guest(path)
        abq.call_timeout, abq._tidal_guest_get = call, guest
        try:
            return _artist(abq, source, media_id, services, quality)
        finally:
            abq.call_timeout, abq._tidal_guest_get = real_call, real_guest


def _artist(abq, source, media_id, services, quality):
    unread = abq._FAILED_ALBUMS_TOTAL[0]
    active = [source] + [name for name in PREFER if name in services and name != source]
    core = _Core(active)
    name = abq.artist_name_of(core, source, media_id)
    if not name:
        _must_be_well(source)

    def listing(service, artist_id):
        failed = abq._FAILED_ALBUMS_TOTAL[0]
        found = abq.enumerate_cached(service, core.session(service), artist_id, False, 0, True, False, name)
        if not found or abq._FAILED_ALBUMS_TOTAL[0] > failed:
            _must_be_well(service)
        return found

    per_service = {source: listing(source, media_id)}
    mine = set(per_service[source])
    for service in active[1:]:
        artist_id, how = abq.resolve_artist(core, service, list(per_service[source])[:12], name)
        if not artist_id:
            _must_be_well(service)
            continue
        found = listing(service, artist_id)
        if how == 'name' and not mine & set(found):
            continue  # somebody else with the same name
        per_service[service] = found
    union = {}
    for service, found in per_service.items():
        for isrc, copy in found.items():
            union.setdefault(isrc, {})[service] = copy
    abq._adopt_orphans(core, union, active)
    if 'applemusic' in active:  # its albums may leave out what its search knows
        rest = [isrc for isrc in union if 'applemusic' not in union[isrc]]
        for n in range(0, len(rest), 25):  # one question each, so it can be stopped in between
            abq._apple_isrc_fetch(core, rest[n:n + 25])
        if any(isrc not in abq._APPLE_ISRC_CACHE for isrc in rest):
            _must_be_well('applemusic')
        for isrc in rest:
            if abq._APPLE_ISRC_CACHE.get(isrc):
                union[isrc]['applemusic'] = abq._APPLE_ISRC_CACHE[isrc]
    abq._drop_foreign_credits(union, mine, name)
    if quality == 'hifi':
        abq.refine_tidal_quality(union)

    songs = []
    for isrc, copies in union.items():
        order = abq.choose_service(copies, 'best' if quality == 'hifi' else 'lossless',
                                   [s for s in PREFER if s in active], isrc)  # equal ones are shared out, as on the PC
        if quality != 'hifi':
            order.sort(key=last_in_cd)
        who, title, seconds, explicit, _ = abq._ISRC_FACTS.get(isrc) or (name, abq._TITLES.get(isrc) or isrc, 0, False, False)
        songs.append({'id': isrc, 'title': title, 'artists': [who or name or ''], 'album': '', 'seconds': seconds, 'explicit': explicit,
                      'position': len(songs) + 1, 'isrc': isrc, 'order': [[s, *copies[s][:3]] for s in order]})
    return songs, abq._FAILED_ALBUMS_TOTAL[0] - unread


def _must_be_well(service):
    """abq goes on without what it could not read. Here a lost connection or a closed session is a pause."""
    state = bridge.service(service).check_session()
    if state != 'ok':
        raise NotReady(state, service)
