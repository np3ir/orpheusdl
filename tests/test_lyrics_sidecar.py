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

    def available(self, name):
        return True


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


def test_staged_lyrics_go_to_the_lyrics_folder_never_into_the_library(tmp_path):
    from utils import stage_publish as sp
    stage, lib, lyr = tmp_path / 'stage', tmp_path / 'lib', tmp_path / 'Letras'
    alb = stage / 'R' / 'RAYE' / 'Album'
    alb.mkdir(parents=True)
    (alb / '01 - a.flac').write_bytes(b'audio-a')
    (alb / (sp.LYRICS_PREFIX + '01 - a.lrc')).write_text('[00:01.00]a\n', encoding='utf-8')
    (alb / '02 - b.flac').write_bytes(b'audio-b')
    (alb / (sp.LYRICS_PREFIX + '02 - b.txt')).write_text('b\n', encoding='utf-8')
    st = sp.publish_dir(str(stage), str(lib), log=lambda *a: None, lyrics_root=str(lyr))
    assert st['moved'] == 2 and not st['failed']
    assert sorted(os.listdir(lib / 'R' / 'RAYE' / 'Album')) == ['01 - a.flac', '02 - b.flac']
    assert sorted(os.listdir(lyr / 'R' / 'RAYE' / 'Album')) == ['01 - a.lrc', '02 - b.txt']
    assert not any(p.is_file() for p in stage.rglob('*'))


def test_staged_lyrics_follow_a_renamed_album_folder(tmp_path):
    from utils import stage_publish as sp
    stage, lib, lyr = tmp_path / 'stage', tmp_path / 'lib', tmp_path / 'Letras'
    alb = stage / 'R' / 'Raye' / 'Album'
    alb.mkdir(parents=True)
    (alb / '01 - a.flac').write_bytes(b'audio-a')
    (alb / (sp.LYRICS_PREFIX + '01 - a.lrc')).write_text('[00:01.00]a\n', encoding='utf-8')

    class Resolver:                     # the library already spells the artist "RAYE"
        def resolve(self, key, _songs):
            return ('R', 'RAYE', key[2])
    sp.publish_dir(str(stage), str(lib), log=lambda *a: None, lyrics_root=str(lyr), resolver=Resolver())
    assert (lib / 'R' / 'RAYE' / 'Album' / '01 - a.flac').exists()
    assert (lyr / 'R' / 'RAYE' / 'Album' / '01 - a.lrc').exists()


def test_staged_lyrics_never_reach_the_library_without_lyrics_folder(tmp_path):
    """Also what an older abq (no lyrics_root) does with them: they stay in staging."""
    from utils import stage_publish as sp
    stage, lib = tmp_path / 'stage', tmp_path / 'lib'
    (stage / 'A').mkdir(parents=True)
    (stage / 'A' / 'x.flac').write_bytes(b'x')
    (stage / 'A' / (sp.LYRICS_PREFIX + 'x.lrc')).write_text('l\n', encoding='utf-8')
    sp.publish_dir(str(stage), str(lib), log=lambda *a: None)
    assert os.listdir(lib / 'A') == ['x.flac']


def test_configured_folder_reads_settings(tmp_path):
    assert ls.configured_folder(str(tmp_path)) == ''
    (tmp_path / 'settings.json').write_text(
        '{"global": {"artist_best_quality": {"lyrics_folder": " E:\\\\Letras "}}}', encoding='utf-8')
    assert ls.configured_folder(str(tmp_path)) == 'E:\\Letras'


def test_downloader_saves_lyrics_in_the_folder_or_beside_the_staged_song(tmp_path, monkeypatch):
    from orpheus.music_downloader import Downloader
    lib, lyr = tmp_path / 'lib', tmp_path / 'Letras'
    d = Downloader.__new__(Downloader)
    d.global_settings = {'artist_best_quality': {'lyrics_folder': str(lyr)}}
    d.path = str(lib)
    d._metadata_print = lambda *a, **k: None
    song = lib / 'R' / 'RAYE' / 'Album' / '01 - a.flac'
    monkeypatch.delenv('ORPHEUS_DEDUP_ROOT', raising=False)
    d._save_lyrics_sidecar(str(song), L(synced_lyrics='[00:01.00]a', lyrics='a'))
    assert (lyr / 'R' / 'RAYE' / 'Album' / '01 - a.lrc').read_text(encoding='utf-8') == '[00:01.00]a\n'
    assert not (lib / 'R').exists()                                           # nothing beside the song
    d._save_lyrics_sidecar(str(lib / 'B' / 'b.flac'), L(synced_lyrics=None, lyrics=None))
    assert not (lyr / 'B').exists()                                           # no lyrics, no file

    staged = tmp_path / 'stage' / 'R' / 'RAYE' / 'Album' / '02 - b.flac'
    d.path = str(tmp_path / 'stage')
    monkeypatch.setenv('ORPHEUS_DEDUP_ROOT', str(lib))
    d._save_lyrics_sidecar(str(staged), L(synced_lyrics=None, lyrics='b'))
    from utils.stage_publish import LYRICS_PREFIX
    assert (staged.parent / (LYRICS_PREFIX + '02 - b.txt')).read_text(encoding='utf-8') == 'b\n'  # waits for delivery
