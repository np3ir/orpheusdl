import os
import sys
import time
from pathlib import Path

import pytest

from aio.jobs import JobQueue

FAKE = [sys.executable, str(Path(__file__).with_name('fake_abq.py'))]


def wait(cond, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    raise AssertionError('timed out')


@pytest.fixture
def env(tmp_path, monkeypatch):
    log = tmp_path / 'calls.log'
    monkeypatch.setenv('FAKE_ABQ_LOG', str(log))
    calls = []
    q = JobQueue(FAKE, music_dir=tmp_path / 'music', log_dir=tmp_path / 'logs',
                 stage_dir=tmp_path / 'staging', config_dir=tmp_path / 'config',
                 recover=lambda *a, **k: calls.append(a))
    yield q, log, calls, tmp_path
    q.close()


def test_one_job_runs_and_reports_summary(env):
    q, log, _, _ = env
    jid = q.submit('https://tidal.com/album/1', 'best')
    wait(lambda: q.get(jid).state == 'done')
    job = q.get(jid)
    assert 'To download: 3' in job.summary and 'already in library: 2' in job.summary
    args = log.read_text(encoding='utf-8').splitlines()[0].split()
    assert args[1:] == ['https://tidal.com/album/1', '-q', 'best', '--stage-dir', str(q.stage_dir)]


def test_second_job_waits_for_the_first(env):
    q, log, _, _ = env
    a = q.submit('https://tidal.com/album/1?sleep=0.6', 'best')
    b = q.submit('https://qobuz.com/album/2', 'best')
    wait(lambda: q.get(a).state == 'running')
    assert q.get(b).state == 'queued'
    wait(lambda: q.get(b).state == 'done')
    lines = log.read_text(encoding='utf-8').splitlines()
    assert [l.split()[0] for l in lines] == ['start', 'end', 'start', 'end']


def test_failed_run_keeps_last_lines(env):
    q, _, _, _ = env
    jid = q.submit('https://deezer.com/album/3?exit=1', 'best')
    wait(lambda: q.get(jid).state == 'failed')
    assert 'Qobuz login failed' in q.get(jid).summary


def test_progress_shows_latest_line(env):
    q, _, _, _ = env
    jid = q.submit('https://tidal.com/album/1?sleep=0.5', 'best')
    wait(lambda: 'To download' in q.get(jid).progress)


@pytest.mark.parametrize('url', ['file:///etc/passwd', 'tidal.com/album/1', '-o/tmp', '', 'https://'])
def test_non_http_url_is_refused(env, url):
    q, _, _, _ = env
    with pytest.raises(ValueError):
        q.submit(url, 'best')


def test_unknown_quality_is_refused(env):
    q, _, _, _ = env
    with pytest.raises(ValueError):
        q.submit('https://tidal.com/album/1', '--no-dedup')


def test_list_returns_jobs_newest_last(env):
    q, _, _, _ = env
    a = q.submit('https://tidal.com/album/1', 'best')
    b = q.submit('https://tidal.com/album/2', 'best')
    assert [j.id for j in q.list()] == [a, b]


def test_restart_recovers_staging_leftovers_once(tmp_path, monkeypatch):
    # Review Focus 4: the container restarted mid-download; a dead run left files in staging.
    monkeypatch.setenv('FAKE_ABQ_LOG', str(tmp_path / 'calls.log'))
    run = tmp_path / 'staging' / 'run-1'
    (run / 'A' / 'Album').mkdir(parents=True)
    (run / 'A' / 'Album' / '01.flac').write_bytes(b'x')
    (run / 'run.pid').write_text('1')  # PID 1 is alive in a fresh container (init): must not block recovery
    calls = []
    q = JobQueue(FAKE, music_dir=tmp_path / 'music', log_dir=tmp_path / 'logs',
                 stage_dir=tmp_path / 'staging', config_dir=tmp_path / 'config',
                 recover=lambda *a, **k: calls.append(a))
    try:
        wait(lambda: len(calls) == 1)
        assert calls[0][:3] == (str(tmp_path / 'staging'), str(tmp_path / 'music'), str(tmp_path / 'config'))
        assert not (run / 'run.pid').exists()
        jid = q.submit('https://tidal.com/album/1', 'best')
        wait(lambda: q.get(jid).state == 'done')
        assert len(calls) == 1
    finally:
        q.close()


def test_library_index_is_prepared_before_first_download(tmp_path, monkeypatch):
    monkeypatch.setenv('FAKE_ABQ_LOG', str(tmp_path / 'calls.log'))
    marker = tmp_path / 'index_built'
    prep = [sys.executable, '-c', f'import time,pathlib; time.sleep(0.5); pathlib.Path(r"{marker}").write_text("1")']
    q = JobQueue(FAKE, music_dir=tmp_path / 'music', log_dir=tmp_path / 'logs',
                 stage_dir=tmp_path / 'staging', config_dir=tmp_path / 'config',
                 recover=lambda *a, **k: None, prepare_cmd=prep)
    try:
        jid = q.submit('https://tidal.com/album/1', 'best')
        wait(lambda: q.preparing)
        assert q.get(jid).state == 'queued'
        wait(lambda: q.get(jid).state == 'done')
        assert marker.exists() and not q.preparing
    finally:
        q.close()


def test_run_log_is_written(env):
    q, _, _, tmp = env
    jid = q.submit('https://tidal.com/album/1', 'best')
    wait(lambda: q.get(jid).state == 'done')
    assert 'track 3 ok' in (tmp / 'logs' / f'{jid}.log').read_text(encoding='utf-8')


def test_cancel_a_waiting_job_never_runs_it(env):
    q, log, _, _ = env
    a = q.submit('https://tidal.com/album/1?sleep=0.6', 'best')
    b = q.submit('https://tidal.com/album/2', 'best')
    assert q.cancel(b) and q.get(b).state == 'cancelled'
    wait(lambda: q.get(a).state == 'done')
    assert 'album/2' not in log.read_text(encoding='utf-8')


def test_cancel_the_running_job_and_the_next_one_starts(env):
    q, _, _, _ = env
    a = q.submit('https://tidal.com/album/1?sleep=30', 'best')
    b = q.submit('https://tidal.com/album/2', 'best')
    wait(lambda: 'To download' in q.get(a).progress)
    assert q.cancel(a)
    wait(lambda: q.get(a).state == 'cancelled')
    wait(lambda: q.get(b).state == 'done')


def test_cancel_a_finished_or_unknown_job_does_nothing(env):
    q, _, _, _ = env
    a = q.submit('https://tidal.com/album/1', 'best')
    wait(lambda: q.get(a).state == 'done')
    assert not q.cancel(a) and not q.cancel('nope') and q.get(a).state == 'done'


ABQ_LIKE = '''
import subprocess, sys, pathlib
p = subprocess.Popen([sys.executable, '-c', "import time; print('song 1', flush=True); time.sleep(60)"], stdout=subprocess.PIPE, text=True)
pathlib.Path(sys.argv[1]).write_text(str(p.pid))
try:
    for line in p.stdout: print(line, flush=True)
except KeyboardInterrupt: pass
finally: print('\\u2714 delivered', flush=True)
'''


@pytest.mark.skipif(os.name != 'posix', reason='the aio runs on Linux')
def test_cancel_stops_the_downloader_too_and_lets_abq_deliver(tmp_path):
    pid = tmp_path / 'pid'
    q = JobQueue([sys.executable, '-c', ABQ_LIKE, str(pid)], music_dir=tmp_path / 'music', log_dir=tmp_path / 'logs',
                 stage_dir=tmp_path / 'staging', config_dir=tmp_path / 'config', recover=lambda *a, **k: None)
    try:
        a = q.submit('https://tidal.com/album/1', 'best')
        wait(lambda: q.get(a).progress == 'song 1')
        q.cancel(a)
        wait(lambda: q.get(a).state == 'cancelled')
        assert 'delivered' in q.get(a).summary

        def gone():
            try:
                return Path(f'/proc/{pid.read_text()}/stat').read_text().split()[2] == 'Z'
            except OSError:
                return True
        wait(gone)
    finally:
        q.close()
