-- The «Чаты» audit of 2026-12-14, Ч48: `usage` is kept forever (D30) and pointed at a chat and at its message with no
-- index: deleting a chat read the whole table once for each of its messages (ON DELETE SET NULL), the database's only
-- lock held all the while, and each opening of a chat read it twice.
CREATE INDEX usage_message ON usage (message_id);
CREATE INDEX usage_conversation ON usage (conversation_id);
