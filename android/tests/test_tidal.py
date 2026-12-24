"""TIDAL: the module and OrpheusDL are the real ones; only what TIDAL answers is fake."""
import pytest

from conftest import run

TIDAL = '''
import base64, io, requests, catalog, worker
from datetime import datetime, timedelta
from urllib.parse import urlparse
from mutagen.flac import FLAC
from store import Store
import modules.tidal.tidal_api as api
import modules.tidal.interface
api._tidal_gate._interval = 0
import utils.tidal_throttle as pace; pace.resolve_tidal_throttle = lambda *a: None
tidal = service('tidal')
class Reply(requests.Response):
    def __init__(self, status, body, url=''):
        super().__init__(); self.status_code, self.url = status, url
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.raw = io.BytesIO(data); self.headers['Content-Length'] = str(len(data))
asked, answers = [], {}
def net(self, method, url, **k):
    path = urlparse(url).path.removeprefix('/v1/'); asked.append(path)
    answer = answers.get(path, down if path not in answers else None)
    if callable(answer): answer = answer(k)
    if isinstance(answer, Exception): raise answer
    return Reply(*(answer if isinstance(answer, tuple) else (200, answer)), url=url)
def down(k): raise AssertionError('not expected: ' + asked[-1])
requests.Session.request = net
requests.Session.get = lambda self, url, **k: net(self, 'GET', url, **k)
TOKEN = {'access_token': 'ACCESS', 'refresh_token': 'REFRESH', 'expires_in': 3600}
answers.update({'oauth2/token': TOKEN, 'sessions': {'userId': 7, 'countryCode': 'US'},
    'users/7/subscription': {'subscription': {'type': 'HIFI'}}})
def signed_in():
    s = {'access_token': 'ACCESS', 'refresh_token': 'REFRESH', 'expires': datetime.now() + timedelta(1), 'user_id': 7, 'country_code': 'US'}
    bridge.store('tidal', 'sessions', {n: dict(s) for n in ('TV', 'MOBILE_DEFAULT', 'MOBILE_ATMOS')})
'''

SIGN_IN = TIDAL + '''
answers['oauth2/device_authorization'] = {'deviceCode': 'DEVICE', 'userCode': 'ABCDE', 'interval': 2, 'expiresIn': 300}
naps, opened = [], []
class Clock:
    now = 0
    def monotonic(self): return self.now
    def sleep(self, s): self.now += s; naps.append(s)
tidal.time = Clock()
pending = (400, {'error': 'authorization_pending', 'sub_status': 1002})
'''


def tidal(tmp_path, code, setup=TIDAL):
    return run(tmp_path, setup + code)


def test_sign_in_waits_for_the_browser(tmp_path):
    got = tidal(tmp_path, '''
turns = [pending, requests.ConnectionError('x'), pending]
answers['oauth2/token'] = lambda k: turns.pop(0) if turns else TOKEN
before = tidal.has_session()
show([before, bridge.sign_in('tidal', opened.append), opened, naps, tidal.has_session(), sorted(bridge.stored('tidal', 'sessions')), tidal.check_session()])
''', SIGN_IN)
    assert got == [False, '', ['https://link.tidal.com/ABCDE'], [2, 2, 2, 2], True, ['MOBILE_ATMOS', 'MOBILE_DEFAULT', 'TV'], 'ok']


@pytest.mark.parametrize('change,text', [
    ("answers['oauth2/token'] = (400, {'error': 'expired_token'})", 'El enlace caducó'),
    ("answers['oauth2/token'] = pending", 'El enlace caducó'),
    ("answers['users/7/subscription'] = {'subscription': {'type': 'FREE'}}", 'no tiene suscripción'),
    ("answers['oauth2/device_authorization'] = requests.ConnectionError('SECRET')", 'No hay conexión'),
    ("answers['oauth2/device_authorization'] = (500, {})", '500')])
def test_sign_in_that_fails_says_why_and_keeps_nothing(tmp_path, change, text):
    got = tidal(tmp_path, change + '\nshow([tidal.sign_in(opened.append), tidal.has_session(), sum(naps) <= 300])', SIGN_IN)
    assert text in got[0] and 'SECRET' not in got[0] and got[1:] == [False, True]


def test_closing_the_app_stops_the_wait(tmp_path):
    got = tidal(tmp_path, "answers['oauth2/token'] = pending; show([bool(tidal.sign_in(opened.append, lambda: len(naps) > 3)), len(naps)])", SIGN_IN)
    assert got == [True, 4]


@pytest.mark.parametrize('change,why', [
    ("answers['oauth2/token'] = (400, {'error': 'invalid_grant', 'userMessage': 'x'}); answers['sessions'] = (401, {}); answers['users/7/subscription'] = (401, {'status': 401, 'subStatus': 11003, 'userMessage': 'x'})", 'auth'),
    ("answers['users/7/subscription'] = {'subscription': {'type': 'FREE'}}", 'auth'),
    ("answers.update({k: requests.ConnectionError('x') for k in list(answers)})", 'network'),
    ("answers.update({k: (503, {'userMessage': 'x'}) for k in list(answers)})", 'network')])
def test_guest_session_never_downloads(tmp_path, change, why):
    got = tidal(tmp_path, f'''
import time; time.sleep = lambda s: None
signed_in(); guest = {{'access_token': 'GUEST', 'expires_in': 9}}
{change}
result = tidal.check_session()
store = Store(os.path.join(HOME, 'q.db'))
class Phone:
    def stopping(self): return False
    def changed(self): pass
    def trouble(self): return ''
    def shown(self, folder): return 'Shown/' + folder
store.add_request('tidal', 'album', 'a', 'T', 'lossless', [{{'kind': 'album', 'id': 'a', 'title': 'T', 'artist': 'X', 'artist_filter': None, 'place': 'library'}}], False, {{}})
show([result, worker.work(store, Phone()), tidal.has_session(), json.loads(worker.view(store))['accounts']['tidal'], json.loads(worker.add(store, 'https://tidal.com/album/1', 'lossless'))['error']])
''')
    assert got[:4] == [why, f'{why}:tidal', True, 'expired' if why == 'auth' else 'in']
    assert ('Entra otra vez' if why == 'auth' else 'No hay conexión') in got[4]


def test_too_many_requests_is_a_pause(tmp_path):
    got = tidal(tmp_path, '''
import time; time.sleep = lambda s: None
signed_in(); tidal.module()
answers['tracks/1'] = (429, {})
try: tidal.track_row('1')
except api.TidalError: pass
api._tidal_429_guard._count = 10
show([tidal.check_session(), tidal.check_session()])
''')
    assert got == ['busy', 'ok']


ARTIST = '''
signed_in()
def album(i, title, **x): return {'id': i, 'title': title, 'numberOfTracks': 10, 'duration': 600, 'releaseDate': '%d-01-01' % (2000 + i), 'explicit': False,
    'audioModes': ['STEREO'], 'mediaMetadata': {'tags': ['LOSSLESS']}, 'artist': {'name': 'X'}, **x}
rows = [album(1, 'One'), album(2, 'One', mediaMetadata={'tags': ['LOSSLESS', 'HIRES_LOSSLESS']}), album(3, 'Two', audioModes=['DOLBY_ATMOS']),
        *[album(i, 'N%d' % i) for i in range(4, 63)]]
singles = [album(70, 'Single', numberOfTracks=1), album(1, 'One')]
def albums(k):
    p = k['params']; items = singles if p.get('filter') else rows
    return {'totalNumberOfItems': len(items), 'items': items[p['offset']:p['offset'] + p['limit']]}
answers.update({'artists/5': {'id': 5, 'name': 'X'}, 'artists/5/albums': albums})
'''


def test_artist_is_listed_without_opening_each_album(tmp_path):
    got = tidal(tmp_path, ARTIST + '''
tidal.module(); asked.clear()
r = catalog.expand('tidal', 'artist', '5', 'lossless'); ids = [a['id'] for a in r['albums']]
show([asked, r['listed'], r['total'], len(ids), '2' in ids, '1' in ids, '3' in ids, ids[0], ids[-1], r['title']])
''')
    assert got == [['artists/5'] + ['artists/5/albums'] * 3, 64, 64, 61, True, False, False, '62', '70', 'X']


SERVER = '''
from PIL import Image
picture = io.BytesIO(); Image.new('RGB', (300, 300), 'red').save(picture, 'JPEG')
whole = (FIXTURES / 'noise16.flac').read_bytes(); dash = (FIXTURES / 'dash16.mp4').read_bytes()
cuts = [i - 4 for i in range(len(dash)) if dash[i:i + 4] == b'moof'] + [len(dash)]
pieces = [dash[:cuts[0]]] + [dash[a:b] for a, b in zip(cuts, cuts[1:])]
import http.server, threading
FILES = {'/whole.flac': whole, '/cover.jpg': picture.getvalue(), **{'/piece%d.mp4' % n: p for n, p in enumerate(pieces)}}
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = FILES[self.path.split('?')[0]]
        self.send_response(200); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
'''
# One song as a plain address and another in pieces, as TIDAL gives them
ALBUM = '''
def b64(text): return base64.b64encode(text.encode()).decode()
MPD = ('<MPD xmlns="urn:mpeg:dash:schema:mpd:2011"><Period><AdaptationSet contentType="audio"><Representation codecs="flac" bandwidth="900000" '
    'audioSamplingRate="44100"><SegmentTemplate initialization="%spiece0.mp4" media="%spiece$Number$.mp4" startNumber="1"><SegmentTimeline>'
    '<S d="1" r="%d"/></SegmentTimeline></SegmentTemplate></Representation></AdaptationSet></Period></MPD>')
def stream(kind):
    def give(k):
        dash = kind == 'dash'; qualities.append(k['params']['audioquality'])
        m = b64(MPD % (BASE, BASE, len(pieces) - 2)) if dash else b64(json.dumps({'codecs': 'flac', 'urls': [BASE + 'whole.flac?token=SECRET']}))
        return {'manifestMimeType': 'application/dash+xml' if dash else 'application/vnd.tidal.bts', 'manifest': m, 'audioQuality': 'LOSSLESS', 'audioMode': 'STEREO'}
    return give
qualities = []
DISC = {'id': 50, 'title': 'Disc', 'numberOfTracks': 2, 'numberOfVolumes': 1, 'duration': 4, 'releaseDate': '2020-01-01', 'explicit': False, 'audioModes': ['STEREO'],
    'audioQuality': 'LOSSLESS', 'mediaMetadata': {'tags': ['LOSSLESS']}, 'artist': {'id': 5, 'name': 'X'}, 'artists': [{'id': 5, 'name': 'X'}], 'cover': 'aa-bb', 'upc': '1', 'copyright': 'c'}
def track(i, n): return {'id': i, 'title': 'Song %d' % n, 'version': None, 'isrc': 'ISRC%d' % n, 'trackNumber': n, 'volumeNumber': 1, 'duration': 2, 'explicit': False,
    'allowStreaming': True, 'streamReady': True, 'streamStartDate': '2020-01-01', 'album': {'id': 50, 'title': 'Disc', 'cover': 'aa-bb'}, 'copyright': 'c',
    'artist': {'id': 5, 'name': 'X'}, 'artists': [{'id': 5, 'name': 'X', 'type': 'MAIN'}], 'mediaMetadata': {'tags': ['LOSSLESS']}, 'audioQuality': 'LOSSLESS', 'audioModes': ['STEREO']}
tracks = [track(51, 1), track(52, 2)]
answers.update({'albums/50': DISC, 'albums/50/items/credits': {'totalNumberOfItems': 2, 'items': [{'type': 'track', 'item': dict(t), 'credits': []} for t in tracks]},
    'albums/50/items': {'totalNumberOfItems': 2, 'items': [{'type': 'track', 'item': dict(t)} for t in tracks]},
    'albums/50/tracks': {'totalNumberOfItems': 2, 'items': [dict(t) for t in tracks]},
    'tracks/51/playbackinfopostpaywall/v4': stream('plain'), 'tracks/52/playbackinfopostpaywall/v4': stream('dash'),
    'tracks/51/lyrics': (404, {'status': 404, 'error': 'Not Found'}), 'tracks/52/lyrics': (404, {'status': 404, 'error': 'Not Found'}),
    'tracks/51': tracks[0], 'tracks/52': tracks[1], 'tracks/51/contributors': {'items': []}, 'tracks/52/contributors': {'items': []},
    'playlists/36ea71a8-445e-41a4-82ab-6628c581535d': {'title': 'Lista', 'numberOfTracks': 2, 'duration': 4, 'created': '2020', 'creator': {'id': 0}, 'type': 'USER'},
    'playlists/36ea71a8-445e-41a4-82ab-6628c581535d/items': {'totalNumberOfItems': 2, 'items': [{'type': 'track', 'item': dict(t)} for t in tracks[::-1]]}})
modules.tidal.interface.ModuleInterface._generate_artwork_url = staticmethod(lambda *a, **k: BASE + 'cover.jpg')
store = Store(os.path.join(HOME, 'queue.db'))
class Phone:
    files = {}
    def stopping(self): return False
    def publish(self, path, folder, name):
        kept = os.path.join(HOME, 'music', str(len(self.files)) + '.flac'); os.makedirs(os.path.dirname(kept), exist_ok=True)
        shutil.copy(path, kept); f = FLAC(kept); self.files[kept] = [folder, name, f['title'][0], f['isrc'][0], len(f.pictures), f.info.total_samples]; return kept
    def exists(self, uri): return uri in self.files
    def trouble(self): return ''
    def shown(self, folder): return 'Shown/' + folder
    def delete(self, uri): self.files.pop(uri)
    def changed(self): pass
phone = Phone()
def get(link, place='library'):
    r = json.loads(worker.add(store, 'https://tidal.com/' + link, 'lossless'))['request']; worker.start(store, r, place)
    return worker.work(store, phone), next(x['state'] for x in store.snapshot() if x['id'] == r), store.failures(r)
'''
# The pictures and songs come through a real local server; the rest of the network stays fake
LOCAL = '''
import requests
real_request, real_get = requests.Session.request, requests.Session.get
'''


def world(tmp_path, code):
    prelude = LOCAL + TIDAL + SERVER + '''
del socket.socket.connect
server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler); threading.Thread(target=server.serve_forever, daemon=True).start()
BASE = 'http://127.0.0.1:%d/' % server.server_address[1]
fake = requests.Session.request
def route(self, method, url, **k): return (real_request if url.startswith(BASE) else fake)(self, method, url, **k)
requests.Session.request = route
requests.Session.get = lambda self, url, **k: route(self, 'GET', url, **k)
signed_in()
''' + ALBUM
    return run(tmp_path, prelude + code)


FOLDER = 'Music/OrpheusDL/X/Disc'


def test_tidal_album_end_to_end(tmp_path):
    got = world(tmp_path, '''
result = get('album/50'); songs = [a for a in asked if a in ('tracks/51', 'tracks/52')]; asked.clear()
show([result, list(phone.files.values()), songs, set(qualities) == {'LOSSLESS'}, get('album/50'), len(phone.files), os.listdir('temp') if os.path.isdir('temp') else []])
''')
    assert got[0] == ['empty', 'done', []], got
    samples = 88200
    assert got[1] == [[FOLDER, '01. X - Song 1.flac', 'Song 1', 'ISRC1', 1, samples], [FOLDER, '02. X - Song 2.flac', 'Song 2', 'ISRC2', 1, samples]]
    assert got[2:] == [[], True, ['empty', 'done', []], 2, []]


def test_tidal_playlist_and_track(tmp_path):
    got = world(tmp_path, '''
first = get('playlist/36ea71a8-445e-41a4-82ab-6628c581535d', 'folder'); again = [a for a in asked if a in ('tracks/51', 'tracks/52')]
show([first, again, get('track/51'), [v[:3] for v in phone.files.values()]])
''')
    folder = 'Music/OrpheusDL/Playlists/Lista'
    assert got == [['empty', 'done', []], [], ['empty', 'done', []], [
        [folder, '001 - X - Song 2.flac', 'Song 2'], [folder, '002 - X - Song 1.flac', 'Song 1'], [FOLDER, 'X - Song 1.flac', 'Song 1']]]


def test_failure_never_shows_the_signed_address(tmp_path):
    got = world(tmp_path, "FILES['/whole.flac'] = b'not music'; show(get('track/51'))")
    assert got[1] == 'failed' and got[2][0]['reason'] and 'SECRET' not in str(got[2])


def test_too_many_requests_says_to_wait(tmp_path):
    got = tidal(tmp_path, '''
signed_in(); tidal.module(); api._tidal_429_guard._count = 10
show(json.loads(worker.add(Store(os.path.join(HOME, 'q.db')), 'https://tidal.com/track/1', 'lossless'))['error'])
''')
    assert 'TIDAL pide esperar unos minutos' in got


def test_session_closed_while_adding_a_link_offers_to_sign_in_and_signing_in_clears_it(tmp_path):
    got = tidal(tmp_path, '''
signed_in(); tidal.module(); store = Store(os.path.join(HOME, 'q.db'))
account = lambda: json.loads(worker.view(store))['accounts']['tidal']
answers.update({'users/7/subscription': (401, {'status': 401, 'subStatus': 11003, 'userMessage': 'x'}), 'tracks/1': (401, {'status': 401, 'subStatus': 11003, 'userMessage': 'x'})})
worker.add(store, 'https://tidal.com/track/1', 'lossless'); before = account()
answers['users/7/subscription'] = {'subscription': {'type': 'HIFI'}}
show([before, bridge.sign_in('tidal', opened.append), account()])
''', SIGN_IN)
    assert got == ['expired', '', 'in']


def test_playlist_with_fewer_songs_than_promised_ends(tmp_path):
    got = tidal(tmp_path, '''
signed_in(); client = tidal.module().session
def page(k):
    if len(asked) > 20: raise SystemExit('endless')
    at = k['params']['offset']; return {'totalNumberOfItems': 120, 'items': [{'n': n} for n in range(at, min(at + 100, 118))]}
answers['playlists/P/items'] = page; asked.clear()
show([len(client.get_playlist_items('P')['items']), len(asked)])
''')
    assert got == [118, 3]
