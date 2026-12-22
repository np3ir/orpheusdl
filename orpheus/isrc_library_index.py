"""Library-wide ISRC index for cross-folder duplicate detection.

OrpheusDL's built-in dedup only compares a new track against the file that would
land at the SAME target path. This index lets the downloader (and a standalone
report tool) know every ISRC already present ANYWHERE under a library root, so the
same recording is not downloaded twice into different album/edition folders.

Design goals (per owner, 2026-09-19):
- The DISK is the source of truth: every positive match is re-verified against the
  real file before it is trusted. Stale entries never authorize skips.
- Cheap to consult repeatedly: the ISRC map is cached in a LOCAL SQLite db
  (never on the NAS) and refreshed incrementally by mtime/size, so re-runs and a
  batch of many `orpheus` processes don't re-read every tag.
- Scoped PER ROOT: the NAS root and the external-subset root each get their own db,
  so a track on the NAS never blocks a wanted copy on the external disk.
"""

import os
import sqlite3
import hashlib
import time
import threading
from contextlib import contextmanager
from utils.atomic_io import file_lock
from orpheus.audio_evidence import inspect_audio
from concurrent.futures import ThreadPoolExecutor

AUDIO_EXT = {'.flac', '.m4a', '.mp3', '.ogg', '.opus', '.wav', '.aac', '.alac'}


def read_isrc(file_path, root=None):
    evidence = inspect_audio(file_path, root)
    return evidence.isrc if evidence else None


def read_isrc_key(file_path, root=None):
    evidence = inspect_audio(file_path, root)
    return (evidence.isrc, evidence.key or None) if evidence else (None, None)


class IsrcLibraryIndex:
    def __init__(self, root, db_dir, print_fn=None, refresh_ttl=900):
        self.root = os.path.abspath(root)
        self._norm_root = os.path.normcase(self.root).rstrip('\\/')
        os.makedirs(db_dir, exist_ok=True)
        key = hashlib.md5(self._norm_root.encode('utf-8')).hexdigest()[:12]
        self.db_path = os.path.join(db_dir, f'isrc_index_{key}.db')
        self.refresh_ttl = refresh_ttl
        self._print = print_fn or (lambda *_a, **_k: None)
        self._mutex = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, timeout=30, check_same_thread=False)
        self._conn.execute('PRAGMA busy_timeout=30000')
        self._conn.execute(
            'CREATE TABLE IF NOT EXISTS files('
            'path TEXT PRIMARY KEY, mtime REAL, size INTEGER, isrc TEXT)')
        self._conn.execute(
            'CREATE INDEX IF NOT EXISTS ix_isrc ON files(isrc)')
        # Song key (main artist + title): finds the same song released under another ISRC.
        if 'skey' not in {r[1] for r in self._conn.execute('PRAGMA table_info(files)')}:
            self._conn.execute('ALTER TABLE files ADD COLUMN skey TEXT')
        self._conn.execute(
            'CREATE INDEX IF NOT EXISTS ix_skey ON files(skey)')
        self._conn.execute(
            'CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT)')
        self._conn.commit()

    # ---- persistence helpers ----
    def _meta_get(self, k, default=None):
        row = self._conn.execute('SELECT v FROM meta WHERE k=?', (k,)).fetchone()
        return row[0] if row else default

    def _meta_set(self, k, v):
        self._conn.execute('INSERT OR REPLACE INTO meta(k, v) VALUES(?, ?)', (k, str(v)))

    def row_count(self):
        return self._conn.execute('SELECT COUNT(*) FROM files').fetchone()[0]

    def isrc_count(self):
        return self._conn.execute(
            'SELECT COUNT(DISTINCT isrc) FROM files WHERE isrc IS NOT NULL AND isrc != ""').fetchone()[0]

    def last_scan(self):
        v = self._meta_get('last_scan')
        return float(v) if v else 0.0

    def is_built(self):
        return self.last_scan() > 0

    # ---- the scan ----
    def _iter_audio(self):
        skip_dirs = {'_duplicados', '_no_flac_quarantine'}
        for dirpath, dirs, files in os.walk(self.root, onerror=self._walk_error):
            # Never index the dedupe quarantine or the non-FLAC quarantine —
            # moved-aside copies must not re-count as library files.
            dirs[:] = [d for d in dirs if d.lower() not in skip_dirs and not os.path.islink(os.path.join(dirpath, d))]
            for name in files:
                ext = os.path.splitext(name)[1].lower()
                if ext in AUDIO_EXT and not name.startswith('.orpheus-'):
                    yield os.path.join(dirpath, name)

    def _walk_error(self, error):
        # A directory could not be listed -> some files may never enter `seen`, and
        # pruning would then wrongly delete them. _build() later drops the errors of
        # directories that were really deleted; any other one blocks completion/pruning.
        self._walk_errors.append(error)

    def _is_gone(self, path, listings):
        """True only when `path` was deleted or renamed, not just unreachable.

        An error code can't tell: Windows reports a lost share as "not found" too.
        The proof is a folder above it (up to the root) that lists fine without it.
        `listings` caches the folder listings of one scan.
        """
        path = os.path.abspath(path)
        if not os.path.normcase(path).startswith(self._norm_root + os.sep):
            return False
        parent, name = os.path.split(path)
        if parent not in listings:
            try:
                listings[parent] = {n.casefold() for n in os.listdir(parent)}
            except OSError:
                listings[parent] = None
        names = listings[parent]
        if names is None:
            return self._is_gone(parent, listings)
        # An empty root is an unmounted share, not a deleted library.
        if not names and os.path.normcase(parent).rstrip('\\/') == self._norm_root:
            return False
        return name.casefold() not in names

    def _scan_error(self, error):
        # A single file could not be read/verified this round (transient NAS hiccup,
        # untagged/corrupt file, or a file changing mid-scan). It is still in `seen`,
        # so it is never pruned; it just isn't (re)indexed this round. Benign: it is
        # reported as a warning but does NOT block completion.
        self._scan_errors.append(str(error))

    def build(self, force=False, workers=8):
        # One scanner per root; readers/writers use short SQLite transactions.
        with file_lock(self.db_path + '.scan', timeout=0):
            return self._build(force=force, workers=max(1, min(64, workers)))

    def _build(self, force=False, workers=8):
        """Full/incremental reconcile of the index against the disk.

        Only reads the ISRC tag of files that are new or whose mtime/size changed;
        drops rows whose file no longer exists. Tag reads run concurrently
        (`workers` threads) — over a NAS/SMB share, latency dominates, so many
        parallel reads cut a big first build from hours to a fraction. SQLite
        writes stay on the main thread. Returns a stats dict.
        """
        if not os.path.isdir(self.root):
            self._print(f'  [isrc-index] root no existe: {self.root}')
            return {'error': 'root_missing'}
        self._scan_errors = []   # benign per-file read failures (do not block completion)
        self._walk_errors = []   # directory-traversal failures (block prune/completion)
        known = {}
        for path, mtime, size, isrc in self._conn.execute('SELECT path, mtime, size, isrc FROM files'):
            known[path] = (mtime, size, isrc)
        seen = set()
        to_read = []  # (path, mtime, size) that are new or changed
        t0 = time.time()
        walked = 0
        for path in self._iter_audio():
            seen.add(path)
            try:
                st = os.stat(path)
            except OSError as exc:
                self._scan_error(exc)
                continue
            mtime, size = st.st_mtime, st.st_size
            prev = known.get(path)
            if prev and prev[2] and prev[0] == mtime and prev[1] == size and not force:
                continue  # unchanged
            to_read.append((path, mtime, size))
            walked += 1
            if walked % 5000 == 0:
                self._print(f'  [isrc-index] {walked} archivos nuevos/cambiados detectados...')
        added = sum(1 for p, _m, _s in to_read if p not in known)
        changed = len(to_read) - added

        done = 0
        # Bounded batches avoid allocating hundreds of thousands of futures.
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for offset in range(0, len(to_read), 256):
                batch = to_read[offset:offset + 256]
                values = list(ex.map(lambda path: read_isrc_key(path, self.root), [p for p, _, _ in batch]))
                with self._mutex, self._conn:
                    for (path, mtime, size), (isrc, skey) in zip(batch, values):
                        # Recheck after reading; don't commit a moving target.
                        try:
                            st = os.stat(path)
                        except OSError as exc:
                            self._scan_error(exc)
                            continue
                        if (st.st_mtime, st.st_size) != (mtime, size):
                            self._scan_error('File changed during scan: ' + path)
                            continue
                        if not isrc and known.get(path, (None, None, None))[2]:
                            self._scan_error('Previously indexed audio is now unreadable/untagged: ' + path)
                            continue  # Preserve evidence for retry/review; find() revalidates it.
                        self._conn.execute(
                            'INSERT OR REPLACE INTO files(path,mtime,size,isrc,skey) VALUES(?,?,?,?,?)',
                            (path, mtime, size, isrc, skey))
                done += len(batch)
                self._print(f'  [isrc-index] {done}/{len(to_read)} tags inspected')
        # A directory deleted or renamed while the scan ran is not a failure.
        listings = {}
        self._walk_errors = [e for e in self._walk_errors
                             if not (getattr(e, 'filename', None) and self._is_gone(e.filename, listings))]
        # Only an incomplete *traversal* (a directory we couldn't list) must block
        # pruning/completion: pruning relies on `seen` being the full file set. A
        # handful of unreadable individual files must NOT keep a 100k-file library
        # from ever completing -- those files are in `seen`, so they're never pruned.
        removed = 0
        if not self._walk_errors:
            with self._mutex, self._conn:
                for path in known:
                    if path not in seen and not os.path.isfile(path) and self._is_gone(path, listings):
                        self._conn.execute('DELETE FROM files WHERE path=?', (path,))
                        removed += 1
                self._meta_set('last_scan', time.time())
                self._meta_set('root', self.root)
        stats = {'total_files': len(seen), 'added': added, 'changed': changed,
                 'removed': removed, 'isrcs': self.isrc_count(),
                 'seconds': round(time.time() - t0, 1)}
        if self._walk_errors:
            stats['error'] = 'incomplete_scan'
            stats['errors'] = [str(e) for e in self._walk_errors[:10]]
        if self._scan_errors:
            stats['read_warnings'] = len(self._scan_errors)
            stats['read_error_samples'] = self._scan_errors[:5]
        return stats

    def ensure_fresh(self):
        """Compatibility shim: downloads/reports never trigger a full NAS walk.

        Use isrc_index_tool.py --build explicitly to discover external changes.
        Positive matches are always inspected on disk, independently of age.
        """
        return self.is_built()

    def lock_path(self, isrc):
        key = hashlib.sha256(str(isrc).strip().upper().encode('utf-8')).hexdigest()
        return self.db_path + '.isrc-' + key

    @contextmanager
    def claim(self, isrc, timeout=3600):
        """Hold through lookup, transfer, tagging and completed-file registration.

        OS releases ownership on process death. Coordinates this PC only.
        """
        with file_lock(self.lock_path(isrc), timeout=timeout):
            yield

    def candidates(self, isrc, key=None):
        """Library copies of this recording: same ISRC, or (with `key`) the same song
        key, i.e. the song released again under another ISRC. Each one is re-read
        from disk; callers still apply the duration/channel gate (compatible())."""
        isrc = str(isrc or '').strip().upper()
        key = key or None
        if not isrc and not key:
            return []
        with self._mutex:
            paths = [r[0] for r in self._conn.execute(
                'SELECT path FROM files WHERE isrc=? OR (? IS NOT NULL AND skey=?) ORDER BY path',
                (isrc, key, key)).fetchall()]
        result = []
        for path in paths:
            evidence = inspect_audio(path, self.root)
            if evidence and ((isrc and evidence.isrc == isrc) or (key and evidence.key == key)):
                result.append(evidence)
        return sorted(result, key=lambda e: (e.rank, -len(e.path), e.path), reverse=True)

    def keys_under(self, folder):
        """Song keys of the indexed files inside `folder` (used to recognise an album
        folder that already holds the songs being delivered)."""
        prefix = os.path.join(os.path.abspath(folder), '')
        with self._mutex:
            rows = self._conn.execute(
                'SELECT skey FROM files WHERE path >= ? AND path < ? AND skey IS NOT NULL',
                (prefix, prefix + '\U0010ffff')).fetchall()
        return {r[0] for r in rows}

    def find(self, isrc):
        candidates = self.candidates(isrc)
        return candidates[0].path if candidates else None

    def add(self, isrc, path):
        """Register only stable completed audio with the expected on-disk tag."""
        evidence = inspect_audio(path, self.root)
        if evidence is None or evidence.isrc != str(isrc or '').strip().upper():
            return False
        with self._mutex, self._conn:
            self._conn.execute(
                'INSERT OR REPLACE INTO files(path,mtime,size,isrc,skey) VALUES(?,?,?,?,?)',
                (evidence.path, evidence.mtime_ns / 1e9, evidence.size, evidence.isrc,
                 evidence.key or None))
        return True

    def rename_dir(self, old_dir, new_dir):
        """A library folder was renamed: move its indexed files to the new folder."""
        old, new = os.path.abspath(old_dir).rstrip('\\/'), os.path.abspath(new_dir).rstrip('\\/')
        with self._mutex, self._conn:
            rows = self._conn.execute(
                "SELECT path FROM files WHERE substr(path,1,?)=?", (len(old) + 1, old + os.sep)).fetchall()
            for (path,) in rows:
                self._conn.execute('UPDATE OR REPLACE files SET path=? WHERE path=?',
                                   (new + path[len(old):], path))
        return len(rows)

    def remove(self, path):
        with self._mutex, self._conn:
            self._conn.execute('DELETE FROM files WHERE path=?', (os.path.abspath(path),))

    def duplicates(self):
        with self._mutex:
            rows = self._conn.execute(
                "SELECT isrc,path FROM files WHERE isrc IN "
                "(SELECT isrc FROM files WHERE isrc IS NOT NULL AND isrc != '' "
                "GROUP BY isrc HAVING count(*) > 1) ORDER BY isrc,path").fetchall()
        groups = {}
        for isrc, path in rows:
            # Cheap lexical filter only; candidate inspection resolves links in
            # parallel. A cached report never authorizes filesystem mutations.
            try:
                root = os.path.normcase(os.path.abspath(self.root))
                normalized = os.path.normcase(os.path.abspath(path))
                rel = os.path.relpath(normalized, root)
                if os.path.commonpath((normalized, root)) == root and '_duplicados' not in rel.lower().split(os.sep):
                    groups.setdefault(isrc, []).append(path)
            except ValueError:
                continue
        return {k: v for k, v in groups.items() if len(v) > 1}

    def close(self):
        with self._mutex:
            self._conn.close()
