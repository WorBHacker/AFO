-- 63.2а (DirectorIssues: problem 20, recommendation У): how loud the film's music and its scenes' sounds are in the
-- joined film - dB from their usual places in the mix (hub/ffmpeg.py: MUSIC_DB, EFFECT_DB); 0 - as before.
ALTER TABLE films ADD COLUMN music_db REAL NOT NULL DEFAULT 0;
ALTER TABLE films ADD COLUMN effects_db REAL NOT NULL DEFAULT 0;
