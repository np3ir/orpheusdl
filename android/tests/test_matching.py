"""Which song of the services is the one Spotify lists. When in doubt, none."""
import pytest
import requests

import conftest  # noqa: F401
import bridge
import matching

SONG = {'id': 's', 'title': 'Dreams', 'artists': ['Fleetwood Mac'], 'album': 'Rumours', 'seconds': 257.8, 'explicit': False, 'position': 1}


def hit(title='Dreams', artist='Fleetwood Mac', album='Rumours', duration=257, isrc='I1', explicit=False, album_id=9):
    return {'title': title, 'artist': {'name': artist}, 'album': {'title': album, 'id': album_id}, 'duration': duration,
            'isrc': isrc, 'explicit_lyrics': explicit}


@pytest.fixture
def deezer(monkeypatch):
    answers, asked = [], []

    def get(url, params=None, timeout=None):
        asked.append(params['q'])
        answer = answers.pop(0) if answers else {'data': []}
        if isinstance(answer, Exception):
            raise answer
        reply = requests.Response()
        reply.status_code, reply.json = 200, lambda: answer
        return reply
    monkeypatch.setattr(requests, 'get', get)
    monkeypatch.setattr(matching, 'sleep', lambda s: None)
    get.answers, get.asked = answers, asked
    return get


def isrcs(deezer, *rows, **song):
    deezer.answers[:] = [{'data': list(rows)}, {'data': list(rows)}]
    return [h['isrc'] for h in matching.recordings({**SONG, **song})]


@pytest.mark.parametrize('spotify,service', [
    ('Dreams - 2004 Remaster', 'Dreams (Remastered)'), ('Dreams (feat. Nobody)', 'Dreams'), ('Corazón', 'Corazon'),
    ('Dreams - 2012 - Remaster', 'Dreams (2012 - Remaster)'), 
    ("I Love Rock 'N Roll", "I Love Rock 'N' Roll"), ('Dreams - Live at Wembley', 'Dreams (Live at Wembley)'), ('???', '???')])
def test_the_same_song_written_differently(deezer, spotify, service):
    assert isrcs(deezer, hit(service), title=spotify) == ['I1']


@pytest.mark.parametrize('wrong', [
    {'title': 'Dreams (Live)'}, {'title': 'Dreams (Remix)'}, {'title': 'Dreams (Karaoke Version)'}, {'title': 'Dreams (Acoustic)'},
    {'title': 'Dreams (Instrumental)'}, {'title': 'Dreams (Sped Up)'}, {'title': 'Dreams (Live / 2004 Remaster)'}, {'title': '!!!'},
    {'title': 'Dreams feat. X (Remix)'}, {'title': 'Dreams ft. X - Live'}, {'title': 'Dreams (feat. X / Live)'}, {'title': 'Dreams (Con Banda)'},
    {'title': 'Dreams (with Strings)'}, {'title': 'Dreams - Take 2 (2004 Remaster)'}, {'title': 'Dreams (Mono / Remastered)'},
    {'album': 'En Concierto'}, {'album': None}, {'duration': None}, {'artist': None},
    {'artist': 'Karaoke Stars'}, {'duration': 262}, {'duration': 261, 'album': 'Best Of'}, {'explicit': True}, {'album': 'Live in Boston'}, {'album': 'Karaoke Hits'}])
def test_another_version_is_not_the_song(deezer, wrong):
    assert isrcs(deezer, hit(**wrong)) == []


def test_the_same_album_allows_a_longer_silence_at_the_end(deezer):
    assert isrcs(deezer, hit(duration=261)) == ['I1']


def test_live_on_spotify_does_not_give_the_studio_song(deezer):
    assert isrcs(deezer, hit(), title='Dreams - Live') == []
    assert isrcs(deezer, hit(album='Best Of'), album='Live in Boston') == []


def test_other_scripts_and_parts_are_told_apart(deezer):
    assert isrcs(deezer, hit('ぱぱ'), title='はは') == [] and isrcs(deezer, hit('はは'), title='はは') == ['I1']
    assert isrcs(deezer, hit('दाल'), title='दिल') == []
    assert isrcs(deezer, hit('Suite - Part 2 (Remastered)'), title='Suite - Part 1 (Remastered)') == []


def test_a_guest_written_with_with(deezer):
    assert isrcs(deezer, hit(), title='Dreams (with Someone)', artists=['Fleetwood Mac', 'Someone']) == ['I1']


def test_same_album_first_and_each_recording_once(deezer):
    rows = [hit(isrc='A', album='Best Of'), hit(isrc='A', album='Hits'), hit(isrc='B')]
    assert isrcs(deezer, *rows) == ['B', 'A']


def test_any_credited_artist_and_ampersand(deezer):
    assert isrcs(deezer, hit(artist='Joan Jett & the Blackhearts'), artists=['Joan Jett and The Blackhearts']) == ['I1']
    assert isrcs(deezer, hit(artist='B'), artists=['A', 'B']) == ['I1']


def test_a_failing_network_is_not_a_missing_song(deezer):
    deezer.answers[:] = [requests.ConnectionError()]
    with pytest.raises(bridge.NotReady) as e:
        matching.recordings(SONG)
    assert (e.value.why, e.value.service) == ('network', 'deezer')
    full = {'error': {'code': 4, 'message': 'Quota limit exceeded'}}
    deezer.answers[:] = [full, {'data': [hit()]}]
    assert matching.recordings(SONG)[0]['isrc'] == 'I1'
    deezer.answers[:] = [full] * 9
    with pytest.raises(bridge.NotReady) as e:
        matching.recordings(SONG)
    assert e.value.why == 'busy'


def test_a_song_the_search_cannot_answer_does_not_stop_the_queue(monkeypatch):
    monkeypatch.setattr(matching, 'sleep', lambda s: None)
    down = []

    def get(url, params=None, timeout=None):
        reply = requests.Response()
        reply.status_code = 500 if down or params else 200
        reply.json = dict
        return reply
    monkeypatch.setattr(requests, 'get', get)
    assert matching.recordings(SONG) == []
    down.append(1)
    with pytest.raises(bridge.NotReady):
        matching.recordings(SONG)


# In the services

class Service:
    TITLE = 'Fake'
    best = 'hifi'

    def __init__(self, songs=(), albums=None, error=None, state='ok'):
        self.songs, self.albums, self.error, self.state = list(songs), albums or {}, error, state

    def copies(self, isrc):
        if self.error:
            raise self.error
        return [s for s in self.songs if s['isrc'] in (isrc, 'ANY')]

    def song(self, row): return row
    def check_session(self): return self.state
    def quality(self, asked): return self.best if asked == 'hifi' else asked
    def single(self, kind, media_id): return self.albums[media_id]


def row(i, isrc, album='Rumours', album_id='al', artist='Fleetwood Mac', artist_id='ar', hires=False):
    return {'id': i, 'quality': hires if isinstance(hires, tuple) else (24, 96.0) if hires else (16, 44.1), 'isrc': isrc, 'title': 'Dreams', 'album': album, 'album_id': album_id, 'artist': artist, 'artist_id': artist_id,
            'album_artist': artist, 'seconds': 257}


@pytest.fixture
def services(monkeypatch):
    found = {}
    monkeypatch.setattr(bridge, 'service', found.__getitem__)
    monkeypatch.setattr(bridge, 'expired', set())
    monkeypatch.setattr(matching.abq, 'real_quality', lambda i: None)
    monkeypatch.setattr(matching, 'recordings', lambda song: [] if song['id'] == '?' else [{'isrc': song['id'], 'album_id': 'dz'}])
    return found


def test_find_goes_in_order_and_ignores_other_recordings(services):
    services.update(qobuz=Service([row('q', 'ANY')]), tidal=Service([row('t2', 'I1', 'Best Of'), row('t', 'I1')]), deezer=Service([row('d', 'I1')]))
    found = matching.find([{'isrc': 'I1'}], SONG, ['qobuz', 'tidal', 'deezer'], {})
    assert [(name, s['id']) for name, s in found] == [('tidal', 't'), ('deezer', 'd')]


def test_a_closed_session_is_left_out_and_the_rest_go_on(services):
    services.update(qobuz=Service(error=RuntimeError(), state='auth'), tidal=Service([row('t', 'I1')]))
    trouble = {}
    assert [n for n, _ in matching.find([{'isrc': 'I1'}], SONG, ['qobuz', 'tidal'], trouble)] == ['tidal']
    assert trouble == {'qobuz': 'auth'} and bridge.expired == {'qobuz'}


def test_no_network_stops_the_search(services):
    services.update(qobuz=Service(error=RuntimeError(), state='network'), tidal=Service([row('t', 'I1')]))
    with pytest.raises(bridge.NotReady) as e:
        list(matching.find([{'isrc': 'I1'}], SONG, ['qobuz', 'tidal'], {}))
    assert (e.value.why, e.value.service) == ('network', 'qobuz')


def listing(ids, kind='album', title='Rumours', artist='Fleetwood Mac'):
    return {'kind': kind, 'id': 'L', 'title': title, 'artist': artist,
            'songs': [{**SONG, 'id': i, 'seconds': 100.5, 'position': n + 1} for n, i in enumerate(ids)]}


def test_the_album_must_have_the_same_songs(services):
    ids = ['a', 'b', 'c']
    rows = [row(i, i, album_id=al) for i in ids for al in ('more', 'fewer', 'same')]
    size = {'more': ('Rumours', 'F', 4, 401), 'fewer': ('Rumours', 'F', 2, 200), 'same': ('Rumours', 'F', 3, 300)}
    services.update(qobuz=Service([r for r in rows if r['album_id'] != 'same'], size), tidal=Service(rows, size))
    assert matching.resolve(listing(ids), ['qobuz', 'tidal']) == ('tidal', 'album', 'same')
    assert matching.resolve(listing(ids), ['qobuz']) is None


def test_an_album_of_the_same_size_with_other_songs_is_not_it(services):
    rows = [row('a', 'a', album_id='x'), row('b', 'b', album_id='y'), row('c', 'c', album_id='x')]
    services.update(qobuz=Service(rows, {'x': ('Rumours', 'F', 3, 300), 'y': ('Rumours', 'F', 3, 300)}))
    assert matching.resolve(listing(['a', 'b', 'c']), ['qobuz']) is None
    long = [row(i, i, album_id='x') for i in 'abc']
    services.update(qobuz=Service(long, {'x': ('Rumours', 'F', 3, 700)}))
    assert matching.resolve(listing(['a', 'b', 'c']), ['qobuz']) is None


def test_a_closed_session_does_not_stop_the_album_song_by_song(services):
    services.update(qobuz=Service(error=RuntimeError(), state='auth'), tidal=Service())
    assert matching.resolve(listing(['a', 'b']), ['qobuz', 'tidal']) is None
    with pytest.raises(ValueError, match='Entra otra vez'):
        matching.resolve(listing(['a', 'b']), ['qobuz'])


def test_the_artist_is_the_one_most_songs_agree_on(services):
    ids = list('abcdef')
    rows = [row(i, i, artist_id='good') for i in 'abcde'] + [row('f', 'f', artist_id='other')]
    services.update(qobuz=Service([row('a', 'a', artist_id='other')]), tidal=Service(rows))
    assert matching.resolve(listing(ids, 'artist', 'Fleetwood Mac'), ['qobuz', 'tidal']) == ('tidal', 'artist', 'good')


def test_two_artists_with_the_same_name_are_not_mixed(services):
    rows = [row(i, i, artist_id=who) for i, who in zip('abcd', ('one', 'one', 'two', 'two'))]
    services.update(qobuz=Service(rows))
    with pytest.raises(ValueError):
        matching.resolve(listing('abcd', 'artist', 'Fleetwood Mac'), ['qobuz'])


def test_an_artist_with_few_songs_needs_the_same_name(services):
    services.update(qobuz=Service([row('a', 'a', artist='Somebody', artist_id='x')]))
    with pytest.raises(ValueError):
        matching.resolve(listing('a', 'artist', 'Fleetwood Mac'), ['qobuz'])
    services.update(qobuz=Service([row('a', 'a', artist_id='x')]))
    assert matching.resolve(listing('a', 'artist', 'Fleetwood Mac'), ['qobuz']) == ('qobuz', 'artist', 'x')


def test_one_song(services):
    services.update(qobuz=Service(), tidal=Service([row('t', 'a')]))
    assert matching.resolve(listing('a', 'track'), ['qobuz', 'tidal']) == ('tidal', 'track', 't')
    with pytest.raises(ValueError, match='Ninguno'):
        matching.resolve(listing('a', 'track'), ['qobuz'])
    with pytest.raises(ValueError, match='seguridad'):
        matching.resolve(listing('?', 'track'), ['qobuz'])
    assert matching.resolve(listing('a', 'playlist'), ['qobuz']) is None


# Hi-Res

HITS = [{'isrc': 'I1'}, {'isrc': 'I2'}]


def order(services, quality, hits=HITS, trouble=None):
    return [(name, s['id']) for name, s in matching.find(hits, SONG, list(services), {} if trouble is None else trouble, quality)]


def test_hi_res_goes_to_whoever_has_it_and_cd_stays_as_the_way_out(services):
    services.update(qobuz=Service([row('q', 'I1')]), tidal=Service([row('t', 'I1', hires=True)]), deezer=Service([row('d', 'I1')]))
    assert order(services, 'hifi') == [('tidal', 't'), ('qobuz', 'q'), ('deezer', 'd')]
    assert order(services, 'lossless') == [('qobuz', 'q'), ('tidal', 't'), ('deezer', 'd')]


def test_hi_res_in_two_services_keeps_the_usual_order(services):
    services.update(qobuz=Service([row('q', 'I1', hires=True)]), tidal=Service([row('t', 'I1', hires=True)]))
    assert next(matching.find(HITS, SONG, ['qobuz', 'tidal'], {}, 'hifi'))[0] == 'qobuz'


def test_hi_res_under_another_code_or_another_album_of_the_same_service(services):
    services.update(qobuz=Service([row('q', 'I1'), row('q2', 'I2', hires=True)]))
    assert order(services, 'hifi') == [('qobuz', 'q2'), ('qobuz', 'q')]
    services.update(qobuz=Service([row('cd', 'I1'), row('hi', 'I1', 'Best Of', hires=True)]))
    assert order(services, 'hifi') == [('qobuz', 'hi')] and order(services, 'lossless') == [('qobuz', 'cd')]


def test_a_service_that_closes_meanwhile_is_not_the_way_out(services):
    services.update(qobuz=Service([row('q', 'I1')]), tidal=Service([row('t', 'I1', hires=True)]))
    trouble = {}
    found = matching.find(HITS, SONG, ['qobuz', 'tidal'], trouble, 'hifi')
    assert next(found)[0] == 'tidal'
    trouble['qobuz'] = 'auth'
    assert list(found) == []


def test_the_best_real_quality_wins_and_tidal_is_asked_for_its_own(services, monkeypatch):
    asked = []
    monkeypatch.setattr(matching.abq, 'real_quality', lambda i: asked.append(i) or real)
    services.update(tidal=Service([row('t', 'I1', hires=True)]), qobuz=Service([row('q', 'I1', hires=(24, 96.0))]))
    for real, first in (((24, 192.0), 'tidal'), ((24, 48.0), 'qobuz'), (None, 'tidal')):  # None: it could not tell
        assert order({'tidal': 1, 'qobuz': 1}, 'hifi')[0][0] == first
    assert asked == ['t'] * 3
    services.update(qobuz=Service([row('q', 'I1')]))  # nothing to decide
    assert order({'tidal': 1, 'qobuz': 1}, 'hifi')[0][0] == 'tidal' and len(asked) == 3
    services.update(qobuz=Service([row('q', 'I1', hires=(24, 192.0))]))
    real = (24, 96.0)
    assert order({'tidal': 1, 'qobuz': 1}, 'hifi')[0][0] == 'qobuz'


def test_the_song_of_the_link_goes_first_unless_another_is_better(services):
    own = {**row('mine', 'I1', 'Live'), 'service': 'qobuz'}
    services.update(tidal=Service([row('t', 'I1')]), qobuz=Service([row('q', 'I1')]), deezer=Service([row('d', 'I1')]))
    services['deezer'].best = 'lossless'
    song = {**SONG, 'isrc': 'I1', 'own': own}

    def names(quality, hits=HITS):
        return [(n, s['id']) for n, s in matching.find(hits, song, ['tidal', 'qobuz', 'deezer'], {}, quality)]
    assert names('lossless')[0] == names('hifi')[0] == ('qobuz', 'mine')
    assert names('hifi', []) == names('lossless', []) == [('qobuz', 'mine')]  # it has no code
    assert names('hifi')[-1] == ('deezer', 'd')
    services.update(tidal=Service([row('t', 'I1', hires=True)]))
    assert names('hifi')[:2] == [('tidal', 't'), ('qobuz', 'mine')] and names('lossless')[0] == ('qobuz', 'mine')
    own['service'] = 'deezer'
    assert names('hifi')[:2] == [('tidal', 't'), ('deezer', 'mine')]


def test_a_song_with_its_code_is_not_searched():
    assert matching.recordings({**SONG, 'isrc': 'I9'}) == [{'isrc': 'I9', 'album_id': ''}]
    assert matching.recordings({**SONG, 'isrc': ''}) == []


def test_what_quality_each_service_says():
    import service_deezer, service_qobuz, service_tidal
    cd, best = (16, 44.1), {'maximum_bit_depth': 24, 'maximum_sampling_rate': 192.0}
    assert service_qobuz.song({'hires_streamable': True, **best})['quality'] == (24, 192.0)
    assert service_qobuz.song({'hires_streamable': False, **best})['quality'] == cd
    assert service_qobuz.song(best)['quality'] == (24, 192.0)
    assert service_qobuz.song({})['quality'] == cd
    assert service_tidal.song({'mediaMetadata': {'tags': ['LOSSLESS', 'HIRES_LOSSLESS']}})['quality'] == (24, 96.0)
    assert service_tidal.song({'mediaMetadata': {'tags': ['LOSSLESS']}})['quality'] == service_tidal.song({})['quality'] == cd
    assert service_deezer.song({})['quality'] == cd
