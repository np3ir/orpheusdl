CREATE TABLE request (id INTEGER PRIMARY KEY, service TEXT, kind TEXT, media_id TEXT, title TEXT,
    quality TEXT, state TEXT, info TEXT);                       -- state: needs_ok, active or cancelled
CREATE TABLE job (id INTEGER PRIMARY KEY, request_id INTEGER REFERENCES request ON DELETE CASCADE,
    kind TEXT, media_id TEXT, title TEXT, artist TEXT, artist_filter TEXT, place TEXT,
    songs INTEGER DEFAULT 0, state TEXT DEFAULT 'waiting', reason TEXT DEFAULT '');
CREATE INDEX job_state ON job (state, id);
CREATE INDEX job_request ON job (request_id);
CREATE TABLE track (job_id INTEGER REFERENCES job ON DELETE CASCADE, track_id TEXT, title TEXT,
    status TEXT, reason TEXT, PRIMARY KEY (job_id, track_id));
CREATE TABLE file (service TEXT, track_id TEXT, place TEXT, isrc TEXT, quality TEXT, uri TEXT, title TEXT,
    album TEXT, PRIMARY KEY (service, track_id, place));
CREATE INDEX file_isrc ON file (isrc);
PRAGMA user_version = 2;
