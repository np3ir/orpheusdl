import os
from types import SimpleNamespace as L

import artist_best_quality as abq
from utils import lyrics_sidecar as ls


def test_lyrics_mirror_the_library_layout(tmp_path):
    lib, lyr = tmp_path / 'lib', tmp_path / 'Letras'
    song = lib / 'R' / 'RAYE' / 'Album' / '01 - Escapism.flac'
    assert ls.lyrics_base(str(song), str(lib), str(lyr)) == str(lyr / 'R' / 'RAYE' / 'Album' / '01 - Escapism')
    assert ls.lyrics_base(str(tmp_path / 'other' / 'x.flac'), str(lib), str(lyr)) is None


def test_synced_wins_from_any_source_and_sets_the_extension():
    plain = L(synced=None, embedded='hola')
    synced = L(synced='[00:01.00]hola', embedded='hola')
    assert ls.pick([plain, synced]) == ('[00:01.00]hola\n', '.lrc')
    assert ls.pick([plain, L(synced='', embedded='')]) == ('hola\n', '.txt')
    assert ls.pick([L(synced=None, embedded=None)]) == (None, None)


def test_write_and_has_lyrics(tmp_path):
    base = str(tmp_path / 'A' / 'B' / '01 - x')
    assert not ls.has_lyrics(base)
    ls.write(base, 'texto\n', '.txt')
    assert ls.has_lyrics(base)
    assert open(base + '.txt', encoding='utf-8').read() == 'texto\n'
    assert [f for f in os.listdir(tmp_path / 'A' / 'B')] == ['01 - x.txt']   # no temp left


def test_misses_expire(tmp_path):
    t = [1000.0]
    m = ls.Misses(str(tmp_path), now=lambda: t[0])
    m.add('X')
    m.save()
    again = ls.Misses(str(tmp_path), now=lambda: t[0])
    assert again.recent('X')
    t[0] += ls.MISS_TTL + 1
    assert not again.recent('X')


class _Idx:
    def __init__(self, paths):
        self.paths = paths

    def is_built(self):
        return True

    def find(self, isrc):
        return self.paths.get(isrc)

    def close(self):
        pass


class _Mod:
    def __init__(self, by_id):
        self.by_id, self.calls = by_id, []

    def get_track_lyrics(self, tid):
        self.calls.append(tid)
        return self.by_id.get(tid, L(synced=None, embedded=None))


class _Core:
    def __init__(self, mods):
        self.mods = mods

    def module(self, name):
        return self.mods.get(name)


def test_save_lyrics_only_for_library_songs_missing_them(tmp_path, monkeypatch):
    lib, lyr = tmp_path / 'lib', tmp_path / 'Letras'
    paths = {'A': str(lib / 'X' / 'a.flac'), 'B': str(lib / 'X' / 'b.flac'), 'C': str(lib / 'X' / 'c.flac')}
    monkeypatch.setattr('orpheus.isrc_library_index.IsrcLibraryIndex', lambda *a, **k: _Idx(paths))
    monkeypatch.setattr(abq, 'CONFIG_DIR', str(tmp_path))
    monkeypatch.setattr(abq, 'probe_isrc', lambda core, svc, isrc: None)
    tidal = _Mod({'1': L(synced=None, embedded='plain A'), '3': L(synced='[00:01.00]c', embedded='c')})
    deezer = _Mod({'21': L(synced='[00:02.00]a', embedded='a')})
    core = _Core({'tidal': tidal, 'deezer': deezer})
    ls.write(str(lyr / 'X' / 'b'), 'ya estaba\n', '.lrc')
    union = {'A': {'tidal': ('1', 16, 44.1), 'deezer': ('21', 16, 44.1)},
             'B': {'tidal': ('2', 16, 44.1)},
             'C': {'tidal': ('3', 24, 96.0), 'deezer': ('23', 16, 44.1)},
             'D': {'tidal': ('4', 16, 44.1)}}               # not in the library
    counts = abq.save_lyrics(core, union, {'lyrics_folder': str(lyr)}, str(lib))
    assert open(lyr / 'X' / 'a.lrc', encoding='utf-8').read() == '[00:02.00]a\n'   # Deezer synced beats TIDAL plain
    assert open(lyr / 'X' / 'c.lrc', encoding='utf-8').read() == '[00:01.00]c\n'
    assert '23' not in deezer.calls                         # synced found on TIDAL: Deezer not asked
    assert '2' not in tidal.calls and '4' not in tidal.calls
    assert counts == {'.lrc': 2, '.txt': 0, 'none': 0, 'had': 1}
    assert not (lib / 'X').exists()                          # nothing next to the songs
