"""Lyrics kept OUTSIDE the music library (setting artist_best_quality.lyrics_folder).

A .lrc next to the song makes DJ software (VirtualDJ) treat the track as karaoke, so
the lyrics go to their own folder tree that mirrors the library layout:

    library  Z:\\A\\Artist\\Album\\01 - Song.flac
    lyrics   E:\\Letras\\A\\Artist\\Album\\01 - Song.lrc   (time-synced)
             E:\\Letras\\A\\Artist\\Album\\01 - Song.txt   (plain text, no timing)

Time-synced lyrics win over plain ones from any source; the extension follows the
format that was found. A song is skipped when either file already exists, and a song
nobody has lyrics for is not asked again for MISS_TTL seconds.
"""
import json
import os
import time

from utils.atomic_io import file_lock, replace_retry

MISS_TTL = 30 * 24 * 3600
MISS_FILE = 'lyrics_misses.json'


def configured_folder(config_dir):
    """artist_best_quality.lyrics_folder from <config_dir>/settings.json ('' = not set)."""
    try:
        with open(os.path.join(config_dir, 'settings.json'), encoding='utf-8') as f:
            g = json.load(f).get('global') or {}
        return ((g.get('artist_best_quality') or {}).get('lyrics_folder') or '').strip()
    except (OSError, ValueError, AttributeError):
        return ''


def lyrics_base(song_path, library_root, lyrics_root):
    """Lyrics path WITHOUT extension for a library song, or None when the song is not
    under library_root (no place in the mirrored tree)."""
    song = os.path.abspath(song_path)
    root = os.path.abspath(library_root)
    try:
        rel = os.path.relpath(song, root)
    except ValueError:          # other drive
        return None
    if rel.startswith('..') or os.path.isabs(rel):
        return None
    return os.path.join(os.path.abspath(lyrics_root), os.path.splitext(rel)[0])


def has_lyrics(base):
    return os.path.exists(base + '.lrc') or os.path.exists(base + '.txt')


def pick(found):
    """found: LyricsInfo-like objects (attrs .synced / .embedded) in source order.
    Returns (text, ext) -- the first synced text as .lrc, else the first plain text
    as .txt -- or (None, None)."""
    for info in found:
        text = (getattr(info, 'synced', None) or '').strip()
        if text:
            return text + '\n', '.lrc'
    for info in found:
        text = (getattr(info, 'embedded', None) or '').strip()
        if text:
            return text + '\n', '.txt'
    return None, None


def write(base, text, ext):
    path = base + ext
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f'{path}.{os.getpid()}.part'
    with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    replace_retry(tmp, path)
    return path


class Misses:
    """ISRCs with no lyrics anywhere, so later runs do not ask again for a while."""

    def __init__(self, config_dir, now=time.time):
        self.path = os.path.join(config_dir, MISS_FILE)
        self.now = now
        self.new = {}
        try:
            with open(self.path, encoding='utf-8') as f:
                self.seen = json.load(f)
        except (OSError, ValueError):
            self.seen = {}

    def recent(self, isrc):
        t = self.seen.get(isrc) or self.new.get(isrc)
        return bool(t) and self.now() - t < MISS_TTL

    def add(self, isrc):
        self.new[isrc] = self.now()

    def save(self):
        if not self.new:
            return
        with file_lock(self.path, timeout=30):
            try:
                with open(self.path, encoding='utf-8') as f:
                    merged = json.load(f)
            except (OSError, ValueError):
                merged = {}
            cutoff = self.now() - MISS_TTL
            merged = {k: v for k, v in merged.items() if v >= cutoff}
            merged.update(self.new)
            tmp = f'{self.path}.{os.getpid()}.part'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(merged, f)
            replace_retry(tmp, self.path)
