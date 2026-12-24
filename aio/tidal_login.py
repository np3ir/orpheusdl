"""TIDAL sign-in without a terminal, with the TIDAL module's own TV (device code) flow.

The module signs in as a guest when it has no saved session and has no command to
log in, so this helper runs TidalTvSession.auth() (prints the link.tidal.com link and
waits until the user signs in) and saves the session where the module reads it
(loginstorage.bin, module "tidal", custom setting "sessions", key "TV"). On its next
start the module derives its mobile sessions from that TV session's refresh token.

usage: python -m aio.tidal_login <config dir>     (run with /app on sys.path)"""
import json
import sys
from pathlib import Path

DEFAULT_TV_TOKEN = '4N3n6Q1x95LL5K7p'
DEFAULT_TV_SECRET = 'oKOXfJW371cX6xaZ0PyhgGNBdNLlBZd4AKKYougMjik='


def save_tv_session(config_dir: Path, storage: dict):
    from utils.models import TemporarySettingsController
    TemporarySettingsController('tidal', str(Path(config_dir) / 'loginstorage.bin')).set('sessions', {'TV': storage})


def main(config_dir: str) -> int:
    from modules.tidal.tidal_api import TidalTvSession
    try:
        with open(Path(config_dir) / 'settings.json', encoding='utf-8') as f:
            tidal = json.load(f).get('modules', {}).get('tidal', {})
    except (OSError, ValueError):
        tidal = {}
    session = TidalTvSession(tidal.get('tv_atmos_token') or DEFAULT_TV_TOKEN,
                             tidal.get('tv_atmos_secret') or DEFAULT_TV_SECRET)
    session.auth()            # prints "Opening https://link.tidal.com/XXXX ..." then polls
    save_tv_session(Path(config_dir), session.get_storage())
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))
