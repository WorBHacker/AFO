-- (83) «Фильтр личного»: the labels of a chat's personal values - one label for one value in the whole chat, the table
-- stays here; what the local model found in a text (asked once); a chat's own switch; the copies of what went to the
-- cloud for its last messages.
CREATE TABLE personal_labels (
    conversation_id TEXT NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    label           TEXT NOT NULL,
    value           TEXT NOT NULL,
    kind            TEXT NOT NULL,
    PRIMARY KEY (conversation_id, label)
);
CREATE UNIQUE INDEX personal_label_value ON personal_labels (conversation_id, value);

CREATE TABLE personal_found (
    hash       TEXT PRIMARY KEY,  -- sha256 of the text
    found      TEXT NOT NULL,     -- {"names": [...], "addresses": [...]}
    created_at TEXT NOT NULL
);

CREATE TABLE personal_chats (
    conversation_id TEXT PRIMARY KEY REFERENCES conversations (id) ON DELETE CASCADE,
    filter          INTEGER  -- 1 on, 0 off, NULL - as for all chats
);

CREATE TABLE personal_sent (
    conversation_id TEXT NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    message_id      INTEGER NOT NULL,  -- the person's message whose turn it was
    model_id        TEXT NOT NULL,
    text            TEXT NOT NULL,
    labels          TEXT NOT NULL DEFAULT '[]',
    created_at      TEXT NOT NULL,
    PRIMARY KEY (conversation_id, message_id)
);
