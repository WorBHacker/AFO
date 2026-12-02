-- The audit of internal errors, ВО14 (the user's word 2026-12-02: «Добавить кнопку»): «Принять изменения тестов» at a
-- goal that stands over lost tests. The tests are counted from what the user accepted - each git project's tree at
-- that moment, the hub's own writes since it - while the judge's diff still runs from the goal's start (`tree`).
-- NULL: nothing was accepted - the tests are counted from the goal's start, as before.
ALTER TABLE goal_baselines ADD COLUMN tests_tree TEXT;
ALTER TABLE goals ADD COLUMN tests_accepted_at TEXT;

-- The acceptance is kept among the goal's checks (route 'tests_accepted', no verdict): the check after it is not «lost
-- a second time in a row», and the loop guard counts afresh. SQLite changes a CHECK by rebuilding (as 039 and 041).
CREATE TABLE goal_checks_new (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    goal_id         TEXT NOT NULL REFERENCES goals (id) ON DELETE CASCADE,
    turn            INTEGER NOT NULL,
    route           TEXT NOT NULL CHECK (route IN ('continue', 'last_turn', 'achieved', 'blocked', 'budget', 'paused',
                                                   'investigate', 'investigated', 'rolled_back', 'tests_accepted')),
    verdict         TEXT CHECK (verdict IS NULL OR verdict IN ('ACHIEVED', 'INCOMPLETE', 'REGRESSED')),
    results         TEXT NOT NULL DEFAULT '[]',
    missing         TEXT NOT NULL DEFAULT '[]',
    detail          TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    fingerprint     TEXT,
    failing         INTEGER NOT NULL DEFAULT 0
);
INSERT INTO goal_checks_new SELECT * FROM goal_checks;
DROP TABLE goal_checks;
ALTER TABLE goal_checks_new RENAME TO goal_checks;
CREATE INDEX goal_checks_goal ON goal_checks (goal_id, id);
