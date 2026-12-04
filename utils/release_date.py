"""One release date per album (UPC) across the four services.

Each service stores the date the label sent it: Deezer often shows the date of a
re-delivery, Apple/Qobuz the original one. The album folder and the date tag use
the EARLIEST plausible date any of TIDAL, Qobuz, Deezer and Apple Music reports
for the UPC, so every service files the album under the same year. The (P) year
is used only when no service gives a date. Results are cached per UPC; any
failure returns None and the caller keeps the service's own date.
"""
import json
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import requests

from utils.atomic_io import file_lock, replace_retry, temporary_sibling

CONFIG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config')
CACHE_PATH = os.path.join(CONFIG_DIR, 'release_dates.json')
TIMEOUT = 15
_mutex = threading.Lock()
_memory = {}
_tidal = {'tok': None}


def norm_upc(upc):
    return re.sub(r'\D', '', str(upc or '')).lstrip('0')


def _day(value):
    m = re.match(r'\s*(\d{4})-(\d{2})-(\d{2})', str(value or ''))
    if not m:
        return None
    try:
        d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None
    return d.isoformat() if 1900 <= d.year and d <= date.today() else None


def _p_year(text):
    m = re.search(r'(?:℗|\(P\))\s*(\d{4})', str(text or ''))
    return int(m.group(1)) if m else None


def _settings():
    try:
        with open(os.path.join(CONFIG_DIR, 'settings.json'), encoding='utf-8') as f:
            return json.load(f).get('modules', {})
    except Exception:
        return {}


def _deezer(upc):
    d = requests.get(f'https://api.deezer.com/album/upc:{upc}', timeout=TIMEOUT).json()
    return (_day(d.get('release_date')), None) if 'error' not in d else (None, None)


def _apple(upc):
    rows = requests.get('https://itunes.apple.com/lookup', params={'upc': upc},
                        timeout=TIMEOUT).json().get('results') or []
    al = next((r for r in rows if r.get('collectionType') == 'Album' or r.get('wrapperType') == 'collection'), None)
    return (_day(al.get('releaseDate')), _p_year(al.get('copyright'))) if al else (None, None)


def _tidal_get(path, cfg):
    for _ in range(2):
        if not _tidal['tok']:
            r = requests.post('https://auth.tidal.com/v1/oauth2/token', timeout=TIMEOUT,
                              data={'client_id': cfg['guest_token'], 'client_secret': cfg['guest_secret'],
                                    'grant_type': 'client_credentials'})
            r.raise_for_status()
            _tidal['tok'] = r.json()['access_token']
        r = requests.get('https://openapi.tidal.com/v2' + path, timeout=TIMEOUT,
                         headers={'Authorization': f'Bearer {_tidal["tok"]}',
                                  'accept': 'application/vnd.api+json'})
        if r.status_code == 401:
            _tidal['tok'] = None
            continue
        r.raise_for_status()
        return r.json()
    return {}


def _tidal_lookup(upc):
    cfg = _settings().get('tidal') or {}
    if not (cfg.get('guest_token') and cfg.get('guest_secret')):
        return None, None
    days, p = [], None
    for code in {upc, upc.zfill(12), upc.zfill(13)}:
        for it in _tidal_get(f'/albums?countryCode=US&filter[barcodeId]={code}', cfg).get('data') or []:
            at = it.get('attributes') or {}
            days.append(_day(at.get('releaseDate')))
            cr = at.get('copyright')
            p = p or _p_year(cr.get('text') if isinstance(cr, dict) else cr)
    days = [d for d in days if d]
    return (min(days) if days else None), p


def _qobuz_lookup(upc, qobuz_search):
    if qobuz_search is None:
        return None, None
    al = None
    for code in (upc.zfill(13), upc.zfill(12)):   # Qobuz finds the barcode only with its zeros
        al = next((a for a in qobuz_search(code) or [] if norm_upc(a.get('upc')) == upc), None)
        if al:
            break
    if not al:
        return None, None
    return _day(al.get('release_date_original')), _p_year(al.get('copyright'))


def _read_cache():
    try:
        with open(CACHE_PATH, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _write_cache(upc, row):
    try:
        with file_lock(CACHE_PATH, timeout=10):
            data = _read_cache()
            data[upc] = row
            tmp = temporary_sibling(CACHE_PATH)
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, sort_keys=True)
            replace_retry(tmp, CACHE_PATH)
    except Exception:
        pass   # cache is only an optimisation


def pick(sources, p_years=()):
    """Earliest plausible date of the services; the (P) year only when none has one."""
    days = sorted(d for d in sources.values() if d)
    if days:
        return days[0]
    years = [y for y in p_years if y]
    return f'{min(years)}-01-01' if years else None


def resolve(upc, qobuz_search=None):
    """{'date': 'YYYY-MM-DD', 'sources': {service: date}} for the album, or None."""
    upc = norm_upc(upc)
    if not upc:
        return None
    with _mutex:
        if upc in _memory:
            return _memory[upc]
    row = _read_cache().get(upc)
    if row is None:
        lookups = {'deezer': lambda: _deezer(upc), 'applemusic': lambda: _apple(upc),
                   'tidal': lambda: _tidal_lookup(upc), 'qobuz': lambda: _qobuz_lookup(upc, qobuz_search)}
        sources, p_years, failed = {}, [], False
        with ThreadPoolExecutor(4) as pool:
            futures = {svc: pool.submit(fn) for svc, fn in lookups.items()}
            for svc, fut in futures.items():
                try:
                    day, p = fut.result()
                except Exception:
                    failed, day, p = True, None, None
                sources[svc] = day
                p_years.append(p)
        chosen = pick(sources, p_years)
        row = {'date': chosen, 'sources': sources} if chosen else None
        if row and not failed:
            _write_cache(upc, row)   # a partial answer is retried next time
    with _mutex:
        _memory[upc] = row
    return row
