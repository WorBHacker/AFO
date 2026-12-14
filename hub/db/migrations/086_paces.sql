-- 64.5: how long this computer took for each kind of a film's work that no other table keeps (hub/paces.py): `what` -
-- "sound:<model>" - one piece by that model of sound; "shoot:<director>" - what a shooting took besides the filming
-- itself, for one take; "join" - what a joining took besides its pieces. The last of each are kept. A video's own time is
-- in visual_jobs.
CREATE TABLE paces (
    id INTEGER PRIMARY KEY,
    what TEXT NOT NULL,
    seconds REAL NOT NULL,
    made_at TEXT NOT NULL
);
CREATE INDEX paces_what ON paces (what, id);
