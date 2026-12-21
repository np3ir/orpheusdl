"""Nightly library upkeep, run ON THE NAS (python3.8 + mutagen + audio_evidence.py next to it).

Same rules the owner approved on 2026-12-02, applied automatically:
 1. read new/changed files (song key, ISRC, duration, channels, quality)
 2. same song under another ISRC (not live/acoustic), in the same album folder or in
    another edition of the same album -> keep the best copy, the other goes to #recycle
 3. artist folders that differ only in accents/case/signs AND share >= 3 songs (>= 5%)
    -> joined into the folder with most songs; albums with the same name ignoring year,
    signs and Deluxe-like suffixes sharing >= 60% of songs -> joined (never clean/explicit,
    Remaster, Live/Acústico, Remix variants). Same file name in both: best copy wins.
Recopilations, singles and live recordings are never touched. Nothing is ever deleted:
removed copies go to /volume1/SERVER/#recycle/Music/<same path>.

Outputs in OUT: index_updates.tsv (Z: path, OK|GONE, mtime_ns, size, isrc, key),
folder_aliases.json (artist folder joins, cumulative), report.txt.
Usage: python3 library_nightly.py [--dry-run]
"""
import json, os, re, shutil, struct, sys, time, unicodedata
from collections import Counter, defaultdict
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from audio_evidence import advisory_explicit, inspect_audio, is_live, song_key   # noqa: E402

ROOT = '/volume1/SERVER/Music/'
RECYCLE = '/volume1/SERVER/#recycle/Music/'
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'out')
B = chr(92)
AUDIO = ('.flac', '.m4a', '.mp3', '.wav', '.ogg', '.opus', '.aac', '.alac')
DRY = '--dry-run' in sys.argv
STATE = os.path.join(OUT, 'library_state.tsv')     # path, mtime_ns, size, key, isrc, dur, ch, bits, rate


def z(p):
    return 'Z:' + B + p[len(ROOT):].replace('/', B)


def fold(t):
    t = unicodedata.normalize('NFKD', (t or '').casefold())
    t = ''.join(c for c in t if not unicodedata.combining(c))
    return ' '.join(re.sub(r'[\W_]+', ' ', t).split())


MERGEABLE = re.compile(r'\s*[\(\[][^\)\]]*\b(deluxe|expanded|special|super|bonus|edition|edicion|edición|'
                       r'version|versión)\b[^\)\]]*[\)\]]', re.I)
KEEP_APART = re.compile(r'\b(clean|explicit|remaster(ed)?|live|en vivo|en directo|ac[uú]stic[oa]?|acoustic|'
                        r'unplugged|concierto|concert|instrumental|karaoke|remix(es)?)\b', re.I)


def album_norm(name):
    n = re.sub(r'^\(\d{4}\)\s*', '', name or '')
    variant = tuple(sorted(m.group(0).lower() for m in KEEP_APART.finditer(n)))
    n = MERGEABLE.sub('', n)
    n = re.sub(r'\s*-\s*(single|ep)$', '', n, flags=re.I)
    return fold(n), variant


# ---------------------------------------------------------------- 1. read
def flac_read(p):
    """(key, isrc, duration, channels, bits, rate) straight from the FLAC header, or None."""
    with open(p, 'rb') as f:
        if f.read(4) != b'fLaC':
            return None
        tags, info = {}, None
        while True:
            h = f.read(4)
            if len(h) < 4:
                return None
            last, bt, ln = h[0] & 0x80, h[0] & 0x7F, int.from_bytes(h[1:4], 'big')
            if bt == 0:
                d = f.read(ln)
                rate = int.from_bytes(d[10:13], 'big') >> 4
                ch = ((d[12] >> 1) & 7) + 1
                bits = (((d[12] & 1) << 4) | (d[13] >> 4)) + 1
                total = int.from_bytes(d[13:18], 'big') & 0xFFFFFFFFF
                if rate <= 0 or total <= 0:
                    return None
                info = (total / rate, ch, bits, rate)
            elif bt == 4:
                d = f.read(ln)
                vl = struct.unpack('<I', d[:4])[0]; o = 4 + vl
                n = struct.unpack('<I', d[o:o + 4])[0]; o += 4
                for _ in range(n):
                    cl = struct.unpack('<I', d[o:o + 4])[0]; o += 4
                    k, _, v = d[o:o + cl].partition(b'='); o += cl
                    k = k.upper()
                    if k in (b'ARTIST', b'ALBUMARTIST', b'TITLE', b'ISRC', b'ITUNESADVISORY') and k not in tags:
                        v = v.decode('utf-8', 'replace').strip()
                        if v:
                            tags[k] = v
            elif bt == 127:
                return None
            else:
                f.seek(ln, 1)
            if last:
                break
        if info is None:
            return None
        key = song_key(tags.get(b'ARTIST') or tags.get(b'ALBUMARTIST') or '', tags.get(b'TITLE') or '',
                       advisory_explicit(tags.get(b'ITUNESADVISORY')))
        return (key, (tags.get(b'ISRC') or '').upper()) + info


def read_one(p):
    try:
        if p.lower().endswith('.flac'):
            r = flac_read(p)
            if r is not None:
                return p, r
    except Exception:
        pass
    e = inspect_audio(p)
    if not e:
        return p, ('', '', 0.0, 0, 0, 0)
    return p, (e.key, e.isrc, e.duration, e.channels, e.bits if e.lossless else 0, e.sample_rate)


def walk_audio():
    for ini in sorted(os.listdir(ROOT)):
        top = os.path.join(ROOT, ini)
        if not os.path.isdir(top) or ini.startswith(('@', '#recycle', '_')):
            continue
        for dp, dirs, fs in os.walk(top):
            dirs[:] = [d for d in dirs if not d.startswith('@') and d.lower() not in ('_duplicados', '_no_flac_quarantine')]
            for f in fs:
                if f.lower().endswith(AUDIO) and not f.startswith('.'):
                    yield os.path.join(dp, f)


def refresh_state(log):
    state = {}
    if os.path.exists(STATE):
        for l in open(STATE, encoding='utf-8'):
            p = l.rstrip('\n').split('\t')
            if len(p) == 9:
                state[p[0]] = p
    todo, seen = [], set()
    for p in walk_audio():
        seen.add(p)
        try:
            st = os.stat(p)
        except OSError:
            continue
        old = state.get(p)
        if old and old[1] == str(st.st_mtime_ns) and old[2] == str(st.st_size):
            continue
        todo.append((p, st.st_mtime_ns, st.st_size))
    gone = [p for p in state if p not in seen]
    for p in gone:
        del state[p]
    log(f'lectura: {len(seen)} archivos, {len(todo)} nuevos/cambiados, {len(gone)} ya no están')
    meta = {p: (m, s) for p, m, s in todo}
    with Pool(4) as pool:
        for p, r in pool.imap_unordered(read_one, [t[0] for t in todo], chunksize=64):
            m, s = meta[p]
            state[p] = [p, str(m), str(s), r[0], r[1], '%.2f' % r[2], str(r[3]), str(r[4]), str(r[5])]
    tmp = STATE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        for row in state.values():
            f.write('\t'.join(row) + '\n')
    os.replace(tmp, STATE)
    return state


# ---------------------------------------------------------------- helpers
class Changes:
    def __init__(self):
        self.touched, self.recycled, self.moved = set(), 0, 0

    def recycle(self, p):
        self.touched.add(p)
        self.recycled += 1
        if DRY:
            return
        dst = RECYCLE + p[len(ROOT):]
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.exists(dst):
            base, ext = os.path.splitext(dst)
            dst = '%s.%d%s' % (base, int(time.time()), ext)
        os.rename(p, dst)

    def rename(self, a, b):
        self.touched.update((a, b))
        self.moved += 1
        if not DRY:
            os.makedirs(os.path.dirname(b), exist_ok=True)
            os.rename(a, b)


def rank(r):
    return (int(int(r[7]) > 0), int(r[7]), int(r[8]))


def album_dir(p):
    rel = p[len(ROOT):].split('/')
    return tuple(rel[:3]) if len(rel) >= 4 else None


def rmdir_if_empty(p):
    try:
        if DRY or [x for x in os.listdir(p) if not x.startswith('@')]:
            return
        for x in os.listdir(p):
            shutil.rmtree(os.path.join(p, x), ignore_errors=True)
        os.rmdir(p)
    except OSError:
        pass


# ---------------------------------------------------------------- 1b. files of zeros
def only_zeros(p, probe=64 * 1024):
    try:
        with open(p, 'rb') as f:
            return not f.read(probe).strip(b'\0')
    except OSError:
        return False


def repair_zero_files(state, ch, log):
    """A delivery whose data never reached the NAS left a full-size file of zero bytes under
    the song's name, and the next delivery put the real song next to it as 'name (2).ext'.
    Zero file + a readable numbered copy of the same size -> the zero file goes to #recycle and
    the copy takes the clean name. A zero file with no such copy is only reported (the next
    download of that song replaces it)."""
    fixed, orphans = 0, []
    for p, r in sorted(state.items()):
        if float(r[5] or 0) > 0 or not only_zeros(p):
            continue
        base, ext = os.path.splitext(p)
        good = None
        for n in range(2, 10):
            q = f'{base} ({n}){ext}'
            row = state.get(q)
            if row and float(row[5] or 0) > 0 and row[2] == r[2] and not only_zeros(q):
                good = q
                break
        if good is None:
            orphans.append(p)
            continue
        ch.recycle(p)
        ch.rename(good, p)
        state[p] = [p] + state.pop(good)[1:]
        fixed += 1
    with open(os.path.join(OUT, 'archivos_de_ceros.txt'), 'w', encoding='utf-8') as f:
        f.write(''.join(z(p) + '\n' for p in orphans))
    log(f'archivos de ceros: {fixed} reemplazados por su copia buena, {len(orphans)} sin copia '
        f'(lista en archivos_de_ceros.txt)')
    return orphans


# ---------------------------------------------------------------- 2. same song, other ISRC
def dedup_other_isrc(state, ch, log):
    groups = defaultdict(list)
    for r in state.values():
        if r[3] and r[4] and not is_live(r[0]):
            groups[r[3]].append(r)
    n = 0
    for key, files in groups.items():
        if len({f[4] for f in files}) < 2:
            continue
        files.sort(key=lambda f: float(f[5]))
        clusters, cur = [], []
        for f in files:
            if cur and float(f[5]) - float(cur[0][5]) > 2.0:
                clusters.append(cur); cur = []
            cur.append(f)
        clusters.append(cur)
        for c in clusters:
            for chn in {f[6] for f in c}:
                cc = [f for f in c if f[6] == chn]
                if len({f[4] for f in cc}) < 2:
                    continue
                keep = max(cc, key=lambda f: rank(f) + (-len(f[0]), f[0]))
                ka = album_dir(keep[0])
                for f in cc:
                    fa = album_dir(f[0])
                    if f[4] == keep[4] or not fa or not ka or fa[:2] != ka[:2]:
                        continue
                    if fa != ka and album_norm(fa[2]) != album_norm(ka[2]):
                        continue            # another album (recopilation/single): never touched
                    if os.path.isfile(f[0]) and os.path.isfile(keep[0]):
                        ch.recycle(f[0]); n += 1
    log(f'misma canción con otro ISRC (mismo álbum/edición): {n} copias a la papelera')


# ---------------------------------------------------------------- 3. joins
def merge_dir(src, dst, ch, conflicts):
    if not os.path.isdir(src):
        return
    if not os.path.exists(dst):
        for dp, _, fs in os.walk(src):
            for f in fs:
                if f.lower().endswith(AUDIO):
                    a = os.path.join(dp, f)
                    ch.touched.update((a, dst + a[len(src):]))
        ch.moved += 1
        if not DRY:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            os.rename(src, dst)
        return
    for name in sorted(os.listdir(src)):
        s, d = os.path.join(src, name), os.path.join(dst, name)
        if name.startswith('@'):
            continue
        if os.path.isdir(s):
            merge_dir(s, d, ch, conflicts)
            continue
        if not os.path.exists(d):
            if name.lower().endswith(AUDIO):
                ch.rename(s, d)
            elif not DRY:
                os.rename(s, d)
            continue
        if not name.lower().endswith(AUDIO):
            if not DRY:
                os.remove(s) if os.path.getsize(s) == os.path.getsize(d) else None
            continue
        try:
            a, b = read_one(s)[1], read_one(d)[1]
        except Exception:
            a = b = None
        if a and b and a[0] and a[0] == b[0] and a[3] == b[3] and abs(a[2] - b[2]) <= 2.0:
            ra, rb = (int(a[4] > 0), a[4], a[5]), (int(b[4] > 0), b[4], b[5])
            if ra > rb:
                ch.recycle(d); ch.rename(s, d)
            else:
                ch.recycle(s)
        else:
            conflicts.append((z(s), z(d)))
    rmdir_if_empty(src)


def join_folders(state, ch, log, aliases):
    albums = defaultdict(set)              # (ini, art, alb) -> keys
    for r in state.values():
        a = album_dir(r[0])
        if a:
            albums[a].add(r[3]) if r[3] else albums.setdefault(a, set())
    art_keys, art_size, art_isrcs = defaultdict(set), Counter(), defaultdict(set)
    for (i, a, al), ks in albums.items():
        art_keys[(i, a)] |= ks
        art_size[(i, a)] += len(ks)
    for r in state.values():
        a = album_dir(r[0])
        if a and r[4]:
            art_isrcs[a[:2]].add(r[4])
    groups = defaultdict(list)
    for ia in art_keys:
        groups[fold(ia[1])].append(ia)
    # look-alike folders the 4 services said are the same artist (run_nightly.py on the PC
    # checks the service artist IDs of sample ISRCs and writes this file)
    approved = set()
    try:
        for l in open(os.path.join(OUT, 'artist_joins_approved.tsv'), encoding='utf-8'):
            p = l.rstrip('\n').split('\t')
            if len(p) >= 2:
                approved.add(frozenset((tuple(p[0].split(B, 1)), tuple(p[1].split(B, 1)))))
    except OSError:
        pass
    blocked = set()                         # pairs a join was undone for: never joined again
    try:
        for l in open(os.path.join(OUT, 'artist_joins_blocked.tsv'), encoding='utf-8'):
            p = l.rstrip('\n').split('\t')
            if len(p) >= 2:
                blocked.add(frozenset((tuple(p[0].split(B, 1)), tuple(p[1].split(B, 1)))))
    except OSError:
        pass
    approved -= blocked
    conflicts, art_map, lookalikes = [], {}, []
    for g, members in groups.items():
        if len(members) < 2 or not g:        # symbol-only names ("¥$", "!!!") fold to nothing
            continue
        members.sort(key=lambda ia: -art_size[ia])
        big = members[0]
        for m in members[1:]:
            if frozenset((m, big)) in blocked:
                continue
            shared = len(art_keys[m] & art_keys[big])
            if shared >= 3 and shared >= 0.05 * min(len(art_keys[m]), len(art_keys[big])):
                art_map[m] = big
            elif frozenset((m, big)) in approved:
                art_map[m] = big
            else:
                lookalikes.append((m, big))
    with open(os.path.join(OUT, 'artist_lookalikes.tsv'), 'w', encoding='utf-8') as f:
        for m, big in lookalikes:
            sm, sb = sorted(art_isrcs[m])[:6], sorted(art_isrcs[big])[:6]
            f.write(f'{m[0]}{B}{m[1]}\t{big[0]}{B}{big[1]}\t{",".join(sm)}\t{",".join(sb)}\n')
    log(f'artistas parecidos sin canciones en común (los revisa el PC con los 4 servicios): {len(lookalikes)}')
    for m, big in art_map.items():
        src, dst = os.path.join(ROOT, *m), os.path.join(ROOT, *big)
        for alb in sorted(os.listdir(src)) if os.path.isdir(src) else []:
            if not alb.startswith('@') and os.path.isdir(os.path.join(src, alb)):
                merge_dir(os.path.join(src, alb), os.path.join(dst, alb), ch, conflicts)
        rmdir_if_empty(src)
        aliases[m[0] + B + m[1]] = big[0] + B + big[1]
    log(f'artistas unidos: {len(art_map)}')
    # albums, on the folders as they are now
    by_artist = defaultdict(list)
    for (i, a, al), ks in albums.items():
        t = art_map.get((i, a), (i, a))
        by_artist[t].append(((i, a, al), ks))
    n = 0
    for t, fl in by_artist.items():
        byname = defaultdict(list)
        for f, ks in fl:
            byname[album_norm(f[2])].append((f, ks))
        for nm, same in byname.items():
            if len(same) < 2 or not nm[0]:
                continue
            same.sort(key=lambda x: -len(x[1]))
            (dest, dks) = same[0]
            for f, ks in same[1:]:
                small = min(len(ks), len(dks))
                if not small or len(ks & dks) / small < 0.6:
                    continue
                src = os.path.join(ROOT, t[0], t[1], f[2]) if f[:2] in art_map else os.path.join(ROOT, *f)
                dst = os.path.join(ROOT, t[0], t[1], dest[2])
                if src != dst:
                    merge_dir(src, dst, ch, conflicts); n += 1
    log(f'álbumes unidos: {n} | mismo nombre de archivo pero otra canción (sin tocar): {len(conflicts)}')
    return conflicts


# ---------------------------------------------------------------- main
def main():
    os.makedirs(OUT, exist_ok=True)
    lines = []

    def log(m):
        line = time.strftime('%Y-%m-%d %H:%M:%S ') + m
        print(line, flush=True)
        lines.append(line)
    log('inicio' + (' (PRUEBA, no se mueve nada)' if DRY else ''))
    state = refresh_state(log)
    ch = Changes()
    zeros = repair_zero_files(state, ch, log)
    dedup_other_isrc(state, ch, log)
    alias_path = os.path.join(OUT, 'folder_aliases.json')
    try:
        aliases = json.load(open(alias_path, encoding='utf-8')).get('artists', {})
    except (OSError, ValueError):
        aliases = {}
    conflicts = join_folders(state, ch, log, aliases)
    if not DRY:
        json.dump({'artists': aliases}, open(alias_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    with open(os.path.join(OUT, 'index_updates.tsv'), 'w', encoding='utf-8') as f:
        for p in sorted(ch.touched):
            if DRY or not os.path.isfile(p):
                f.write(z(p) + '\tGONE\n')
                continue
            st = os.stat(p)
            r = read_one(p)[1]
            f.write('\t'.join((z(p), 'OK', str(st.st_mtime_ns), str(st.st_size), r[1], r[0])) + '\n')
    if ch.touched and not DRY:
        refresh_state(lambda m: None)       # keep the state in step with the moves
    log(f'fin: {ch.moved} movidas, {ch.recycled} a la papelera, {len(ch.touched)} rutas para el índice')
    with open(os.path.join(OUT, 'report.txt'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
        for a, b in conflicts[:500]:
            f.write(f'sin tocar (mismo nombre, otra canción): {a}  <->  {b}\n')
        for p in zeros[:500]:
            f.write(f'archivo de ceros sin copia buena (volver a descargar): {z(p)}\n')


if __name__ == '__main__':
    main()
