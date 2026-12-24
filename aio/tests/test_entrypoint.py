import json
import sys
import time

from aio.entrypoint import Supervisor, seed_settings

SLEEP = [sys.executable, '-c', 'import time; time.sleep(30)']
DIE = [sys.executable, '-c', 'import sys; sys.exit(3)']


def test_seed_copied_only_when_missing(tmp_path):
    seed = tmp_path / 'seed.json'
    seed.write_text(json.dumps({'a': 1}))
    cfg = tmp_path / 'config'
    seed_settings(seed, cfg)
    assert json.loads((cfg / 'settings.json').read_text()) == {'a': 1}
    (cfg / 'settings.json').write_text(json.dumps({'mine': True}))
    seed_settings(seed, cfg)
    assert json.loads((cfg / 'settings.json').read_text()) == {'mine': True}


def test_wrapper_starts_only_when_rootfs_exists(tmp_path):
    rootfs = tmp_path / 'rootfs'
    s = Supervisor(web_cmd=SLEEP, wrapper_cmd=SLEEP, rootfs=rootfs, log_dir=tmp_path)
    try:
        s.tick()
        assert s.wrapper is None
        rootfs.mkdir()
        s.tick()
        assert s.wrapper is not None and s.wrapper.poll() is None
    finally:
        s.stop()


def test_wrapper_restarts_at_most_3_times_a_minute(tmp_path):
    rootfs = tmp_path / 'rootfs'
    rootfs.mkdir()
    s = Supervisor(web_cmd=SLEEP, wrapper_cmd=DIE, rootfs=rootfs, log_dir=tmp_path)
    try:
        for _ in range(8):
            s.tick()
            if s.wrapper:
                s.wrapper.wait()
        assert s.wrapper_starts == 3
    finally:
        s.stop()


def test_web_exit_ends_supervisor(tmp_path):
    s = Supervisor(web_cmd=DIE, wrapper_cmd=SLEEP, rootfs=tmp_path / 'none', log_dir=tmp_path)
    s.web.wait()
    assert s.tick() is False
    s.stop()


def test_stop_terminates_children(tmp_path):
    rootfs = tmp_path / 'rootfs'
    rootfs.mkdir()
    s = Supervisor(web_cmd=SLEEP, wrapper_cmd=SLEEP, rootfs=rootfs, log_dir=tmp_path)
    s.tick()
    web, wrapper = s.web, s.wrapper
    s.stop()
    assert web.poll() is not None and wrapper.poll() is not None
