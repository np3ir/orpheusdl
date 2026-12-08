"""Container entrypoint: seeds settings.json, runs the web app always and Wrapper-v2
whenever the user's Apple rootfs exists (restarted at most 3 times a minute).
`init: true` (tini) is PID 1 and reaps orphans; this process supervises its two children."""
import os
import shutil
import signal
import subprocess
import sys
import time
from collections import deque
from pathlib import Path

MAX_WRAPPER_STARTS = 3   # per minute


def seed_settings(seed: Path, config_dir: Path):
    config_dir.mkdir(parents=True, exist_ok=True)
    target = config_dir / 'settings.json'
    if not target.exists() and seed.exists():
        shutil.copyfile(seed, target)


class Supervisor:
    def __init__(self, web_cmd, wrapper_cmd, rootfs: Path, log_dir: Path, wrapper_env=None, cwd=None):
        self.wrapper_cmd, self.rootfs = list(wrapper_cmd), Path(rootfs)
        self.log_dir, self.wrapper_env, self.cwd = Path(log_dir), wrapper_env, cwd
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.wrapper = None
        self.wrapper_starts = 0
        self._recent = deque()
        self.web = subprocess.Popen(list(web_cmd), cwd=cwd)

    def tick(self) -> bool:
        """One supervision step. False when the web app has exited."""
        if self.web.poll() is not None:
            return False
        if self.rootfs.is_dir() and (self.wrapper is None or self.wrapper.poll() is not None):
            now = time.monotonic()
            while self._recent and now - self._recent[0] > 60:
                self._recent.popleft()
            if len(self._recent) < MAX_WRAPPER_STARTS:
                self._recent.append(now)
                self.wrapper_starts += 1
                log = open(self.log_dir / 'wrapperd.log', 'a', encoding='utf-8')
                env = dict(os.environ, **(self.wrapper_env or {}))
                self.wrapper = subprocess.Popen(self.wrapper_cmd, stdout=log, stderr=subprocess.STDOUT,
                                                stdin=subprocess.DEVNULL, env=env, cwd=self.cwd)
                log.close()
        return True

    def stop(self):
        for p in (self.wrapper, self.web):
            if p is not None and p.poll() is None:
                p.terminate()
        for p in (self.wrapper, self.web):
            if p is not None:
                try:
                    p.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    p.kill()


def main():
    data = Path(os.environ.get('AIO_DATA', '/data'))
    seed_settings(Path('/app/settings.seed.json'), data / 'config')
    port = os.environ.get('AIO_PORT_INTERNAL', '8765')
    web = [sys.executable, '-m', 'uvicorn', '--factory', 'aio.app:app_from_env',
           '--host', '0.0.0.0', '--port', port, '--no-access-log']
    rootfs = data / 'apple' / 'rootfs'
    sup = Supervisor(web, ['/usr/local/bin/wrapperd'], rootfs, data / 'config' / 'logs', cwd='/app',
                     wrapper_env={'WRAPPER_ROOTFS': str(rootfs),
                                  'WRAPPER_LAUNCHER': '/usr/local/bin/worker-launch',
                                  'WRAPPER_HOST': '127.0.0.1', 'WRAPPER_PORT': '8080'})
    stopping = []
    signal.signal(signal.SIGTERM, lambda *a: stopping.append(1))
    signal.signal(signal.SIGINT, lambda *a: stopping.append(1))
    try:
        while not stopping and sup.tick():
            time.sleep(2)
    finally:
        sup.stop()
    sys.exit(0 if stopping else 1)


if __name__ == '__main__':
    main()
