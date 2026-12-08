"""Apple Music: the user's own APK -> Wrapper-v2 rootfs, then login / 2FA.

The image holds no Apple software. The user uploads Apple Music for Android
3.6.0-beta-1109 (.apkm); prepare_rootfs.py checks it against Wrapper-v2's pinned
hashes and builds the rootfs in the "apple" volume. The entrypoint starts wrapperd
as soon as that rootfs exists; this module talks to it over 127.0.0.1."""
import json
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

ALL_SERVICES = ('qobuz', 'tidal', 'deezer', 'applemusic')
SESSION_REL = Path('data/data/com.apple.android.music/files')
WRONG_VERSION = ('This Apple Music file is not the supported version. '
                 'Upload Apple Music for Android 3.6.0-beta-1109 (.apkm).')
RESTORE_EVERY = 60  # seconds between automatic session restore attempts


class Apple:
    def __init__(self, data_dir: Path, wrapper_url: str = 'http://127.0.0.1:8080',
                 prepare_cmd=('python3', '/srv/wrapper/tools/prepare_rootfs.py'),
                 worker='/srv/wrapper/bin/apple-music-worker'):
        self.data_dir = Path(data_dir)
        self.apple_dir = self.data_dir / 'apple'
        self.settings_path = self.data_dir / 'config' / 'settings.json'
        self.url = wrapper_url.rstrip('/')
        self.prepare_cmd, self.worker = list(prepare_cmd), worker
        self._challenge_id = None
        self._last_restore = 0.0

    # -- APK --------------------------------------------------------------------
    def install_apk(self, upload: Path) -> tuple[bool, str]:
        """Build <apple>/rootfs from the upload; never leave a half-built rootfs.
        The upload is always deleted. A reinstall keeps the existing Apple session."""
        upload, root = Path(upload), self.apple_dir / 'rootfs'
        tmp, old = self.apple_dir / 'rootfs.tmp', self.apple_dir / 'rootfs.old'
        try:
            shutil.rmtree(tmp, ignore_errors=True)
            self.apple_dir.mkdir(parents=True, exist_ok=True)
            try:
                p = subprocess.run([*self.prepare_cmd, '--apk', str(upload), '--worker', self.worker,
                                    '--output', str(tmp)], stdin=subprocess.DEVNULL,
                                   capture_output=True, text=True, timeout=600)
            except (OSError, subprocess.TimeoutExpired) as e:
                shutil.rmtree(tmp, ignore_errors=True)
                return False, f'Could not prepare Apple Music: {e}'
            if p.returncode != 0:
                shutil.rmtree(tmp, ignore_errors=True)
                out = (p.stdout + p.stderr).strip()
                if 'output must not exist' in out:
                    return False, 'Could not prepare Apple Music: ' + out
                return False, WRONG_VERSION
            if root.exists():
                session = root / SESSION_REL
                if session.is_dir():
                    shutil.rmtree(tmp / SESSION_REL, ignore_errors=True)
                    shutil.copytree(session, tmp / SESSION_REL)
                shutil.rmtree(old, ignore_errors=True)
                root.rename(old)
            tmp.rename(root)
            shutil.rmtree(old, ignore_errors=True)
            return True, 'Apple Music is ready.'
        finally:
            upload.unlink(missing_ok=True)

    # -- wrapper HTTP -----------------------------------------------------------
    def _call(self, method, path, body=None, timeout=15):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={'Content-Type': 'application/json'} if data else {})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, json.loads(r.read() or b'{}')
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b'{}')
            except ValueError:
                return e.code, {}

    def status(self) -> str:
        """absent | starting | logged_out | logged_in | error"""
        if not (self.apple_dir / 'rootfs').is_dir():
            return 'absent'
        try:
            code, s = self._call('GET', '/session', timeout=5)
        except (OSError, ValueError):
            return 'starting'
        if code != 200:
            return 'error'
        if s.get('state') == 'authenticated':
            return 'logged_in'
        # wrapperd starts logged out even with a saved session: restore it (rate-limited)
        if time.monotonic() - self._last_restore >= RESTORE_EVERY:
            self._last_restore = time.monotonic()
            try:
                code, s = self._call('POST', '/session/restore', timeout=60)
                if code == 200:
                    return 'logged_in'
            except (OSError, ValueError):
                return 'starting'
        return 'logged_out'

    def login(self, apple_id: str, password: str) -> str:
        """ok | challenge | error. The password goes only to the local wrapper."""
        try:
            code, r = self._call('POST', '/session/login',
                                 {'username': apple_id.strip(), 'password': password}, timeout=90)
        except (OSError, ValueError):
            return 'error'
        if code == 202 and r.get('status') == 'challenge':
            self._challenge_id = r.get('challenge_id')
            return 'challenge'
        return 'ok' if code == 200 else 'error'

    def challenge(self, code: str) -> str:
        """ok | challenge (another code needed) | error"""
        if not self._challenge_id:
            return 'error'
        try:
            status, r = self._call('POST', '/session/challenge',
                                   {'challenge_id': self._challenge_id, 'code': code.strip()}, timeout=90)
        except (OSError, ValueError):
            return 'error'
        if status == 202 and r.get('status') == 'challenge':
            self._challenge_id = r.get('challenge_id')
            return 'challenge'
        if status == 200:
            self._challenge_id = None
            return 'ok'
        return 'error'

    # -- downloads --------------------------------------------------------------
    def services(self) -> str | None:
        """--services for abq: None (settings order) when Apple works, else the
        other services so downloads go on without Apple."""
        if self.status() == 'logged_in':
            return None
        try:
            with open(self.settings_path, encoding='utf-8') as f:
                cfg = (json.load(f).get('global') or {}).get('artist_best_quality') or {}
        except (OSError, ValueError):
            cfg = {}
        order = [s for s in (cfg.get('prefer_order') or ALL_SERVICES) if s in ALL_SERVICES]
        order += [s for s in ALL_SERVICES if s not in order]
        off = {str(s).strip().lower() for s in (cfg.get('disabled_services') or [])}
        return ','.join(s for s in order if s != 'applemusic' and s not in off)
