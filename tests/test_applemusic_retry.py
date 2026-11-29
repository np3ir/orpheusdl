import pytest
import requests

am = pytest.importorskip('modules.applemusic.interface')


class _R:
    def __init__(self, code, data=None):
        self.status_code, self._data = code, data or {}

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f'{self.status_code} Server Error')


def _api(monkeypatch, responder):
    monkeypatch.setattr(am.time, 'sleep', lambda s: None)
    api = am.AppleMusicApi('http://127.0.0.1:8080', storefront='us')
    monkeypatch.setattr(api, 'headers', lambda refresh=False: {})
    calls = []
    monkeypatch.setattr(api.http, 'get', lambda url, params=None, **k: responder(calls, params))
    return api, calls


def test_get_retries_transient_500(monkeypatch):
    def resp(calls, params):
        calls.append(1)
        return _R(500) if len(calls) < 3 else _R(200, {'ok': 1})
    api, calls = _api(monkeypatch, resp)
    assert api.get('/x') == {'ok': 1} and len(calls) == 3


def test_failed_isrc_batch_does_not_lose_the_others(monkeypatch):
    isrcs = [f'X{i:03d}' for i in range(30)]   # two batches: 25 + 5

    def resp(calls, params):
        calls.append(1)
        chunk = params['filter[isrc]'].split(',')
        if len(chunk) == am.ISRC_BATCH:
            return _R(500)                     # first batch keeps failing
        return _R(200, {'data': [{'attributes': {'isrc': i}} for i in chunk]})
    api, calls = _api(monkeypatch, resp)
    out = api.songs_by_isrc(isrcs)
    assert set(out) == set(isrcs[25:])
    assert api.isrc_failed == set(isrcs[:25])


def test_lost_session_is_restored_once(monkeypatch):
    api = am.AppleMusicApi('http://127.0.0.1:8080', storefront='us')
    monkeypatch.setattr(api, 'ensure_wrapper', lambda: None)
    state = {'restored': False, 'posts': 0}

    def get(url, **k):
        assert url.endswith('/session/credentials')
        if not state['restored']:
            return _R(403)
        return _R(200, {'dev_token': 'd', 'music_user_token': 'm'})

    def post(url, **k):
        assert url.endswith('/session/restore')
        state['posts'] += 1
        state['restored'] = True
        return _R(200)

    monkeypatch.setattr(api.http, 'get', get)
    monkeypatch.setattr(api.http, 'post', post)
    assert api.headers()['Media-User-Token'] == 'm' and state['posts'] == 1


def test_downloads_are_paced(monkeypatch, tmp_path):
    monkeypatch.setattr(am, '_PACE_FILE', str(tmp_path / 'pace'))
    now = {'t': 1000.0}
    slept = []
    monkeypatch.setattr(am.time, 'time', lambda: now['t'])
    monkeypatch.setattr(am.time, 'sleep', lambda s: slept.append(s))
    am._pace(30)             # first download: no wait
    now['t'] += 10
    am._pace(30)             # 10 s later: waits the remaining 20 s
    assert slept == [20.0]
