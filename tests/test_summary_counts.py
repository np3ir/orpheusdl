"""The end-of-run summary must not say "NO ERRORS" when a track failed.

A single track that fails (download error, 404, unavailable) is written to
error.txt; the summary has to count it too, exactly once.
"""

import os
import sys

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from orpheus.music_downloader import Downloader  # noqa: E402
from utils.models import DownloadTypeEnum  # noqa: E402


class _Printer:
    def oprint(self, *a, **k):
        pass


def _downloader():
    dl = object.__new__(Downloader)
    dl.print = lambda *a, **k: None
    dl.oprinter = _Printer()
    dl.set_indent_number = lambda n: None
    dl.use_ansi_colors = False
    dl.service_name = 'applemusic'
    dl.download_mode = DownloadTypeEnum.track
    dl.total_download_time = 0
    dl.track_download_count = 0
    dl.track_skipped_count = 0
    dl.track_not_streamable_count = 0
    dl.track_download_failed_count = 0
    dl.albums_with_failed_tracks = []
    dl.tracks_not_streamable = []
    dl.logged = []
    dl._log_track_download_error = lambda **k: dl.logged.append(k['reason'])
    return dl


def test_failed_single_track_is_counted_in_the_summary(capsys):
    dl = _downloader()
    dl._ensure_can_download_or_abort = lambda *a, **k: False

    assert dl.download_track('1624945512', verbose=False) is None
    capsys.readouterr()
    dl.print_download_summary()
    out = capsys.readouterr().out

    assert len(dl.logged) == 1
    assert 'NO ERRORS' not in out
    assert '1 tracks failed' in out


def test_not_streamable_reason_counts_as_not_streamable_once(capsys):
    dl = _downloader()
    dl._ensure_can_download_or_abort = lambda *a, **k: False
    dl._count_track_failure('Track 7 is not streamable', None)
    dl.print_download_summary()
    out = capsys.readouterr().out

    assert dl.track_not_streamable_count == 1
    assert dl.track_download_failed_count == 0
    assert '1 tracks not streamable' in out
