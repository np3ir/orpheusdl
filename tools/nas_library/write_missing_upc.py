"""Write a found UPC into album folders that have none.
input TSV: ruta(Z:\\...)<TAB>upc  -> BARCODE tag on every song of the folder that has no UPC yet
(FLAC/OGG BARCODE, M4A ----:com.apple.iTunes:BARCODE, MP3 TXXX:BARCODE).
Writes out/undo_upc.tsv and out/index_updates_upc.tsv (nightly format).
usage: PYTHONPATH=~/biblioteca python3 write_missing_upc.py upcs.tsv [--dry-run]
"""
import os, sys
import library_nightly as ln
from mutagen import File as MFile
from mutagen.id3 import ID3, TXXX
from mutagen.mp4 import MP4FreeForm
AUDIO = ln.AUDIO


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



DRY = '--dry-run' in sys.argv
undo = open(os.path.join(ln.OUT, 'undo_upc.tsv'), 'a', encoding='utf-8')
touched, n_dirs, n_files = [], 0, 0
for line in open(sys.argv[1], encoding='utf-8'):
    ruta, upc = line.rstrip('\n').split('\t')[:2]
    d = os.path.join(ln.ROOT, *ruta[3:].split('\\'))
    if not os.path.isdir(d):
        print('no existe:', ruta); continue
    n_dirs += 1
    for p in audio_files(d):
        if upc_of(p):
            continue
        low = p.lower()
        if not DRY:
            if low.endswith('.mp3'):
                t = ID3(p); t.add(TXXX(encoding=3, desc='BARCODE', text=[upc])); t.save(p)
            else:
                f = MFile(p)
                if f is None:
                    continue
                if f.tags is None:
                    f.add_tags()
                if low.endswith(('.m4a', '.mp4', '.alac', '.aac')):
                    f.tags['----:com.apple.iTunes:BARCODE'] = [MP4FreeForm(upc.encode())]
                else:
                    f.tags['BARCODE'] = [upc]
                f.save()
        undo.write(f'UPC\t{p}\t{upc}\n')
        touched.append(p); n_files += 1
with open(os.path.join(ln.OUT, 'index_updates_upc.tsv'), 'w', encoding='utf-8') as f:
    for p in touched:
        if DRY:
            continue
        s = os.stat(p); r = ln.read_one(p)[1]
        f.write('\t'.join((ln.z(p), 'OK', str(s.st_mtime_ns), str(s.st_size), r[1], r[0])) + '\n')
print(f'{"PRUEBA: " if DRY else ""}{n_dirs} carpetas, {n_files} canciones con UPC escrito')
