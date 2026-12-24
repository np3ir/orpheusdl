"""Apple Music: the module, OrpheusDL and the converter are the real ones. gamdl's account and download are fake,
and so is what Apple's catalogue answers."""
import shutil

import pytest

from conftest import run
from test_alac import make

APPLE = '''
import asyncio, io, requests, tempfile, catalog, worker
from urllib.parse import urlparse
from mutagen.flac import FLAC
from store import Store
import gamdl.api, gamdl.download
from gamdl.api import AppleMusicApi, AppleStoreError, GamdlTransportError
import modules.applemusic.interface as interface
interface._PACE_FILE = os.path.join(HOME, 'pace')
apple = service('applemusic')
class Reply(requests.Response):
    def __init__(self, body, url='', status=200):
        super().__init__(); self.status_code, self.url = status, url; data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.raw = io.BytesIO(data); self.headers['Content-Length'] = str(len(data))
offline, status, refused, active, opened, code_wanted = False, [200], None, True, [], False
SONG = {'id': '456', 'type': 'songs', 'attributes': {'name': 'Tema', 'artistName': 'Ana & Leo', 'albumName': 'Disco', 'isrc': 'USAAA1234567',
        'durationInMillis': 5000, 'trackNumber': 3, 'discNumber': 1, 'genreNames': ['Pop', 'Music'], 'audioTraits': ['lossless', 'hi-res-lossless'],
        'playParams': {'id': '456'}, 'url': 'https://music.apple.com/us/album/disco/123?i=456', 'artwork': {'url': 'https://x/{w}x{h}.{f}'},
        'extendedAssetUrls': {'enhancedHls': 'https://hls/master.m3u8'}},
        'relationships': {'albums': {'data': [{'id': '123', 'attributes': {'name': 'Disco', 'artistName': 'Ana', 'trackCount': 9, 'releaseDate': '2020-05-01'}}]},
                          'artists': {'data': [{'id': '9', 'attributes': {'name': 'Ana'}}, {'id': '8', 'attributes': {'name': 'Leo'}}]}}}
from PIL import Image
cover = io.BytesIO(); Image.new('RGB', (20, 20)).save(cover, 'JPEG')
def net(self, method, url, **k):
    if offline: raise requests.ConnectionError('TOKEN at ' + url)
    path = urlparse(url).path
    if path == '/v1/me/storefront': return Reply({'data': [{'id': 'us'}]}, url, status[0] if len(status) == 1 else status.pop(0))
    if path == '/v1/catalog/us/songs/456': return Reply({'data': [SONG]}, url)
    if path == '/master.m3u8': return Reply(b'GROUP-ID="audio-alac-stereo-44100-16"\\nGROUP-ID="audio-alac-stereo-96000-24"', url)
    if path.endswith('.jpg'): return Reply(cover.getvalue(), url)
    return Reply({}, url, 404)
requests.Session.request = net
class Account:
    class credentials: developer_token, media_user_token = 'TOKEND', 'TOKENU'
    def __init__(self): self.active_subscription = active
    async def __aenter__(self): return self
    async def __aexit__(self, *_): pass
async def from_apple_auth(path=None, *, get_credentials=None, get_2fa_code=None, sign_in_again=False):
    opened.append([get_credentials() if get_credentials else None, sign_in_again])
    if offline: raise GamdlTransportError('no', service='apple_store')
    if refused: raise refused
    if code_wanted and get_credentials and get_2fa_code() != '123456': raise AppleStoreError('Apple Store authentication was rejected.')
    if get_credentials: Path(path).write_text('state')
    return Account()
AppleMusicApi.from_apple_auth = from_apple_auth
ripped = []
async def rip(self, media, output, **k):
    ripped.append([media.id, k['codec'].value]); shutil.copy(M4A, output)
gamdl.download.Downloader.download = rip
def signed_in(): Path(apple._note()).write_text(''); Path(apple._file()).write_text('state')
class Phone:
    def __init__(self): self.files = {}
    def stopping(self): return False
    def publish(self, path, folder, name):
        self.files[folder + '/' + name] = path_info(path); return folder + '/' + name
    def exists(self, uri): return uri in self.files
    def trouble(self): return ''
    def shown(self, folder): return 'Shown/' + folder
    def album(self, uri): return ''
    def delete(self, uri): self.files.pop(uri, None)
    def rename(self, uri, name): pass
    def changed(self): pass
def path_info(path):
    f = FLAC(path); return [f.info.bits_per_sample, f.info.sample_rate, dict(f.tags.as_dict()), len(f.pictures)]
LINK = 'https://music.apple.com/us/album/disco/123?i=456'
'''


def apple(tmp_path, code, m4a=''):
    return run(tmp_path, f'M4A = {str(m4a)!r}\n' + APPLE + code)


@pytest.fixture
def m4a(tmp_path):
    if not shutil.which('ffmpeg'):
        pytest.skip('needs ffmpeg')
    return make(tmp_path / 'apple.m4a', 24, 96000, seconds=5)


def test_links(tmp_path):
    got = apple(tmp_path, '''
def what(link):
    try: return catalog.parse('https://music.apple.com/' + link)[1:]
    except ValueError as e: return str(e)
show([[what(x) for x in ('us/album/disco/123?i=456', 'us/song/tema/456', 'us/song/456?l=es', 'pr/album/disco/123?l=es&i=456')],
      [what(x) for x in ('us/album/1989/123', 'us/artist/311/9', 'us/artist/ana/9/see-all?section=full-albums', 'us/playlist/x/pl.u-abc',
                         'library/playlist/p.abc', 'us/station/ana/ra.9')],
      [what(x) for x in ('us/music-video/x/5', 'us/curator/x/7', 'us/library/albums/l.abc')]])
''')
    assert got[0] == [['track', '456']] * 4
    assert got[1] == [['album', '123'], ['artist', '9'], ['artist', '9'], ['playlist', 'pl.u-abc'], ['playlist', 'p.abc'], ['playlist', 'ra.9']]
    assert all('De Apple Music sirven' in text for text in got[2])


def test_sign_in_asks_for_the_code_and_keeps_no_password(tmp_path):
    got = apple(tmp_path, '''
code_wanted, asked = True, []
before = apple.has_session()
answer = bridge.sign_in('applemusic', 'a@b.c\\nHUSH pass', lambda: asked.append(1) or ' 123456 ')
kept = [str(p) for p in Path(root).rglob('*') if p.is_file() and b"HUSH pass" in p.read_bytes()]
show([before, answer, apple.has_session(), len(asked), opened, kept, apple.check_session()])
''')
    assert got == [False, '', True, 1, [[['a@b.c', 'HUSH pass'], True], [None, False]], [], 'ok']


def test_the_sign_in_survives_starting_the_app_again(tmp_path):
    apple(tmp_path, "show(bridge.sign_in('applemusic', 'a@b.c\\nSECRET'))")
    assert [apple(tmp_path, 'show([apple.has_session(), apple.check_session()])') for _ in range(2)] == [[True, 'ok']] * 2


@pytest.mark.parametrize('change,text', [
    ("refused = AppleStoreError('Apple Store authentication was rejected.')", 'no aceptó el correo'), ("offline = True", 'No hay conexión'),
    ("active = False", 'no tiene Apple Music activo'), ("code_wanted = True", 'Faltó el código'),
    ("refused = AppleStoreError('Store music token request failed (HTTP 200).')", 'HTTP 200'), ("refused = KeyError('SECRET')", 'KeyError')])
def test_sign_in_that_fails_says_why(tmp_path, change, text):
    got = apple(tmp_path, f"{change}\nshow([bridge.sign_in('applemusic', 'a@b.c\\nSECRET', lambda: ''), apple.has_session()])")
    assert text in got[0] and 'SECRET' not in got[0] and got[1] is False


@pytest.mark.parametrize('change,why', [
    ('offline = True', 'network'), ('status = [401]', 'auth'), ('status = [401, 200]', 'ok'), ('status = [429]', 'busy'), ('status = [500]', 'network'),
    ("refused = AppleStoreError('Store returned HTTP 401', status_code=401)", 'auth'), ("refused = AppleStoreError('Apple Account sign-in is required.')", 'auth')])
def test_the_state_of_the_account(tmp_path, change, why):
    assert apple(tmp_path, f'''
from requests.adapters import HTTPAdapter
signed_in()
{change}
show(apple.check_session())
''') == why


def test_a_lost_connection_is_not_remembered(tmp_path):
    assert apple(tmp_path, '''
signed_in(); offline = True; first = apple.check_session(); offline = False
show([first, apple.check_session()])
''') == ['network', 'ok']


@pytest.mark.parametrize('quality,codec', [('hifi', 'alac'), ('lossless', 'alac-lossless')])
def test_a_song_reaches_music_as_flac(tmp_path, m4a, quality, codec):
    got = apple(tmp_path, f'''
signed_in(); store, phone = Store(os.path.join(HOME, 'q.db')), Phone()
answer = json.loads(worker.add(store, LINK, {quality!r}))
ended = worker.work(store, phone)
again = json.loads(worker.add(store, LINK, {quality!r})); worker.work(store, phone)
show([answer, ended, phone.files, ripped, [r['state'] for r in store.snapshot()], json.loads(worker.failures(store, answer.get('request', 0)))])
''', m4a)
    assert got[1] == 'empty' and got[5] == [], got
    (name, (bits, rate, tags, pictures)), = got[2].items()
    assert name.startswith('Music/OrpheusDL/Ana/Disco/') and name.endswith('.flac')
    assert (bits, rate, pictures) == (24, 96000, 1)
    assert tags['title'] == ['Tema'] and tags['isrc'] == ['USAAA1234567']
    assert got[3] == [['456', codec]] and got[4] == ['done', 'done']  # the second time it was already there


@pytest.mark.parametrize('change,text', [
    ("SONG['attributes']['audioTraits'] = ['lossy-stereo']", 'sin pérdida'), ("del SONG['attributes']['playParams']", 'sin pérdida'),
    ("M4A = str(FIXTURES / 'none')", '')])
def test_a_song_that_cannot_be_downloaded_says_so(tmp_path, change, text):
    got = apple(tmp_path, f'''
{change}
signed_in(); store, phone = Store(os.path.join(HOME, 'q.db')), Phone(); interface._pace = lambda s: None
request = json.loads(worker.add(store, LINK, 'hifi'))['request']; ended = worker.work(store, phone)
show([ended, phone.files, json.loads(worker.failures(store, request))])
''')
    assert got[0] == 'empty' and got[1] == {} and len(got[2]) == 1 and text in got[2][0]['reason']


def test_a_connection_lost_in_the_middle_waits(tmp_path):
    got = apple(tmp_path, '''
signed_in(); store, phone = Store(os.path.join(HOME, 'q.db')), Phone(); interface._pace = lambda s: None
async def cut(self, *a, **k):
    global offline; offline = True; raise GamdlTransportError('cut')
gamdl.download.Downloader.download = cut
worker.add(store, LINK, 'hifi'); show([worker.work(store, phone), store.snapshot()[0]['state'], phone.files])
''')
    assert got == ['network:applemusic', 'waiting', {}]


def test_the_pause_between_songs(tmp_path, m4a):
    got = apple(tmp_path, '''
signed_in(); waited = []; interface._pace = waited.append
apple.module().get_track_download(LINK); show(waited)
''', m4a)
    assert got == [30.0]


def test_the_real_gamdl_takes_what_it_is_asked(tmp_path):
    """The fakes above would hide a change of names in gamdl. This one is not fake, and ends before the network."""
    got = run(tmp_path, '''
import inspect
from gamdl.download import Downloader
from gamdl.drm import Drm
from gamdl.media import Song, SongCodec
apple = service('applemusic'); bridge.orpheus()
Path(apple._note()).write_text('')
Drm.from_account(None); Song.from_id('1', api=None)
inspect.signature(Downloader.download).bind(None, None, 'x', codec=SongCodec.ALAC, tag=False, include_cover=False)
state = apple.check_session()
show([state, os.path.exists(apple._file()), SongCodec.ALAC_LOSSLESS.value, bridge.sign_in('applemusic', '\\n')])
''')
    assert got[:3] == ['auth', True, 'alac-lossless'] and 'email and password are required' in got[3]


# Albums, playlists, stations and artists

LISTS = '''
import copy, matching, abq
abq.tool().time.sleep = lambda s: None
interface._pace = lambda s: None
posts, dead, lost = [], [], []
def track(i, **data):
    one = copy.deepcopy(SONG); one['id'] = i
    one['attributes'].update(name='Tema ' + i, isrc='ISRC' + i, url='https://music.apple.com/us/album/disco/123?i=' + i, **data)
    one['attributes']['extendedAssetUrls'] = {'enhancedHls': 'https://hls/master.m3u8?' + i}; del one['relationships']['albums']; return one
def plain(i, **data): return {'id': 'i.' + i, 'type': 'library-songs', 'attributes': {'playParams': {'catalogId': i} if i.isdecimal() else {}}}
ANSWERS = {'/v1/catalog/us/albums/123': {'data': [{'id': '123', 'attributes': {'name': 'Disco', 'artistName': 'Ana', 'trackCount': 2},
               'relationships': {'tracks': {'data': [track('1'), {'id': '5', 'type': 'music-videos'}, track('2')]}}}]},
           '/v1/catalog/us/playlists/pl.x': {'data': [{'attributes': {'name': 'Mix'}}]},
           '/v1/catalog/us/playlists/pl.x/tracks': {'data': [track('2'), track('1')], 'next': '/v1/more'}, '/v1/more': {'data': [track('2')]},
           '/v1/me/library/playlists/p.x': {'data': [{'attributes': {'name': 'Mía'}}]},
           '/v1/me/library/playlists/p.x/tracks': {'data': [plain('2'), plain('upload'), plain('1'), plain('2')]},
           '/v1/catalog/us/stations/ra.9': {'data': [{'attributes': {'name': 'Radio Ana'}}]},
           '/v1/catalog/us/artists/9': {'data': [{'attributes': {'name': 'Ana'}}]},
           '/v1/catalog/us/artists/9/albums': {'data': [
               {'id': str(n), 'type': 'albums', 'attributes': {'name': 'D%d' % n, 'artistName': who, 'trackCount': 5, 'releaseDate': '2020-05-01'},
                'relationships': {'artists': {'data': [{'id': w} for w in ids]}}} for n, who, ids in ((1, 'Ana', ['9']), (2, 'Leo', ['8']), (3, 'Ana & Leo', ['8', '9']))]}}
plays = [['2', '1'], ['1', '3']]
basic = net
def net(self, method, url, **k):
    path, params = urlparse(url).path, k.get('params') or {}
    if path == '/master.m3u8' and urlparse(url).query in lost:
        lost.remove(urlparse(url).query); raise requests.ConnectionError('cut')
    if path == '/master.m3u8' and urlparse(url).query in dead: return Reply(b'nothing', url)
    if offline: return basic(self, method, url, **k)
    if path.endswith('/next-tracks/ra.9'):
        posts.append(method); code = status[0] if len(status) == 1 else status.pop(0)
        return Reply({'data': [{'id': i, 'type': 'songs'} for i in (plays.pop(0) if plays else ['1'])]} if code == 200 else {}, url, code)
    if path == '/v1/catalog/us/songs' and 'ids' in params: return Reply({'data': [track(i) for i in sorted(params['ids'].split(','))]}, url)
    if path == '/v1/catalog/us/songs': return Reply({'data': EDITIONS}, url)
    if path.startswith('/v1/catalog/us/songs/'):
        one = track(path.split('/')[-1]); one['relationships']['albums'] = SONG['relationships']['albums']; return Reply({'data': [one]}, url)
    return Reply(ANSWERS[path], url) if path in ANSWERS else basic(self, method, url, **k)
requests.Session.request = net
EDITIONS = []
signed_in()
def listing(kind, i):
    got = catalog.songs('applemusic', kind, i); return [got['title'], [s['id'] for s in got['songs']], got['listed'], got['total']]
def why(ask):
    try: return ask()
    except bridge.NotReady as e: return [e.why, e.service]
    except Exception as e: return type(e).__name__ + str(e)
'''


def lists(tmp_path, code, m4a=''):
    return apple(tmp_path, LISTS + code, m4a)


def test_an_album_gives_its_songs_with_their_real_quality(tmp_path):
    got = lists(tmp_path, "one = catalog.songs('applemusic', 'album', '123'); show([listing('album', '123'), one['artist'], one['songs'][0]['own'], apple.single('album', '123')])")
    assert got[0] == ['Disco', ['1', '2'], 2, 2] and got[1] == 'Ana' and got[3] == ['Disco', 'Ana', 2, 10]
    assert [got[2][k] for k in ('isrc', 'album_id', 'artist_id', 'quality', 'service')] == ['ISRC1', '123', '9', [24, 96.0], 'applemusic']


def test_playlists_keep_their_order_and_repeats(tmp_path):
    got = lists(tmp_path, "show([listing('playlist', 'pl.x'), listing('playlist', 'p.x')])")
    assert got == [['Mix', ['2', '1', '2'], 3, 3], ['Mía', ['2', '1', '2'], 3, 4]]  # one is a file of the owner's own


def test_a_station_gives_what_it_plays_until_it_repeats_itself(tmp_path):
    got = lists(tmp_path, "apple.module().session.storefront; status = [401, 200]; show([listing('playlist', 'ra.9'), len(posts), set(posts) == {'POST'}])")
    assert got == [['Radio Ana', ['2', '1', '3'], 3, 3], 8, True]


def test_a_station_that_refuses_the_account_ends(tmp_path):
    assert 'cerró tu sesión' in lists(tmp_path, "status = [401]; show(why(lambda: listing('playlist', 'ra.9')))")


def test_an_artist_shows_only_their_own_albums(tmp_path):
    got = lists(tmp_path, '''
name, found, received, total = apple.discography('artist', '9'); e = apple.edition(found['1'], 'hifi')
show([name, sorted(found), received, total, apple.album_size(found['1'])[0], e.name, e.artist, e.release_year])
''')
    assert got == ['Ana', ['1', '3'], 2, 2, 5, 'D1', 'Ana', 2020]


def test_the_copies_of_a_recording_are_the_lossless_ones(tmp_path):
    got = lists(tmp_path, '''
EDITIONS[:] = [track('1', audioTraits=['lossy-stereo']), track('2'), track('3')]; dead.append('3')
for e in EDITIONS: e['attributes']['isrc'] = 'SAME'
show([[r['id'], r['_quality']] for r in apple.copies('same')])
''')
    assert got == [['2', [24, 96.0]]]


def test_a_lost_connection_never_looks_like_a_missing_song(tmp_path):
    """The PC's module takes both for "no lossless", and an artist read that way would be kept for a month."""
    got = lists(tmp_path, '''
EDITIONS[:] = [track('2')]; one = track('2'); client = apple.module().session; client.headers()
lost.append('2'); a = [client.alac_quality(track('2'))]                       # a hiccup
offline = True; lost += ['2'] * 9
a += [why(lambda: client.alac_quality(one)), '_quality' in one, why(lambda: matching._copies('applemusic', 'ISRC2', {}))]
offline = False; lost.clear(); show(a + [client.alac_quality(one), len(matching._copies('applemusic', 'ISRC2', {}))])
''')
    assert got == [[24, 96.0], ['network', 'applemusic'], False, ['network', 'applemusic'], [24, 96.0], 1]


def test_an_album_and_a_playlist_reach_music_with_only_apple(tmp_path, m4a):
    got = lists(tmp_path, '''
store, phone = Store(os.path.join(HOME, 'q.db')), Phone()
a = json.loads(worker.add(store, 'https://music.apple.com/us/album/disco/123', 'hifi')); ended = worker.work(store, phone); one = sorted(phone.files)
b = json.loads(worker.add(store, 'https://music.apple.com/us/playlist/x/pl.x', 'hifi')); worker.start(store, b['request'], 'folder'); worker.work(store, phone)
rows = {r['id']: r for r in store.snapshot()}
show([ended, one, sorted(set(phone.files) - set(one)), [[r['kind'], r['state'], r['sources']] for r in rows.values()], [r[0] for r in ripped]])
''', m4a)
    assert got[0] == 'empty' and len(got[1]) == 2 and all(n.startswith('Music/OrpheusDL/Ana/Disco/') for n in got[1])
    assert [n.split('/')[-1][:3] for n in got[2]] == ['001', '002', '003'] and all('/Playlists/Mix/' in n for n in got[2])
    assert sorted(map(str, got[3])) == sorted(map(str, [['album', 'done', {'applemusic': 2}], ['playlist', 'done', {'applemusic': 3}]]))
    assert got[4] == ['1', '2', '2', '1', '2']
