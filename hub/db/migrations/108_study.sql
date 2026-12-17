-- (93.1) «Учёба»: a set made of a document or a lecture's transcript - its summary by sections, cards to remember and
-- a test. Each card and question carries a quote of the source, checked against its text by the code, and its page.
CREATE TABLE study_sets (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    source      TEXT NOT NULL,                -- the file's path, or «transcript:<id>»
    model_id    TEXT NOT NULL DEFAULT '',
    summary     TEXT NOT NULL DEFAULT '',     -- by sections, with their pages (93.5)
    state       TEXT NOT NULL,                -- making | ready | failed
    done        INTEGER NOT NULL DEFAULT 0,   -- parts read so far
    parts       INTEGER NOT NULL DEFAULT 0,
    error       TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL
);
CREATE TABLE study_cards (
    id          INTEGER PRIMARY KEY,
    set_id      TEXT NOT NULL REFERENCES study_sets (id) ON DELETE CASCADE,
    kind        TEXT NOT NULL,                -- card | choice | free
    front       TEXT NOT NULL,                -- the card's side / the question
    back        TEXT NOT NULL,                -- its answer (a choice's: the right option)
    options     TEXT NOT NULL DEFAULT '[]',   -- a choice's options
    answer      INTEGER NOT NULL DEFAULT -1,  -- the right option's place
    quote       TEXT NOT NULL,                -- the source's words it stands on
    page        INTEGER NOT NULL DEFAULT 0,
    step        INTEGER NOT NULL DEFAULT 0,   -- (93.3) how far its repetition is: 1, 3, 7, 16, 35 days
    due         TEXT NOT NULL DEFAULT ''      -- the day it comes back, YYYY-MM-DD
);
CREATE TABLE study_answers (
    id          INTEGER PRIMARY KEY,
    card_id     INTEGER NOT NULL REFERENCES study_cards (id) ON DELETE CASCADE,
    given       TEXT NOT NULL DEFAULT '',
    right       INTEGER NOT NULL,
    by_model    INTEGER NOT NULL DEFAULT 0,   -- a free answer: judged by the model, «по мнению модели»
    why         TEXT NOT NULL DEFAULT '',
    at          TEXT NOT NULL
);
