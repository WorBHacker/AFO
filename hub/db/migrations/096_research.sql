-- (77.1) «Исследование»: a chat's topic, its plan of questions, the pages found and read, the facts with their quotes.
CREATE TABLE research (
    id              TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    topic           TEXT NOT NULL,
    model_id        TEXT NOT NULL,  -- drafts the plan and writes the report: the chat's model
    reader_id       TEXT,           -- reads the pages: the role «Исследование», else a local one; NULL - model_id
    status          TEXT NOT NULL DEFAULT 'draft'
                    CHECK (status IN ('draft', 'running', 'stopped', 'writing', 'done', 'error')),
    plan            TEXT NOT NULL DEFAULT '[]',  -- ["question", ...]
    limits          TEXT NOT NULL DEFAULT '{}',  -- {"searches": 20, "pages": 40, "minutes": 30}
    searches        INTEGER NOT NULL DEFAULT 0,
    pages           INTEGER NOT NULL DEFAULT 0,
    at_question     INTEGER NOT NULL DEFAULT 0,  -- where a run goes on from (77.7)
    worked_s        REAL NOT NULL DEFAULT 0,     -- the time spent, a restart not counted
    report          TEXT NOT NULL DEFAULT '',
    canvas_id       TEXT,
    detail          TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    ended_at        TEXT
);
CREATE INDEX research_by_chat ON research (conversation_id, created_at);

CREATE TABLE research_sources (
    id          INTEGER PRIMARY KEY,
    research_id TEXT NOT NULL REFERENCES research (id) ON DELETE CASCADE,
    question    INTEGER NOT NULL,
    url         TEXT NOT NULL,
    title       TEXT NOT NULL DEFAULT '',
    text        TEXT,                -- the page as it was read: quotes are checked against it; NULL - not read yet
    done        INTEGER NOT NULL DEFAULT 0 CHECK (done IN (0, 1)),  -- its facts written out (or it failed)
    error       TEXT NOT NULL DEFAULT '',
    UNIQUE (research_id, url)
);

CREATE TABLE research_facts (
    id          INTEGER PRIMARY KEY,
    research_id TEXT NOT NULL REFERENCES research (id) ON DELETE CASCADE,
    source_id   INTEGER NOT NULL REFERENCES research_sources (id) ON DELETE CASCADE,
    question    INTEGER NOT NULL,
    fact        TEXT NOT NULL,
    quote       TEXT NOT NULL
);
