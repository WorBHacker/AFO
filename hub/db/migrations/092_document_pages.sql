-- Stage 71.3: a document sent with a message, kept page by page (hub/documents.py). A long one does not go to the
-- model whole: the model finds its pages by words and reads them by number - from here, not from the file again. A
-- file is read once, whichever chats it is sent to: it is named by its content (data/blobs). The text is kept as the
-- model reads it - through the secret filter. The pages live while the file does (hub/retention.py).
CREATE TABLE documents (
    blob     TEXT PRIMARY KEY,           -- the file's name in data/blobs: its sha256
    kind     TEXT NOT NULL,              -- pdf, docx, pptx
    unit     TEXT NOT NULL,              -- what a part is: page, slide, part; '' - the text is one part
    pages    INTEGER NOT NULL,
    chars    INTEGER NOT NULL,           -- of the whole text as the model reads it
    contents TEXT NOT NULL DEFAULT '[]', -- what stands where, as the file says it: [[page, title], ...]
    read_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE TABLE document_pages (
    id     INTEGER PRIMARY KEY,
    blob   TEXT NOT NULL REFERENCES documents(blob) ON DELETE CASCADE,
    number INTEGER NOT NULL,             -- from 1, as a person counts
    text   TEXT NOT NULL,
    UNIQUE (blob, number)
);
CREATE VIRTUAL TABLE document_pages_fts USING fts5(text, content='document_pages', content_rowid='id',
                                                   tokenize='unicode61 remove_diacritics 2');
CREATE TRIGGER document_pages_in AFTER INSERT ON document_pages BEGIN
    INSERT INTO document_pages_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER document_pages_out AFTER DELETE ON document_pages BEGIN
    INSERT INTO document_pages_fts(document_pages_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
