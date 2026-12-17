-- (88.2) The person's own voices: a clip of 7-12 seconds made of their recording (24 kHz, one channel) lies in AFO's
-- data, voices/<id>.wav - never in the program's folder. Read by every model of voice as the built-in ones are; not
-- carried by the settings' file or a pack (decision В2). `consent_at` - when the person ticked that the voice is
-- theirs or its owner agreed (В1): without it none is kept.
CREATE TABLE own_voices (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    consent_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);
