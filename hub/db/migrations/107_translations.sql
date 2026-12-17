-- (92.1) «Перевести…»: a document put into another language by pieces, with a glossary of terms. Each piece is kept
-- once translated: a failure, «Стоп» or the hub's restart goes on from the first piece not done. The result is a new
-- file beside the document - the document itself is never changed.
CREATE TABLE translations (
    id          TEXT PRIMARY KEY,
    path        TEXT NOT NULL,                 -- the document
    stamp       TEXT NOT NULL DEFAULT '',      -- its size and time when read: a file changed since is not written into
    kind        TEXT NOT NULL,                 -- docx | srt | pdf | txt
    language    TEXT NOT NULL,                 -- the target's code (common/tongues.py)
    model_id    TEXT NOT NULL DEFAULT '',
    glossary    TEXT NOT NULL DEFAULT '[]',    -- [{source, target}]: the same words the same way everywhere
    state       TEXT NOT NULL,                 -- terms | ready | running | stopped | done | failed
    result      TEXT NOT NULL DEFAULT '',      -- the new file
    error       TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE TABLE translation_pieces (
    translation_id TEXT NOT NULL REFERENCES translations (id) ON DELETE CASCADE,
    n              INTEGER NOT NULL,
    part           TEXT NOT NULL,              -- where it goes back: a Word part's name, «page:3», ''
    at             INTEGER NOT NULL,           -- its paragraph's (cue's) place in that part
    source         TEXT NOT NULL,
    done           TEXT,                       -- its translation; NULL - not yet
    kept           INTEGER NOT NULL DEFAULT 0, -- 1: no translation passed the checks - left as it was
    PRIMARY KEY (translation_id, n)
);
