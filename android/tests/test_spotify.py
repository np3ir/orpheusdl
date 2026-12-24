"""Links and lists of Spotify. The replies have the shape its public page gave on 2026-12-23."""
import zipfile

import pytest

import conftest
from catalog import parse
from conftest import run
from test_catalog import follow

ID = '37i9dQZF1DXcBWIGoYBM5M'


@pytest.mark.parametrize('link,kind', [
    (f'https://open.spotify.com/track/{ID}?si=abc', 'track'),
    (f'Escucha https://open.spotify.com/intl-es/album/{ID}', 'album'),
    (f'https://open.spotify.com/playlist/{ID}', 'playlist'),
    (f'https://open.spotify.com/user/alguien/playlist/{ID}', 'playlist'),
    (f'https://open.spotify.com/artist/{ID}', 'artist'),
    (f'spotify:track:{ID}', 'track'),
])
def test_parse_spotify(link, kind):
    assert parse(link) == ('spotify', kind, ID)


@pytest.mark.parametrize('link', [f'https://open.spotify.com/episode/{ID}', 'https://open.spotify.com/track/short',
                                  f'https://evil.com/track/{ID}', f'https://open.spotify.com.evil.com/track/{ID}'])
def test_other_links_are_refused(link):
    with pytest.raises(ValueError):
        parse(link)


def test_short_link_is_followed_and_not_beyond_spotify(monkeypatch):
    asked = follow(monkeypatch, f'https://open.spotify.com/track/{ID}?si=x')
    assert parse('https://spotify.link/abc') == ('spotify', 'track', ID)
    assert asked == ['https://spotify.link/abc']
    asked = follow(monkeypatch, 'http://192.168.1.1/admin')
    with pytest.raises(ValueError):
        parse('https://spotify.link/abc')
    assert len(asked) == 1


def test_only_the_page_reader_is_packed():
    names = zipfile.ZipFile(conftest.ZIP).namelist()
    assert 'utils/spotify_embed_api.py' in names
    assert not [n for n in names if 'librespot' in n.lower() or n.startswith('modules/spotify')]


PAGE = '''
import requests, spotify
asked, pages = [], {}
def song(i, kind='Track', **extra):
    return {'itemV2': {'data': {'__typename': kind, 'uri': 'spotify:track:s%d' % i, 'name': 'Song %d' % i,
        'artists': {'items': [{'profile': {'name': 'X'}}, {'profile': {'name': 'Y'}}]}, 'albumOfTrack': {'name': 'Disc'},
        'contentRating': {'label': 'EXPLICIT'}, 'trackDuration': {'totalMilliseconds': 61500}, **extra}}}
def reply(status, body):
    r = requests.Response(); r.status_code = status; r._content = (body if isinstance(body, str) else json.dumps(body)).encode(); return r
def get(self, url, **k): return reply(200, '"accessToken":"anonymous"')
def post(self, url, json=None, **k):
    asked.append((json['operationName'], json['variables'].get('offset')))
    return reply(200, {'data': answer(json['operationName'], json['variables'])})
requests.Session.get, requests.Session.post = get, post
def problem(kind='playlist'):
    try: spotify.read(kind, 'P')
    except ValueError as e: return str(e)
'''


def test_long_playlist_is_read_whole_and_what_is_not_a_song_is_counted(tmp_path):
    got = run(tmp_path, PAGE + '''
items = [song(i) for i in range(2350)]; items[1] = song(1, 'Episode'); items[2] = {'itemV2': {'data': {'__typename': 'NotFound'}}}
def answer(name, v):  # Spotify may give fewer than asked for
    return {'playlistV2': {'__typename': 'Playlist', 'name': 'Mine', 'content': {'totalCount': 2350, 'items': items[v['offset']:][:min(v['limit'], 900)]}}}
r = spotify.read('playlist', 'P')
show([r['title'], len(r['songs']), r['unreadable'], r['listed'], r['total'], r['songs'][1], [a[1] for a in asked]])
''')
    assert got == ['Mine', 2348, 2, 2350, 2350,
                   {'id': 's3', 'title': 'Song 3', 'artists': ['X', 'Y'], 'album': 'Disc', 'seconds': 61.5,
                    'explicit': True, 'position': 4}, [0, 900, 1800]]


def test_an_odd_entry_does_not_spoil_the_list(tmp_path):
    got = run(tmp_path, PAGE + '''
odd = [song(2, contentRating=None), song(3, trackDuration=None), song(4, artists={'items': []}), song(5, artists={'items': [{'profile': None}]}), {'itemV2': None}, {}]
def answer(name, v): return {'playlistV2': {'__typename': 'Playlist', 'name': 'Mine', 'content': {'totalCount': 7, 'items': [song(1)] + odd}}}
r = spotify.read('playlist', 'P')
def answer(name, v): return {'playlistV2': {'__typename': 'Playlist', 'name': 'Mine', 'content': {'totalCount': 1, 'items': [song(3, trackDuration=None)]}}}
show([[s['id'] for s in r['songs']], r['unreadable'], problem()])
''')
    assert got[:2] == [['s1', 's2'], 5] and 'cambió' in got[2]


def test_a_list_cut_short_is_told(tmp_path):
    got = run(tmp_path, PAGE + '''
def answer(name, v):
    return {'playlistV2': {'__typename': 'Playlist', 'name': 'Mine', 'content': {'totalCount': 9, 'items': [] if v['offset'] else [song(1)]}}}
r = spotify.read('playlist', 'P'); show([r['listed'], r['total']])
''')
    assert got == [1, 9]


def test_album_track_and_artist(tmp_path):
    got = run(tmp_path, PAGE + '''
def plain(i, artist='X'):
    return {'uri': 'spotify:track:t%d' % i, 'name': 'T%d' % i, 'duration': {'totalMilliseconds': 1000 * i}, 'contentRating': {'label': 'NONE'},
        'artists': {'items': [{'profile': {'name': artist}, 'uri': 'spotify:artist:' + artist}]}}
def answer(name, v):
    if name == 'getAlbum': return {'albumUnion': {'__typename': 'Album', 'name': 'Disc', 'artists': {'items': [{'profile': {'name': 'X'}}]},
        'tracksV2': {'totalCount': 2, 'items': [{'track': plain(1)}, {'track': plain(2)}]}}}
    if name == 'getTrack': return {'trackUnion': {'__typename': 'Track', **{k: v for k, v in plain(5).items() if k != 'artists'}, 'albumOfTrack': {'name': 'Disc'},
        'firstArtist': {'items': [{'profile': {'name': 'X'}}]}, 'otherArtists': {'items': [{'profile': {'name': 'Z'}}]}}}
    return {'artistUnion': {'__typename': 'Artist', 'profile': {'name': 'X'}, 'discography': {'topTracks': {'items': [
        {'track': {**plain(1), 'albumOfTrack': {'uri': 'u'}}}, {'track': plain(2, 'Other')}]}}}}
a, t, r = spotify.read('album', 'A'), spotify.read('track', 'T'), spotify.read('artist', 'X')
show([a['title'], a['artist'], [(s['title'], s['album'], s['position']) for s in a['songs']], t['title'], t['artist'], t['songs'][0]['artists'],
      r['title'], [s['title'] for s in r['songs']]])
''')
    assert got == ['Disc', 'X', [['T1', 'Disc', 1], ['T2', 'Disc', 2]], 'T5', 'X', ['X', 'Z'], 'X', ['T1']]


def test_problems_are_explained(tmp_path):
    got = run(tmp_path, PAGE + '''
def answer(name, v): return {'playlistV2': {'__typename': 'NotFound'}}
private = problem()
def answer(name, v): return {'playlistV2': {'__typename': 'Playlist', 'name': 'x', 'content': {'totalCount': 1, 'items': [{'new': 'shape'}]}, 'tracks': 1}}
def answer(name, v): return {'something': 'else'}
changed = problem()
def post(self, *a, **k): raise requests.ConnectionError('no')
requests.Session.post = post; offline = problem()
def post(self, *a, **k): return reply(429, {})
requests.Session.post = post; busy = problem()
show([private, changed, offline, busy])
''')
    for text, part in zip(got, ('privado', 'cambió', 'No hay conexión con Spotify', 'esperar')):
        assert part in text and '\x1f' in text
