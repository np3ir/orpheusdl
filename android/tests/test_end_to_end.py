"""The real OrpheusDL code against a fake Qobuz on this computer: only the replies are fake."""
from conftest import run

SERVER = '''
del socket.socket.connect
import io, threading, time, http.server
import requests, catalog, worker
from PIL import Image
from mutagen.flac import FLAC
from store import Store
picture = io.BytesIO(); Image.new('RGB', (300, 300), 'red').save(picture, 'JPEG')
big = os.path.join(HOME, 'big.flac'); shutil.copy(FIXTURES / 'tone.flac', big)
FLAC(big).save(padding=lambda info: 200_000)  # OrpheusDL throws away files under 100 KB
FILES = {'flac': Path(big).read_bytes(), 'jpg': picture.getvalue(), 'mp3': (FIXTURES / 'tone.mp3').read_bytes()}
served = []
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        served.append(self.path); body = FILES[self.path.split('?')[0].rsplit('.', 1)[1]]
        self.send_response(200); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
BASE = 'http://127.0.0.1:%d/' % server.server_address[1]

sign_in_fake()
module = service('qobuz').module(); s = module.session
ALBUM = {'id': 'alb1', 'title': 'Kind of Blue', 'version': None, 'artist': {'id': 1, 'name': 'Miles Davis'}, 'tracks_count': 3,
    'media_count': 2, 'duration': 3, 'parental_warning': False, 'upc': '0001', 'hires_streamable': False, 'maximum_sampling_rate': 44.1,
    'maximum_bit_depth': 16, 'release_date_original': '1959-08-17', 'image': {'large': BASE + 'cover_600.jpg'},
    'genre': {'name': 'Jazz'}, 'label': {'name': 'Columbia'}, 'copyright': 'c'}
def track(i, title, number, disc=1, **extra):
    return {'id': i, 'title': title, 'version': None, 'isrc': 'ISRC%d' % i, 'track_number': number, 'media_number': disc, 'duration': 1,
        'performer': {'id': 1, 'name': 'Miles Davis'}, 'performers': 'Miles Davis, MainArtist', 'parental_warning': False,
        'streamable': True, 'album': dict(ALBUM), **extra}
TRACKS = [track(11, 'So What', 1), track(12, 'Blue in Green', 2), track(13, 'All Blues', 1, 2)]
kind_of_file, asked = 'flac', []
def api(endpoint, params=None, **k):
    asked.append(endpoint)
    if endpoint == 'album/get': return {**ALBUM, 'tracks': {'items': [dict(t) for t in TRACKS]}}
    if endpoint == 'track/get': return dict(next(t for t in TRACKS if str(t['id']) == params['track_id']))
    if endpoint == 'playlist/get': return {'name': 'Lista', 'owner': {'id': 1, 'name': 'me'}, 'duration': 3, 'created_at': 0,
        'tracks': {'total': 2, 'items': [dict(TRACKS[2]), dict(TRACKS[0])]}}
    if endpoint in ('artist/get', 'label/get'): return {'name': 'Miles Davis', 'albums': {'total': 1, 'items': [dict(ALBUM)]}}
    if endpoint == 'track/getFileUrl': return {'url': BASE + 'audio.%s?hmac=SECRET' % kind_of_file, 'bit_depth': 16, 'sampling_rate': 44.1,
        'format_id': int(params['format_id']) if kind_of_file == 'flac' else 5}
    if endpoint == 'user/get': return {}
    raise AssertionError(endpoint)
s.api_call = api
store = Store(os.path.join(HOME, 'queue.db'))
class Phone:
    files = {}
    def stopping(self): return False
    def publish(self, path, folder, name):
        kept = os.path.join(HOME, 'music', str(len(self.files)) + '.flac'); os.makedirs(os.path.dirname(kept), exist_ok=True)
        shutil.copy(path, kept); f = FLAC(kept)
        self.files[kept] = [folder, name, f['title'][0], f['isrc'][0], len(f.pictures)]; return kept
    def exists(self, uri): return uri in self.files
    def trouble(self): return ''
    def shown(self, folder): return 'Shown/' + folder
    def delete(self, uri): self.files.pop(uri)
    def changed(self): pass
phone = Phone()
def get(link, place='library'):
    r = json.loads(worker.add(store, 'https://open.qobuz.com/' + link, 'lossless'))['request']; worker.start(store, r, place)
    return worker.work(store, phone), next(x['state'] for x in store.snapshot() if x['id'] == r)
'''
FOLDER = 'Music/OrpheusDL/Miles Davis/Kind of Blue'


def test_album_then_the_whole_artist(tmp_path):
    got = run(tmp_path, SERVER + '''
first = get('album/alb1'); files = list(phone.files.values()); asked.clear()
show([first, files, get('artist/1'), asked, len(phone.files)])
''')
    assert got[0] == ['empty', 'done']
    assert got[1] == [
        [f'{FOLDER}/CD 1', '01. Miles Davis - So What.flac', 'So What', 'ISRC11', 1],
        [f'{FOLDER}/CD 1', '02. Miles Davis - Blue in Green.flac', 'Blue in Green', 'ISRC12', 1],
        [f'{FOLDER}/CD 2', '01. Miles Davis - All Blues.flac', 'All Blues', 'ISRC13', 1]]
    assert got[2] == ['empty', 'done'] and got[3] == ['artist/get', 'album/get'] and got[4] == 3


def test_track_and_playlist(tmp_path):
    got = run(tmp_path, SERVER + '''
show([get('track/12'), get('playlist/9', 'folder'), [v[:3] for v in phone.files.values()]])
''')
    assert got[:2] == [['empty', 'done']] * 2
    assert got[2][0][0].startswith(FOLDER) and got[2][0][2] == 'Blue in Green'
    assert got[2][1:] == [['Music/OrpheusDL/Playlists/Lista', '001 - Miles Davis - All Blues.flac', 'All Blues'],
                          ['Music/OrpheusDL/Playlists/Lista', '002 - Miles Davis - So What.flac', 'So What']]


def test_mp3_from_qobuz_never_reaches_music(tmp_path):
    got = run(tmp_path, SERVER + "kind_of_file = 'mp3'; show([get('track/12'), phone.files, store.failures(1)])")
    assert got[0] == ['empty', 'failed'] and got[1] == {} and 'SECRET' not in str(got[2]) and got[2][0]['reason']


def test_offline_answers_quickly(tmp_path):
    got = run(tmp_path, '''
def down(*a, **k): raise OSError('network is unreachable')
socket.socket.connect = down; socket.getaddrinfo = down
import time, worker
from store import Store
sign_in_fake(); store = Store(os.path.join(HOME, 'q.db'))
class Phone:
    def stopping(self): return False
    def changed(self): pass
    def trouble(self): return ''
    def shown(self, folder): return 'Shown/' + folder
store.add_request('qobuz', 'album', 'a', 'T', 'lossless', [{'kind': 'album', 'id': 'a', 'title': 'T', 'artist': 'X', 'artist_filter': None, 'place': 'library'}], False, {})
began = time.time(); answer = json.loads(worker.add(store, 'https://open.qobuz.com/label/5', 'lossless'))
result = worker.work(store, Phone()); show([answer, result, time.time() - began])
''')
    assert got[0] == {'error': 'No hay conexión con Qobuz\x1fNo connection to Qobuz'} and got[1] == 'network:qobuz' and got[2] < 40
