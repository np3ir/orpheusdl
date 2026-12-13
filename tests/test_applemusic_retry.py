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


def test_headers_come_from_gamdl_saved_login(monkeypatch, tmp_path):
    monkeypatch.setattr(am, '_LOCK_PATH', str(tmp_path / 'gamdl.lock'))
    monkeypatch.setattr(am, '_lock', None)

    async def tokens(path):
        return 'dev', 'mut'
    monkeypatch.setattr(am, '_saved_login_tokens', tokens)
    h = am.AppleMusicApi(storefront='us').headers()
    assert h['Authorization'] == 'Bearer dev' and h['Media-User-Token'] == 'mut'


def test_refused_login_fails_fast_once_per_run(monkeypatch, tmp_path):
    """A refused login (HTTP 401) is an auth error, raised once and then reused,
    so a big batch does not retry the login for every track."""
    from utils.exceptions import AuthenticationError
    monkeypatch.setattr(am, '_LOCK_PATH', str(tmp_path / 'gamdl.lock'))
    monkeypatch.setattr(am, '_lock', None)
    calls = []

    async def tokens(path):
        calls.append(path)
        raise RuntimeError('Store returned HTTP 401')
    monkeypatch.setattr(am, '_saved_login_tokens', tokens)
    api = am.AppleMusicApi(storefront='us')
    for _ in range(2):
        with pytest.raises(AuthenticationError) as e:
            api.headers()
        assert 'gamdl auth --sign-in-again' in str(e.value)
    assert len(calls) == 1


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
