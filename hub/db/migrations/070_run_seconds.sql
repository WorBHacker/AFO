-- The agents' audit, #3, #9, #10: a run's time limit is the whole task's. How long it has worked - its launches
-- added up (each round of its check, each going on after the hub restarted), the time it waited for the person or
-- for its delegated tasks left out - is kept here; the deadline of a launch is what the limit has left.
-- Another branch has a 070 of its own (070_forget_remembered_games.sql, not merged when this was written): the
-- numbers go without gaps, so whichever is merged second takes the next free one.
ALTER TABLE agent_runs ADD COLUMN seconds REAL NOT NULL DEFAULT 0;
