-- 63.1а: a scene's takes - JSON [{job, score, verdict, reason, prompt, cfg, from}] - the clips filmed for it, the one
-- it has among them: the look's mark of each (none - nobody looked), what it was filmed from, the clip of the scene
-- before it went on from (hub/director.py); '' - none. The scene kept the take filmed last, whatever the look said
-- of the ones before.
ALTER TABLE film_scenes ADD COLUMN takes TEXT NOT NULL DEFAULT '';
