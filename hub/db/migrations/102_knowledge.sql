-- (84.1) «База знаний»: the person's folders of documents. Not projects (decision В2): no git, no history. Their
-- files' pages are in an index of their own, knowledge.db beside hub.db (В3) - this table is the list alone.
CREATE TABLE knowledge_folders (
    id         TEXT PRIMARY KEY,
    path       TEXT NOT NULL UNIQUE,
    name       TEXT NOT NULL,
    cloud_ok   INTEGER NOT NULL DEFAULT 0 CHECK (cloud_ok IN (0, 1)),  -- «Можно облачным моделям»
    remote     INTEGER NOT NULL DEFAULT 0,  -- files «on demand» passed over at the last pass (В5)
    error      TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    read_at    TEXT
);
