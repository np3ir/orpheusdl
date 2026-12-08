"""settings.json in the config volume: read it, and change it atomically
(temp file + fsync + os.replace) keeping the previous version as settings.json.bak."""
import json
import os
import tempfile
import threading
from pathlib import Path

_lock = threading.Lock()


def read(path: Path) -> dict:
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def write_json(path: Path, data: dict, backup: bool = False):
    path = Path(path)
    fd, tmp = tempfile.mkstemp(prefix='.' + path.stem + '-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        if backup and path.exists():
            with open(path, 'rb') as src, open(str(path) + '.bak', 'wb') as dst:
                dst.write(src.read())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def update(path: Path, change):
    """change(settings_dict) edits in place; written back atomically with a backup."""
    with _lock:
        s = read(path)
        change(s)
        write_json(path, s, backup=True)
