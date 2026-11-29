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
