"""How the folders and the files are called: a format with pieces in braces, called as in OrpheusDL's settings.
The screen keeps either a format or the name of one of these ('' is how it always was)."""
import os
import re
import unicodedata

FOLDERS = {
    '': '{album_artist}/{album}/{cd}',
    'artist_year': '{album_artist}/({release_year}) {album}/{cd}',
    'pc': '{artist_initials}/{album_artist}/({release_year}) {album}/{cd}',  # both 'pc' are the owner's settings.json on the computer
    'artist': '{album_artist}',
    'none': '',
}
NAMES = {
    '': '',  # the one OrpheusDL gave
    'number_title': '{track_number}. {name}',
    'artist_title': '{artist} - {name}',
    'title_artist': '{name} - {artist}',
    'pc': '{disc_number}-{track_number}. {name}{explicit}',
}
_PIECE = re.compile(r'\{(\w+)\}')
_folders = _names = ''


def choose(folders, names):
    global _folders, _names
    _folders, _names = folders, names


def place(tag, name, folders=None, names=None):
    """(folder, file name) for a song of the library. `tag` reads one of its tags, `name` is the one it came with."""
    folders = _format(FOLDERS, _folders if folders is None else folders)
    names = _format(NAMES, _names if names is None else names)
    artist = tag('albumartist') or tag('artist')
    first = unicodedata.normalize('NFKD', artist[:1]).encode('ascii', 'ignore').decode()[:1].upper()
    several = (tag('totaldiscs') or '1').lstrip('0') not in ('', '1')
    pieces = {
        'album_artist': artist or 'Desconocido', 'artist': tag('artist'), 'artist_initials': first if first.isalpha() else '#',
        'album': tag('album') or 'Desconocido', 'name': tag('title'), 'track_number': tag('tracknumber'), 'disc_number': tag('discnumber'),
        'release_year': tag('date')[:4], 'genre': tag('genre').split(',')[0], 'label': tag('label') or tag('organization'),
        'isrc': tag('isrc'), 'quality': tag('quality'), 'explicit': ' (explicit)' if tag('itunesadvisory') == '1' else '',
        # a folder for each disc, unless the name of the file already says it
        'cd': f"CD {tag('discnumber').lstrip('0') or 1}" if several and '{disc_number}' not in names else '',
    }
    folder = '/'.join(filter(None, (_fill(part, pieces) for part in folders.split('/'))))
    stem, extension = os.path.splitext(name)
    return folder, clean(tag('title') and _fill(names, pieces, 200) or stem, 200) + extension


def _format(known, chosen):
    return chosen if '{' in chosen else known.get(chosen, known[''])


def _fill(text, pieces, limit=120):
    """A piece the song does not have goes with its brackets and its separator. That is done before the others
    are filled in, so a title keeps its own signs."""
    text = _PIECE.sub(lambda m: m[0] if pieces.get(m[1]) or m[1] == 'explicit' else '\0', text)
    text = re.sub(r'[(\[]\s*\0\s*[)\]]', '\0', text)
    text = re.sub(r'[\s._-]*\0[\s._-]*$', '', text)
    text = re.sub(r'\0[\s._-]*', '', text)
    return _clean(_PIECE.sub(lambda m: pieces[m[1]], text), limit)


def _clean(name, limit):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]', '_', name).strip(' .')
    return name.encode()[:limit].decode(errors='ignore').strip(' .')


def clean(name, limit=120):
    """A folder or file name every Android accepts. The limit is in bytes."""
    return _clean(name, limit) or 'Desconocido'
