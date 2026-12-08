import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from aio.apple import Apple

PREP = [sys.executable, str(Path(__file__).with_name('fake_prepare.py'))]


class FakeWrapper:
    """Minimal Wrapper-v2 HTTP API: /health, /session, /session/restore, /session/login, /session/challenge."""
    def __init__(self):
        self.state, self.cached = 'logged_out', False
        self.need_2fa, self.logins = True, []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def reply(self, code, body):
                b = json.dumps(body).encode()
                self.send_response(code); self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)

            def body(self):
                n = int(self.headers.get('Content-Length') or 0)
                return json.loads(self.rfile.read(n) or b'{}')

            def do_GET(self):
                if self.path == '/health': return self.reply(200, {'status': 'ok'})
                if self.path == '/session': return self.reply(200, {'state': outer.state, 'storefront': ''})
                self.reply(404, {'error': {'code': 'not_found'}})

            def do_POST(self):
                b = self.body()
                if self.path == '/session/restore':
                    if outer.cached:
                        outer.state = 'authenticated'; return self.reply(200, {'state': outer.state})
                    return self.reply(403, {'error': {'code': 'session_expired'}})
                if self.path == '/session/login':
                    outer.logins.append(b)
                    if b.get('password') != 'right':
                        return self.reply(401, {'error': {'code': 'invalid_credentials'}})
                    if outer.need_2fa:
                        return self.reply(202, {'status': 'challenge', 'kind': 'code', 'challenge_id': 'c1'})
                    outer.state = 'authenticated'; return self.reply(200, {'state': outer.state})
                if self.path == '/session/challenge':
                    if b == {'challenge_id': 'c1', 'code': '123456'}:
                        outer.state, outer.cached = 'authenticated', True
                        return self.reply(200, {'state': outer.state})
                    return self.reply(400, {'error': {'code': 'invalid_code'}})
                self.reply(404, {'error': {'code': 'not_found'}})

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def wrapper():
    w = FakeWrapper()
    yield w
    w.server.shutdown()


@pytest.fixture
def apple(dirs, wrapper):
    data, _ = dirs
    (data / 'config' / 'settings.json').write_text(json.dumps(
        {'global': {'artist_best_quality': {'prefer_order': ['qobuz', 'applemusic', 'tidal', 'deezer']}}}))
    return Apple(data, wrapper.url, prepare_cmd=PREP, worker='/srv/wrapper/bin/apple-music-worker')


def upload(tmp_path, content):
    p = tmp_path / 'upload.apkm'
    p.write_bytes(content)
    return p


def test_wrong_apk_version_is_refused_cleanly(apple, tmp_path):
    # Review Focus 1
    up = upload(tmp_path, b'PK apple music 3.5.0')
    ok, msg = apple.install_apk(up)
    assert ok is False and '1109' in msg
    assert not (apple.apple_dir / 'rootfs').exists() and not (apple.apple_dir / 'rootfs.tmp').exists()
    assert not up.exists()
    assert apple.status() == 'absent'


def test_valid_apk_creates_rootfs_and_deletes_upload(apple, tmp_path):
    up = upload(tmp_path, b'PK 1109')
    assert apple.install_apk(up)[0] is True
    assert (apple.apple_dir / 'rootfs' / 'worker-profile.json').exists()
    assert not (apple.apple_dir / 'rootfs.tmp').exists() and not up.exists()


def test_reinstall_keeps_the_apple_session(apple, tmp_path):
    apple.install_apk(upload(tmp_path, b'PK 1109'))
    files = apple.apple_dir / 'rootfs' / 'data/data/com.apple.android.music/files'
    (files / 'adi.pb').write_bytes(b'session')
    assert apple.install_apk(upload(tmp_path, b'PK 1109 again'))[0] is True
    assert (files / 'adi.pb').read_bytes() == b'session'


def test_status_starting_when_wrapper_down(dirs, tmp_path):
    data, _ = dirs
    a = Apple(data, 'http://127.0.0.1:9', prepare_cmd=PREP, worker='w')
    (a.apple_dir / 'rootfs').mkdir()
    assert a.status() == 'starting'


def test_login_with_2fa(apple, wrapper, tmp_path):
    apple.install_apk(upload(tmp_path, b'PK 1109'))
    assert apple.status() == 'logged_out'
    assert apple.login('me@icloud.com', 'right') == 'challenge'
    assert apple.challenge('000000') == 'error'
    assert apple.challenge('123456') == 'ok'
    assert apple.status() == 'logged_in'


def test_bad_password(apple, tmp_path):
    apple.install_apk(upload(tmp_path, b'PK 1109'))
    assert apple.login('me@icloud.com', 'wrong') == 'error'


def test_cached_session_is_restored(apple, wrapper, tmp_path):
    apple.install_apk(upload(tmp_path, b'PK 1109'))
    wrapper.cached = True                     # wrapper restarted with a saved session
    assert apple.status() == 'logged_in'


def test_expired_session_downloads_continue_without_apple(apple, wrapper, tmp_path):
    # Review Focus 3: expired session -> page asks to log in, abq runs without applemusic
    apple.install_apk(upload(tmp_path, b'PK 1109'))
    wrapper.cached = False
    assert apple.status() == 'logged_out'
    assert apple.services() == 'qobuz,tidal,deezer'


def test_services_default_when_logged_in(apple, wrapper, tmp_path):
    apple.install_apk(upload(tmp_path, b'PK 1109'))
    wrapper.cached = True
    assert apple.services() is None


def test_services_without_apple_when_absent(apple):
    assert apple.services() == 'qobuz,tidal,deezer'
