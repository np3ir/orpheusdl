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


def test_saving_one_account_leaves_the_others_alone(accts):
    accts.save_deezer(email='d@x', password='dp', arl='')
    accts.save_spotify(username='s')
    m = settings(accts)['modules']
    assert m['deezer']['email'] == 'd@x' and m['deezer']['password'] == 'dp' and m['qobuz']['app_id'] == 'x'
    assert accts.status()['spotify'] == 'ok' and accts.status()['deezer'] == 'ok'


def test_a_saved_qobuz_password_is_not_a_connected_account(accts):
    s = settings(accts); s['modules']['qobuz'].update(username='q@x', password='refused by Qobuz')
    (accts.config_dir / 'settings.json').write_text(json.dumps(s), encoding='utf-8')
    assert accts.status()['qobuz'] == 'missing'


class FakeQobuz:
    app_id, auth_token, parameters = '798273057', 'middle', {'x': 1}

    def get_bundle_info(self):
        return {'app_id': self.app_id}

    def login_with_oauth_code(self, code):
        if code != 'good':
            raise RuntimeError(f'refused {code}')
        return {'user_auth_token': 'final', 'user': {'id': 7, 'credential': {'parameters': self.parameters}}}


@pytest.fixture
def qobuz_page(dirs, monkeypatch):
    data, music = dirs
    seed = json.loads(json.dumps(SEED)); seed['modules']['qobuz'].update(username='q@x', password='old')
    (data / 'config' / 'settings.json').write_text(json.dumps(seed), encoding='utf-8')
    monkeypatch.setattr(acc.qobuz_login, '_session', FakeQobuz)
    app = create_app(data, music, [sys.executable, '-c', 'pass'], recover=lambda *a, **k: None)
    with TestClient(app, base_url='http://localhost:8799') as c:
        yield c, app.state.accounts


def test_qobuz_sign_in_in_the_browser(qobuz_page):
    c, accts = qobuz_page
    url = c.post('/api/accounts/qobuz/start', headers={'Origin': 'http://localhost:8799'}).json()['url']
    assert url == 'https://www.qobuz.com/signin/oauth?ext_app_id=798273057&redirect_url=http://localhost:8799'
    r = c.get('/?code_autorisation=good', follow_redirects=False)
    assert r.headers['location'] == '/cuentas?qobuz=ok'
    q = settings(accts)['modules']['qobuz']
    assert (q['auth_token'], q['user_id'], q['app_id'], q['username'], q['password']) == ('final', '7', '798273057', '', '')
    assert q['app_secret'] and c.get('/api/accounts').json()['qobuz'] == 'ok'
    assert 'final' not in c.get('/cuentas?qobuz=ok').text


@pytest.mark.parametrize('code, start, subscription, why', [
    ('good', False, True, 'qobuz_expired'), ('bad', True, True, 'qobuz_refused'), ('good', True, False, 'qobuz_no_subscription')])
def test_qobuz_sign_in_that_does_not_work(qobuz_page, monkeypatch, code, start, subscription, why):
    c, accts = qobuz_page
    monkeypatch.setattr(FakeQobuz, 'parameters', {'x': 1} if subscription else None)
    if start:
        c.post('/api/accounts/qobuz/start', headers={'Origin': 'http://localhost:8799'})
    r = c.get(f'/?code={code}', follow_redirects=False)
    assert r.headers['location'] == f'/cuentas?qobuz={why}'
    assert settings(accts)['modules']['qobuz']['auth_token'] == '' and accts.status()['qobuz'] == 'missing'


def test_deezer_arl_alone_is_enough(accts):
    accts.save_deezer(email='', password='', arl='a' * 192)
    assert settings(accts)['modules']['deezer']['use_arl'] == 'true'
    assert accts.status()['deezer'] == 'ok'


def test_interrupted_save_keeps_valid_json(accts, monkeypatch):
    accts.save_deezer(email='q@x', password='qp')
    before = (accts.config_dir / 'settings.json').read_text(encoding='utf-8')

    def boom(*a, **k):
        raise OSError('disk full')
    monkeypatch.setattr(settingsfile.os, 'replace', boom)
    with pytest.raises(OSError):
        accts.save_deezer(email='other', password='x')
    assert (accts.config_dir / 'settings.json').read_text(encoding='utf-8') == before
    assert not [p for p in accts.config_dir.iterdir() if p.name.startswith('.settings')]


def test_save_keeps_a_backup(accts):
    accts.save_deezer(email='q@x', password='qp')
    accts.save_deezer(email='q2@x', password='qp')
    bak = json.loads((accts.config_dir / 'settings.json.bak').read_text(encoding='utf-8'))
    assert bak['modules']['deezer']['email'] == 'q@x'


def test_check_ok_and_failure(accts, monkeypatch):
    monkeypatch.setenv('FAKE_ORPHEUS', 'ok')
    assert accts.check('deezer')[0] is True
    monkeypatch.setenv('FAKE_ORPHEUS', 'fail')
    ok, msg = accts.check('deezer')
    assert ok is False and 'invalid username or password' in msg
    accts.save_deezer(email='q@x', password='bad')
    accts.check('deezer')
    assert accts.status()['deezer'] == 'error'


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
        r = c.post('/api/accounts/deezer', json={'email': 'q@x', 'password': 'S3cretPass'}, headers=H)
        assert r.status_code == 200 and 'S3cretPass' not in r.text
        r = c.get('/api/accounts', headers=H)
        assert r.json()['deezer'] == 'ok' and 'S3cretPass' not in r.text and 'q@x' not in r.text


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
