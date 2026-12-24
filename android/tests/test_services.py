"""Catalog and worker only know services through these names."""
import inspect

import pytest

import conftest  # noqa: F401  puts the app's Python folder on the path
from conftest import run
import bridge
import catalog

FUNCTIONS = {
    'parse': 3, 'module': 0, 'has_session': 0, 'check_session': 0, 'quality': 1, 'set_quality': 1, 'single': 2,
    'discography': 2, 'album_size': 1, 'edition': 2, 'track_row': 1, 'song': 1, 'withdrawn': 1, 'copies': 1}
OF_ARTISTS = ('discography', 'album_size', 'edition')


@pytest.mark.parametrize('name', catalog.NAMES)
def test_every_service_has_the_whole_interface(name):
    service = bridge.service(name)
    assert service.TITLE and service.KINDS and service.GONE and callable(service.sign_in)
    wanted = {n: count for n, count in FUNCTIONS.items() if 'artist' in service.KINDS or n not in OF_ARTISTS}
    assert {n: len(inspect.signature(getattr(service, n)).parameters) for n in wanted} == wanted


def test_every_sign_in_survives_starting_the_app_again(tmp_path):
    """OrpheusDL drops at the start the session of Deezer when nothing says which settings it was made with."""
    first = '''
bridge.orpheus()
for name, key in (('deezer', 'arl'), ('tidal', 'sessions')): bridge.store(name, key, 'fake')
show(1)
'''
    again = "bridge.orpheus(); show([bridge.stored('deezer', 'arl'), bridge.stored('tidal', 'sessions')])"
    run(tmp_path, first)
    assert [run(tmp_path, again) for _ in range(2)] == [['fake', 'fake']] * 2
