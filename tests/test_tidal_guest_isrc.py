"""Offline tests for abq's TIDAL guest-token (openapi v2) lookups (no network)."""
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

abq = pytest.importorskip('artist_best_quality')


def track(tid, isrc, tags=('LOSSLESS',), artist='7', availability=('STREAM',)):
    # availability=None -> the field is absent (pulled release: account answers 404)
    at = {'isrc': isrc, 'mediaTags': list(tags), 'title': f't{tid}'}
    if availability is not None:
        at['availability'] = list(availability)
    return {'id': tid, 'type': 'tracks', 'attributes': at,
            'relationships': {'artists': {'data': [{'id': artist, 'type': 'artists'}]}}}


class FakeGuest:
    """Replaces _tidal_guest_get: routes by path, records the paths requested."""

    def __init__(self, handler):
        self.handler = handler
        self.paths = []

    def __call__(self, path):
        self.paths.append(path)
        return self.handler(path)


@pytest.fixture
def guest(monkeypatch):
    monkeypatch.setitem(abq._TIDAL_GUEST, 'tok', 'guest-token')
    monkeypatch.setattr(abq, '_TIDAL_ISRC_CACHE', {})
    monkeypatch.setattr(abq.time, 'sleep', lambda s: None)

    def install(handler):
        fake = FakeGuest(handler)
        monkeypatch.setattr(abq, '_tidal_guest_get', fake)
        return fake
    return install


def isrcs_of(path):
    return parse_qs(urlsplit(path).query)['filter[isrc]']


def no_account():
    def boom(isrc):
        raise AssertionError('account session must not be used')
    return SimpleNamespace(session=lambda name: SimpleNamespace(get_tracks_by_isrc=boom))


def test_prefetch_batches_20_per_request(guest):
    wanted = [f'USX{n:09d}' for n in range(45)]
    fake = guest(lambda p: {'data': [track(i, s, ('HIRES_LOSSLESS', 'LOSSLESS'))
                                     for i, s in enumerate(isrcs_of(p))], 'links': {}})
    abq._tidal_guest_isrc_fetch(wanted)
    assert [len(isrcs_of(p)) for p in fake.paths] == [20, 20, 5]   # hi-res answers: no re-check
    assert all(p.startswith('/tracks?') and 'include=artists' in p for p in fake.paths)
    # later probes are served from the cache: no more requests, no account calls
    n = len(fake.paths)
    assert abq.probe_isrc(no_account(), 'tidal', wanted[0]) == ('0', 24, 96.0)
    assert len(fake.paths) == n


def test_batch_answer_below_hires_is_rechecked_alone(guest):
    # A batch returns ONE version per ISRC (here the 16-bit one); alone, the ISRC
    # returns all its versions, including a hi-res album copy.
    def handler(p):
        wanted = isrcs_of(p)
        if len(wanted) > 1:
            return {'data': [track('lo', 'AA'), track('x', 'BB', ('HIRES_LOSSLESS',))]}
        return {'data': [track('lo', 'AA'), track('hi', 'AA', ('HIRES_LOSSLESS', 'LOSSLESS'))]}
    fake = guest(handler)
    abq._tidal_guest_isrc_fetch(['AA', 'BB', 'CC'])
    assert [isrcs_of(p) for p in fake.paths] == [['AA', 'BB', 'CC'], ['AA']]  # CC absent, BB hi-res
    assert abq.probe_isrc(no_account(), 'tidal', 'AA') == ('hi', 24, 96.0)
    assert abq.probe_isrc(no_account(), 'tidal', 'BB') == ('x', 24, 96.0)
    assert abq.probe_isrc(no_account(), 'tidal', 'CC') is None


def test_not_streamable_versions_are_not_candidates(guest):
    guest(lambda p: {'data': [track('pre', 'AA', ('HIRES_LOSSLESS',), availability=('DJ',)),
                              track('ok', 'AA', ('LOSSLESS',), availability=('STREAM',))]})
    abq._tidal_guest_isrc_fetch(['AA'])
    assert abq.probe_isrc(no_account(), 'tidal', 'AA') == ('ok', 16, 44.1)


def test_failed_second_page_is_not_cached_as_absent(guest):
    def handler(p):
        if 'page' in p:
            return None                          # next page failed after its retries
        return {'data': [track('a', 'AA', ('',))], 'links': {'next': '/tracks?page[cursor]=2'}}
    guest(handler)
    abq._tidal_guest_isrc_fetch(['AA'])
    assert 'AA' not in abq._TIDAL_ISRC_CACHE    # incomplete -> account fallback, not "no FLAC"


def test_probe_picks_best_quality_and_skips_lossy(guest):
    guest(lambda p: {'data': [track(1, 'AA', ('LOSSLESS',)), track(2, 'AA', ('HIRES_LOSSLESS', 'LOSSLESS')),
                              track(3, 'BB', ())]})
    abq._tidal_guest_isrc_fetch(['AA', 'BB', 'CC'])
    core = no_account()
    assert abq.probe_isrc(core, 'tidal', 'aa') == ('2', 24, 96.0)
    assert abq.probe_isrc(core, 'tidal', 'BB') is None   # lossy only
    assert abq.probe_isrc(core, 'tidal', 'CC') is None   # not on Tidal


def test_artist_id_from_guest_even_when_lossy(guest):
    guest(lambda p: {'data': [track(3, 'BB', (), artist='27')]})
    assert abq._artist_id_by_isrc(no_account(), 'tidal', 'BB') == '27'


def test_failed_guest_request_falls_back_to_account(guest):
    guest(lambda p: None)  # guest request failed after its retries
    calls = []

    def by_isrc(isrc):
        calls.append(isrc)
        return {'items': [{'id': 9, 'audioQuality': 'LOSSLESS'}]}
    core = SimpleNamespace(session=lambda name: SimpleNamespace(get_tracks_by_isrc=by_isrc))
    assert abq.probe_isrc(core, 'tidal', 'ZZ') == ('9', 16, 44.1)
    assert calls == ['ZZ']
    assert 'ZZ' not in abq._TIDAL_ISRC_CACHE  # failure is not cached as "absent"


def test_no_guest_credentials_uses_account(monkeypatch):
    monkeypatch.setitem(abq._TIDAL_GUEST, 'tok', None)
    monkeypatch.setattr(abq, '_TIDAL_ISRC_CACHE', {})
    monkeypatch.setattr(abq, '_tidal_guest_auth', lambda: None)
    core = SimpleNamespace(session=lambda name: SimpleNamespace(
        get_tracks_by_isrc=lambda isrc: {'items': [{'id': 5, 'audioQuality': 'HI_RES_LOSSLESS'}]}))
    assert abq.probe_isrc(core, 'tidal', 'QQ') == ('5', 24, 96.0)


def test_enumerate_requests_album_artists_and_own_albums_only_skips(guest, monkeypatch):
    monkeypatch.setattr(abq, '_tidal_guest_auth', lambda: 'guest-token')

    def handler(path):
        if path.startswith('/artists/'):
            return {'data': [{'id': 'A1', 'type': 'albums'}, {'id': 'A2', 'type': 'albums'}],
                    'included': [
                        {'id': 'A1', 'type': 'albums', 'attributes': {'releaseDate': '2020-01-01'},
                         'relationships': {'artists': {'data': [{'id': '7', 'type': 'artists'}]}}},
                        {'id': 'A2', 'type': 'albums', 'attributes': {'releaseDate': '2021-01-01'},
                         'relationships': {'artists': {'data': [{'id': '99', 'type': 'artists'}]}}},
                        {'id': '7', 'type': 'artists', 'attributes': {'name': 'Me'}}]}
        aid = path.split('/')[2]
        return {'included': [track(f'{aid}-1', f'ISRC{aid}')]}
    fake = guest(handler)
    out = abq.enumerate_tidal(None, '7', credited=False, own_albums_only=True, artist_name='Me')
    assert 'include=albums.artists' in fake.paths[0]
    assert set(out) == {'ISRCA1'}  # A2 (credited to another artist) skipped


def test_track_without_availability_is_not_offered(guest, monkeypatch):
    # Heart / Lil Nas X case: the guest catalog still lists a pulled track with no
    # `availability`, but the account answers 404 "not found" for it.
    monkeypatch.setattr(abq, '_tidal_guest_auth', lambda: 'guest-token')

    def handler(path):
        if path.startswith('/artists/'):
            return {'data': [{'id': 'A1', 'type': 'albums'}],
                    'included': [{'id': 'A1', 'type': 'albums', 'attributes': {},
                                  'relationships': {'artists': {'data': [{'id': '7'}]}}}]}
        return {'included': [track('1', 'OK1'), track('2', 'GONE2', availability=None)]}
    guest(handler)
    assert set(abq.enumerate_tidal(None, "7", credited=False, artist_name="Me")) == {"OK1"}
    assert "GONE2" in abq._ORPHAN_ISRCS   # not offered, but still looked up elsewhere


def test_pulled_tidal_recordings_are_looked_up_elsewhere(monkeypatch):
    monkeypatch.setattr(abq, '_ORPHAN_ISRCS', {'GONE2', 'KEPT1'})
    found = {('deezer', 'GONE2'): ('9', 16, 44.1)}
    monkeypatch.setattr(abq, 'probe_isrc', lambda core, svc, isrc: found.get((svc, isrc)))
    monkeypatch.setattr(abq, '_tidal_account_isrc', lambda core, isrc: None)   # account: pulled too
    union = {'KEPT1': {'qobuz': ('1', 16, 44.1)}}
    abq._adopt_orphans(None, union, ['tidal', 'deezer'])
    assert union['GONE2'] == {'deezer': ('9', 16, 44.1)}   # pulled from TIDAL, on Deezer
    assert 'tidal' not in union['GONE2']


def test_guest_isrc_lookup_records_credited_names(guest, monkeypatch):
    # When TIDAL is not the source, its ISRC answer's credits are checked too.
    monkeypatch.setattr(abq, '_tidal_guest_auth', lambda: 'guest-token')
    monkeypatch.setattr(abq, '_TIDAL_ISRC_CACHE', {})
    monkeypatch.setattr(abq, '_CAND_NAMES', {})

    def handler(path):
        return {'data': [track('55', 'ZZ1', artist='9')],
                'included': [{'id': '9', 'type': 'artists', 'attributes': {'name': 'Ayceey Saints'}}]}
    guest(handler)
    assert abq.probe_isrc(None, 'tidal', 'ZZ1') == ('55', 16, 44.1)
    assert abq._CAND_NAMES[('tidal', 'ZZ1')][0] == 'Ayceey Saints'


def account(items):
    return SimpleNamespace(session=lambda name: SimpleNamespace(
        get_tracks_by_isrc=lambda isrc: {'items': items}))


def test_no_availability_is_confirmed_with_the_account(guest, monkeypatch):
    # Average White Band "Volume VIII": the guest catalog gives no availability, the
    # account streams it -> downloadable from TIDAL.
    monkeypatch.setattr(abq, '_TIDAL_UNSURE', set())
    guest(lambda p: {'data': [track('3212543', 'GBBLG8000331', availability=None)]})
    ok = account([{'id': 3212543, 'audioQuality': 'LOSSLESS', 'streamReady': True},
                  {'id': 444496331, 'audioQuality': 'HI_RES_LOSSLESS', 'streamReady': True}])
    assert abq.probe_isrc(ok, 'tidal', 'GBBLG8000331') == ('444496331', 24, 96.0)   # best version
    gone = account([{'id': 1, 'audioQuality': 'LOSSLESS', 'streamReady': False}])
    assert abq.probe_isrc(gone, 'tidal', 'GBBLG8000331') is None             # account: not streamable
    assert abq.probe_isrc(account([]), 'tidal', 'GBBLG8000331') is None      # account: not found


def test_a_known_streamable_answer_does_not_ask_the_account(guest, monkeypatch):
    monkeypatch.setattr(abq, '_TIDAL_UNSURE', set())
    guest(lambda p: {'data': [track('5', 'OK5')]})
    assert abq.probe_isrc(no_account(), 'tidal', 'OK5') == ('5', 16, 44.1)


def test_explicitly_not_streamable_is_not_asked_again(guest, monkeypatch):
    monkeypatch.setattr(abq, '_TIDAL_UNSURE', set())
    guest(lambda p: {'data': [track('6', 'PRE6', availability=('DOWNLOAD',))]})
    assert abq.probe_isrc(no_account(), 'tidal', 'PRE6') is None


def test_orphans_from_an_artist_are_confirmed_with_the_account(monkeypatch):
    monkeypatch.setattr(abq, '_ORPHAN_ISRCS', {'AWB1'})
    monkeypatch.setattr(abq, 'probe_isrc', lambda core, svc, isrc: None)
    monkeypatch.setattr(abq, '_tidal_account_isrc', lambda core, isrc: ('77', 16, 44.1))
    union = {}
    abq._adopt_orphans(None, union, ['tidal', 'deezer'])
    assert union == {'AWB1': {'tidal': ('77', 16, 44.1)}}
