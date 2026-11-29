import pytest

md = pytest.importorskip('orpheus.music_downloader')
Downloader = next(v for v in vars(md).values()
                  if isinstance(v, type) and hasattr(v, '_is_permanent_track_error'))


@pytest.mark.parametrize('msg, permanent', [
    ('FLAC only: track omitted; native FLAC unavailable', True),
    ('Error: Track [4377622] not found. This might be region-locked.', True),
    ('Read timed out. (read timeout=10)', False),
])
def test_permanent_track_errors_are_not_retried(msg, permanent):
    assert Downloader._is_permanent_track_error(ValueError(msg)) is permanent
