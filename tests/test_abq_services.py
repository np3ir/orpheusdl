import pytest

import artist_best_quality as abq


def cfg(**kw):
    return abq.abq_config({'global': {'artist_best_quality': kw}})


def test_missing_services_are_appended_by_default():
    assert cfg(prefer_order=['tidal', 'deezer'])['prefer_order'] == ['tidal', 'deezer', 'qobuz', 'applemusic']


# ---- Apple Music (probe-only, last in the default order) ---- #
class _FakeApple:
    def __init__(self, songs=None, fail=False):
        self.songs, self.fail = songs or {}, fail

    def headers(self):
        if self.fail:
            raise RuntimeError('wrapper down')

    def songs_by_isrc(self, isrcs):
        return {i: self.songs[i] for i in isrcs if i in self.songs}

    def alac_quality(self, song):
        return song.get('q')


class _FakeCore:
    def __init__(self, api):
        self.api = api

    def session(self, name):
        assert name == 'applemusic'
        return self.api


@pytest.fixture
def apple(monkeypatch):
    monkeypatch.setattr(abq, '_APPLE', {'api': None, 'off': False})
    monkeypatch.setattr(abq, '_APPLE_ISRC_CACHE', {})
    return lambda api: _FakeCore(api)


def test_apple_is_last_by_default():
    assert cfg()['prefer_order'][-1] == 'applemusic'


def test_apple_loses_quality_tie_and_wins_when_strictly_better():
    prefer = cfg()['prefer_order']
    tie = {'qobuz': ('1', 24, 44.1), 'applemusic': ('9', 24, 44.1)}
    better = {'qobuz': ('1', 24, 44.1), 'applemusic': ('9', 24, 96.0)}
    assert abq.choose_service(tie, 'best', prefer)[0] == 'qobuz'
    assert abq.choose_service(better, 'best', prefer)[0] == 'applemusic'
    assert abq.choose_service(better, 'lossless', prefer)[0] == 'qobuz'


def test_alternate_ties_splits_ties_but_never_beats_quality():
    prefer = ['tidal', 'applemusic']
    tie = {'tidal': ('1', 24, 48.0), 'applemusic': ('9', 24, 48.0)}
    better = {'tidal': ('1', 24, 96.0), 'applemusic': ('9', 24, 48.0)}
    isrcs = [f'USAAA26{n:05d}' for n in range(200)]
    winners = [abq.choose_service(tie, 'best', prefer, i)[0] for i in isrcs]
    assert 60 < winners.count('applemusic') < 140                       # roughly half each
    assert winners == [abq.choose_service(tie, 'best', prefer, i)[0] for i in isrcs]   # stable
    assert all(abq.choose_service(better, 'best', prefer, i)[0] == 'tidal' for i in isrcs)
    assert abq.choose_service(tie, 'best', prefer)[0] == 'tidal'          # off: first of prefer


def test_alternate_ties_split_evenly_among_only_the_tied_services():
    prefer = ['tidal', 'applemusic', 'qobuz', 'deezer']
    isrcs = [f'USAAA26{n:05d}' for n in range(400)]
    # tidal and deezer tie at the top, apple lower, qobuz lacks it
    cands = {'tidal': ('1', 16, 44.1), 'applemusic': ('2', 16, 44.1), 'deezer': ('4', 16, 44.1)}
    cands['applemusic'] = ('2', 16, 32.0)
    orders = [abq.choose_service(cands, 'best', prefer, i) for i in isrcs]
    winners = [o[0] for o in orders]
    assert set(winners) == {'tidal', 'deezer'}
    assert 140 < winners.count('deezer') < 260                           # ~half, not 3/4
    assert all(o[-1] == 'applemusic' for o in orders)                    # worse stays last
    # all four tie -> ~a quarter each
    four = {s: (s, 24, 48.0) for s in prefer}
    w4 = [abq.choose_service(four, 'best', prefer, i)[0] for i in isrcs]
    assert all(60 < w4.count(s) < 140 for s in prefer)
    # lossless target: every FLAC ties
    wl = [abq.choose_service(cands, 'lossless', prefer, i)[0] for i in isrcs]
    assert all(80 < wl.count(s) < 190 for s in ('tidal', 'applemusic', 'deezer'))


def test_apple_probe_keeps_best_lossless_edition(apple):
    core = apple(_FakeApple({'X': [{'id': 1, 'q': (16, 44.1)}, {'id': 2, 'q': (24, 96.0)}],
                             'Y': [{'id': 3, 'q': None}]}))
    assert abq.probe_isrc(core, 'applemusic', 'x') == ('2', 24, 96.0)
    assert abq.probe_isrc(core, 'applemusic', 'Y') is None   # lossy-only on Apple
    assert abq.probe_isrc(core, 'applemusic', 'Z') is None   # not on Apple


def test_apple_album_source_seeds_exact_songs(apple):
    # Apple's ISRC search misses part of its catalog: songs named by the link itself
    # must become candidates without it (and unplayable ones must not).
    api = _FakeApple()
    api.album_songs = lambda mid: [{'id': 7, 'attributes': {'isrc': 'a1'}, 'q': (24, 48.0)},
                                   {'id': 8, 'attributes': {'isrc': 'B2'}, 'q': None}]
    api.songs_by_isrc = lambda isrcs: pytest.fail('ISRC search must not be needed')
    core = apple(api)
    assert abq.source_isrcs(core, 'applemusic', 'album', '1') == {'A1', 'B2'}
    assert abq.probe_isrc(core, 'applemusic', 'A1') == ('7', 24, 48.0)
    assert abq.probe_isrc(core, 'applemusic', 'B2') is None


def _song(sid, isrc, artist_ids, q, playable=True):
    attrs = {'isrc': isrc, 'name': f't{sid}'}
    if playable:
        attrs['playParams'] = {'id': str(sid)}
    return {'id': sid, 'type': 'songs', 'attributes': attrs, 'q': q,
            'relationships': {'artists': {'data': [{'id': a, 'attributes': {'name': f'n{a}'}}
                                                   for a in artist_ids]}}}


def test_apple_artist_enumeration_keeps_own_lossless_playable_songs():
    api = _FakeApple()
    api.artist_albums = lambda aid: [{'id': 'A'}, {'id': 'B'}]
    api.album_songs = lambda alb: {
        'A': [_song(1, 'i1', ['77'], (16, 44.1)), _song(2, 'i1', ['77'], (24, 96.0)),
              _song(3, 'i3', ['77'], None),                    # lossy only
              _song(4, 'i4', ['77'], (24, 48.0), playable=False)],
        'B': [_song(5, 'i5', ['99'], (24, 48.0)),              # another artist's song
              _song(6, 'i6', ['99', '77'], (16, 44.1))]}[alb]  # feat. the artist
    out = abq.enumerate_applemusic(api, '77', False, artist_name='Kudai')
    assert out == {'I1': ('2', 24, 96.0), 'I6': ('6', 16, 44.1)}
    assert abq._LAST_ALBUM_IDS[('applemusic', '77')] == ['A', 'B']


def test_apple_artist_is_resolved_by_isrc(apple):
    core = apple(_FakeApple({'X1': [_song(1, 'X1', ['92439689'], None)]}))
    assert abq._artist_id_by_isrc(core, 'applemusic', 'x1') == '92439689'
    assert abq._artist_id_by_isrc(core, 'applemusic', 'NOPE') is None


def test_apple_unavailable_is_skipped_once(apple, capsys):
    core = apple(_FakeApple(fail=True))
    assert abq.probe_isrc(core, 'applemusic', 'X') is None
    assert abq.probe_isrc(core, 'applemusic', 'Y') is None
    assert capsys.readouterr().out.count('applemusic: unavailable') == 1


def test_disabled_service_is_never_used():
    out = cfg(prefer_order=['qobuz', 'tidal', 'deezer'], disabled_services=['Qobuz'])
    assert out['prefer_order'] == ['tidal', 'deezer', 'applemusic']


def test_search_only_service_is_searched_but_never_downloaded_from():
    out = cfg(prefer_order=['qobuz', 'tidal', 'applemusic', 'deezer'],
              search_only_services=['Qobuz', 'deezer'])
    assert out['prefer_order'] == ['tidal', 'applemusic']
    assert out['search_only_services'] == ['qobuz', 'deezer']


def test_disabled_wins_over_search_only():
    out = cfg(disabled_services=['qobuz'], search_only_services=['qobuz', 'deezer'])
    assert 'qobuz' not in out['prefer_order'] + out['search_only_services']


def test_search_only_on_every_service_is_refused():
    with pytest.raises(SystemExit):
        cfg(search_only_services=list(abq.ALL_SERVICES))


def test_disabling_every_service_is_refused():
    with pytest.raises(SystemExit):
        cfg(disabled_services=list(abq.ALL_SERVICES))


def _attrs(rate, codec='flac', formats=('FLAC_HIRES',)):
    import base64
    xml = (f'<MPD><Period><AdaptationSet contentType="audio"><Representation codecs="{codec}" '
           f'audioSamplingRate="{rate}"/></AdaptationSet></Period></MPD>')
    return {'uri': 'data:application/dash+xml;base64,' + base64.b64encode(xml.encode()).decode(),
            'formats': list(formats)}


def test_tidal_manifest_quality_reads_real_rate():
    import artist_best_quality as abq
    assert abq.tidal_manifest_quality(_attrs(192000)) == (24, 192.0)
    assert abq.tidal_manifest_quality(_attrs(48000)) == (24, 48.0)
    assert abq.tidal_manifest_quality(_attrs(44100, formats=('FLAC',))) == (16, 44.1)
    assert abq.tidal_manifest_quality(_attrs(96000, codec='mp4a.40.2')) is None
    assert abq.tidal_manifest_quality({'uri': 'https://x'}) is None


def _with_manifests(monkeypatch, fn):
    import artist_best_quality as abq
    abq._TIDAL_MANIFEST_CACHE.clear()
    monkeypatch.setattr(abq, '_tidal_guest_get', fn)


def test_refine_makes_tidal_192_beat_qobuz_96(monkeypatch):
    import artist_best_quality as abq
    _with_manifests(monkeypatch, lambda path: {'data': {'attributes': _attrs(192000)}})
    union = {'X': {'qobuz': ('1', 24, 96.0), 'tidal': ('2', 24, 96.0)},
             'Y': {'qobuz': ('3', 16, 44.1), 'tidal': ('4', 16, 44.1)}}
    abq.refine_tidal_quality(union)
    assert union['X']['tidal'][1:3] == (24, 192.0)
    assert union['Y']['tidal'] == ('4', 16, 44.1)   # untouched: no hi-res involved
    assert abq.choose_service(union['X'], 'best', ['qobuz', 'tidal', 'deezer'])[0] == 'tidal'


def test_refine_demotes_tidal_48_below_qobuz_96(monkeypatch):
    import artist_best_quality as abq
    _with_manifests(monkeypatch, lambda path: {'data': {'attributes': _attrs(48000)}})
    union = {'X': {'qobuz': ('1', 24, 96.0), 'tidal': ('2', 24, 96.0)}}
    abq.refine_tidal_quality(union)
    assert abq.choose_service(union['X'], 'best', ['tidal', 'qobuz'])[0] == 'qobuz'


def test_refine_skips_when_other_service_already_192(monkeypatch):
    import artist_best_quality as abq
    calls = []
    _with_manifests(monkeypatch, lambda path: calls.append(path))
    union = {'X': {'qobuz': ('1', 24, 192.0), 'tidal': ('2', 24, 96.0)}}
    abq.refine_tidal_quality(union)
    assert not calls and union['X']['tidal'] == ('2', 24, 96.0)


def test_refine_keeps_proxy_on_failure(monkeypatch):
    import artist_best_quality as abq
    _with_manifests(monkeypatch, lambda path: None)
    union = {'X': {'qobuz': ('1', 24, 96.0), 'tidal': ('2', 24, 96.0)}}
    abq.refine_tidal_quality(union)
    assert union['X']['tidal'] == ('2', 24, 96.0)


def _enum_with(monkeypatch, tmp_path, fake):
    import artist_best_quality as abq
    path = str(tmp_path / 'enum.json')
    monkeypatch.setattr(abq, '_enum_cache_file', lambda *a, **k: path)
    monkeypatch.setitem(abq.ENUMERATORS, 'qobuz', fake)
    abq._LAST_ALBUM_IDS[('qobuz', '1')] = ['a1', 'a2']
    return abq, path


def test_incomplete_enumeration_is_not_cached(monkeypatch, tmp_path):
    import os

    def fake(*a, **k):
        import artist_best_quality as abq
        abq._report_failed_albums('qobuz', ['a2'])   # an album failed after retries
        return {'ISRC1': ('1', 16, 44.1)}

    abq, path = _enum_with(monkeypatch, tmp_path, fake)
    out = abq.enumerate_cached('qobuz', None, 1, False, 0, True, False, 'X')
    assert out == {'ISRC1': ('1', 16, 44.1)} and not os.path.exists(path)


def test_complete_enumeration_is_cached(monkeypatch, tmp_path):
    import os
    abq, path = _enum_with(monkeypatch, tmp_path,
                           lambda *a, **k: {'ISRC1': ('1', 16, 44.1)})
    abq.enumerate_cached('qobuz', None, 1, False, 0, True, False, 'X')
    assert os.path.exists(path)


def test_isrc_vote_for_another_artist_is_not_trusted(monkeypatch):
    # Luck Ra case: votes go to the lead artist of each collab; one of them must
    # not be taken as the source artist just because it has the most votes.
    votes = {'i1': 'oscu', 'i2': 'londra', 'i3': 'luck'}
    names = {'oscu': 'Oscu', 'londra': 'Paulo Londra', 'luck': 'Luck Ra'}
    monkeypatch.setattr(abq, '_artist_id_by_isrc', lambda core, svc, i: votes[i])
    monkeypatch.setattr(abq, 'artist_name_of', lambda core, svc, aid: names[aid])
    assert abq.resolve_artist(None, 'deezer', ['i1', 'i2', 'i3'], 'Luck Ra') == ('luck', 'isrc')


def test_no_matching_vote_falls_back_to_name_search(monkeypatch):
    class _Item:
        result_id, name = '13971299', 'Luck Ra'

    class _Core:
        def module(self, svc):
            return type('M', (), {'search': lambda self, *a, **k: [_Item()]})()

    monkeypatch.setattr(abq, '_artist_id_by_isrc', lambda core, svc, i: 'oscu')
    monkeypatch.setattr(abq, 'artist_name_of', lambda core, svc, aid: 'Oscu')
    assert abq.resolve_artist(_Core(), 'deezer', ['i1'], 'Luck Ra') == ('13971299', 'name')


def test_deezer_enumeration_drops_tracks_without_flac(monkeypatch):
    monkeypatch.setattr(abq.time, 'sleep', lambda s: None)

    class _Dz:
        def get_artist_album_ids(self, aid, start, page, credited):
            return ['10'] if start == 0 else []

        def get_album(self, aid):
            songs = [{'SNG_ID': 1, 'ISRC': 'flac1', 'FILESIZE_FLAC': '31308384',
                      'ART_ID': '5', 'ARTISTS': [{'ART_ID': '5', 'ART_NAME': 'Angel'}]},
                     {'SNG_ID': 2, 'ISRC': 'mp3only', 'FILESIZE_FLAC': '0',
                      'ART_ID': '5', 'ARTISTS': [{'ART_ID': '5', 'ART_NAME': 'Angel'}]}]
            return {'SONGS': {'data': songs}}

    out = abq.enumerate_deezer(_Dz(), '5', False, artist_name='Angel')
    assert set(out) == {'FLAC1'}


def test_mixed_same_name_profile_is_kept_whole_but_reported(capsys):
    # ABC case: the mixed profile also holds real albums the source lacks, so
    # nothing is dropped; the user only gets a warning.
    src = {f'S{i}' for i in range(10)}
    mixed = {i: ('1', 16, 44.1) for i in list(src)[:2] + [f'X{i}' for i in range(40)]}
    abq._warn_mixed_profile('qobuz', src, mixed, 'ABC')
    assert 'keeping all' in capsys.readouterr().out
    normal = {i: ('1', 16, 44.1) for i in list(src) + ['X1', 'X2', 'X3']}
    abq._warn_mixed_profile('qobuz', src, normal, 'ABC')
    assert capsys.readouterr().out == ''


def test_deezer_probe_skips_unplayable_tracks(monkeypatch):
    # Heart case: Deezer's ISRC answer can be readable=False (pulled / not in this
    # country); downloading it fails or Deezer swaps in another edition.
    answers = {'OK1': {'id': 1, 'readable': True}, 'GONE': {'id': 2, 'readable': False}}
    monkeypatch.setattr(abq, '_deezer_public', lambda core, path, what: answers.get(path.split(':')[1]))
    assert abq.probe_isrc(None, 'deezer', 'OK1') == ('1', 16, 44.1)
    assert abq.probe_isrc(None, 'deezer', 'GONE') is None


def test_recording_credited_to_a_different_name_is_dropped(monkeypatch):
    # Angel case: Deezer files Ayceey Saints' album under "Angel"; Apple credits it
    # to Ayceey Saints -> not this artist's. Joint credits that include the artist,
    # and recordings of the source discography itself, are kept.
    monkeypatch.setattr(abq, '_CAND_NAMES', {
        ('applemusic', 'AYC1'): ['Ayceey Saints'],
        ('applemusic', 'FEAT'): ['RUGGERO, Angel & Migrantes'],
        ('applemusic', 'SRC1'): ['Somebody Else'],
    })
    union = {'AYC1': {'deezer': ('1', 16, 44.1), 'applemusic': ('2', 24, 48.0)},
             'FEAT': {'applemusic': ('3', 24, 48.0)},
             'SRC1': {'applemusic': ('4', 24, 48.0)},
             'NONAME': {'deezer': ('5', 16, 44.1)}}
    abq._drop_foreign_credits(union, {'SRC1'}, 'Angel')
    assert set(union) == {'FEAT', 'SRC1', 'NONAME'}


def test_same_name_credit_is_kept(monkeypatch):
    monkeypatch.setattr(abq, '_CAND_NAMES', {('qobuz', 'X'): ['ABC', 'ABC']})
    union = {'X': {'qobuz': ('1', 16, 44.1)}}
    abq._drop_foreign_credits(union, set(), 'ABC')
    assert 'X' in union


def test_guest_named_in_the_title_counts_as_credited(monkeypatch):
    # Maria Jose case: Apple credits only the lead artist and names the guest in the
    # title: 'Aqui (feat. Maria Jose)' by Beto Cuevas.
    names = ['Beto Cuevas'] + abq._title_feats('Aquí (feat. María José)')
    monkeypatch.setattr(abq, '_CAND_NAMES', {('applemusic', 'MXF151900278'): names})
    union = {'MXF151900278': {'applemusic': ('1', 24, 48.0)}}
    abq._drop_foreign_credits(union, set(), 'María José')
    assert 'MXF151900278' in union
    assert abq._title_feats('Saber si estoy a tiempo [con Ana & Luis]') == ['Ana & Luis']


@pytest.mark.parametrize('titles, guests', [
    (('Aquí (feat. María José)',), ['María José']),
    (('Aquí', 'Aquí (feat. María José) - Single'), ['María José']),   # only in the album title
    (('Aquí feat. María José',), ['María José']),                     # no brackets
    (('Aquí ft. María José - Single',), ['María José']),
    (('Bailando con lobos',), []),                                    # bare "con" is title text
])
def test_title_feats_reads_song_and_album_titles(titles, guests):
    assert abq._title_feats(*titles) == guests


def test_one_service_naming_the_artist_is_enough(monkeypatch):
    # Fat Joe case: Apple and Deezer credit only '#Bo', but another service titles it
    # 'Testarossa (feat. #Bo & Fat Joe)'.
    monkeypatch.setattr(abq, '_CAND_NAMES', {('applemusic', 'T1'): ['#Bo'], ('deezer', 'T1'): ['#Bo']})
    monkeypatch.setitem(abq._TITLES, 'T1', 'Testarossa (feat. #Bo & Fat Joe)')
    union = {'T1': {'applemusic': ('1', 24, 48.0), 'deezer': ('2', 16, 44.1)}}
    abq._drop_foreign_credits(union, set(), 'Fat Joe')
    assert 'T1' in union


def test_qobuz_performers_list_is_read():
    text = ('Esto es ¡FA!, MainArtist, AssociatedPerformer, Producer - Mex Urtizberea, MainArtist - '
            'Soledad, MainArtist, AssociatedPerformer - Juan Perez, Composer')
    names = abq._qobuz_performers(text)
    assert 'Soledad' in names and 'Juan Perez' not in names   # composers are not performers


def test_apple_playlist_id_from_link():
    f = abq._apple_playlist_id
    assert f('https://music.apple.com/library/playlist/p.eoGxRMEuJLGox5') == 'p.eoGxRMEuJLGox5'
    assert f('https://music.apple.com/us/playlist/mix/pl.u-abc123') == 'pl.u-abc123'
    assert f('https://music.apple.com/us/album/x/123') is None
    assert f('https://music.apple.com/us/station/love/ra.q-MO3UCQ') is None


class _PlaylistApi(_FakeApple):
    storefront = 'us'

    def get(self, path, params=None):
        if path == '/me/library/playlists/p.x/tracks':
            return {'data': [{'attributes': {'playParams': {'catalogId': '11'}}},
                             {'attributes': {'playParams': {'catalogId': '11'}}},   # repeat
                             {'attributes': {'playParams': {}}},                     # upload
                             {'attributes': {'playParams': {'catalogId': '22'}}}]}
        if path == '/catalog/us/songs':
            assert params['ids'] == '11,22'
            return {'data': [{'type': 'songs', 'id': '11', 'attributes': {'isrc': 'a1'}, 'q': (16, 44.1)},
                             {'type': 'songs', 'id': '22', 'attributes': {'isrc': 'b2'}, 'q': (24, 96.0)}]}
        if path == '/catalog/us/playlists/pl.u-1/tracks':
            return {'data': [{'type': 'songs', 'id': '33', 'attributes': {'isrc': 'c3'}, 'q': (16, 44.1)},
                             {'type': 'music-videos', 'id': '44'}]}
        raise AssertionError(path)


def test_apple_library_playlist_maps_to_catalog_songs(apple):
    core = apple(_PlaylistApi())
    assert abq.source_isrcs(core, 'applemusic', 'playlist', 'p.x') == {'A1', 'B2'}
    assert abq.probe_isrc(core, 'applemusic', 'B2') == ('22', 24, 96.0)


def test_apple_catalog_playlist_keeps_only_songs(apple):
    core = apple(_PlaylistApi())
    assert abq.source_isrcs(core, 'applemusic', 'playlist', 'pl.u-1') == {'C3'}


def test_apple_station_id_from_link():
    assert abq._apple_station_id('https://music.apple.com/us/station/love/ra.q-MO3UCQ') == 'ra.q-MO3UCQ'
    assert abq._apple_station_id('https://music.apple.com/us/album/x/123') is None


class _Resp:
    status_code = 200

    def __init__(self, data):
        self._d = data

    def raise_for_status(self):
        pass

    def json(self):
        return {'data': self._d}


def test_apple_station_takes_distinct_songs_up_to_limit_and_stops_when_dry(monkeypatch):
    monkeypatch.setattr(abq.time, 'sleep', lambda s: None)
    batches = iter([[{'type': 'songs', 'id': '1'}, {'type': 'songs', 'id': '2'}],
                    [{'type': 'songs', 'id': '2'}, {'type': 'songs', 'id': '3'}]])

    class Http:
        def post(self, url, headers=None, json=None, timeout=0):
            return _Resp(next(batches, []))      # then the station gives nothing new

    class Api(_PlaylistApi):
        http = Http()

        def headers(self, refresh=False):
            return {}

        def get(self, path, params=None):
            assert path == '/catalog/us/songs'
            return {'data': [{'type': 'songs', 'id': i} for i in params['ids'].split(',')]}

    got = abq._apple_station_songs(Api(), 'ra.x', limit=10)
    assert [s['id'] for s in got] == ['1', '2', '3']
    assert len(abq._apple_station_songs(Api(), 'ra.x', limit=10)) == 0   # batches exhausted: stops after 5 dry rounds


def test_a_service_whose_login_fails_is_skipped_not_fatal(monkeypatch):
    class Orpheus:
        loaded_modules = {}
        calls = 0

        def load_module(self, name):
            Orpheus.calls += 1
            if name == 'deezer':
                raise RuntimeError('Invalid arl')
            return f'<{name}>'
    logs = []
    monkeypatch.setattr(abq, 'log', lambda *a, **k: logs.append(' '.join(map(str, a))))
    core = abq.Core.__new__(abq.Core)
    core.orpheus, core._modules, core._failed = Orpheus(), {}, {}
    assert core.available('tidal') and core.module('tidal') == '<tidal>'
    assert not core.available('deezer')
    assert not core.available('deezer')                        # not retried, logged once
    assert Orpheus.calls == 2
    assert sum('skipping deezer' in m for m in logs) == 1
    import pytest
    with pytest.raises(RuntimeError):
        core.module('deezer')                                   # callers that insist still see the error


@pytest.mark.parametrize("cands,target,expected", [
    ({'tidal': ('1', 24, 96)}, 'best', False),
    ({'qobuz': ('1', 16, 48)}, 'hires', False),
    ({'applemusic': ('1', 16, 44.1)}, 'best', True),     # a tie: Deezer takes its share
    ({'tidal': ('1', 24, 96)}, 'lossless', True),        # every FLAC ties at 16-bit
    ({'spare': ('1', 24, 96)}, 'best', True),            # search-only: never downloaded from
    ({}, 'best', True),
])
def test_deezer_is_asked_only_when_it_can_be_picked(cands, target, expected):
    prefer = ['tidal', 'deezer', 'qobuz', 'applemusic']
    assert abq.deezer_can_win(cands, target, prefer) is expected
    # and skipping it never changes the pick
    if not expected:
        pick = abq.choose_service({**cands, 'deezer': ('9', 16, 44.1)}, target, prefer, 'ISRC')[0]
        assert pick == abq.choose_service(cands, target, prefer, 'ISRC')[0]
