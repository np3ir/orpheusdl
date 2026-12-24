"""Apple Music: sign-in with the user's own Apple Account, through gamdl 5.

gamdl keeps the login (never the password) in its own file inside the config volume,
where the applemusic module and `gamdl` itself look for it. Apple may ask for a code:
the sign-in then waits in a thread until the page sends it."""
import asyncio
import json
import queue
import tempfile
import threading
from pathlib import Path

ALL_SERVICES = ('qobuz', 'tidal', 'deezer', 'applemusic')
# The same lock as modules/applemusic: gamdl's login file has one user at a time.
LOCK_PATH = Path(tempfile.gettempdir()) / 'orpheus-applemusic-gamdl.lock'


def _enter(auth_path: Path, email: str, password: str, get_code) -> bool:
    """Sign in to Apple; True when the account has Apple Music. Raises when refused."""
    from gamdl.api import AppleMusicApi

    async def enter():
        async with await AppleMusicApi.from_apple_auth(
                auth_path, get_credentials=lambda: (email, password), get_2fa_code=get_code,
                sign_in_again=True) as api:
            return bool(api.active_subscription)
    return asyncio.run(enter())


class _Attempt:
    """One sign-in. `news` gets 'challenge' when Apple wants a code, then the result."""

    def __init__(self, work, code_wait):
        self.news, self._codes, self._wait = queue.Queue(), queue.Queue(), code_wait
        self.wants_code = False
        self.thread = threading.Thread(target=self._run, args=(work,), daemon=True)
        self.thread.start()

    def _run(self, work):
        try:
            result = work(self._code)
        except Exception:      # gamdl's reasons may carry account details: only "error" leaves here
            result = 'error'
        self.wants_code = False
        self.news.put(result)

    def _code(self) -> str:
        self.wants_code = True
        self.news.put('challenge')
        try:
            return self._codes.get(timeout=self._wait)
        except queue.Empty:
            return ''
        finally:
            self.wants_code = False

    def send(self, code: str):
        self._codes.put(code)


class Apple:
    def __init__(self, data_dir: Path, enter=_enter, lock_path: Path = LOCK_PATH,
                 lock_wait: float = 60, code_wait: float = 300):
        config = Path(data_dir) / 'config'
        self.settings_path = config / 'settings.json'
        self.auth_path = config / '.gamdl' / 'apple-auth.json'   # gamdl's default: HOME is /data/config
        self.signed_in = config / 'apple-signed-in'              # gamdl's file exists before Apple accepts
        self._enter, self._lock_path = enter, Path(lock_path)
        self._lock_wait, self._code_wait = lock_wait, code_wait
        self._attempt = None
        self._one = threading.Lock()

    def status(self) -> str:
        """logged_out | logged_in"""
        return 'logged_in' if self.signed_in.exists() and self.auth_path.exists() else 'logged_out'

    def _work(self, email, password, get_code) -> str:
        from filelock import FileLock, Timeout
        try:
            with FileLock(str(self._lock_path), timeout=self._lock_wait):
                self.signed_in.unlink(missing_ok=True)
                if not self._enter(self.auth_path, email, password, get_code):
                    return 'no_subscription'
                self.signed_in.touch()
                return 'ok'
        except Timeout:
            return 'busy'

    def login(self, apple_id: str, password: str) -> str:
        """ok | challenge | busy | no_subscription | error. The password only goes to Apple."""
        email = apple_id.strip()
        with self._one:
            if self._attempt and self._attempt.thread.is_alive():
                self._attempt.send('')           # gives up the one still waiting for its code
                self._attempt.thread.join(30)
            self._attempt = _Attempt(lambda get_code: self._work(email, password, get_code), self._code_wait)
            return self._news()

    def challenge(self, code: str) -> str:
        """ok | challenge (another code needed) | no_subscription | error"""
        with self._one:
            if not self._attempt or not self._attempt.wants_code:
                return 'error'
            self._attempt.send(code.strip())
            return self._news()

    def _news(self) -> str:
        try:
            return self._attempt.news.get(timeout=self._lock_wait + 120)
        except queue.Empty:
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
