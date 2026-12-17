-- (81.1) «Совет моделей»: more answers to the question of one answer, beside it - not in the chat's history; and
-- their summary: what they agree on, where they differ.
CREATE TABLE council_answers (
    id              TEXT PRIMARY KEY,
    message_id      INTEGER NOT NULL REFERENCES messages (id) ON DELETE CASCADE,  -- the answer it stands beside
    conversation_id TEXT NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    model_id        TEXT NOT NULL,
    status          TEXT NOT NULL CHECK (status IN ('running', 'done', 'error', 'cancelled')),
    text            TEXT NOT NULL DEFAULT '',
    error           TEXT NOT NULL DEFAULT '',
    cost_usd        REAL NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,
    ended_at        TEXT
);
CREATE INDEX council_by_message ON council_answers (message_id, created_at);

CREATE TABLE council_summaries (
    message_id INTEGER PRIMARY KEY REFERENCES messages (id) ON DELETE CASCADE,
    model_id   TEXT NOT NULL,
    agree      TEXT NOT NULL DEFAULT '[]',  -- ["…"]
    differ     TEXT NOT NULL DEFAULT '[]',  -- [{"point": "…", "positions": {"<model>": "…"}}]
    created_at TEXT NOT NULL
);
