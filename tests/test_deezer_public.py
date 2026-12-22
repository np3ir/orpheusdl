"""Offline tests for utils/deezer_public.py and abq's Deezer public lookups (no network)."""
import json
from types import SimpleNamespace

import pytest
import requests

import utils.deezer_public as dp


def resp(body=None, code=200, raw=None):
    r = requests.Response()
    r.status_code = code
    r._content = raw.encode() if raw is not None else json.dumps(body).encode()
    return r


def api_error(code, type_='Exception', msg='x'):
    return resp({'error': {'type': type_, 'message': msg, 'code': code}})


ACCESS_DENIED = resp(raw='<HTML><HEAD><TITLE>Access Denied</TITLE></HEAD></HTML>', code=403)


class FakeHttp:
    def __init__(self, *responses):
        self.queue = list(responses)
        self.urls = []

    def get(self, url, timeout=None):
        self.urls.append(url)
        r = self.queue.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def no_sleep(_):
    pass


def test_success_returns_body():
    http = FakeHttp(resp({'id': 3135553, 'isrc': 'GBDUW0000053'}))
    assert dp.get('/track/isrc:GBDUW0000053', http=http, sleep=no_sleep)['id'] == 3135553
    assert http.urls == ['https://api.deezer.com/track/isrc:GBDUW0000053']


def test_data_not_found_is_none_without_retry():
    http = FakeHttp(api_error(800, 'DataException', 'no data'))
    assert dp.get('/track/isrc:XX', http=http, sleep=no_sleep) is None
    assert len(http.urls) == 1


@pytest.mark.parametrize('first', [api_error(4, msg='Quota limit exceeded'),
                                   api_error(700, msg='Service busy'),
                                   ACCESS_DENIED,
                                   requests.ConnectionError('reset')])
def test_temporary_failures_are_retried(first):
    http = FakeHttp(first, resp({'id': 1}))
    assert dp.get('/track/1', http=http, sleep=no_sleep) == {'id': 1}
    assert len(http.urls) == 2


def test_persistent_failure_raises_instead_of_not_found():
    http = FakeHttp(*[api_error(4)] * 4)
    with pytest.raises(dp.DeezerLookupError, match='after 4 attempts'):
        dp.get('/track/1', http=http, sleep=no_sleep)


def test_other_api_error_raises_immediately():
    http = FakeHttp(api_error(500, 'ParameterException', 'Wrong parameter'))
    with pytest.raises(dp.DeezerLookupError, match='ParameterException 500'):
        dp.get('/track/isrc:bad', http=http, sleep=no_sleep)
    assert len(http.urls) == 1


def test_backoff_grows():
    waits = []
    http = FakeHttp(api_error(4), api_error(4), resp({'id': 1}))
    dp.get('/track/1', http=http, backoff=2.0, sleep=waits.append)
    assert waits == [2.0, 4.0]


# --- abq integration: own cookie-less gated session, warns on failure ------- #
abq = pytest.importorskip('artist_best_quality')


@pytest.fixture(autouse=True)
def fresh_run(monkeypatch):
    monkeypatch.setattr(abq, '_DEEZER_PUBLIC_FAILS', {'n': 0})
    monkeypatch.setattr(abq, '_DEEZER_ROWS', {})
    monkeypatch.setattr(abq, '_SONGS', {})
    monkeypatch.setattr(abq, '_SONG_ALBUMS', {})
    monkeypatch.setattr(abq, '_DEEZER_ALBUMS_READ', set())
    monkeypatch.setattr(abq, '_tidal_guest_get', lambda path: None)
    # No other service knows the song unless a test says so.
    monkeypatch.setattr(abq, '_tidal_guest_isrc', lambda isrc: None)
    monkeypatch.setattr(abq, '_apple_isrc_fetch', lambda core, isrcs: None)


class FakeSession(requests.Session):
    def __init__(self, *responses):
        super().__init__()
        self.fake = FakeHttp(*responses)

    def get(self, url, timeout=None, **kw):
        return self.fake.get(url, timeout=timeout)


@pytest.fixture
def own_session(monkeypatch):
    def install(*responses):
        s = FakeSession(*responses)
        monkeypatch.setattr(abq, '_DEEZER_HTTP', s)
        return s
    return install


def core_with_logged_in_deezer():
    """A loaded deezer module whose session carries the account's arl cookie."""
    account = FakeSession()
    account.cookies.set('arl', 'SECRET', domain='.deezer.com')
    return SimpleNamespace(_modules={'deezer': SimpleNamespace(session=SimpleNamespace(s=account))}), account


def test_probe_never_uses_the_logged_in_module_session(own_session):
    s = own_session(resp({'id': 42, 'artist': {'id': 7}}))
    core, account = core_with_logged_in_deezer()
    assert abq.probe_isrc(core, 'deezer', 'GBDUW0000053') == ('42', 16, 44.1)
    assert s.fake.urls == ['https://api.deezer.com/track/isrc:GBDUW0000053']
    assert account.fake.urls == []              # the arl cookie never reaches api.deezer.com


def test_own_session_is_cookieless_and_rate_gated(monkeypatch):
    monkeypatch.setattr(abq, '_DEEZER_HTTP', None)
    s = abq._deezer_http()
    assert isinstance(s, requests.Session) and not s.cookies
    assert getattr(s, '_rate_gate_installed', False)
    assert abq._deezer_http() is s              # one shared session per run


def test_probe_failure_is_logged_not_silent(monkeypatch, capsys, own_session):
    own_session()
    monkeypatch.setattr(dp, 'get', lambda path, http=None: (_ for _ in ()).throw(
        dp.DeezerLookupError(f'{path}: QUOTA 4')))
    core, _ = core_with_logged_in_deezer()
    assert abq.probe_isrc(core, 'deezer', 'GBDUW0000053') is None
    assert 'lookup FAILED' in capsys.readouterr().out


def test_artist_id_by_isrc(own_session):
    own_session(resp({'id': 42, 'artist': {'id': 27}}))
    core, _ = core_with_logged_in_deezer()
    assert abq._artist_id_by_isrc(core, 'deezer', 'X') == '27'


# --- the public API stops answering: the account finds the exact ISRC ------- #
def gw_row(isrc, tid='99', **extra):
    return dict({'SNG_ID': tid, 'ISRC': isrc, 'SNG_TITLE': 'Song', 'ART_ID': '7', 'ART_NAME': 'Ana',
                 'ARTISTS': [{'ART_ID': '7', 'ART_NAME': 'Ana'}, {'ART_ID': '8', 'ART_NAME': 'Leo'}],
                 'ALB_ID': '5', 'ALB_TITLE': 'Album', 'FILESIZE_FLAC': '1000'}, **extra)


class Account:
    def __init__(self, *rows, logged_in=True, albums=None):
        self.rows, self.logged_in, self.queries = rows, logged_in, []
        self.albums, self.opened = albums or {}, []      # {(id, title): [rows]}

    def is_authenticated(self):
        return self.logged_in

    def search(self, query, kind, start, nb):
        self.queries.append(query)
        if kind == 'album':
            return {'data': [{'ALB_ID': i, 'ALB_TITLE': t} for i, t in self.albums]}
        return {'data': list(self.rows)}

    def get_album(self, aid):
        self.opened.append(aid)
        return {'SONGS': {'data': next(v for (i, _t), v in self.albums.items() if i == aid)}}

    def get_track_data(self, tid):
        return gw_row('BYID', tid)


@pytest.fixture
def public_down(monkeypatch):
    calls = []

    def fail(path, http=None):
        calls.append(path)
        raise dp.DeezerLookupError(f'{path}: closed')
    monkeypatch.setattr(dp, 'get', fail)
    return calls


def account_core(account):
    return SimpleNamespace(session=lambda name: account)


def test_account_search_accepts_only_the_exact_isrc(public_down):
    abq._note_song('RIGHT', 'Ana', 'Song', 'Live')
    acc = Account(gw_row('OTHER', '1'), gw_row('RIGHT', '2'))
    assert abq.probe_isrc(account_core(acc), 'deezer', 'right') == ('2', 16, 44.1)
    assert acc.queries == ['Ana Song (Live)']
    assert abq._CAND_NAMES[('deezer', 'RIGHT')][:3] == ['Ana', 'Ana', 'Leo']
    assert abq._artist_id_by_isrc(account_core(acc), 'deezer', 'RIGHT') == '7'
    assert len(acc.queries) == 1                # remembered for the rest of the run


def test_account_search_without_a_match_is_none(public_down):
    abq._note_song('RIGHT', 'Ana', 'Song (Live)')
    acc = Account(gw_row('OTHER'))
    assert abq.probe_isrc(account_core(acc), 'deezer', 'RIGHT') is None
    assert acc.queries == ['Ana Song (Live)', 'Ana Song']


@pytest.mark.parametrize('extra', [{'FILESIZE_FLAC': '0'}, {'RIGHTS': {'STREAM_SUB_AVAILABLE': False}}])
def test_account_match_that_cannot_be_downloaded_is_skipped(public_down, extra):
    abq._note_song('RIGHT', 'Ana', 'Song')
    assert abq.probe_isrc(account_core(Account(gw_row('RIGHT', **extra))), 'deezer', 'RIGHT') is None


def test_deezer_link_songs_need_no_search(public_down):
    acc = Account()
    acc.get_album = lambda aid: {'SONGS': {'data': [gw_row('INLINK', '3')]}}
    core = account_core(acc)
    assert abq._album_isrcs(core, 'deezer', '1') == {'INLINK'}
    assert abq.probe_isrc(core, 'deezer', 'INLINK') == ('3', 16, 44.1)
    assert abq.source_isrcs(core, 'deezer', 'track', '3') == {'BYID'}
    assert acc.queries == []


def test_no_account_or_unknown_song_never_searches(public_down):
    abq._note_song('RIGHT', 'Ana', 'Song')
    out = Account(gw_row('RIGHT'), logged_in=False)
    assert abq.probe_isrc(account_core(out), 'deezer', 'RIGHT') is None
    acc = Account(gw_row('NONAME'))
    assert abq.probe_isrc(account_core(acc), 'deezer', 'NONAME') is None
    assert out.queries == acc.queries == []


def test_public_api_is_dropped_after_repeated_failures(public_down):
    for i in range(6):
        abq.probe_isrc(account_core(Account()), 'deezer', f'X{i}')
    assert len(public_down) == abq._DEEZER_PUBLIC_MAX_FAILS


def test_public_answer_never_touches_the_account(own_session):
    own_session(api_error(800), resp({'id': 1, 'artist': {'id': 2}}))
    abq._note_song('GONE', 'Ana', 'Song')
    acc = Account(gw_row('GONE'))
    assert abq.probe_isrc(account_core(acc), 'deezer', 'GONE') is None
    assert abq.probe_isrc(account_core(acc), 'deezer', 'HERE') == ('1', 16, 44.1)
    assert acc.queries == []


def test_song_hidden_by_the_search_is_found_in_its_album(public_down):
    abq._note_song('RIGHT', 'Ana', 'Song', album='Best Of (Deluxe) - Single')
    abq._note_song('SECOND', 'Ana', 'Other', album='Best Of')
    acc = Account(gw_row('OTHER'), albums={('1', 'Unrelated'): [], ('2', 'Best Of (Remastered)'): [
        gw_row('RIGHT', '20'), gw_row('SECOND', '21')]})
    core = account_core(acc)
    assert abq.probe_isrc(core, 'deezer', 'RIGHT') == ('20', 16, 44.1)
    assert acc.queries == ['Ana Song', 'Ana Best Of'] and acc.opened == ['2']
    assert abq.probe_isrc(core, 'deezer', 'SECOND') == ('21', 16, 44.1)
    assert len(acc.queries) == 2                # the whole album is remembered


def test_album_search_is_bounded(public_down):
    for n in range(5):
        abq._note_song('RIGHT', 'Ana', 'Song', album=f'Hits {n}')
    acc = Account(albums={(str(i), f'Hits {n} {i}'): [gw_row('OTHER')] for i in range(9) for n in (0,)})
    assert abq.probe_isrc(account_core(acc), 'deezer', 'RIGHT') is None
    assert len(acc.opened) == abq._DEEZER_ALBUM_PAGES
    assert len(acc.queries) <= 1 + abq._DEEZER_ALBUM_NAMES


def test_album_title_can_come_from_tidal(public_down, monkeypatch):
    abq._note_song('RIGHT', 'Ana', 'Song')
    monkeypatch.setattr(abq, '_tidal_guest_get', lambda path: {'included': [
        {'type': 'albums', 'attributes': {'title': 'Best Of'}}]})
    acc = Account(albums={('2', 'Best Of'): [gw_row('RIGHT', '20')]})
    assert abq.probe_isrc(account_core(acc), 'deezer', 'RIGHT') == ('20', 16, 44.1)


def test_albums_with_the_same_title_are_opened_first(public_down):
    abq._note_song('RIGHT', 'Ana', 'Song', album='Tape')
    acc = Account(albums={('1', 'Tape (Instrumentals)'): [], ('2', 'Tape (Edited)'): [],
                          ('3', 'Tape (Live)'): [], ('4', 'Tape'): [gw_row('RIGHT', '20')]})
    assert abq.probe_isrc(account_core(acc), 'deezer', 'RIGHT') == ('20', 16, 44.1)
    assert acc.opened == ['4']
