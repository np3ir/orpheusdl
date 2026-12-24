import json

import pytest

from aio import i18n, naming

O = {'Host': 'localhost:8765', 'Origin': 'http://localhost:8765'}
F = {'global': {'formatting': {'single_full_path_format': '{album_artist}/{name}', 'metadata_separator': ' / '}}}


@pytest.fixture
def settings(dirs):
    path = dirs[0] / 'config' / 'settings.json'
    path.write_text(json.dumps(F), encoding='utf-8')
    return lambda: json.loads(path.read_text(encoding='utf-8'))['global']['formatting']


def save(client, folders, names):
    return client.post('/api/naming', json={'folders': folders, 'names': names}, headers=O)


def test_every_choice_offered_is_good_and_comes_back_the_same():
    for folders in naming.FOLDERS:
        for name in naming.NAMES:
            assert naming.split(naming.join(folders, name)) == (folders, name)


def test_saved_where_abq_reads_it_and_nothing_else_changes(client, settings):
    assert save(client, '{genre}/{album_artist}', '{artist} - {name}').status_code == 200
    assert settings() == {'single_full_path_format': '{genre}/{album_artist}/{artist} - {name}', 'metadata_separator': ' / '}
    page = client.get('/ajustes?lang=es', headers=O).text
    assert 'value="{genre}/{album_artist}"' in page


@pytest.mark.parametrize('folders, names, why', [
    ('{album_artist}', '{artist}', 'format_needs_title'),
    ('{artista}', '{name}', 'format_unknown'),
    ('{album_artist', '{name}', 'format_unknown'),
    ('{album.__class__}', '{name}', 'format_unknown'),
    ('../{album_artist}', '{name}', 'format_bad_sign'),
    ('/{album_artist}', '{name}', 'format_bad_sign'),
    ('{album_artist}', '{artist}/{name}', 'format_bad_sign'),
    ('C:{album_artist}', '{name}', 'format_bad_sign'),
])
def test_a_wrong_format_is_refused_and_not_saved(client, settings, folders, names, why):
    r = save(client, folders, names)
    assert r.status_code == 400 and r.json()['detail'] == why and why in i18n.TEXT['es']
    assert settings() == F['global']['formatting']


def test_every_piece_is_explained_in_both_languages():
    for text in i18n.TEXT.values():
        for piece in naming.SAMPLE:
            assert text[f'piece_{piece}'] and text[f'means_{piece}']


def test_the_music_folder_itself(client, settings):
    assert save(client, '', '{artist} - {name}').status_code == 200
    assert settings()['single_full_path_format'] == '{artist} - {name}'
