"""PC side of the nightly library upkeep (Windows scheduled task "biblioteca nightly").

1. skips the night if abq / orpheus / tidmon is running (never move folders under a delivery)
2. copies library_nightly.py + audio_evidence.py to the NAS and runs it there over SSH
3. applies its index_updates.tsv to the ISRC index of abq and of tidmon
4. copies folder_aliases.json next to both indexes (downloads reuse the joined folders)
5. writes the report to <report dir>/biblioteca_YYYY-MM-DD.txt
Usage: python run_nightly.py [--dry-run]
"""
import json, os, sqlite3, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ORPHEUS = os.path.abspath(os.path.join(HERE, '..', '..'))
CFG_FILE = os.path.join(HERE, 'nightly_config.json')
# Machine-specific values (SSH key, NAS user@host, index files, report folder) live in
# nightly_config.json next to this file, which is not committed.
DEFAULTS = {
    'ssh_key': '',
    'ssh_host': '',
    'nas_dir': 'biblioteca',
    'indexes': [],
    'report_dir': os.path.join(HERE, 'reports'),
}
DRY = '--dry-run' in sys.argv


def cfg():
    c = dict(DEFAULTS)
    try:
        c.update(json.load(open(CFG_FILE, encoding='utf-8')))
    except (OSError, ValueError):
        pass
    return c


def busy():
    """abq / orpheus / tidmon running on this PC?"""
    out = subprocess.run(['powershell', '-NoProfile', '-Command',
                          "Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'python' -and "
                          "$_.CommandLine -match 'artist_best_quality|orpheus\\.py|tidmon' } | "
                          "Measure-Object | Select-Object -ExpandProperty Count"],
                         capture_output=True, text=True).stdout.strip()
    lock = os.path.exists(os.path.join(os.environ.get('APPDATA', ''), 'tidmon', '.watch.lock'))
    return lock or (out.isdigit() and int(out) > 0)


def ssh(c, cmd, stdin=None):
    # Windows OpenSSH can hang on exit when stdin is left open, hence DEVNULL; the
    # timeout keeps a dead connection from blocking the night.
    kw = {'input': stdin} if stdin is not None else {'stdin': subprocess.DEVNULL}
    return subprocess.run(['ssh', '-i', c['ssh_key'], '-o', 'BatchMode=yes', '-o', 'ServerAliveInterval=30',
                           c['ssh_host'], cmd], capture_output=True, timeout=3 * 3600, **kw)


def apply_updates(db, rows, log):
    if not os.path.exists(db):
        return
    con = sqlite3.connect(db, timeout=120)
    con.execute('PRAGMA busy_timeout=120000')
    has_skey = 'skey' in {r[1] for r in con.execute('PRAGMA table_info(files)')}
    gone = put = 0
    with con:
        for r in rows:
            gone += con.execute('DELETE FROM files WHERE path=?', (r[0],)).rowcount
            if len(r) >= 6 and r[1] == 'OK' and r[4]:
                mt = int(r[2]) // 100 * 100 / 1e9
                if has_skey:
                    con.execute('INSERT OR REPLACE INTO files(path,mtime,size,isrc,skey) VALUES(?,?,?,?,?)',
                                (r[0], mt, int(r[3]), r[4], r[5] or None))
                else:
                    con.execute('INSERT OR REPLACE INTO files(path,mtime,size,isrc) VALUES(?,?,?,?)',
                                (r[0], mt, int(r[3]), r[4]))
                put += 1
    con.close()
    log(f'índice {db}: {gone} filas quitadas, {put} puestas')


def check_lookalikes(c, d, log):
    """Look-alike artist folders without shared songs (listed by the NAS last run): ask the
    4 services for their artist IDs (artist_ids.py, OrpheusDL's .venv) and send the pairs
    they agree on back to the NAS, which joins them in this run."""
    import tempfile
    rows = ssh(c, f'cat ~/{d}/out/artist_lookalikes.tsv 2>/dev/null').stdout
    if not rows.strip():
        return
    tmp = tempfile.mkdtemp(prefix='lookalikes_')
    src, ok, rep = (os.path.join(tmp, n) for n in ('in.tsv', 'approved.tsv', 'report.tsv'))
    open(src, 'wb').write(rows)
    py = os.path.join(ORPHEUS, '.venv', 'Scripts', 'python.exe')
    r = subprocess.run([py, os.path.join(HERE, 'artist_ids.py'), src, ok, rep,
                        os.path.join(ORPHEUS, 'config', 'artist_id_cache.json')],
                       capture_output=True, stdin=subprocess.DEVNULL, timeout=3 * 3600)
    out = r.stdout.decode('utf-8', 'replace').strip().splitlines()
    if r.returncode or not os.path.exists(ok):
        log('comprobación de artistas con los 4 servicios falló: ' + r.stderr.decode('utf-8', 'replace')[-300:])
        return
    log(out[-1] if out else 'artistas parecidos revisados')
    if not DRY:
        ssh(c, f'cat > ~/{d}/out/artist_joins_approved.tsv', stdin=open(ok, 'rb').read())


def main():
    c = cfg()
    os.makedirs(c['report_dir'], exist_ok=True)
    report = os.path.join(c['report_dir'], time.strftime('biblioteca_%Y-%m-%d.txt'))
    lines = []

    def log(m):
        lines.append(time.strftime('%H:%M:%S ') + m)
        print(lines[-1], flush=True)
    try:
        if busy():
            log('abq/orpheus/tidmon está corriendo: esta noche no se toca la biblioteca')
            return
        d = c['nas_dir']
        for name, path in (('library_nightly.py', os.path.join(HERE, 'library_nightly.py')),
                           ('audio_evidence.py', os.path.join(ORPHEUS, 'orpheus', 'audio_evidence.py'))):
            r = ssh(c, f'mkdir -p ~/{d}/out && cat > ~/{d}/{name}', stdin=open(path, 'rb').read())
            if r.returncode:
                raise RuntimeError(f'no se pudo copiar {name} al NAS: {r.stderr.decode(errors="replace")[-300:]}')
        check_lookalikes(c, d, log)
        r = ssh(c, f'cd ~/{d} && PYTHONPATH=~/{d} python3 -u library_nightly.py' + (' --dry-run' if DRY else ''))
        lines.extend(r.stdout.decode('utf-8', 'replace').splitlines())
        if r.returncode:
            raise RuntimeError('el proceso del NAS falló: ' + r.stderr.decode('utf-8', 'replace')[-800:])
        if DRY:
            return
        rows = [l.split('\t') for l in ssh(c, f'cat ~/{d}/out/index_updates.tsv').stdout.decode('utf-8').splitlines() if l]
        for db in c['indexes']:
            apply_updates(db, rows, log)
        aliases = ssh(c, f'cat ~/{d}/out/folder_aliases.json').stdout
        if aliases.strip():
            json.loads(aliases.decode('utf-8'))
            for db in c['indexes']:
                if os.path.isdir(os.path.dirname(db)):
                    with open(os.path.join(os.path.dirname(db), 'folder_aliases.json'), 'wb') as f:
                        f.write(aliases)
            log('alias de carpetas de artista actualizados')
        extra = ssh(c, f'cat ~/{d}/out/report.txt').stdout.decode('utf-8', 'replace').splitlines()
        lines.extend(l for l in extra if l.startswith('sin tocar'))
    except Exception as e:                       # the report always says what happened
        log(f'ERROR: {e}')
        raise
    finally:
        with open(report, 'a', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')


if __name__ == '__main__':
    main()
