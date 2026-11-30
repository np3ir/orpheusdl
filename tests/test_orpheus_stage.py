"""orpheus.py stages network-drive downloads like abq: local folder, then a verified
delivery to the library after each album. abq (ORPHEUS_NO_STAGE) is left alone."""
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import pytest

from utils import stage_publish as sp


@pytest.fixture(scope='module')
def cli():
    spec = importlib.util.spec_from_file_location('orpheus_cli', os.path.join(ROOT, 'orpheus.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SETTINGS = {'global': {'general': {'stage_network_downloads': True}}}


def test_local_destination_is_not_staged(cli, tmp_path, monkeypatch):
    monkeypatch.delenv('ORPHEUS_NO_STAGE', raising=False)
    assert cli._start_stage(SETTINGS, str(tmp_path)) is None


def test_network_destination_is_staged_and_delivered(cli, tmp_path, monkeypatch):
    library, staging = tmp_path / 'lib', tmp_path / 'stage'
    library.mkdir()
    monkeypatch.delenv('ORPHEUS_NO_STAGE', raising=False)
    monkeypatch.setattr(sp, 'resolve_stage_dir', lambda *a, **k: str(staging))
    monkeypatch.setattr(sp.Stage, '_default_index', lambda self: None)
    stage = cli._start_stage(SETTINGS, str(library))
    assert stage is not None and os.environ['ORPHEUS_DEDUP_ROOT'] == str(library)
    album = os.path.join(stage.run_dir, 'M', 'Music Room 29', '(2026) Navidad')
    os.makedirs(album)
    with open(os.path.join(album, '01. Feliz Navidad.flac'), 'wb') as f:
        f.write(b'fLaC' + b'x' * 100)
    with open(os.path.join(album, '.orpheus-partial.flac'), 'wb') as f:
        f.write(b'half')                      # a download in progress is never delivered
    cli._deliver_stage(stage)
    assert (library / 'M' / 'Music Room 29' / '(2026) Navidad' / '01. Feliz Navidad.flac').exists()
    assert not (library / 'M' / 'Music Room 29' / '(2026) Navidad' / '.orpheus-partial.flac').exists()
    os.remove(os.path.join(album, '.orpheus-partial.flac'))
    cli._finish_stage(stage)
    assert 'ORPHEUS_DEDUP_ROOT' not in os.environ
    assert not os.path.exists(stage.run_dir)


def test_abq_runs_are_not_staged_again(cli, tmp_path, monkeypatch):
    monkeypatch.setenv('ORPHEUS_NO_STAGE', '1')
    seen = {}

    def fake_resolve(settings, out_path, no_stage=False, *a, **k):
        seen['no_stage'] = no_stage
        return None
    monkeypatch.setattr(sp, 'resolve_stage_dir', fake_resolve)
    assert cli._start_stage(SETTINGS, str(tmp_path)) is None
    assert seen['no_stage'] is True


def test_album_hook_runs_after_each_album(monkeypatch):
    from orpheus import core

    class Stop(Exception):
        pass

    class FakeDownloader:
        def download_album(self, album_id, **k):
            return 1

        def __setattr__(self, name, value):
            if name == 'full_settings':
                raise Stop  # the hook is installed by now; skip the rest of the run
            object.__setattr__(self, name, value)

    made = {}

    def make(*a, **k):
        made['d'] = FakeDownloader()
        return made['d']
    monkeypatch.setattr(core, 'Downloader', make)
    calls = []

    class Session:
        settings = {}
        module_controls = {}

        def get_merged_global_settings(self):
            return {}

    with pytest.raises(Stop):
        core.orpheus_core_download(Session(), {}, {}, '', 'x', on_album_done=lambda: calls.append(1))
    assert made['d'].download_album('a') == 1
    assert made['d'].download_album('b') == 1
    assert calls == [1, 1]
