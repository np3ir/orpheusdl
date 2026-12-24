import json

from aio.entrypoint import seed_settings


def test_seed_copied_only_when_missing(tmp_path):
    seed = tmp_path / 'seed.json'
    seed.write_text(json.dumps({'a': 1}))
    cfg = tmp_path / 'config'
    seed_settings(seed, cfg)
    assert json.loads((cfg / 'settings.json').read_text()) == {'a': 1}
    (cfg / 'settings.json').write_text(json.dumps({'mine': True}))
    seed_settings(seed, cfg)
    assert json.loads((cfg / 'settings.json').read_text()) == {'mine': True}
