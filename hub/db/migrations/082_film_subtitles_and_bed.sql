-- 63.2з (DirectorIssues: recommendation Ф): the narrator's lines as subtitles drawn into the joined film's picture.
ALTER TABLE films ADD COLUMN subtitles INTEGER NOT NULL DEFAULT 0;
-- 63.2ж (DirectorIssues: problem 11, recommendation Х): one sound of the surroundings under the whole film - rain, a
-- street, a forest - made once by its description, in English; '' - none.
ALTER TABLE films ADD COLUMN bed_words TEXT NOT NULL DEFAULT '';
