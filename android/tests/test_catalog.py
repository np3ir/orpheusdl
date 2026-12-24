import io

import pytest

from catalog import parse
from conftest import run


@pytest.mark.parametrize('link,expected', [
    ('https://open.qobuz.com/track/52151405', ('track', '52151405')),
    ('Mira https://open.qobuz.com/album/ohks1balgqlpa hoy', ('album', 'ohks1balgqlpa')),
    ('https://www.qobuz.com/us-en/album/some-title/0060253762516', ('album', '0060253762516')),
    ('https://play.qobuz.com/playlist/123456', ('playlist', '123456')),
    ('https://www.qobuz.com/us-en/interpreter/miles-davis/46368', ('artist', '46368')),
    ('https://open.qobuz.com/artist/46368?utm=x', ('artist', '46368')),
    ('https://open.qobuz.com/label/47868', ('label', '47868')),
    ('https://www.qobuz.com/us-en/label/blue-note/download-streaming-albums/47868', ('label', '47868')),
])
def test_parse_qobuz(link, expected):
    assert parse(link) == ('qobuz', *expected)


@pytest.mark.parametrize('link,expected', [
    ('https://tidal.com/browse/album/2178485?u', ('tidal', 'album', '2178485')),
    ('https://tidal.com/track/92265335/u', ('tidal', 'track', '92265335')),
    ('https://listen.tidal.com/album/2178485/track/2178486', ('tidal', 'track', '2178486')),
    ('https://tidal.com/playlist/36ea71a8-445e-41a4-82ab-6628c581535d', ('tidal', 'playlist', '36ea71a8-445e-41a4-82ab-6628c581535d')),
    ('https://tidal.com/browse/artist/3566315', ('tidal', 'artist', '3566315')),
])
def test_parse_tidal(link, expected):
    assert parse(link) == expected


@pytest.mark.parametrize('link,expected', [
    ('Escucha https://www.deezer.com/es/album/302127?utm=x', ('deezer', 'album', '302127')),
    ('https://www.deezer.com/artist/1910', ('deezer', 'artist', '1910')),
    ('https://deezer.com/en/track/3135553', ('deezer', 'track', '3135553')),
    ('https://www.deezer.com/us/playlist/908622995', ('deezer', 'playlist', '908622995')),
])
def test_parse_deezer(link, expected):
    assert parse(link) == expected


def follow(monkeypatch, *targets):
    """A fake network where each short link leads to the next target."""
    import requests
    asked, targets = [], list(targets)

    def get(url, **k):
        asked.append(url)
        reply = requests.Response()
        reply.status_code, reply.raw = 302, io.BytesIO()
        reply.headers['Location'] = targets.pop(0)
        assert k['allow_redirects'] is False and k['timeout'] <= 15
        return reply
    monkeypatch.setattr(requests, 'get', get)
    return asked


@pytest.mark.parametrize('short', ['https://link.deezer.com/s/31abc', 'https://deezer.page.link/abc', 'https://dzr.page.link/abc'])
def test_short_deezer_link_is_followed(monkeypatch, short):
    asked = follow(monkeypatch, 'https://link.deezer.com/s/other', 'https://www.deezer.com/album/302127?utm_source=x')
    assert parse('Mira ' + short) == ('deezer', 'album', '302127') and asked == [short, 'https://link.deezer.com/s/other']


@pytest.mark.parametrize('target', ['https://evil.test/album/1', 'http://link.deezer.com/s/1', 'http://192.168.1.1/album/1'])
def test_short_link_never_leads_elsewhere(monkeypatch, target):
    asked = follow(monkeypatch, target, 'https://www.deezer.com/album/1')
    with pytest.raises(ValueError):
        parse('https://link.deezer.com/s/31abc')
    assert len(asked) == 1


def test_short_link_that_never_ends(monkeypatch):
    asked = follow(monkeypatch, *['https://link.deezer.com/s/1'] * 20)
    with pytest.raises(ValueError):
        parse('https://link.deezer.com/s/1')
    assert len(asked) == 5


@pytest.mark.parametrize('link', ['https://www.deezer.com/show/1', 'https://www.deezer.com/en/label/1', 'https://tidal.com/video/1', 'https://tidal.com/browse/label/1', 'https://tidal.com.example.org/album/1',
                                  'https://tidal.com/browse/playlist/1', 'https://tidal.com/browse/mix/01ab'])
def test_unsupported_link_says_what_works(link):
    with pytest.raises(ValueError, match='Los sellos, solo de Qobuz'):
        parse(link)


@pytest.mark.parametrize('bad', ['hola', 'https://tidal.com/browse/album/', 'https://qobuz.com.evil.test/album/1',
                                 'https://open.qobuz.com/label/', 'https://www.qobuz.com/us-en/shop'])
def test_parse_rejects(bad):
    with pytest.raises(ValueError):
        parse(bad)


# A fake Qobuz: `albums` is what it holds and `total` is what it says it holds.
QOBUZ = '''
import catalog
sign_in_fake()
s = service('qobuz').module().session
calls = []
def album(i, title=None, tracks=10, year=2020, explicit=False):
    return {'id': 'a%s' % i, 'title': title or 'Album %s' % i, 'version': None, 'artist': {'id': 1, 'name': 'X'},
            'tracks_count': tracks, 'duration': 3600, 'parental_warning': explicit, 'upc': str(i),
            'hires_streamable': True, 'maximum_sampling_rate': 96, 'maximum_bit_depth': 24,
            'release_date_original': '%s-01-01' % year, 'image': {'large': 'https://img.test/a_600.jpg'}}
albums, total = [], None
def api(endpoint, params=None, **k):
    calls.append((endpoint, int(params.get('offset', 0))))
    start = int(params.get('offset', 0))
    return {'id': 5, 'name': 'Name', 'albums': {'items': albums[start:start + 500],
            'total': len(albums) if total is None else total}}
s.api_call = api
'''


@pytest.mark.parametrize('kind', ['label', 'artist'])
def test_every_page_is_read(tmp_path, kind):
    got = run(tmp_path, QOBUZ + f'''
albums = [album(i) for i in range(1201)]
r = catalog.expand('qobuz', {kind!r}, '5', 'lossless')
show([r['listed'], r['total'], len(r['albums']), calls, r['title']])
''')
    assert got == [1201, 1201, 1201, [[f'{kind}/get', 0], [f'{kind}/get', 500], [f'{kind}/get', 1000]], 'Name']


def test_repeated_album_between_pages_counts_once(tmp_path):
    got = run(tmp_path, QOBUZ + '''
albums = [album(i) for i in range(500)] + [album(499), album(500)]
show([a['id'] for a in catalog.expand('qobuz', 'label', '5', 'lossless')['albums']])
''')
    assert len(got) == 501 == len(set(got))


def test_short_list_is_reported(tmp_path):
    got = run(tmp_path, QOBUZ + '''
albums, total = [album(i) for i in range(600)], 700
r = catalog.expand('qobuz', 'label', '5', 'lossless'); show([r['listed'], r['total']])
''')
    assert got == [600, 700]


def test_uses_the_edition_filter_of_orpheusdl(tmp_path):
    got = run(tmp_path, QOBUZ + '''
albums = [album(1, 'Kind'), album(2, 'Kind', explicit=True), album(3, 'Kind (Deluxe)')]
show([sorted((a['id'], a['title']) for a in catalog.expand('qobuz', 'artist', '5', 'lossless')['albums']), calls])
''')
    assert got == [[['a2', 'Kind'], ['a3', 'Kind (Deluxe)']], [['artist/get', 0]]]


def test_newest_first_and_singles_last(tmp_path):
    got = run(tmp_path, QOBUZ + '''
albums = [album(1, year=1990), album(2, year=2024, tracks=1), album(3, year=2010)]
show([a['id'] for a in catalog.expand('qobuz', 'artist', '5', 'lossless')['albums']])
''')
    assert got == ['a3', 'a1', 'a2']


def test_size_estimate(tmp_path):
    got = run(tmp_path, QOBUZ + '''
albums = [album(1)]
show([catalog.expand('qobuz', 'label', '5', q)['bytes'] for q in ('lossless', 'hifi')])
''')
    assert got == [3600 * 110_000, 3600 * 360_000]


def test_track_album_and_playlist(tmp_path):
    got = run(tmp_path, QOBUZ + '''
pages = {'track/get': {'title': 'So What', 'performer': {'name': 'Miles'}, 'duration': 60},
         'album/get': {**album(1), 'version': 'Deluxe'},
         'playlist/get': {'name': 'Jazz', 'duration': 120, 'tracks_count': 84, 'tracks': {'total': 84, 'items': []}}}
s.api_call = lambda e, params=None, **k: pages[e]
show([[r['title'], r['artist'], r['songs'], r['bytes'], r['albums']] for r in
      (catalog.expand('qobuz', k, '5', 'lossless') for k in ('track', 'album', 'playlist'))])
''')
    assert got == [['So What', 'Miles', 1, 60 * 110_000, []], ['Album 1 (Deluxe)', 'X', 10, 3600 * 110_000, []],
                   ['Jazz', '', 84, 120 * 110_000, []]]


@pytest.mark.parametrize('error,text', [
    ('s.exception(\'{"status":"error","code":401,"message":"User authentication is required."}\')', 'Entra otra vez'),
    ('requests.ConnectionError("https://x.test/?secret=1")', 'No hay conexión')])
def test_problems_are_explained(tmp_path, error, text):
    got = run(tmp_path, QOBUZ + f'''
import requests
def broken(*a, **k): raise {error}
s.api_call = broken
try: catalog.expand('qobuz', 'label', '5', 'lossless'); show('no error')
except ValueError as e: show(str(e))
''')
    assert text in got and 'secret' not in got


def test_not_found(tmp_path):
    got = run(tmp_path, QOBUZ + '''
def api(e, params=None, **k):
    if e == 'user/get': return {}
    raise s.exception('{"status":"error","code":404,"message":"No result"}')
s.api_call = api
try: catalog.expand('qobuz', 'label', '5', 'lossless'); show('no error')
except ValueError as e: show(str(e))
''')
    assert 'Qobuz no encontró' in got


def test_signed_out(tmp_path):
    got = run(tmp_path, '''
import catalog
try: catalog.expand('qobuz', 'label', '5', 'lossless')
except ValueError as e: show(str(e))
''')
    assert got == 'Primero entra en Qobuz\x1fSign in to Qobuz first'
