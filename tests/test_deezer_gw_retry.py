import pytest
import requests

dzapi = pytest.importorskip('modules.deezer.dzapi')


class _Resp:
    def json(self):
        return {'error': [], 'results': {'ok': True}}


def _api(monkeypatch, failures):
    monkeypatch.setattr(dzapi, 'sleep', lambda s: None)
    api = dzapi.DeezerAPI(Exception, 'id', 'secret', 'g4el58wc0zvf9na1')
    calls = []

    def post(*a, **k):
        calls.append(1)
        if len(calls) <= failures:
            raise requests.ReadTimeout('Read timed out. (read timeout=10)')
        return _Resp()

    monkeypatch.setattr(api.s, 'post', post)
    return api, calls


def test_gw_call_survives_transient_timeouts(monkeypatch):
    api, calls = _api(monkeypatch, failures=2)
    assert api._api_call('song.getData', {'sng_id': 1}) == {'ok': True}
    assert len(calls) == 3


def test_gw_call_gives_up_after_last_attempt(monkeypatch):
    api, calls = _api(monkeypatch, failures=99)
    with pytest.raises(requests.Timeout):
        api._api_call('song.getData', {'sng_id': 1})
    assert len(calls) == dzapi._GW_ATTEMPTS
