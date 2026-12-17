-- (94.1) «Запросы»: a frequent request kept with its fields - called by «/name» in a chat's input, from the palette
-- and the overlay. A field is a word in braces: {язык}; {выделенное} - the text selected in another program (the
-- overlay). The first five are AFO's own (decision В3) - the person may change and delete them.
CREATE TABLE prompts (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,   -- the word after «/»: lower case, no spaces
    title       TEXT NOT NULL,
    text        TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
INSERT INTO prompts (id, name, title, text, created_at, updated_at) VALUES
    ('simple', 'просто', 'Объясни просто', 'Объясни простыми словами, как человеку без подготовки:

{выделенное}', strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    ('translate', 'перевод', 'Переведи на …', 'Переведи на {язык}, сохрани смысл и тон:

{выделенное}', strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    ('shorter', 'короче', 'Сделай короче', 'Сократи текст вдвое, ничего важного не потеряв:

{выделенное}', strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    ('mistakes', 'ошибки', 'Найди ошибки', 'Найди ошибки — смысловые, фактические, орфографические — и предложи исправления:

{выделенное}', strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    ('letter', 'письмо', 'Письмо по тезисам', 'Напиши письмо для {кому} по этим тезисам, вежливо и коротко:

{выделенное}', strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), strftime('%Y-%m-%dT%H:%M:%fZ', 'now'));
