-- The agents' audit, #8: an autonomous task's pause was kept in the hub's memory only - after a restart the task
-- went on by itself, with nobody having said so. Kept here now: written at «pause» and «resume», read at the hub's
-- start (hub/agents.py `AgentRunner.start`), cleared when the run ends. Runs from before: not paused.
ALTER TABLE agent_runs ADD COLUMN paused INTEGER NOT NULL DEFAULT 0 CHECK (paused IN (0, 1));
