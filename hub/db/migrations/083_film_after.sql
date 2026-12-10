-- 63.1к: what is done with a film's joined video by itself (hub/director.py) - JSON {size, motion}: «Улучшить ролик»
-- with these, a job of the Studio's begun as the join ends; '' - nothing. The person joined the film and then asked
-- for each improvement by hand.
ALTER TABLE films ADD COLUMN after TEXT NOT NULL DEFAULT '';
