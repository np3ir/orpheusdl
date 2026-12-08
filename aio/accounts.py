"""The user's own TIDAL / Qobuz / Deezer / Spotify accounts.

Credentials live only in the user's settings.json (config volume). Writes touch one
module section, keep settings.json.bak and are atomic. Passwords never leave this
module: the API only sees "ok" / "missing" / "error"."""
import json
import re
import subprocess
import sys
import threading
from pathlib import Path

from . import settingsfile

SERVICES = ('tidal', 'qobuz', 'deezer', 'spotify')
_LINK = re.compile(r'https://link\.tidal\.com/([A-Z0-9]+)')


class Accounts:
    def __init__(self, data_dir: Path, orpheus_cmd: list[str], tidal_cmd=None):
        self.config_dir = Path(data_dir) / 'config'
        self.tidal_cmd = list(tidal_cmd or [sys.executable, '-m', 'aio.tidal_login', str(self.config_dir)])
        self.settings_path = self.config_dir / 'settings.json'
        self.checks_path = self.config_dir / 'aio_checks.json'
        self.orpheus_cmd = list(orpheus_cmd)
        self._tidal = None   # running TIDAL login process

    # -- settings ---------------------------------------------------------------
    def _read(self) -> dict:
        return settingsfile.read(self.settings_path)

    def _update(self, module: str, **values):
        settingsfile.update(self.settings_path,
                            lambda s: s.setdefault('modules', {}).setdefault(module, {}).update(values))
        self._forget_check(module)

    def save_qobuz(self, username: str, password: str):
        # a new login must not reuse the previous account's token
        self._update('qobuz', username=username.strip(), password=password, user_id='', auth_token='')

    def save_deezer(self, email: str = '', password: str = '', arl: str = ''):
        arl = arl.strip()
        self._update('deezer', email=email.strip(), password=password, arl=arl,
                     use_arl='true' if arl else 'false')

    def save_spotify(self, username: str = '', client_id: str = '', client_secret: str = ''):
        self._update('spotify', username=username.strip(), client_id=client_id.strip(),
                     client_secret=client_secret.strip())

    # -- status -----------------------------------------------------------------
    def _checks(self) -> dict:
        try:
            with open(self.checks_path, encoding='utf-8') as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _forget_check(self, service: str):
        checks = self._checks()
        if checks.pop(service, None) is not None:
            settingsfile.write_json(self.checks_path, checks)

    def _tidal_logged_in(self) -> bool:
        try:
            from utils.utils import read_temporary_setting
            sessions = read_temporary_setting(str(self.config_dir / 'loginstorage.bin'), 'tidal',
                                              'custom_data', 'sessions') or {}
        except Exception:
            return False
        return any(k != 'GUEST' for k in sessions)

    def status(self) -> dict:
        try:
            m = self._read().get('modules', {})
        except (OSError, ValueError):
            m = {}
        q, d, sp = m.get('qobuz', {}), m.get('deezer', {}), m.get('spotify', {})
        have = {
            'tidal': self._tidal_logged_in(),
            'qobuz': bool(q.get('username') and q.get('password')) or bool(q.get('user_id') and q.get('auth_token')),
            'deezer': bool(d.get('arl')) or bool(d.get('email') and d.get('password')),
            'spotify': bool(sp.get('username') or (sp.get('client_id') and sp.get('client_secret'))),
        }
        checks = self._checks()
        out = {}
        for s in SERVICES:
            if not have[s]:
                out[s] = 'missing'
            elif checks.get(s, {}).get('ok') is False:
                out[s] = 'error'
            else:
                out[s] = 'ok'
        return out

    # -- live checks ------------------------------------------------------------
    def check(self, service: str) -> tuple[bool, str]:
        """Load the module and search once: that logs in with the saved account."""
        if service not in SERVICES:
            raise ValueError('unknown service')
        try:
            p = subprocess.run([*self.orpheus_cmd, '-ni', 'search', service, 'track', 'test'],
                               stdin=subprocess.DEVNULL, capture_output=True, text=True,
                               encoding='utf-8', errors='replace', timeout=120)
            lines = [l.strip() for l in (p.stdout + p.stderr).splitlines() if l.strip()]
            ok = p.returncode == 0 and not any(l.startswith(('Error', 'Traceback')) for l in lines)
            message = lines[-1] if lines else ''
        except (OSError, subprocess.TimeoutExpired) as e:
            ok, message = False, str(e)
        checks = self._checks()
        checks[service] = {'ok': ok, 'message': message[:300]}
        settingsfile.write_json(self.checks_path, checks)
        return ok, message

    # -- TIDAL device login -----------------------------------------------------
    def tidal_start(self) -> dict:
        """Start TIDAL's TV login (aio.tidal_login) and return its link + code."""
        if self._tidal and self._tidal.poll() is None:
            self._tidal.kill()
        p = subprocess.Popen(self.tidal_cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace')
        self._tidal = p
        for line in p.stdout:
            m = _LINK.search(line)
            if m:
                # keep draining its output so the helper never blocks on a full pipe
                threading.Thread(target=lambda: [None for _ in iter(lambda: p.stdout.read(4096), '')],
                                 daemon=True).start()
                return {'url': m.group(0), 'code': m.group(1)}
        p.wait()
        raise RuntimeError('TIDAL did not give a login link')

    def tidal_poll(self) -> str:
        p = self._tidal
        if p is None:
            return 'error'
        code = p.poll()
        if code is None:
            return 'pending'
        if code == 0:
            self._forget_check('tidal')
            return 'ok'
        return 'error'
