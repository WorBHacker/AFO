-- 63.2в (DirectorIssues: problem 17, recommendation Р): the narrator's pace - how fast its lines go in the film, 1 -
-- as the voice reads them - and which reading of its line a scene has: «Озвучить заново» takes the next one.
ALTER TABLE films ADD COLUMN voice_tempo REAL NOT NULL DEFAULT 1;
ALTER TABLE film_scenes ADD COLUMN say_take INTEGER NOT NULL DEFAULT 0;
