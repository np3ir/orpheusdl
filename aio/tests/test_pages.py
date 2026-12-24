import json
import re
from pathlib import Path

import pytest

from aio import i18n

PAGES = ['/', '/cuentas', '/apple', '/ajustes']
TEMPLATES = Path(__file__).resolve().parents[1] / 'templates'
H = {'Host': 'localhost:8765'}


@pytest.mark.parametrize('page', PAGES)
@pytest.mark.parametrize('lang', ['es', 'en'])
def test_every_page_renders_in_both_languages(client, page, lang):
    r = client.get(f'{page}?lang={lang}', headers=H)
    assert r.status_code == 200
    assert f'<html lang="{lang}"' in r.text


def test_accept_language_picks_spanish(client):
    r = client.get('/', headers={**H, 'Accept-Language': 'es-PR,es;q=0.9,en;q=0.8'})
    assert '<html lang="es"' in r.text


def test_accept_language_other_falls_back_to_english(client):
    r = client.get('/', headers={**H, 'Accept-Language': 'de-DE'})
    assert '<html lang="en"' in r.text


def test_home_without_accounts_points_to_setup(client):
    r = client.get('/?lang=es', headers=H)
    assert 'href="/cuentas?lang=es"' in r.text and i18n.TEXT['es']['setup_needed'] in r.text


def test_both_languages_have_the_same_keys():
    assert set(i18n.TEXT['es']) == set(i18n.TEXT['en'])
    assert all(v.strip() for lang in i18n.TEXT.values() for v in lang.values())


def test_templates_only_use_known_keys():
    used = set()
    for f in TEMPLATES.glob('*.html'):
        used |= set(re.findall(r"""t\(['"]([a-z0-9_]+)['"]\)""", f.read_text(encoding='utf-8')))
    assert used and used <= set(i18n.TEXT['es'])


@pytest.mark.parametrize('page', PAGES)
def test_spanish_pages_have_no_english_labels(client, page):
    text = re.sub(r'<[^>]+>', ' ', client.get(f'{page}?lang=es', headers=H).text)
    for word in ('Download', 'Accounts', 'Settings', 'Save', 'Sign in', 'Upload', 'Queue', 'Quality'):
        assert word not in text, (page, word)


def test_settings_api_saves_quality_and_services(client, dirs):
    data, _ = dirs
    (data / 'config' / 'settings.json').write_text(json.dumps(
        {'global': {'artist_best_quality': {'default_quality': 'best'}}}), encoding='utf-8')
    o = {**H, 'Origin': 'http://localhost:8765'}
    r = client.post('/api/settings', json={'quality': 'lossless', 'disabled_services': ['deezer', 'bogus']}, headers=o)
    assert r.status_code == 200
    s = json.loads((data / 'config' / 'settings.json').read_text(encoding='utf-8'))
    assert s['global']['artist_best_quality']['default_quality'] == 'lossless'
    assert s['global']['artist_best_quality']['disabled_services'] == ['deezer']
    assert client.get('/api/settings', headers=H).json() == {'quality': 'lossless', 'disabled_services': ['deezer']}


def test_settings_api_rejects_unknown_quality(client, dirs):
    data, _ = dirs
    (data / 'config' / 'settings.json').write_text('{}', encoding='utf-8')
    o = {**H, 'Origin': 'http://localhost:8765'}
    assert client.post('/api/settings', json={'quality': 'mp3'}, headers=o).status_code == 400


@pytest.mark.parametrize('page', PAGES)
def test_every_page_carries_the_warning(client, page):
    assert 'uso personal, educativo y de archivo' in client.get(f'{page}?lang=es', headers=H).text
    assert 'personal, educational, and archival purposes only' in client.get(f'{page}?lang=en', headers=H).text


def test_cancel_over_the_page(client):
    o = {**H, 'Origin': 'http://localhost:8765'}
    assert client.post('/api/jobs/nope/cancel', headers=o).status_code == 409


def test_every_page_says_the_version_that_is_running(client, monkeypatch):
    monkeypatch.setenv('AIO_VERSION', '9.8.7')
    for path in ('/', '/cuentas', '/apple', '/ajustes'):
        assert '9.8.7' in client.get(path, headers=H).text
