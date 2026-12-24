import pytest

from conftest import run

# A fake Qobuz (album pages, playlists) and a fake phone. OrpheusDL's album and playlist
# loops are the real ones; only the download of one song is replaced.
WORLD = '''
import re, worker, requests
from mutagen.flac import FLAC
from store import Store
from orpheus.music_downloader import Downloader
from utils.models import AlbumInfo, PlaylistInfo
sign_in_fake()
module = service('qobuz').module(); s = module.session
store = Store(os.path.join(HOME, 'queue.db'))
requested, session_answers = [], []

def api(endpoint, params=None, **k):
    if endpoint == 'user/get':
        answer = session_answers.pop(0) if session_answers else {}
        if isinstance(answer, Exception): raise answer
        return answer
    if endpoint == 'track/get': return song(params['track_id'])
    raise AssertionError(endpoint)
s.api_call = api

def song(i, **extra):
    return {'id': i, 'title': 'Song %s' % i, 'isrc': 'ISRC%s' % i, 'performer': {'name': 'X'}, **extra}
def an_album(ids, name='Disc', artist='X', **extra):
    return AlbumInfo(name=name, artist=artist, artist_id='1', tracks=list(ids), release_year=2020,
        album_artist=[artist], track_extra_kwargs={'data': {i: song(i, **extra) for i in ids}})
albums = {'A': an_album(['1', '2', '3'])}
playlists = {}
module.get_album_info = lambda album_id, **k: albums[str(album_id)]
module.get_playlist_info = lambda playlist_id, **k: playlists[str(playlist_id)]

tags = {}
DEEP = set()  # songs that arrive in 24 bits when the best is asked for
def deepen(p):
    d = bytearray(open(p, 'rb').read()); n = int.from_bytes(d[18:22], 'big')
    n = 96000 << 12 | (n >> 9 & 7) << 9 | 23 << 4 | n & 15; d[18:22] = n.to_bytes(4, 'big'); open(p, 'wb').write(d)
def get_song(self, track_id):
    p = os.path.join(bridge.downloads(), '%s.flac' % track_id); shutil.copy(FIXTURES / 'tone.flac', p)
    f = FLAC(p); f['title'] = 'Song ' + track_id; f['artist'] = 'X'; f['albumartist'] = 'Miles Davis'
    f['album'] = 'Kind of Blue'; f['isrc'] = 'ISRC' + track_id
    for k, v in tags.items(): f[k] = v
    f.save()
    if track_id in DEEP and bridge.orpheus().settings['global']['general']['download_quality'] == 'hifi': deepen(p)
    return p
action = get_song
def fake(self, track_id, *a, **k):
    requested.append(track_id); return action(self, track_id)
Downloader.download_track = fake

class Phone:
    albums = {}
    def __init__(self): self.files, self.deleted, self.renamed, self.stop_after, self.serial = {}, [], [], None, 0
    def stopping(self): return self.stop_after is not None and len(self.files) >= self.stop_after
    def publish(self, path, folder, name):
        self.serial += 1; uri = 'uri%d' % self.serial
        self.files[uri] = (folder, name, open(path, 'rb').read(4) == b'fLaC'); return uri
    def exists(self, uri): return uri in self.files
    def trouble(self): return ''
    def shown(self, folder): return 'Shown/' + folder
    def album(self, uri): return self.albums.get(uri, '')
    def delete(self, uri): self.deleted.append(uri); self.files.pop(uri, None)
    def rename(self, uri, name): self.renamed.append([uri, name])
    def changed(self): pass
phone = Phone()

def ask(kind='album', service='qobuz', ids=('A',), quality='lossless', place='library', artist_filter=None, media_id='R', title='Req'):
    return store.add_request(service, kind, media_id, title, quality, [
        {'kind': kind if kind in ('track', 'playlist') else 'album', 'id': i, 'title': 'T' + i, 'artist': 'X',
         'artist_filter': artist_filter, 'place': place} for i in ids], False, {})
def go(): return worker.work(store, phone)
def row(r): return next(x for x in store.snapshot() if x['id'] == r)
def brief(r): return [row(r)[k] for k in ('state', 'tracks_ready', 'tracks_failed')]
'''


def world(tmp_path, code):
    return run(tmp_path, WORLD + code)


def test_album_publishes_each_song_as_it_finishes(tmp_path):
    got = world(tmp_path, '''
seen = []
def action(self, i): seen.append(len(phone.files)); return get_song(self, i)
r = ask(); show([go(), brief(r), seen, list(phone.files.values()), os.listdir(bridge.downloads())])
''')
    folder = 'Music/OrpheusDL/Miles Davis/Kind of Blue'
    assert got[:3] == ['empty', ['done', 3, 0], [0, 1, 2]]
    assert got[3] == [[folder, f'{i}.flac', True] for i in (1, 2, 3)]
    assert not [f for f in got[4] if f.endswith('.flac')]


def test_multi_disc_album_uses_disc_folders(tmp_path):
    got = world(tmp_path, "tags.update(discnumber='2', totaldiscs='2'); ask(); go(); show(phone.files['uri1'][0])")
    assert got == 'Music/OrpheusDL/Miles Davis/Kind of Blue/CD 2'


def test_unsafe_names_are_cleaned():
    from worker import clean
    assert clean('AC/DC') == 'AC_DC' and clean('..') == 'Desconocido' and clean('') == 'Desconocido'
    assert clean('What?.') == 'What_' and len(clean('ñ' * 300).encode()) <= 120


def test_song_already_in_music_is_not_requested(tmp_path):
    got = world(tmp_path, '''
ask(); go(); requested.clear()
r = ask(); show([go(), brief(r), requested, len(phone.files)])
''')
    assert got == ['empty', ['done', 3, 0], [], 3]


def test_song_deleted_from_the_phone_is_downloaded_again(tmp_path):
    got = world(tmp_path, "ask(); go(); requested.clear(); del phone.files['uri2']; ask(); go(); show(requested)")
    assert got == ['2']


def test_hires_request_replaces_cd_copy(tmp_path):
    got = world(tmp_path, '''
DEEP.update('123')
ask(ids=['1'], kind='track'); go()
ask(ids=['1'], kind='track', quality='hifi'); go()
kept = store.find_file('qobuz', '1', 'library')
ask(ids=['1'], kind='track'); requested.clear(); go()
show([phone.deleted, kept['quality'], requested])
''')
    assert got == [['uri1'], 'hifi', []]


def test_single_whose_recording_exists_is_skipped(tmp_path):
    got = world(tmp_path, '''
albums['S'] = an_album(['9'], isrc='ISRC1')
r = ask(kind='artist', ids=['A', 'S'], artist_filter='X'); go(); show([brief(r), requested])
''')
    assert got == [['done', 4, 0], ['1', '2', '3']]


def test_same_recording_in_a_real_album_is_kept(tmp_path):
    got = world(tmp_path, '''
albums['B'] = an_album(['8', '9'], isrc='ISRC1')
ask(kind='artist', ids=['A', 'B'], artist_filter='X'); go(); show(requested)
''')
    assert got == ['1', '2', '3', '8', '9']


def test_single_asked_for_by_itself_is_downloaded(tmp_path):
    got = world(tmp_path, "albums['S'] = an_album(['9'], isrc='ISRC1'); ask(ids=['A']); ask(ids=['S'], media_id='S'); go(); show(requested)")
    assert got == ['1', '2', '3', '9']


def test_album_by_another_artist_is_skipped(tmp_path):
    got = world(tmp_path, "r = ask(kind='artist', artist_filter='Z'); go(); show([brief(r), requested])")
    assert got == [['done', 0, 0], []]


@pytest.mark.parametrize('broken', ["raise s.exception('gone')", 'return None', 'return an_album([])'])
def test_album_that_cannot_be_opened_fails(tmp_path, broken):
    got = world(tmp_path, f'''
def info(album_id, **k): {broken}
module.get_album_info = info
r = ask(); show([go(), brief(r), row(r)['reason']])
''')
    assert got[0] == 'empty' and got[1] == ['failed', 0, 0] and got[2]


def test_mp3_is_rejected_and_deleted(tmp_path):
    got = world(tmp_path, '''
def action(self, i):
    p = os.path.join(bridge.downloads(), 'x.mp3'); shutil.copy(FIXTURES / 'tone.mp3', p); return p
r = ask(kind='track', ids=['1']); go()
show([brief(r), store.failures(r)[0]['reason'], phone.files, os.path.exists(os.path.join(bridge.downloads(), 'x.mp3'))])
''')
    assert got[0] == ['failed', 0, 1] and 'FLAC' in got[1] and got[2:] == [{}, False]


def test_song_shorter_than_qobuz_says_is_not_ready(tmp_path):
    got = world(tmp_path, '''
albums['A'] = an_album(['1'], duration=200)
r = ask(); go(); show([brief(r), store.failures(r)[0]['reason'], phone.files])
''')
    assert got[0] == ['failed', 0, 1] and 'incompleta' in got[1] and got[2] == {}


def test_failed_publish_is_a_failure_and_is_not_registered(tmp_path):
    got = world(tmp_path, '''
def publish(path, folder, name): raise RuntimeError('no space')
phone.publish = publish
r = ask(kind='track', ids=['1']); go(); show([brief(r), store.failures(r)[0]['reason'], store.find_file('qobuz', '1', 'library')])
''')
    assert got == [['failed', 0, 1], 'no space', None]


def test_one_bad_song_does_not_stop_the_album(tmp_path):
    got = world(tmp_path, '''
def action(self, i):
    if i == '2': self._count_track_failure('HTTP 500 https://x.test/f?sig=SECRET end'); return None
    return get_song(self, i)
r = ask(); go(); show([brief(r), store.failures(r), requested])
''')
    assert got[0] == ['done_with_failures', 2, 1] and got[2] == ['1', '2', '2', '3']  # one more try
    assert (got[1][0]['title'], got[1][0]['reason']) == ('Song 2', 'HTTP 500 https://x.test/f?… end')


def test_unavailable_song_is_not_tried_twice(tmp_path):
    got = world(tmp_path, '''
action = lambda self, i: 'This song is unavailable.'
r = ask(kind='track', ids=['1']); go(); show([brief(r), requested, store.failures(r)[0]['reason']])
''')
    assert got == [['failed', 0, 1], ['1'], 'Qobuz no tiene disponible esta canción\x1fQobuz does not offer this song']


def test_skipped_by_orpheusdl_is_not_ready(tmp_path):
    got = world(tmp_path, "action = lambda self, i: 'SKIPPED'\nr = ask(kind='track', ids=['1']); go(); show(brief(r))")
    assert got == ['failed', 0, 1]


@pytest.mark.parametrize('answer,why', [
    ("requests.ConnectionError('x')", 'network'),
    ("s.exception('{\"code\":401,\"message\":\"User authentication is required.\"}')", 'auth')])
def test_network_loss_and_expired_session_pause(tmp_path, answer, why):
    got = world(tmp_path, f'''
def action(self, i):
    if i == '2' and broken: session_answers.append({answer}); return None
    return get_song(self, i)
broken = True
r = ask(); first = [go(), brief(r)]
broken = False
show([first, go(), brief(r), requested])
''')
    assert got == [[f'{why}:qobuz', ['waiting', 1, 0]], 'empty', ['done', 3, 0], ['1', '2', '2', '3']]


def test_network_loss_before_an_album_pauses(tmp_path):
    got = world(tmp_path, '''
def info(album_id, **k): raise requests.ConnectionError('x')
module.get_album_info = info; session_answers.append(requests.ConnectionError('x'))
r = ask(); show([go(), brief(r)])
''')
    assert got == ['network:qobuz', ['waiting', 0, 0]]


def test_signed_out_pauses(tmp_path):
    assert world(tmp_path, "s.auth_token = None; r = ask(); show([go(), brief(r)])") == ['auth:qobuz', ['waiting', 0, 0]]


def test_full_phone_pauses(tmp_path):
    got = world(tmp_path, '''
import collections
shutil.disk_usage = lambda p: collections.namedtuple('U', 'total used free')(9, 9, 10**8)
r = ask(); show([go(), brief(r), requested])
''')
    assert got == ['space', ['waiting', 0, 0], []]


def test_stop_happens_between_songs_and_resume_does_not_repeat(tmp_path):
    got = world(tmp_path, '''
phone.stop_after = 2
r = ask(); first = [go(), brief(r)]
phone.stop_after = None; requested.clear()
show([first, go(), brief(r), requested])
''')
    assert got == [['stopped', ['waiting', 2, 0]], 'empty', ['done', 3, 0], ['3']]


def test_cancel_drops_the_song_in_progress_and_goes_on(tmp_path):
    got = world(tmp_path, '''
def action(self, i):
    if i == '2': store.cancel_request(r)
    return get_song(self, i)
r = ask(); albums['B'] = an_album(['7']); other = ask(ids=['B'], media_id='B')
show([go(), brief(r), brief(other), requested, len(phone.files)])
''')
    assert got == ['empty', ['cancelled', 1, 0], ['done', 1, 0], ['1', '2', '7'], 2]


PLAYLIST = '''
def playlist(ids): return PlaylistInfo(name='Jazz', creator='me', tracks=list(ids), release_year=2020,
    track_extra_kwargs={'data': {i: song(i) for i in ids}})
playlists['P'] = playlist(['1', '2'])
'''


def test_playlist_folder_keeps_the_order_and_its_own_copies(tmp_path):
    got = world(tmp_path, PLAYLIST + '''
ask(kind='track', ids=['2'], media_id='2'); go()
r = ask(kind='playlist', ids=['P'], place='playlist:P', title='Jazz: 1/2'); go()
show([brief(r), list(phone.files.values())[1:], requested])
''')
    folder = 'Music/OrpheusDL/Playlists/Jazz_ 1_2'
    assert got[0] == ['done', 2, 0] and got[2] == ['2', '1', '2']
    assert got[1] == [[folder, '001 - X - Song 1.flac', True], [folder, '002 - X - Song 2.flac', True]]


def test_playlist_in_library_skips_a_song_already_there(tmp_path):
    got = world(tmp_path, PLAYLIST + '''
ask(kind='track', ids=['2'], media_id='2'); go()
r = ask(kind='playlist', ids=['P']); go(); show([brief(r), requested])
''')
    assert got == [['done', 2, 0], ['2', '1']]


def test_repeated_playlist_only_downloads_new_songs(tmp_path):
    got = world(tmp_path, PLAYLIST + '''
ask(kind='playlist', ids=['P'], place='playlist:P'); go(); requested.clear()
playlists['P'] = playlist(['1', '2', '3'])
r = ask(kind='playlist', ids=['P'], place='playlist:P'); go(); show([brief(r), requested, phone.files['uri3'][1]])
''')
    assert got == [['done', 3, 0], ['3'], '003 - X - Song 3.flac']


@pytest.mark.parametrize('raises', ['SystemExit(1)', 'RuntimeError("boom")'])
def test_exit_inside_a_song_is_only_that_song(tmp_path, raises):
    got = world(tmp_path, f'''
def action(self, i):
    if i == '1': raise {raises}
    return get_song(self, i)
r = ask(); show([go(), brief(r), bool(store.failures(r)[0]['reason'])])
''')
    assert got == ['empty', ['done_with_failures', 2, 1], True]


@pytest.mark.parametrize('raises', ['SystemExit(1)', 'RuntimeError("boom")'])
def test_exit_inside_an_album_fails_the_job_and_goes_on(tmp_path, raises):
    got = world(tmp_path, f'''
real = Downloader.download_album
def broken(self, album_id, *a, **k):
    if str(album_id) == 'A': raise {raises}
    return real(self, album_id, *a, **k)
Downloader.download_album = broken
r = ask(); albums['B'] = an_album(['7']); other = ask(ids=['B'], media_id='B')
show([go(), brief(r)[0], bool(row(r)['reason']), brief(other)])
''')
    assert got == ['empty', 'failed', True, ['done', 1, 0]]


def test_songs_orpheusdl_never_reached_are_a_failure(tmp_path):
    got = world(tmp_path, '''
def half(self, album_id, **k): self.download_track('1')
Downloader.download_album = half
r = ask(); go(); show([brief(r)[0], row(r)['reason']])
''')
    assert got == ['done_with_failures', 'Faltaron 2 canciones\x1f2 songs are missing']


def test_leftover_of_an_earlier_run_is_removed(tmp_path):
    got = world(tmp_path, '''
left = Path(bridge.downloads()) / 'old.flac'; left.write_bytes(b'x')
ask(); go(); show(left.exists())
''')
    assert got is False


# What the screen asks for

EXPANDED = '''
import catalog
def expand(service, kind, media_id, quality):
    listed = [{'id': 'A', 'title': 'Disc', 'artist': 'X', 'tracks': 3, 'seconds': 9}] if kind in ('artist', 'label') else []
    return {'kind': kind, 'title': 'Name', 'artist': 'X', 'songs': 3, 'albums': listed, 'listed': 1, 'total': 1, 'bytes': 5}
catalog.expand = expand
'''


def test_add_asks_first_for_artist_label_and_playlist(tmp_path):
    got = world(tmp_path, EXPANDED + '''
out = []
for kind in ('track', 'album', 'playlist', 'artist', 'label'):
    r = json.loads(worker.add(store, 'https://open.qobuz.com/%s/77' % kind, 'lossless'))['request']
    j = store._rows('SELECT kind, media_id, artist_filter, place FROM job WHERE request_id = ?', r)
    out.append([row(r)['state'], [list(x.values()) for x in j]])
show(out)
''')
    assert got == [['waiting', [['track', '77', None, 'library']]], ['waiting', [['album', '77', None, 'library']]],
                   ['needs_ok', [['playlist', '77', None, 'playlist:77']]],
                   ['needs_ok', [['album', 'A', 'Name', 'library']]], ['needs_ok', [['album', 'A', None, 'library']]]]


def test_add_explains_a_bad_link(tmp_path):
    got = world(tmp_path, "show(json.loads(worker.add(store, 'hola', 'lossless')))")
    assert list(got) == ['error'] and 'enlace' in got['error']


def test_start_with_a_place_and_view(tmp_path):
    got = world(tmp_path, EXPANDED + '''
r = json.loads(worker.add(store, 'https://open.qobuz.com/playlist/77', 'lossless'))['request']
worker.start(store, r, 'library')
assert json.loads(worker.failures(store, r)) == []
view = json.loads(worker.view(store)); show([store.next_job()['place'], view['requests'][0]['state'], view['free'] > 0, view['accounts']])
''')
    assert got == ['library', 'waiting', True, {'qobuz': 'in', 'tidal': 'out', 'deezer': 'out', 'applemusic': 'out'}]


# Found by the independent review

@pytest.mark.parametrize('online', [True, False])
def test_an_error_inside_a_song_is_only_that_song(tmp_path, online):
    got = world(tmp_path, f'''
def action(self, i):
    if i == '2':
        if not {online}: session_answers.append(requests.ConnectionError('x'))
        raise requests.ConnectionError('x')
    return get_song(self, i)
r = ask(); show([go(), brief(r), requested])
''')
    assert got == (['empty', ['done_with_failures', 2, 1], ['1', '2', '2', '3']] if online
                   else ['network:qobuz', ['waiting', 1, 0], ['1', '2']])


def test_booklets_are_never_asked_for(tmp_path):
    got = world(tmp_path, '''
albums['A'] = an_album(['1'], ); albums['A'].booklet_url = 'https://x.test/b.pdf'
seen = []
def action(self, i): seen.append(module.get_album_info('A').booklet_url); return get_song(self, i)
ask(); go(); show(seen)
''')
    assert got == [None]


def test_relative_signed_addresses_are_hidden(tmp_path):
    got = world(tmp_path, "show(bridge.hide_addresses('refused with url: /file?uid=9&hmac=SECRET (Caused by x)'))")
    assert got == 'refused with url: /file?… (Caused by x)'


def test_orpheusdl_output_can_be_silenced(tmp_path):
    got = world(tmp_path, '''
out, err = sys.stdout, sys.stderr
bridge.silence(); print('hmac=SECRET \u2717'); print('hmac=SECRET', file=sys.stderr); sys.stdout, sys.stderr = out, err
show('ok')
''')
    assert got == 'ok'


@pytest.mark.parametrize('kind', ['album', 'playlist'])
def test_short_list_is_not_ready(tmp_path, kind):
    got = world(tmp_path, f'''
albums['A'].expected_track_count = 5
playlists['A'] = PlaylistInfo(name='J', creator='me', tracks=['1', '2', '3'], release_year=2020, num_tracks_from_api=5,
    track_extra_kwargs={{'data': {{i: song(i) for i in '123'}}}})
r = ask(kind='{kind}'); go(); show([brief(r), row(r)['reason']])
''')
    assert got == [['done_with_failures', 3, 0], 'Faltaron 2 canciones\x1f2 songs are missing']


def test_own_album_with_a_guest_on_the_first_song_is_kept(tmp_path):
    got = world(tmp_path, '''
albums['A'].album_artist = ['Guest']
r = ask(kind='artist', artist_filter='x'); go(); show([brief(r), row(r)['jobs_skipped']])
albums['B'] = an_album(['7'], artist='Other')
r = ask(kind='artist', ids=['B'], artist_filter='X', media_id='2'); go(); show([brief(r), row(r)['jobs_skipped'], requested])
''')
    assert got == [['done', 0, 0], 1, ['1', '2', '3']]


def test_resumed_songs_still_count_as_new(tmp_path):
    got = world(tmp_path, "phone.stop_after = 2; r = ask(); go(); phone.stop_after = None; go(); show([row(r)['tracks_ready'], row(r)['tracks_new']])")
    assert got == [3, 3]


def test_song_twice_in_a_playlist_folder(tmp_path):
    got = world(tmp_path, '''
playlists['P'] = PlaylistInfo(name='J', creator='me', tracks=['1', '2', '1'], release_year=2020,
    track_extra_kwargs={'data': {i: song(i) for i in '12'}})
r = ask(kind='playlist', ids=['P'], place='playlist:P'); go(); first = brief(r); names = [v[1][:3] for v in phone.files.values()]
requested.clear(); r = ask(kind='playlist', ids=['P'], place='playlist:P'); go(); show([first, names, requested, brief(r)])
''')
    assert got == [['done', 3, 0], ['001', '002', '003'], [], ['done', 3, 0]]


def test_replacement_gets_the_clean_name(tmp_path):
    got = world(tmp_path, '''
DEEP.update('123')
ask(ids=['1'], kind='track'); go(); ask(ids=['1'], kind='track', quality='hifi'); go(); show([phone.deleted, phone.renamed])
''')
    assert got == [['uri1'], [['uri2', '1.flac']]]


def test_view_while_the_download_folder_is_being_emptied(tmp_path):
    got = world(tmp_path, "shutil.rmtree(bridge.downloads()); show(json.loads(worker.view(store))['free'] > 0)")
    assert got is True


# Playlists keep pointing at editions Qobuz withdrew: the same recording is in a newer one

DEAD = '''
real_api, searches, found = api, [], []
def api(endpoint, params=None, **k):
    if endpoint == 'catalog/search':
        searches.append(params['query'])
        if isinstance(found, Exception): raise found
        return {'tracks': {'items': found}}
    return real_api(endpoint, params, **k)
s.api_call = api
def copy(i, isrc='ISRC2', streamable=True, album='Disc', artist='X'):
    return {**song(i), 'isrc': isrc, 'streamable': streamable, 'album': {'title': album, 'artist': {'name': artist}}}
def dead_playlist():
    return PlaylistInfo(name='J', creator='me', tracks=['1', '2'], release_year=2020, track_extra_kwargs={'data': {
        '1': song('1', streamable=True), '2': song('2', streamable=False, album={'title': 'Disc'})}})
playlists['P'] = dead_playlist()
'''


def test_withdrawn_song_is_taken_from_another_edition(tmp_path):
    got = world(tmp_path, DEAD + '''
found = [copy(90, isrc='OTHER'), copy(91, streamable=False), copy(92, album='Hits', artist='Various'), copy(93)]
r = ask(kind='playlist', ids=['P'], place='playlist:P'); go(); first = [brief(r), requested[:], searches[:], phone.files['uri2'][1]]
playlists['P'] = dead_playlist(); r = ask(kind='playlist', ids=['P'], place='playlist:P'); go(); show([first, brief(r), requested])
''')
    assert got == [[['done', 2, 0], ['1', '93'], ['ISRC2'], '002 - X - Song 93.flac'], ['done', 2, 0], ['1', '93']]


def test_withdrawn_song_without_a_copy_says_so(tmp_path):
    got = world(tmp_path, DEAD + '''
r = ask(kind='playlist', ids=['P'], place='playlist:P'); go(); show([brief(r), requested, store.failures(r)[0]['reason']])
''')
    assert got == [['done_with_failures', 1, 1], ['1'], 'Qobuz ya no ofrece esta canción\x1fQobuz no longer offers this song']


def test_no_internet_while_looking_for_a_copy_pauses(tmp_path):
    got = world(tmp_path, DEAD + '''
found = requests.ConnectionError('x'); session_answers.append(requests.ConnectionError('x'))
r = ask(kind='playlist', ids=['P'], place='playlist:P'); show([go(), brief(r)])
''')
    assert got == ['network:qobuz', ['waiting', 1, 0]]


def test_albums_never_borrow_from_another_edition(tmp_path):
    got = world(tmp_path, DEAD + "found = [copy(93)]; albums['A'] = an_album(['2'], streamable=False); r = ask(); go(); show([brief(r), requested, searches])")
    assert got == [['failed', 0, 1], [], []]


# Several services in one queue

OTHER = '''
import types
other = types.ModuleType('service_tidal'); other.__dict__.update({k: v for k, v in vars(service('qobuz')).items() if not k.startswith('__')})
other.TITLE = 'TIDAL'; other.check_session = lambda: other_state; other_state = 'ok'
sys.modules['service_tidal'] = other
'''


@pytest.mark.parametrize('why', ['auth', 'network'])
def test_one_service_that_cannot_go_on_does_not_stop_the_others(tmp_path, why):
    got = world(tmp_path, OTHER + f'''
other_state = {why!r}
def broken(*a): raise bridge.NotReady({why!r})
other.module = broken
t = ask(service='tidal'); albums['B'] = an_album(['7']); q = ask(ids=['B'], media_id='B')
show([go(), brief(t), brief(q)])
''')
    assert got == [f'{why}:tidal', ['waiting', 0, 0], ['done', 1, 0]]


def test_song_of_the_same_album_from_another_service_already_exists(tmp_path):
    got = world(tmp_path, OTHER + '''
DEEP.add('91')
from orpheus.core import Orpheus
in_disc = {'album': {'title': 'Kind of Blue'}}
albums['A'] = an_album(['1'], name='Kind of Blue', **in_disc); ask(); go(); requested.clear()
albums['T'] = an_album(['91'], name='Kind of Blue', isrc='ISRC1', **in_disc)
albums['H'] = an_album(['92'], name='Hits', isrc='ISRC1', album={'title': 'Hits'})
bridge.orpheus().loaded_modules['tidal'] = module
bridge.orpheus().module_list = {*bridge.orpheus().module_list, 'tidal'}
bridge.orpheus().module_settings['tidal'] = bridge.orpheus().module_settings['qobuz']
r = ask(ids=['T'], service='tidal'); go(); first = [brief(r), requested[:]]
r = ask(ids=['H'], service='tidal', media_id='H'); go(); second = [brief(r), requested[:]]; requested.clear()
r = ask(ids=['T'], service='tidal', quality='hifi'); go()
show([first, second, brief(r), requested, phone.deleted, store.find_file('qobuz', '1', 'library')])
''')
    assert got == [[['done', 1, 0], []], [['done', 1, 0], ['92']], ['done', 1, 0], ['91'], ['uri1'], None]


def test_song_kept_without_its_album_by_0_4_is_recognised_by_its_tag(tmp_path):
    got = world(tmp_path, OTHER + '''
from orpheus.core import Orpheus
albums['T'] = an_album(['91', '92'], name='Kind of Blue', album={'title': 'Kind of Blue'})
bridge.orpheus().loaded_modules['tidal'] = module
bridge.orpheus().module_list = {*bridge.orpheus().module_list, 'tidal'}
bridge.orpheus().module_settings['tidal'] = bridge.orpheus().module_settings['qobuz']
phone.files.update(old1=(), old2=()); phone.albums.update(old1='Kind of Blue', old2='Hits')
store.save_file('qobuz', '1', 'library', 'ISRC91', 'lossless', 'old1', 'One')
store.save_file('qobuz', '2', 'library', 'ISRC92', 'lossless', 'old2', 'Two')
ask(ids=['T'], service='tidal'); go(); show([requested, store.find_file('qobuz', '1', 'library')['album']])
''')
    assert got == [['92'], 'Kind of Blue']


def test_a_missing_folder_is_a_pause_and_nothing_is_asked_again(tmp_path):
    """The SD card is out: its songs look deleted, but they are not."""
    got = world(tmp_path, '''
ask(); go(); requested.clear()
card = dict(phone.files); phone.files.clear(); phone.trouble = lambda: 'folder'
r = ask(); first = [go(), brief(r), list(requested)]
phone.files.update(card); phone.trouble = lambda: ''
show([first, go(), brief(r), requested])
''')
    assert got == [['folder', ['waiting', 0, 0], []], 'empty', ['done', 3, 0], []]


def test_a_folder_lost_halfway_keeps_the_song_for_later(tmp_path):
    got = world(tmp_path, '''
real = phone.publish
def publish(path, folder, name):
    if len(phone.files) == 1: phone.trouble = lambda: 'folder'; raise RuntimeError('gone')
    return real(path, folder, name)
phone.publish = publish
r = ask(); first = [go(), row(r)['tracks_failed']]
phone.publish = real; phone.trouble = lambda: ''
show([first, go(), brief(r)])
''')
    assert got == [['folder', 0], 'empty', ['done', 3, 0]]


def test_a_missing_folder_does_not_matter_with_nothing_to_do(tmp_path):
    assert world(tmp_path, "phone.trouble = lambda: 'folder'; show(go())") == 'empty'


def test_the_new_address_of_a_renamed_file_is_kept(tmp_path):
    """In a folder chosen by the owner the address of a file carries its name."""
    got = world(tmp_path, '''
def rename(uri, name): phone.files[uri + '/' + name] = phone.files.pop(uri); return uri + '/' + name
phone.rename = rename
DEEP.add('1')
ask(ids=['1'], kind='track'); go()
ask(ids=['1'], kind='track', quality='hifi'); go()
requested.clear(); r = ask(ids=['1'], kind='track', quality='hifi'); go()
show([store.find_file('qobuz', '1', 'library')['uri'], list(phone.files), requested, brief(r)])
''')
    assert got == ['uri2/1.flac', ['uri2/1.flac'], [], ['done', 1, 0]]


# The owner did not find a playlist: the screen says where the songs are

def test_the_screen_knows_where_songs_went(tmp_path):
    got = world(tmp_path, PLAYLIST + '''
info = lambda r: [row(r)['info'].get(k) for k in ('saved', 'spread')]
one = ask(); before = info(one); go()
listed = ask(kind='playlist', ids=['P'], place='playlist:P', title='Jazz: 1/2'); go()
import naming; naming.choose('none', '')
again = ask(quality='hifi'); albums['B'] = an_album(['8']); loose = ask(ids=['B']); go()
folders = {x['id']: x['folder'] for x in json.loads(worker.view(store))['requests']}
show([before, info(one), info(listed), info(loose), folders[listed], folders[one]])
''')
    assert got == [[None, None], ['Shown/Music/OrpheusDL/Miles Davis/Kind of Blue', False], ['Shown/Music/OrpheusDL/Playlists/Jazz_ 1_2', False],
                   ['Shown/Music/OrpheusDL', False], 'Playlists/Jazz_ 1_2', '']


def test_songs_in_several_folders_give_the_one_that_holds_them(tmp_path):
    got = world(tmp_path, '''
def action(self, i): tags['album'] = 'Disc ' + i; return get_song(self, i)
r = ask(); go(); show([row(r)['info'].get(k) for k in ('saved', 'spread')])
''')
    assert got == ['Shown/Music/OrpheusDL/Miles Davis', True]


def test_a_song_that_was_already_there_says_no_folder(tmp_path):
    got = world(tmp_path, '''
ask(); go(); r = ask(); go(); show([brief(r), 'saved' in row(r)['info']])
''')
    assert got == [['done', 3, 0], False]
