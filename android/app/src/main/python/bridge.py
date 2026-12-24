"""The only door between the Android app and OrpheusDL.

OrpheusDL keeps its settings next to its own code and looks for modules in the
working directory, so it is unpacked into the app's private folder and runs there.
"""
import importlib
import json
import os
import re
import shutil
import sys
import threading
import zipfile

_CODE = ('orpheus', 'utils', 'modules')
_downloads = None
_session = None
_lock = threading.Lock()
expired = set()  # services that asked for a new sign-in


class NotReady(Exception):
    """A service cannot be used now. `why` is 'network', 'busy' or 'auth'."""
    def __init__(self, why, service=''):
        super().__init__(why)
        self.why, self.service = why, service


def prepare(zip_path, home):
    """Unpack OrpheusDL (only when the packaged version changed) and set it up."""
    global _downloads
    root = os.path.join(home, 'orpheus')
    version_file = os.path.join(root, 'VERSION')
    with zipfile.ZipFile(zip_path) as package:
        version = package.read('VERSION')
        installed = None
        if os.path.exists(version_file):
            with open(version_file, 'rb') as f:
                installed = f.read()
        if installed != version:
            for name in _CODE:  # config/ holds the sign-in: never removed
                shutil.rmtree(os.path.join(root, name), ignore_errors=True)
            package.extractall(root, [n for n in package.namelist() if n != 'VERSION'])
            with open(version_file, 'wb') as f:  # last, so a cut extraction is repeated
                f.write(version)
    _downloads = os.path.join(home, 'downloads')
    os.makedirs(_downloads, exist_ok=True)
    os.chdir(root)
    os.environ['ORPHEUS_GUI'] = '1'  # there is no keyboard to answer the modules' questions
    if root not in sys.path:
        sys.path.insert(0, root)
    _write_settings(os.path.join(root, 'config', 'settings.json'))
    return root


def downloads():
    """Where OrpheusDL leaves a song until it is moved to Music."""
    return _downloads


def _write_settings(path):
    settings = {}
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            settings = json.load(f)
    sections = settings.setdefault('global', {})
    sections.setdefault('general', {}).update(
        download_path=_downloads, download_quality='lossless', concurrent_downloads=1,
        progress_bar=False, stage_network_downloads=False)
    # With flac_only on, the modules always ask for Hi-Res. The worker rejects
    # anything that is not FLAC.
    sections.setdefault('codecs', {})['flac_only'] = False
    sections.setdefault('playlist', {})['save_m3u'] = False  # songs are moved to Music one by one
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.new', 'w', encoding='utf-8') as f:
        json.dump(settings, f, indent=4)
    os.replace(path + '.new', path)


def orpheus():
    global _session
    with _lock:  # the screen and the download worker may both get here first
        if _session is None:
            from orpheus.core import Orpheus
            _keep_sign_ins()
            _session = Orpheus()
        return _session


def _keep_sign_ins():
    """At its start OrpheusDL drops what a module stored unless a note says which settings it was made with. Deezer's
    session is stored by the app, without that note. Any note will do: only the names it knows are compared."""
    from utils.atomic_io import session_transaction
    path = os.path.join('config', 'loginstorage.bin')
    if os.path.exists(path):
        with session_transaction(path) as stored:
            for module in (stored.get('modules') or {}).values():
                for session in module['sessions'].values():
                    if session.get('custom_data') and not session.get('hashes'):
                        session['hashes'] = {'orpheus-apk': ''}


def service(name):
    """service_<name>.py: what differs from one music service to another."""
    return importlib.import_module(f'service_{name}')


def load(name):
    """The OrpheusDL module of a service."""
    from utils.utils import r_session
    session = orpheus()
    give_up_soon(r_session)
    return session.load_module(name)


def sign_in(name, *how):
    """'' when signed in, or the reason why not."""
    problem = service(name).sign_in(*how)
    if not problem:
        expired.discard(name)
    return problem


def unload(name):
    orpheus().loaded_modules.pop(name, None)


def stored(name, key):
    """What a service keeps of its sign-in, without loading its module or touching the network."""
    from utils.utils import read_temporary_setting
    return read_temporary_setting(orpheus().session_storage_location, name, 'custom_data', key)


def store(name, key, value):
    from utils.utils import set_temporary_setting
    set_temporary_setting(orpheus().session_storage_location, name, 'custom_data', key, value)


def give_up_soon(http):
    """OrpheusDL insists for minutes on a dead connection; the queue already waits for the network."""
    from requests.packages.urllib3.util.retry import Retry
    for adapter in http.adapters.values():
        adapter.max_retries = Retry(total=2, backoff_factor=0.4, status_forcelist=[429, 500, 502, 503, 504])


def hide_addresses(text):
    """Download addresses are signed, whole or without the host: hide what follows the question mark."""
    return re.sub(r'\?\S+', '?…', str(text))


def both(es, en):
    """A message for the owner. The app shows one half; Language.kt has the same function."""
    return f'{es}\x1f{en}'


def silence():
    """OrpheusDL prints signed addresses, and Android would keep them in its log."""
    sys.stdout = sys.stderr = open(os.devnull, 'w', encoding='utf-8')


def extract_link(text):
    match = re.search(r'https?://[^\s<>"]+', text)
    if not match:
        raise ValueError(both('No hay ningún enlace en el texto', 'There is no link in the text'))
    return match.group(0)


def error_kind(error):
    """The class and HTTP code of an error, without its text."""
    response = getattr(error, 'response', None)
    code = getattr(response, 'status_code', None)
    if code is None:
        match = re.search(r'"code":\s*(\d+)', str(error))
        code = match.group(1) if match else None
    return type(error).__name__ + (f' {code}' if code else '')
