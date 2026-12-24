"""Where a song goes and how its file is called, as the owner chose."""
import pytest

import naming
from test_worker import world

SONG = {'albumartist': 'Édith Piaf', 'artist': 'Édith Piaf, Théo', 'album': 'Olympia', 'title': 'Milord', 'date': '1961',
        'tracknumber': '03', 'discnumber': '1', 'totaldiscs': '1', 'itunesadvisory': '1'}
TWO = {**SONG, 'discnumber': '2', 'totaldiscs': '2'}


def place(song, folders='', names=''):
    return '/'.join(filter(None, naming.place(lambda name: song.get(name, ''), '03. As it came.flac', folders, names)))


@pytest.fixture(autouse=True)
def default():
    yield
    naming.choose('', '')


@pytest.mark.parametrize('folders, folder, folder_of_two', [
    ('', 'Édith Piaf/Olympia', 'Édith Piaf/Olympia/CD 2'),
    ('artist_year', 'Édith Piaf/(1961) Olympia', 'Édith Piaf/(1961) Olympia/CD 2'),
    ('pc', 'E/Édith Piaf/(1961) Olympia', 'E/Édith Piaf/(1961) Olympia/CD 2'),
    ('artist', 'Édith Piaf', 'Édith Piaf'),
    ('none', '', ''),
    ('from another version', 'Édith Piaf/Olympia', 'Édith Piaf/Olympia/CD 2'),
])
def test_folders(folders, folder, folder_of_two):
    assert place(SONG, folders) == '/'.join(filter(None, [folder, '03. As it came.flac']))
    assert place(TWO, folders) == '/'.join(filter(None, [folder_of_two, '03. As it came.flac']))


@pytest.mark.parametrize('names, name', [
    ('', '03. As it came'), ('number_title', '03. Milord'), ('artist_title', 'Édith Piaf, Théo - Milord'),
    ('title_artist', 'Milord - Édith Piaf, Théo'), ('pc', '1-03. Milord (explicit)'), ('from another version', '03. As it came')])
def test_names(names, name):
    assert place(SONG, 'none', names) == name + '.flac'


def test_the_same_as_on_the_pc():
    """The disc is in the name there, so it has no folder of its own."""
    assert place(TWO, 'pc', 'pc') == 'E/Édith Piaf/(1961) Olympia/2-03. Milord (explicit).flac'
    assert place({**SONG, 'albumartist': '50 Cent', 'itunesadvisory': '2'}, 'pc', 'pc') == '#/50 Cent/(1961) Olympia/1-03. Milord.flac'


def test_what_the_file_does_not_say_leaves_no_gap():
    bare = {'artist': 'AC/DC', 'album': 'Live', 'title': 'What?'}
    assert place(bare, 'pc', 'pc') == 'A/AC_DC/Live/What_.flac'
    assert place(bare, 'artist_year', 'number_title') == 'AC_DC/Live/What_.flac'
    assert place({}, 'none', 'artist_title') == '03. As it came.flac'


def test_the_choice_reaches_the_phone_but_playlists_keep_their_order(tmp_path):
    got = world(tmp_path, '''
import naming
tags.update(date='1959', tracknumber='02', discnumber='1')
naming.choose('pc', 'pc'); ask(ids=['1'], kind='track'); go()
playlists['P'] = PlaylistInfo(name='L', creator='c', tracks=['1'], release_year=2020, track_extra_kwargs={'data': {'1': song('1')}})
ask(ids=['P'], kind='playlist', place='playlist:P', title='L'); go()
show([f[:2] for f in phone.files.values()])
''')
    assert got == [['Music/OrpheusDL/M/Miles Davis/(1959) Kind of Blue', '1-02. Song 1.flac'], ['Music/OrpheusDL/Playlists/L', '001 - X - Song 1.flac']]


@pytest.mark.parametrize('folders, names, expected', [
    ('{genre}/{album_artist}/{album}', '{name}', 'Chanson/Édith Piaf/Olympia/Milord'),
    ('{label} [{quality}]/{album}', '{artist} - {album} - {track_number} - {name}', 'Columbia [24-96]/Olympia/Édith Piaf, Théo - Olympia - 03 - Milord'),
    ('{release_year}/{artist_initials}', '{isrc} {name}{explicit}', '1961/E/FR1 Milord (explicit)'),
    ('Mi música/{album}', '{disc_number}{track_number} {name}', 'Mi música/Olympia/103 Milord'),
])
def test_the_owner_writes_the_format(folders, names, expected):
    song = {**SONG, 'genre': 'Chanson', 'label': 'Columbia', 'isrc': 'FR1', 'quality': '24-96'}
    assert place(song, folders, names) == expected + '.flac'


def test_pieces_the_song_does_not_have_leave_no_empty_folder_nor_brackets():
    bare = {'artist': 'X', 'album': 'Y', 'title': 'Z'}
    assert place(bare, '{genre}/{album_artist}/({release_year}) {album} [{label}]/{cd}', '{track_number} - {name} ({isrc})') == 'X/Y/Z.flac'


def test_a_format_cannot_leave_the_folder_nor_make_folders_of_a_name():
    song = {**SONG, 'album': '../../x', 'title': 'a/b'}
    assert place(song, '../{album}', '{name}/{album}') == '_.._x/a_b_.._.._x.flac'


def test_the_disc_folder_only_when_asked_for_and_needed():
    assert place(TWO, '{album}', '{name}') == 'Olympia/Milord.flac'
    assert place(TWO, '{album}/{cd}', '{name}') == 'Olympia/CD 2/Milord.flac'
    assert place(TWO, '{album}/{cd}', '{disc_number}-{name}') == 'Olympia/2-Milord.flac'


def test_titles_that_start_or_end_with_a_dash_are_kept_whole():
    assert place({**SONG, 'title': '-'}, 'none', 'number_title') == '03. -.flac'
    assert place({**SONG, 'title': '(What) - '}, 'none', '{name}') == '(What) -.flac'


def test_the_real_quality_can_be_in_the_name(tmp_path):
    got = world(tmp_path, """
import naming
naming.choose('{album} [{quality}]', '{name} [{quality}]'); ask(ids=['1'], kind='track'); go(); show(list(phone.files.values())[0][:2])
""")
    assert got[0].startswith('Music/OrpheusDL/Kind of Blue [16-') and got[1].startswith('Song 1 [16-')


def test_the_screen_and_this_module_agree():
    import re
    from conftest import ROOT
    screen = (ROOT / 'app/src/main/java/com/elvigilante/orpheus/Screens.kt').read_text(encoding='utf-8')
    offered = [re.findall(r'"([^"]*)" to "[^"]*"', screen.split(f'private val {name} = listOf(')[1].split('\n\n')[0].split('private val')[0]) for name in ('FOLDERS', 'NAMES')]
    for keys, known in zip(offered, (naming.FOLDERS, naming.NAMES)):
        assert len(keys) == 8 and set(known) <= set(keys) and all(k in known or '{' in k for k in keys)
    pieces = set(re.findall(r'"(\w+)" to \("', screen.split('private val PIECES')[1].split('\n\n')[0]))
    full = {**TWO, 'genre': 'g', 'label': 'l', 'isrc': 'i', 'quality': 'q'}
    assert len(pieces) == 14 and all(place(full, '{%s}/end' % p, '{name}').count('/') == 2 for p in pieces)
