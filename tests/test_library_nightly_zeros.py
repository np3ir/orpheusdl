import importlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(HERE)


def load(monkeypatch, tmp_path):
    # on the NAS audio_evidence.py sits next to the script; here it lives in orpheus/
    monkeypatch.syspath_prepend(os.path.join(ROOT_DIR, 'orpheus'))
    monkeypatch.syspath_prepend(os.path.join(ROOT_DIR, 'tools', 'nas_library'))
    sys.modules.pop('library_nightly', None)
    mod = importlib.import_module('library_nightly')
    lib = str(tmp_path / 'Music') + '/'
    monkeypatch.setattr(mod, 'ROOT', lib)
    monkeypatch.setattr(mod, 'RECYCLE', str(tmp_path / 'recycle') + '/')
    monkeypatch.setattr(mod, 'OUT', str(tmp_path / 'out'))
    monkeypatch.setattr(mod, 'DRY', False)
    os.makedirs(mod.OUT)
    return mod, lib


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(data)


def row(path, size, dur):
    return [path, '1', str(size), 'k', 'ISRC', '%.2f' % dur, '2', '16', '44100']


def test_zero_file_is_replaced_by_its_good_numbered_copy(monkeypatch, tmp_path):
    mod, lib = load(monkeypatch, tmp_path)
    alb = lib + 'S/Saudade/(2026) ICARUS/'
    zero, good = alb + '01-01. ICARUS.flac', alb + '01-01. ICARUS (2).flac'
    put(zero, b'\0' * 70_000)
    put(good, b'fLaC' + b'x' * 69_996)
    state = {zero: row(zero, 70_000, 0), good: row(good, 70_000, 226.0)}
    ch = mod.Changes()
    left = mod.repair_zero_files(state, ch, lambda m: None)
    assert left == []
    assert open(zero, 'rb').read().startswith(b'fLaC') and not os.path.exists(good)
    assert os.path.exists(str(tmp_path / 'recycle' / 'S' / 'Saudade' / '(2026) ICARUS' / '01-01. ICARUS.flac'))
    assert list(state) == [zero] and state[zero][5] == '226.00'


def test_zero_file_without_a_good_copy_is_only_reported(monkeypatch, tmp_path):
    mod, lib = load(monkeypatch, tmp_path)
    zero = lib + 'T/Band/(2009) Alb/01-03. Song.flac'
    other = lib + 'T/Band/(2009) Alb/01-03. Song (2).flac'
    put(zero, b'\0' * 1000)
    put(other, b'fLaC' + b'x' * 500)                   # different size: not the same delivery
    state = {zero: row(zero, 1000, 0), other: row(other, 504, 100.0)}
    left = mod.repair_zero_files(state, mod.Changes(), lambda m: None)
    assert left == [zero] and os.path.exists(zero) and os.path.exists(other)
    assert 'Song.flac' in open(os.path.join(mod.OUT, 'archivos_de_ceros.txt'), encoding='utf-8').read()


def test_unreadable_but_not_zero_file_is_left_alone(monkeypatch, tmp_path):
    mod, lib = load(monkeypatch, tmp_path)
    odd = lib + 'A/B/(2000) C/01-01. D.flac'
    put(odd, b'ID3 something else')
    state = {odd: row(odd, 18, 0)}
    assert mod.repair_zero_files(state, mod.Changes(), lambda m: None) == []
    assert os.path.exists(odd)
