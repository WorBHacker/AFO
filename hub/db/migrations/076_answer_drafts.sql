-- «П4» (2026-12-07): a chat's answer was stored only at its end - AFO stopped all at once (its process ended, the
-- power went) lost the whole answer, and the question stayed with no answer and no word. What the model has written
-- so far is kept here as it comes (hub/chat.py `_consume`, every DRAFT_S); gone when the answer is stored (`_write`,
-- in the same transaction) or its turn ends. One left when the hub starts again becomes the chat's broken-off answer
-- («ответ оборван», «Продолжить»). One per chat: a chat has one answer going on at a time.
CREATE TABLE answer_drafts (
    conversation_id TEXT PRIMARY KEY REFERENCES conversations (id) ON DELETE CASCADE,
    model_id        TEXT NOT NULL,
    text            TEXT NOT NULL DEFAULT '',
    reasoning       TEXT NOT NULL DEFAULT '',
    goes_on         INTEGER,  -- the broken-off answer this one writes on («Продолжить», Э2); NULL - none
    updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
