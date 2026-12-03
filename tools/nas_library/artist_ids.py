"""Are two look-alike artist folders the same artist? Asked to the 4 services (TIDAL, Qobuz,
Deezer, Apple Music): the main artist ID of sample ISRCs from each folder.

Services merge homonyms under one ID and split one artist into several IDs, so:
  same artist   = the IDs match on at least 2 services
  different     = no service matches and at least 2 give different IDs
  anything else = left as it is.
Run with OrpheusDL's .venv (it loads the service modules):
  python artist_ids.py <artist_lookalikes.tsv> <approved_out.tsv> <report_out.tsv> <cache.json>
Input rows: folder, bigger folder, ISRCs of folder (comma), ISRCs of bigger folder.
"""
import io, json, os, sys
from collections import defaultdict

ORPHEUS = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
os.chdir(ORPHEUS)
sys.path.insert(0, ORPHEUS)
import artist_best_quality as abq   # noqa: E402

SERVICES = ('deezer', 'qobuz', 'tidal', 'applemusic')


def lookup(core, svc, isrc):
    if svc == 'deezer':
        r = abq._deezer_public(core, f'/track/isrc:{isrc}', f'ISRC {isrc}') or {}
        a = (r.get('artist') or {}).get('id')
        return str(a) if a else None
    if svc == 'qobuz':
        res = abq.call_timeout(lambda: core.session('qobuz').search('track', isrc, limit=3), 15,
                               default=None, label=f'qobuz {isrc}')
        for tr in ((res or {}).get('tracks') or {}).get('items') or []:
            if (tr.get('isrc') or '').upper() == isrc:
                p = (tr.get('performer') or {}).get('id') or ((tr.get('album') or {}).get('artist') or {}).get('id')
                return str(p) if p else None
        return None
    if svc == 'tidal':
        res = abq.call_timeout(lambda: core.session('tidal').get_tracks_by_isrc(isrc), 15,
                               default=None, label=f'tidal {isrc}')
        items = res.get('items') if isinstance(res, dict) else res
        for it in items or []:
            a = (it.get('artist') or {}).get('id') or ((it.get('artists') or [{}])[0]).get('id')
            if a:
                return str(a)
        return None
    s = core.session('applemusic')
    if s is None:
        return None
    for song in s.songs_by_isrc([isrc]).get(isrc) or []:
        rel = ((song.get('relationships') or {}).get('artists') or {}).get('data') or []
        if rel:
            return str(rel[0].get('id'))
    return None


def only_signs_differ(a, b):
    """Names equal once case, spaces and punctuation are ignored (letters and accents
    identical): "Adolescent´s" / "Adolescent's", "IAmSu" / "IamSu!", "NG2" / "NG²"."""
    import unicodedata
    def key(t):
        t = unicodedata.normalize('NFKC', t.split('\\')[-1]).casefold()
        return ''.join(c for c in t if c.isalnum())
    return bool(key(a)) and key(a) == key(b)


def verdict(ids_a, ids_b, name_a='', name_b=''):
    """Same artist needs a majority of the services that answered (2+ matching); a 2-2 tie
    only counts when the names differ in signs alone (Zoë / Zoé, Träin / Train stay apart)."""
    same = [s for s in SERVICES if ids_a[s] & ids_b[s]]
    diff = [s for s in SERVICES if ids_a[s] and ids_b[s] and not ids_a[s] & ids_b[s]]
    if len(same) >= 2 and (len(same) > len(diff) or
                           (len(same) == len(diff) and only_signs_differ(name_a, name_b))):
        v = 'MISMO'
    else:
        v = 'DISTINTO' if not same and len(diff) >= 2 else 'DUDOSO' if same else 'SIN DATOS'
    return v, same, diff


def main(src, approved_out, report_out, cache_path):
    rows = [l.rstrip('\n').split('\t') for l in io.open(src, encoding='utf-8') if l.strip()]
    try:
        cache = json.load(open(cache_path, encoding='utf-8'))
    except (OSError, ValueError):
        cache = {}
    core = abq.Core() if rows else None

    def ids(isrcs):
        got = defaultdict(set)
        for isrc in [x for x in isrcs.split(',') if x]:
            for svc in SERVICES:
                k = f'{svc}:{isrc}'
                if k not in cache:
                    try:
                        cache[k] = lookup(core, svc, isrc)
                    except Exception:
                        cache[k] = None
                if cache[k]:
                    got[svc].add(cache[k])
        return got
    tally = defaultdict(int)
    with io.open(approved_out, 'w', encoding='utf-8') as ok, io.open(report_out, 'w', encoding='utf-8') as rep:
        for r in rows:
            if len(r) < 4:
                continue
            v, same, diff = verdict(ids(r[2]), ids(r[3]), r[0], r[1])
            tally[v] += 1
            rep.write(f'{r[0]}\t{r[1]}\t{v}\tiguales: {",".join(same)}; distintos: {",".join(diff)}\n')
            if v == 'MISMO':
                ok.write(f'{r[0]}\t{r[1]}\n')
    json.dump(cache, open(cache_path, 'w', encoding='utf-8'))
    print('artistas parecidos revisados con los 4 servicios:', dict(tally))


if __name__ == '__main__':
    main(*sys.argv[1:5])
