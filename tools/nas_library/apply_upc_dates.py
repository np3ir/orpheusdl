"""One date per album (UPC), applied to the whole library on the NAS.

For every album folder '(YYYY) Name' whose UPC has an agreed date (earliest of the four
services, P-year only when none has a date):
  1. the folder is renamed to the agreed year; if that name already exists and holds the
     same UPC, the two are merged (same rules as the nightly: duplicates to #recycle);
     a same-named folder with another UPC is left alone;
  2. folders of the same artist with the same UPC are merged into the biggest one;
  3. the date tag of every song in a changed folder is set to the agreed year
     (FLAC/OGG DATE = year, M4A day = full date, MP3 TDRC = year + TDAT).
Writes out/undo_fechas.tsv (every rename/merge/tag change) and out/index_updates_fechas.tsv
(same format as the nightly's index_updates.tsv, applied to the abq/tidmon indexes by the PC).
usage: PYTHONPATH=~/biblioteca python3 apply_upc_dates.py albums.tsv db1 [db2...] [--dry-run] [--limit N]
"""
import os, re, sys, sqlite3, time
from collections import defaultdict

import library_nightly as ln
from mutagen import File as MFile
from mutagen.id3 import ID3, TDRC, TDAT

ROOT, DRY, AUDIO = ln.ROOT, ln.DRY, ln.AUDIO
YR = re.compile(r'^\((\d{4})\) ')
args = [a for a in sys.argv[1:] if not a.startswith('--')]
LIMIT = int(sys.argv[sys.argv.index('--limit') + 1]) if '--limit' in sys.argv else 0
if LIMIT:
    args = [a for a in args if a != str(LIMIT)]
ALBUMS, DBS = args[0], args[1:]
OUT = ln.OUT
undo = open(os.path.join(OUT, 'undo_fechas_prueba.tsv' if DRY else 'undo_fechas.tsv'), 'a', encoding='utf-8')


def log(m):
    print(time.strftime('%H:%M:%S ') + m, flush=True)


def note(*cols):
    undo.write('\t'.join(cols) + '\n')


# ---------------------------------------------------------------- agreed dates
best, pyear = {}, {}
for db in DBS:
    for u, svc, day, p in sqlite3.connect(db).execute('SELECT upc, svc, day, p FROM d'):
        if day and (u not in best or day < best[u]):
            best[u] = day
        if p and 1900 <= p <= 2026:
            pyear[u] = min(p, pyear.get(u, 9999))


def agreed(u):
    """(year, full day or None) for a UPC without leading zeros."""
    if u in best:
        return best[u][:4], best[u]
    if u in pyear:
        return str(pyear[u]), None
    return None, None


# ---------------------------------------------------------------- tags
def audio_files(d):
    for dp, _, fs in os.walk(d):
        for f in sorted(fs):
            if f.lower().endswith(AUDIO) and not f.startswith('.'):
                yield os.path.join(dp, f)


def norm(v):
    return (str(v[0] if isinstance(v, list) and v else v or '')).strip().lstrip('0')


def upc_of(p):
    try:
        f = MFile(p)
        if f is None or f.tags is None:
            return ''
        t = f.tags
        for k in ('barcode', 'upc', 'BARCODE', 'UPC'):
            if k in t:
                return norm(t[k])
        for k in ('----:com.apple.iTunes:BARCODE', '----:com.apple.iTunes:UPC'):
            if k in t:
                v = t[k][0]
                return norm(bytes(v).decode('utf-8', 'replace'))
        for k in ('TXXX:BARCODE', 'TXXX:UPC'):
            if k in t:
                return norm(t[k].text)
    except Exception:
        pass
    return ''


def folder_upc(d):
    for p in audio_files(d):
        u = upc_of(p)
        if u:
            return u
    return ''


def set_date(p, year, day):
    """Set the date tag to the agreed year; returns the old value when it changed."""
    low = p.lower()
    if low.endswith('.mp3'):
        t = ID3(p)
        old = str(t['TDRC'].text[0]) if 'TDRC' in t else ''
        if old[:4] == year:
            return None
        if not DRY:
            t.setall('TDRC', [TDRC(encoding=3, text=year)])
            if day:
                t.setall('TDAT', [TDAT(encoding=3, text=day[8:10] + day[5:7])])
            t.save(p)
        return old or '-'
    f = MFile(p)
    if f is None or f.tags is None:
        return None
    if low.endswith(('.m4a', '.mp4', '.alac', '.aac')):
        old = str((f.tags.get('\xa9day') or [''])[0])
        if old[:4] == year:
            return None
        if not DRY:
            f.tags['\xa9day'] = [day or year]
            f.save()
        return old or '-'
    if low.endswith(('.flac', '.ogg', '.opus')):
        old = str((f.tags.get('date') or [''])[0])
        if old[:4] == year:
            return None
        if not DRY:
            f.tags['date'] = [year]
            f.save()
        return old or '-'
    return None


# ---------------------------------------------------------------- main
def main():
    ch = ln.Changes()
    st = defaultdict(int)
    rows = []
    for line in open(ALBUMS, encoding='utf-8', errors='replace'):
        c = line.rstrip('\n').split('\t')
        if len(c) >= 10 and c[7].lstrip('0'):
            rows.append(c)
    log(f'{len(rows)} carpetas con UPC en la lista; fechas para {len(best)} UPC (+{len(pyear)} con año ℗)')

    final = {}                      # (ini, art, upc) -> set of folders after step 1
    to_tag = {}                     # folder -> (year, day)
    done = 0
    for c in rows:
        ini, art, alb, upc, tagdate = c[0], c[1], c[2], c[7].lstrip('0'), c[8]
        y, day = agreed(upc)
        m = YR.match(alb)
        if not y or not m:
            continue
        src = os.path.join(ROOT, ini, art, alb)
        need_rename, need_tag = m.group(1) != y, tagdate[:4] != y
        if not (need_rename or need_tag):
            final.setdefault((ini, art, upc), set()).add(src)
            continue
        if not os.path.isdir(src):
            st['ya no existe (la unió el proceso nocturno)'] += 1
            continue
        if LIMIT and done >= LIMIT:
            break
        if folder_upc(src) != upc:
            st['UPC de la carpeta no coincide: sin tocar'] += 1
            continue
        target = src
        if need_rename:
            dst = os.path.join(ROOT, ini, art, f'({y}) ' + alb[m.end():])
            if os.path.isdir(dst):
                if folder_upc(dst) != upc:
                    st['nombre nuevo ocupado por otro álbum: sin tocar'] += 1
                    continue
                conflicts = []
                ln.merge_dir(src, dst, ch, conflicts)
                note('MERGE', src, dst)
                st['unidas con la carpeta del año correcto'] += 1
                st['canciones en conflicto (sin tocar)'] += len(conflicts)
            else:
                ln.merge_dir(src, dst, ch, [])
                note('RENAME', src, dst)
                st['renombradas'] += 1
            target = dst if not DRY else src
        final.setdefault((ini, art, upc), set()).add(dst if need_rename else src)
        to_tag[target] = (y, day)
        done += 1
        if done % 1000 == 0:
            log(f'{done} carpetas procesadas')

    # step 2: same artist, same UPC, different folder names
    for (ini, art, upc), dirs in final.items():
        dirs = sorted(d for d in dirs if os.path.isdir(d))
        if len(dirs) < 2 or (LIMIT and done >= LIMIT):
            continue
        if any(folder_upc(d) != upc for d in dirs):
            st['mismo UPC en la lista pero no en las etiquetas: sin tocar'] += 1
            continue
        keep = max(dirs, key=lambda d: (sum(1 for _ in audio_files(d)), -len(d)))
        for d in dirs:
            if d != keep:
                conflicts = []
                ln.merge_dir(d, keep, ch, conflicts)
                note('MERGE', d, keep)
                st['unidas por mismo UPC y artista'] += 1
                st['canciones en conflicto (sin tocar)'] += len(conflicts)
        y, day = agreed(upc)
        to_tag[keep] = (y, day)
        done += 1

    # step 3: date tags
    tagged = 0
    for d, (y, day) in to_tag.items():
        if not os.path.isdir(d):
            continue
        for p in audio_files(d):
            try:
                old = set_date(p, y, day)
            except Exception as e:
                st['etiquetas que no se pudieron escribir'] += 1
                log(f'etiqueta falló: {ln.z(p)}: {e}')
                continue
            if old is not None:
                note('TAG', p, old, y)
                ch.touched.add(p)
                tagged += 1
    st['canciones con la fecha corregida'] = tagged

    with open(os.path.join(OUT, 'index_updates_fechas.tsv'), 'w', encoding='utf-8') as f:
        for p in sorted(ch.touched):
            if DRY or not os.path.isfile(p):
                f.write(ln.z(p) + '\tGONE\n')
                continue
            s = os.stat(p)
            r = ln.read_one(p)[1]
            f.write('\t'.join((ln.z(p), 'OK', str(s.st_mtime_ns), str(s.st_size), r[1], r[0])) + '\n')
    for k, v in st.items():
        log(f'{k}: {v}')
    log(f'fin{" (PRUEBA, nada cambiado)" if DRY else ""}: {ch.moved} movidas, {ch.recycled} a la papelera, '
        f'{len(ch.touched)} rutas para el índice')


if __name__ == '__main__':
    main()
