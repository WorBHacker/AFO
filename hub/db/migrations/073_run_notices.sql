-- «План исправлений мелочей» A8 (A9): what an autonomous task is to hear before its next step - the person's word
-- written to it on the way, the person's own plan, the hub's word when it goes round in circles - was kept in the
-- hub's memory only: a restart of the hub lost it, and the person's word never reached the task. Kept here till the
-- task reads it (hub/autonomous.py `notify`, `take_notices`); gone with the task's chat, and when its run ends.
CREATE TABLE run_notices (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    text            TEXT NOT NULL,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX run_notices_of ON run_notices (conversation_id, id);
