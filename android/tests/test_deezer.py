"""Deezer: the module and OrpheusDL are the real ones; only what Deezer answers is fake."""
import pytest

from conftest import run
from test_tidal import LOCAL, SERVER

ARL = 'SECRETARL'
DEEZER = '''
os.environ['ORPHEUS_DEEZER_RPM'] = '100000'  # no real pauses against a fake Deezer
import io, requests, catalog, worker
from urllib.parse import urlparse
from mutagen.flac import FLAC
from store import Store
import modules.deezer.interface
deezer = service('deezer')
class Reply(requests.Response):
    def __init__(self, body, url=''):
        super().__init__(); self.status_code, self.url = 200, url; data = json.dumps(body).encode()
        self.raw = io.BytesIO(data); self.headers['Content-Length'] = str(len(data))
asked, answers, offline = [], {}, False
def net(self, method, url, **k):
    if offline: raise requests.ConnectionError('SECRETARL at ' + url)
    where = urlparse(url)
    if method.upper() == 'HEAD': return Reply({}, url)
    if where.path == '/ajax/gw-light.php':
        name = k['params']['method']; asked.append(name); answer = answers[name]
        if k['params']['api_token'] not in ('', 'T'): return Reply({'error': {'VALID_TOKEN_REQUIRED': 'Invalid CSRF token'}, 'results': {}, 'payload': None}, url)
        if callable(answer): answer = answer(k.get('json') or {})
        if isinstance(answer, Exception): raise answer
        return Reply({'error': [], 'results': answer, 'payload': None}, url)
    name = where.netloc + where.path; asked.append(name); answer = answers[name]
    return Reply(answer(k) if callable(answer) else answer, url)
requests.Session.request = net
def user(i=7, flac=True): return {'checkForm': 'T', 'COUNTRY': 'US', 'USER': {'USER_ID': i, 'SETTING': {'global': {'language': 'en'}},
    'OPTIONS': {'license_token': 'L', 'web_hq': flac, 'web_lossless': flac}}}
answers['deezer.getUserData'] = user()
def signed_in(): bridge.store('deezer', 'arl', 'SECRETARL')
'''


def deezer(tmp_path, code):
    return run(tmp_path, DEEZER + code)


def test_sign_in_keeps_the_session(tmp_path):
    got = deezer(tmp_path, "before = deezer.has_session(); show([before, deezer.sign_in('SECRETARL'), deezer.has_session(), deezer.check_session()])")
    assert got == [False, '', True, 'ok']


@pytest.mark.parametrize('change,text', [
    ("answers['deezer.getUserData'] = user(0)", 'no aceptó'), ("answers['deezer.getUserData'] = user(flac=False)", 'no incluye FLAC'),
    ("offline = True", 'No hay conexión'), ("answers['deezer.getUserData'] = {'x': 'SECRETARL'}", 'no aceptó')])
def test_sign_in_that_fails_says_why_and_keeps_nothing(tmp_path, change, text):
    got = deezer(tmp_path, f'''
import modules.deezer.dzapi as d; d.sleep = lambda s: None
{change}
show([deezer.sign_in('SECRETARL'), deezer.has_session()])
''')
    assert text in got[0] and ARL not in got[0] and got[1] is False


@pytest.mark.parametrize('change,why', [
    ("answers['deezer.getUserData'] = user(0)", 'auth'), ("answers['deezer.getUserData'] = user(flac=False)", 'auth'), ("offline = True", 'network')])
@pytest.mark.parametrize('loaded', [True, False])
def test_closed_session_and_no_network(tmp_path, change, why, loaded):
    if loaded and 'False' in change:
        pytest.skip('a plan that ends is noticed when the module loads')
    got = deezer(tmp_path, f'''
import modules.deezer.dzapi as d; d.sleep = lambda s: None
signed_in()
if {loaded}: deezer.module()
{change}
error = json.loads(worker.add(Store(os.path.join(HOME, 'q.db')), 'https://www.deezer.com/album/1', 'lossless'))['error']
show([deezer.check_session(), error])
''')
    assert got[0] == why and ARL not in got[1] and ('Entra otra vez' if why == 'auth' else 'No hay conexión') in got[1]


def test_quality_is_always_cd(tmp_path):
    got = deezer(tmp_path, '''
signed_in(); answers['deezer.pageAlbum'] = {'DATA': {'ALB_TITLE': 'Disc', 'ART_NAME': 'X', 'NUMBER_TRACK': '2', 'DURATION': '100'}}
store = Store(os.path.join(HOME, 'q.db')); worker.add(store, 'https://www.deezer.com/album/1', 'hifi')
r = store.snapshot()[0]; show([r['quality'], r['service'], r['info']['songs'], r['info']['bytes']])
''')
    assert got == ['lossless', 'deezer', 2, 100 * 110_000]


def test_artist_is_listed_without_opening_each_album(tmp_path):
    got = deezer(tmp_path, '''
signed_in()
def album(i, title='', **x): return {'ALB_ID': str(i), 'ALB_TITLE': title or 'N%d' % i, 'ART_NAME': 'X', 'NUMBER_TRACK': '10',
    'ORIGINAL_RELEASE_DATE': '%d-01-01' % (1000 + i), 'EXPLICIT_ALBUM_CONTENT': {'EXPLICIT_LYRICS_STATUS': 0}, **x}
rows = [album(1, 'One'), album(2, 'One', EXPLICIT_ALBUM_CONTENT={'EXPLICIT_LYRICS_STATUS': 1}), album(3, NUMBER_TRACK='1'), *[album(i) for i in range(4, 603)]]
answers['album.getDiscography'] = lambda j: {'total': len(rows), 'data': rows[j['start']:j['start'] + 500]}
answers['artist.getData'] = {'ART_NAME': 'X'}
deezer.module(); asked.clear()
r = catalog.expand('deezer', 'artist', '5', 'lossless'); ids = [a['id'] for a in r['albums']]
show([asked, r['listed'], r['total'], len(ids), '1' in ids, ids[0], ids[-1], r['songs'], r['title']])
''')
    assert got == [['album.getDiscography'] * 2 + ['artist.getData'], 602, 602, 601, False, '602', '3', 6001, 'X']


# The song is encrypted here the way Deezer does it, and a real local server hands it over
WORLD = '''
del socket.socket.connect
cuts_left = 0
class Cutter(Handler):
    def do_GET(self):
        global cuts_left
        if self.path.startswith('/song') and cuts_left:
            cuts_left -= 1; body = FILES[self.path.split('?')[0]]
            self.send_response(200); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body[:50000]); return
        Handler.do_GET(self)
server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Cutter); threading.Thread(target=server.serve_forever, daemon=True).start()
BASE = 'http://127.0.0.1:%d/' % server.server_address[1]
fake = requests.Session.request
requests.Session.request = lambda self, method, url, **k: (real_request if url.startswith(BASE) else fake)(self, method, url, **k)
signed_in(); client = deezer.module().session
modules.deezer.interface.ModuleInterface.get_image_url = lambda self, *a: BASE + 'cover.jpg'
from Cryptodome.Cipher import Blowfish
def encrypted(i):
    out = b''
    for n, at in enumerate(range(0, len(whole), 2048)):
        piece = whole[at:at + 2048]
        if n % 3 == 0 and len(piece) == 2048: piece = Blowfish.new(client._get_blowfish_key(i), Blowfish.MODE_CBC, bytes(range(8))).encrypt(piece)
        out += piece
    return out
def flat(i, n): return {'SNG_ID': str(i), 'SNG_TITLE': 'Song %d' % n, 'VERSION': '', 'ISRC': 'ISRC%d' % n, 'DURATION': '2', 'TRACK_NUMBER': str(n), 'DISK_NUMBER': '1',
    'ART_NAME': 'X', 'ALB_ID': '50', 'ALB_TITLE': 'Disc'}
def page(i, n, **x): return {'DATA': {**flat(i, n), 'ART_ID': '5', 'ALB_PICTURE': 'aa', 'TRACK_TOKEN': 'token%s' % i, 'TRACK_TOKEN_EXPIRE': 9999999999, 'FILESIZE_FLAC': '100',
    'FILESIZE_MP3_320': '10', 'FILESIZE_MP3_128': '10', 'AVAILABLE_COUNTRIES': {'STREAM_ADS': ['US']}, 'PHYSICAL_RELEASE_DATE': '2020-01-01', 'EXPLICIT_LYRICS': '0', **x}}
pages = {'51': page(51, 1), '52': page(52, 2)}
FILES.update({'/song%s' % i: encrypted(i) for i in (51, 52, 93)})
answers.update({'deezer.pageTrack': lambda j: pages[str(j['sng_id'])], 'song.getLyrics': {}, 'song.getData': {'SNG_CONTRIBUTORS': {}},
    'deezer.pageAlbum': {'DATA': {'ALB_ID': '50', 'ALB_TITLE': 'Disc', 'ART_NAME': 'X', 'ART_ID': '5', 'ALB_PICTURE': 'aa', 'UPC': '1', 'LABEL_NAME': 'L', 'NUMBER_TRACK': '2',
        'DURATION': '4', 'PHYSICAL_RELEASE_DATE': '2020-01-01', 'EXPLICIT_ALBUM_CONTENT': {'EXPLICIT_LYRICS_STATUS': 0}}, 'SONGS': {'data': [flat(51, 1), flat(52, 2)]}},
    'deezer.pagePlaylist': {'DATA': {'TITLE': 'Lista', 'NB_SONG': 2, 'DURATION': 4, 'PARENT_USERNAME': 'me', 'PARENT_USER_ID': '1', 'DATE_ADD': '2020-01-01', 'DESCRIPTION': '',
        'PLAYLIST_PICTURE': 'aa'}, 'SONGS': {'data': [flat(52, 2), flat(51, 1)]}},
    'media.deezer.com/v1/get_url': lambda k: {'data': [{'media': [{'sources': [{'url': BASE + 'song' + k['json']['track_tokens'][0].removeprefix('token') + '?sig=SECRET'}]}]}]},
    'api.deezer.com/playlist/9': {'picture_xl': BASE + 'cover.jpg'}, 'api.deezer.com/track/51': {}, 'api.deezer.com/track/52': {}, 'api.deezer.com/track/93': {}})
store = Store(os.path.join(HOME, 'queue.db'))
class Phone:
    files = {}
    def stopping(self): return False
    def publish(self, path, folder, name):
        kept = os.path.join(HOME, 'music', str(len(self.files)) + '.flac'); os.makedirs(os.path.dirname(kept), exist_ok=True)
        shutil.copy(path, kept); f = FLAC(kept); data = open(kept, 'rb').read()
        self.files[kept] = [folder, name, f['title'][0], f['isrc'][0], len(f.pictures), data.endswith(whole[-100000:])]; return kept
    def exists(self, uri): return uri in self.files
    def trouble(self): return ''
    def shown(self, folder): return 'Shown/' + folder
    def delete(self, uri): self.files.pop(uri)
    def changed(self): pass
phone = Phone()
def get(link, place='library'):
    r = json.loads(worker.add(store, 'https://www.deezer.com/' + link, 'lossless'))['request']; worker.start(store, r, place)
    return worker.work(store, phone), next(x['state'] for x in store.snapshot() if x['id'] == r), store.failures(r)
'''
OK = ['empty', 'done', []]


def world(tmp_path, code):
    return run(tmp_path, LOCAL + DEEZER + SERVER + WORLD + code)


def test_deezer_album_end_to_end(tmp_path):
    got = world(tmp_path, "show([get('album/50'), list(phone.files.values()), get('album/50'), len(phone.files)])")
    folder = 'Music/OrpheusDL/X/Disc'
    assert got == [OK, [[folder, '01. X - Song 1.flac', 'Song 1', 'ISRC1', 1, True], [folder, '02. X - Song 2.flac', 'Song 2', 'ISRC2', 1, True]], OK, 2]


def test_deezer_playlist_and_track(tmp_path):
    got = world(tmp_path, "show([get('playlist/9', 'folder'), get('track/51'), [v[1:3] for v in phone.files.values()]])")
    assert got == [OK, OK, [['001 - X - Song 2.flac', 'Song 2'], ['002 - X - Song 1.flac', 'Song 1'], ['X - Song 1.flac', 'Song 1']]]


def test_cut_song_starts_again_from_zero(tmp_path):
    got = world(tmp_path, "cuts_left = 1; show([get('track/51'), [v[-1] for v in phone.files.values()], cuts_left])")
    assert got == [OK, [True], 0]


def test_song_without_flac_is_taken_from_another_copy_or_explained(tmp_path):
    got = world(tmp_path, '''
pages['51']['DATA']['FILESIZE_FLAC'] = '0'; pages['93'] = page(93, 1); alb = lambda i: {'id': i, 'title_short': 'S', 'title_version': '',
    'contributors': [], 'explicit_lyrics': False, 'album': {'title': 'D'}}
answers['api.deezer.com/track/isrc:ISRC1'] = alb(93); first = get('track/51')
answers['api.deezer.com/track/isrc:ISRC1'] = {'error': {'type': 'DataException', 'message': 'no data', 'code': 800}}; second = get('track/51')
show([first, len(phone.files), second])
''')
    assert got[:2] == [OK, 1] and got[2][1] == 'failed' and got[2][2][0]['reason'].startswith('Deezer no la tiene en FLAC')


def test_songs_uploaded_by_users_fail_without_stopping_the_playlist(tmp_path):
    got = world(tmp_path, '''
answers['deezer.pagePlaylist']['SONGS']['data'][0] = {**flat(-7, 2), 'ISRC': ''}
show(get('playlist/9', 'folder'))
''')
    assert got[:2] == ['empty', 'done_with_failures'] and len(got[2]) == 1 and got[2][0]['reason'].startswith('Deezer no la tiene en FLAC')


def test_old_page_token_is_renewed(tmp_path):
    got = world(tmp_path, '''
client.api_token = 'OLD'
show([get('album/50'), len(phone.files)])
''')
    assert got == [OK, 2]
