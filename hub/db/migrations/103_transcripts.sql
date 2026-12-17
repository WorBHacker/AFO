-- (86.2) A recording made text with times: the file stays where it is (decision В4) - its path and its words are
-- kept; the pieces it is cut into at its pauses, and how many are heard - a failure or «Стоп» goes on from there.
CREATE TABLE transcripts (
    id         TEXT PRIMARY KEY,
    source     TEXT NOT NULL,                 -- the recording's path
    name       TEXT NOT NULL,
    language   TEXT NOT NULL,
    status     TEXT NOT NULL CHECK (status IN ('queued', 'running', 'done', 'error', 'stopped')),
    seconds    REAL NOT NULL DEFAULT 0,
    plan       TEXT NOT NULL DEFAULT '[]',    -- [[start, end], ...] - the pieces, cut at the pauses
    heard      INTEGER NOT NULL DEFAULT 0,    -- pieces heard
    error      TEXT NOT NULL DEFAULT '',
    model      TEXT NOT NULL DEFAULT '',
    summary    TEXT,                          -- {summary, decisions, tasks} (86.5)
    created_at TEXT NOT NULL,
    ended_at   TEXT
);
CREATE TABLE transcript_segments (
    id            INTEGER PRIMARY KEY,
    transcript_id TEXT NOT NULL REFERENCES transcripts (id) ON DELETE CASCADE,
    number        INTEGER NOT NULL,           -- the piece's number in the plan
    start         REAL NOT NULL,
    end           REAL NOT NULL,
    text          TEXT NOT NULL,
    UNIQUE (transcript_id, number)
);
