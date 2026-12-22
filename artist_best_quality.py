#!/usr/bin/env python3
"""Cross-service best-quality FLAC downloader (matched by ISRC).

Give it ONE link from Tidal, Deezer or Qobuz -- artist, album, playlist, track (or a Tidal mix):

    python artist_best_quality.py https://tidal.com/artist/10411
    python artist_best_quality.py https://www.deezer.com/album/1603029 -q 16
    python artist_best_quality.py https://tidal.com/browse/track/96594261 --dry

and it will:

  1. Collect the recordings' ISRCs from the link:
     - artist  -> the whole discography, plus the SAME artist on the other two
       services (matched by ISRC; the union captures service-exclusive tracks);
     - album/playlist/track/mix -> the ISRCs in that album, playlist, track or mix.
  2. Look each recording up on all three services by ISRC (the ISRC identifies the
     exact recording, so no wrong-match guessing).
  3. Skip anything you already own (checked against the library ISRC index).
  4. For every remaining recording, pick the service that offers the best FLAC
     (24-bit hi-res > 16-bit) -- or the quality you ask for -- and download it
     from there. If the requested quality is not available, it falls back to the
     best FLAC that IS available instead of skipping the track (unless --exact).

Quality (-q / config default_quality):
    best | max        -> highest FLAC anywhere (hi-res if it exists)   [download @ hifi]
    hires | 24 | hifi -> want 24-bit hi-res; fall back to 16 if none   [download @ hifi]
    lossless | 16 | cd-> 16-bit/44.1 FLAC                              [download @ lossless]

Permanent defaults live in config/settings.json > global > artist_best_quality
(default_quality, prefer_order, dedup_with_library, library_root, credited_albums).
The -q flag and the other flags override them for a single run.

Nothing here re-implements downloading or tagging: the actual download is handed
to orpheus.py (one call per service/quality batch), so every existing feature
(FLAC-only, dedup, covers, lyrics, tagging) still applies. Failures are retried
on the next-best service by ISRC.
"""
import argparse
import json
import os
import random
import re
import subprocess
import sys
import threading
import time
import zlib
import unicodedata
from urllib.parse import urlencode, urlparse

import requests

from utils import deezer_public

AMP_BASE = 'https://amp-api.music.apple.com/v1'

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_DIR = os.path.join(SCRIPT_DIR, 'config')
SETTINGS_PATH = os.path.join(CONFIG_DIR, 'settings.json')
# applemusic is probe-only (no discography enumeration): its ALAC is matched by ISRC
# against the union and converted to FLAC by modules/applemusic. Listed last, so a
# quality tie always goes to the other services.
ALL_SERVICES = ('qobuz', 'tidal', 'deezer', 'applemusic')

# netloc substring -> service
NETLOC_MAP = {
    'tidal.com': 'tidal',
    'deezer.com': 'deezer',
    'qobuz.com': 'qobuz',
    'spotify.com': 'spotify',  # metadata-only SOURCE (no FLAC); never a download target
}

TARGET_ALIASES = {
    'best': 'best', 'max': 'best',
    'hires': 'hires', 'hi-res': 'hires', 'hifi': 'hires', '24': 'hires',
    'lossless': 'lossless', '16': 'lossless', 'cd': 'lossless',
}


# Services whose per-ISRC lookup identifies the equivalent artist reliably.
# NB: Qobuz's catalog/get?track_isrc endpoint can hang with no timeout, so the
# Qobuz path below uses catalog/search (search('track', isrc)) instead, which is
# fast and returns album.artist.id. A name-search fallback + ISRC-overlap check
# still guards every non-ISRC resolution.
ISRC_RESOLVE_SERVICES = ('qobuz', 'tidal', 'deezer', 'applemusic')
# Below this share of a profile found in the source, a much bigger profile is
# reported as possibly mixing several same-name artists (see _warn_mixed_profile).
MIXED_PROFILE_SHARE = 0.25


def log(*a):
    print(*a, flush=True)


def call_timeout(fn, seconds, default=None, label=None):
    """Run fn() in a daemon thread and abandon it if it exceeds `seconds`.

    Some upstream API calls have no network timeout and can hang forever; this
    guarantees the tool keeps moving. A timed-out thread is left as a daemon
    (harmless; dies with the process) rather than blocking a shared pool."""
    box = {}

    def run():
        try:
            box['v'] = fn()
        except Exception as e:
            box['e'] = e

    th = threading.Thread(target=run, daemon=True)
    th.start()
    th.join(seconds)
    if th.is_alive():
        if label:
            log(f'    (timeout {seconds}s: {label})')
        return default
    if 'e' in box:
        if label:
            log(f'    (error {label}: {box["e"]})')
        return default
    return box.get('v', default)


def track_url(service, tid):
    if service == 'qobuz':
        return f'https://open.qobuz.com/track/{tid}'
    if service == 'tidal':
        return f'https://tidal.com/browse/track/{tid}'
    if service == 'deezer':
        return f'https://www.deezer.com/track/{tid}'
    if service == 'applemusic':
        return f'https://music.apple.com/us/song/{tid}'
    raise ValueError(service)


def tidal_quality(audio_quality):
    """Map a TIDAL audioQuality string to an (bit_depth, sample_rate) proxy.

    LOSSLESS is CD FLAC; HI_RES* is hi-res FLAC. HIGH/LOW are lossy (AAC), so
    they are not valid FLAC sources -> (0, 0) means 'not a FLAC candidate'.
    """
    q = (audio_quality or '').upper()
    if q in ('HI_RES_LOSSLESS', 'HI_RES'):
        return (24, 96.0)
    if q == 'LOSSLESS':
        return (16, 44.1)
    return (0, 0.0)


# --------------------------------------------------------------------------- #
# Settings / config
# --------------------------------------------------------------------------- #
def load_settings():
    try:
        with open(SETTINGS_PATH, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def abq_config(settings):
    g = (settings.get('global') or {})
    cfg = dict(g.get('artist_best_quality') or {})
    cfg.setdefault('default_quality', 'best')
    cfg.setdefault('prefer_order', list(ALL_SERVICES))
    cfg.setdefault('dedup_with_library', True)
    cfg.setdefault('library_root', '')
    cfg.setdefault('credited_albums', False)
    cfg.setdefault('own_albums_only', False)
    cfg.setdefault('verify_hires', False)
    cfg.setdefault('alternate_ties', False)
    cfg.setdefault('lyrics_folder', '')
    # keep only known services, preserve order, append any missing
    order = [s for s in cfg['prefer_order'] if s in ALL_SERVICES]
    for s in ALL_SERVICES:
        if s not in order:
            order.append(s)
    # services switched off on purpose (suspended account...): never contacted at all
    off = {str(s).strip().lower() for s in (cfg.get('disabled_services') or [])}
    order = [s for s in order if s not in off]
    # search-only services (download subscription cancelled): their catalogues are still
    # searched and joined to the list, but every song is downloaded from the others
    search = {str(s).strip().lower() for s in (cfg.get('search_only_services') or [])}
    cfg['search_only_services'] = [s for s in order if s in search]
    order = [s for s in order if s not in search]
    if not order:
        raise SystemExit('disabled_services/search_only_services leave no service to download from; '
                         'edit them in settings.json.')
    cfg['prefer_order'] = order
    return cfg


# --------------------------------------------------------------------------- #
# URL parsing
# --------------------------------------------------------------------------- #
MEDIA_SEGMENTS = ('artist', 'album', 'playlist', 'track', 'mix')


def parse_media_url(url):
    """Return (service, media_type, media_id) for a Tidal/Deezer/Qobuz link.
    media_type is one of artist/album/playlist/track/mix (mixes exist on Tidal only,
    and their id is a hex string, not a number)."""
    u = urlparse(url if '://' in url else 'https://' + url)
    service = None
    for netloc_sub, svc in NETLOC_MAP.items():
        if netloc_sub in u.netloc:
            service = svc
            break
    if not service:
        raise SystemExit(f'Unrecognised service in URL netloc: "{u.netloc}"')
    parts = [p for p in u.path.split('/') if p]
    seg = next((p for p in parts if p in MEDIA_SEGMENTS), None)
    if not seg:
        raise SystemExit(
            f'Unsupported link: {url}\n'
            f'Use an artist, album, playlist, mix or track URL.')
    idx = parts.index(seg)
    if seg == 'mix':
        if service != 'tidal':
            raise SystemExit(f'Unsupported link: {url}\nMixes only exist on Tidal.')
        mix_id = parts[idx + 1] if idx + 1 < len(parts) else ''
        if not re.fullmatch(r'[0-9A-Za-z]{10,}', mix_id):
            raise SystemExit(f'Could not extract a mix id from: {url}')
        return service, seg, mix_id
    mid = parts[idx + 1] if idx + 1 < len(parts) else None
    if not (mid and mid.isdigit()):
        nums = [p for p in parts if p.isdigit()]
        mid = nums[-1] if nums else mid
    if not mid:
        raise SystemExit(f'Could not extract a {seg} id from: {url}')
    return service, seg, str(mid)


# --------------------------------------------------------------------------- #
# Orpheus core / modules
# --------------------------------------------------------------------------- #
class Core:
    """Loads the Orpheus core and caches service modules (with raw .session)."""

    def __init__(self):
        # NB: Orpheus loads fine with modules/example present, and we only ever
        # load_module() the services we need, so we do NOT rename example aside
        # (doing so would race with a second abq/orpheus running concurrently).
        from orpheus.core import Orpheus
        self.orpheus = Orpheus()
        self._modules = {}
        self._failed = {}       # name -> error of a module that could not load (e.g. bad login)

    def module(self, name):
        if name in self._failed:
            raise self._failed[name]
        if name not in self._modules:
            log(f'  loading module: {name} ...')
            try:
                self._modules[name] = (self.orpheus.load_module(name)
                                       or self.orpheus.loaded_modules.get(name))
            except Exception as e:
                self._failed[name] = e
                raise
        return self._modules[name]

    def available(self, name):
        """Load the module now; False (logged once) when it cannot, e.g. an expired
        login, so the run carries on with the other services."""
        if name in self._failed:
            return False
        try:
            self.module(name)
            return True
        except Exception as e:
            log(f'  {name}: cannot log in ({e}); skipping {name} this run. '
                f'Fix its login in config/settings.json.')
            return False

    def session(self, name):
        return getattr(self.module(name), 'session', None)

    def close(self):
        pass


# --------------------------------------------------------------------------- #
# Discography enumeration  ->  {isrc: (track_id, bit_depth, sample_rate)}
# --------------------------------------------------------------------------- #
def _norm(s):
    """Casefold + strip accents/punctuation for tolerant name comparison."""
    s = unicodedata.normalize('NFKD', str(s or '')).encode('ascii', 'ignore').decode('ascii')
    return ' '.join(''.join(c if c.isalnum() else ' ' for c in s.lower()).split())


def _track_artist_ids(track, service):
    ids = set()
    if service == 'qobuz':
        p = track.get('performer') or {}
        if p.get('id') is not None:
            ids.add(str(p['id']))
        for a in (track.get('artists') or []):
            if isinstance(a, dict) and a.get('id') is not None:
                ids.add(str(a['id']))
    elif service == 'tidal':
        arts = track.get('artists') or ([track.get('artist')] if track.get('artist') else [])
        for a in arts:
            if isinstance(a, dict) and a.get('id') is not None:
                ids.add(str(a['id']))
    elif service == 'deezer':
        if track.get('ART_ID') is not None:
            ids.add(str(track['ART_ID']))
        for a in (track.get('ARTISTS') or []):
            if isinstance(a, dict) and a.get('ART_ID') is not None:
                ids.add(str(a['ART_ID']))
    elif service == 'applemusic':
        for a in _apple_rel_artists(track):
            if a.get('id') is not None:
                ids.add(str(a['id']))
    return ids


def _apple_rel_artists(obj):
    """Apple Music song/album -> its relationships.artists entries."""
    return [a for a in (((obj.get('relationships') or {}).get('artists') or {}).get('data') or [])
            if isinstance(a, dict)]


def _track_artist_names(track, service):
    names = set()
    if service == 'qobuz':
        p = track.get('performer') or {}
        if p.get('name'):
            names.add(p['name'])
        for a in (track.get('artists') or []):
            if isinstance(a, dict) and a.get('name'):
                names.add(a['name'])
        perf = track.get('performers')
        if isinstance(perf, str):
            # "Name, MainArtist, Composer - Name2, Producer": only credits that
            # PERFORM count; composers/producers/engineers are not the artist.
            for chunk in perf.split(' - '):
                parts = [x.strip() for x in chunk.split(',')]
                nm, roles = parts[0], {_norm(r).replace(' ', '') for r in parts[1:] if r}
                if nm and (not roles or roles & {'mainartist', 'featuredartist', 'artist',
                                                 'primaryartist', 'performer', 'associatedperformer'}):
                    names.add(nm)
    elif service == 'tidal':
        arts = track.get('artists') or ([track.get('artist')] if track.get('artist') else [])
        for a in arts:
            if isinstance(a, dict) and a.get('name'):
                names.add(a['name'])
    elif service == 'deezer':
        if track.get('ART_NAME'):
            names.add(track['ART_NAME'])
        for a in (track.get('ARTISTS') or []):
            if isinstance(a, dict) and a.get('ART_NAME'):
                names.add(a['ART_NAME'])
    elif service == 'applemusic':
        for a in _apple_rel_artists(track):
            if (a.get('attributes') or {}).get('name'):
                names.add(a['attributes']['name'])
    return {_norm(n) for n in names if n}


_GENERIC_NAME_TOKENS = {'the', 'and', 'his', 'her', 'y', 'e', 'el', 'la', 'los', 'las', 'de', 'del',
                        'trio', 'duo', 'band', 'orchestra', 'orquesta', 'quartet', 'quintet',
                        'sextet', 'ensemble', 'group', 'grupo', 'sound', 'sounds'}


def _name_matches(target_norm, name_norm):
    """Strict-ish artist-name match. Accepts the same name, or an alias entity whose
    tokens CONTAIN the whole target name ('Nat King Cole' vs 'Nat King Cole Trio').
    A single-token target only matches when the extra tokens are generic band words
    ('the', 'trio', 'band'...), so 'Prince' != 'Prince Royce'. Sharing just a first
    name ('Marc Anthony' vs 'Marc Cohn', 'Bad Bunny' vs 'Bad Gyal') is NOT a match."""
    if not target_norm or not name_norm:
        return False
    if target_norm == name_norm:
        return True
    tt = target_norm.split()
    nt = name_norm.split()
    small, big = (tt, nt) if len(tt) <= len(nt) else (nt, tt)
    sset, bset = set(small), set(big)
    if not sset <= bset:
        return False
    if len(small) >= 2:
        return True
    return (bset - sset) <= _GENERIC_NAME_TOKENS


def _artist_on_track(track, service, artist_id, artist_name=None):
    """True if the target artist actually performs on this track. Keeps the track
    when it matches by artist **id** or by a tolerant **name** match (robust to a
    service's variant artist ids/aliases, e.g. Deezer tagging 'Nat King Cole Trio'
    with a different ART_ID). Filters out other artists' tracks that ride along on
    compilations / Various-Artists albums."""
    if str(artist_id) in _track_artist_ids(track, service):
        return True
    names = _track_artist_names(track, service)
    if artist_name and names:
        tn = _norm(artist_name)
        if any(_name_matches(tn, n) for n in names):
            return True
    if not names and not _track_artist_ids(track, service):
        return True  # no artist data on the track -> don't over-filter
    return False


def _album_artist_ids(album_obj, service):
    """Artist id(s) credited to the whole album (not per track)."""
    ids = set()
    if not isinstance(album_obj, dict):
        return ids
    if service in ('qobuz', 'tidal'):
        a = album_obj.get('artist') or {}
        if a.get('id') is not None:
            ids.add(str(a['id']))
        for x in (album_obj.get('artists') or []):
            if isinstance(x, dict) and x.get('id') is not None:
                ids.add(str(x['id']))
    elif service == 'deezer':
        d = album_obj.get('DATA') if isinstance(album_obj.get('DATA'), dict) else album_obj
        if d.get('ART_ID') is not None:
            ids.add(str(d['ART_ID']))
        for x in (d.get('ARTISTS') or []):
            if isinstance(x, dict) and x.get('ART_ID') is not None:
                ids.add(str(x['ART_ID']))
    elif service == 'applemusic':
        ids |= {str(a['id']) for a in _apple_rel_artists(album_obj) if a.get('id') is not None}
    return ids


def fetch_album_retry(fn, seconds, label, attempts=3, wait=3.0):
    """call_timeout with retries: a transient timeout/hiccup on a slow API or NAS
    must not silently drop an album from the union (that loses a real FLAC source
    for the whole artist run). Returns the result, or None after all attempts."""
    for n in range(1, attempts + 1):
        res = call_timeout(fn, seconds, default=None, label=label)
        if res:
            return res
        if n < attempts:
            time.sleep(wait)
    return None


_FAILED_ALBUMS_TOTAL = [0]   # running count of albums that could not be read this process


def _report_failed_albums(service, failed):
    _FAILED_ALBUMS_TOTAL[0] += len(failed or ())
    if failed:
        shown = ', '.join(str(a) for a in failed[:20])
        more = f' … (+{len(failed) - 20})' if len(failed) > 20 else ''
        log(f'  ⚠️ {service}: {len(failed)} album(s) could NOT be read after retries '
            f'-> excluded from the union (may lose FLAC sources): {shown}{more}')


# Tracks skipped at enumeration because they are not yet streamable (pre-release /
# embargoed). Collected per run -- abq runs as a fresh process per artist, so this
# starts empty each run -- and written to config/abq_pendientes.csv at the end so
# they can be revisited after their release date.
_PRERELEASE = []  # list of (service, isrc, available_from, title)
_TITLES = {}      # isrc -> track title, captured during enumeration for the pendientes log
_SONGS = {}       # isrc -> (artist, title) as some service lists it, for services searched by text
_SONG_ALBUMS = {} # isrc -> album titles the services list it on, same use
# What a service says about a track, to recognise a song the library already has under
# another ISRC before planning it: (artist, title, seconds, explicit, live).
_FACTS = {}       # (service, track_id) -> facts
_ISRC_FACTS = {}  # isrc -> facts of the first service that listed it (live if any says so)


def _seconds(value):
    """Seconds from a number or an ISO 8601 duration ("PT4M1S"); 0 when unknown."""
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        m = re.fullmatch(r'PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?', str(value))
        return sum(float(g or 0) * k for g, k in zip(m.groups(), (3600, 60, 1))) if m else 0.0


def _note_facts(service, track_id, isrc, artist, title, version, seconds, explicit, album):
    """Keep a track's facts; incomplete ones are dropped (the downloader still checks it).
    The title is built as the service's module names the downloaded file."""
    from orpheus.audio_evidence import is_live
    seconds = _seconds(seconds)
    if not (track_id and isrc and artist and title and album and seconds > 0) or explicit is None:
        return
    if version:
        title = f'{title} ({version})'
    live = is_live(os.path.join(re.sub(r'[\\/]', ' ', album), re.sub(r'[\\/]', ' ', title)))
    facts = (artist, title, seconds, bool(explicit), live)
    _FACTS[(service, str(track_id))] = facts
    isrc = isrc.strip().upper()
    first = _ISRC_FACTS.setdefault(isrc, facts)
    if live and not first[4]:
        _ISRC_FACTS[isrc] = first[:4] + (True,)


def _note_tidal(track, isrc):
    """Facts from a TIDAL account (v1) track row."""
    arts = track.get('artists') or [track.get('artist') or {}]
    _note_facts('tidal', track.get('id'), isrc, arts[0].get('name'), track.get('title'), track.get('version'),
                track.get('duration'), track.get('explicit'), (track.get('album') or {}).get('title'))


def _note_deezer(row, isrc, album=None):
    """Facts from a Deezer account (gw-light) track row."""
    arts = row.get('ARTISTS') or [row]
    explicit = row.get('EXPLICIT_LYRICS')
    _note_facts('deezer', row.get('SNG_ID'), isrc, arts[0].get('ART_NAME'), row.get('SNG_TITLE'),
                row.get('VERSION'), row.get('DURATION'), None if explicit is None else str(explicit) == '1',
                row.get('ALB_TITLE') or album)


def _note_qobuz(track, isrc, album):
    """Facts from a Qobuz track row."""
    title = (track.get('title') or '').rstrip()
    if track.get('work'):
        title = f"{track['work']} - {title}"
    name = album.get('title') or ''
    if album.get('version'):
        name = f"{name} ({album['version']})"
    _note_facts('qobuz', track.get('id'), isrc, (track.get('performer') or {}).get('name'), title,
                track.get('version'), track.get('duration'), track.get('parental_warning'), name)


def _note_apple(song, isrc):
    """Facts from an Apple Music catalog song."""
    at = song.get('attributes') or {}
    arts = _apple_rel_artists(song)
    artist = ((arts[0].get('attributes') or {}).get('name') if arts else None) or at.get('artistName')
    _note_facts('applemusic', song.get('id'), isrc, artist, at.get('name'), None,
                (at.get('durationInMillis') or 0) // 1000, at.get('contentRating') == 'explicit',
                at.get('albumName'))


# Recordings a service lists for the artist but cannot serve (pulled from TIDAL): it is
# not offered as their source, but they are still looked up on the other services.
_ORPHAN_ISRCS = set()
# (service, ISRC) -> artist names that service credits for the candidate it offered
# by ISRC lookup; used to reject recordings credited to a differently named artist.
_CAND_NAMES = {}
_CREDIT_SPLIT = re.compile(r'\s*(?:,|&|\+|/|\bfeat\.?|\bft\.?|\bfeaturing\b|\bwith\b|\bx\b|\by\b|\band\b)\s*', re.I)


_TITLE_FEAT = re.compile(r'[(\[]\s*(?:feat\.?|ft\.?|featuring|with|con)\s+([^)\]]+)[)\]]', re.I)
# Unbracketed form ('Aqui feat. Maria Jose', 'Aqui ft. X - Single'); only the explicit
# feat words here, since a bare 'with' / 'con' is ordinary title text.
_TITLE_FEAT_BARE = re.compile(r'\b(?:feat\.?|ft\.?|featuring)\s+([^()\[\]]+?)(?=\s+-\s+|\s*[(\[]|$)', re.I)


def _title_feats(*titles):
    # Guests named in a track or album/single title, e.g. 'Aqui (feat. Maria Jose)'
    # -> ['Maria Jose']. Apple and others often credit only the lead artist and put
    # the guests there instead.
    out = []
    for t in titles:
        out += _TITLE_FEAT.findall(t or '')
        out += _TITLE_FEAT_BARE.findall(_TITLE_FEAT.sub(' ', t or ''))
    return [x.strip() for x in out if x.strip()]


def _qobuz_performers(text):
    # Artist names from Qobuz's 'performers' text ("Esto es FA, MainArtist - Soledad,
    # MainArtist, AssociatedPerformer - ..."), keeping the performing roles only.
    out = []
    for part in (text or '').split(' - '):
        bits = [b.strip() for b in part.split(',')]
        if len(bits) > 1 and any(r in ('MainArtist', 'FeaturedArtist', 'AssociatedPerformer', 'Performer')
                                 for r in bits[1:]):
            out.append(bits[0])
    return out


def _credited_to(target_norm, names):
    # True when one of the credited names (or a part of a joint credit such as
    # "RUGGERO, Oscu & Migrantes") is the target artist.
    for n in names or []:
        if _name_matches(target_norm, _norm(n)):
            return True
        if any(_name_matches(target_norm, _norm(part)) for part in _CREDIT_SPLIT.split(n or '') if part):
            return True
    return False


def _fmt_avail(v):
    """Best-effort YYYY-MM-DD from a unix ts (qobuz) or ISO/date string (tidal/deezer)."""
    if v in (None, ''):
        return ''
    if isinstance(v, (int, float)):
        try:
            return time.strftime('%Y-%m-%d', time.gmtime(int(v)))
        except Exception:
            return str(v)
    return str(v)[:10]


def append_pendientes(rows):
    """Append rows (dicts) to config/abq_pendientes.csv, writing a header when new.
    Never raises into the caller: a failed log write must not fail a download run."""
    if not rows:
        return
    import csv
    path = os.path.join(CONFIG_DIR, 'abq_pendientes.csv')
    cols = ['date', 'source', 'artist', 'title', 'isrc', 'reason', 'tried', 'available_from']
    try:
        new = not os.path.exists(path)
        # utf-8-sig (BOM) when creating the file so Excel reads CJK / accents
        # correctly; plain utf-8 when appending so the BOM is written exactly once.
        with open(path, 'a', newline='', encoding='utf-8-sig' if new else 'utf-8') as f:
            w = csv.DictWriter(f, fieldnames=cols)
            if new:
                w.writeheader()
            for r in rows:
                w.writerow({c: r.get(c, '') for c in cols})
        log(f'  [pendientes] logged {len(rows)} track(s) -> {path}')
    except Exception as e:
        log(f'  [pendientes] could not write CSV: {e}')


def enumerate_qobuz(session, artist_id, credited, max_albums=0, artist_filter=True,
                    own_albums_only=False, artist_name=None):
    out = {}
    skipped = 0
    skipped_albums = 0
    failed_albums = []
    unavailable = 0
    artist = call_timeout(lambda: session.get_artist(str(artist_id)), 60,
                          default=None, label='qobuz get_artist')
    if not artist:
        log('  qobuz: get_artist failed/empty')
        return out
    albums = (artist.get('albums') or {}).get('items') or []
    _LAST_ALBUM_IDS[('qobuz', str(artist_id))] = sorted(
        str(a.get('id')) for a in albums if a.get('id') is not None)
    if max_albums:
        albums = albums[:max_albums]
    log(f'  qobuz: {len(albums)} albums')
    for alb in albums:
        aid = alb.get('id')
        if aid is None:
            continue
        data = fetch_album_retry(lambda: session.get_album(str(aid)), 45, f'qobuz album {aid}')
        if not data:
            failed_albums.append(aid)
            continue
        if own_albums_only:
            aids = _album_artist_ids(data, 'qobuz')
            if aids and str(artist_id) not in aids:
                skipped_albums += 1
                continue
        bd = data.get('maximum_bit_depth') or 16
        sr = data.get('maximum_sampling_rate') or 44.1
        if not data.get('hires_streamable', False):
            bd, sr = min(bd, 16), min(sr, 44.1)
        for tr in (data.get('tracks') or {}).get('items') or []:
            isrc = (tr.get('isrc') or '').strip().upper()
            tid = tr.get('id')
            if not (isrc and tid is not None):
                continue
            if tr.get('streamable') is False:  # pre-release/embargoed (streamable_at future) or pulled
                unavailable += 1
                _PRERELEASE.append(('qobuz', isrc, _fmt_avail(tr.get('streamable_at')), tr.get('title') or ''))
                continue
            if artist_filter and not _artist_on_track(tr, 'qobuz', artist_id, artist_name):
                skipped += 1
                continue
            _TITLES.setdefault(isrc, tr.get('title') or '')
            _note_qobuz(tr, isrc, data)
            _keep_best(out, isrc, (str(tid), int(bd), float(sr)))
        time.sleep(0.1)
    if skipped_albums:
        log(f'  qobuz: skipped {skipped_albums} album(s) not credited to this artist')
    if skipped:
        log(f'  qobuz: skipped {skipped} track(s) not performed by this artist')
    if unavailable:
        log(f'  qobuz: skipped {unavailable} track(s) not yet streamable (pre-release/unavailable)')
    _report_failed_albums('qobuz', failed_albums)
    return out


# --------------------------------------------------------------------------- #
# Tidal metadata via the app-level GUEST token (client_credentials, NO user
# account). Keeps the whole artist enumeration off the user's Tidal account;
# downloads still use the authenticated module. Proven (parity test) to return the
# same ISRCs + FLAC quality as the account view.
# --------------------------------------------------------------------------- #
_TIDAL_GUEST = {'tok': None, 'cfg': None}
_TIDAL_CC = 'US'


def _tidal_guest_cfg():
    if _TIDAL_GUEST['cfg'] is None:
        try:
            with open(os.path.join(CONFIG_DIR, 'settings.json'), encoding='utf-8') as f:
                _TIDAL_GUEST['cfg'] = json.load(f)['modules']['tidal']
        except Exception:
            _TIDAL_GUEST['cfg'] = {}
    return _TIDAL_GUEST['cfg']


def _tidal_guest_auth():
    """App-level client_credentials token (no user login). Returns it, or None if
    guest creds are missing / auth fails (caller then falls back to the account)."""
    cfg = _tidal_guest_cfg()
    tok, sec = cfg.get('guest_token'), cfg.get('guest_secret')
    if not (tok and sec):
        return None
    try:
        r = requests.post('https://auth.tidal.com/v1/oauth2/token',
                          data={'client_id': tok, 'client_secret': sec,
                                'grant_type': 'client_credentials'},
                          headers={'User-Agent': 'Mozilla/5.0', 'Origin': 'https://tidal.com'},
                          timeout=30)
        r.raise_for_status()
        _TIDAL_GUEST['tok'] = r.json()['access_token']
        return _TIDAL_GUEST['tok']
    except Exception:
        return None


# Retry policy modelled on TIDAL's own web SDK (@tidal-music/api, retry.ts):
# delay = min(base * 2**n * jitter, cap), jitter in [0.8, 1), so parallel/looping
# callers don't hit the rate limit again in lockstep. (base s, cap s, max retries)
_TIDAL_RETRY = {
    'status': (0.5, 16.0, 5),    # 429 / 5xx  (SDK: 3 retries; abq favours completeness)
    'network': (1.0, 16.0, 10),  # connection errors / bad bodies (SDK default)
    'timeout': (8.0, 32.0, 3),   # read timeouts (SDK default; each attempt already waited 45 s)
}


def _tidal_backoff(base, cap, n):
    return min(base * 2 ** n * (0.8 + random.random() * 0.2), cap)


def _tidal_guest_get(path):
    """GET a v2 path with the guest token. Robust: refreshes on 401 and backs off /
    retries on 429 or 5xx so a transient rate-limit never silently drops an album
    (that would lose tracks -- unacceptable for a quality-first library)."""
    if not _TIDAL_GUEST['tok'] and _tidal_guest_auth() is None:
        return None
    retries = {'status': 0, 'network': 0, 'timeout': 0}
    reauthed = False
    while True:
        try:
            r = requests.get('https://openapi.tidal.com/v2' + path,
                             headers={'Authorization': f'Bearer {_TIDAL_GUEST["tok"]}',
                                      'accept': 'application/vnd.api+json'}, timeout=45)
        except requests.Timeout:
            kind = 'timeout'
        except requests.RequestException:
            kind = 'network'
        else:
            if r.status_code == 401 and not reauthed:
                reauthed = True  # token expired: renew once, then retry
                if _tidal_guest_auth() is None:
                    return None
                continue
            if r.status_code == 429 or 500 <= r.status_code < 600:
                kind = 'status'
            elif r.status_code >= 400:
                return None  # other 4xx (bad path, 404...): retrying won't help
            else:
                try:
                    return r.json()
                except ValueError:
                    kind = 'network'  # truncated / non-JSON body
        base, cap, max_retries = _TIDAL_RETRY[kind]
        n = retries[kind]
        if n >= max_retries:
            return None
        retries[kind] = n + 1
        time.sleep(_tidal_backoff(base, cap, n))


def _tidal_guest_pages(path, cap=300):
    seen = set()
    while path and path not in seen and len(seen) < cap:
        seen.add(path)
        j = _tidal_guest_get(path)
        if j is None:
            break
        yield j
        path = (j.get('links') or {}).get('next')
        time.sleep(0.03)


def _tidal_guest_quality(media_tags):
    """(bit_depth, sample_rate) proxy from the catalog media tags. The account is
    hi-res capable (downloads 24/96 with the token), so report real hi-res — the
    guest v2 mediaTags are actually MORE accurate about hi-res availability than the
    authenticated album-listing's audioQuality field. Matches tidal_quality()."""
    tags = set(media_tags or [])
    if 'HIRES_LOSSLESS' in tags:
        return (24, 96.0)
    if 'LOSSLESS' in tags:
        return (16, 44.1)
    return (0, 0.0)  # lossy -> not a FLAC source


# ISRC lookups via the guest token: GET /tracks?filter[isrc]=... (THIRD_PARTY tier,
# client-credentials). Per the TIDAL API reference: up to 20 ISRCs per request
# (filter[isrc] maxItems); with several ISRCs ONE track per ISRC is returned without
# pagination, with a single ISRC every track (all versions) is returned, paginated.
# The one track a batch returns may be a lossless or lossy copy while another
# version of the same recording is hi-res, so a batch result is trusted only when
# it is already the best possible (streamable HIRES) or the ISRC is absent; any other
# ISRC is re-checked alone to see all its versions. Everything here is guest-token
# traffic: no account (v1) request per ISRC, which matters for big playlists.
_TIDAL_MISS = object()   # guest lookup unavailable/failed -> caller uses the account session
_TIDAL_ISRC_CACHE = {}   # ISRC -> (track_id, bit_depth, sample_rate, artist_id) | None (not on Tidal)
# ISRCs whose guest answer has FLAC versions but no availability field at all. That
# usually means pulled, but not always (Average White Band "Volume VIII" streams fine
# on the account), so the account decides for these.
_TIDAL_UNSURE = set()
_TIDAL_ISRC_BATCH = 20
_TIDAL_TRACK_NAMES = {}  # track_id -> credited artist names (guest ISRC lookups)


def _tidal_guest_isrc_query(isrcs):
    """One /tracks?filter[isrc]=... lookup, following pagination (single ISRC).
    Returns {ISRC: [(track_id, bd, sr, artist_id, streamable), ...]}, or None if
    any page failed (an incomplete answer must not be read as "absent")."""
    query = urlencode([('countryCode', _TIDAL_CC), ('include', 'artists,albums')]
                      + [('filter[isrc]', i) for i in isrcs], safe='[]')
    path, seen, out = f'/tracks?{query}', set(), {}
    while path and path not in seen and len(seen) < 20:
        seen.add(path)
        j = _tidal_guest_get(path)
        if j is None:
            return None
        names = {x.get('id'): (x.get('attributes') or {}).get('name')
                 for x in j.get('included') or [] if x.get('type') == 'artists'}
        albums = {x.get('id'): (x.get('attributes') or {}).get('title')
                  for x in j.get('included') or [] if x.get('type') == 'albums'}
        for t in j.get('data') or []:
            at = t.get('attributes') or {}
            isrc = (at.get('isrc') or '').strip().upper()
            if not isrc or t.get('id') in (None, ''):
                continue
            bd, sr = _tidal_guest_quality(at.get('mediaTags'))
            arts = ((t.get('relationships') or {}).get('artists') or {}).get('data') or []
            _TIDAL_TRACK_NAMES[str(t['id'])] = [names.get(a.get('id')) or '' for a in arts
                                               ] + _title_feats(at.get('title'), at.get('version'))
            art_id = str(arts[0]['id']) if arts and arts[0].get('id') else None
            _note_song(isrc, names.get(arts[0].get('id')) if arts else None, at.get('title'), at.get('version'))
            albs = ((t.get('relationships') or {}).get('albums') or {}).get('data') or []
            _note_facts('tidal', t['id'], isrc, names.get(arts[0].get('id')) if arts else None, at.get('title'),
                        at.get('version'), at.get('duration'), at.get('explicit'),
                        albums.get(albs[0].get('id')) if albs else None)
            avail = at.get('availability')  # None: unknown (absent field), see _TIDAL_UNSURE
            out.setdefault(isrc, []).append((str(t['id']), bd, sr, art_id,
                                             None if avail is None else 'STREAM' in avail))
        path = (j.get('links') or {}).get('next')
        if path:
            time.sleep(0.03)
    return out


def _tidal_best_version(versions):
    """(track_id, bd, sr, artist_id) of the best streamable FLAC version, or
    (None, 0, 0.0, artist_id) when none is (lossy only / not streamable); None
    when there are no versions at all (not on Tidal)."""
    if not versions:
        return None
    art_id = next((v[3] for v in versions if v[3]), None)
    flac = [v for v in versions if v[1] and v[4] is True]
    if not flac:
        return (None, 0, 0.0, art_id)
    tid, bd, sr = max(flac, key=lambda v: (v[1], v[2]))[:3]
    return (tid, bd, sr, art_id)


def _tidal_guest_isrc_fetch(isrcs):
    """Look up ISRCs not yet cached: 20 per request, then each ISRC whose batch
    answer is not already a streamable hi-res version alone (all its versions).
    A failed request leaves its ISRCs uncached, so they fall back to the account."""
    todo = [i for i in dict.fromkeys((x or '').strip().upper() for x in isrcs)
            if i and i not in _TIDAL_ISRC_CACHE]
    if not todo or not (_TIDAL_GUEST['tok'] or _tidal_guest_auth()):
        return
    failed = 0
    for n in range(0, len(todo), _TIDAL_ISRC_BATCH):
        chunk = todo[n:n + _TIDAL_ISRC_BATCH]
        found = _tidal_guest_isrc_query(chunk)
        if found is None:
            failed += len(chunk)
            continue
        for i in chunk:
            best = _tidal_best_version(found.get(i))
            if len(chunk) > 1 and best is not None and best[1] < 24:
                alone = _tidal_guest_isrc_query([i])  # every version of this recording
                if alone is None:
                    failed += 1
                    continue
                best = _tidal_best_version(alone.get(i) or found.get(i))
            _TIDAL_ISRC_CACHE[i] = best
            versions = found.get(i) or []
            if best is not None and not best[1] and any(v[1] and v[4] is None for v in versions):
                _TIDAL_UNSURE.add(i)
    if failed:
        log(f'  ⚠️ tidal: guest ISRC lookup failed for {failed} ISRC(s) -> using the account for them')


def _tidal_guest_isrc(isrc):
    """Cached guest result for one ISRC: a tuple, None (not on Tidal), or _TIDAL_MISS."""
    if isrc not in _TIDAL_ISRC_CACHE:
        _tidal_guest_isrc_fetch([isrc])
    return _TIDAL_ISRC_CACHE.get(isrc, _TIDAL_MISS)


def enumerate_tidal(session, artist_id, credited, max_albums=0, artist_filter=True,
                    own_albums_only=False, artist_name=None):
    """Enumerate a Tidal artist via the GUEST token (no account impact). Same
    behavior/return as the authenticated path (artist_filter, streamable filter,
    _TITLES). Falls back to the account session if the guest token is unavailable."""
    if _tidal_guest_auth() is None:
        log('  tidal: guest token unavailable -> authenticated session')
        return _enumerate_tidal_auth(session, artist_id, credited, max_albums,
                                     artist_filter, own_albums_only, artist_name)
    out = {}
    skipped = skipped_albums = unavailable = pulled = 0
    failed_albums = []
    album_ids, alb_artist_ids, alb_date, alb_title = [], {}, {}, {}
    # include=albums.artists (not just albums): per the TIDAL API reference a
    # relationship is only present on an included resource when its path is named
    # in `include`, so with include=albums the albums carry no `artists` and
    # own_albums_only could never skip anything. The nested path embeds the albums too.
    for j in _tidal_guest_pages(
            f'/artists/{artist_id}/relationships/albums?countryCode={_TIDAL_CC}&include=albums.artists'):
        by_id = {a['id']: a for a in j.get('included', []) if a.get('type') == 'albums'}
        for ref in j.get('data', []):
            aid = ref.get('id')
            if not aid:
                continue
            album_ids.append(aid)
            at = (by_id.get(aid) or {}).get('attributes') or {}
            alb_date[aid] = at.get('releaseDate') or ''
            alb_title[aid] = at.get('title') or ''
            arts = (((by_id.get(aid) or {}).get('relationships') or {}).get('artists') or {}).get('data') or []
            alb_artist_ids[aid] = {str(a.get('id')) for a in arts if a.get('id')}
    album_ids = list(dict.fromkeys(album_ids))
    _LAST_ALBUM_IDS[('tidal', str(artist_id))] = sorted(str(x) for x in album_ids)
    if max_albums:
        album_ids = album_ids[:max_albums]
    log(f'  tidal: {len(album_ids)} albums/EPs (guest metadata, no account)')
    for aid in album_ids:
        if own_albums_only:
            aids = alb_artist_ids.get(aid) or set()
            if aids and str(artist_id) not in aids:
                skipped_albums += 1
                continue
        got_any = False
        for j in _tidal_guest_pages(
                f'/albums/{aid}/relationships/items?countryCode={_TIDAL_CC}&include=items.artists'):
            got_any = True
            names = {x.get('id'): (x.get('attributes') or {}).get('name')
                     for x in j.get('included', []) if x.get('type') == 'artists'}
            for t in j.get('included', []):
                if t.get('type') != 'tracks':
                    continue
                at = t.get('attributes') or {}
                isrc = (at.get('isrc') or '').strip().upper()
                tid = t.get('id')
                bd, sr = _tidal_guest_quality(at.get('mediaTags'))
                if not (isrc and tid and bd):  # bd==0 -> lossy, not a FLAC source
                    continue
                avail = at.get('availability')
                if avail is not None and 'STREAM' not in avail:  # explicitly not streamable (pre-release)
                    unavailable += 1
                    _PRERELEASE.append(('tidal', isrc, _fmt_avail(alb_date.get(aid)), at.get('title') or ''))
                    continue
                if artist_filter:
                    # Same rule as _artist_on_track: keep on id OR a tolerant NAME
                    # match (variant credits like "Heart with the ... Horns") OR when
                    # the track carries no artist data. Filters other artists' tracks
                    # riding along on VA/compilation albums.
                    tarts = (((t.get('relationships') or {}).get('artists') or {}).get('data')) or []
                    tids = {str(a.get('id')) for a in tarts if a.get('id')}
                    keep = str(artist_id) in tids
                    if not keep and artist_name:
                        tn = _norm(artist_name)
                        keep = any(nm and _name_matches(tn, _norm(nm))
                                   for nm in (names.get(a.get('id')) for a in tarts))
                    if not keep and not tids:  # no artist data -> don't over-filter
                        keep = True
                    if not keep:
                        skipped += 1
                        continue
                _TITLES.setdefault(isrc, at.get('title') or '')
                if avail is None:
                    # No availability at all: the guest catalog still lists it but the
                    # account API answers 404 "not found" (pulled/replaced releases).
                    pulled += 1
                    _ORPHAN_ISRCS.add(isrc)
                    continue
                first = (((t.get('relationships') or {}).get('artists') or {}).get('data') or [{}])[0]
                _note_facts('tidal', tid, isrc, names.get(first.get('id')), at.get('title'), at.get('version'),
                            at.get('duration'), at.get('explicit'), alb_title.get(aid))
                _keep_best(out, isrc, (str(tid), bd, sr))
        if not got_any:
            failed_albums.append(aid)
        time.sleep(0.03)
    if skipped_albums:
        log(f'  tidal: skipped {skipped_albums} album(s) not credited to this artist')
    if skipped:
        log(f'  tidal: skipped {skipped} track(s) not performed by this artist')
    if unavailable:
        log(f'  tidal: skipped {unavailable} track(s) not yet streamable (pre-release/unavailable)')
    if pulled:
        log(f'  tidal: skipped {pulled} track(s) no longer available (pulled/replaced releases)')
    _report_failed_albums('tidal', failed_albums)
    return out


def _enumerate_tidal_auth(session, artist_id, credited, max_albums=0, artist_filter=True,
                          own_albums_only=False, artist_name=None):
    """Fallback: enumerate Tidal via the AUTHENTICATED account session (used only
    when the guest token is unavailable)."""
    out = {}
    skipped = 0
    skipped_albums = 0
    failed_albums = []
    unavailable = 0
    album_ids = []
    alb_artist_ids = {}  # album id -> set of album-artist ids (from the listing)
    for fn in ('get_artist_albums', 'get_artist_albums_ep_singles'):
        res = call_timeout(lambda fn=fn: getattr(session, fn)(str(artist_id)), 45,
                           default=None, label=f'tidal {fn}') or {}
        for it in (res.get('items') or []):
            if it.get('id') is not None:
                album_ids.append(it.get('id'))
                alb_artist_ids[str(it.get('id'))] = _album_artist_ids(it, 'tidal')
    album_ids = list(dict.fromkeys(album_ids))
    _LAST_ALBUM_IDS[('tidal', str(artist_id))] = sorted(str(x) for x in album_ids)
    if max_albums:
        album_ids = album_ids[:max_albums]
    log(f'  tidal: {len(album_ids)} albums/EPs')
    for aid in album_ids:
        if own_albums_only:
            aids = alb_artist_ids.get(str(aid)) or set()
            if aids and str(artist_id) not in aids:
                skipped_albums += 1
                continue
        res = fetch_album_retry(lambda: session.get_album_items_all(str(aid)), 60, f'tidal album {aid}')
        if not res:
            failed_albums.append(aid)
            continue
        for row in res.get('items') or []:
            item = row.get('item') if isinstance(row, dict) and 'item' in row else row
            if not isinstance(item, dict):
                continue
            isrc = (item.get('isrc') or '').strip().upper()
            tid = item.get('id')
            bd, sr = tidal_quality(item.get('audioQuality'))
            if not (isrc and tid is not None and bd):  # bd==0 -> lossy, not a FLAC source
                continue
            if item.get('streamReady') is False:  # pre-release (streamStartDate future) or pulled
                unavailable += 1
                _PRERELEASE.append(('tidal', isrc, _fmt_avail(item.get('streamStartDate')), item.get('title') or ''))
                continue
            if artist_filter and not _artist_on_track(item, 'tidal', artist_id, artist_name):
                skipped += 1
                continue
            _TITLES.setdefault(isrc, item.get('title') or '')
            _note_tidal(item, isrc)
            _keep_best(out, isrc, (str(tid), bd, sr))
        time.sleep(0.1)
    if skipped_albums:
        log(f'  tidal: skipped {skipped_albums} album(s) not credited to this artist')
    if skipped:
        log(f'  tidal: skipped {skipped} track(s) not performed by this artist')
    if unavailable:
        log(f'  tidal: skipped {unavailable} track(s) not yet streamable (pre-release/unavailable)')
    _report_failed_albums('tidal', failed_albums)
    return out


def enumerate_deezer(session, artist_id, credited, max_albums=0, artist_filter=True,
                     own_albums_only=False, artist_name=None):
    out = {}
    skipped = 0
    skipped_albums = 0
    failed_albums = []
    unavailable = 0
    lossy = 0
    album_ids, start, page = [], 0, 200
    while True:
        batch = call_timeout(
            lambda start=start: session.get_artist_album_ids(str(artist_id), start, page, credited),
            45, default=None, label='deezer discography')
        if not batch:
            break
        album_ids += [str(a) for a in batch]
        if len(batch) < page:
            break
        start += page
    album_ids = list(dict.fromkeys(album_ids))
    _LAST_ALBUM_IDS[('deezer', str(artist_id))] = sorted(album_ids)
    if max_albums:
        album_ids = album_ids[:max_albums]
    log(f'  deezer: {len(album_ids)} albums')
    missing_isrc = 0
    for aid in album_ids:
        album = fetch_album_retry(lambda: session.get_album(str(aid)), 30, f'deezer album {aid}')
        if not album:
            failed_albums.append(aid)
            continue
        if own_albums_only:
            aids = _album_artist_ids(album, 'deezer')
            if aids and str(artist_id) not in aids:
                skipped_albums += 1
                continue
        for tr in (album.get('SONGS') or {}).get('data') or []:
            isrc = (tr.get('ISRC') or '').strip().upper()
            tid = tr.get('SNG_ID')
            if tid is None:
                continue
            if not isrc:
                missing_isrc += 1
                continue
            if (tr.get('RIGHTS') or {}).get('STREAM_SUB_AVAILABLE') is False:  # not streamable on sub (pre-release/pulled)
                unavailable += 1
                _PRERELEASE.append(('deezer', isrc, _fmt_avail((tr.get('RIGHTS') or {}).get('STREAM_SUB') or tr.get('DATE_START')), tr.get('SNG_TITLE') or ''))
                continue
            if artist_filter and not _artist_on_track(tr, 'deezer', artist_id, artist_name):
                skipped += 1
                continue
            if str(tr.get('FILESIZE_FLAC', '')) == '0':  # Deezer has no FLAC of this one
                lossy += 1
                continue
            _TITLES.setdefault(isrc, tr.get('SNG_TITLE') or '')
            _note_deezer(tr, isrc, (album.get('DATA') or {}).get('ALB_TITLE'))
            _keep_best(out, isrc, (str(tid), 16, 44.1))  # Deezer FLAC = 16/44.1
        time.sleep(0.1)
    if skipped_albums:
        log(f'  deezer: skipped {skipped_albums} album(s) not credited to this artist')
    if missing_isrc:
        log(f'  deezer: {missing_isrc} tracks had no ISRC in album data (skipped for discovery)')
    if skipped:
        log(f'  deezer: skipped {skipped} track(s) not performed by this artist')
    if unavailable:
        log(f'  deezer: skipped {unavailable} track(s) not yet streamable (pre-release/unavailable)')
    if lossy:
        log(f'  deezer: skipped {lossy} track(s) without FLAC on Deezer')
    _report_failed_albums('deezer', failed_albums)
    return out


def enumerate_applemusic(session, artist_id, credited, max_albums=0, artist_filter=True,
                         own_albums_only=False, artist_name=None):
    """Apple Music discography -> {ISRC: (song_id, bd, sr)} of its LOSSLESS songs
    (quality read from each song's HLS master). `session` is the module's API client.
    Apple lists the releases an artist appears on together with its own, so the
    per-track artist filter does the same job as on the other services."""
    out = {}
    skipped = skipped_albums = unavailable = lossy = 0
    failed_albums = []
    albums = call_timeout(lambda: session.artist_albums(str(artist_id)), 120,
                          default=None, label='applemusic discography')
    if albums is None:
        log('  applemusic: discography lookup failed')
        _report_failed_albums('applemusic', ['(discography)'])
        return out
    _LAST_ALBUM_IDS[('applemusic', str(artist_id))] = sorted(str(a['id']) for a in albums)
    if max_albums:
        albums = albums[:max_albums]
    log(f'  applemusic: {len(albums)} albums')
    songs = []
    for alb in albums:
        aid = str(alb['id'])
        if own_albums_only:
            aids = _album_artist_ids(alb, 'applemusic')
            if aids and str(artist_id) not in aids:
                skipped_albums += 1
                continue
        tracks = fetch_album_retry(lambda: session.album_songs(aid), 45, f'applemusic album {aid}')
        if tracks is None:
            failed_albums.append(aid)
            continue
        for s in tracks:
            at = s.get('attributes') or {}
            isrc = _u(at.get('isrc'))
            if not isrc:
                continue
            if not at.get('playParams'):  # not playable in this storefront / not released yet
                unavailable += 1
                continue
            if artist_filter and not _artist_on_track(s, 'applemusic', artist_id, artist_name):
                skipped += 1
                continue
            songs.append((isrc, s))
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(8) as ex:
        quals = list(ex.map(lambda j: session.alac_quality(j[1]), songs))
    for (isrc, s), q in zip(songs, quals):
        if not q:
            lossy += 1
            continue
        _TITLES.setdefault(isrc, (s.get('attributes') or {}).get('name') or '')
        _note_apple(s, isrc)
        _keep_best(out, isrc, (str(s['id']), q[0], q[1]))
    if skipped_albums:
        log(f'  applemusic: skipped {skipped_albums} album(s) not credited to this artist')
    if skipped:
        log(f'  applemusic: skipped {skipped} track(s) not performed by this artist')
    if unavailable:
        log(f'  applemusic: skipped {unavailable} track(s) not playable in this storefront')
    if lossy:
        log(f'  applemusic: skipped {lossy} track edition(s) without lossless ALAC')
    _report_failed_albums('applemusic', failed_albums)
    return out


ENUMERATORS = {'qobuz': enumerate_qobuz, 'tidal': enumerate_tidal, 'deezer': enumerate_deezer,
               'applemusic': enumerate_applemusic}


# --------------------------------------------------------------------------- #
# Per-artist enumeration cache (config/enum_cache). Protects the qobuz/deezer
# ACCOUNTS across re-runs: a cached artist makes ZERO metadata calls. Invalidated
# by TTL or when a cached pre-release's release date has arrived, so a newly
# released track is never missed (quality-first). config/ is git-ignored.
# --------------------------------------------------------------------------- #
_ENUM_CACHE_DIR = os.path.join(CONFIG_DIR, 'enum_cache')
_ENUM_TTL_DAYS = 30
_LAST_ALBUM_IDS = {}  # (svc, artist_id) -> sorted album-id list, set by each enumerate_*
# Bumped when one service's enumeration changes, so only its old caches go stale.
_ENUM_SVC_VERSION = {'deezer': 'd2',  # d2: tracks without FLAC (FILESIZE_FLAC 0) are dropped
                     'tidal': 't2'}   # t2: tracks with no availability (pulled) are dropped


def _enum_sig(credited, own_albums_only, artist_filter):
    return f'c{int(bool(credited))}o{int(bool(own_albums_only))}f{int(bool(artist_filter))}v2'  # v2: strict name filter


def _enum_cache_file(svc, artist_id, sig):
    safe = re.sub(r'[^A-Za-z0-9]+', '_', str(artist_id))
    return os.path.join(_ENUM_CACHE_DIR, f'{svc}_{safe}_{sig}.json')


def _read_enum_cache(path):
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
    except Exception:
        return None
    if time.time() - float(data.get('ts', 0)) > _ENUM_TTL_DAYS * 86400:
        return None
    today = time.strftime('%Y-%m-%d')
    for row in data.get('prerelease') or []:  # a pending release has dropped -> re-check live
        avail = row[2] if len(row) > 2 else ''
        if avail and str(avail) <= today:
            return None
    return data


def _write_enum_cache(path, out, titles_delta, pre_delta, album_ids, orphans=(), facts=None):
    try:
        os.makedirs(_ENUM_CACHE_DIR, exist_ok=True)
        tmp = f'{path}.{os.getpid()}.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({'ts': time.time(),
                       'out': {k: list(v) for k, v in out.items()},
                       'titles': titles_delta, 'prerelease': pre_delta,
                       'album_ids': album_ids, 'orphans': list(orphans), 'facts': facts or {}}, f)
        os.replace(tmp, path)
    except Exception:
        pass


def _album_ids(svc, session, artist_id, credited):
    """Cheap album-id list for the freshness check -- the artist's album listing
    only, WITHOUT fetching any album's tracks. Returns a sorted list, or None if it
    could not be fetched (caller then treats the cache as stale and re-enumerates)."""
    try:
        if svc == 'qobuz':
            a = call_timeout(lambda: session.get_artist(str(artist_id)), 60,
                             default=None, label='qobuz freshness')
            if a is None:
                return None
            return sorted(str(x.get('id')) for x in (a.get('albums') or {}).get('items') or []
                          if x.get('id') is not None)
        if svc == 'tidal':
            if _tidal_guest_auth() is None:
                return None  # can't cheaply verify -> re-enumerate
            ids = []
            for j in _tidal_guest_pages(
                    f'/artists/{artist_id}/relationships/albums?countryCode={_TIDAL_CC}'):
                ids += [x.get('id') for x in j.get('data', []) if x.get('id')]
            return sorted(str(x) for x in dict.fromkeys(ids))
        if svc == 'deezer':
            ids, start, page = [], 0, 200
            while True:
                batch = call_timeout(
                    lambda start=start: session.get_artist_album_ids(str(artist_id), start, page, credited),
                    45, default=None, label='deezer freshness')
                if batch is None:
                    return None if not ids else sorted(dict.fromkeys(ids))
                ids += [str(a) for a in batch]
                if len(batch) < page:
                    break
                start += page
            return sorted(dict.fromkeys(ids))
        if svc == 'applemusic':
            albums = call_timeout(lambda: session.artist_albums(str(artist_id)), 60,
                                  default=None, label='applemusic freshness')
            return None if albums is None else sorted(str(a['id']) for a in albums)
    except Exception:
        return None
    return None


def enumerate_cached(svc, session, artist_id, credited, max_albums, artist_filter,
                     own_albums_only, artist_name, use_cache=True):
    """enumerate_* with a per-artist on-disk cache guarded by a FRESHNESS check: a
    cache hit is used only when the artist's current album-id list still matches the
    cached one, so a NEW release always triggers a re-enumeration (quality-first).
    A hit replays the stored title / pre-release side effects. The freshness check
    costs one cheap album-listing call (free on tidal's guest token); there is no
    check on a cold cache (first run), so the initial batch adds no overhead."""
    real = ENUMERATORS[svc]
    if not use_cache or max_albums:
        return real(session, artist_id, credited, max_albums, artist_filter,
                    own_albums_only, artist_name)
    path = _enum_cache_file(svc, artist_id, _enum_sig(credited, own_albums_only, artist_filter)
                            + _ENUM_SVC_VERSION.get(svc, ''))
    cached = _read_enum_cache(path)
    if cached is not None:
        current = _album_ids(svc, session, artist_id, credited)
        if current is not None and current == (cached.get('album_ids') or []):
            _TITLES.update(cached.get('titles') or {})
            _ORPHAN_ISRCS.update(cached.get('orphans') or [])
            for isrc, facts in (cached.get('facts') or {}).items():  # absent in caches written before 2026-12-22
                _FACTS[(svc, cached['out'][isrc][0])] = tuple(facts)
                _ISRC_FACTS.setdefault(isrc, tuple(facts))
            for row in cached.get('prerelease') or []:
                _PRERELEASE.append(tuple(row))
            log(f'  {svc}: {len(cached["out"])} recordings (cache hit, fresh -> no track calls)')
            return {k: tuple(v) for k, v in cached['out'].items()}
        log(f'  {svc}: cache stale (new/changed albums) -> re-enumerating')
    t_before = set(_TITLES)
    o_before = set(_ORPHAN_ISRCS)
    p_before = len(_PRERELEASE)
    f_before = _FAILED_ALBUMS_TOTAL[0]
    out = real(session, artist_id, credited, max_albums, artist_filter,
               own_albums_only, artist_name)
    titles_delta = {k: _TITLES[k] for k in _TITLES if k not in t_before}
    pre_delta = [list(x) for x in _PRERELEASE[p_before:]]
    album_ids = _LAST_ALBUM_IDS.get((svc, str(artist_id)), [])
    if _FAILED_ALBUMS_TOTAL[0] > f_before or not out:
        # Incomplete read (albums failed after retries, or nothing came back): never
        # cache it, or the next run would see a "fresh" cache that is missing tracks.
        log(f'  {svc}: incomplete enumeration -> not cached (next run will read it again)')
        return out
    _write_enum_cache(path, out, titles_delta, pre_delta, album_ids,
                      sorted(_ORPHAN_ISRCS - o_before),
                      {i: _FACTS[(svc, c[0])] for i, c in out.items() if (svc, c[0]) in _FACTS})
    return out


def artist_name_of(core, service, artist_id):
    """Cheap artist-name lookup (one request), avoiding the heavy get_artist_info
    metadata batch that would duplicate our own enumeration."""
    try:
        s = core.session(service)
        if service == 'deezer':
            return s.get_artist_name(str(artist_id))
        if service == 'tidal':
            return (s.get_artist(str(artist_id)) or {}).get('name')
        if service == 'qobuz':
            a = s.get_artist(str(artist_id)) or {}
            return a.get('name') or (a.get('artist') or {}).get('name')
        if service == 'applemusic':
            return (s.artist(str(artist_id)).get('attributes') or {}).get('name')
    except Exception:
        return None
    return None


def _keep_best(mapping, isrc, cand):
    """Keep the highest (bit_depth, sample_rate) candidate seen for an isrc within
    a single service's discography (some tracks appear on many editions)."""
    old = mapping.get(isrc)
    if old is None or (cand[1], cand[2]) > (old[1], old[2]):
        mapping[isrc] = cand


# --------------------------------------------------------------------------- #
# Equivalent-artist resolution on the other services (by ISRC, name fallback)
# --------------------------------------------------------------------------- #
def _drop_foreign_credits(union, src_set, artist_name):
    # Recordings the source discography does not have joined the union from another
    # service. When the services that name its artists credit it only to DIFFERENTLY
    # named ones (Deezer files Ayceey Saints' songs under "Angel", Apple credits Ayceey
    # Saints), it is not this artist's: drop it. One service naming the artist (credit
    # or a title such as 'Testarossa (feat. #Bo & Fat Joe)') is enough to keep it.
    # Same-name artists cannot be told apart.
    target = _norm(artist_name)
    if not target:
        return
    foreign = []
    for isrc in list(union):
        if isrc in src_set:
            continue
        known = [(svc, [n for n in _CAND_NAMES.get((svc, isrc)) or [] if n]) for svc in union[isrc]]
        known = [(svc, names) for svc, names in known if names]
        if not known or any(_credited_to(target, names) for _svc, names in known):
            continue
        if _credited_to(target, _title_feats(_TITLES.get(isrc))):
            continue
        foreign.append((isrc, known[0][0], known[0][1][0]))
        del union[isrc]
    if foreign:
        sample = '; '.join(sorted({n for _i, _s, n in foreign})[:8])
        log(f'  skipped {len(foreign)} recording(s) another service credits to a different '
            f'artist than "{artist_name}" ({sample})')


def _adopt_orphans(core, union, active):
    """Look up on the other services the recordings a service listed but cannot
    serve (_ORPHAN_ISRCS), and add the ones found to the union."""
    orphans = sorted(i for i in _ORPHAN_ISRCS if i not in union)
    if not orphans:
        return
    log(f'Looking up {len(orphans)} recording(s) TIDAL lists without availability '
        f'(your TIDAL account and the other services)...')
    if 'applemusic' in active and _apple_api(core):
        _apple_isrc_fetch(core, orphans)  # one batched lookup instead of one per ISRC
    found = 0
    for isrc in orphans:
        for svc in active:
            # The guest catalog alone cannot tell pulled from streamable: the account can.
            cand = _tidal_account_isrc(core, isrc) if svc == 'tidal' else probe_isrc(core, svc, isrc)
            if cand:
                union.setdefault(isrc, {})[svc] = cand
        found += isrc in union
    log(f'  {found} of them found')


def _warn_mixed_profile(svc, src_set, mp, artist_name):
    """Some services file every artist sharing a common name ('Angel', 'ABC') under
    one profile. Nothing reliable tells the real artist's exclusive releases from the
    others' (even the source profile can be mixed), so everything is kept on purpose:
    losing real albums is worse than a few foreign ones. Only a warning is logged."""
    if not src_set or not mp:
        return
    shared = src_set & set(mp)
    if len(shared) < MIXED_PROFILE_SHARE * len(mp) and len(mp) - len(shared) > len(src_set):
        log(f'  ⚠️ {svc}: only {len(shared)} of its {len(mp)} recordings are in the source -> '
            f'may mix several artists named "{artist_name}" (keeping all)')


def resolve_artist(core, service, sample_isrcs, artist_name):
    """Return (artist_id, method) where method is 'isrc' (trusted) or 'name'
    (needs an ISRC-overlap check afterwards)."""
    if service in ISRC_RESOLVE_SERVICES:
        if service == 'tidal':
            _tidal_guest_isrc_fetch(list(sample_isrcs)[:_TIDAL_ISRC_BATCH])  # one request
        votes = {}
        for isrc in sample_isrcs:
            aid = _artist_id_by_isrc(core, service, isrc)
            if aid:
                votes[aid] = votes.get(aid, 0) + 1
            if sum(votes.values()) >= 6:
                break
        # A vote is the track's FIRST artist, so an artist with many features can see
        # its votes spread over the lead artists of those collabs: only trust an id
        # whose name matches the source artist (else fall back to the name search).
        target = _norm(artist_name)
        for cand in sorted(votes, key=votes.get, reverse=True):
            name = artist_name_of(core, service, cand) if target else None
            if target and not _name_matches(target, _norm(name)):
                log(f'  {service}: ISRC vote for {cand} ("{name}", {votes[cand]} votes) '
                    f'is not "{artist_name}" -> ignored')
                continue
            log(f'  {service}: artist id {cand} (ISRC match, {votes[cand]} votes)')
            return cand, 'isrc'
    # name search via the module interface (also the fallback for ISRC services)
    if artist_name:
        try:
            from utils.models import DownloadTypeEnum
            res = call_timeout(
                lambda: core.module(service).search(DownloadTypeEnum.artist, artist_name, limit=5),
                40, default=None, label=f'{service} artist name search')
            for item in res or []:
                if item.result_id:
                    log(f'  {service}: artist id {item.result_id} (name search "{item.name}")')
                    return str(item.result_id), 'name'
        except Exception as e:
            log(f'  {service}: name search failed: {e}')
    log(f'  {service}: could not resolve the artist (skipped)')
    return None, None


_DEEZER_HTTP = None


def _deezer_http(core=None):
    """requests.Session for api.deezer.com, paced by the Deezer rate gate.

    Deliberately NOT the deezer module's session: that one carries the account's
    ``arl`` login cookie for ``.deezer.com``, which would then be sent with every
    public lookup to api.deezer.com and tie hundreds of anonymous ISRC probes to
    the account. The public API needs no login, so abq uses its own cookie-less
    session with the same gate (install_service_gate, ORPHEUS_DEEZER_RPM)."""
    global _DEEZER_HTTP
    if _DEEZER_HTTP is None:
        _DEEZER_HTTP = requests.Session()
        try:
            from utils.rate_limit import install_service_gate
            install_service_gate(_DEEZER_HTTP, 'deezer', 'ORPHEUS_DEEZER_RPM', 60)
        except Exception as e:
            log(f'  deezer: could not install rate gate on public-API session: {e}')
    return _DEEZER_HTTP


# Deezer announced (Dec 2026) that api.deezer.com stops answering without a login in
# January 2027. The account API (gw-light, the one that downloads) has no ISRC lookup,
# so when the public API fails a recording is searched there by artist + title, then by
# album, and accepted only when its ISRC is exactly the one asked for.
_DEEZER_PUBLIC_MAX_FAILS = 3   # failed lookups in a row before giving up on it for this run
_DEEZER_PUBLIC_FAILS = {'n': 0}
_DEEZER_ROWS = {}   # ISRC -> gw-light track row (from a Deezer link or a search) | None (not found)


def _note_song(isrc, artist, title, version=None, album=None):
    """Remember how a service names this recording and its album (see _SONGS)."""
    if isrc and album:
        _SONG_ALBUMS.setdefault(isrc.strip().upper(), []).append(album)
    if isrc and artist and title:
        if version and version.lower() not in title.lower():
            title = f'{title} ({version})'
        _SONGS.setdefault(isrc.strip().upper(), (artist, title))


def _song_name(core, isrc):
    """(artist, title) of a recording, asking the other services if none named it yet."""
    if isrc not in _SONGS:
        _tidal_guest_isrc(isrc)
    if isrc not in _SONGS:
        _apple_isrc_fetch(core, [isrc])
    if isrc not in _SONGS and 'qobuz' in getattr(core, '_modules', {}):
        probe_isrc(core, 'qobuz', isrc)
    return _SONGS.get(isrc)


_DEEZER_ALBUMS_READ = set()      # Deezer album ids whose tracks are already in _DEEZER_ROWS
_DEEZER_ALBUM_NAMES = 2          # album titles tried per recording
_DEEZER_ALBUM_PAGES = 3          # albums opened per recording


def _album_name(title):
    """Album title without the edition: 'X (Deluxe) - Single' -> 'X'."""
    bare = re.sub(r'\s*[(\[].*?[)\]]', '', title or '')
    return re.sub(r'\s+-\s+(single|ep)\s*$', '', bare, flags=re.I).strip() or (title or '').strip()


def _song_albums(core, isrc):
    """Distinct album titles of a recording, asking the other services for them."""
    _apple_isrc_fetch(core, [isrc])
    if isrc not in _SONG_ALBUMS and 'qobuz' in getattr(core, '_modules', {}):
        probe_isrc(core, 'qobuz', isrc)
    names = list(_SONG_ALBUMS.get(isrc) or [])
    if len({_album_name(n).casefold() for n in names}) < _DEEZER_ALBUM_NAMES:
        j = _tidal_guest_get('/tracks?' + urlencode([('countryCode', _TIDAL_CC), ('include', 'albums'),
                                                     ('filter[isrc]', isrc)], safe='[]')) or {}
        names += [(x.get('attributes') or {}).get('title') or '' for x in j.get('included') or []
                  if x.get('type') == 'albums']
    return list({n.casefold(): n for n in map(_album_name, names) if n}.values())


def _deezer_row_by_album(core, s, isrc, artist):
    """The track with this ISRC from the albums it belongs to. Deezer's track search shows
    one version of a song; the album listing has the others. (row | None, search failed)"""
    opened = 0
    for name in _song_albums(core, isrc)[:_DEEZER_ALBUM_NAMES]:
        res = call_timeout(lambda name=name: s.search(f'{artist} {name}', 'album', 0, 20), 45,
                           default=None, label=f'deezer album search {isrc}')
        if res is None:
            return None, True
        # the same title first: '(Instrumentals)' or '(Edited)' editions rank high in the search
        for alb in sorted(res.get('data') or [],
                          key=lambda a: (a.get('ALB_TITLE') or '').strip().casefold() != name.casefold()):
            aid, found = str(alb.get('ALB_ID') or ''), _album_name(alb.get('ALB_TITLE')).casefold()
            if not aid or aid in _DEEZER_ALBUMS_READ or not found or not (
                    found in name.casefold() or name.casefold() in found):
                continue
            if opened == _DEEZER_ALBUM_PAGES:
                return None, False
            opened += 1
            page = call_timeout(lambda aid=aid: s.get_album(aid), 30, default=None, label=f'deezer album {aid}')
            if page is None:
                return None, True
            _DEEZER_ALBUMS_READ.add(aid)
            for tr in (page.get('SONGS') or {}).get('data') or []:
                if _u(tr.get('ISRC')) and not _DEEZER_ROWS.get(_u(tr.get('ISRC'))):
                    _DEEZER_ROWS[_u(tr.get('ISRC'))] = tr
            if _DEEZER_ROWS.get(isrc):
                return _DEEZER_ROWS[isrc], False
    return None, False


def _deezer_account_row(core, isrc):
    """gw-light row of the track with exactly this ISRC, searched with the account."""
    if isrc in _DEEZER_ROWS:
        return _DEEZER_ROWS[isrc]
    name = _song_name(core, isrc)
    if not name:
        return None
    s = core.session('deezer')
    artist, title = name
    bare = re.sub(r'\s*[(\[].*?[)\]]', '', title).strip()   # services word versions differently
    for t in dict.fromkeys(x for x in (title, bare) if x):
        res = call_timeout(lambda t=t: s.search(f'{artist} {t}', 'track', 0, 100), 45,
                           default=None, label=f'deezer search {isrc}')
        if res is None:
            return None          # the search failed: not "absent", so not remembered
        for tr in res.get('data') or []:
            if _u(tr.get('ISRC')) == isrc:
                _DEEZER_ROWS[isrc] = tr
                return tr
    row, failed = _deezer_row_by_album(core, s, isrc, artist)
    if not failed:
        _DEEZER_ROWS[isrc] = row
    return row


def _deezer_account(core, path):
    """The account's answer to a public-API '/track/<id>' or '/track/isrc:<ISRC>' path,
    with the public field names abq reads. None when there is no login or no match."""
    try:
        s = core.session('deezer')
        if not s or not s.is_authenticated():
            return None
        ref = path.rsplit('/', 1)[-1]
        if ref.startswith('isrc:'):
            tr = _deezer_account_row(core, _u(ref[5:]))
        else:
            tr = call_timeout(lambda: s.get_track_data(ref), 30, default=None, label=f'deezer track {ref}')
    except Exception as e:
        log(f'  deezer: account lookup failed ({e})')
        return None
    if not tr:
        return None
    pulled = (tr.get('RIGHTS') or {}).get('STREAM_SUB_AVAILABLE') is False
    explicit = tr.get('EXPLICIT_LYRICS')
    return {'id': tr.get('SNG_ID'), 'isrc': _u(tr.get('ISRC')), 'title': tr.get('SNG_TITLE'),
            'title_short': tr.get('SNG_TITLE'), 'title_version': tr.get('VERSION'),
            'duration': tr.get('DURATION'),
            'explicit_lyrics': None if explicit is None else str(explicit) == '1',
            'readable': not pulled and str(tr.get('FILESIZE_FLAC', '')) != '0',
            'artist': {'id': tr.get('ART_ID'), 'name': tr.get('ART_NAME')},
            'contributors': [{'id': a.get('ART_ID'), 'name': a.get('ART_NAME')}
                             for a in tr.get('ARTISTS') or []],
            'album': {'id': tr.get('ALB_ID'), 'title': tr.get('ALB_TITLE')}}


def _deezer_public(core, path, what):
    """Deezer track lookup: the public API, or the account when that API fails.
    Returns the body, or None if Deezer does not have it (a failed lookup is logged)."""
    if _DEEZER_PUBLIC_FAILS['n'] < _DEEZER_PUBLIC_MAX_FAILS:
        try:
            body = deezer_public.get(path, http=_deezer_http(core))
            _DEEZER_PUBLIC_FAILS['n'] = 0
            return body
        except deezer_public.DeezerLookupError as e:
            _DEEZER_PUBLIC_FAILS['n'] += 1
            log(f'  ⚠️ deezer: {what} lookup FAILED ({e}) -> searching it with your Deezer account')
            if _DEEZER_PUBLIC_FAILS['n'] == _DEEZER_PUBLIC_MAX_FAILS:
                log('  ⚠️ deezer: the public API is not answering -> using only your account for '
                    'the rest of this run (finds most songs, not all)')
    return _deezer_account(core, path)


def _artist_id_by_isrc(core, service, isrc):
    if service == 'applemusic':
        api = _apple_api(core)
        isrc = isrc.strip().upper()
        songs = (call_timeout(lambda: api.songs_by_isrc([isrc]), 20, default=None,
                              label=f'applemusic isrc {isrc}') or {}) if api else {}
        for s in songs.get(isrc) or []:
            arts = _apple_rel_artists(s)
            if arts and arts[0].get('id') is not None:
                return str(arts[0]['id'])
        return None
    if service == 'deezer':
        r = _deezer_public(core, f'/track/isrc:{isrc}', f'ISRC {isrc}') or {}
        a = r.get('artist') or {}
        return str(a['id']) if a.get('id') is not None else None
    if service == 'tidal':
        hit = _tidal_guest_isrc(isrc.strip().upper())
        if hit is not _TIDAL_MISS:
            return hit[3] if hit else None
        res = call_timeout(lambda: core.session('tidal').get_tracks_by_isrc(isrc),
                           15, default=None, label=f'tidal isrc {isrc}')
        items = res.get('items') if isinstance(res, dict) else res
        if items:
            it = items[0]
            arts = it.get('artists') or ([it.get('artist')] if it.get('artist') else [])
            if arts and arts[0]:
                return str(arts[0].get('id'))
    if service == 'qobuz':
        # catalog/search by ISRC (the catalog/get track_isrc endpoint can hang)
        res = call_timeout(lambda: core.session('qobuz').search('track', isrc, limit=3),
                           15, default=None, label=f'qobuz isrc {isrc}')
        tracks = (res.get('tracks') or {}).get('items') if isinstance(res, dict) else None
        for tr in tracks or []:
            if (tr.get('isrc') or '').strip().upper() != isrc.strip().upper():
                continue
            a = (tr.get('album') or {}).get('artist') or tr.get('performer') or {}
            if a.get('id') is not None:
                return str(a.get('id'))
    return None


# --------------------------------------------------------------------------- #
# Per-ISRC probe: does `service` have this recording, and at what FLAC quality?
# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
# Apple Music (probe-only): ISRC -> best ALAC edition, via modules/applemusic
# --------------------------------------------------------------------------- #
_APPLE = {'api': None, 'off': False}
_APPLE_ISRC_CACHE = {}   # ISRC -> (song_id, bit_depth, sample_rate) | None (no lossless on Apple)
_APPLE_EDITIONS = 3      # editions per ISRC whose HLS master is read for the real quality


def _apple_api(core):
    """The module's Apple Music API client, or None (wrapper down / no session /
    module missing). Apple is optional: abq carries on with the other services."""
    if _APPLE['off']:
        return None
    if _APPLE['api'] is None:
        try:
            api = core.session('applemusic')
            if api is None:
                raise RuntimeError('modules/applemusic is not installed')
            api.headers()
            _APPLE['api'] = api
        except Exception as e:
            log(f'  applemusic: unavailable ({e}); continuing without it')
            _APPLE['off'] = True
            return None
    return _APPLE['api']


def _apple_isrc_fetch(core, isrcs):
    """Fill _APPLE_ISRC_CACHE for these ISRCs: 25 per catalog request, then the HLS
    master of each lossless edition for its real (bit depth, sample rate)."""
    todo = sorted({i.strip().upper() for i in isrcs if i} - set(_APPLE_ISRC_CACHE))
    api = _apple_api(core) if todo else None
    if not api:
        return
    songs = call_timeout(lambda: api.songs_by_isrc(todo), 60 + 5 * len(todo), default=None,
                         label=f'applemusic ISRC lookup ({len(todo)})')
    if songs is None:
        return  # lookup failed: leave uncached, probes answer None
    for isrc, eds in songs.items():
        for s in eds[:_APPLE_EDITIONS]:
            at = s.get('attributes') or {}
            _note_song(isrc, at.get('artistName'), at.get('name'), album=at.get('albumName'))
            _note_apple(s, isrc)
    from concurrent.futures import ThreadPoolExecutor
    jobs = [(isrc, s) for isrc, eds in songs.items() for s in eds[:_APPLE_EDITIONS]]
    with ThreadPoolExecutor(8) as ex:
        quals = list(ex.map(lambda j: api.alac_quality(j[1]), jobs))
    best = {}
    for (isrc, s), q in zip(jobs, quals):
        if q and (isrc not in best or q > best[isrc][1:]):
            best[isrc] = (str(s['id']), q[0], q[1])
            at = s.get('attributes') or {}
            _CAND_NAMES[('applemusic', isrc)] = [at.get('artistName') or ''] + [
                (a.get('attributes') or {}).get('name') or '' for a in _apple_rel_artists(s)
            ] + _title_feats(at.get('name'), at.get('albumName'))
    failed = getattr(api, 'isrc_failed', None) or set()
    if failed:
        log(f'  ⚠️ applemusic: ISRC lookup failed for {len(failed)} ISRC(s) after retries -> skipped')
    for isrc in todo:
        if isrc not in failed:  # a failed lookup is not "absent": leave it uncached
            _APPLE_ISRC_CACHE[isrc] = best.get(isrc)


def apple_source(core, link, active):
    """('track'|'album'|'artist', id) when abq can read this Apple Music link itself, else None
    (other host or link type, Apple disabled, module missing or wrapper down): the
    caller then translates the link with MusicLink as before."""
    if 'music.apple.com' not in link or 'applemusic' not in active or not _apple_api(core):
        return None
    pid = _apple_playlist_id(link)
    if pid:
        return 'playlist', pid
    sid = _apple_station_id(link)
    if sid:
        return 'station', sid
    try:
        mm = core.module('applemusic').custom_url_parse(link)
    except Exception:
        return None
    return mm.media_type.name, str(mm.media_id)


def _apple_playlist_id(link):
    """Apple playlist id in a music.apple.com link: 'pl.…' (catalog playlist) or 'p.…'
    (one of the user's own library playlists, /library/playlist/p.…); else None."""
    parts = [p for p in urlparse(link).path.split('/') if p]
    last = parts[-1] if parts else ''
    return last if 'playlist' in parts and last.startswith(('pl.', 'p.')) else None


def _apple_paged(api, path, params):
    out = []
    while path:
        page = api.get(path, params)
        out += page.get('data') or []
        nxt = page.get('next')
        path = nxt.replace('/v1', '', 1) if nxt else None
    return out


def _apple_playlist_songs(api, pid):
    """Catalog songs (with extendedAssetUrls, which alac_quality needs) of an Apple
    playlist. A library playlist lists the user's library copies: each is swapped for
    its catalog song (playParams.catalogId); uploaded files with no catalog song are
    skipped."""
    sf = api.storefront
    if not pid.startswith('p.'):
        return [s for s in _apple_paged(api, f'/catalog/{sf}/playlists/{pid}/tracks',
                                        {'extend': 'extendedAssetUrls', 'limit': 100})
                if s.get('type') == 'songs']
    items = _apple_paged(api, f'/me/library/playlists/{pid}/tracks', {'limit': 100})
    ids = [str(((i.get('attributes') or {}).get('playParams') or {}).get('catalogId') or '') for i in items]
    ids = list(dict.fromkeys(i for i in ids if i.isdigit()))
    if len(ids) < len(items):
        log(f'  applemusic: {len(items) - len(ids)} item(s) have no catalog song '
            f'(uploads, local files or repeats) -> not downloadable')
    return _apple_catalog_songs(api, ids)


def _apple_catalog_songs(api, ids):
    """Catalog songs (with extendedAssetUrls) for Apple catalog ids, 100 per request."""
    songs = []
    for k in range(0, len(ids), 100):
        data = api.get(f'/catalog/{api.storefront}/songs', {'ids': ','.join(ids[k:k + 100]),
                                                            'extend': 'extendedAssetUrls'}).get('data') or []
        songs += [s for s in data if s.get('type') == 'songs']
    return songs


APPLE_STATION_TRACKS = 100   # a station never ends: take this many distinct songs from it


def _apple_station_id(link):
    parts = [p for p in urlparse(link).path.split('/') if p]
    last = parts[-1] if parts else ''
    return last if 'station' in parts and last.startswith('ra.') else None


def _apple_station_songs(api, sid, limit=APPLE_STATION_TRACKS):
    """The first `limit` distinct songs an Apple station plays (it hands out two per
    next-tracks call), as catalog songs. Stops early once the station stops giving
    new songs. Reading a station counts as playing it on the user's account."""
    ids, dry = [], 0
    while len(ids) < limit and dry < 5:
        headers = dict(api.headers(), **{'Content-Type': 'application/json'})
        r = api.http.post(f'{AMP_BASE}/me/stations/next-tracks/{sid}', headers=headers, json={}, timeout=30)
        if r.status_code == 401:
            api.headers(refresh=True)
            continue
        r.raise_for_status()
        new = [x['id'] for x in r.json().get('data') or []
               if x.get('type') == 'songs' and x['id'] not in ids]
        ids += new
        dry = 0 if new else dry + 1
        time.sleep(0.3)
    return _apple_catalog_songs(api, ids[:limit])


def _apple_source_isrcs(core, mtype, mid):
    """ISRCs of an Apple song/album link. The exact songs are also cached as Apple
    candidates: Apple's ISRC search misses part of its own catalog, so a recording
    the link itself names must not depend on it."""
    api = _apple_api(core)
    if not api:
        return set()
    if mtype == 'playlist':
        fetch, wait = (lambda: _apple_playlist_songs(api, mid)), 600
    elif mtype == 'station':
        fetch, wait = (lambda: _apple_station_songs(api, mid)), 600
    else:
        fetch, wait = (lambda: [api.song(mid)] if mtype == 'track' else api.album_songs(mid)), 60
    songs = call_timeout(fetch, wait, default=None, label=f'applemusic {mtype} {mid}') or []
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(8) as ex:
        quals = list(ex.map(api.alac_quality, songs))
    out = set()
    for s, q in zip(songs, quals):
        isrc = _u((s.get('attributes') or {}).get('isrc'))
        if not isrc:
            continue
        out.add(isrc)
        old = _APPLE_ISRC_CACHE.get(isrc)
        if q and (old is None or q > old[1:]):
            _APPLE_ISRC_CACHE[isrc] = (str(s['id']), q[0], q[1])
        elif isrc not in _APPLE_ISRC_CACHE:
            _APPLE_ISRC_CACHE[isrc] = None   # on Apple, but no lossless stream
    return out


def _tidal_account_isrc(core, isrc):
    """(track_id, bit_depth, sample_rate) of the best streamable FLAC version the
    TIDAL ACCOUNT session has for this ISRC, else None."""
    res = call_timeout(lambda: core.session('tidal').get_tracks_by_isrc(isrc),
                       15, default=None, label=f'tidal isrc {isrc}')
    items = res.get('items') if isinstance(res, dict) else res
    best = None
    for it in items or []:
        bd, sr = tidal_quality(it.get('audioQuality'))
        if it.get('id') is not None and bd and it.get('streamReady') is not False:
            _note_tidal(it, isrc)
            if best is None or (bd, sr) > best[1:]:
                best = (str(it['id']), bd, sr)
    return best


def probe_isrc(core, service, isrc):
    """Return (track_id, bit_depth, sample_rate) if `service` has this ISRC as a
    FLAC candidate, else None. Used for track/album/playlist links, where there
    is no artist to enumerate -- each recording is looked up directly by ISRC."""
    up = isrc.strip().upper()
    if service == 'applemusic':
        _apple_isrc_fetch(core, [up])
        return _APPLE_ISRC_CACHE.get(up)
    if service == 'tidal':
        hit = _tidal_guest_isrc(up)
        if hit is not _TIDAL_MISS and up not in _TIDAL_UNSURE:
            if hit and hit[1] and _TIDAL_TRACK_NAMES.get(str(hit[0])):
                _CAND_NAMES[('tidal', up)] = _TIDAL_TRACK_NAMES[str(hit[0])]
            return (hit[0], hit[1], hit[2]) if hit and hit[1] else None  # bd 0: lossy only / not streamable
        return _tidal_account_isrc(core, isrc)
    if service == 'deezer':
        r = _deezer_public(core, f'/track/isrc:{isrc}', f'ISRC {isrc}') or {}
        # readable False: not playable here (pulled / other country). The download
        # would fail with "Track not available", or Deezer would hand over another
        # edition with a different ISRC instead.
        if r.get('id') and r.get('readable') is not False:
            _CAND_NAMES[('deezer', up)] = [(r.get('artist') or {}).get('name') or ''] + [
                c.get('name') or '' for c in r.get('contributors') or []] + _title_feats(
                r.get('title'), (r.get('album') or {}).get('title'))
            short = r.get('title_short')
            _note_facts('deezer', r['id'], up, (r.get('artist') or {}).get('name'), short or r.get('title'),
                        r.get('title_version') if short else None, r.get('duration'), r.get('explicit_lyrics'),
                        (r.get('album') or {}).get('title'))
            return (str(r['id']), *DEEZER_QUALITY)
        return None
    if service == 'qobuz':
        res = call_timeout(lambda: core.session('qobuz').search('track', isrc, limit=3),
                           15, default=None, label=f'qobuz isrc {isrc}')
        tracks = (res.get('tracks') or {}).get('items') if isinstance(res, dict) else None
        for tr in tracks or []:
            if (tr.get('isrc') or '').strip().upper() != up:
                continue
            alb = tr.get('album') or {}
            _note_song(up, (tr.get('performer') or {}).get('name'), tr.get('title'), tr.get('version'),
                       album=alb.get('title'))
            bd = tr.get('maximum_bit_depth') or alb.get('maximum_bit_depth') or 16
            sr = tr.get('maximum_sampling_rate') or alb.get('maximum_sampling_rate') or 44.1
            if tr.get('id') is not None:
                _note_qobuz(tr, up, alb)
                _CAND_NAMES[('qobuz', up)] = [(tr.get('performer') or {}).get('name') or '',
                                              (alb.get('artist') or {}).get('name') or ''
                                              ] + _qobuz_performers(tr.get('performers')) + _title_feats(
                                                  tr.get('title'), tr.get('version'), alb.get('title'))
                return (str(tr['id']), int(bd), float(sr))
        return None
    return None


def tidal_manifest_quality(attrs):
    """(bit_depth, sample_rate_kHz) from a v2 /trackManifests `attributes` dict
    (guest token; the preview manifest carries the full track's real format).
    None when it is not a FLAC DASH manifest or the rate cannot be read."""
    import base64
    try:
        uri = attrs.get('uri') or ''
        if not uri.startswith('data:application/dash+xml'):
            return None
        xml = base64.b64decode(uri.split(',', 1)[1]).decode('utf-8', 'replace')
        if 'flac' not in xml.lower():
            return None
        m = re.search(r'audioSamplingRate="(\d+)"', xml)
        if not m:
            return None
        hi = 'FLAC_HIRES' in (attrs.get('formats') or [])
        return (24 if hi else 16, int(m.group(1)) / 1000.0)
    except Exception:
        return None


_TIDAL_MANIFEST_CACHE = {}   # track_id -> (bd, sr) | None


def tidal_real_quality(track_id):
    """Real (bit_depth, sample_rate) of a Tidal track. Metadata endpoints only say
    "hi-res"; the v2 trackManifests endpoint, called with the guest token (no
    account, so no 429 on the user's session), exposes the true DASH sample rate."""
    tid = str(track_id)
    if tid not in _TIDAL_MANIFEST_CACHE:
        j = _tidal_guest_get(f'/trackManifests/{tid}?manifestType=MPEG_DASH&formats=FLAC_HIRES'
                             f'&uriScheme=DATA&usage=PLAYBACK&adaptive=false')
        attrs = ((j or {}).get('data') or {}).get('attributes') or {}
        _TIDAL_MANIFEST_CACHE[tid] = tidal_manifest_quality(attrs) if attrs else None
    return _TIDAL_MANIFEST_CACHE[tid]


def refine_tidal_quality(union):
    """Tidal's catalog only says "hi-res" (proxied as 24/96). When another service
    also offers 24-bit below 192 kHz for the same ISRC, read Tidal's real sample
    rate so the comparison is true (e.g. 24/192 beats Qobuz 24/96, and a 24/48
    master no longer ties a real 24/96). Failures keep the proxy value."""
    todo = [(isrc, c) for isrc, c in union.items()
            if 'tidal' in c and c['tidal'][1] >= 24
            and any(s != 'tidal' and v[1] >= 24 and v[2] < 192 for s, v in c.items())]
    if not todo:
        return
    log(f'\nRefining Tidal quality for {len(todo)} hi-res recording(s) also offered elsewhere...')
    changed = 0
    for isrc, c in todo:
        q = tidal_real_quality(c['tidal'][0])
        if q:
            if q != tuple(c['tidal'][1:3]):
                changed += 1
            c['tidal'] = (c['tidal'][0], q[0], q[1]) + tuple(c['tidal'][3:])
    log(f'  Tidal real quality read for {sum(1 for _, c in todo if tidal_real_quality(c["tidal"][0]))}'
        f'/{len(todo)}; {changed} differ from the catalog estimate.')


# --------------------------------------------------------------------------- #
# Source ISRC extraction for track / album / playlist links (no artist needed)
# --------------------------------------------------------------------------- #
def _u(x):
    return (x or '').strip().upper()


def source_isrcs(core, service, mtype, mid):
    """Return the set of ISRCs contained in a track/album/playlist/artist link."""
    if service == 'spotify':
        return _spotify_isrcs(core, mtype, mid)
    if service == 'applemusic':
        return _apple_source_isrcs(core, mtype, mid)
    s = core.session(service)
    out = set()
    if mtype == 'track':
        if service == 'deezer':
            r = _deezer_public(core, f'/track/{mid}', f'track {mid}') or {}
            if _u(r.get('isrc')):
                out.add(_u(r.get('isrc')))
        else:  # tidal / qobuz: track object carries isrc
            t = call_timeout(lambda: s.get_track(str(mid)), 20, default=None,
                             label=f'{service} track {mid}') or {}
            if _u(t.get('isrc')):
                out.add(_u(t.get('isrc')))
    elif mtype == 'album':
        out |= _album_isrcs(core, service, mid)
    elif mtype == 'playlist':
        out |= _playlist_isrcs(core, service, mid)
    elif mtype == 'mix' and service == 'tidal':
        out |= _tidal_item_isrcs(s, f'mixes/{mid}/items', f'tidal mix {mid}', 'mix')
    return out


def _tidal_item_isrcs(s, path, label, kind):
    """ISRCs of a Tidal `.../items` listing (playlist or mix), read 100 per request.

    Each page has its own timeout + retries, so a huge playlist is read in full instead of
    one 90 s all-or-nothing call. Rows that are not tracks (videos) carry no ISRC and are
    skipped."""
    out = set()
    off, total, fails = 0, None, 0
    while total is None or off < total:
        page = call_timeout(
            lambda off=off: s._get(path, {'offset': off, 'limit': 100}),
            60, default=None, label=f'{label} @{off}')
        if not isinstance(page, dict) or not page.get('items'):
            fails += 1
            if fails >= 4:
                log(f'    (giving up at item {off}: {kind} read incomplete)')
                break
            continue
        fails = 0
        total = page.get('totalNumberOfItems', total or 0)
        for row in page['items']:
            it = row.get('item') if isinstance(row, dict) and 'item' in row else row
            if isinstance(it, dict) and _u(it.get('isrc')):
                out.add(_u(it.get('isrc')))
        off += len(page['items'])
        if off % 1000 < 100:
            log(f'    ... {off}/{total} {kind} items read')
    return out


def _album_isrcs(core, service, album_id):
    s = core.session(service)
    out = set()
    if service == 'qobuz':
        d = call_timeout(lambda: s.get_album(str(album_id)), 45, default=None,
                         label=f'qobuz album {album_id}') or {}
        for tr in (d.get('tracks') or {}).get('items') or []:
            if _u(tr.get('isrc')):
                out.add(_u(tr.get('isrc')))
    elif service == 'tidal':
        r = call_timeout(lambda: s.get_album_items_all(str(album_id)), 60, default=None,
                         label=f'tidal album {album_id}') or {}
        for row in r.get('items') or []:
            it = row.get('item') if isinstance(row, dict) and 'item' in row else row
            if isinstance(it, dict) and _u(it.get('isrc')):
                out.add(_u(it.get('isrc')))
    elif service == 'deezer':
        d = call_timeout(lambda: s.get_album(str(album_id)), 30, default=None,
                         label=f'deezer album {album_id}') or {}
        for tr in (d.get('SONGS') or {}).get('data') or []:
            if _u(tr.get('ISRC')):
                out.add(_u(tr.get('ISRC')))
                _DEEZER_ROWS[_u(tr.get('ISRC'))] = tr
    return out


def _playlist_isrcs(core, service, playlist_id):
    s = core.session(service)
    out = set()
    if service == 'qobuz':
        off = 0
        while True:
            d = call_timeout(lambda off=off: s.get_playlist(str(playlist_id), limit=500, offset=off),
                             45, default=None, label=f'qobuz playlist {playlist_id}') or {}
            items = (d.get('tracks') or {}).get('items') or []
            for tr in items:
                if _u(tr.get('isrc')):
                    out.add(_u(tr.get('isrc')))
            if len(items) < 500:
                break
            off += len(items)
    elif service == 'tidal':
        out |= _tidal_item_isrcs(s, 'playlists/' + str(playlist_id) + '/items',
                                 f'tidal playlist {playlist_id}', 'playlist')
    elif service == 'deezer':
        start = 0
        while True:
            d = call_timeout(lambda start=start: s.get_playlist(str(playlist_id), 500, start),
                             45, default=None, label=f'deezer playlist {playlist_id}') or {}
            items = (d.get('SONGS') or {}).get('data') or []
            for tr in items:
                if _u(tr.get('ISRC')):
                    out.add(_u(tr.get('ISRC')))
                    _DEEZER_ROWS[_u(tr.get('ISRC'))] = tr
            if len(items) < 500:
                break
            start += len(items)
    return out


def _spotify_isrcs(core, mtype, mid):
    """ISRCs from a Spotify link. Spotify is metadata-only here (never a FLAC
    source): we read the ISRCs and download the exact recordings from the other
    services. Uses app-level / anonymous metadata, not an account login."""
    out = set()
    try:
        mod = core.module('spotify')
    except Exception as e:
        log(f'  spotify: could not load module: {e}')
        return out
    # Throttled Web API lookups that stop on the first 429, with bulk playlist
    # reads (see utils/spotify_isrc.py). ISRCs are kept for this run only.
    from utils.spotify_isrc import SpotifyIsrcLookup
    lookup = SpotifyIsrcLookup(getattr(mod, 'spotify_api', None), CONFIG_DIR, print_fn=log)

    def from_tracklist(info):
        tracks = getattr(info, 'tracks', None) or []
        for n, t in enumerate(tracks, 1):
            isrc = getattr(getattr(t, 'tags', None), 'isrc', None)
            if not isrc:
                tid = getattr(t, 'id', None) or (t if isinstance(t, str) else None)
                isrc = lookup.isrc(tid)
            if isrc:
                out.add(isrc.strip().upper())
            if len(tracks) > 50 and n % 50 == 0:
                log(f'  read ISRC {n}/{len(tracks)}...')

    try:
        if mtype == 'track':
            i = lookup.isrc(mid)
            if i:
                out.add(i.strip().upper())
        elif mtype == 'album':
            from_tracklist(call_timeout(lambda: mod.get_album_info(str(mid)), 60,
                                        default=None, label='spotify album'))
        elif mtype == 'playlist':
            # 50 ISRCs per Web API call; the per-track pass below then only asks
            # Spotify for whatever the bulk read did not cover.
            got = lookup.prefetch_playlist(str(mid))
            if got:                               # whole playlist read via the Web API
                out |= set(getattr(lookup, 'playlist_isrcs', ()) or ())
            else:                                 # partial/failed -> slower full read (huge lists need time)
                from_tracklist(call_timeout(lambda: mod.get_playlist_info(str(mid)), 1200,
                                            default=None, label='spotify playlist'))
                out |= set(getattr(lookup, 'playlist_isrcs', ()) or ())
        elif mtype == 'artist':
            info = call_timeout(lambda: mod.get_artist_info(str(mid)), 90,
                                default=None, label='spotify artist')
            album_ids = [a if isinstance(a, str) else (a.get('id') if isinstance(a, dict) else None)
                         for a in (getattr(info, 'albums', None) or [])]
            for aid in [a for a in album_ids if a]:
                from_tracklist(call_timeout(lambda aid=aid: mod.get_album_info(str(aid)), 60,
                                            default=None, label=f'spotify album {aid}'))
    except Exception as e:
        log(f'  spotify: metadata read failed: {e}')
    finally:
        lookup.save()
    log(f'  {lookup.summary()}')
    return out


# --------------------------------------------------------------------------- #
# Selection
# --------------------------------------------------------------------------- #
def library_upgrade_enabled(settings):
    """settings general.isrc_library_upgrade: replace a library copy when a service has it better."""
    return bool((((settings or {}).get('global') or {}).get('general') or {}).get('isrc_library_upgrade', False))


def offers_upgrade(have, cand):
    """have: best library copy (AudioEvidence). cand: (id, bit_depth, sample_rate_khz) from a
    service catalog. True when the service lists a strictly better lossless version. The catalog
    can overstate; delivery compares the real files and drops a copy that is not better."""
    try:
        offer = (1, int(cand[1] or 0), int(round(float(cand[2] or 0) * 1000)))
    except (TypeError, ValueError, IndexError):
        return False
    return offer[1] > 0 and offer[2] > 0 and offer > tuple(have.rank[:3])


def fill_missing_facts(isrcs):
    """Ask TIDAL's guest catalog (no account, 20 per request) for the songs no service
    described in this run, e.g. those read from an older discography cache."""
    todo = [i for i in isrcs if i not in _ISRC_FACTS]
    if not todo or not (_TIDAL_GUEST['tok'] or _tidal_guest_auth()):
        return
    for n in range(0, len(todo), _TIDAL_ISRC_BATCH):
        _tidal_guest_isrc_query(todo[n:n + _TIDAL_ISRC_BATCH])


def same_song_copies(idx, isrc, cands, order):
    """Library copies of this song under ANOTHER ISRC, by the downloader's own rule and
    with the facts of the track it would download. [] when the facts are not known."""
    from orpheus.library_dedup import song_matches
    facts = _FACTS.get((order[0], str(cands[order[0]][0]))) or _ISRC_FACTS.get(isrc)
    if not facts:
        return []
    artist, title, seconds, explicit, live = facts
    return song_matches(idx, isrc, artist, title, explicit, seconds, live)


DEEZER_QUALITY = (16, 44.1)      # the best Deezer serves


def deezer_can_win(cands, target, prefer):
    """False when a service we download from already beats CD quality, so Deezer could
    not be picked. A failed download still looks Deezer up in the fallback."""
    return target == 'lossless' or not any(
        tuple(cands[s][1:3]) > DEEZER_QUALITY for s in prefer if s in cands)


def choose_service(cands, target, prefer, spread=None):
    """cands: {service: (id, bd, sr)}. Return an ORDERED list of services to try
    (best first) for this ISRC given the target quality.
    spread (the ISRC, setting alternate_ties): equal-quality ties go to a service
    picked from the ISRC instead of always the first of prefer, so downloads are
    split evenly between the services that tie (same choice for the same song in
    every run)."""
    present = [s for s in prefer if s in cands]
    if not present:
        return []
    if target == 'lossless':
        # 16-bit is the baseline everywhere a FLAC exists -> all tie, preference order
        tied = len(present)
    else:
        # best / hires -> rank by (bd, sr), tie-break by preference order
        present.sort(key=lambda s: (cands[s][1], cands[s][2]), reverse=True)
        top = cands[present[0]][1:3]
        tied = sum(1 for s in present if cands[s][1:3] == top)
    if spread and tied > 1:
        k = zlib.crc32(spread.encode('utf-8')) % tied
        present = present[k:tied] + present[:k] + present[tied:]
    return present


# --------------------------------------------------------------------------- #
# Download (delegated to orpheus.py) + ISRC-based cross-service fallback
# --------------------------------------------------------------------------- #
# Per-track OUTCOMES of an orpheus run, keyed by the numeric id orpheus prints.
# We detect PRESENCE explicitly (downloaded, or skipped/already in library) and let
# the caller treat every submitted track that is NOT present as failed. This is
# parsed from captured stdout because:
#   - orpheus exits 0 even when it logs "=== ERRORS ===", so the return code is not
#     a reliable success signal;
#   - some failures ("Track unavailable", "not available in your country", a 404 /
#     dead id) print no usable track id at all, so we can't match them positively.
# Detecting success and subtracting is therefore the only robust, walk-free signal.
_TRACK_START_RE = re.compile(r'=== Downloading track .*\((\d+)\) ===')
_PRESENT_MARKERS = ('Track skipped', 'already in library', 'Track file already exists')


def outcomes_from_output(text):
    """(downloaded, present) sets of track ids for an orpheus run:
    downloaded = reached 'Track completed'; present = skipped / already in library.
    Any submitted id in neither set failed (dead id, unavailable, flac-omit, etc.)."""
    downloaded, present = set(), set()
    cur = None
    for line in (text or '').splitlines():
        m = _TRACK_START_RE.search(line)
        if m:
            cur = m.group(1)
            continue
        if cur is None:
            continue
        if 'Track completed' in line:
            downloaded.add(cur)
            cur = None
        elif any(s in line for s in _PRESENT_MARKERS):
            present.add(cur)
            cur = None
    return downloaded, present


_SUSPECT_RE = re.compile(r'Download check: SUSPECT - (.+)')


def suspects_from_output(text):
    """{track_id: reason} for tracks orpheus flagged with 'Download check: SUSPECT'
    (empty/truncated/unreadable file, preview-length or other-version duration)."""
    out, cur = {}, None
    for line in (text or '').splitlines():
        m = _TRACK_START_RE.search(line)
        if m:
            cur = m.group(1)
            continue
        m = _SUSPECT_RE.search(line)
        if m and cur is not None:
            out[cur] = m.group(1).strip()
    return out


def run_orpheus(urls, dlq, out_path, dedup_root=None):
    """Run orpheus.py for these track URLs. Streams orpheus output live AND
    captures it, so the caller can tell which tracks failed to resolve (a 404 /
    dead id writes no error.txt). Returns (returncode, captured_stdout).
    `-u` keeps the child unbuffered so the tee stays live during long runs."""
    cmd = [sys.executable, '-u', 'orpheus.py', *urls, '-q', dlq]
    if out_path:
        cmd += ['-o', out_path]
    # Force the child to emit utf-8 on its (now piped) stdout so unicode titles
    # (accents, full-width chars) match our decode and don't turn into U+FFFD.
    env = dict(os.environ)
    env['PYTHONIOENCODING'] = 'utf-8'
    env['ORPHEUS_NO_STAGE'] = '1'   # abq decides staging itself (see main / --no-stage)
    if dedup_root:      # staging: keep the duplicate check pointed at the real library
        env['ORPHEUS_DEDUP_ROOT'] = dedup_root
    p = subprocess.Popen(cmd, cwd=SCRIPT_DIR, stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding='utf-8', errors='replace', bufsize=1, env=env)
    chunks = []
    for line in p.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
        chunks.append(line)
    p.wait()
    return p.returncode, ''.join(chunks)



def verify_hires_files(new_isrcs, union, order_by_isrc, out_path, cfg, source_url, artist_name):
    """Report-only check of the files just downloaded in hi-res: flags 'fake hi-res'
    (CD/lossy upsampled or padded 16-bit) with confidence certain/likely. Never
    deletes or replaces anything. Files are located through the library ISRC index
    (orpheus registers each completed download there). Returns pendientes rows."""
    try:
        from utils import hires_check as hc
    except Exception as e:
        log(f'  [verify-hires] unavailable ({e})')
        return []
    if not hc.is_available():
        log('  [verify-hires] numpy/soundfile missing -> skipped (pip install numpy soundfile)')
        return []
    try:
        from orpheus.isrc_library_index import IsrcLibraryIndex
        idx = IsrcLibraryIndex(cfg['library_root'] or out_path, CONFIG_DIR, print_fn=log)
        if not idx.is_built():
            log('  [verify-hires] ISRC index not built -> cannot locate files, skipped.')
            return []
    except Exception as e:
        log(f'  [verify-hires] cannot open library index ({e})')
        return []
    cand = []
    for isrc in sorted(new_isrcs):
        order = order_by_isrc.get(isrc) or []
        c = (union.get(isrc) or {}).get(order[0]) if order else None
        if c and (c[1] > 16 or c[2] > 44.1):  # only tracks that claim more than CD
            cand.append(isrc)
    log(f'\n=== Verifying hi-res authenticity: {len(cand)} new hi-res file(s) ===')
    rows, fake, ok, err = [], 0, 0, 0
    stamp = time.strftime('%Y-%m-%d')
    try:
        for isrc in cand:
            path = idx.find(isrc)
            if not path:
                err += 1
                continue
            try:
                r = hc.check_file(path)
            except Exception as e:
                log(f'  [verify-hires] {os.path.basename(path)}: could not analyse ({e})')
                err += 1
                continue
            if r.verdict == 'fake_hires' and r.confidence in ('certain', 'likely'):
                fake += 1
                log(f'  ⚠️ fake hi-res ({r.confidence}): {path}  [{r.reason}]')
                rows.append({'date': stamp, 'source': source_url, 'artist': artist_name,
                             'title': _TITLES.get(isrc, os.path.basename(path)), 'isrc': isrc,
                             'reason': f'fake-hires-{r.confidence}: {r.reason}',
                             'tried': '/'.join(order_by_isrc.get(isrc) or []), 'available_from': ''})
            else:
                if r.verdict == 'fake_hires':  # 'suspect': may be a genuine low-passed master -> log only
                    log(f'  ? hi-res suspect (not reported): {path}  [{r.reason}]')
                ok += 1
    finally:
        idx.close()
    log(f'  [verify-hires] genuine/not-flagged={ok}  fake={fake}  not-checked={err}  (report only)')
    return rows

LYRICS_SOURCES = ('tidal', 'deezer')   # the modules that serve lyrics (Apple/Qobuz do not)


def fetch_lyrics(core, isrc, cands):
    """LyricsInfo from each lyrics source that has this ISRC, stopping at the first
    time-synced one (it wins anyway)."""
    found = []
    for svc in LYRICS_SOURCES:
        if not core.available(svc):
            continue
        cand = (cands or {}).get(svc) or probe_isrc(core, svc, isrc)
        if not cand:
            continue
        mod = core.module(svc)
        if mod is None or not hasattr(mod, 'get_track_lyrics'):
            continue
        info = call_timeout(lambda: mod.get_track_lyrics(str(cand[0])), 15, default=None)
        if info is None:
            continue
        found.append(info)
        if (getattr(info, 'synced', None) or '').strip():
            break
    return found


def save_lyrics(core, union, cfg, library_root):
    """Write the lyrics of every song of this link that is in the library and has none
    yet in cfg['lyrics_folder'] (same folder layout as the library)."""
    from utils import lyrics_sidecar as ls
    from orpheus.isrc_library_index import IsrcLibraryIndex
    lyrics_root = cfg['lyrics_folder']
    idx = IsrcLibraryIndex(library_root, CONFIG_DIR, print_fn=lambda *a, **k: None)
    misses = ls.Misses(CONFIG_DIR)
    counts = {'.lrc': 0, '.txt': 0, 'none': 0, 'had': 0}
    try:
        if not idx.is_built():
            log(f'  [lyrics] ISRC index for "{library_root}" not built -> lyrics skipped')
            return counts
        for isrc in sorted(union):
            if misses.recent(isrc):
                continue
            song = idx.find(isrc)
            base = song and ls.lyrics_base(song, library_root, lyrics_root)
            if not base:
                continue
            if ls.has_lyrics(base):
                counts['had'] += 1
                continue
            text, ext = ls.pick(fetch_lyrics(core, isrc, union.get(isrc)))
            if not text:
                misses.add(isrc)
                counts['none'] += 1
                continue
            try:
                ls.write(base, text, ext)
                counts[ext] += 1
            except OSError as e:
                log(f'  [lyrics] {isrc}: could not write {base}{ext} ({e})')
    finally:
        idx.close()
        try:
            misses.save()
        except Exception:
            pass
    log(f'\n  [lyrics] saved {counts[".lrc"]} synced (.lrc) + {counts[".txt"]} plain (.txt) in '
        f'{lyrics_root}; {counts["had"]} already there; {counts["none"]} with no lyrics anywhere')
    return counts


def _spotify_tracks_blocked():
    """True while the Spotify Web API 'tracks' bucket is blocked by an earlier 429."""
    try:
        with open(os.path.join(CONFIG_DIR, 'spotify_blocked_until.json'), encoding='utf-8') as f:
            blk = json.load(f)
        row = blk.get('tracks') if isinstance(blk.get('tracks'), dict) else blk
        return float((row or {}).get('until') or 0) > time.time()
    except Exception:
        return False


def translate_with_musiclink(link, settings, prefer):
    """Use MusicLink to turn `link` into a Qobuz/Tidal/Deezer link or a bare ISRC.
    Returns the translate() dict, or None when it cannot be done (caller decides)."""
    from utils import musiclink as ml
    key = ml.api_key(settings)
    if not key:
        return 'nokey'

    def readable(u):
        try:
            parse_media_url(u)
            return True
        except SystemExit:
            return False
    order = [s for s in prefer if s in ml.PLATFORM_KEYS] + [s for s in ml.PLATFORM_KEYS if s not in prefer]
    try:
        return ml.translate(link, ml.MusicLink(key), prefer=order, accept=readable)
    except ml.MusicLinkError as e:
        log(f'  MusicLink: {e}')
        return None


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def main():
    # Batch tool: never let an in-process module prompt (input()) block us.
    # Modules should already be logged in; detach stdin so a stray prompt fails
    # fast instead of hanging forever.
    try:
        sys.stdin = open(os.devnull)
    except Exception:
        pass
    # Piped / non-UTF-8 stdout (CI, scheduled tasks, cp1252): never crash on a
    # progress-bar or title character the console encoding cannot represent.
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(errors='replace')
        except Exception:
            pass
    _PRERELEASE.clear()
    _TITLES.clear()

    from utils.update_check import notify_if_outdated
    notify_if_outdated(SCRIPT_DIR, CONFIG_DIR, print_fn=log)

    settings = load_settings()
    cfg = abq_config(settings)

    ap = argparse.ArgumentParser(
        description='Download an artist/album/playlist/track/mix as best-quality FLAC across '
                    'Tidal/Deezer/Qobuz/Apple Music (matched by ISRC; Apple ALAC is converted to FLAC).')
    ap.add_argument('url', help='Tidal/Deezer/Qobuz/Spotify URL: artist, album, playlist or track '
                                '(or a tidal.com/mix/... link). '
                                '(Spotify is a metadata-only source: audio comes from the other services.)')
    ap.add_argument('-q', '--quality', default=None,
                    help='best|max | hires|24|hifi | lossless|16  (default from settings.json: %(default)s)')
    ap.add_argument('--exact', action='store_true',
                    help='With hires/24: skip a track if no hi-res exists instead of falling back to 16-bit.')
    ap.add_argument('--services', default=None,
                    help='Comma list / order of services to use, e.g. "qobuz,tidal,applemusic". '
                         'Default: config prefer_order.')
    ap.add_argument('--credited', dest='credited', action='store_true', default=None,
                    help='Include albums the artist only appears on (credited/appears-on).')
    ap.add_argument('--no-credited', dest='credited', action='store_false',
                    help='Only the artist main discography (default).')
    ap.add_argument('--no-dedup', action='store_true', help='Do not skip tracks already in the library ISRC index.')
    ap.add_argument('-o', '--output', default=None, help='Download output path (default: settings download_path).')
    ap.add_argument('--limit', type=int, default=0, help='Only process the first N recordings (for testing).')
    ap.add_argument('--max-albums', type=int, default=0,
                    help='Only read the first N albums per service (sampling/testing; 0 = all).')
    ap.add_argument('--all-album-tracks', action='store_true',
                    help='(artist links) keep every track on the artist\'s albums, including '
                         'other artists\' tracks on compilations. Default: only tracks the artist performs.')
    ap.add_argument('--own-albums-only', dest='own_albums_only', action='store_true', default=None,
                    help='(artist links) skip whole albums not credited to the artist (compilations, '
                         'and collab/feature albums where they are not the album artist).')
    ap.add_argument('--all-albums', dest='own_albums_only', action='store_false',
                    help='(artist links) consider every album in the discography (overrides '
                         'own_albums_only from settings).')
    ap.add_argument('--no-stage', action='store_true',
                    help='Download straight into the destination. By default, when the destination is a '
                         'network drive, abq downloads and tags in a local folder and delivers the finished '
                         'files afterwards (verified, never overwriting).')
    ap.add_argument('--stage-dir', default=None, metavar='PATH',
                    help='Force staging in this local folder (default: general.staging_dir in settings, '
                         'else temp/staging next to abq).')
    ap.add_argument('--musiclink', action='store_true',
                    help='Also translate Spotify TRACK/ALBUM links with MusicLink (needs its API key) instead of '
                         'the Spotify API. Links from platforms abq cannot read (Apple Music, YouTube Music, '
                         '...) are always translated that way.')
    ap.add_argument('--verify-hires', dest='verify_hires', action='store_true', default=None,
                    help='After downloading hi-res (-q hires/best), analyse each new file and report '
                         '"fake hi-res" (upsampled CD / padded 16-bit) to config/abq_pendientes.csv. '
                         'Report only: nothing is deleted or replaced. Needs numpy + soundfile.')
    ap.add_argument('--no-verify-hires', dest='verify_hires', action='store_false',
                    help='Disable hi-res verification (overrides verify_hires from settings).')
    ap.add_argument('--lrc-only', action='store_true',
                    help='Download no audio: only save the missing lyrics of the songs already in the '
                         'library (needs artist_best_quality.lyrics_folder).')
    ap.add_argument('--dry', action='store_true', help='Show the plan (service + quality per track); download nothing.')
    ap.add_argument('--no-cache', action='store_true',
                    help='Ignore the per-artist enumeration cache (config/enum_cache); read metadata live.')
    args = ap.parse_args()
    if args.lrc_only and not cfg['lyrics_folder']:
        raise SystemExit('--lrc-only needs artist_best_quality.lyrics_folder in settings.json '
                         '(the folder where the lyrics are saved).')

    target_raw = (args.quality or cfg['default_quality'] or 'best').strip().lower()
    target = TARGET_ALIASES.get(target_raw)
    if not target:
        raise SystemExit(f'Invalid quality "{args.quality}". Use: best | hires/24 | lossless/16')
    dlq = 'lossless' if target == 'lossless' else 'hifi'

    prefer = cfg['prefer_order']
    if args.services:
        chosen = [s.strip().lower() for s in args.services.split(',') if s.strip()]
        bad = [s for s in chosen if s not in ALL_SERVICES]
        if bad:
            raise SystemExit(f'Unknown service(s): {", ".join(bad)}. Choose from {", ".join(ALL_SERVICES)}')
        prefer = chosen + [s for s in prefer if s not in chosen]
        active = chosen
    else:
        active = list(prefer) + cfg['search_only_services']   # searched, never downloaded from

    credited = cfg['credited_albums'] if args.credited is None else args.credited
    own_albums = cfg['own_albums_only'] if args.own_albums_only is None else args.own_albums_only
    verify_hires = cfg['verify_hires'] if args.verify_hires is None else args.verify_hires
    out_path = args.output or (settings.get('global', {}).get('general', {}).get('download_path'))
    if out_path:
        # Trailing separators removed, but 'Z:\\' (or a bare 'Z:') stays the drive
        # ROOT: 'Z:' alone means "current directory on Z:" on Windows.
        from utils.out_path import normalize_out_path
        out_path = normalize_out_path(out_path)

    from utils import stage_publish as _sp
    stage_dir = _sp.resolve_stage_dir(settings, out_path, args.no_stage, args.stage_dir, SCRIPT_DIR)
    upgrade = library_upgrade_enabled(settings)
    stage_box = {'stage': None}

    def get_stage():
        if stage_dir and stage_box['stage'] is None:
            try:
                _sp.recover_leftovers(stage_dir, out_path, CONFIG_DIR, log, upgrade=upgrade)
                stage_box['stage'] = _sp.Stage(stage_dir, out_path, CONFIG_DIR, log, upgrade=upgrade)
                log(f'  [stage] downloads are prepared in {stage_box["stage"].run_dir} and delivered to {out_path} '
                    f'when each batch finishes (verified, never overwriting)')
            except Exception as e:
                log(f'  [stage] could not start staging ({e}); downloading straight into {out_path}')
        return stage_box['stage']

    def run_batch(urls):
        stg = get_stage()
        _rc_, out_ = run_orpheus(urls, dlq, stg.run_dir if stg else out_path,
                                 dedup_root=out_path if stg else None)
        if stg:
            stg.publish()
        return _rc_, out_

    link = args.url
    from utils import short_links
    if short_links.is_short_link(link):
        try:
            resolved = short_links.resolve(link)
        except short_links.ShortLinkError as e:
            raise SystemExit(f'Could not resolve the Deezer share link: {e}\n'
                             f'Open it in a browser and pass the deezer.com/track|album|playlist|artist URL.')
        log(f'Share link -> {resolved}')
        link = resolved
    forced_isrcs = None
    os.chdir(SCRIPT_DIR)
    core = Core()
    # Apple Music song/album/artist/playlist/station links are read from Apple itself when its module works:
    # MusicLink would swap in another service's edition (with its own track list).
    apple_src = apple_source(core, link, active)
    from utils import musiclink as _ml
    foreign = _ml.is_foreign(link) and not apple_src
    spotify_item = ('spotify.com' in link) and ('/track/' in link or '/album/' in link)
    if foreign or (spotify_item and (args.musiclink or _spotify_tracks_blocked())):
        res = translate_with_musiclink(link, settings, prefer)
        if res == 'nokey':
            if foreign:
                raise SystemExit(
                    'This link is not on Tidal / Deezer / Qobuz. To read links from other platforms (Apple Music, '
                    'YouTube Music, ...) abq translates them with MusicLink: create a free key at '
                    'https://musiclink.one and save it, alone on one line, in config/musiclink_key.txt '
                    '(or in the MUSICLINK_API_KEY environment variable).')
            log('  (no MusicLink key set -> using the Spotify API)')
        elif res:
            who = f'{res.get("artist") or "?"} - {res.get("title") or "?"}'
            if res.get('url'):
                link = res['url']
                log(f'MusicLink: {who} -> {res["via"]}: {link}')
            else:
                forced_isrcs = {res['isrc']}
                log(f'MusicLink: {who} -> ISRC {res["isrc"]} (no Qobuz/Tidal/Deezer link; probing by ISRC)')
        elif foreign:
            raise SystemExit('MusicLink found no match for this link (only tracks, albums and artists can be '
                             'translated; playlists cannot).')
        else:
            log('  MusicLink had no answer -> using the Spotify API')
    if forced_isrcs is not None:
        src_service, mtype, mid = 'musiclink', 'track', next(iter(forced_isrcs))
    elif apple_src:
        src_service, (mtype, mid) = 'applemusic', apple_src
    else:
        src_service, mtype, mid = parse_media_url(link)
    # Only real download services (qobuz/tidal/deezer) join the candidate pool.
    # A Spotify source is metadata-only: it supplies ISRCs, never FLAC. An Apple
    # source is already active and keeps its place (last): it still loses ties.
    # A service in disabled_services (cancelled subscription) stays a reader only:
    # its link still lists the tracks, but nothing is downloaded from it.
    off = {str(s).strip().lower() for s in (cfg.get('disabled_services') or [])}
    if src_service in ALL_SERVICES and src_service not in active and src_service not in off:
        active = [src_service] + active
        if src_service not in cfg['search_only_services']:
            prefer = [src_service] + [s for s in prefer if s != src_service]
    # A service whose login fails (expired Deezer ARL, ...) is skipped, not fatal.
    # The link's own service is needed to read the link, so it is not skipped.
    for svc in [s for s in active if s not in (src_service, 'applemusic')]:
        if not core.available(svc):
            active = [s for s in active if s != svc]
            prefer = [s for s in prefer if s != svc]
    log(f'Source: {src_service} {mtype} {mid}')
    log(f'Target quality: {target} (download @ {dlq}); services: {", ".join(active)}; '
        f'{"credited=" + str(credited) + "; " if mtype == "artist" else ""}'
        f'dedup={not args.no_dedup and cfg["dedup_with_library"]}')

    lyrics_ready = False   # set once the song list is final (not on --dry)
    try:
        union = {}  # isrc -> {service: (id, bd, sr)}
        _ORPHAN_ISRCS.clear()
        artist_name = ''  # set below for artist links; kept '' for album/track/playlist

        # A Spotify artist (or any Spotify link) has no FLAC and no enumerator, so
        # it always goes through the ISRC-probe path below, never the union path.
        if mtype == 'artist' and src_service in ALL_SERVICES:
            # ---- artist name (cheap; for logging + name-search fallback) ----
            artist_name = artist_name_of(core, src_service, mid)
            if artist_name:
                log(f'Artist: {artist_name}')

            # ---- enumerate the source discography ----
            log(f'\nEnumerating {src_service} discography...')
            per_service = {src_service: enumerate_cached(
                src_service, core.session(src_service), mid, credited, args.max_albums,
                not args.all_album_tracks, own_albums, artist_name, use_cache=not args.no_cache)}
            log(f'  {src_service}: {len(per_service[src_service])} recordings with ISRC')

            src_set = set(per_service[src_service].keys())
            sample_isrcs = list(src_set)[:12]

            # ---- resolve + enumerate the other services ----
            for svc in active:
                if svc == src_service or svc not in ENUMERATORS:
                    continue
                if svc == 'applemusic' and not _apple_api(core):
                    continue  # wrapper down: already reported once, carry on without Apple
                log(f'\nResolving artist on {svc}...')
                aid, method = resolve_artist(core, svc, sample_isrcs, artist_name)
                if not aid:
                    continue
                log(f'Enumerating {svc} discography...')
                mp = enumerate_cached(svc, core.session(svc), aid, credited, args.max_albums,
                                      not args.all_album_tracks, own_albums, artist_name,
                                      use_cache=not args.no_cache)
                # Verify a name-resolved artist really is the same person: its ISRCs
                # must overlap the source. Guards the union against a same-name match.
                if method == 'name' and src_set and mp:
                    overlap = len(src_set & set(mp.keys()))
                    if overlap == 0:
                        log(f'  {svc}: 0 ISRC overlap with source -> likely the wrong '
                            f'"{artist_name}"; discarding {len(mp)} tracks.')
                        continue
                    log(f'  {svc}: {overlap} shared ISRC(s) with source (name match verified)')
                _warn_mixed_profile(svc, src_set, mp, artist_name)
                per_service[svc] = mp
                log(f'  {svc}: {len(mp)} recordings with ISRC')

            for svc, mp in per_service.items():
                for isrc, cand in mp.items():
                    union.setdefault(isrc, {})[svc] = cand
            log(f'\nUnion: {len(union)} unique recordings across {", ".join(per_service)}')
            _adopt_orphans(core, union, active)
            # Recordings the Apple discography did not list (other artist ids, other
            # releases) may still be on Apple: look those up by ISRC.
            rest = [i for i in union if 'applemusic' not in union[i]]
            if 'applemusic' in active and rest and _apple_api(core):
                log(f'Checking Apple Music for {len(rest)} more recording(s) by ISRC...')
                _apple_isrc_fetch(core, rest)
                hits = 0
                for isrc in rest:
                    cand = _APPLE_ISRC_CACHE.get(isrc)
                    if cand:
                        union[isrc]['applemusic'] = cand
                        hits += 1
                log(f'  applemusic: {hits} more recording(s) with lossless ALAC')
            _drop_foreign_credits(union, src_set, artist_name)
        else:
            # ---- track / album / playlist: read the source ISRCs, then look each
            # recording up on every service and keep the best FLAC ----
            log(f'\nReading {mtype} {mid} from {src_service}...')
            isrcs = forced_isrcs if forced_isrcs is not None else source_isrcs(core, src_service, mtype, mid)
            log(f'  {len(isrcs)} recording(s) with ISRC in the {mtype}')
            if 'tidal' in active:
                _tidal_guest_isrc_fetch(sorted(isrcs))  # 20 ISRCs per guest request
            if 'applemusic' in active:
                _apple_isrc_fetch(core, isrcs)          # 25 ISRCs per catalog request
            spared = 0
            for i, isrc in enumerate(sorted(isrcs), 1):
                for svc in sorted(active, key=lambda s: s == 'deezer'):   # Deezer last: it may not be needed
                    if svc == 'deezer' and not deezer_can_win(union.get(isrc, {}), target, prefer):
                        spared += 1
                        continue
                    cand = probe_isrc(core, svc, isrc)
                    if cand:
                        union.setdefault(isrc, {})[svc] = cand
                if len(isrcs) > 25 and i % 25 == 0:
                    log(f'  probed {i}/{len(isrcs)} ISRCs across services...')
            log(f'\nChecked {len(union)}/{len(isrcs)} recording(s) available on {", ".join(active)}')
            if spared:
                log(f'  Deezer not asked for {spared} recording(s) another service has above CD quality')

        refine_tidal_quality(union)

        # ---- library dedup ----
        idx = None
        skipped_have = 0
        if not args.no_dedup and cfg['dedup_with_library']:
            root = cfg['library_root'] or out_path
            try:
                from orpheus.isrc_library_index import IsrcLibraryIndex
                idx = IsrcLibraryIndex(root, CONFIG_DIR, print_fn=log)
                if not idx.is_built():
                    log(f'  [dedup] ISRC index for "{root}" not built yet -> not skipping anything.')
                    log(f'          Build it once with:  python isrc_index_tool.py --dir "{root}" --build')
                    idx = None
                else:
                    log(f'  [dedup] using ISRC index: {idx.db_path}')
            except Exception as e:
                log(f'  [dedup] disabled ({e})')
                idx = None

        # ---- plan ----
        library = {}       # isrc -> copies in the library under that same ISRC
        if idx is not None:
            for isrc in union:
                try:
                    library[isrc] = idx.candidates(isrc)
                except Exception:
                    library[isrc] = []
            fill_missing_facts([i for i, have in library.items() if not have])
        other_isrc = 0
        plan = []  # (isrc, ordered_services)
        no_source = 0
        upgrades = 0
        only_search = []  # (isrc, cands): found only on search-only services, never downloaded
        for isrc, cands in union.items():
            order = choose_service(cands, target, prefer, isrc if cfg['alternate_ties'] else None)
            if not order:
                no_source += 1
                if any(s in cands for s in cfg['search_only_services']):
                    if library.get(isrc):
                        continue              # already in the library: nothing to report
                    only_search.append((isrc, cands))
                continue
            if args.exact and target == 'hires' and cands[order[0]][1] < 24:
                continue  # exact hi-res requested, none available
            if idx is not None:
                try:
                    have = library[isrc] or same_song_copies(idx, isrc, cands, order)
                    if have:
                        if not (upgrade and target != 'lossless' and offers_upgrade(have[0], cands[order[0]])):
                            skipped_have += 1
                            other_isrc += not library[isrc]
                            continue
                        upgrades += 1
                except Exception:
                    pass
            plan.append((isrc, order))

        if idx is not None:
            idx.close()

        if args.limit and len(plan) > args.limit:
            plan = plan[:args.limit]

        log(f'\nTo download: {len(plan)}{f" (quality upgrades: {upgrades})" if upgrades else ""}   |   '
            f'already in library: {skipped_have}'
            f'{f" ({other_isrc} under another ISRC)" if other_isrc else ""}   |   '
            f'no FLAC source: {no_source}')
        if only_search:
            log(f'  found only on {"/".join(cfg["search_only_services"])} (not downloaded from there): '
                f'{len(only_search)}')
            report = os.path.join(SCRIPT_DIR, 'not_downloadable.tsv')
            log(f'  (also saved to {report})')
            stamp = time.strftime('%Y-%m-%d %H:%M')
            with open(report, 'a', encoding='utf-8') as rep:
                for isrc, cands in only_search:
                    for svc in cfg['search_only_services']:
                        if svc in cands:
                            tid, bd, sr = cands[svc]
                            log(f'    {isrc}  {svc} {bd}bit/{sr}kHz  {track_url(svc, tid)}')
                            rep.write(f'{stamp}\t{link}\t{isrc}\t{svc}\t{bd}bit/{sr}kHz\t'
                                      f'{track_url(svc, tid)}\n')

        # winners by primary service/quality
        primary_counts = {}
        for _isrc, order in plan:
            primary_counts[order[0]] = primary_counts.get(order[0], 0) + 1
        if primary_counts:
            log('  best-source split: ' + ', '.join(f'{s}={n}' for s, n in primary_counts.items()))

        if args.dry:
            log('\n=== DRY RUN (no downloads) ===')
            for isrc, order in plan[:200]:
                svc = order[0]
                tid, bd, sr = union[isrc][svc]
                # target=lossless always downloads 16-bit even if the catalog is hi-res
                shown = '16bit/44.1kHz' if target == 'lossless' else f'{bd}bit/{sr}kHz'
                log(f'  {isrc}  -> {svc} @ {dlq} ({shown})  {track_url(svc, tid)}')
            if len(plan) > 200:
                log(f'  ... and {len(plan) - 200} more')
            return

        # lyrics of every song of this link that ends up in the library (after delivery)
        lyrics_ready = bool(cfg['lyrics_folder'])
        if args.lrc_only:
            log('\n--lrc-only: no audio downloaded; saving the missing lyrics of the songs in the library')
            return

        if not plan:
            log('Nothing to download.')
            return

        # ---- download: one orpheus.py call per (primary service, dlq) batch ----
        order_by_isrc = dict(plan)
        by_service = {}  # svc -> list of (isrc, tid, url), in plan order
        for isrc, order in plan:
            svc = order[0]
            tid = str(union[isrc][svc][0])
            by_service.setdefault(svc, []).append((isrc, tid, track_url(svc, tid)))

        # A primary track is FAILED unless orpheus reports it present (downloaded or
        # already in library). Detected from captured stdout -> catches every failure
        # mode (404 / dead id / flac-omit / "Track unavailable" / region lock) with
        # no library walk and without trusting orpheus' always-zero exit code.
        failed_direct = set()
        new_isrcs = set()  # ISRCs newly downloaded this run (for --verify-hires)
        suspect_files = {}  # isrc -> reason, from orpheus' post-download check
        for svc in [s for s in prefer if s in by_service]:
            entries = by_service[svc]
            log(f'\n=== Downloading {len(entries)} track(s) from {svc} @ {dlq} ===')
            for i in range(0, len(entries), 40):
                chunk = entries[i:i + 40]
                _rc, out = run_batch([u for _i, _t, u in chunk])
                dl, pres = outcomes_from_output(out)
                ok = dl | pres
                susp = suspects_from_output(out)
                for isrc, tid, _u in chunk:
                    if tid not in ok:
                        failed_direct.add(isrc)
                    elif tid in dl:
                        new_isrcs.add(isrc)
                        if tid in susp:
                            suspect_files[isrc] = susp[tid]

        # ---- cross-service fallback: retry each failed ISRC on its next-best
        # service, in preference order, until one has it (downloaded or present). ----
        failed = failed_direct
        recovered = set()          # newly downloaded from a fallback service
        present_elsewhere = set()  # already in the library (confirmed while retrying)
        # Build fallback candidates per failed ISRC: first the remaining union sources,
        # then a probe-by-ISRC on any service the artist enumeration did not cover. This
        # recovers collab / appears-on tracks that only one service listed in the
        # discography (so the union has no alternative) even though another service has
        # the FLAC under the same ISRC — e.g. a feature on someone else's album.
        retry = []
        tried_by_isrc = {}
        for isrc, order in plan:
            if isrc not in failed:
                continue
            alts = list(order[1:])
            covered = set(order)
            for svc in prefer:
                if svc in covered:
                    continue
                cand = probe_isrc(core, svc, isrc)
                if cand:
                    union.setdefault(isrc, {})[svc] = cand
                    alts.append(svc)
            tried_by_isrc[isrc] = list(order) + [s for s in alts if s not in order]
            if alts:
                retry.append((isrc, alts))
        if retry:
            log(f'\n=== ISRC fallback: {len(retry)} track(s) failed on best source; '
                f'retrying on next-best / probed service(s) ===')
            for isrc, alts in retry:
                for svc in alts:
                    tid = str(union[isrc][svc][0])
                    log(f'  retry {isrc} via {svc}')
                    _rc, out = run_batch([track_url(svc, tid)])
                    dl, pres = outcomes_from_output(out)
                    if tid in dl:
                        recovered.add(isrc)
                        new_isrcs.add(isrc)
                        why = suspects_from_output(out).get(tid)
                        if why:
                            suspect_files[isrc] = why
                        break
                    if tid in pres:
                        present_elsewhere.add(isrc)
                        break

        # ---- visibility: tell the truth. orpheus logs "NO ERRORS" for tracks it
        # never downloaded, so a big batch would drop them silently otherwise. ----
        handled = recovered | present_elsewhere
        unrecovered = [isrc for isrc, _order in plan
                       if isrc in failed and isrc not in handled]
        if recovered:
            log(f'\n✔ recovered {len(recovered)} track(s) newly downloaded via '
                f'cross-service fallback')
        if present_elsewhere:
            log(f'\n• {len(present_elsewhere)} failed track(s) were already in the '
                f'library (confirmed during fallback)')
        if unrecovered:
            log(f'\n⚠️ {len(unrecovered)} track(s) could NOT be downloaded from the '
                f'tried service(s) for THIS account (restricted / unavailable here; '
                f'the FLAC may exist in the catalog or for another account):')
            for isrc in unrecovered:
                tried_list = tried_by_isrc.get(isrc) or order_by_isrc.get(isrc, [])
                tried = '/'.join(tried_list) or '?'
                # every other active service was also probed by ISRC: say so, so a
                # single "tried" service doesn't read as "nobody else was asked"
                no_flac = '/'.join(s for s in prefer if s not in tried_list)
                log(f'    {isrc}  (tried: {tried}'
                    f'{"; no playable FLAC on: " + no_flac if no_flac else ""})')

        # ---- optional: verify hi-res authenticity of what was just downloaded ----
        fake_rows = []
        if verify_hires and dlq == 'hifi' and new_isrcs:
            fake_rows = verify_hires_files(new_isrcs, union, order_by_isrc, out_path, cfg,
                                           args.url, artist_name)

        # ---- persist for later revisit: config/abq_pendientes.csv ----
        stamp = time.strftime('%Y-%m-%d')
        pend = [{'date': stamp, 'source': args.url, 'artist': artist_name,
                 'title': _TITLES.get(isrc, ''), 'isrc': isrc,
                 'reason': 'unrecoverable', 'available_from': '',
                 'tried': '/'.join(tried_by_isrc.get(isrc) or order_by_isrc.get(isrc, []))}
                for isrc in unrecovered]
        seen_pre = set()
        for svc, isrc, avail, title in _PRERELEASE:
            if isrc in seen_pre:
                continue
            seen_pre.add(isrc)
            pend.append({'date': stamp, 'source': args.url, 'artist': artist_name,
                         'title': title or _TITLES.get(isrc, ''), 'isrc': isrc,
                         'reason': 'pre-release', 'tried': svc, 'available_from': avail})
        sus_rows = []
        if suspect_files:
            log(f'\n⚠️ {len(suspect_files)} downloaded file(s) look wrong (kept, not deleted) -> '
                f'listed in abq_pendientes.csv:')
            for isrc, why in suspect_files.items():
                log(f'    {isrc}: {why}')
                sus_rows.append({'date': stamp, 'source': args.url, 'artist': artist_name,
                                 'title': _TITLES.get(isrc, ''), 'isrc': isrc,
                                 'reason': f'download-check: {why}',
                                 'tried': '/'.join(order_by_isrc.get(isrc) or []), 'available_from': ''})
        append_pendientes(pend + fake_rows + sus_rows)

        log('\nDone.')
    finally:
        if stage_box['stage'] is not None:
            try:
                st = stage_box['stage'].finish()
                log(f'  [stage] delivered {st["moved"]} file(s)'
                    f'{", " + str(st["reused"]) + " already identical in the library" if st["reused"] else ""}'
                    f'{", " + str(st["skipped"]) + " dropped (recording already in the library)" if st["skipped"] else ""}'
                    f'{", " + str(st.get("upgraded", 0)) + " replaced a lower-quality copy" if st.get("upgraded") else ""}'
                    f'{", " + str(len(st["failed"])) + " kept in staging for retry" if st["failed"] else ""}')
            except Exception as e:
                log(f'  [stage] final delivery failed ({e}); files stay in staging and are retried next run')
        if lyrics_ready:
            try:
                save_lyrics(core, union, cfg, cfg['library_root'] or out_path)
            except Exception as e:
                log(f'  [lyrics] skipped ({e})')
        core.close()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        log('\n^C - aborted')
