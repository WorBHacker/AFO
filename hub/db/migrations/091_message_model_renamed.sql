-- The «Чаты» audit of 2026-12-14, Ч79: a message is never edited (D14) - but a local model's id may change (36.1), and
-- the trigger refused that too: a model with even one answer in a chat kept its old name there, and the renaming
-- stopped midway, its settings and its spending under two names. What a message says stays closed to any edit.
DROP TRIGGER messages_append_only;
CREATE TRIGGER messages_append_only
BEFORE UPDATE OF id, conversation_id, seq, role, content, provider_raw, created_at ON messages
BEGIN
    SELECT RAISE(ABORT, 'messages are append-only (D14)');
END;
