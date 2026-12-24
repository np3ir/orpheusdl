"""Stand-in for `orpheus` (orpheus.py) and aio.tidal_login in account tests. Mode from $FAKE_ORPHEUS:
ok | fail | tidal (prints the TIDAL link like aio.tidal_login, waits for $FAKE_ORPHEUS_GO file)."""
import os, sys, time
mode = os.environ.get('FAKE_ORPHEUS', 'ok')
if mode == 'ok':
    print('Searching... Please wait.\n1. Some Song - Artist'); sys.exit(0)
if mode == 'fail':
    print('Searching... Please wait.\nError: Qobuz: invalid username or password'); sys.exit(1)
print('Opening https://link.tidal.com/ABCDE, log in or sign up to TIDAL.', flush=True)
print('Checking link ', end='', flush=True)
while not os.path.exists(os.environ['FAKE_ORPHEUS_GO']):
    time.sleep(0.05)
sys.exit(0 if open(os.environ['FAKE_ORPHEUS_GO']).read() == 'ok' else 1)
