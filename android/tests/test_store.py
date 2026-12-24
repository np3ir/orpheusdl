import sqlite3
import threading

import pytest

import conftest  # noqa: F401  puts the app's Python folder on the path
import store
from store import Store


def job(i, kind='album', artist_filter=None, place='library'):
    return {'kind': kind, 'id': str(i), 'title': f'T{i}', 'artist': 'X', 'artist_filter': artist_filter, 'place': place}


def add(s, *ids, kind='artist', media_id='5', needs_ok=False, quality='lossless', place='library'):
    return s.add_request('qobuz', kind, media_id, 'Name', quality, [job(i, place=place) for i in ids], needs_ok, {'bytes': 7})


@pytest.fixture
def path(tmp_path):
    return str(tmp_path / 'queue.db')


@pytest.fixture
def s(path):
    return Store(path)


def row(s, request):
    return next(r for r in s.snapshot() if r['id'] == request)


def test_jobs_come_out_in_order(s):
    add(s, 1, 2)
    add(s, 3, media_id='6')
    out = []
    while j := s.next_job():
        out.append((j['media_id'], j['quality'], j['request_kind']))
        s.finish_job(j['id'], 'done')
    assert out == [('1', 'lossless', 'artist'), ('2', 'lossless', 'artist'), ('3', 'lossless', 'artist')]


def test_needs_ok_waits_for_start(s):
    r = add(s, 1, needs_ok=True)
    assert s.next_job() is None and row(s, r)['state'] == 'needs_ok' and row(s, r)['info'] == {'bytes': 7}
    s.start_request(r)
    assert s.next_job()['media_id'] == '1' and row(s, r)['state'] == 'working'


def test_reopening_resumes_the_job_in_progress(s, path):
    add(s, 1, 2)
    j = s.next_job()
    s.track_result(j['id'], 't1', 'One', 'ready')
    s.close()
    again = Store(path)
    assert again.next_job()['id'] == j['id'] and again.snapshot()[0]['tracks_ready'] == 1


def test_job_back_to_queue_is_next_again(s):
    r = add(s, 1, 2)
    j = s.next_job()
    s.job_back_to_queue(j['id'])
    assert row(s, r)['state'] == 'waiting' and s.next_job()['id'] == j['id']


def test_cancel_leaves_other_requests(s):
    first, second = add(s, 1), add(s, 2, media_id='6')
    j = s.next_job()
    s.cancel_request(first)
    assert s.is_cancelled(j['id'])
    s.finish_job(j['id'], 'done')  # the worker noticed late
    assert row(s, first)['state'] == 'cancelled'
    s.job_back_to_queue(j['id'])
    assert s.next_job()['media_id'] == '2' and row(s, second)['state'] == 'working'


def test_cancel_keeps_songs_already_done(s):
    r = add(s, 1)
    j = s.next_job()
    for t in ('a', 'b'):
        s.track_result(j['id'], t, t, 'ready')
    s.cancel_request(r)
    assert (row(s, r)['tracks_ready'], row(s, r)['state']) == (2, 'cancelled')


def test_cancel_a_finished_request_changes_nothing(s):
    r = add(s, 1)
    s.finish_job(s.next_job()['id'], 'done')
    s.cancel_request(r)
    assert row(s, r)['state'] == 'done'


def test_retry_only_repeats_failed_jobs(s):
    r = add(s, 1, 2, 3)
    a, b, c = s.next_job(), s.next_job(), s.next_job()
    s.finish_job(a['id'], 'done')
    s.finish_job(b['id'], 'failed', 'why')
    s.track_result(c['id'], 't', 'Song', 'failed', 'no FLAC')
    s.finish_job(c['id'], 'done')
    assert row(s, r)['state'] == 'done_with_failures' and row(s, r)['tracks_failed'] == 1
    assert [(f['title'], f['reason']) for f in s.failures(r)] == [('T2', 'why'), ('Song', 'no FLAC')]
    s.retry_request(r)
    assert s.failures(r) == [] and [s.next_job()['media_id'], s.next_job()['media_id'], s.next_job()] == ['2', '3', None]


def test_retry_after_cancel_continues(s):
    r = add(s, 1, 2)
    s.finish_job(s.next_job()['id'], 'done')
    s.cancel_request(r)
    s.retry_request(r)
    assert s.next_job()['media_id'] == '2'


def test_a_retried_song_that_works_is_no_longer_failed(s):
    r = add(s, 1)
    j = s.next_job()
    s.track_result(j['id'], 't', 'Song', 'failed', 'x')
    s.track_result(j['id'], 't', 'Song', 'ready')
    s.finish_job(j['id'], 'done')
    assert row(s, r)['state'] == 'done'


def test_everything_failed_and_skipped(s):
    r = add(s, 1)
    s.finish_job(s.next_job()['id'], 'failed', 'why')
    assert row(s, r)['state'] == 'failed' and row(s, r)['reason'] == 'why'
    r = add(s, 1, media_id='6')
    s.finish_job(s.next_job()['id'], 'skipped')
    assert row(s, r)['state'] == 'done'


def test_same_link_twice_while_active_is_one_request(s):
    r = add(s, 1)
    assert add(s, 1) == r and add(s, 1, quality='hifi') != r
    s.finish_job(s.next_job()['id'], 'done')
    assert add(s, 1) != r


def test_files(s):
    s.save_file('qobuz', 't', 'library', 'ISRC1', 'lossless', 'uri1', 'Song')
    s.save_file('qobuz', 't', 'playlist:9', 'ISRC1', 'hifi', 'uri2', 'Song')
    assert s.find_file('qobuz', 't', 'library')['uri'] == 'uri1' and s.find_file('qobuz', 't', 'playlist:9')['uri'] == 'uri2'
    assert s.find_recording('ISRC1')['uri'] == 'uri1'
    s.forget_file('qobuz', 't', 'library')
    assert s.find_file('qobuz', 't', 'library') is None and s.find_recording('ISRC1') is None
    s.save_file('qobuz', 't', 'playlist:9', 'ISRC1', 'hifi', 'uri3', 'Song')
    assert s.find_file('qobuz', 't', 'playlist:9')['uri'] == 'uri3'


def test_find_recording_ignores_empty_isrc(s):
    s.save_file('qobuz', 't', 'library', '', 'lossless', 'uri', 'Song')
    assert s.find_recording('') is None and s.find_recording(None) is None


def test_place_is_chosen_before_start(s):
    r = add(s, 1, kind='playlist', needs_ok=True, place='playlist:5')
    s.set_place(r, 'library')
    s.start_request(r)
    s.set_place(r, 'playlist:5')  # too late
    assert s.next_job()['place'] == 'library'


def test_clear_finished_keeps_active_requests_and_files(s):
    old, active = add(s, 1), add(s, 2, media_id='6')
    s.finish_job(s.next_job()['id'], 'done')
    s.save_file('qobuz', 't', 'library', 'I', 'lossless', 'uri', 'Song')
    s.clear_finished()
    assert [r['id'] for r in s.snapshot()] == [active] and s.find_file('qobuz', 't', 'library')


def test_snapshot_of_2080_jobs_is_one_row(s):
    r = add(s, *range(2080))
    j = s.next_job()
    s.set_song_count(j['id'], 12)
    s.track_result(j['id'], 'a', 'A', 'exists')
    snap = s.snapshot()
    assert len(snap) == 1 and snap[0]['id'] == r
    assert (snap[0]['jobs_total'], snap[0]['jobs_done'], snap[0]['tracks_ready']) == (2080, 0, 1)
    s.track_result(j['id'], 'b', 'B', 'ready')
    assert (s.snapshot()[0]['tracks_ready'], s.snapshot()[0]['tracks_new']) == (2, 1)
    assert (snap[0]['current'], snap[0]['current_done'], snap[0]['current_total']) == ('T0', 1, 12)


def test_two_threads(s):
    add(s, 1)
    j = s.next_job()
    errors = []

    def write():
        try:
            for i in range(500):
                s.track_result(j['id'], str(i), 'x', 'ready')
        except Exception as e:
            errors.append(e)

    t = threading.Thread(target=write)
    t.start()
    while t.is_alive():
        s.snapshot()
    assert errors == [] and s.snapshot()[0]['tracks_ready'] == 500


# Several services in one queue

def test_a_0_4_database_keeps_its_queue_and_files(path):
    old = sqlite3.connect(path)
    old.executescript((conftest.FIXTURES / 'queue_0_4.sql').read_text())
    old.execute("INSERT INTO request VALUES (1, 'album', 'A', 'Discos', 'lossless', 'active', '{}')")
    old.execute("INSERT INTO job VALUES (1, 1, 'album', 'A', 'Animal nocturno', 'X', NULL, 'library', 2, 'done', '')")
    old.execute("INSERT INTO job VALUES (2, 1, 'album', 'B', 'Otro', 'X', NULL, 'library', 0, 'waiting', '')")
    old.execute("INSERT INTO track VALUES (1, '7', 'Song', 'ready', '')")
    old.execute("INSERT INTO file VALUES ('7', 'library', 'ISRC7', 'lossless', 'uri7', 'Song')")
    old.commit()
    old.close()
    for _ in range(2):  # opening it again changes nothing more
        s = Store(path)
        assert s.snapshot()[0]['service'] == 'qobuz' and s.snapshot()[0]['tracks_ready'] == 1
        assert s.find_file('qobuz', '7', 'library')['uri'] == 'uri7'
        assert s.find_copy('ISRC7', 'animal Nocturno ', 'tidal')['uri'] == 'uri7'
        s.close()
    job = Store(path).next_job()
    assert (job['media_id'], job['service']) == ('B', 'qobuz')


def test_same_number_in_two_services_is_two_songs(s):
    s.save_file('qobuz', '5', 'library', 'I1', 'lossless', 'uri1', 'One')
    assert s.find_file('tidal', '5', 'library') is None
    s.save_file('tidal', '5', 'library', 'I2', 'lossless', 'uri2', 'Two')
    assert [s.find_file(n, '5', 'library')['uri'] for n in ('qobuz', 'tidal')] == ['uri1', 'uri2']


def test_same_link_number_in_two_services_is_two_requests(s):
    jobs = [job(1)]
    a, b = (s.add_request(n, 'album', '9', 'Name', 'lossless', jobs, False, {}) for n in ('qobuz', 'tidal'))
    assert a != b


def test_find_copy_needs_the_same_album_in_another_service(s):
    s.save_file('qobuz', '5', 'library', 'I1', 'lossless', 'uri1', 'One', 'Disc')
    s.save_file('qobuz', '6', 'playlist:9', 'I6', 'lossless', 'uri6', 'Six', 'Disc')
    assert s.find_copy('I1', 'DISC', 'deezer')['uri'] == 'uri1'
    assert not any([s.find_copy('I1', 'Hits', 'deezer'), s.find_copy('I1', 'Disc', 'qobuz'), s.find_copy('', 'Disc', 'deezer'),
                    s.find_copy('I1', '', 'deezer'), s.find_copy('I6', 'Disc', 'deezer')])


def test_next_job_can_skip_a_service(s):
    s.add_request('tidal', 'album', '1', 'Name', 'lossless', [job(1)], False, {})
    s.add_request('qobuz', 'album', '2', 'Name', 'lossless', [job(2)], False, {})
    assert s.next_job({'tidal'})['media_id'] == '2' and s.next_job({'tidal'}) is None
    assert s.next_job()['service'] == 'tidal'


def test_a_0_8_1_database_keeps_its_files_without_a_real_quality(tmp_path):
    path = str(tmp_path / 'queue.db')
    old = sqlite3.connect(path)
    old.executescript(store._SCHEMA)
    old.execute("INSERT INTO file VALUES ('tidal', '7', 'library', 'I7', 'hifi', 'uri7', 'Song', 'Uno')")
    old.commit()
    old.close()
    for _ in range(2):
        s = store.Store(path)
        have = s.find_file('tidal', '7', 'library')
        assert (have['uri'], have['quality'], have['bits'], have['khz']) == ('uri7', 'hifi', 0, 0)
        s.close()


def test_a_request_taken_off_the_list_halfway_does_not_matter(s):
    s.saved_in(99, 'Music')
