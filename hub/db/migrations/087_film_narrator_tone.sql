-- 64.7: the tone a film's narrator reads in (audio_cpp.TONES); '' - as the voice reads by itself. Only a model of voice
-- that was taught tones reads so - the others read as they always did.
ALTER TABLE films ADD COLUMN voice_tone TEXT NOT NULL DEFAULT '';
