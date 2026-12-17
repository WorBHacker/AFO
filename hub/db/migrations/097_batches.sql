-- (79.1) «Пачка»: one request for each of many files or table rows, run by the hub; each item's answer kept with its
-- «done» in one write - a failure loses nothing, «Продолжить» goes on from the first not done.
CREATE TABLE batches (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    model_id    TEXT NOT NULL,
    prompt      TEXT NOT NULL,
    source_kind TEXT NOT NULL CHECK (source_kind IN ('folder', 'table')),
    source      TEXT NOT NULL,            -- the folder, or the table's file
    output      TEXT NOT NULL,            -- the folder its table is written to
    columns     TEXT NOT NULL DEFAULT '[]',  -- a table's columns, in its order
    status      TEXT NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued', 'running', 'paused', 'stopped', 'done', 'error')),
    total       INTEGER NOT NULL DEFAULT 0,
    done        INTEGER NOT NULL DEFAULT 0,
    failed      INTEGER NOT NULL DEFAULT 0,
    spent_usd   REAL NOT NULL DEFAULT 0,
    limit_usd   REAL,                     -- a cloud model's: no more than this; NULL - a local model's, none
    estimate_usd REAL,                    -- (79.5) the price guessed from the first three items
    wait_still  INTEGER NOT NULL DEFAULT 1 CHECK (wait_still IN (0, 1)),  -- (В3) the card still, no game
    night_only  INTEGER NOT NULL DEFAULT 0 CHECK (night_only IN (0, 1)),  -- only in the quiet hours
    detail      TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    ended_at    TEXT
);

CREATE TABLE batch_items (
    batch_id  TEXT NOT NULL REFERENCES batches (id) ON DELETE CASCADE,
    n         INTEGER NOT NULL,
    source    TEXT NOT NULL,              -- a file's name in the folder, or «строка N»
    fields    TEXT NOT NULL DEFAULT '{}', -- a table row's columns
    status    TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'done', 'failed')),
    answer    TEXT NOT NULL DEFAULT '',
    note      TEXT NOT NULL DEFAULT '',   -- «взято начало», or why it failed
    cost_usd  REAL NOT NULL DEFAULT 0,
    done_at   TEXT,
    PRIMARY KEY (batch_id, n)
);
