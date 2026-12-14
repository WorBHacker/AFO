-- 64.11: the language a film's narrator reads in (common/tongues.py: its code); '' - the idea's own.
ALTER TABLE films ADD COLUMN voice_language TEXT NOT NULL DEFAULT '';
-- 64.11: the narrator's line of a scene in the languages it was read in before, JSON {language: line}: chosen again, a
-- language has its lines back as they were; a line changed by hand forgets the others.
ALTER TABLE film_scenes ADD COLUMN says TEXT NOT NULL DEFAULT '';
