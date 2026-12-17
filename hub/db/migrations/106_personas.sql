-- (90.1) «Персонажи»: a character with a name, a nature, a greeting, a voice and a portrait - and a memory of its
-- own: its facts carry its id, and are not found by another one or a plain chat. A chat may be a persona's. The
-- portrait lies in AFO's data, personas/<id>.png - not in the store whose files go when no message names them.
CREATE TABLE personas (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    nature      TEXT NOT NULL DEFAULT '',   -- its character and manner: the model is told it
    greeting    TEXT NOT NULL DEFAULT '',   -- what it greets with: said to the model, shown as the chat's opening
    voice       TEXT NOT NULL DEFAULT '',   -- its voice in reading aloud (audio_cpp.voices); '' - the reader's own
    portrait    INTEGER NOT NULL DEFAULT 0, -- 1: personas/<id>.png
    remember    INTEGER NOT NULL DEFAULT 1, -- «Помнить наши разговоры» (decision В1)
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
ALTER TABLE conversations ADD COLUMN persona_id TEXT;
ALTER TABLE memory_facts ADD COLUMN persona_id TEXT;
CREATE TABLE persona_summed (                -- (90.4) how far each chat of a persona is put into its memory
    conversation_id TEXT PRIMARY KEY REFERENCES conversations (id) ON DELETE CASCADE,
    upto_seq        INTEGER NOT NULL,
    at              TEXT NOT NULL
);
