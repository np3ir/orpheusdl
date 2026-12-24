"""Apple Music with gamdl 5: sign-in in two steps (password, then Apple's code)."""
import json
import threading

import pytest

from aio.apple import Apple


class Rejected(Exception):
    pass


def fake_gamdl(auth_path, email, password, get_code):
    """As gamdl does it: the login file exists before the account is accepted."""
    auth_path.parent.mkdir(parents=True, exist_ok=True)
    auth_path.write_text('{"device": 1}')
    if password == 'wrong':
        raise Rejected('rejected')
    if password != 'no-code' and get_code() != '123456':
        raise Rejected('rejected')
    return email != 'free@icloud.com'


@pytest.fixture
def apple(dirs, tmp_path):
    return Apple(dirs[0], enter=fake_gamdl, lock_path=tmp_path / 'gamdl.lock')


def test_login_with_the_code(apple):
    assert apple.status() == 'logged_out'
    assert apple.login(' me@icloud.com ', 'right') == 'challenge'
    assert apple.status() == 'logged_out'
    assert apple.challenge('123456') == 'ok'
    assert apple.status() == 'logged_in'
    assert apple.services() is None


def test_login_without_a_code(apple):
    assert apple.login('me@icloud.com', 'no-code') == 'ok'
    assert apple.status() == 'logged_in'


def test_wrong_password_or_code_leaves_it_logged_out(apple):
    assert apple.login('me@icloud.com', 'wrong') == 'error'
    assert apple.login('me@icloud.com', 'right') == 'challenge'
    assert apple.challenge('000000') == 'error'
    assert apple.status() == 'logged_out'
    assert apple.challenge('123456') == 'error'      # nothing is waiting for a code any more


def test_account_without_apple_music(apple):
    assert apple.login('free@icloud.com', 'no-code') == 'no_subscription'
    assert apple.status() == 'logged_out'


def test_a_new_attempt_replaces_the_one_waiting_for_a_code(apple):
    assert apple.login('me@icloud.com', 'right') == 'challenge'
    assert apple.login('me@icloud.com', 'right') == 'challenge'
    assert apple.challenge('123456') == 'ok'


def test_the_code_is_not_waited_for_for_ever(dirs, tmp_path):
    a = Apple(dirs[0], enter=fake_gamdl, lock_path=tmp_path / 'gamdl.lock', code_wait=0.2)
    assert a.login('me@icloud.com', 'right') == 'challenge'
    a._attempt.thread.join(5)
    assert a.challenge('123456') == 'error'
    assert a.login('me@icloud.com', 'no-code') == 'ok'   # the lock was released


def test_busy_while_a_song_downloads_from_apple(dirs, tmp_path):
    from filelock import FileLock
    a = Apple(dirs[0], enter=fake_gamdl, lock_path=tmp_path / 'gamdl.lock', lock_wait=0.2)
    held, done = threading.Event(), threading.Event()

    def download():
        with FileLock(str(tmp_path / 'gamdl.lock')):
            held.set()
            done.wait(10)
    t = threading.Thread(target=download)
    t.start()
    held.wait(5)
    try:
        assert a.login('me@icloud.com', 'no-code') == 'busy'
    finally:
        done.set()
        t.join()


def test_a_failed_attempt_to_change_the_account_keeps_the_status_honest(apple):
    assert apple.login('me@icloud.com', 'no-code') == 'ok'
    assert apple.login('me@icloud.com', 'wrong') == 'error'
    assert apple.status() == 'logged_out'


def test_no_password_is_kept(apple, dirs):
    apple.login('me@icloud.com', 'right')
    apple.challenge('123456')
    for f in dirs[0].rglob('*'):
        if f.is_file():
            assert b'right' not in f.read_bytes() and b'icloud' not in f.read_bytes()


def test_services_without_apple_follow_the_settings(apple, dirs):
    cfg = {'global': {'artist_best_quality': {'prefer_order': ['deezer', 'applemusic', 'qobuz'],
                                              'disabled_services': ['tidal']}}}
    (dirs[0] / 'config' / 'settings.json').write_text(json.dumps(cfg))
    assert apple.services() == 'deezer,qobuz'
