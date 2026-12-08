import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from aio.app import create_app  # noqa: E402


@pytest.fixture
def dirs(tmp_path):
    data, music = tmp_path / 'data', tmp_path / 'music'
    (data / 'config').mkdir(parents=True)
    (data / 'apple').mkdir()
    music.mkdir()
    return data, music


@pytest.fixture
def client(dirs):
    data, music = dirs
    app = create_app(data_dir=data, music_dir=music, abq_cmd=[sys.executable, '-c', 'pass'], recover=lambda *a, **k: None)
    with TestClient(app, base_url='http://localhost:8765') as c:
        yield c
