"""Put new downloads into the artist/album folders the library already has.

Services spell the same artist or album differently (accents, year, punctuation,
"Deluxe Edition"), so the same album could end up in two folders. Before delivery the
staged path "<initial>/<artist>/<album>/..." is mapped onto existing folders:

- artist: through the alias map written by the nightly library job (folder variants it
  joined because they shared songs). Names that only look alike (Zoé / Zoë) without
  that evidence are never joined.
- album: inside the artist folder, an existing album with the same name ignoring the
  year, accents, signs and Deluxe/Expanded/Special/Bonus/Version suffixes, that already
  holds >= 60% of the staged songs (or of its own songs, if it is smaller). clean /
  explicit, Remaster, Live / Acústico, Remix variants are never joined with another variant.
"""
import json
import os
import re
import unicodedata

ALIASES_FILE = 'folder_aliases.json'
MERGEABLE = re.compile(r'\s*[\(\[][^\)\]]*\b(deluxe|expanded|special|super|bonus|edition|edicion|edición|'
                       r'version|versión)\b[^\)\]]*[\)\]]', re.I)
KEEP_APART = re.compile(r'\b(clean|explicit|remaster(ed)?|live|en vivo|en directo|ac[uú]stic[oa]?|acoustic|'
                        r'unplugged|concierto|concert|instrumental|karaoke|remix(es)?)\b', re.I)


def fold(text):
    text = unicodedata.normalize('NFKD', (text or '').casefold())
    text = ''.join(c for c in text if not unicodedata.combining(c))
    return ' '.join(re.sub(r'[\W_]+', ' ', text).split())


def album_norm(name):
    """(base name, variant) of an album folder: '(2024) Life (Deluxe Edition)' -> ('life', ())."""
    n = re.sub(r'^\(\d{4}\)\s*', '', name or '')
    variant = tuple(sorted(m.group(0).lower() for m in KEEP_APART.finditer(n)))
    n = MERGEABLE.sub('', n)
    n = re.sub(r'\s*-\s*(single|ep)$', '', n, flags=re.I)
    return fold(n), variant


def load_aliases(config_dir):
    try:
        with open(os.path.join(config_dir, ALIASES_FILE), encoding='utf-8') as f:
            data = json.load(f)
        return {fold(k): v for k, v in (data.get('artists') or {}).items()}
    except (OSError, ValueError):
        return {}


class FolderResolver:
    def __init__(self, dst_root, index=None, aliases=None, log=print):
        self.root = dst_root
        self.index = index
        self.aliases = aliases or {}
        self.log = log
        self._cache = {}

    def _artist(self, ini, art):
        target = self.aliases.get(fold(ini + '\\' + art)) or self.aliases.get(fold(ini + '/' + art))
        if target:
            t = re.split(r'[\\/]', target)
            if len(t) == 2:
                return t[0], t[1]
        return ini, art

    def resolve(self, rel_dir, staged_keys):
        """rel_dir = (initial, artist, album) of the staging tree -> same shape, mapped."""
        if rel_dir in self._cache:
            return self._cache[rel_dir]
        ini, art, alb = rel_dir
        ini2, art2 = self._artist(ini, art)
        out = (ini2, art2, alb)
        artist_dir = os.path.join(self.root, ini2, art2)
        if not os.path.isdir(os.path.join(artist_dir, alb)) and self.index is not None and staged_keys:
            want = album_norm(alb)
            best, best_n = None, 0
            try:
                names = os.listdir(artist_dir)
            except OSError:
                names = []
            for name in names:
                if name.startswith('@') or album_norm(name) != want or not want[0]:
                    continue
                have = self.index.keys_under(os.path.join(artist_dir, name))
                common = len(have & staged_keys)
                small = min(len(have), len(staged_keys))
                if small and common / small >= 0.6 and common > best_n:
                    best, best_n = name, common
            if best:
                out = (ini2, art2, best)
        if out != rel_dir:
            self.log(f'  [stage] using the existing folder {os.sep.join(out)} for {os.sep.join(rel_dir)}')
        self._cache[rel_dir] = out
        return out
