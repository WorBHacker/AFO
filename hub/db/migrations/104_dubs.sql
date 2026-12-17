-- (87.2) «Перевести ролик»: a person's own video given subtitles and a voice in another language. Its lines - the
-- recording's words with their times (stage 86), each put into the other language for the time it has; the person
-- may change a line before it is voiced.
CREATE TABLE dubs (
    id            TEXT PRIMARY KEY,
    source        TEXT NOT NULL,          -- the video's path: it stays where it is
    name          TEXT NOT NULL,
    language      TEXT NOT NULL,          -- the language it is put into
    mode          TEXT NOT NULL CHECK (mode IN ('subtitles', 'voice')),  -- only subtitles, or a voice over too
    voice         TEXT NOT NULL DEFAULT '',
    model_id      TEXT NOT NULL,          -- the model that translates
    status        TEXT NOT NULL CHECK (status IN ('hearing', 'translating', 'ready', 'making', 'done', 'error',
                                                  'stopped')),
    transcript_id TEXT,
    seconds       REAL NOT NULL DEFAULT 0,
    result        TEXT NOT NULL DEFAULT '',  -- the video made, beside the source
    error         TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL
);
CREATE TABLE dub_lines (
    dub_id  TEXT NOT NULL REFERENCES dubs (id) ON DELETE CASCADE,
    number  INTEGER NOT NULL,
    start   REAL NOT NULL,
    end     REAL NOT NULL,
    said    TEXT NOT NULL,                -- as it is said in the video
    text    TEXT NOT NULL,                -- in the other language
    long    INTEGER NOT NULL DEFAULT 0,   -- 1: it does not fit its time even read faster
    PRIMARY KEY (dub_id, number)
);
