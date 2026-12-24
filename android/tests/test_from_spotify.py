"""A Spotify link in the queue: each song comes from the first service that has it."""
import sqlite3

import conftest
from conftest import run
from store import Store
from test_worker import WORLD

# Two services. CATALOG says which songs each one has; the song's Spotify id is 's<n>' and its ISRC 'ISRC<n>'.
SERVICES = '''
import abq, catalog, matching, spotify
abq.PREFER = ('qobuz', 'tidal', 'deezer')
CATALOG = {'qobuz': {'1', '2'}, 'tidal': {'2', '3'}}
HIRES = set()  # (service, song)
states, looked = {'qobuz': 'ok', 'tidal': 'ok'}, []
bridge.orpheus().loaded_modules['tidal'] = module
for name in ('qobuz', 'tidal'):
    def fake(name, sv):
        def copies(isrc):
            looked.append((name, isrc))
            if states[name] != 'ok': raise RuntimeError('refused')
            return [{**song(i), 'quality': (24, 96.0) if (name, i) in HIRES else (16, 44.1)} for i in CATALOG[name] if 'ISRC' + i == isrc]
        sv.has_session = lambda: states[name] != 'out'
        sv.check_session = lambda: states[name] if states[name] != 'out' else 'auth'
        sv.module = lambda: module
        sv.set_quality = lambda q: None
        sv.quality = lambda q: q
        sv.copies = copies
        sv.track_row = lambda i: song(i)
        sv.withdrawn = lambda row: False
        sv.song = lambda row: {'id': str(row.get('id') or ''), 'title': row.get('title') or '', 'isrc': row.get('isrc') or '', 'seconds': 1,
            'album': 'Kind of Blue', 'album_artist': 'X', 'artist': 'X', 'album_id': 'al', 'artist_id': 'ar', 'quality': row.get('quality', (16, 44.1))}
    fake(name, service(name))
service('deezer').has_session = lambda: False
matching.recordings = lambda s: [] if s['title'] == 'unknown' else [{'isrc': 'ISRC' + s['id'][1:], 'album_id': 'd'}]
def listed(ids, kind='playlist', title='Mix', **extra):
    return {'kind': kind, 'id': 'P', 'title': title, 'artist': '', 'unreadable': 0, 'listed': len(ids), 'total': len(ids),
        'songs': [{'id': i, 'title': 'unknown' if i == 's0' else 'Song ' + i[1:], 'artists': ['X'], 'album': 'Kind of Blue',
                   'seconds': 60.0, 'explicit': False, 'position': n} for n, i in enumerate(ids, 1)], **extra}
listing = listed(['s3', 's1', 's2'])
spotify.read = lambda kind, media_id: listing
LINK = 'https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M'
def add(place='folder', quality='lossless'):
    got = json.loads(worker.add(store, LINK, quality))
    if 'error' in got: return got['error']
    worker.start(store, got['request'], place); return got['request']
def names(): return sorted(f[1] for f in phone.files.values())
'''


def world(tmp_path, code):
    return run(tmp_path, WORLD + SERVICES + code)


def test_playlist_folder_keeps_the_order_and_says_where_songs_came_from(tmp_path):
    got = world(tmp_path, '''
r = add(); first = [row(r)['jobs_total'], row(r)['info']['songs']]
show([first, go(), brief(r), names(), {f[0] for f in phone.files.values()}.pop(), row(r)['sources'], row(r)['service'], requested])
''')
    assert got == [[3, 3], 'empty', ['done', 3, 0], ['001 - X - Song 3.flac', '002 - X - Song 1.flac', '003 - X - Song 2.flac'],
                   'Music/OrpheusDL/Playlists/Mix', {'qobuz': 2, 'tidal': 1}, 'spotify', ['3', '1', '2']]


def test_playlist_in_the_library(tmp_path):
    got = world(tmp_path, "r = add('library'); go(); show([brief(r), sorted(phone.files.values())[0][:2]])")
    assert got == [['done', 3, 0], ['Music/OrpheusDL/Miles Davis/Kind of Blue', '1.flac']]


def test_repeating_the_playlist_downloads_and_asks_nothing(tmp_path):
    for place in ('folder', 'library'):
        got = world(tmp_path / place, f'''
add({place!r}); go(); requested.clear(); looked.clear(); CATALOG['tidal'].add('1')
r = add({place!r}); show([go(), brief(r), row(r)['tracks_new'], requested, looked, len(phone.files)])
''')
        assert got == ['empty', ['done', 3, 0], 0, [], [], 3]


def test_same_song_twice_in_the_folder_has_two_places(tmp_path):
    got = world(tmp_path, '''
listing = listed(['s1', 's2', 's1']); r = add(); go(); one = [brief(r), names()]
requested.clear(); r = add(); go(); show([one, brief(r), requested])
''')
    assert got == [[['done', 3, 0], ['001 - X - Song 1.flac', '002 - X - Song 2.flac', '003 - X - Song 1.flac']], ['done', 3, 0], []]


def test_one_recording_under_two_spotify_ids_leaves_no_gap(tmp_path):
    got = world(tmp_path, '''
matching.recordings = lambda s: [{'isrc': 'ISRC1' if s['id'] in ('s1', 's7') else 'ISRC2', 'album_id': 'd'}]
listing = listed(['s1', 's7', 's2']); r = add(); go(); one = [brief(r), names()]; requested.clear(); add(); go(); show([one, requested])
''')
    assert got == [[['done', 3, 0], ['001 - X - Song 1.flac', '002 - X - Song 1.flac', '003 - X - Song 2.flac']], []]


def test_hi_res_from_another_service_replaces_the_cd_copy(tmp_path):
    got = world(tmp_path, '''
listing = listed(['s3']); add(); go(); CATALOG['qobuz'].add('3'); HIRES.add(('qobuz', '3')); DEEP.add('3')
r = add(quality='hifi'); go(); show([brief(r), names(), phone.deleted, row(r)['sources']])
''')
    assert got == [['done', 1, 0], ['001 - X - Song 3.flac'], ['uri1'], {'qobuz': 1}]


def test_hi_res_playlist_takes_each_song_from_whoever_has_it(tmp_path):
    got = world(tmp_path, '''
HIRES.add(('tidal', '2')); listing = listed(['s1', 's2'])
r = add(quality='hifi'); go(); show([brief(r), row(r)['sources']])
''')
    assert got == [['done', 2, 0], {'qobuz': 1, 'tidal': 1}]


def test_hi_res_that_fails_falls_back_to_the_cd_of_another_service(tmp_path):
    got = world(tmp_path, '''
HIRES.add(('tidal', '2')); listing = listed(['s2'])
def action(self, i):
    if len(requested) <= 2: raise RuntimeError('broken')
    return get_song(self, i)
r = add(quality='hifi'); go(); show([brief(r), row(r)['sources']])
''')
    assert got == [['done', 1, 0], {'qobuz': 1}]


def test_a_service_error_is_not_told_as_a_missing_song(tmp_path):
    got = world(tmp_path, '''
def broken(isrc): raise KeyError('x')
service('qobuz').copies = broken; listing = listed(['s1']); r = add(); go(); show(store.failures(r)[0]['reason'])
''')
    assert 'Qobuz' in got and 'KeyError' in got and 'Reintentar' in got


def test_songs_that_fail_say_why_and_do_not_stop_the_rest(tmp_path):
    got = world(tmp_path, '''
listing = listed(['s0', 's9', 's1']); r = add(); go()
show([brief(r), [[f['title'], f['reason']] for f in store.failures(r)]])
''')
    assert got[0] == ['done_with_failures', 1, 2]
    assert got[1][0][0] == 'unknown' and 'seguridad' in got[1][0][1] and '\x1f' in got[1][0][1]
    assert got[1][1][0] == 'Song 9' and 'Ninguno' in got[1][1][1]


def test_retry_only_repeats_the_failed_ones(tmp_path):
    got = world(tmp_path, '''
listing = listed(['s1', 's9']); r = add(); go(); requested.clear(); CATALOG['tidal'].add('9')
store.retry_request(r); go(); show([brief(r), requested, row(r)['sources']])
''')
    assert got == [['done', 2, 0], ['9'], {'qobuz': 1, 'tidal': 1}]


def test_a_song_that_fails_in_one_service_is_tried_in_the_next(tmp_path):
    got = world(tmp_path, '''
listing = listed(['s2']); broken = []
def action(self, i):
    if len(requested) <= 2: raise RuntimeError('broken')
    return get_song(self, i)
r = add(); go(); show([brief(r), len(requested), row(r)['sources']])
''')
    assert got == [['done', 1, 0], 3, {'tidal': 1}]


def test_a_session_that_closes_half_way_leaves_the_others_working(tmp_path):
    got = world(tmp_path, '''
listing = listed(['s1', 's2', 's3']); real = get_song
def action(self, i):
    states['qobuz'] = 'auth'; return get_song(self, i)
r = add(); result = go(); before = [result, brief(r), store.failures(r), sorted(bridge.expired)]
states['qobuz'] = 'ok'; bridge.expired.clear(); r2 = None; show(before)
''')
    assert got == ['empty', ['done', 3, 0], [], ['qobuz']]


def test_a_song_only_the_closed_service_may_have_says_so(tmp_path):
    got = world(tmp_path, '''
listing = listed(['s1']); r = add(); states['qobuz'] = 'auth'; go(); show([brief(r), store.failures(r)[0]['reason']])
''')
    assert got[0] == ['failed', 0, 1] and 'Qobuz' in got[1] and 'Entra' in got[1]


def test_with_every_session_closed_the_queue_waits(tmp_path):
    got = world(tmp_path, '''
r = add(); bridge.expired.update(['qobuz', 'tidal']); first = [go(), brief(r)]
bridge.expired.clear(); show([first, go(), brief(r)])
''')
    assert got == [['auth:qobuz', ['waiting', 0, 0]], 'empty', ['done', 3, 0]]


def test_without_network_the_queue_waits_and_goes_on_where_it_was(tmp_path):
    got = world(tmp_path, '''
def action(self, i):
    states['qobuz'] = 'network'; return get_song(self, i)
listing = listed(['s1', 's2']); r = add(); first = [go(), brief(r)]
action = get_song; states['qobuz'] = 'ok'; show([first, go(), brief(r), requested])
''')
    assert got == [['network:qobuz', ['waiting', 1, 0]], 'empty', ['done', 2, 0], ['1', '2']]


def test_cancel_and_stop(tmp_path):
    got = world(tmp_path, '''
def action(self, i): store.cancel_request(r); return get_song(self, i)
r = add(); a = [go(), brief(r)[0], len(phone.files)]
action = get_song; phone.stop_after = 1; store.retry_request(r); b = go(); phone.stop_after = None; show([a, b, go(), brief(r)])
''')
    assert got == [['empty', 'cancelled', 0], 'stopped', 'empty', ['done', 3, 0]]


def test_with_one_service_album_track_and_artist_become_a_normal_request(tmp_path):
    got = world(tmp_path, '''
states['qobuz'] = 'out'
catalog.expand = lambda name, kind, media_id, quality: {'title': 'Found', 'artist': 'X', 'songs': 3, 'listed': 1, 'total': 1, 'bytes': 1,
    'albums': [{'id': 'A', 'title': 'Disc', 'artist': 'X'}]}
out = []
for kind in ('track', 'album', 'artist'):
    matching.resolve = lambda l, s, kind=kind: ('tidal', kind, 'A')
    listing = listed(['s1'], kind); x = row(add()); out.append([x['service'], x['kind'], x['media_id'], x['by_song']])
show(out)
''')
    assert got == [['tidal', 'track', 'A', 0], ['tidal', 'album', 'A', 0], ['tidal', 'artist', 'A', 0]]


def test_an_album_no_service_has_whole_goes_song_by_song(tmp_path):
    got = world(tmp_path, '''
matching.resolve = lambda l, s: None
listing = listed(['s1', 's3'], 'album', 'Disc'); r = json.loads(worker.add(store, LINK, 'lossless'))['request']
go(); show([row(r)['kind'], brief(r), row(r)['sources'], {f[0] for f in phone.files.values()}.pop()])
''')
    assert got == ['album', ['done', 2, 0], {'qobuz': 1, 'tidal': 1}, 'Music/OrpheusDL/Miles Davis/Kind of Blue']


def test_what_cannot_be_added_is_explained(tmp_path):
    got = world(tmp_path, '''
states.update(qobuz='out', tidal='out'); out = [add()]
states.update(qobuz='ok'); listing = listed([]); out.append(add())
def no(*a): raise bridge.NotReady('busy', 'deezer')
listing = listed(['s1']); matching.resolve = no; out.append(add()); show(out)
''')
    assert 'Primero entra en alguno de tus servicios' in got[0] and 'canciones' in got[1] and 'Deezer pide esperar' in got[2]
    assert all('\x1f' in text for text in got)


def test_a_0_5_database_keeps_everything(tmp_path):
    path = str(tmp_path / 'queue.db')
    old = sqlite3.connect(path)
    old.executescript((conftest.FIXTURES / 'queue_0_5.sql').read_text())
    old.execute("INSERT INTO request VALUES (1, 'tidal', 'album', 'A', 'Discos', 'lossless', 'active', '{}')")
    old.execute("INSERT INTO job VALUES (1, 1, 'album', 'A', 'Uno', 'X', NULL, 'library', 2, 'done', '')")
    old.execute("INSERT INTO job VALUES (2, 1, 'album', 'B', 'Dos', 'X', NULL, 'library', 0, 'waiting', '')")
    old.execute("INSERT INTO track VALUES (1, '7', 'Song', 'ready', '')")
    old.execute("INSERT INTO file VALUES ('tidal', '7', 'library', 'ISRC7', 'lossless', 'uri7', 'Song', 'Uno')")
    old.commit()
    old.close()
    for _ in range(2):
        s = Store(path)
        assert s.snapshot()[0]['tracks_ready'] == 1 and s.snapshot()[0]['sources'] == {}
        assert s.find_file('tidal', '7', 'library')['uri'] == 'uri7'
        s.close()
    assert Store(path).next_job()['media_id'] == 'B'
