"""One date per album (UPC) across the four services, applied while downloading."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from orpheus.isrc_library_index import IsrcLibraryIndex
from orpheus.music_downloader import Downloader
from utils import release_date as rd
from tests.test_isrc_library import audio


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(rd, 'CACHE_PATH', str(tmp_path / 'release_dates.json'))
    monkeypatch.setattr(rd, '_memory', {})


def fake(monkeypatch, deezer=(None, None), apple=(None, None), tidal=(None, None), qobuz=(None, None)):
    calls = []

    def ret(v):
        def f(*a):
            calls.append(a)
            if isinstance(v, Exception):
                raise v
            return v
        return f
    monkeypatch.setattr(rd, '_deezer', ret(deezer))
    monkeypatch.setattr(rd, '_apple', ret(apple))
    monkeypatch.setattr(rd, '_tidal_lookup', ret(tidal))
    monkeypatch.setattr(rd, '_qobuz_lookup', ret(qobuz))
    return calls


def test_earliest_service_date_wins(monkeypatch):
    fake(monkeypatch, deezer=('2021-03-05', None), apple=('2019-09-27', 2019),
         tidal=('2019-09-27', None), qobuz=('2019-09-27', 2019))
    row = rd.resolve('0190296855597')
    assert row['date'] == '2019-09-27' and row['sources']['deezer'] == '2021-03-05'


def test_p_year_only_when_no_service_has_a_date(monkeypatch):
    fake(monkeypatch, apple=(None, 2004), qobuz=(None, 2006))
    assert rd.resolve('123')['date'] == '2004-01-01'


def test_nothing_known_gives_none(monkeypatch):
    fake(monkeypatch)
    assert rd.resolve('123') is None and rd.resolve('') is None


@pytest.mark.parametrize('value, expected', [
    ('2019-09-27', '2019-09-27'), ('2019-09-27T07:00:00Z', '2019-09-27'),
    ('1899-12-31', None), ('2999-01-01', None), ('', None), ('2019-02-30', None)])
def test_implausible_dates_are_ignored(value, expected):
    assert rd._day(value) == expected


def test_p_year_parsing():
    assert rd._p_year('℗ 2019 Warner Music Latina') == 2019
    assert rd._p_year('(P) 1998 Sony') == 1998
    assert rd._p_year('© 2019 Warner') is None


def test_cached_on_disk_and_leading_zeros_ignored(monkeypatch):
    calls = fake(monkeypatch, deezer=('2019-09-27', None))
    rd.resolve('0190296855597')
    monkeypatch.setattr(rd, '_memory', {})
    rd.resolve('190296855597')
    assert len(calls) == 4          # second lookup read the cache file


def test_a_failed_service_is_not_cached(monkeypatch):
    calls = fake(monkeypatch, deezer=('2019-09-27', None), tidal=OSError('down'))
    assert rd.resolve('123')['date'] == '2019-09-27'
    monkeypatch.setattr(rd, '_memory', {})
    rd.resolve('123')
    assert len(calls) == 8          # asked again: the first answer was partial


def test_index_follows_a_renamed_folder(tmp_path):
    root = tmp_path / 'lib'
    p = Path(audio(root / 'V' / 'Valentino' / '(2021) Cosita' / '01. Cosita.wav', isrc='USWL11900259'))
    idx = IsrcLibraryIndex(str(root), str(tmp_path / 'idx'))
    try:
        idx.add('USWL11900259', p)
        old, new = p.parent, p.parent.with_name('(2019) Cosita')
        old.rename(new)
        assert idx.rename_dir(str(old), str(new)) == 1
        assert [c.path for c in idx.candidates('USWL11900259')] == [str(new / p.name)]
    finally:
        idx.close()


def downloader(day, printed):
    d = SimpleNamespace(print=printed.append, _get_isrc_library_index=lambda: None,
                        _canonical_release_date=lambda upc: day)
    return lambda *a: Downloader._rename_to_agreed_year(d, *a)


def test_existing_folder_is_renamed_to_the_agreed_year(tmp_path):
    (tmp_path / '(2021) Cosita').mkdir()
    printed = []
    assert downloader('2019-09-27', printed)(str(tmp_path), '(2021) Cosita', '(2019) Cosita', '1') == '(2019) Cosita'
    assert (tmp_path / '(2019) Cosita').is_dir() and not (tmp_path / '(2021) Cosita').exists()


@pytest.mark.parametrize('day, wanted', [(None, '(2019) Cosita'), ('2019-09-27', '(2021) Cosita x')])
def test_folder_kept_without_an_agreed_year(tmp_path, day, wanted):
    (tmp_path / '(2021) Cosita').mkdir()
    assert downloader(day, [])(str(tmp_path), '(2021) Cosita', wanted, '1') == '(2021) Cosita'
    assert (tmp_path / '(2021) Cosita').is_dir()
