"""abq leaves out of the plan the songs the library has under another ISRC, by the same
rule the downloader applies just before the transfer."""
from types import SimpleNamespace

import pytest

import artist_best_quality as abq
from orpheus.audio_evidence import AudioEvidence, song_key
from orpheus.library_dedup import decision


def _copy(title='Wait', isrc='USRH11600127', path=r'Z:\W\White Lion\(1987) Pride\06. Wait.flac',
          duration=241.0, bits=24, rate=192000, explicit=False):
    return AudioEvidence(path, isrc, 1, 1, duration, 2, True, bits, rate, 0,
                         song_key('White Lion', title, explicit))


class _Idx:
    def __init__(self, *copies):
        self.copies = copies

    def candidates(self, isrc, key=None):
        return [e for e in self.copies if e.isrc == isrc or (key and e.key == key)]


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(abq, '_FACTS', {})
    monkeypatch.setattr(abq, '_ISRC_FACTS', {})


def _note(title='Wait', version=None, seconds=240, explicit=False, album='Pride', artist='White Lion'):
    abq._note_facts('deezer', '3821969', 'USAT20901859', artist, title, version, seconds, explicit, album)


def _found(*copies):
    return abq.same_song_copies(_Idx(*copies), 'USAT20901859', {'deezer': ('3821969', 16, 44.1)}, ['deezer'])


def test_same_song_under_another_isrc_is_found():
    _note()
    assert [e.isrc for e in _found(_copy())] == ['USRH11600127']


@pytest.mark.parametrize('facts', [
    dict(version='Live'), dict(version='Acoustic'), dict(version='Extended Remix'),
    dict(version='2020 Remaster'), dict(album='Live at the Ritz'), dict(explicit=True),
    dict(seconds=250), dict(artist='Other Band'), dict(explicit=None), dict(album=None), dict(seconds=None),
])
def test_other_versions_and_unknown_facts_stay_in_the_plan(facts):
    _note(**facts)
    assert _found(_copy()) == []


def test_a_live_copy_in_the_library_does_not_match_the_studio_song():
    _note()
    assert _found(_copy(path=r'Z:\W\White Lion\(2010) Live At The Ritz\09. Wait.flac')) == []


def test_without_facts_nothing_is_skipped():
    assert _found(_copy()) == []


def test_facts_of_another_service_are_used_and_any_live_listing_counts():
    abq._note_facts('tidal', '1', 'USAT20901859', 'White Lion', 'Wait', None, 'PT4M1S', False, 'Pride')
    assert _found(_copy())
    abq._note_facts('qobuz', '2', 'USAT20901859', 'White Lion', 'Wait', None, 240, False, 'Live in Concert')
    assert _found(_copy()) == []


def test_better_quality_still_counts_as_an_upgrade():
    _note()
    have = _found(_copy(bits=16, rate=44100))
    assert abq.offers_upgrade(have[0], ('id', 24, 96.0))


@pytest.mark.parametrize('version,album', [(None, 'Pride'), ('Live', 'Pride'), ('Remix', 'Pride'),
                                           (None, 'Unplugged')])
def test_the_plan_and_the_downloader_decide_the_same(version, album):
    _note(version=version, album=album)
    name = f'Wait ({version})' if version else 'Wait'
    info = SimpleNamespace(duration=240, codec=SimpleNamespace(name='FLAC'), artists=['White Lion'], name=name,
                           explicit=False, tags=SimpleNamespace(isrc='USAT20901859'))
    dup, _ = decision(_Idx(_copy()), info, rf'Z:\W\White Lion\(1987) {album}\06. {name}.flac')
    assert bool(dup) == bool(_found(_copy()))


def test_seconds():
    assert [abq._seconds(v) for v in ('PT4M1S', 'PT1H2M3S', '240', 240, None, 'x')] == [241, 3723, 240, 240, 0, 0]


def test_facts_survive_the_discography_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(abq, '_ENUM_CACHE_DIR', str(tmp_path))
    monkeypatch.setattr(abq, '_album_ids', lambda *a: ['9'])
    calls = []

    def real(session, artist_id, *a):
        calls.append(1)
        abq._LAST_ALBUM_IDS[('deezer', str(artist_id))] = ['9']
        _note()
        return {'USAT20901859': ('3821969', 16, 44.1)}
    monkeypatch.setitem(abq.ENUMERATORS, 'deezer', real)
    args = ('deezer', None, '1', False, 0, True, False, 'White Lion')
    abq.enumerate_cached(*args)
    abq._FACTS.clear(); abq._ISRC_FACTS.clear()
    abq.enumerate_cached(*args)
    assert calls == [1] and _found(_copy())


def test_missing_facts_are_asked_to_the_tidal_guest_in_batches(monkeypatch):
    asked = []
    monkeypatch.setitem(abq._TIDAL_GUEST, 'tok', 'x')
    monkeypatch.setattr(abq, '_tidal_guest_isrc_query', lambda i: asked.append(len(i)))
    _note()
    abq.fill_missing_facts(['USAT20901859'] + [f'X{n}' for n in range(25)])
    assert asked == [20, 5]
