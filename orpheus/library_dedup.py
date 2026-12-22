"""Small shared sync/async coordination layer; no downloads or library scans."""
import asyncio
from contextlib import asynccontextmanager, contextmanager
import logging
import os
import re
import time

from utils.atomic_io import file_lock


def track_isrc(info):
    return str(getattr(getattr(info, 'tags', None), 'isrc', None) or '').strip().upper()


async def finish_io(awaitable):
    """Don't release a claim/close SQLite while a cancelled worker still writes."""
    task = asyncio.ensure_future(awaitable)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        # Threads cannot be cancelled. Settle the operation before unwinding
        # the enclosing ISRC guard; cancellation is still propagated.
        try:
            await task
        except Exception:
            logging.exception('Worker failed while settling cancellation')
        raise


@contextmanager
def track_guard(downloader, info):
    idx = downloader._get_isrc_library_index() if track_isrc(info) else None
    try:
        if idx is None:
            yield None
        else:
            with idx.claim(track_isrc(info)):
                yield idx
    finally:
        if idx is not None:
            idx.close()


@asynccontextmanager
async def track_guard_async(downloader, info):
    # Acquisition is nonblocking: cancellation cannot strand a worker holding
    # a lock, and another async track can continue while this one waits.
    idx = downloader._get_isrc_library_index() if track_isrc(info) else None
    lock = None
    try:
        if idx is not None:
            deadline = time.monotonic() + 3600
            while True:
                attempt = file_lock(idx.lock_path(track_isrc(info)), timeout=0)
                try:
                    attempt.__enter__()
                except TimeoutError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError('Timed out waiting for ISRC download')
                    await asyncio.sleep(0.1)
                else:
                    lock = attempt
                    break
        yield idx
    finally:
        if lock is not None:
            lock.__exit__(None, None, None)
        if idx is not None:
            idx.close()


def song_matches(idx, isrc, artist, name, explicit, duration, live):
    """Library copies of this recording, best first: same ISRC, or the same song under
    another ISRC. A live/acoustic take (`live`) is only matched by its ISRC. The one rule
    used both by abq when it plans and by the downloader just before the transfer."""
    from orpheus.audio_evidence import is_live, song_key
    key = None if live else song_key(artist, name, explicit)
    return [e for e in idx.candidates(isrc, key)
            if abs(e.duration - duration) <= 2 and e.channels == 2
            and (e.isrc == isrc or not is_live(e.path))]


def decision(idx, info, location, upgrade=False):
    """Return (existing match, safe proposed location).

    With upgrade, a better incoming version is downloaded next to the old one; the
    worse copy is removed only after the new file is complete (replace_worse).
    No overwrite/deletion is authorized by this helper. Unknown duration or
    spatial codecs are not compared across folders.
    """
    if idx is None:
        return None, location
    duration = float(getattr(info, 'duration', 0) or 0)
    codec = getattr(getattr(info, 'codec', None), 'name', '').upper()
    if duration <= 0 or codec not in {'FLAC', 'ALAC', 'WAV', 'MP3', 'AAC', 'OPUS', 'VORBIS'}:
        return None, location
    from orpheus.audio_evidence import is_live
    artists = getattr(info, 'artists', None) or ['']
    candidates = song_matches(idx, track_isrc(info), artists[0], getattr(info, 'name', '') or '',
                              getattr(info, 'explicit', False), duration, is_live(location))
    if not candidates:
        return None, location
    best = candidates[0]
    lossless = codec in {'FLAC', 'ALAC', 'WAV'}
    bits = int(getattr(info, 'bit_depth', 0) or 0)
    rate = int(float(getattr(info, 'sample_rate', 0) or 0) * 1000)
    incoming = (int(lossless), bits if lossless else 0, rate,
                0 if lossless else int(getattr(info, 'bitrate', 0) or 0) * 1000)
    if upgrade and lossless and bits > 0 and rate > 0 and incoming > best.rank:
        if os.path.exists(location):
            base, ext = os.path.splitext(location)
            location = f'{base} ({bits}bit-{rate}Hz){ext}'
        return None, location
    return best.path, location


_UPGRADE_SUFFIX = re.compile(r' \(\d+bit-\d+Hz\)(?=\.[^.\\/]+$)')


def replace_worse(idx, new_path, log=logging.warning):
    """A better copy of a recording is now in the library: delete every compatible copy
    (same ISRC, channels, duration +-2 s) whose quality rank is strictly lower, and drop it
    from the index. Equal or better copies are never touched. Returns the removed paths."""
    from orpheus.audio_evidence import compatible, inspect_audio
    new = inspect_audio(new_path)
    if new is None:
        return []
    removed = []
    for old in idx.candidates(new.isrc, new.key):
        if os.path.normcase(os.path.abspath(old.path)) == os.path.normcase(os.path.abspath(new.path)):
            continue
        if not compatible(old, new) or not old.rank < new.rank:
            continue
        try:
            os.remove(old.path)
        except FileNotFoundError:
            pass
        except OSError as e:
            log(f'Could not remove the lower-quality copy {old.path}: {e}')
            continue
        idx.remove(old.path)
        removed.append(old.path)
    return removed


def _finish_upgrade(idx, location):
    """Direct (unstaged) download saved next to an older copy as '<name> (NNbit-NNNNHz).ext':
    keep it only if it really is better, then give it the plain name."""
    from orpheus.audio_evidence import compatible, inspect_audio
    new = inspect_audio(location)
    if new is None:
        return location
    others = [c for c in idx.candidates(new.isrc, new.key)
              if os.path.normcase(c.path) != os.path.normcase(new.path) and compatible(c, new)]
    if others and not all(c.rank < new.rank for c in others):
        if not _UPGRADE_SUFFIX.search(location):
            return location          # not an upgrade download (e.g. forced): leave everything
        # The real file is not better than what the library had: drop the extra copy.
        os.remove(location)
        idx.remove(location)
        logging.warning('Downloaded copy is not better than the library copy; removed %s', location)
        return None
    replace_worse(idx, location)
    plain = _UPGRADE_SUFFIX.sub('', location)
    if plain != location and not os.path.exists(plain):
        os.replace(location, plain)
        idx.remove(location)
        idx.add(new.isrc, plain)
        return plain
    return location


def register_completed(idx, info, location, upgrade=False):
    """Index a finished file; returns its final path (an upgrade may rename it)."""
    if idx is None:
        return location
    staged_root = os.environ.get('ORPHEUS_DEDUP_ROOT')
    if staged_root:
        from orpheus.audio_evidence import in_library
        if not in_library(os.path.abspath(location), staged_root):
            return location   # file sits in abq's staging folder; it is indexed (and upgraded) when it is delivered
    try:
        if not idx.add(track_isrc(info), location):
            logging.warning('Completed audio was not indexed: missing/mismatched ISRC or unreadable metadata: %s', location)
        elif upgrade:
            return _finish_upgrade(idx, location) or location
    except Exception:
        # Audio is already complete; do not misreport a successful transfer as
        # failed because the local index is busy/unavailable. Never hide it.
        logging.exception('Could not register completed audio in ISRC index: %s', location)
    return location
