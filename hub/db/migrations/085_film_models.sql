-- 64.1: the person chooses which model makes each part of a film: its scenes (`model_id`, there before), the narrator's
-- voice, the music, the scenes' sounds (hub/audio_cpp.py: MODELS); '' - «Авто». `chosen` - what «Авто» has taken, as
-- JSON {"video": {"model": ...}, "voice": ..., "music": ..., "effects": ...}: a film goes on with the same models when
-- another one is put on this computer in the middle of it (DirectorIssues, problem 266). A film begun before - the model
-- its scenes were filmed by. `fps` - the rate its scenes' `frames` are counted at, the video model's: another model's
-- frames are counted anew from it, be the one before still here or not; 0 - not known. The Studio's «Аудио»: which model made a piece; '' - the part's first, as it was.
ALTER TABLE films ADD COLUMN voice_model TEXT NOT NULL DEFAULT '';
ALTER TABLE films ADD COLUMN music_model TEXT NOT NULL DEFAULT '';
ALTER TABLE films ADD COLUMN effects_model TEXT NOT NULL DEFAULT '';
ALTER TABLE films ADD COLUMN chosen TEXT NOT NULL DEFAULT '';
ALTER TABLE films ADD COLUMN fps INTEGER NOT NULL DEFAULT 0;
UPDATE films SET chosen = COALESCE((
    SELECT json_object('video', json_object('model', j.model_id)) FROM film_scenes s
    JOIN visual_jobs j ON j.id = s.job_id WHERE s.film_id = films.id AND s.status = 'done' AND j.model_id != ''
    ORDER BY s.n LIMIT 1), '') WHERE model_id = '';
UPDATE films SET fps = COALESCE((
    SELECT j.fps FROM film_scenes s JOIN visual_jobs j ON j.id = s.job_id
    WHERE s.film_id = films.id AND s.status = 'done' ORDER BY s.n LIMIT 1), 0);
ALTER TABLE sound_pieces ADD COLUMN model TEXT NOT NULL DEFAULT '';
