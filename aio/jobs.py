"""Download queue: one `abq` run at a time, progress read from its output."""
import os
import subprocess
import threading
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

QUALITIES = {'best', 'max', 'hires', '24', 'hifi', 'lossless', '16'}
RESULT_MARKS = ('To download:', '✔', '⚠', '•', 'Done.')


@dataclass
class Job:
    id: str
    url: str
    quality: str
    state: str = 'queued'          # queued | running | done | failed
    progress: str = ''
    summary: str = ''
    _tail: deque = field(default_factory=lambda: deque(maxlen=12), repr=False)


def check_url(url: str) -> str:
    url = (url or '').strip()
    parts = urlsplit(url)
    if parts.scheme not in ('http', 'https') or not parts.netloc or any(c.isspace() for c in url):
        raise ValueError('not an http(s) link')
    return url


def _default_recover(staging_dir, final_root, config_dir, **kw):
    from utils.stage_publish import recover_leftovers
    return recover_leftovers(staging_dir, final_root, config_dir, **kw)


class JobQueue:
    def __init__(self, abq_cmd, music_dir, log_dir, stage_dir, config_dir,
                 recover=_default_recover, prepare_cmd=None, services=None):
        self.abq_cmd = list(abq_cmd)
        self.music_dir, self.log_dir = Path(music_dir), Path(log_dir)
        self.stage_dir, self.config_dir = Path(stage_dir), Path(config_dir)
        self.services = services          # callable -> comma list or None (Task 5)
        self.preparing = False
        self._jobs: dict[str, Job] = {}
        self._pending: deque[str] = deque()
        self._cv = threading.Condition()
        self._closed = False
        self._proc = None
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self._thread = threading.Thread(target=self._worker, args=(recover, prepare_cmd), daemon=True)
        self._thread.start()

    # -- public ---------------------------------------------------------------
    def submit(self, url: str, quality: str) -> str:
        url = check_url(url)
        if quality not in QUALITIES:
            raise ValueError('unknown quality')
        job = Job(uuid.uuid4().hex[:12], url, quality)
        with self._cv:
            self._jobs[job.id] = job
            self._pending.append(job.id)
            self._cv.notify()
        return job.id

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def list(self) -> list[Job]:
        return list(self._jobs.values())

    def close(self):
        with self._cv:
            self._closed = True
            self._cv.notify()
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
        self._thread.join(timeout=10)

    # -- worker ---------------------------------------------------------------
    def _worker(self, recover, prepare_cmd):
        self._recover(recover)
        if prepare_cmd:
            self.preparing = True
            try:
                with open(self.log_dir / 'prepare.log', 'w', encoding='utf-8') as out:
                    subprocess.run(prepare_cmd, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
            finally:
                self.preparing = False
        while True:
            with self._cv:
                while not self._pending and not self._closed:
                    self._cv.wait()
                if self._closed:
                    return
                job = self._jobs[self._pending.popleft()]
            self._run(job)

    def _recover(self, recover):
        """This queue is the only user of stage_dir and nothing runs yet, so every
        run left there is dead: drop stale run.pid files (after a container restart
        their PIDs can belong to new processes) and deliver what they left."""
        if self.stage_dir.is_dir():
            for pid in self.stage_dir.glob('*/run.pid'):
                pid.unlink(missing_ok=True)
        try:
            recover(str(self.stage_dir), str(self.music_dir), str(self.config_dir),
                    log=lambda *a, **k: None)
        except Exception as e:  # never block the queue on recovery
            with open(self.log_dir / 'recover.log', 'a', encoding='utf-8') as f:
                f.write(f'recover failed: {e}\n')

    def _run(self, job: Job):
        cmd = [*self.abq_cmd, job.url, '-q', job.quality, '--stage-dir', str(self.stage_dir)]
        services = self.services() if self.services else None
        if services:
            cmd += ['--services', services]
        job.state = 'running'
        env = dict(os.environ, PYTHONUNBUFFERED='1', PYTHONIOENCODING='utf-8')
        try:
            with open(self.log_dir / f'{job.id}.log', 'w', encoding='utf-8') as log:
                self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                              stdin=subprocess.DEVNULL, text=True, encoding='utf-8',
                                              errors='replace', env=env)
                results = []
                for line in self._proc.stdout:
                    log.write(line)
                    line = line.strip()
                    if not line:
                        continue
                    job.progress = line
                    job._tail.append(line)
                    if line.startswith(RESULT_MARKS):
                        results.append(line)
                code = self._proc.wait()
        except OSError as e:
            job.state, job.summary = 'failed', f'could not start abq: {e}'
            return
        if code == 0:
            job.state, job.summary = 'done', '\n'.join(results)
        else:
            job.state = 'failed'
            job.summary = '\n'.join(dict.fromkeys([*results[:1], *job._tail]))
