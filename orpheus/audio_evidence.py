"""Read-only audio evidence shared by download deduplication and cleanup.

Readable metadata is NOT a full audio decode/integrity check. Ambiguous evidence
must never authorize cleanup. Files changing during inspection are rejected.
"""
from dataclasses import asdict, dataclass
from pathlib import Path
import os
import re
import unicodedata

import mutagen


def canonical(path):
    return os.path.normcase(os.path.realpath(os.path.abspath(path)))


def in_library(path, root):
    """Resolve links before containment checks; exclude quarantines and parts."""
    p, r = canonical(path), canonical(root)
    try:
        rel = Path(os.path.relpath(p, r))
        skip = {'_duplicados', '_no_flac_quarantine'}
        return (os.path.commonpath((p, r)) == r and p != r
                and not (skip & {part.lower() for part in rel.parts})
                and not Path(p).name.startswith('.orpheus-'))
    except (ValueError, OSError):
        return False


def tag_isrc(tags):
    for key in ('isrc', 'ISRC', 'TSRC', '----:com.apple.iTunes:ISRC'):
        if tags and key in tags:
            value = tags[key]
            if hasattr(value, 'text'):
                value = value.text
            if isinstance(value, (list, tuple)):
                value = value[0] if value else ''
            if isinstance(value, bytes):
                value = value.decode('utf-8', 'strict')
            return str(value).strip().upper() or None
    return None


def _first_tag(tags, keys):
    for key in keys:
        try:
            value = tags[key] if tags and key in tags else None
        except (KeyError, ValueError, TypeError):
            value = None
        if value is None:
            continue
        if hasattr(value, 'text'):
            value = value.text
        if isinstance(value, (list, tuple)):
            value = value[0] if value else ''
        if isinstance(value, bytes):
            value = value.decode('utf-8', 'replace')
        value = str(value).strip()
        if value:
            return value
    return ''


_ARTIST_SPLIT = re.compile(
    r'\s*(?:,|;|&|/|／|\bfeat\.?(?=\s)|\bft\.?(?=\s)|\bfeaturing\b|\bwith\b)\s*', re.I)
_CREDIT = re.compile(r'\s*[\(\[]\s*(?:feat\.?|ft\.?|featuring|con|with)\s[^\)\]]*[\)\]]'
                     r'|\s+(?:feat\.?|ft\.?|featuring)\s.*$', re.I)
_LABEL = re.compile(r'\s*[\(\[]\s*(?:explicit|clean)\s*[\)\]]', re.I)


def _fold(text):
    text = unicodedata.normalize('NFKD', text.casefold())
    text = ''.join(c for c in text if not unicodedata.combining(c))
    return ' '.join(re.sub(r'[\W_]+', ' ', text).split())


def song_key(artist, title, explicit=False):
    """Main artist + title, normalised. Same key = same song released under another
    ISRC (re-releases, other editions). Credits are ignored; any other version text
    (Remaster, Remix, Live, Edit, Rerecorded...) is kept, so a remaster stays a separate
    song from the original. Explicit and non-explicit versions never share a key (the
    four services keep the title clean and mark it in ITUNESADVISORY: 1 explicit)."""
    title = _CREDIT.sub('', title or '')
    explicit = bool(explicit) or bool(re.search(r'[\(\[]\s*explicit\s*[\)\]]', title, re.I))
    main = _fold(_ARTIST_SPLIT.split(artist or '', maxsplit=1)[0])
    name = _fold(_LABEL.sub('', title))
    if not (main and name):
        return ''
    return f'{main}|{name}|e' if explicit else f'{main}|{name}'


def advisory_explicit(value):
    """ITUNESADVISORY / rtng: 1 (or the old 4) = explicit; 2 (clean/none) or empty = not."""
    return str(value or '').strip() in ('1', '4')


def tag_song_key(tags):
    artist = (_first_tag(tags, ('artist', 'ARTIST', 'TPE1', '\xa9ART'))
              or _first_tag(tags, ('albumartist', 'ALBUMARTIST', 'TPE2', 'aART')))
    advisory = _first_tag(tags, ('itunesadvisory', 'ITUNESADVISORY', 'TXXX:ITUNESADVISORY', 'rtng'))
    return song_key(artist, _first_tag(tags, ('title', 'TITLE', 'TIT2', '\xa9nam')),
                    advisory_explicit(advisory))


@dataclass(frozen=True)
class AudioEvidence:
    path: str
    isrc: str
    size: int
    mtime_ns: int
    duration: float
    channels: int
    lossless: bool
    bits: int
    sample_rate: int
    bitrate: int
    key: str = ''

    @property
    def rank(self):
        # Compressed lossless bitrate and file size do not measure fidelity.
        return (int(self.lossless), self.bits if self.lossless else 0,
                self.sample_rate, 0 if self.lossless else self.bitrate)

    def to_dict(self):
        return asdict(self)


def inspect_audio(path, root=None):
    """Return stable readable evidence, or None (missing/untagged/invalid)."""
    try:
        path = os.path.abspath(path)
        if root is not None and not in_library(path, root):
            return None
        before = os.stat(path)
        if before.st_size <= 0:
            return None
        audio = mutagen.File(path)
        info = getattr(audio, 'info', None)
        tags = getattr(audio, 'tags', None)
        isrc = tag_isrc(tags)
        if info is None or not isrc:
            return None
        duration = float(getattr(info, 'length', 0) or 0)
        rate = int(getattr(info, 'sample_rate', 0) or 0)
        channels = int(getattr(info, 'channels', 0) or 0)
        if duration <= 0 or rate <= 0 or channels <= 0:
            return None
        codec = str(getattr(info, 'codec', '')).lower()
        kind = type(audio).__name__.lower()
        lossless = kind in {'flac', 'wave', 'aiff', 'oggflac', 'wavpack', 'monkeysaudio'} or codec == 'alac'
        after = os.stat(path)
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            return None
        return AudioEvidence(path, isrc, after.st_size, after.st_mtime_ns,
                             duration, channels, lossless,
                             int(getattr(info, 'bits_per_sample', 0) or 0), rate,
                             int(getattr(info, 'bitrate', 0) or 0), tag_song_key(tags))
    except (OSError, ValueError, TypeError, mutagen.MutagenError):
        return None


_LIVE = re.compile(r'\b(live|en vivo|en directo|ao vivo|ac[uú]stic[oa]?|acoustic|unplugged|concierto|concert|'
                   r'bootleg|mtv)\b|\b\d{4}[-.]\d{2}[-.]\d{2}\b', re.I)


def is_live(path):
    """Live / acoustic / concert recording, judged from the album folder and file name.
    Two such recordings of one song are different performances even when they last
    the same, so they are never matched by title alone."""
    path = str(path or '')
    return bool(_LIVE.search(os.path.basename(os.path.dirname(path)))
                or _LIVE.search(os.path.basename(path)))


def compatible(a, b):
    """Same recording evidence (same ISRC, or same song key for a re-release under
    another ISRC, never for live/acoustic copies), with a conservative two-second
    duration gate."""
    same = a.isrc == b.isrc or (bool(a.key) and a.key == b.key
                                and not is_live(getattr(a, 'path', '')) and not is_live(getattr(b, 'path', '')))
    return same and a.channels == b.channels and abs(a.duration - b.duration) <= 2.0
