"""Stage downloads on a fast LOCAL disk and publish them to the real library afterwards.

Why: orpheus downloads and TAGS straight into the destination. On a network share (a NAS
of spinning disks) tag writes are many small random writes, and a run killed half way leaves
half-tagged files inside the library. With staging, download + tagging + conversion happen
in a local folder; the finished files are then copied to the library in one sequential
write each, verified (size + SHA-256 of what landed), published with an atomic rename, and
only then removed from the local folder.

Automatic: staging is used when the destination is a network location (UNC path or a
mapped network drive). Override with settings general.stage_network_downloads /
general.staging_dir, or the abq flags --no-stage / --stage-dir.

Safety rules (own implementation, same ideas as any careful file delivery):
  * never overwrite: identical content is reused (staged copy dropped); a different file
    with the same name gets a numbered name;
  * a failed or unverified copy leaves the staged file in place and reports it;
  * each run owns <staging_dir>/<run id>/ with a pid file, and only dead runs are recovered.
"""
import hashlib
import os
import re
import shutil
import sys
import time

CHUNK = 1024 * 1024
RETRY_DELAYS = (3, 8, 20, 45)          # seconds; "too many open files" on a busy NAS clears by itself
_ORPHAN_PARTS = set()                  # our own temp files that could not be removed after a failure


def _is_handle_limit(exc):
    """EMFILE / Windows ERROR_TOO_MANY_OPEN_FILES (4): the NAS or the SMB client ran out of open handles."""
    return isinstance(exc, OSError) and (getattr(exc, 'errno', None) == 24 or getattr(exc, 'winerror', None) == 4)


def _remove_quietly(path, tries=3):
    for i in range(tries):
        try:
            os.remove(path)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            if i + 1 < tries:
                time.sleep(1)
    return False


_PART_RE = re.compile(r'^\.orpheus-pub-(\d+)-\d+\.part$')


def clean_dead_parts(folder):
    """Remove delivery temp files left in `folder` by processes that no longer exist
    (a run killed mid-copy). Files of live processes are never touched."""
    removed = 0
    try:
        names = os.listdir(folder)
    except OSError:
        return 0
    for name in names:
        m = _PART_RE.match(name)
        if m and not pid_alive(m.group(1)):
            if _remove_quietly(os.path.join(folder, name), tries=1):
                removed += 1
    return removed


def sweep_orphan_parts():
    """Try again to remove temp files left by failed copies (this process only)."""
    for path in list(_ORPHAN_PARTS):
        if _remove_quietly(path, tries=1):
            _ORPHAN_PARTS.discard(path)
TEMP_PREFIX = '.orpheus-'
LYRICS_PREFIX = TEMP_PREFIX + 'lyrics-'     # staged lyrics, see staged_lyrics()
PUB_PREFIX = '.orpheus-pub-'
AUDIO_EXT = {'.flac', '.m4a', '.mp3', '.ogg', '.opus', '.wav', '.aac', '.alac'}


# ---------------------------------------------------------------- detection
def is_network_path(path):
    """True for a UNC path or a drive letter Windows reports as a network drive."""
    p = os.path.abspath(str(path or ''))
    if p.startswith('\\\\') and not p.startswith('\\\\?\\'):
        return True
    if sys.platform != 'win32' or len(p) < 2 or p[1] != ':':
        return False
    try:
        import ctypes
        return ctypes.windll.kernel32.GetDriveTypeW(p[:2] + '\\') == 4   # DRIVE_REMOTE
    except Exception:
        return False


def resolve_stage_dir(settings, out_path, no_stage=False, stage_dir_arg=None, project_dir=None,
                      network_check=is_network_path):
    """Staging directory to use, or None when downloads should go straight to out_path."""
    if no_stage or not out_path:
        return None
    general = ((settings or {}).get('global') or {}).get('general') or {}
    default_dir = os.path.join(project_dir or os.getcwd(), 'temp', 'staging')
    if stage_dir_arg:                                   # explicit: force staging there
        return os.path.abspath(stage_dir_arg)
    if not general.get('stage_network_downloads', True):
        return None
    if not network_check(out_path):
        return None
    return os.path.abspath(general.get('staging_dir') or default_dir)


# ---------------------------------------------------------------- helpers
def pid_alive(pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if sys.platform == 'win32':
        try:
            import ctypes
            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)   # QUERY_LIMITED_INFORMATION
            if not handle:
                return False
            code = ctypes.c_ulong()
            ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            ctypes.windll.kernel32.CloseHandle(handle)
            return bool(ok) and code.value == 259                              # STILL_ACTIVE
        except Exception:
            return True
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(CHUNK), b''):
            h.update(block)
    return h.hexdigest()


def _numbered(path):
    base, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(f'{base} ({n}){ext}'):
        n += 1
    return f'{base} ({n}){ext}'


def _iter_files(root):
    for dirpath, _dirs, names in os.walk(root):
        for name in sorted(names):
            if name.startswith(TEMP_PREFIX) or name == 'run.pid':
                continue                                  # partial download / bookkeeping
            yield os.path.join(dirpath, name)


# ---------------------------------------------------------------- uncached I/O (Windows)
# On a network drive Windows may keep written data in its own cache and send it to the server
# later; reading the file back then returns that cache, not what the NAS stored. A delivery
# that never reached the NAS left full-size files of zeros in the library (2026-12). So the
# temp file is written with write-through and verified with an unbuffered read, which both go
# to the server. Elsewhere (or if the Windows calls are unavailable) plain I/O is used.
_FILE_FLAG_WRITE_THROUGH = 0x80000000
_FILE_FLAG_NO_BUFFERING = 0x20000000
_FILE_FLAG_SEQUENTIAL_SCAN = 0x08000000


def _kernel32():
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.CreateFileW.restype = wintypes.HANDLE
    k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                              wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k.ReadFile.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
                           ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.VirtualAlloc.restype = wintypes.LPVOID
    k.VirtualAlloc.argtypes = [wintypes.LPVOID, ctypes.c_size_t, wintypes.DWORD, wintypes.DWORD]
    k.VirtualFree.argtypes = [wintypes.LPVOID, ctypes.c_size_t, wintypes.DWORD]
    return k


def _win_create(path, access, disposition, flags):
    import ctypes
    k = _kernel32()
    share = 0x1 | 0x2 | 0x4                                     # read | write | delete
    p = os.path.abspath(path)
    long_path = '\\\\?\\UNC\\' + p[2:] if p.startswith('\\\\') else '\\\\?\\' + p
    handle = k.CreateFileW(long_path, access, share, None, disposition, 0x80 | flags, None)
    if handle in (None, ctypes.c_void_p(-1).value):
        raise ctypes.WinError(ctypes.get_last_error())
    return k, handle


def _open_write_through(path):
    """Binary write handle whose writes reach the destination before they return."""
    if os.name != 'nt':
        return open(path, 'wb')
    import msvcrt
    _k, handle = _win_create(path, 0x40000000, 2, _FILE_FLAG_WRITE_THROUGH)   # GENERIC_WRITE, CREATE_ALWAYS
    return os.fdopen(msvcrt.open_osfhandle(handle, os.O_WRONLY | os.O_BINARY), 'wb')


def _sha256_uncached(path):
    """SHA-256 of what the storage holds, bypassing this machine's file cache."""
    if os.name != 'nt':
        return _sha256(path)
    import ctypes
    from ctypes import wintypes
    k, handle = _win_create(path, 0x80000000, 3,                              # GENERIC_READ, OPEN_EXISTING
                            _FILE_FLAG_NO_BUFFERING | _FILE_FLAG_SEQUENTIAL_SCAN)
    buf = k.VirtualAlloc(None, CHUNK, 0x3000, 0x04)            # page-aligned, as unbuffered reads need
    h = hashlib.sha256()
    try:
        if not buf:
            raise ctypes.WinError(ctypes.get_last_error())
        got = wintypes.DWORD()
        while True:
            if not k.ReadFile(handle, buf, CHUNK, ctypes.byref(got), None):
                raise ctypes.WinError(ctypes.get_last_error())
            if got.value == 0:
                break
            h.update(ctypes.string_at(buf, got.value))
    finally:
        if buf:
            k.VirtualFree(buf, 0, 0x8000)
        k.CloseHandle(handle)
    return h.hexdigest()


def _is_busy(exc):
    """Windows 'used by another process' / 'access denied' on a rename: usually an antivirus,
    indexer or player holding the file for a moment."""
    return isinstance(exc, PermissionError) or getattr(exc, 'winerror', None) in (5, 32)


RENAME_DELAYS = (1, 3, 8, 20)


def _replace_retry(tmp, dst):
    for attempt in range(len(RENAME_DELAYS) + 1):
        try:
            os.replace(tmp, dst)
            return
        except OSError as e:
            if not _is_busy(e) or attempt == len(RENAME_DELAYS):
                raise
            time.sleep(RENAME_DELAYS[attempt])


def is_damaged_audio(path, probe=64 * 1024):
    """True for an audio file whose start is only zero bytes (a delivery whose data never
    reached the storage). Such a file holds no music, so it may be replaced."""
    if os.path.splitext(path)[1].lower() not in AUDIO_EXT:
        return False
    try:
        with open(path, 'rb') as f:
            head = f.read(probe)
    except OSError:
        return False
    return not head.strip(b'\0')


def copy_verified(src, dst):
    """Copy src to dst through a temp file next to dst, verify what the storage holds, then
    rename atomically. Returns the final path. Raises OSError when the copy cannot be
    verified (dst untouched)."""
    folder = os.path.dirname(dst)
    os.makedirs(folder, exist_ok=True)
    tmp = os.path.join(folder, f'{PUB_PREFIX}{os.getpid()}-{int(time.time() * 1000) % 10**8}.part')
    h = hashlib.sha256()
    try:
        with open(src, 'rb') as fi, _open_write_through(tmp) as fo:
            for block in iter(lambda: fi.read(CHUNK), b''):
                h.update(block)
                fo.write(block)
            fo.flush()
            os.fsync(fo.fileno())          # a failed flush means the data may not be there
        if os.path.getsize(tmp) != os.path.getsize(src):
            raise OSError('size mismatch after copy')
        if _sha256_uncached(tmp) != h.hexdigest():
            raise OSError('checksum mismatch after copy (the destination does not hold what was sent)')
        _replace_retry(tmp, dst)
        if os.path.getsize(dst) != os.path.getsize(src):
            raise OSError('size mismatch after rename')
        return dst
    except BaseException:
        if not _remove_quietly(tmp):
            _ORPHAN_PARTS.add(tmp)          # removed later by sweep_orphan_parts()
        raise


def _evidence(path):
    try:
        from orpheus.audio_evidence import inspect_audio
        return inspect_audio(path)
    except Exception:
        return None


def _library_has(index, ev):
    """The library copy of this same recording (same ISRC, or same song key = the song
    released under another ISRC; channels and duration +-2 s), or None."""
    try:
        from orpheus.audio_evidence import compatible
        return next((c for c in index.candidates(ev.isrc, ev.key) if compatible(c, ev)), None)
    except Exception:
        return None


def _other_isrc_note(have, ev):
    if have is None or have.isrc == ev.isrc:
        return ''
    return f' (same song under another ISRC: {have.isrc} {os.path.basename(have.path)})'


def _library_worse(index, ev):
    """True when the library holds this recording but every compatible copy is of strictly
    lower quality than ev (lossless, bits, sample rate) -> ev is an upgrade."""
    try:
        from orpheus.audio_evidence import compatible
        have = [c for c in index.candidates(ev.isrc, ev.key) if compatible(c, ev)]
        return bool(have) and all(c.rank < ev.rank for c in have)
    except Exception:
        return False


def _is_worse_copy(path, ev):
    """The file at path is a compatible copy of ev's recording with lower quality."""
    try:
        from orpheus.audio_evidence import compatible
        old = _evidence(path)
        return old is not None and compatible(old, ev) and old.rank < ev.rank
    except Exception:
        return False


def _merge_error_log(src, dst, stats, log):
    """orpheus writes error.txt next to the run's files; append it to the one in the library
    (what a direct run does) instead of delivering a new 'error (N).txt' per run."""
    try:
        with open(src, 'rb') as f:
            data = f.read()
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, 'ab') as f:
            f.write(os.linesep.encode() + data)
        os.remove(src)
    except OSError as e:
        stats['failed'].append((src, f'error.txt: {e}'))
        log(f'  [stage] could not merge {src}: {e}')


def publish_dir(src_root, dst_root, index=None, log=print, copy=None, evidence_of=None, upgrade=False,
                resolver=None, lyrics_root=None):
    """Move every finished file under src_root into dst_root (same relative paths).

    Returns {'moved','reused','skipped','upgraded','failed':[(path, why)]}.
    With an ISRC index, each audio file is delivered under that ISRC's claim: when another run
    (or an earlier download) already put the same recording in the library, the staged copy is
    dropped instead of creating a numbered duplicate. Never overwrites, except with upgrade:
    a staged copy of strictly higher quality (measured on the real files) replaces the worse
    copy of the same recording, and any other worse copies of it are deleted afterwards.

    With lyrics_root, a song's staged lyrics (LYRICS_PREFIX + its name + .lrc/.txt, which
    no delivery ever copies into the library) go to lyrics_root under the song's FINAL
    library path (see utils/lyrics_sidecar.py)."""
    import contextlib
    copy = copy or copy_verified          # looked up per call, so it can be replaced
    evidence_of = evidence_of or _evidence
    stats = {'moved': 0, 'reused': 0, 'skipped': 0, 'upgraded': 0, 'failed': []}
    cleaned = set()
    sources = list(_iter_files(src_root))
    evidence = {}
    if index is not None:
        evidence = {s: evidence_of(s) for s in sources if os.path.splitext(s)[1].lower() in AUDIO_EXT}
    album_keys = {}                   # staged (initial, artist, album) -> song keys in it
    if resolver is not None:
        for s, e in evidence.items():
            parts = os.path.relpath(s, src_root).split(os.sep)
            if e is not None and e.key and len(parts) >= 4:
                album_keys.setdefault(tuple(parts[:3]), set()).add(e.key)
    for src in sources:
        rel = os.path.relpath(src, src_root)
        parts = rel.split(os.sep)
        if resolver is not None and len(parts) >= 4:
            parts[:3] = resolver.resolve(tuple(parts[:3]), album_keys.get(tuple(parts[:3]), set()))
            rel = os.path.join(*parts)
        dst = os.path.join(dst_root, rel)
        folder = os.path.dirname(dst)
        if folder not in cleaned:
            cleaned.add(folder)
            clean_dead_parts(folder)          # leftovers of runs that died mid-copy
        if os.path.basename(src).lower() == 'error.txt':
            _merge_error_log(src, dst, stats, log)    # a report, not content: never numbered copies
            continue
        ev = evidence.get(src)
        outcome = None
        delivered = None
        failure = None
        for attempt in range(len(RETRY_DELAYS) + 1):
            try:
                with (index.claim(ev.isrc) if ev else contextlib.nullcontext()):
                    upgrading = False
                    have = _library_has(index, ev) if ev else None
                    if have is not None:
                        upgrading = upgrade and _library_worse(index, ev)
                        if not upgrading:
                            os.remove(src)
                            outcome = 'skipped'
                            log(f'  [stage] {rel}: the library already has this recording; staged copy dropped'
                                + _other_isrc_note(have, ev))
                            break
                        if have.isrc != ev.isrc:
                            log(f'  [stage] {rel}: better copy of a song you have under another ISRC'
                                + _other_isrc_note(have, ev))
                    target = dst
                    in_place = False
                    if os.path.exists(target):
                        if os.path.getsize(target) == os.path.getsize(src) and _sha256(target) == _sha256(src):
                            os.remove(src)                 # identical: reuse what is already there
                            delivered = target
                            outcome = 'reused'
                            break
                        damaged = is_damaged_audio(target)
                        in_place = damaged or (upgrading and _is_worse_copy(target, ev))
                        if damaged:
                            log(f'  [stage] {rel}: the library file with this name holds no audio '
                                f'(only zero bytes); replacing it')
                        if not in_place:
                            target = _numbered(target)     # different content, same name
                        # else: verified copy + atomic rename replaces that file in place
                    final = copy(src, target)
                    delivered = final
                    if ev:
                        try:
                            index.add(ev.isrc, final)
                        except Exception:
                            pass
                    if upgrading:
                        from orpheus.library_dedup import replace_worse
                        gone = replace_worse(index, final, log=log)
                        log(f'  [stage] {rel}: higher quality than the library copy; delivered and '
                            f'{len(gone) + in_place} lower-quality copy(ies) replaced')
                        outcome = 'upgraded'
                        break
                    outcome = 'moved'
                    break
            except Exception as e:
                failure = e
                if _is_handle_limit(e) and attempt < len(RETRY_DELAYS):
                    wait = RETRY_DELAYS[attempt]
                    log(f'  [stage] the destination reports too many open files; retrying {rel} in {wait}s')
                    time.sleep(wait)
                    continue
                break
        if outcome is None:
            stats['failed'].append((src, str(failure)))
            log(f'  [stage] could not deliver {rel}: {failure} (kept in staging)')
            continue
        if lyrics_root and os.path.splitext(src)[1].lower() in AUDIO_EXT:
            _deliver_lyrics(src, delivered, dst_root, lyrics_root, log)
        if outcome in ('skipped', 'reused'):
            stats[outcome] += 1
            continue
        try:
            os.remove(src)
        except OSError:
            pass
        stats['moved'] += 1
        if outcome == 'upgraded':
            stats['upgraded'] += 1
    sweep_orphan_parts()
    _prune_empty(src_root)
    return stats


def staged_lyrics(song):
    """Staged lyrics files of a staged song. Their names start with TEMP_PREFIX, so a
    delivery never copies them into the library (older abq versions included) and the
    run folder clean-up removes any left behind."""
    folder, name = os.path.split(song)
    stem = os.path.join(folder, LYRICS_PREFIX + os.path.splitext(name)[0])
    return [stem + ext for ext in ('.lrc', '.txt') if os.path.exists(stem + ext)]


def _deliver_lyrics(song, delivered, dst_root, lyrics_root, log):
    """Move the staged lyrics of song to the lyrics folder under the path the song got in
    the library (delivered=None: song dropped as a duplicate -> its lyrics go too).
    Existing lyrics win."""
    from utils import lyrics_sidecar as ls
    base = delivered and ls.lyrics_base(delivered, dst_root, lyrics_root)
    for f in staged_lyrics(song):
        try:
            if base and not ls.has_lyrics(base):
                with open(f, encoding='utf-8') as fh:
                    ls.write(base, fh.read(), os.path.splitext(f)[1].lower())
            os.remove(f)
        except OSError as e:
            log(f'  [stage] could not move lyrics {os.path.basename(f)}: {e}')


def _resolver(index, final_root, config_dir, log):
    """Folder matcher for delivery (existing artist/album folders), when the index can tell
    which songs each folder holds."""
    if index is None or not hasattr(index, 'keys_under'):
        return None
    from utils.folder_match import FolderResolver, load_aliases
    return FolderResolver(final_root, index, load_aliases(config_dir), log)


def _lyrics_root(config_dir):
    from utils import lyrics_sidecar as ls
    return ls.configured_folder(config_dir)


def delivery_lock(staging_dir, final_root):
    """Cross-process lock: one abq instance delivers to a given library at a time."""
    from utils.atomic_io import file_lock
    key = hashlib.sha256(os.path.normcase(os.path.abspath(final_root)).encode('utf-8')).hexdigest()[:16]
    return file_lock(os.path.join(staging_dir, f'.delivery-{key}'), timeout=3600)


def _prune_empty(root):
    for dirpath, _dirs, _names in os.walk(root, topdown=False):
        if dirpath == root:
            continue
        try:
            os.rmdir(dirpath)
        except OSError:
            pass


# ---------------------------------------------------------------- run lifecycle
class Stage:
    """One abq run's staging area: <staging_dir>/<run id>/, owned by this process."""

    def __init__(self, staging_dir, final_root, config_dir, log=print, open_index=None, upgrade=False):
        self.final_root = final_root
        self.upgrade = upgrade          # settings general.isrc_library_upgrade
        self.config_dir = config_dir
        self.log = log
        # short name: the staged file's full path must stay well under the Windows path limit
        name = f'{os.getpid():x}'
        n = 1
        while os.path.exists(os.path.join(staging_dir, name)):      # leftover of a dead run with a reused pid
            n += 1
            name = f'{os.getpid():x}-{n}'
        self.run_dir = os.path.join(staging_dir, name)
        os.makedirs(self.run_dir, exist_ok=True)
        with open(os.path.join(self.run_dir, 'run.pid'), 'w') as f:
            f.write(str(os.getpid()))
        self.stats = {'moved': 0, 'reused': 0, 'skipped': 0, 'upgraded': 0, 'failed': []}
        self._open_index = open_index or self._default_index
        self.staging_dir = staging_dir

    def _default_index(self):
        from orpheus.isrc_library_index import IsrcLibraryIndex
        idx = IsrcLibraryIndex(self.final_root, self.config_dir, print_fn=lambda *a, **k: None)
        if idx.is_built():
            return idx
        idx.close()
        return None

    def _delivery_lock(self):
        return delivery_lock(self.staging_dir, self.final_root)

    def publish(self):
        """Deliver everything finished so far; safe to call after every orpheus batch."""
        idx = None
        try:
            with self._delivery_lock():
                idx = self._open_index()
                s = publish_dir(self.run_dir, self.final_root, idx, self.log, upgrade=self.upgrade,
                                lyrics_root=_lyrics_root(self.config_dir),
                                resolver=_resolver(idx, self.final_root, self.config_dir, self.log))
        except TimeoutError:
            # other abq instances kept the library busy: files stay staged for the next publish
            # (or, after finish(), for the next abq start) instead of killing this run
            self.log('  [stage] library busy with other abq runs; delivery postponed')
            return {'moved': 0, 'reused': 0, 'skipped': 0, 'upgraded': 0, 'failed': []}
        finally:
            if idx is not None:
                idx.close()
        self.stats['moved'] += s['moved']
        self.stats['reused'] += s['reused']
        self.stats['skipped'] += s.get('skipped', 0)
        self.stats['upgraded'] += s.get('upgraded', 0)
        self.stats['failed'] += s['failed']
        return s

    def finish(self):
        """Final delivery, then remove this run's staging folder and its throw-away index."""
        self.publish()
        self._drop_run_index(self.run_dir, self.config_dir)
        left = [p for p in _iter_files(self.run_dir)]
        if not left:
            shutil.rmtree(self.run_dir, ignore_errors=True)
        else:
            try:
                os.remove(os.path.join(self.run_dir, 'run.pid'))   # dead run: next start recovers it
            except OSError:
                pass
            self.log(f'  [stage] {len(left)} file(s) could not be delivered and stay in {self.run_dir}; '
                     f'they are retried automatically the next time abq runs.')
        return self.stats

    @staticmethod
    def _drop_run_index(run_dir, config_dir):
        """orpheus creates one small ISRC index per output root; remove this run's."""
        try:
            from orpheus.isrc_library_index import IsrcLibraryIndex
            idx = IsrcLibraryIndex(run_dir, config_dir)
            path = idx.db_path
            idx.close()
            for ext in ('', '-wal', '-shm'):
                try:
                    os.remove(path + ext)
                except OSError:
                    pass
        except Exception:
            pass


def recover_leftovers(staging_dir, final_root, config_dir, log=print, open_index=None, upgrade=False):
    """Publish files that dead earlier runs left in staging. Live runs are never touched."""
    if not os.path.isdir(staging_dir):
        return 0
    recovered = 0
    for name in sorted(os.listdir(staging_dir)):
        run = os.path.join(staging_dir, name)
        if not os.path.isdir(run):
            continue
        pid_file = os.path.join(run, 'run.pid')
        try:
            with open(pid_file) as f:
                owner = f.read().strip()
        except OSError:
            owner = ''
        if owner and pid_alive(owner):
            continue
        files = list(_iter_files(run))
        if not files:
            shutil.rmtree(run, ignore_errors=True)
            Stage._drop_run_index(run, config_dir)
            continue
        log(f'  [stage] delivering {len(files)} file(s) left by an earlier run ({name})')
        idx = None
        try:
            if open_index:
                idx = open_index()
            else:
                from orpheus.isrc_library_index import IsrcLibraryIndex
                cand = IsrcLibraryIndex(final_root, config_dir, print_fn=lambda *a, **k: None)
                if cand.is_built():
                    idx = cand
                else:
                    cand.close()
            with delivery_lock(staging_dir, final_root):
                s = publish_dir(run, final_root, idx, log, upgrade=upgrade,
                                lyrics_root=_lyrics_root(config_dir),
                                resolver=_resolver(idx, final_root, config_dir, log))
        finally:
            if idx is not None:
                idx.close()
        recovered += s['moved'] + s['reused'] + s.get('skipped', 0)
        if not list(_iter_files(run)):
            shutil.rmtree(run, ignore_errors=True)
            Stage._drop_run_index(run, config_dir)
    return recovered
