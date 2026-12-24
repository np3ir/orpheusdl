"""Bridge tests: unpacking, settings and the Qobuz sign-in."""
import json
import shutil
import zipfile
from pathlib import Path

import pytest

from conftest import FIXTURES, TRACK, ZIP, run


def test_extract_link_from_shared_text():
    from bridge import extract_link
    assert extract_link('Escucha X en Qobuz https://open.qobuz.com/track/52151405 ya') == TRACK


def test_extract_link_without_link():
    from bridge import extract_link
    with pytest.raises(ValueError):
        extract_link('hola')


def test_prepare_boots_with_qobuz_and_cd_settings(tmp_path):
    got = run(tmp_path, '''
from utils.audio_policy import flac_only
s = json.load(open('config/settings.json', encoding='utf-8'))['global']
o = bridge.orpheus()
show([s['general']['download_quality'], s['codecs']['flac_only'], flac_only(),
      o.settings['global']['general']['download_quality'], sorted(o.module_list), root, os.getcwd()])
''')
    assert got[:5] == ['lossless', False, False, 'lossless', ['applemusic', 'deezer', 'qobuz', 'tidal']]
    assert Path(got[5]) == Path(got[6]) == tmp_path / 'orpheus'


def test_prepare_new_version_keeps_session(tmp_path):
    run(tmp_path, "sign_in_fake(); bridge.orpheus(); show(1)")
    root = tmp_path / 'orpheus'
    session = root / 'config/loginstorage.bin'
    before = session.read_bytes()
    old = root / 'utils/old_code.py'
    old.write_text('')
    newer = tmp_path / 'newer.zip'
    with zipfile.ZipFile(ZIP) as src, zipfile.ZipFile(newer, 'w') as dst:
        for name in src.namelist():
            dst.writestr(name, b'another version' if name == 'VERSION' else src.read(name))
    run(tmp_path, 'show(1)', newer)
    assert not old.exists()
    assert session.read_bytes() == before
    assert (root / 'VERSION').read_text() == 'another version'


def test_interrupted_extraction_is_repeated(tmp_path):
    run(tmp_path, 'show(1)')
    root = tmp_path / 'orpheus'
    (root / 'VERSION').unlink()          # VERSION is written last
    (root / 'utils/utils.py').unlink()
    run(tmp_path, 'show(1)')
    assert (root / 'utils/utils.py').exists()


def test_sign_in_opens_link_and_reports_real_state(tmp_path):
    # ensure_can_download() says True even when the sign-in failed
    got = run(tmp_path, '''
import modules.qobuz.interface as q
def flow(self, cb=None): q.open_url_in_browser('https://example.test/login')
q.ModuleInterface._start_oauth_flow = flow
opened = []
show([service('qobuz').sign_in(opened.append), opened])
''')
    assert got[0] and got[1] == ['https://example.test/login']


# Fakes only the replies from Qobuz. The localhost redirect runs for real.
OAUTH = '''
import re, threading, time, urllib.request, requests
del socket.socket.connect
module = service('qobuz').module()
s, opened = module.session, []
class Reply:
    def __init__(self, status, body): self.status_code, self.body, self.text = status, body, json.dumps(body)
    def json(self): return self.body
s.get_bundle_info = lambda: {'app_id': '798273057', 'secrets': [], 'private_key': 'KEY'}
s.s.get = lambda *a, **k: Reply(200, {'token': 'intermediate'})
s.s.post = lambda *a, **k: Reply(200, {'user_auth_token': 'final', 'user': {'id': 7}})
def browser(url):
    opened.append(url)
    back = re.search('redirect_url=http://localhost:([0-9]+)', url).group(1)
    def visit():
        for _ in range(50):
            try: return urllib.request.urlopen('http://127.0.0.1:%s/?code=ONCE' % back, timeout=5).read()
            except OSError: time.sleep(0.1)
    threading.Thread(target=visit, daemon=True).start()
def stored(): return service('qobuz').module().module_controller.temporary_settings_controller.read('token')
'''


def test_sign_in_through_the_browser(tmp_path):
    got = run(tmp_path, OAUTH + 'show([service("qobuz").sign_in(browser), len(opened), s.auth_token, stored()])')
    assert got == ['', 1, 'final', 'final']


def test_valid_session_does_not_open_the_browser(tmp_path):
    got = run(tmp_path, OAUTH + '''
s.auth_token = 'good'
s.api_call = lambda *a, **k: {}
show([service('qobuz').sign_in(browser), opened, s.auth_token])
''')
    assert got == ['', [], 'good']


def test_expired_session_signs_in_again(tmp_path):
    got = run(tmp_path, OAUTH + '''
s.auth_token = module.module_controller.module_settings['auth_token'] = 'old'
module.module_controller.module_settings['user_id'] = '7'
def rejected(*a, **k): raise s.exception('{"status":"error","code":401,"message":"User authentication is required."}')
s.api_call = rejected
show([service('qobuz').sign_in(browser), len(opened), s.auth_token, stored()])
''')
    assert got == ['', 1, 'final', 'final']


def test_failed_last_step_is_not_reported_as_signed_in(tmp_path):
    got = run(tmp_path, OAUTH + '''
s.s.post = lambda *a, **k: Reply(401, {'status': 'error', 'code': 401, 'message': 'SECRET'})
show([service('qobuz').sign_in(browser), service('qobuz').has_session()])
''')
    assert '401' in got[0] and 'SECRET' not in got[0] and got[1] is False


def test_sign_in_failure_names_the_step_without_the_address(tmp_path):
    got = run(tmp_path, OAUTH + '''
def offline(): raise requests.ConnectionError('https://play.qobuz.com/login?private_key=SECRET')
s.get_bundle_info = offline
import contextlib, io
printed = io.StringIO()
with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed): reason = service('qobuz').sign_in(browser)
show([reason, opened, 'SECRET' in printed.getvalue()])
''')
    assert 'ConnectionError' in got[0] and 'SECRET' not in got[0] and got[1:] == [[], False]
