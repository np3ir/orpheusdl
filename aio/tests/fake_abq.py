"""Stand-in for `abq` in tests: prints lines like the real one.
Behaviour comes from the URL: ...?exit=N, ...?sleep=S; every call is appended to $FAKE_ABQ_LOG."""
import os, sys, time
from urllib.parse import urlsplit, parse_qs

args = sys.argv[1:]
url = args[0]
q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
with open(os.environ['FAKE_ABQ_LOG'], 'a', encoding='utf-8') as f:
    f.write(f'start {" ".join(args)}\n')
print('Reading tidal album ...', flush=True)
print('To download: 3   |   already in library: 2   |   no FLAC source: 0', flush=True)
time.sleep(float(q.get('sleep', 0)))
for line in ('track 1 ok', 'track 2 ok', 'boom: Qobuz login failed' if q.get('exit', '0') != '0' else 'track 3 ok'):
    print(line, flush=True)
if q.get('exit', '0') == '0':
    print('\nDone.', flush=True)
with open(os.environ['FAKE_ABQ_LOG'], 'a', encoding='utf-8') as f:
    f.write('end\n')
sys.exit(int(q.get('exit', 0)))
