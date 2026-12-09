-- 63.1б: a scene whose description the person wrote by hand (`edited`) is not rewritten by the look: a take that is
-- not good leaves the description the look would film by in the scene's row (`proposed`; '' - none), and the scene
-- is filmed by it only when the person says so (hub/director.py). The look rewrote any description and filmed anew.
ALTER TABLE film_scenes ADD COLUMN edited INTEGER NOT NULL DEFAULT 0;
ALTER TABLE film_scenes ADD COLUMN proposed TEXT NOT NULL DEFAULT '';
