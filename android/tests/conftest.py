"""Shared helpers. OrpheusDL caches settings and modules per process, so every test
that loads it runs its code in a fresh interpreter. No test touches the network."""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'app/src/main/python'
ZIP = ROOT / 'app/src/main/assets/orpheus.zip'
FIXTURES = ROOT / 'tests/fixtures'
sys.path.insert(0, str(SOURCE))

os.environ.setdefault('ALAC2FLAC', str(ROOT / 'native/alac2flac/target/release/alac2flac.dll'))  # native/build_alac2flac.sh pc

TRACK = 'https://open.qobuz.com/track/52151405'

PRELUDE = '''
import json, os, shutil, socket, sys
from pathlib import Path
sys.path.insert(0, {source!r})
_connect = socket.socket.connect
def _no_network(s, address, *a):
    if address[0] == '127.0.0.1': return _connect(s, address)  # asyncio talks to itself on Windows
    raise AssertionError('network used')
socket.socket.connect = _no_network
import bridge
from bridge import service
HOME, FIXTURES = {home!r}, Path({fixtures!r})
root = bridge.prepare({zip!r}, HOME)
def sign_in_fake():
    service('qobuz').module().session.auth_token = 'fake'
def show(value): print('RESULT ' + json.dumps(value))
'''


def run(home, code, zip_path=ZIP):
    prelude = PRELUDE.format(source=str(SOURCE), home=str(home), fixtures=str(FIXTURES),
                             track=TRACK, zip=str(zip_path))
    done = subprocess.run([sys.executable, '-c', prelude + code], capture_output=True, text=True,
                          encoding='utf-8', env={**os.environ, 'PYTHONUTF8': '1'},
                          stdin=subprocess.DEVNULL, timeout=60)
    lines = [l for l in done.stdout.splitlines() if l.startswith('RESULT ')]
    assert done.returncode == 0 and lines, done.stdout + done.stderr
    return json.loads(lines[-1][7:])
