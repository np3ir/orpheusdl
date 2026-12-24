"""Finds in Qobuz, TIDAL and Deezer the music Spotify lists. When in doubt, it finds nothing.

Spotify's page does not give the ISRC, the code of a recording. Deezer's public search does,
without an account, and with it the three services are asked for that same recording.
"""
import re
import unicodedata
from collections import Counter
from itertools import chain
from time import sleep

import abq
import bridge
from bridge import NotReady, both

_VERSIONS = {'live': r'live|(?:en )?vivo|en directo|unplugged|(?:en )?conciertos?|concert', 'remix': r'remix(?:es|ed)?', 'karaoke': 'karaoke',
             'acoustic': 'acoustic|acustic[oa]', 'instrumental': 'instrumentals?', 'demo': 'demos?', 'sped': 'sped up|slowed'}


def recordings(song):
    """[{isrc, album_id}] of this song, the likeliest first. `album_id` is Deezer's."""
    if 'isrc' in song:  # it does not come from Spotify
        return [{'isrc': song['isrc'], 'album_id': ''}] if song['isrc'] else []
    title = re.sub(r'\s+', ' ', _plain(song['title'], song['artists']).replace('"', ' ')).strip(' -()[]/') or song['title']
    artist = song['artists'][0].replace('"', ' ')
    for query in (f'artist:"{artist}" track:"{title}"', f'{artist} {title}'):
        rows = [row for row in _search(query) if _same(song, row)]
        if rows:
            break
    rows.sort(key=lambda row: (_key(row['album']['title']) != _key(song['album']), abs(row['duration'] - song['seconds'])))
    found = {}
    for row in rows:
        found.setdefault(row['isrc'].upper(), {'isrc': row['isrc'].upper(), 'album_id': str(row['album']['id'])})
    return list(found.values())[:3]


def _search(query):
    for wait in (2, 4, 6):
        sleep(0.11)  # Deezer allows 50 questions every 5 seconds
        status, answer = _ask('search', q=query, limit=25)
        code = ((answer or {}).get('error') or {}).get('code')
        if status == 200 and answer is not None and code != 4:  # 4: too many questions
            return answer.get('data') or []
        sleep(wait)
    if status not in (200, 429) and _ask('infos')[0] == 200:
        return []  # only this question fails: it must not hold the whole queue
    raise NotReady('busy', 'deezer')


def _ask(path, **params):
    import requests
    try:
        reply = requests.get(f'https://api.deezer.com/{path}', params=params, timeout=20)
        return reply.status_code, reply.json() if reply.status_code == 200 else None
    except (requests.RequestException, ValueError):
        raise NotReady('network', 'deezer') from None


def _same(song, row):
    artists = song['artists']
    try:
        album = _key(row['album']['title']) == _key(song['album'])
        return (bool(row['isrc']) and _key(row['title'], artists) == _key(song['title'], artists)
                and _name(row['artist']['name']) in [_name(a) for a in artists]
                and abs(row['duration'] - song['seconds']) <= (4 if album else 2)
                and bool(row.get('explicit_lyrics')) == song['explicit']
                and (album or _versions(f"{row['title']} {row['album']['title']}") == _versions(f"{song['title']} {song['album']}")))
    except (KeyError, TypeError, AttributeError):  # an incomplete row
        return False


def _fold(text):
    """Without capitals and Latin accents. The marks of other scripts are other letters."""
    text = unicodedata.normalize('NFKD', text.casefold())
    return unicodedata.normalize('NFC', ''.join(c for c in text if not '\u0300' <= c <= '\u036f'))


def _letters(text):
    return ''.join(c for c in text if unicodedata.category(c)[0] in 'LNM')


def _versions(text):
    text = _fold(text)
    return {name for name, words in _VERSIONS.items() if re.search(rf'\b(?:{words})\b', text)}


def _plain(title, artists=()):
    """Without the guests and without the words "Remastered 2009" or "Album Version", which are the same recording.
    Whatever else goes with them stays, because it may name another one: "(Live / Remastered 2009)"."""
    def guests(found):
        inside = _name(found[1])
        return ' ' if any(_name(artist) in inside for artist in artists) else found[0]
    title = re.sub(r'(?i)[(\[]\s*(?:feat|ft|featuring)\b[^)\]]*[)\]]|\s(?:feat|ft)\. [^(\[]*?(?=\s-\s|[(\[]|$)',
                   lambda found: ' ' + ' '.join(sorted(_versions(found[0]))), title)
    title = re.sub(r'(?i)[(\[]\s*(?:with|con)\b([^)\]]*)[)\]]', guests, title)
    return re.sub(r'(?i)\b(?:\d{4}\s*-?\s*)?(?:digital(?:ly)?\s+)?remaster(?:ed)?\b(?:\s+(?:version|edition)\b)?(?:\s*-?\s*(?:in\s+)?\d{4}\b)?'
                  r'|\b(?:album|single) version\b', ' ', title)


def _key(title, artists=()):
    return _letters(_fold(_plain(title, artists))) or title.strip()


def _name(artist):
    return _letters(re.sub(r'\b(?:and|y|the)\b', '', _fold(artist))) or artist.strip()


# In the services. `trouble` collects what each one answered instead: 'auth' when its session is closed, and
# then it is not asked again, or the kind of error. The others go on.

def _try(name, trouble, question, otherwise):
    if trouble.get(name) == 'auth':
        return otherwise
    try:
        return question(bridge.service(name))
    except Exception as e:
        kind = bridge.error_kind(e)
        state = e.why if isinstance(e, NotReady) else bridge.service(name).check_session()
    if state not in ('ok', 'auth'):
        raise NotReady(state, name)
    trouble[name] = kind if state == 'ok' else 'auth'
    if state == 'auth':
        bridge.expired.add(name)
    return otherwise


def _copies(name, isrc, trouble):
    rows = _try(name, trouble, lambda service: [service.song(row) for row in service.copies(isrc)], [])
    return [row for row in rows if row['isrc'].upper() == isrc.upper()]


def find(hits, song, services, trouble, quality='lossless'):
    """Each (service, its song) that is this recording, in the order they should be tried.

    With 'hifi', by real quality, as abq does. Equal ones, and all with 'lossless', go in the order of
    `services`, but first the song of the link itself (`own`): that keeps an album together. With 'lossless' Apple is
    always the last."""
    own = song.get('own')
    if own and own['service'] in services:
        services = [own['service']] + [name for name in services if name != own['service']]
    else:
        own = None
    if quality != 'hifi':
        apple = [name for name in services if abq.last_in_cd(name)]
        others = [name for name in services if name not in apple]
        found = chain(*(_each(hits, song, some, trouble, own if own and own['service'] in some else None, False) for some in (others, apple)))
    else:
        able = [name for name in services if bridge.service(name).quality('hifi') == 'hifi']
        mine = own if own and own['service'] in able else None
        best = _by_quality(list(_each(hits, song, able, trouble, mine, True)))
        rest = [name for name in services if name not in able]
        cd = [pair for pair in best if pair[1]['quality'][0] <= 16]
        first = [(own['service'], own)] if own and not mine else []
        found = chain([pair for pair in best if pair[1]['quality'][0] > 16], first, cd, _each(hits, song, rest, trouble, None, True))
    given = set()
    for name, row in found:
        if (name, row['id']) not in given and trouble.get(name) != 'auth':  # it may have closed the session meanwhile
            given.add((name, row['id']))
            yield name, row


def _each(hits, song, services, trouble, own, best):
    if own:
        yield own['service'], own
    for hit in hits:
        for name in services:
            rows = _copies(name, hit['isrc'], trouble)
            if rows:  # the original album before a compilation
                yield name, max(rows, key=lambda row: (tuple(row['quality']) if best else (), _key(row['album']) == _key(song['album']),
                                                       row['album_artist'] == row['artist']))


def _by_quality(found):
    """TIDAL's catalogue only says "Hi-Res". Its real kHz are asked for when they decide."""
    def real(name, row):
        others = [r['quality'] for n, r in found if n != name]
        if name == 'tidal' and row['quality'][0] > 16 and any(bits > 16 and khz < 192 for bits, khz in others):
            return {**row, 'quality': abq.real_quality(row['id']) or row['quality']}
        return row
    return sorted(((name, real(name, row)) for name, row in found), key=lambda pair: tuple(pair[1]['quality']), reverse=True)


def resolve(listing, services):
    """The (service, kind, id) that is the same thing, or None when it has to go song by song."""
    kind, trouble = listing['kind'], {}
    if kind == 'playlist':
        return None
    found = globals()[f'_{kind}'](listing, services, trouble)
    closed = [name for name in services if trouble.get(name) == 'auth']
    if not found and closed and (kind != 'album' or closed == services):
        titles = ', '.join(bridge.service(name).TITLE for name in closed)
        raise ValueError(both(f'{titles} cerró tu sesión. Entra otra vez.', f'{titles} closed your session. Sign in again.'))
    if not found and trouble and kind != 'album':
        raise ValueError(explain(trouble))
    if not found and kind != 'album':
        raise ValueError(both('Ninguno de tus servicios lo tiene', 'None of your services has it'))
    return found


def explain(trouble):
    """What the services answered to a question they could not do."""
    what = ', '.join(f'{bridge.service(name).TITLE} ({kind})' for name, kind in trouble.items() if kind != 'auth')
    return both(f'Respondió con un error: {what}. Prueba otra vez con Reintentar.', f'It answered with an error: {what}. Use Try again.')


def _track(listing, services, trouble):
    song = listing['songs'][0]
    hits = recordings(song)
    if not hits:
        raise ValueError(both('No reconocí esta canción con seguridad', 'This song could not be recognised for certain'))
    return next(((name, 'track', row['id']) for name, row in find(hits, song, services, trouble)), None)


def _album(listing, services, trouble):
    """The same album: up to five of its songs are on it, and as many songs and minutes in total."""
    songs = listing['songs']
    count = len(songs)
    sample = [songs[i] for i in sorted({round(n * (count - 1) / 4) for n in range(5)})] if count else []
    known = [hits for hits in map(recordings, sample) if hits]
    if not known or len(known) * 2 < len(sample) or listing.get('listed', count) < listing.get('total', count):
        return None
    seconds = sum(song['seconds'] for song in songs)
    for name in services:
        albums = None
        for hits in known:
            here = {}
            for hit in hits:
                here.update({row['album_id']: row['album'] for row in _copies(name, hit['isrc'], trouble)})
                if name == 'deezer':  # it answers with one edition only; its search knew more
                    here.setdefault(hit['album_id'], '')
            albums = here if albums is None else {i: title for i, title in albums.items() if i in here}
            if not albums:
                break
        for album in sorted(albums, key=lambda i: _key(albums[i]) != _key(listing['title']))[:4]:
            size = _try(name, trouble, lambda service: service.single('album', album)[2:4], None)
            if size and size[0] == count and abs(size[1] - seconds) <= 2 * count:
                return name, 'album', album
    return None


def _artist(listing, services, trouble):
    """Whoever sings most of their best known songs there."""
    cache = []

    def known():
        for n, song in enumerate(listing['songs']):  # only as many as needed: each one is a question to Deezer
            if n == len(cache):
                cache.append(recordings(song))
            if cache[n]:
                yield cache[n]
    for name in services:
        votes, names, asked, answered = Counter(), {}, 0, 0
        for hits in known():
            rows = _copies(name, hits[0]['isrc'], trouble)
            asked, answered = asked + 1, answered + bool(rows)
            votes.update({row['artist_id'] for row in rows})
            names.update({row['artist_id']: row['artist'] for row in rows})
            if max(votes.values(), default=0) == 5:
                break
        for artist, count in votes.most_common(1):
            sure = count >= 3 or count * 2 > asked and _name(names[artist]) == _name(listing['title'])
            if artist and count * 2 > answered and sure:
                return name, 'artist', artist
    return None
