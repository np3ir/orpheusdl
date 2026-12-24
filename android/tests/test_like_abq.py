"""With several services signed in, every link is compared between them, as the owner's PC tool abq does."""
from conftest import run
from test_from_spotify import SERVICES
from test_worker import WORLD

LINKS = '''
abq.PREFER = ('tidal', 'qobuz', 'deezer')
matching.recordings = lambda s: [{'isrc': s['isrc'], 'album_id': ''}] if s.get('isrc') else []
def ask_link(link, quality='hifi', place='folder'):
    got = json.loads(worker.add(store, link, quality))
    if 'error' in got: return got['error']
    worker.start(store, got['request'], place); return got['request']
ALBUM, LIST = 'https://open.qobuz.com/album/A', 'https://open.qobuz.com/playlist/7'
ARTIST, LABEL = 'https://open.qobuz.com/artist/5', 'https://www.qobuz.com/us-en/label/x/download-streaming-albums/9'
CATALOG.update(qobuz={'1', '2', '3'}, tidal={'2', '3'}); HIRES.add(('tidal', '2'))
def sources(): return [f['service'] for f in store._rows('SELECT service FROM file ORDER BY isrc')]
def disco(ids):
    catalog.expand = lambda name, kind, media_id, quality: {'title': 'Name', 'artist': '', 'songs': 3, 'listed': len(ids), 'total': len(ids),
        'bytes': 1, 'albums': [{'id': i, 'title': 'Disc', 'artist': 'X'} for i in ids]}
'''


def world(tmp_path, code):
    return run(tmp_path, WORLD + SERVICES + LINKS + code)


def test_an_album_link_takes_each_song_from_whoever_has_it_best(tmp_path):
    got = world(tmp_path, '''
r = ask_link(ALBUM); show([go(), brief(r), row(r)['service'], row(r)['sources'], row(r)['by_song'], sources()])
''')
    assert got == ['empty', ['done', 3, 0], 'qobuz', {'qobuz': 2, 'tidal': 1}, 1, ['qobuz', 'tidal', 'qobuz']]


def test_in_cd_quality_the_service_of_the_link_goes_first_and_the_rest_help(tmp_path):
    got = world(tmp_path, '''
def action(self, i):
    if i == '3' and requested.count('3') < 3: raise RuntimeError('broken')
    return get_song(self, i)
r = ask_link(ALBUM, 'lossless'); go(); show([brief(r), row(r)['sources']])
''')
    assert got == [['done', 3, 0], {'qobuz': 2, 'tidal': 1}]


def test_a_playlist_link_keeps_its_order_and_songs_without_a_code(tmp_path):
    got = world(tmp_path, '''
info = an_album(['3', '1', '3']); info.track_extra_kwargs['data']['1']['isrc'] = ''
playlists['7'] = PlaylistInfo(name='Mine', creator='', tracks=['3', '1', '3'], release_year=2020, track_extra_kwargs=info.track_extra_kwargs)
r = ask_link(LIST); go(); one = [brief(r), names(), row(r)['kind']]
requested.clear(); r = ask_link(LIST); go(); show([one, brief(r), requested])
''')
    assert got == [[['done', 3, 0], ['001 - X - Song 3.flac', '002 - X - Song 1.flac', '003 - X - Song 3.flac'], 'playlist'], ['done', 3, 0], []]


def test_with_one_service_nothing_is_compared(tmp_path):
    got = world(tmp_path, '''
states['tidal'] = 'out'; service('qobuz').single = lambda kind, i: ('Disc', 'X', 3, 3)
r = ask_link(ALBUM); go(); show([brief(r), row(r)['by_song'], looked])
''')
    assert got == [['done', 3, 0], 0, []]


def test_a_label_opens_each_album_and_compares_its_songs(tmp_path):
    got = world(tmp_path, '''
disco(['A', 'B']); albums['B'] = an_album(['4', '5']); CATALOG['tidal'].add('4')
def action(self, i):
    if i == '5': raise RuntimeError('broken')
    return get_song(self, i)
r = ask_link(LABEL); first = row(r)['jobs_total']; go()
show([first, brief(r), sources(), row(r)['jobs_done'], [f['title'] for f in store.failures(r)]])
''')
    assert got == [2, ['done_with_failures', 4, 1], ['qobuz', 'tidal', 'qobuz', 'qobuz'], 2, ['Song 5']]


def test_a_label_album_goes_on_after_a_pause(tmp_path):
    got = world(tmp_path, '''
disco(['A']); phone.stop_after = 1; r = ask_link(LABEL); a = [go(), brief(r)]
phone.stop_after = None; show([a, go(), brief(r), row(r)['tracks_new'], requested])
''')
    assert got == [['stopped', ['waiting', 1, 0]], 'empty', ['done', 3, 0], 3, ['1', '2', '3']]


ARTISTS = '''
disco(['A'])
def one(i, *order): return {'id': 'ISRC' + i, 'title': 'Song ' + i, 'artists': ['X'], 'album': '', 'seconds': 60, 'explicit': False,
    'position': 1, 'isrc': 'ISRC' + i, 'order': [list(o) for o in order]}
FOUND = [one('1', ('qobuz', '1', 16, 44.1)), one('2', ('tidal', '2', 24, 96.0), ('qobuz', '2', 16, 44.1)), one('3', ('tidal', '3', 16, 44.1))]
asked = []
def artist(source, media_id, services, quality, check):
    asked.append([source, media_id, services, quality]); check(); return FOUND, 0
abq.artist = artist
'''


def test_an_artist_is_compared_first_and_then_goes_song_by_song(tmp_path):
    got = world(tmp_path, ARTISTS + '''
r = ask_link(ARTIST); a = [row(r)['comparing'], row(r)['jobs_total'], row(r)['info']['songs']]
go(); show([a, asked, brief(r), row(r)['comparing'], row(r)['jobs_total'], row(r)['sources'], row(r)['info']['songs'], sources(), looked])
''')
    assert got == [[1, 1, 3], [['qobuz', '5', ['tidal', 'qobuz'], 'hifi']], ['done', 3, 0], 0, 3, {'qobuz': 1, 'tidal': 2}, 3,
                   ['qobuz', 'tidal', 'tidal'], []]


def test_an_artist_again_downloads_only_what_is_missing_or_better(tmp_path):
    got = world(tmp_path, ARTISTS + '''
DEEP.add('2')
ask_link(ARTIST, 'lossless'); go(); requested.clear(); ask_link(ARTIST, 'lossless'); go(); again = list(requested)
ask_link(ARTIST); go(); better = list(requested); requested.clear(); ask_link(ARTIST); go(); show([again, better, requested])
''')
    assert got == [[], ['2'], []]


def test_an_artist_song_that_fails_everywhere_known_is_searched_in_the_rest(tmp_path):
    got = world(tmp_path, ARTISTS + '''
FOUND[:] = [one('2', ('qobuz', '2', 16, 44.1))]
def action(self, i):
    if len(requested) <= 2: raise RuntimeError('broken')
    return get_song(self, i)
r = ask_link(ARTIST); go(); show([brief(r), row(r)['sources']])
''')
    assert got == [['done', 1, 0], {'tidal': 1}]


def test_comparing_an_artist_waits_for_the_network_and_goes_on_without_a_closed_service(tmp_path):
    got = world(tmp_path, ARTISTS + '''
why = [('network', 'tidal'), ('auth', 'tidal')]
def artist(source, media_id, services, quality, check):
    asked.append(services)
    if why: raise bridge.NotReady(*why.pop(0))
    return FOUND[:1], 2
abq.artist = artist
r = ask_link(ARTIST); a = [go(), brief(r)]; show([a, go(), brief(r), asked, sorted(bridge.expired), row(r)['info']['unread']])
''')
    assert got == [['network:tidal', ['waiting', 0, 0]], 'empty', ['done', 1, 0],
                   [['tidal', 'qobuz'], ['tidal', 'qobuz'], ['qobuz']], ['tidal'], 2]


def test_comparing_an_artist_can_be_stopped_and_cancelled(tmp_path):
    got = world(tmp_path, ARTISTS + '''
phone.stop_after = 0; r = ask_link(ARTIST); a = [go(), brief(r)]; phone.stop_after = None
def artist(source, media_id, services, quality, check): store.cancel_request(r); check(); return FOUND, 0
abq.artist = artist; show([a, go(), brief(r)])
''')
    assert got == [['stopped', ['waiting', 0, 0]], 'empty', ['cancelled', 0, 0]]


# The owner's tool itself, with three small services

REAL = '''
import abq
T = abq.tool()
T._tidal_guest_auth = lambda: None
T.time.sleep = lambda s: None
from types import SimpleNamespace as NS
down = set()
def q(i, artist=5, **x): return {'id': 'q' + i, 'isrc': 'I' + i, 'title': 'Song ' + i, 'performer': {'id': artist, 'name': 'Name' if artist == 5 else 'Other'}, 'duration': 60, 'parental_warning': False, **x}
def t(i, quality='LOSSLESS', artist='Name'): return {'id': 't' + i, 'isrc': 'I' + i, 'title': 'Song ' + i, 'audioQuality': quality, 'duration': 60, 'explicit': False,
    'artists': [{'id': 6 if artist == 'Name' else 60, 'name': artist}], 'album': {'title': 'Disc'}}
PAGES = {'A': {'title': 'Disc', 'maximum_bit_depth': 24, 'maximum_sampling_rate': 96.0, 'hires_streamable': True, 'tracks': {'items': [q('1'), q('2'), q('9', 8)]}},
         'C': {'title': 'Old', 'maximum_bit_depth': 16, 'tracks': {'items': [q('3')]}}}
class Qobuz:
    def get_album(self, i):
        if i in down: raise RuntimeError('refused')
        return PAGES[i]
    def search(self, kind, isrc, limit=3): return {'tracks': {'items': []}}
class Tidal:
    def get_tracks_by_isrc(self, isrc): return {'items': [x for x in ROWS if x['isrc'] == isrc]}
    def get_artist(self, i): return {'name': 'Name'}
    def get_artist_albums(self, i): return {'items': [{'id': 'T', 'artists': [{'id': 6}]}]}
    def get_artist_albums_ep_singles(self, i): return {'items': []}
    def get_album_items_all(self, i): return {'items': [{'item': x} for x in ROWS]}
ROWS = [t('1', 'HI_RES_LOSSLESS'), t('3', 'HI_RES_LOSSLESS'), t('4'), t('5', artist='Other')]
def fake(name, session):
    sv = service(name); sv.module = lambda: NS(session=session, search=lambda *a, **k: []); sv.check_session = lambda: state.get(name, 'ok')
state = {}
fake('qobuz', Qobuz()); fake('tidal', Tidal())
service('qobuz').discography = lambda kind, i: ('Name', {'A': {'id': 'A'}, 'C': {'id': 'C'}}, 2, 2)
T.tidal_real_quality = lambda i: {'t1': (24, 48.0)}.get(i)
def compare(quality='hifi', services=('tidal', 'qobuz')):
    songs, unread = abq.artist('qobuz', '5', list(services), quality, lambda: None)
    return {s['isrc']: [o[:2] for o in s['order']] for s in songs}, unread
'''


def test_the_albums_of_every_service_are_joined_and_the_best_copy_goes_first(tmp_path):
    got = run(tmp_path, REAL + "show([compare(), compare('lossless')[0]['I1'], compare(services=['qobuz'])[0]])")
    assert got[0] == [{'I1': [['qobuz', 'q1'], ['tidal', 't1']], 'I2': [['qobuz', 'q2']], 'I3': [['tidal', 't3'], ['qobuz', 'q3']], 'I4': [['tidal', 't4']]}, 0]
    assert got[1][0][0] in ('qobuz', 'tidal') and len(got[1]) == 2
    assert got[2] == {'I1': [['qobuz', 'q1']], 'I2': [['qobuz', 'q2']], 'I3': [['qobuz', 'q3']]}


def test_an_album_that_cannot_be_read_is_told_and_a_lost_connection_is_a_pause(tmp_path):
    got = run(tmp_path, REAL + '''
down.add('C'); a = compare(services=['qobuz']); state['qobuz'] = 'network'
try: compare(services=['qobuz'])
except bridge.NotReady as e: show([a, e.why, e.service])
''')
    assert got == [[{'I1': [['qobuz', 'q1']], 'I2': [['qobuz', 'q2']]}, 1], 'network', 'qobuz']


def test_a_service_that_cannot_even_open_says_which_one(tmp_path):
    got = run(tmp_path, REAL + '''
def closed(): raise bridge.NotReady('auth')
service('tidal').module = closed
try: compare()
except bridge.NotReady as e: show([e.why, e.service])
''')
    assert got == ['auth', 'tidal']


def test_equal_copies_are_shared_out_like_on_the_pc(tmp_path):
    got = run(tmp_path, REAL + '''
PAGES['A']['tracks']['items'] = [q(str(i)) for i in range(20, 60)]; ROWS[:] = [t(str(i)) for i in range(20, 60)]
once, again = compare('lossless')[0], compare('lossless')[0]
show([once == again, sorted({o[0][0] for o in once.values()})])
''')
    assert got == [True, ['qobuz', 'tidal']]


def test_stopping_reaches_the_tool_and_leaves_it_whole(tmp_path):
    got = run(tmp_path, REAL + '''
class Stop(BaseException): pass
def stop(): raise Stop()
before = T.call_timeout
try: abq.artist('qobuz', '5', ['qobuz'], 'hifi', stop)
except Stop: show([T.call_timeout is before, len(compare()[0])])
''')
    assert got == [True, 4]


# A better copy takes the place of a worse one

def test_a_cd_copy_is_not_downloaded_again_when_nobody_has_it_better(tmp_path):
    got = world(tmp_path, '''
DEEP.add('2')
ask_link(ALBUM, 'lossless'); go(); requested.clear(); looked.clear()
r = ask_link(ALBUM); go(); one = [brief(r), requested[:], phone.deleted[:]]
requested.clear(); looked.clear(); r = ask_link(ALBUM); go(); show([one, brief(r), requested, looked, len(phone.files)])
''')
    assert got == [[['done', 3, 0], ['2'], ['uri2']], ['done', 3, 0], [], [], 3]


def test_with_one_service_only_the_better_songs_come_again(tmp_path):
    got = world(tmp_path, '''
states['tidal'] = 'out'; DEEP.add('2')
service('qobuz').single = lambda kind, i: ('Disc', 'X', 3, 3); real = service('qobuz').song
service('qobuz').song = lambda row: {**real(row), 'quality': (24, 96.0) if row['id'] == '2' else (16, 44.1), 'sure': True}
ask_link(ALBUM, 'lossless'); go(); requested.clear(); r = ask_link(ALBUM); go(); one = requested[:]
requested.clear(); ask_link(ALBUM); go(); show([one, brief(r), requested, phone.deleted])
''')
    assert got == [['2'], ['done', 3, 0], [], ['uri2']]


def test_an_artist_replaces_the_worse_copy_of_another_album_and_nothing_else(tmp_path):
    got = world(tmp_path, ARTISTS + '''
playlists['7'] = PlaylistInfo(name='Mine', creator='', tracks=['2'], release_year=2020, track_extra_kwargs=an_album(['2']).track_extra_kwargs)
ask_link(ALBUM, 'lossless'); ask_link(LIST, 'lossless'); go(); requested.clear()
DEEP.add('2'); tags['album'] = 'Deluxe'; r = ask_link(ARTIST); go()
show([requested, phone.deleted, brief(r), sorted(f[0].split('/')[-1] + '/' + f[1] for f in phone.files.values()),
      [[f['album'], f['bits']] for f in store._rows("SELECT * FROM file WHERE isrc = 'ISRC2' ORDER BY place")]])
''')
    assert got == [['2'], ['uri2'], ['done', 3, 0], ['Deluxe/2.flac', 'Kind of Blue/1.flac', 'Kind of Blue/3.flac', 'Mine/001 - X - Song 2.flac'],
                   [['Deluxe', 24], ['Kind of Blue', 16]]]


def test_only_an_artist_takes_songs_out_of_another_album(tmp_path):
    got = world(tmp_path, '''
ask_link(ALBUM, 'lossless'); go(); DEEP.add('2'); tags['album'] = 'Deluxe'
albums['B'] = an_album(['2'], 'Deluxe', album={'title': 'Deluxe'}); real = service('tidal').song
for n in ('qobuz', 'tidal'): service(n).song = lambda row, real=service(n).song: {**real(row), 'album': 'Deluxe'}
r = ask_link('https://open.qobuz.com/album/B'); go(); show([phone.deleted, len(phone.files), brief(r)])
''')
    assert got == [[], 4, ['done', 1, 0]]


def test_a_copy_that_promised_more_and_is_not_better_is_thrown_away(tmp_path):
    got = world(tmp_path, ARTISTS + '''
ask_link(ALBUM, 'lossless'); go(); requested.clear(); before = sorted(phone.files)
r = ask_link(ARTIST); go(); show([requested, phone.deleted, sorted(phone.files) == before, brief(r), row(r)['tracks_new']])
''')
    assert got == [['2'], [], True, ['done', 3, 0], 0]


def test_a_better_copy_that_fails_leaves_the_one_there_is(tmp_path):
    got = world(tmp_path, ARTISTS + '''
ask_link(ALBUM, 'lossless'); go(); requested.clear()
def action(self, i): raise RuntimeError('broken')
r = ask_link(ARTIST); go(); show([sorted(set(requested)), phone.deleted, len(phone.files), brief(r)])
''')
    assert got == [['2'], [], 3, ['done', 3, 0]]


def test_the_best_there_is_is_compared_again_after_a_way_out(tmp_path):
    got = world(tmp_path, '''
CATALOG.update(qobuz={'2'}, tidal={'2'}); albums['A'] = an_album(['2']); DEEP.add('2')
def action(self, i):
    if len(requested) <= 2: raise RuntimeError('broken')
    DEEP.clear(); return get_song(self, i)
ask_link(ALBUM); go(); one = [sources(), store._rows('SELECT bits FROM file')]
requested.clear(); action = get_song; DEEP.add('2'); ask_link(ALBUM); go()
show([one, requested, sources(), store._rows('SELECT bits FROM file')])
''')
    assert got == [[['qobuz'], [{'bits': 16}]], ['2'], ['tidal'], [{'bits': 24}]]


def test_real_quality_decides_between_two_copies(tmp_path):
    got = world(tmp_path, '''
def have(bits, khz, quality='hifi', service='qobuz', track='1'): return dict(bits=bits, khz=khz, quality=quality, service=service, track_id=track)
asked = []
abq.real_quality = lambda i: asked.append(i) or (24, 48.0)
b = worker._better
show([b('qobuz', '2', (24, 192.0), have(24, 96.0)), b('qobuz', '2', (24, 96.0), have(24, 96.0)), b('qobuz', '2', (16, 44.1), have(24, 96.0)),
      b('tidal', '2', (24, 96.0), have(24, 48.0)), asked, b('tidal', '2', (24, 96.0), have(16, 44.1)), len(asked),
      b('qobuz', '1', (24, 96.0), have(24, 48.0)), b('qobuz', '2', (24, 96.0), have(0, 0)), b('qobuz', '2', (24, 96.0), have(0, 0, 'lossless')),
      b('qobuz', '2', (16, 44.1), have(0, 0, 'lossless'))])
''')
    assert got == [True, False, False, False, ['2'], True, 1, False, False, True, False]


# Apple among them

APPLE = REAL + '''
def a(i, isrc=None, traits=('lossless',)): return {'id': 'a' + i, 'type': 'songs', 'attributes': {'name': 'Song ' + i, 'isrc': isrc or 'I' + i, 'artistName': 'Name',
    'playParams': {'id': 'a' + i}, 'audioTraits': list(traits), 'durationInMillis': 60000}, 'relationships': {'artists': {'data': [{'id': '7', 'attributes': {'name': 'Name'}}]}}}
MINE, ELSEWHERE = [a('1'), a('4'), a('6')], [a('2')]
class Apple:
    isrc_failed = set()
    def headers(self, refresh=False): return {}
    def artist(self, i): return {'attributes': {'name': 'Name'}}
    def artist_albums(self, i): return [{'id': 'D', 'attributes': {'name': 'Disc'}, 'relationships': {'artists': {'data': [{'id': '7'}]}}}]
    def album_songs(self, i): return MINE
    def songs_by_isrc(self, isrcs):
        self.isrc_failed = set(isrcs) if failing and len(isrcs) > 1 else set()
        return {} if self.isrc_failed else {i: [s] for i in isrcs for s in MINE + ELSEWHERE if s['attributes']['isrc'] == i}
    def alac_quality(self, s): return (24, 192.0) if s['id'] == 'a1' else (16, 44.1)
failing = False
fake('applemusic', Apple()); ALL = ('tidal', 'applemusic', 'qobuz')
'''


def test_apple_adds_its_own_songs_and_those_only_its_search_knows(tmp_path):
    got = run(tmp_path, APPLE + "show([compare(services=ALL)[0], compare(services=['tidal', 'qobuz'])[0]])")
    assert got[0]['I1'][0] == ['applemusic', 'a1'] and got[0]['I6'] == [['applemusic', 'a6']]
    assert sorted(s for s, _ in got[0]['I2']) == ['applemusic', 'qobuz'] and got[0]['I3'][0][0] == 'tidal'
    assert not [o for order in got[1].values() for o in order if o[0] == 'applemusic'] and 'I6' not in got[1]


def test_in_cd_quality_apple_is_the_last_one(tmp_path):
    got = run(tmp_path, APPLE + "show(compare('lossless', ALL)[0])")
    assert [o[-1][0] for k, o in sorted(got.items()) if k in ('I1', 'I2', 'I4', 'I6')] == ['applemusic'] * 4
    assert all(o[0][0] != 'applemusic' for k, o in got.items() if k != 'I6')


def test_apples_search_that_fails_for_the_network_is_a_pause(tmp_path):
    got = run(tmp_path, APPLE + '''
failing = True; real = Apple.album_songs
def then(self, i): state['applemusic'] = 'network'; return real(self, i)
Apple.album_songs = then
try: show(compare(services=ALL))
except bridge.NotReady as e: show([e.why, e.service])
''')
    assert got == ['network', 'applemusic']


def test_songs_are_offered_by_real_quality_and_in_cd_apple_is_last(tmp_path):
    got = run(tmp_path, '''
import matching, abq
have = {'tidal': (16, 44.1), 'applemusic': (16, 44.1), 'qobuz': (16, 44.1), 'deezer': (16, 44.1)}
for name in have:
    service(name).copies = lambda isrc, name=name: [{'n': name}]
    service(name).song = lambda row, name=name: {'id': name, 'isrc': 'I', 'album': '', 'album_artist': '', 'artist': '', 'quality': have[name]}
own = {'id': 'own', 'service': 'applemusic', 'quality': (16, 44.1), 'album': ''}
def order(quality, **song): return [r['id'] for _, r in matching.find([{'isrc': 'I'}], {'album': '', **song}, list(abq.PREFER), {}, quality)]
a = [order('hifi'), order('lossless'), order('lossless', own=own)]
have['applemusic'] = (24, 48.0); show(a + [order('hifi'), order('lossless')])
''')
    assert got == [['tidal', 'applemusic', 'qobuz', 'deezer'], ['tidal', 'qobuz', 'deezer', 'applemusic'],
                   ['tidal', 'qobuz', 'deezer', 'own', 'applemusic'], ['applemusic', 'tidal', 'qobuz', 'deezer'],
                   ['tidal', 'qobuz', 'deezer', 'applemusic']]
