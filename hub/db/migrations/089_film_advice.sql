-- 64.12: what the director advised of a film before its storyboard, JSON {of - the idea it was asked of, length, shape,
-- voice, music, subtitles, idea: each {value, why}}; '' - not asked. A film's `seconds` of 0 - the director says how
-- long it is when the storyboard is written.
ALTER TABLE films ADD COLUMN advice TEXT NOT NULL DEFAULT '';
