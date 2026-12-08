import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aio.app import create_app

FAKE = [sys.executable, str(Path(__file__).with_name('fake_abq.py'))]
H = {'Host': 'localhost:8765', 'Origin': 'http://localhost:8765'}


@pytest.fixture
def api(dirs, tmp_path, monkeypatch):
    monkeypatch.setenv('FAKE_ABQ_LOG', str(tmp_path / 'calls.log'))
    data, music = dirs
    app = create_app(data, music, FAKE, recover=lambda *a, **k: None)
    with TestClient(app, base_url='http://localhost:8765') as c:
        yield c


def test_submit_then_poll_until_done(api):
    r = api.post('/api/jobs', json={'url': 'https://tidal.com/album/1', 'quality': 'best'}, headers=H)
    assert r.status_code == 200
    jid = r.json()['id']
    for _ in range(100):
        job = api.get(f'/api/jobs/{jid}', headers=H).json()
        if job['state'] == 'done':
            break
        time.sleep(0.05)
    assert job['state'] == 'done' and 'To download: 3' in job['summary']
    assert [j['id'] for j in api.get('/api/jobs', headers=H).json()['jobs']] == [jid]


def test_bad_url_is_400(api):
    r = api.post('/api/jobs', json={'url': 'file:///etc/passwd', 'quality': 'best'}, headers=H)
    assert r.status_code == 400


def test_unknown_job_is_404(api):
    assert api.get('/api/jobs/nope', headers=H).status_code == 404
