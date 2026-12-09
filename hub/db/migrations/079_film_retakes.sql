-- 63.1г: what the look does with a take that is not good (hub/director.py): 1 - films the scene anew, as it always
-- did; 0 - only marks it: the scene says why and what the look proposes, and nothing is filmed twice - a strict look
-- made a film three times as long to shoot, with no way to leave the retakes out but to switch the look off.
ALTER TABLE films ADD COLUMN retakes INTEGER NOT NULL DEFAULT 1;
