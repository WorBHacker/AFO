-- Stage 72.1: a chat's canvas (hub/canvas.py) - a document beside the talk, changed piece by piece, each change a
-- version: the person's hand, a selection rewritten, the model's own edit, an older version brought back. The text of
-- each version is kept here - the chat's deletion takes them with it; the oldest ones past a hundred go, never the
-- live one.
CREATE TABLE canvases (
    id              TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    kind            TEXT NOT NULL DEFAULT 'text',  -- text (Markdown), table (CSV), svg, html
    title           TEXT NOT NULL DEFAULT '',
    version         INTEGER NOT NULL DEFAULT 1,    -- the live version's number
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX canvases_by_conversation ON canvases (conversation_id, updated_at);
CREATE TABLE canvas_versions (
    canvas_id  TEXT NOT NULL REFERENCES canvases (id) ON DELETE CASCADE,
    number     INTEGER NOT NULL,                   -- from 1
    content    TEXT NOT NULL,
    by         TEXT NOT NULL,                      -- person, model, rewrite, restore
    note       TEXT NOT NULL DEFAULT '',           -- what was asked, or which version came back
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    PRIMARY KEY (canvas_id, number)
);
