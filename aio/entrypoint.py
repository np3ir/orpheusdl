"""Container entrypoint: seeds settings.json, then becomes the web app."""
import os
import shutil
import sys
from pathlib import Path


def seed_settings(seed: Path, config_dir: Path):
    config_dir.mkdir(parents=True, exist_ok=True)
    target = config_dir / 'settings.json'
    if not target.exists() and seed.exists():
        shutil.copyfile(seed, target)


def main():
    data = Path(os.environ.get('AIO_DATA', '/data'))
    seed_settings(Path('/app/settings.seed.json'), data / 'config')
    os.chdir('/app')
    os.execv(sys.executable, [sys.executable, '-m', 'uvicorn', '--factory', 'aio.app:app_from_env',
                              '--host', '0.0.0.0', '--port', os.environ.get('AIO_PORT_INTERNAL', '8765'),
                              '--no-access-log'])


if __name__ == '__main__':
    main()
