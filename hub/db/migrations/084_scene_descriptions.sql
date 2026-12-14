-- 64.0 (DirectorIssues, problem 265): a scene described in full to a video model that wants it so, not in the fifty
-- words of the storyboard (hub/film_prompts.py). A film says how it looks as a whole - the subject, the place, the
-- light, in English: every scene is described with it. A scene keeps the storyboard's own short prompt (`brief`;
-- '' - written before this) and what its full one was written from (`told_from`: the frame it begins with and the
-- film's look; '' - not written yet): another frame there, and it is written anew before the scene is filmed.
ALTER TABLE films ADD COLUMN appearance TEXT NOT NULL DEFAULT '';
ALTER TABLE film_scenes ADD COLUMN brief TEXT NOT NULL DEFAULT '';
ALTER TABLE film_scenes ADD COLUMN told_from TEXT NOT NULL DEFAULT '';
