-- «Мелочи» С9: a scene's take before a new one - JSON {status, job_id, heard, tries, verdict, reason} - kept in its
-- row while the new take is filmed: the cleanup of old pictures leaves its clip, and a hub that dies meanwhile gives
-- it back when it starts (hub/director.py); '' - none. It was kept in memory alone.
ALTER TABLE film_scenes ADD COLUMN before TEXT NOT NULL DEFAULT '';
