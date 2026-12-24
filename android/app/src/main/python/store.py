"""The download queue and the record of what is already in Music. Survives a killed app."""
import json
import sqlite3
import threading

_SCHEMA = '''
CREATE TABLE request (id INTEGER PRIMARY KEY, service TEXT, kind TEXT, media_id TEXT, title TEXT,
    quality TEXT, state TEXT, info TEXT);                       -- state: needs_ok, active or cancelled
CREATE TABLE job (id INTEGER PRIMARY KEY, request_id INTEGER REFERENCES request ON DELETE CASCADE,
    kind TEXT, media_id TEXT, title TEXT, artist TEXT, artist_filter TEXT, place TEXT,
    songs INTEGER DEFAULT 0, state TEXT DEFAULT 'waiting', reason TEXT DEFAULT '',
    song TEXT DEFAULT '', isrc TEXT DEFAULT '', source TEXT DEFAULT ''); -- compared between services: the song, its code and who gave it
CREATE INDEX job_state ON job (state, id);
CREATE INDEX job_request ON job (request_id);
CREATE TABLE track (job_id INTEGER REFERENCES job ON DELETE CASCADE, track_id TEXT, title TEXT,
    status TEXT, reason TEXT, PRIMARY KEY (job_id, track_id));
CREATE TABLE file (service TEXT, track_id TEXT, place TEXT, isrc TEXT, quality TEXT, uri TEXT, title TEXT,
    album TEXT, PRIMARY KEY (service, track_id, place));
CREATE INDEX file_isrc ON file (isrc);
PRAGMA user_version = 3;
'''
# Until 0.8.1 only the quality asked for was kept, not the real one of the file. 0: not known.
_FROM_3 = '''
ALTER TABLE file ADD COLUMN bits INTEGER DEFAULT 0;
ALTER TABLE file ADD COLUMN khz REAL DEFAULT 0;
PRAGMA user_version = 4;
'''
# Until 0.4 everything came from Qobuz, and the album of a file was only in the queue.
_FROM_1 = '''
ALTER TABLE request ADD COLUMN service TEXT;
UPDATE request SET service = 'qobuz';
ALTER TABLE file RENAME TO old_file;
DROP INDEX file_isrc;
CREATE TABLE file (service TEXT, track_id TEXT, place TEXT, isrc TEXT, quality TEXT, uri TEXT, title TEXT,
    album TEXT, PRIMARY KEY (service, track_id, place));
CREATE INDEX file_isrc ON file (isrc);
PRAGMA user_version = 2;
INSERT INTO file SELECT 'qobuz', f.track_id, f.place, f.isrc, f.quality, f.uri, f.title, COALESCE((SELECT job.title
    FROM track CROSS JOIN job ON job.id = job_id WHERE track.track_id = f.track_id AND job.kind = 'album' LIMIT 1), '')
    FROM old_file f;
DROP TABLE old_file;
'''
_FROM_2 = '''
ALTER TABLE job ADD COLUMN song TEXT DEFAULT '';
ALTER TABLE job ADD COLUMN isrc TEXT DEFAULT '';
ALTER TABLE job ADD COLUMN source TEXT DEFAULT '';
PRAGMA user_version = 3;
'''


class Store:
    def __init__(self, path):
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute('PRAGMA journal_mode = WAL')
        self._db.execute('PRAGMA foreign_keys = ON')
        version = self._db.execute('PRAGMA user_version').fetchone()[0]
        steps = {0: _SCHEMA + _FROM_3, 1: _FROM_1 + _FROM_2 + _FROM_3, 2: _FROM_2 + _FROM_3, 3: _FROM_3}.get(version)
        if steps:
            self._db.executescript('BEGIN;' + steps + 'COMMIT;')
        # Whatever was in progress when the app died starts over; finished songs are known.
        self._write("UPDATE job SET state = 'waiting' WHERE state = 'working'")

    def close(self):
        self._db.close()

    def _write(self, sql, *values):
        with self._lock, self._db:
            return self._db.execute(sql, values)

    def _rows(self, sql, *values):
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, values)]

    def _one(self, sql, *values):
        return next(iter(self._rows(sql, *values)), None)

    # Requests: what the owner asked for

    def add_request(self, service, kind, media_id, title, quality, jobs, needs_ok, info):
        with self._lock, self._db:
            for r in self._rows('SELECT id FROM request WHERE service = ? AND kind = ? AND media_id = ? AND quality = ?',
                                service, kind, media_id, quality):
                if self._state(r['id']) in ('needs_ok', 'waiting', 'working'):
                    return r['id']
            request = self._db.execute(
                'INSERT INTO request (service, kind, media_id, title, quality, state, info) VALUES (?, ?, ?, ?, ?, ?, ?)',
                (service, kind, media_id, title, quality, 'needs_ok' if needs_ok else 'active', json.dumps(info))).lastrowid
            self._add_jobs(request, jobs)
            return request

    def _add_jobs(self, request, jobs):
        self._db.executemany(
            'INSERT INTO job (request_id, kind, media_id, title, artist, artist_filter, place, song) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            [(request, j['kind'], j['id'], j['title'], j['artist'], j['artist_filter'], j['place'], j.get('song', ''))
             for j in jobs])

    def replace_job(self, job, jobs, info):
        """An artist becomes its songs once the services have been compared. `info` goes over the request's."""
        with self._lock, self._db:
            row = self._one('SELECT request.id, info FROM job JOIN request ON request.id = request_id WHERE job.id = ?', job)
            self._db.execute('UPDATE request SET info = ? WHERE id = ?', (json.dumps({**json.loads(row['info']), **info}), row['id']))
            self._add_jobs(row['id'], jobs)
            self._db.execute('DELETE FROM job WHERE id = ?', (job,))  # last: SQLite would give its number to a song

    def saved_in(self, request, folder):
        """Where its songs are, for the screen: 'saved' is the folder that holds them all, 'spread' that they are in others inside."""
        with self._lock:
            row = self._one('SELECT info FROM request WHERE id = ?', request)
            if not row:  # the owner cleared the list while the last song was being saved
                return
            info = json.loads(row['info'])
            before = info.get('saved')
            if before == folder:
                return
            if before is not None:
                together = []
                for one, other in zip(before.split('/'), folder.split('/')):
                    if one != other:
                        break
                    together.append(one)
                folder = '/'.join(together)
            info.update(saved=folder, spread=before is not None)
            self._write('UPDATE request SET info = ? WHERE id = ?', json.dumps(info), request)

    def set_place(self, request, place):
        self._write("UPDATE job SET place = ? WHERE request_id = "
                    "(SELECT id FROM request WHERE id = ? AND state = 'needs_ok')", place, request)

    def start_request(self, request):
        self._write("UPDATE request SET state = 'active' WHERE id = ? AND state = 'needs_ok'", request)

    def cancel_request(self, request):
        if self._state(request) in ('needs_ok', 'waiting', 'working'):
            self._write("UPDATE request SET state = 'cancelled' WHERE id = ?", request)

    def retry_request(self, request):
        with self._lock, self._db:
            self._db.execute("UPDATE request SET state = 'active' WHERE id = ? AND state = 'cancelled'", (request,))
            self._db.execute(
                "UPDATE job SET state = 'waiting', reason = '' WHERE request_id = ? AND (state = 'failed' OR "
                "id IN (SELECT job_id FROM track WHERE status = 'failed'))", (request,))
            self._db.execute("DELETE FROM track WHERE status = 'failed' AND job_id IN "
                             "(SELECT id FROM job WHERE request_id = ?)", (request,))

    def clear_finished(self):
        for r in self._rows('SELECT id FROM request'):
            if self._state(r['id']) not in ('needs_ok', 'waiting', 'working'):
                self._write('DELETE FROM request WHERE id = ?', r['id'])

    # Jobs: one track, album or playlist at a time

    def next_job(self, skip=()):
        """`skip`: services that cannot go on for now. A compared song may use any of them: its service is 'several'."""
        with self._lock:
            job = self._one(
                "SELECT job.*, CASE WHEN song != '' AND job.kind = 'track' THEN 'several' ELSE request.service END AS service, request.quality, request.kind AS request_kind, request.title AS request_title "
                "FROM job JOIN request ON request.id = request_id "
                "WHERE job.state = 'waiting' AND request.state = 'active' "
                f"AND CASE WHEN song != '' AND job.kind = 'track' THEN 'several' ELSE request.service END NOT IN ({', '.join('?' * len(skip))}) ORDER BY job.id LIMIT 1", *skip)
            if job:
                self._write("UPDATE job SET state = 'working' WHERE id = ?", job['id'])
            return job

    def set_song_count(self, job, songs):
        self._write('UPDATE job SET songs = ? WHERE id = ?', songs, job)

    def track_result(self, job, track_id, title, status, reason=''):
        # After a pause, a song this same job downloaded is found in Music: it is still a new one.
        self._write('''INSERT INTO track VALUES (?, ?, ?, ?, ?) ON CONFLICT (job_id, track_id) DO UPDATE SET
            title = excluded.title, reason = excluded.reason, status = CASE
            WHEN status = 'ready' AND excluded.status = 'exists' THEN 'ready' ELSE excluded.status END''',
                    job, track_id, title, status, reason)

    def forget_failure(self, job, track_id):
        """The next service may still have the song."""
        self._write("DELETE FROM track WHERE job_id = ? AND track_id = ? AND status = 'failed'", job, track_id)

    def times_listed(self, job, request, isrc):
        """Which time this is that a Spotify list has the recording, under one id or several."""
        self._write('UPDATE job SET isrc = ? WHERE id = ?', isrc, job)
        return self._one('SELECT COUNT(*) AS n FROM job WHERE request_id = ? AND id <= ? AND isrc = ?', request, job, isrc)['n']

    def set_source(self, job, service):
        self._write('UPDATE job SET source = ? WHERE id = ?', service, job)

    def finish_job(self, job, status, reason=''):
        self._write('UPDATE job SET state = ?, reason = ? WHERE id = ?', status, reason, job)

    def job_back_to_queue(self, job):
        self._write("UPDATE job SET state = 'waiting' WHERE id = ?", job)

    def is_cancelled(self, job):
        row = self._one('SELECT request.state FROM job JOIN request ON request.id = request_id WHERE job.id = ?', job)
        return row is None or row['state'] == 'cancelled'

    # Files: songs already in Music. `place` is 'library' or 'playlist:<id>'

    def find_file(self, service, track_id, place):
        return self._one('SELECT * FROM file WHERE service = ? AND track_id = ? AND place = ?', service, track_id, place)

    def find_in_playlist(self, isrc, place, times, other_than=''):
        """This recording in a playlist's folder, from any service or any other: its `times`-th copy there."""
        if not isrc:
            return None
        return next((f for f in self._rows('SELECT * FROM file WHERE isrc = ? AND place = ? AND service != ?', isrc, place, other_than)
                     if int((f['track_id'].split('#') + ['1'])[1]) == times), None)

    def find_recording(self, isrc):
        return self._one("SELECT * FROM file WHERE isrc = ? AND place = 'library' ORDER BY quality = 'hifi' DESC, bits DESC, khz DESC", isrc) if isrc else None

    def find_copy(self, isrc, album, service):
        """The same song of the same album, already in the library from another service."""
        if not isrc or not _name(album):
            return None
        return next((f for f in self._rows("SELECT * FROM file WHERE isrc = ? AND place = 'library' AND service != ?",
                                           isrc, service) if _name(f['album']) == _name(album)), None)

    def library_copies(self, isrc):
        return self._rows("SELECT * FROM file WHERE isrc = ? AND place = 'library'", isrc) if isrc else []

    def mark_best(self, uri):
        """The services were compared and none has it better."""
        self._write("UPDATE file SET quality = 'hifi' WHERE uri = ?", uri)

    def files_without_album(self, isrc):
        """Until 0.4 the album of a file was not kept."""
        return self._rows("SELECT * FROM file WHERE isrc = ? AND place = 'library' AND album = ''", isrc) if isrc else []

    def set_album(self, uri, album):
        self._write('UPDATE file SET album = ? WHERE uri = ?', album, uri)

    def set_uri(self, uri, new):
        self._write('UPDATE file SET uri = ? WHERE uri = ?', new, uri)

    def save_file(self, service, track_id, place, isrc, quality, uri, title, album='', bits=0, khz=0):
        self._write('INSERT OR REPLACE INTO file VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                    service, track_id, place, isrc, quality, uri, title, album, bits, khz)

    def forget_file(self, service, track_id, place):
        self._write('DELETE FROM file WHERE service = ? AND track_id = ? AND place = ?', service, track_id, place)

    # What the screen shows

    def snapshot(self, only=None):
        rows = self._rows('''
            SELECT r.id, r.service, r.kind, r.media_id, r.title, r.quality, r.state AS asked, r.info,
                COUNT(j.id) AS jobs_total,
                COALESCE(SUM(j.state IN ('done', 'failed', 'skipped')), 0) AS jobs_done,
                COALESCE(SUM(j.state = 'failed'), 0) AS jobs_failed,
                COALESCE(SUM(j.state = 'skipped'), 0) AS jobs_skipped,
                COALESCE(SUM(j.state = 'working'), 0) AS working,
                COALESCE(MAX(j.reason), '') AS reason,
                COALESCE(MAX(j.song != '' AND j.kind = 'track'), 0) AS by_song,
                COALESCE(MAX(j.kind = 'artist'), 0) AS comparing,
                (SELECT COUNT(*) FROM track t JOIN job k ON k.id = t.job_id
                 WHERE k.request_id = r.id AND t.status != 'failed') AS tracks_ready,
                (SELECT COUNT(*) FROM track t JOIN job k ON k.id = t.job_id
                 WHERE k.request_id = r.id AND t.status = 'ready') AS tracks_new,
                (SELECT COUNT(*) FROM track t JOIN job k ON k.id = t.job_id
                 WHERE k.request_id = r.id AND t.status = 'failed') AS tracks_failed
            FROM request r LEFT JOIN job j ON j.request_id = r.id
            WHERE ? IS NULL OR r.id = ? GROUP BY r.id ORDER BY r.id DESC''', only, only)
        for row in rows:
            asked, working, failed = row.pop('asked'), row.pop('working'), row.pop('jobs_failed')
            if asked != 'active':
                row['state'] = asked
            elif working:
                row['state'] = 'working'
            elif row['jobs_done'] < row['jobs_total']:
                row['state'] = 'waiting'
            elif not failed and not row['tracks_failed']:
                row['state'] = 'done'
            elif not row['tracks_ready'] and (row['jobs_total'] == 1 or failed == row['jobs_total']):
                row['state'] = 'failed'
            else:
                row['state'] = 'done_with_failures'
            row['info'] = json.loads(row['info'])
            row['sources'] = {r['source']: r['songs'] for r in self._rows(
                "SELECT source, COUNT(*) AS songs FROM job WHERE request_id = ? AND source != '' GROUP BY source", row['id'])}
            current = self._one('''SELECT title, songs, (SELECT COUNT(*) FROM track WHERE job_id = job.id) AS done
                FROM job WHERE request_id = ? AND state = 'working' ''', row['id']) or {}
            row['current'] = current.get('title', '')
            row['current_done'] = current.get('done', 0)
            row['current_total'] = current.get('songs', 0)
        return rows

    def _state(self, request):
        return next((r['state'] for r in self.snapshot(request)), None)

    def failures(self, request):
        return self._rows('''
            SELECT id AS job, title, artist, reason FROM job WHERE request_id = ? AND state = 'failed'
            UNION ALL
            SELECT job.id, track.title, job.title, track.reason FROM track JOIN job ON job.id = job_id
            WHERE request_id = ? AND status = 'failed' ORDER BY 1''', request, request)


def _name(text):
    return ' '.join((text or '').casefold().split())
