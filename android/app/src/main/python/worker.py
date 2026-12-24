"""Does the queue's jobs, one song at a time, with OrpheusDL.

`host` is the phone: stopping(), publish(path, folder, name) -> uri, exists(uri),
album(uri), delete(uri), rename(uri, name) -> uri, changed(), shown(folder) -> the folder
as the owner knows it, and trouble() -> '',
'folder' (the one chosen by the owner is not there: the card is out) or 'space'.
"""
import json
import os
import shutil

import abq
import bridge
import catalog
import matching
import naming
import spotify
from bridge import both
from naming import clean

MUSIC = 'Music/OrpheusDL'
_ROOM = 1_000_000_000  # stop before the phone is completely full


class _Pause(BaseException):
    """Leave the job in the queue. A BaseException, so OrpheusDL does not swallow it."""
    def __init__(self, why, service=''):
        self.why, self.service = why, service


class _Cancelled(BaseException):
    pass


# What the screen asks for

def add(store, text, quality):
    try:
        name, kind, media_id = catalog.parse(text)
        services = _signed_in()
        several = len(services) > 1 or 'applemusic' in (name, *services)  # Apple always goes song by song
        if name == 'spotify':
            if not services:
                raise ValueError(both('Primero entra en alguno de tus servicios', 'Sign in to one of your services first'))
            listing = spotify.read(kind, media_id)
            same = matching.resolve(listing, services)
            if not same:
                return _add_songs(store, 'spotify', listing, quality)
            name, kind, media_id = same
            if several and kind != 'artist':  # that service knows the code of each song
                return _add_songs(store, 'spotify', {**catalog.songs(*same), 'id': listing['id'], 'title': listing['title']}, quality)
        elif several and kind in ('track', 'album', 'playlist'):
            return _add_songs(store, name, catalog.songs(name, kind, media_id), quality)
        service = bridge.service(name)
        if not several:
            quality = service.quality(quality)
        found = catalog.expand(name, kind, media_id, quality)
    except bridge.NotReady as e:
        return json.dumps({'error': str(catalog.not_ready(e.service, e.why))}, ensure_ascii=False)
    except ValueError as e:
        return json.dumps({'error': str(e)}, ensure_ascii=False)
    if kind in ('artist', 'label'):
        # Albums where the artist is only a guest are skipped, as OrpheusDL does.
        jobs = [{'kind': 'album', 'id': a['id'], 'title': a['title'], 'artist': a['artist'],
                 'artist_filter': found['title'] if kind == 'artist' else None, 'place': 'library',
                 'song': json.dumps({'service': name}) if several else ''} for a in found['albums']]
        if not jobs:
            return json.dumps({'error': both(f"{service.TITLE} no tiene álbumes de {found['title']}",
                                             f"{service.TITLE} has no albums by {found['title']}")}, ensure_ascii=False)
        if several and kind == 'artist':  # its songs are known once the services are compared, in the queue
            jobs = [{**jobs[0], 'kind': 'artist', 'id': media_id, 'title': found['title'], 'artist': ''}]
    else:
        jobs = [{'kind': kind, 'id': media_id, 'title': found['title'], 'artist': found['artist'],
                 'artist_filter': None, 'place': f'playlist:{media_id}' if kind == 'playlist' else 'library'}]
    info = {k: found[k] for k in ('artist', 'songs', 'listed', 'total', 'bytes')}
    request = store.add_request(name, kind, media_id, found['title'], quality, jobs,
                                kind in ('artist', 'label', 'playlist'), info)
    return json.dumps({'request': request})


def _add_songs(store, service, listing, quality):
    """A link of `service` where each song comes from whoever has it best: one job per song."""
    kind, media_id, songs = listing['kind'], listing['id'], listing['songs']
    if not songs:
        title = 'Spotify' if service == 'spotify' else bridge.service(service).TITLE
        raise ValueError(both(f'{title} no muestra canciones en este enlace', f'{title} shows no songs in this link'))
    jobs = [{'kind': 'track', 'id': song['id'], 'title': song['title'], 'artist': song['artists'][0], 'artist_filter': None,
                     'place': f'playlist:{media_id}' if kind == 'playlist' else 'library',
                     'song': json.dumps({**song, 'last': songs[-1]['position']})} for song in songs]
    info = {**{k: listing[k] for k in ('artist', 'listed', 'total', 'unreadable')}, 'songs': len(songs),
            'bytes': catalog.size(sum(song['seconds'] for song in songs), quality)}
    request = store.add_request(service, kind, media_id, listing['title'], quality, jobs, kind == 'playlist', info)
    return json.dumps({'request': request})


def _playlist_folder(title):
    return f'Playlists/{clean(title)}'


def start(store, request, place):
    """`place` is 'library' or 'folder'; it only matters for a playlist."""
    row = next(iter(store.snapshot(request)), None)
    if row and row['kind'] == 'playlist':
        store.set_place(request, 'library' if place == 'library' else f"playlist:{row['media_id']}")
    store.start_request(request)


def view(store):
    requests = store.snapshot()
    for one in requests:
        one['folder'] = _playlist_folder(one['title']) if one['kind'] == 'playlist' else ''
    return json.dumps({'requests': requests, 'free': shutil.disk_usage(os.path.dirname(bridge.downloads())).free,
                       'accounts': _accounts()}, ensure_ascii=False)


def _accounts():
    return {name: 'expired' if name in bridge.expired else 'in' if bridge.service(name).has_session() else 'out'
            for name in catalog.NAMES}


def failures(store, request):
    return json.dumps(store.failures(request), ensure_ascii=False)


# The work

def work(store, host):
    """Do jobs until 'empty', 'stopped', 'space', 'folder', or 'network', 'busy' or 'auth' with ':<service>'.

    A service that cannot go on does not stop the others."""
    waiting = {}
    while True:
        if host.stopping():
            return 'stopped'
        job = store.next_job(waiting)
        if job is None:  # the network may come back by itself; a sign-in needs the owner
            return max(waiting.values(), default='empty')
        trouble = host.trouble()  # before looking for the songs that are already there
        if trouble:
            store.job_back_to_queue(job['id'])
            return trouble
        host.changed()
        try:
            status, reason = (_several if job['song'] else _do)(store, host, job)
        except _Pause as pause:
            store.job_back_to_queue(job['id'])
            if pause.why in ('stopped', 'space', 'folder'):
                return pause.why
            to_blame = pause.service or job['service']
            waiting[job['service']] = f'{pause.why}:{to_blame}'
            if pause.why == 'auth':
                bridge.expired.add(to_blame)
            continue
        except _Cancelled:
            store.job_back_to_queue(job['id'])  # its request is cancelled: only a retry brings it back
            continue
        except BaseException as e:  # OrpheusDL calls exit() in some paths
            status, reason = 'failed', _text(e)
        finally:
            host.changed()
        store.finish_job(job['id'], status, reason)
        host.changed()


def _do(store, host, job):
    return _Job(store, host, job).run()


def _signed_in():
    """The services the owner is in, in the order they are preferred for equal quality."""
    return [name for name in abq.PREFER if bridge.service(name).has_session()]


def _several(store, host, job):
    """A job that any of the services may do: one song, an album of a label, or a whole artist to compare."""
    song = json.loads(job['song'])
    if job['kind'] == 'track':
        _song(store, host, job, song)
        return 'done', ''
    if job['kind'] == 'artist':
        return _compare(store, host, job, song['service'])
    source = song['service']
    try:
        songs = catalog.list_songs(source, 'album', job['media_id'])['songs']
    except Exception as e:
        state = e.why if isinstance(e, bridge.NotReady) else bridge.service(source).check_session()
        if state != 'ok':
            raise _Pause(state, source) from None
        title = bridge.service(source).TITLE
        return 'failed', both(f'{title} no lo pudo abrir ({bridge.error_kind(e)})', f'{title} could not open it ({bridge.error_kind(e)})')
    store.set_song_count(job['id'], len(songs))
    for one in songs:
        _song(store, host, job, {**one, 'alone': len(songs) == 1})
    return 'done', ''


def _check(store, host, job):
    if host.stopping():
        raise _Pause('stopped')
    if store.is_cancelled(job['id']):
        raise _Cancelled()


def _compare(store, host, job, source):
    """An artist: the albums of each service are read, and the job gives way to its songs, each with who has it best."""
    while True:
        services = [name for name in _signed_in() if name not in bridge.expired]
        if source not in services:
            raise _Pause('auth', source)
        try:
            songs, unread = abq.artist(source, job['media_id'], services, job['quality'], lambda: _check(store, host, job))
            break
        except bridge.NotReady as e:
            if e.why != 'auth' or e.service == source:
                raise _Pause(e.why, e.service) from None
            bridge.expired.add(e.service)  # the others go on without it; what was read is kept
    if not songs:
        return 'failed', both('Ningún servicio dio canciones de este artista', 'No service gave songs of this artist')
    size = sum(catalog.size(song['seconds'], 'hifi' if job['quality'] == 'hifi' and song['order'][0][2] > 16 else 'lossless') for song in songs)
    store.replace_job(job['id'], [
        {'kind': 'track', 'id': song['id'], 'title': song['title'], 'artist': song['artists'][0], 'artist_filter': None, 'place': 'library',
         'song': json.dumps({**song, 'alone': True})} for song in songs], {'songs': len(songs), 'bytes': size, 'unread': unread})
    return 'done', ''


def _song(store, host, job, song):
    """One song, from the service that has it best and delivers it."""
    _check(store, host, job)
    store.forget_failure(job['id'], song['id'])  # the app may have died between two services
    signed_in = _signed_in()
    trouble = {name: 'auth' for name in signed_in if name in bridge.expired}
    services = [name for name in signed_in if name not in trouble]
    if not services:
        raise _Pause('auth', next(iter(trouble), catalog.NAMES[0]))

    def result(status, reason=''):
        store.track_result(job['id'], song['id'], song['title'], status, reason)

    tried = failed = False
    have = None
    try:
        hits = matching.recordings(song)
        if not hits and 'own' not in song:
            return result('failed', both('No la reconocí con seguridad', 'It could not be recognised for certain'))
        if job['place'] != 'library':
            song['times'] = store.times_listed(job['id'], job['request_id'], hits[0]['isrc'] if hits else f"{song['id']}@{song['own']['service']}")
        have = _in_music(store, job, song, hits)
        if have and not host.exists(have['uri']):
            have = None
        if have and _enough(job, song, have, services):
            if job['kind'] == 'track':
                store.set_source(job['id'], have['service'])
            return result('exists')
        for name, found in _candidates(hits, song, services, trouble, job['quality']):
            tried, first = True, not failed and not trouble
            part = _Job(store, host, {**job, 'kind': 'track', 'service': name, 'media_id': found['id'],
                                      'quality': bridge.service(name).quality(job['quality'])},
                        {**song, 'offer': found['quality'], 'way_out': not first})
            try:
                part.run()
            except _Pause as pause:
                if pause.why != 'auth':
                    raise _Pause(pause.why, name) from None
                trouble[name] = 'auth'
                bridge.expired.add(name)
                tried = False
                continue
            except (Exception, SystemExit) as e:
                result('failed', _text(e))
                failed = True
                continue
            if part.failed:
                failed = True
            else:
                if part.have and first and job['quality'] == 'hifi':
                    store.mark_best(part.have['uri'])
                if job['kind'] == 'track':
                    store.set_source(job['id'], name)
                return
    except bridge.NotReady as e:
        raise _Pause(e.why, e.service) from None
    closed = [name for name in signed_in if trouble.get(name) == 'auth']
    if closed == signed_in:
        store.forget_failure(job['id'], song['id'])
        raise _Pause('auth', closed[0])
    if have:  # nothing better arrived, but it is there
        return result('exists')
    if not tried and closed:
        titles = ', '.join(bridge.service(name).TITLE for name in closed)
        result('failed', both(f'No está en tus otros servicios. Entra otra vez en {titles} y toca Reintentar.',
                              f'Your other services do not have it. Sign in to {titles} again and tap Try again.'))
    elif not tried and trouble:
        result('failed', matching.explain(trouble))
    elif not tried:
        result('failed', both('Ninguno de tus servicios la tiene', 'None of your services has it'))


def _candidates(hits, song, services, trouble, quality):
    """Who can give the song, the best first. An artist's songs bring it known; only if those fail is it asked again."""
    given = set()
    for name, track, *offer in song.get('order', ()):
        if name in services and trouble.get(name) != 'auth':
            given.add((name, track))
            yield name, {'id': track, 'quality': offer}
    for name, found in matching.find(hits, song, services, trouble, quality):
        if (name, found['id']) not in given:
            yield name, found


def _in_music(store, job, song, hits):
    """This song from an earlier time, whatever service it came from."""
    for hit in hits:
        if job['place'] != 'library':
            have = store.find_in_playlist(hit['isrc'], job['place'], song['times'])
        else:
            have = store.find_copy(hit['isrc'], song['album'], '') or song.get('alone') and store.find_recording(hit['isrc'])
        if have:
            return have
    return None


def _enough(job, song, have, services):
    """Whether the copy in Music will do without asking anybody."""
    if job['quality'] != 'hifi':
        return True
    known = next((one for one in song.get('order', ()) if one[0] in services), None)
    if known:  # an artist: the services are already compared
        return not _better(known[0], known[1], known[2:], have)
    return have['quality'] == 'hifi'


def _rank(have):
    """The real (bits, kHz) of a copy. Older ones only say what was asked for: 'hifi' is taken as the best."""
    return (have['bits'], have['khz']) if have['bits'] else (99, 0) if have['quality'] == 'hifi' else (16, 44.1)


def _better(name, track_id, offer, have):
    """Whether a service offers more than the copy in Music. `offer` is (bits, kHz), or None when it did not say."""
    if offer is None:
        return have['quality'] != 'hifi'
    if have['quality'] == 'hifi' and (have['service'], have['track_id'].split('#')[0]) == (name, str(track_id)):
        return False  # it is that very one
    if tuple(offer) > _rank(have) and name == 'tidal' and _rank(have)[0] > 16:  # its catalogue does not say the kHz
        offer = abq.real_quality(track_id) or offer
    return tuple(offer) > _rank(have)


def _text(error):
    return bridge.hide_addresses(error) or type(error).__name__


class _Job:
    def __init__(self, store, host, job, listed=None):
        """`listed`: the song, when it was compared between services."""
        self.store, self.host, self.job, self.listed = store, host, job, listed or {}
        self.failed, self.have = False, None  # `have`: the copy in Music that was good enough
        self.service = bridge.service(job['service'])
        self.title = self.service.TITLE
        self.songs, self.seen, self.problems = 0, [], []

    def run(self):
        from orpheus.core import orpheus_core_download
        from orpheus.music_downloader import Downloader
        from utils.models import DownloadTypeEnum, MediaIdentification, ModuleModes
        job = self.job
        if not self.service.has_session():
            raise _Pause('auth')
        try:
            module = self.service.module()
        except bridge.NotReady as e:
            raise _Pause(e.why) from None
        bridge.orpheus().settings['global']['general']['download_quality'] = job['quality']
        self.service.set_quality(job['quality'])
        folder = bridge.downloads()  # finished songs go to Music: anything here is a leftover
        shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(folder)

        info, extra = self._open(module)
        if not self.listed:
            self.store.set_song_count(job['id'], self.songs)

        # OrpheusDL only prints why an album cannot be opened, so it is opened here and
        # handed over. That also saves asking Qobuz twice.
        getter = {'album': 'get_album_info', 'playlist': 'get_playlist_info'}.get(job['kind'])
        original = getattr(module, getter) if getter else None
        download, count_failure = Downloader.download_track, Downloader._count_track_failure
        work = self

        def download_song(self, track_id, *args, **kwargs):
            return work.song(lambda song: download(self, song, *args, **kwargs), str(track_id),
                             kwargs.get('track_index') or 0, kwargs.get('extra_kwargs') or {})

        def note_failure(self, reason, *args, **kwargs):
            work.problems.append(str(reason))
            return count_failure(self, reason, *args, **kwargs)

        Downloader.download_track, Downloader._count_track_failure = download_song, note_failure
        if getter:
            setattr(module, getter, lambda media_id, **kwargs:
                    info if str(media_id) == job['media_id'] else original(media_id, **kwargs))
        try:
            orpheus_core_download(
                bridge.orpheus(),
                {job['service']: [MediaIdentification(DownloadTypeEnum[job['kind']], job['media_id'], extra)]},
                {ModuleModes.covers: None, ModuleModes.lyrics: None, ModuleModes.credits: None},
                'default', folder, use_ansi_colors=False)
        finally:
            Downloader.download_track, Downloader._count_track_failure = download, count_failure
            if getter:
                setattr(module, getter, original)

        if not self.seen and job['artist_filter']:
            return 'skipped', ''
        if len(self.seen) < self.songs:
            missing = self.songs - len(self.seen)
            return 'failed', both(f'Faltaron {missing} canciones', f'{missing} songs are missing')
        return 'done', ''

    def _open(self, module):
        """The album or playlist page, and what OrpheusDL needs along with the id."""
        job = self.job
        try:
            if job['kind'] == 'track':
                self.songs = 1
                return None, {'data': {job['media_id']: self.service.track_row(job['media_id'])}}
            if job['kind'] == 'album':
                info = module.get_album_info(job['media_id'])
                promised = info and info.expected_track_count
            else:
                info = module.get_playlist_info(job['media_id'])
                promised = info and info.num_tracks_from_api
        except Exception as e:
            self._pause_if_not_the_songs_fault()
            raise RuntimeError(both(f'{self.title} no lo pudo abrir ({bridge.error_kind(e)})',
                                    f'{self.title} could not open it ({bridge.error_kind(e)})')) from None
        self.songs = len(info.tracks) if info else 0
        rows = (info.track_extra_kwargs or {}).get('data') if info else None
        if rows:  # some lists use numbers as names; songs are asked for by text
            info.track_extra_kwargs['data'] = {str(k): v for k, v in rows.items()}
        if not self.songs:
            raise RuntimeError(both(f'{self.title} no dio ninguna canción', f'{self.title} gave no songs'))
        self.songs = max(self.songs, promised or 0)
        if job['kind'] == 'album':
            info.booklet_url = None  # a PDF nobody sees here, and a refused one fails a single
        # OrpheusDL filters by the credits of the first song: an album of the artist that opens
        # with a guest would be lost.
        wanted = job['artist_filter']
        return info, {'album_artist_to_filter': wanted} if wanted and info.artist.lower() != wanted.lower() else {}

    def _pause_if_not_the_songs_fault(self):
        state = self.service.check_session()
        if state != 'ok':
            raise _Pause(state)

    def _check_cancelled(self):
        if self.store.is_cancelled(self.job['id']):
            raise _Cancelled()

    def song(self, download, track_id, position, extra):
        """One song. The return value is what OrpheusDL expects from its download_track."""
        self._check_cancelled()
        if self.host.stopping():
            raise _Pause('stopped')
        row = (extra.get('data') or {}).get(track_id) or {}
        song = self.service.song(row)
        title = song['title'] or self.job['title']
        try:
            withdrawn = self.service.withdrawn(row)
        except Exception:
            self._pause_if_not_the_songs_fault()
            withdrawn = False  # the download itself will tell
        if withdrawn and self.job['kind'] != 'album':
            other = self._same_recording(song)
            if other:
                withdrawn, song, track_id = False, other, other['id']
        source = track_id  # the id the service knows
        self.seen.append(track_id)
        times = self.listed.get('times') or self.seen.count(track_id)
        if times > 1 and self.job['place'] != 'library':
            track_id += f'#{times}'  # the same song again further down a playlist has its own place
        if self._already_have(track_id, song):
            self._result(track_id, title, 'exists')
            return 'SKIPPED'
        if withdrawn:
            self._result(track_id, title, 'failed', self.service.GONE)
            return None
        if shutil.disk_usage(bridge.downloads()).free < _ROOM:
            raise _Pause('space')

        path, reason = self._fetch(lambda: download(source))
        self._check_cancelled()
        status = 'ready'
        if path:
            try:
                if not self._deliver(path, track_id, position, song):
                    status = 'exists'
            except Exception as e:
                reason = _text(e)
            finally:
                if os.path.exists(path):
                    os.remove(path)
        self._result(track_id, title, 'failed' if reason else status, reason)
        return None if reason else path

    def _same_recording(self, song):
        """Playlists keep pointing at editions the service withdrew. The ISRC names the recording,
        so an equal one in another edition is the same song; the original album goes first."""
        if not song['isrc']:
            return None
        try:
            found = [self.service.song(row) for row in self.service.copies(song['isrc'])]
        except Exception:
            self._pause_if_not_the_songs_fault()
            return None
        return max((s for s in found if s['isrc'] == song['isrc']), default=None,
                   key=lambda s: (s['album'] == song['album'], s['album_artist'] == s['artist']))

    def _result(self, track_id, title, status, reason=''):
        self.failed = self.failed or status == 'failed'
        track_id = self.listed.get('id') or track_id  # one song, whoever is tried
        self.store.track_result(self.job['id'], track_id, title, status, reason)
        self.host.changed()

    def _copy(self, track_id, song):
        """This song in Music: from this service, or the same one of the same album from another."""
        job = self.job
        have = self.store.find_file(job['service'], track_id, job['place'])
        if have and self.host.exists(have['uri']):
            return have
        if job['place'] == 'library':
            album = song['album'] or (job['title'] if job['kind'] == 'album' else '')
            for old in self.store.files_without_album(song['isrc']):
                self.store.set_album(old['uri'], self.host.album(old['uri']) or '')
            have = self.store.find_copy(song['isrc'], album, job['service'])
        else:
            have = self.store.find_in_playlist(song['isrc'], job['place'], int((track_id.split('#') + ['1'])[1]), job['service'])
        return have if have and self.host.exists(have['uri']) else None

    def _copies(self, track_id, song):
        """What Music has that may do for this song."""
        alone = self.listed.get('alone') if self.listed else self.songs == 1 and self.job['request_kind'] in ('artist', 'label')
        found = [self._copy(track_id, song), self.store.find_recording(song['isrc']) if alone else None]  # a single already covered by an album
        return [have for have in found if have and self.host.exists(have['uri'])]

    def _already_have(self, track_id, song):
        job = self.job
        offer = self.listed.get('offer') or (song['quality'] if song.get('sure') else None)
        self.have = next((have for have in self._copies(track_id, song) if job['quality'] != 'hifi' or
                          not _better(job['service'], track_id.split('#')[0], offer, have)), None)
        return bool(self.have)

    def _fetch(self, download):
        """(path, '') or (None, reason). A second try covers a passing network hiccup."""
        for last in (False, True):
            self.problems.clear()
            try:
                value = download()
            except (Exception, SystemExit) as e:  # OrpheusDL calls exit() in some paths
                value = None
                self.problems.append(str(e) or type(e).__name__)
            if value and os.path.isfile(value):
                return value, ''
            self._pause_if_not_the_songs_fault()
            if value == 'This song is unavailable.':
                return None, both(f'{self.title} no tiene disponible esta canción', f'{self.title} does not offer this song')
            if value == 'SKIPPED':
                return None, both('OrpheusDL se saltó esta canción', 'OrpheusDL skipped this song')
            if last:
                return None, _text(self.problems[-1] if self.problems else value or both('OrpheusDL no dio el motivo', 'OrpheusDL gave no reason'))

    def _deliver(self, path, track_id, position, song):
        """Into Music. False when it turned out no better than the copy there, which stays."""
        from mutagen.flac import FLAC, FLACNoHeaderError
        from utils.download_check import download_problem
        try:
            audio = FLAC(path)
        except FLACNoHeaderError:
            raise RuntimeError(both(f'{self.title} no entregó esta canción en FLAC',
                                    f'{self.title} did not deliver this song in FLAC')) from None
        seconds = song['seconds']
        problem = download_problem(path, seconds) if seconds >= 60 else None
        if problem and 'longer' not in problem:
            raise RuntimeError(both('La canción llegó incompleta', 'The song arrived incomplete'))

        real = audio.info.bits_per_sample, audio.info.sample_rate / 1000
        self.have = next((have for have in self._copies(track_id, song) if _rank(have) >= real), None)
        if self.have:
            if not self.listed:  # there is only this service to ask
                self.store.mark_best(self.have['uri'])
            return False

        def tag(name):
            return f'{real[0]}-{real[1]:g}' if name == 'quality' else ', '.join(audio.get(name, []))

        job, name = self.job, os.path.basename(path)
        if job['place'] == 'library':
            folder, name = naming.place(tag, name)
            folder = f'{MUSIC}/{folder}'.rstrip('/')
        else:
            folder = f"{MUSIC}/{_playlist_folder(job['request_title'])}"
            digits = max(3, len(str(self.listed.get('last') or self.songs)))
            name = clean(f"{self.listed.get('position') or position:0{digits}d} - {tag('artist')} - {tag('title')}", 200) + '.flac'
        old = self._copy(track_id, song)
        try:
            uri = str(self.host.publish(path, folder, name))
        except Exception:
            trouble = self.host.trouble()
            if trouble:
                raise _Pause(trouble) from None
            raise
        self.store.save_file(job['service'], track_id, job['place'], tag('isrc') or song['isrc'], 'lossless' if self.listed.get('way_out') else job['quality'],
                             uri, tag('title'), tag('album'), *real)
        self.store.saved_in(job['request_id'], self.host.shown(folder))
        if old and old['uri'] != uri:
            if old['service'] != job['service']:
                self.store.forget_file(old['service'], old['track_id'], old['place'])
            self.host.delete(old['uri'])
            renamed = self.host.rename(uri, name)  # Android added "(1)" while both were there
            if renamed and renamed != uri:
                self.store.set_uri(uri, renamed)
                uri = renamed
        if self.listed and job['request_kind'] == 'artist':  # here a recording is kept once: the worse one of another album goes
            for worse in self.store.library_copies(song['isrc']):
                if worse['uri'] != uri and _rank(worse) < real:
                    if self.host.exists(worse['uri']):
                        self.host.delete(worse['uri'])
                    self.store.forget_file(worse['service'], worse['track_id'], worse['place'])
        return True
