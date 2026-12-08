import json
import os
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aio import accounts as acc
from aio import settingsfile
from aio.app import create_app

FAKE_ORPHEUS = [sys.executable, str(Path(__file__).with_name('fake_orpheus.py'))]
H = {'Host': 'localhost:8765', 'Origin': 'http://localhost:8765'}
SEED = {'global': {'general': {'download_path': '/music/'}},
        'modules': {'qobuz': {'username': '', 'password': '', 'user_id': '', 'auth_token': '', 'app_id': 'x'},
                    'deezer': {'email': '', 'password': '', 'arl': '', 'use_arl': 'false'},
                    'spotify': {'username': '', 'client_id': '', 'client_secret': ''},
                    'tidal': {}, 'applemusic': {}}}


@pytest.fixture
def accts(dirs):
    data, _ = dirs
    (data / 'config' / 'settings.json').write_text(json.dumps(SEED), encoding='utf-8')
    return acc.Accounts(data, FAKE_ORPHEUS)


def settings(a):
    return json.loads((a.config_dir / 'settings.json').read_text(encoding='utf-8'))


def test_empty_settings_are_all_missing(accts):
    assert accts.status() == {'tidal': 'missing', 'qobuz': 'missing', 'deezer': 'missing', 'spotify': 'missing'}


def test_saving_qobuz_leaves_deezer_alone(accts):
    accts.save_deezer(email='d@x', password='dp', arl='')
    accts.save_qobuz(username='q@x', password='qp')
    s = settings(accts)
    assert s['modules']['deezer']['email'] == 'd@x' and s['modules']['deezer']['password'] == 'dp'
    assert s['modules']['qobuz']['username'] == 'q@x' and s['modules']['qobuz']['app_id'] == 'x'
    assert accts.status()['qobuz'] == 'ok' and accts.status()['deezer'] == 'ok'


def test_new_qobuz_login_drops_old_token(accts):
    s = settings(accts); s['modules']['qobuz'].update(user_id='1', auth_token='old')
    (accts.config_dir / 'settings.json').write_text(json.dumps(s), encoding='utf-8')
    accts.save_qobuz(username='q@x', password='qp')
    assert settings(accts)['modules']['qobuz']['auth_token'] == ''


def test_deezer_arl_alone_is_enough(accts):
    accts.save_deezer(email='', password='', arl='a' * 192)
    assert settings(accts)['modules']['deezer']['use_arl'] == 'true'
    assert accts.status()['deezer'] == 'ok'


def test_interrupted_save_keeps_valid_json(accts, monkeypatch):
    accts.save_qobuz(username='q@x', password='qp')
    before = (accts.config_dir / 'settings.json').read_text(encoding='utf-8')

    def boom(*a, **k):
        raise OSError('disk full')
    monkeypatch.setattr(settingsfile.os, 'replace', boom)
    with pytest.raises(OSError):
        accts.save_qobuz(username='other', password='x')
    assert (accts.config_dir / 'settings.json').read_text(encoding='utf-8') == before
    assert not [p for p in accts.config_dir.iterdir() if p.name.startswith('.settings')]


def test_save_keeps_a_backup(accts):
    accts.save_qobuz(username='q@x', password='qp')
    accts.save_qobuz(username='q2@x', password='qp')
    bak = json.loads((accts.config_dir / 'settings.json.bak').read_text(encoding='utf-8'))
    assert bak['modules']['qobuz']['username'] == 'q@x'


def test_check_ok_and_failure(accts, monkeypatch):
    monkeypatch.setenv('FAKE_ORPHEUS', 'ok')
    assert accts.check('qobuz')[0] is True
    monkeypatch.setenv('FAKE_ORPHEUS', 'fail')
    ok, msg = accts.check('qobuz')
    assert ok is False and 'invalid username or password' in msg
    accts.save_qobuz(username='q@x', password='bad')
    accts.check('qobuz')
    assert accts.status()['qobuz'] == 'error'


def test_tidal_device_login(dirs, monkeypatch, tmp_path):
    data, _ = dirs
    (data / 'config' / 'settings.json').write_text(json.dumps(SEED), encoding='utf-8')
    go = tmp_path / 'go'
    monkeypatch.setenv('FAKE_ORPHEUS', 'tidal')
    monkeypatch.setenv('FAKE_ORPHEUS_GO', str(go))
    accts = acc.Accounts(data, [sys.executable, '-c', 'raise SystemExit(9)'], tidal_cmd=FAKE_ORPHEUS)
    assert accts.tidal_start() == {'url': 'https://link.tidal.com/ABCDE', 'code': 'ABCDE'}
    assert accts.tidal_poll() == 'pending'
    go.write_text('ok')
    end = time.time() + 10
    while accts.tidal_poll() == 'pending' and time.time() < end:
        time.sleep(0.05)
    assert accts.tidal_poll() == 'ok'


def test_api_never_returns_passwords(dirs, monkeypatch, tmp_path):
    data, music = dirs
    (data / 'config' / 'settings.json').write_text(json.dumps(SEED), encoding='utf-8')
    monkeypatch.setenv('FAKE_ORPHEUS', 'ok')
    app = create_app(data, music, [sys.executable, '-c', 'pass'], recover=lambda *a, **k: None)
    app.state.accounts = acc.Accounts(data, FAKE_ORPHEUS)
    with TestClient(app, base_url='http://localhost:8765') as c:
        r = c.post('/api/accounts/qobuz', json={'username': 'q@x', 'password': 'S3cretPass'}, headers=H)
        assert r.status_code == 200 and 'S3cretPass' not in r.text
        r = c.get('/api/accounts', headers=H)
        assert r.json()['qobuz'] == 'ok' and 'S3cretPass' not in r.text and 'q@x' not in r.text


def test_api_unknown_service_is_404(dirs):
    data, music = dirs
    (data / 'config' / 'settings.json').write_text(json.dumps(SEED), encoding='utf-8')
    app = create_app(data, music, [sys.executable, '-c', 'pass'], recover=lambda *a, **k: None)
    with TestClient(app, base_url='http://localhost:8765') as c:
        assert c.post('/api/accounts/napster', json={}, headers=H).status_code == 404


def test_saved_tv_session_counts_as_connected(accts):
    from aio.tidal_login import save_tv_session
    save_tv_session(accts.config_dir, {'access_token': 'a', 'refresh_token': 'r', 'user_id': 1})
    assert accts.status()['tidal'] == 'ok'
