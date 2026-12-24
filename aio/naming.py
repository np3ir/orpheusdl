"""Folders and file names, as the page offers them. abq downloads song by song, so
OrpheusDL reads them all from one setting: single_full_path_format = folders/name."""
import re

SETTING = 'single_full_path_format'
FOLDERS = ('{artist_initials}/{album_artist}/({release_year}) {album}', '{album_artist}/({release_year}) {album}/{cd}',
           '{album_artist}/{album}/{cd}', '{album_artist} - {album}/{cd}', '{genre}/{album_artist}/{album}/{cd}',
           '{release_year}/{album_artist}/{album}/{cd}', '{album_artist}', '')
NAMES = ('{disc_number}-{track_number}. {name}{explicit}', '{track_number}. {name}', '{track_number}. {artist} - {name}',
         '{artist} - {name}', '{name} - {artist}', '{artist} - {album} - {track_number} - {name}', '{name}')
# What a piece looks like in the example under the choices; its name and meaning are in i18n.
SAMPLE = {'album_artist': 'Coldplay', 'artist': 'Coldplay', 'artist_initials': 'C', 'album': 'Parachutes', 'name': 'Yellow',
          'track_number': '05', 'disc_number': '1', 'cd': 'CD 1', 'release_year': '2000', 'genre': 'Rock', 'label': 'Parlophone',
          'quality': '[🅷 HI-RES]', 'isrc': 'GBAYE0000267', 'explicit': ' (explicit)'}
FOLDER_PIECES = tuple(p for p in SAMPLE if p not in ('track_number', 'name', 'explicit', 'isrc'))
NAME_PIECES = tuple(p for p in SAMPLE if p != 'cd')
_PIECE = re.compile(r'\{(\w+)\}')


def example(text: str) -> str:
    """How a choice of the list looks. The disc folder is told apart, under the list."""
    return ' / '.join(filter(None, _PIECE.sub(lambda m: '' if m[1] == 'cd' else SAMPLE[m[1]], text).split('/')))


def problem(text: str, pieces, needed: str = '') -> str:
    """'' when the format is good, else the i18n key that says what is wrong."""
    used = _PIECE.findall(text)
    if any(p not in pieces for p in used) or re.search(r'[{}]', _PIECE.sub('', text)):
        return 'format_unknown'
    if needed and needed not in used:
        return 'format_needs_title'
    if re.search(r'[\\:*?"<>|\x00-\x1f]', text) or len(text) > 300:
        return 'format_bad_sign'
    if needed and '/' in text or any(part.strip(' .') == '' for part in text.split('/')) and text:
        return 'format_bad_sign'
    return ''


def split(full: str):
    folders, _, name = (full or f'{FOLDERS[0]}/{NAMES[0]}').rpartition('/')
    return folders, name


def join(folders: str, name: str) -> str:
    """Raises ValueError with the i18n key of the problem."""
    folders, name = folders.strip(), name.strip()
    wrong = problem(folders, FOLDER_PIECES) or problem(name, NAME_PIECES, 'name')
    if wrong:
        raise ValueError(wrong)
    return f'{folders}/{name}' if folders else name
