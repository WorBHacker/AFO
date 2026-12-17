-- (75.1) A skill is a task's plan kept (9.3) - or a folder of the open format, its SKILL.md: what it is for, its
-- instructions, its files in data/skills/<name>/; one taken from outside is marked so and may be turned off.
ALTER TABLE skills ADD COLUMN description TEXT NOT NULL DEFAULT '';
ALTER TABLE skills ADD COLUMN instructions TEXT NOT NULL DEFAULT '';
ALTER TABLE skills ADD COLUMN folder TEXT;  -- its files' folder; NULL - a task's plan
ALTER TABLE skills ADD COLUMN origin TEXT NOT NULL DEFAULT 'own' CHECK (origin IN ('own', 'outside'));
ALTER TABLE skills ADD COLUMN enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1));

-- (75.4) An errand is a schedule: the skill it works by, the words put into its goal, a built-in one's id; its
-- trigger may be the button alone ({"kind": "button"}, in starts_on).
ALTER TABLE schedules ADD COLUMN skill_id INTEGER REFERENCES skills (id) ON DELETE SET NULL;
ALTER TABLE schedules ADD COLUMN params TEXT NOT NULL DEFAULT '{}';  -- JSON {name: value}: {name} in the goal
ALTER TABLE schedules ADD COLUMN builtin TEXT;  -- hub/errands.json's id of a built-in errand

-- (75.3) A task that read an outside skill's instructions or files: marked so in the window.
ALTER TABLE agent_runs ADD COLUMN read_outside INTEGER NOT NULL DEFAULT 0 CHECK (read_outside IN (0, 1));
