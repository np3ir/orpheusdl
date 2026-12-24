import json
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

from aio.app import create_app
from aio.apple import Apple
from .test_apple import PREP, FakeWrapper

H = {'Host': 'localhost:8765', 'Origin': 'http://localhost:8765'}


def make(dirs, tmp_path, monkeypatch, wrapper):
    data, music = dirs
    (data / 'config' / 'settings.json').write_text(json.dumps({}))
    monkeypatch.setenv('FAKE_ABQ_LOG', str(tmp_path / 'calls.log'))
    fake_aio = [sys.executable, str(Path(__file__).with_name('fake_abq.py'))]
    app = create_app(data, music, fake_aio, recover=lambda *a, **k: None)
    app.state.apple = Apple(data, wrapper.url, prepare_cmd=PREP, worker='w')
    return app


def test_apk_upload_login_and_2fa(dirs, tmp_path, monkeypatch):
    w = FakeWrapper()
    try:
        app = make(dirs, tmp_path, monkeypatch, w)
        with TestClient(app, base_url='http://localhost:8765') as c:
            assert c.get('/api/apple', headers=H).json()['state'] == 'absent'
            r = c.post('/api/apple/apk', files={'file': ('a.apkm', b'PK 3.5.0')}, headers=H)
            assert r.status_code == 400 and '1109' in r.json()['detail']
            r = c.post('/api/apple/apk', files={'file': ('a.apkm', b'PK 1109')}, headers=H)
            assert r.status_code == 200
            assert not list((dirs[0] / 'apple').glob('upload*'))
            assert c.get('/api/apple', headers=H).json()['state'] == 'logged_out'
            r = c.post('/api/apple/login', json={'apple_id': 'me@icloud.com', 'password': 'right'}, headers=H)
            assert r.json() == {'state': 'challenge'} and 'right' not in r.text
            assert c.post('/api/apple/challenge', json={'code': '123456'}, headers=H).json() == {'state': 'ok'}
            assert c.get('/api/apple', headers=H).json()['state'] == 'logged_in'
    finally:
        w.server.shutdown()


def test_jobs_skip_apple_when_not_logged_in(dirs, tmp_path, monkeypatch):
    w = FakeWrapper()
    try:
        app = make(dirs, tmp_path, monkeypatch, w)
        with TestClient(app, base_url='http://localhost:8765') as c:
            jid = c.post('/api/jobs', json={'url': 'https://tidal.com/album/1'}, headers=H).json()['id']
            for _ in range(100):
                if c.get(f'/api/jobs/{jid}', headers=H).json()['state'] == 'done':
                    break
                time.sleep(0.05)
        args = (tmp_path / 'calls.log').read_text(encoding='utf-8').splitlines()[0]
        assert args.endswith('--services qobuz,tidal,deezer')
    finally:
        w.server.shutdown()
