-- (80.2) Where a skill or an errand came from: «<pack>:<its name in the pack>» - a newer version of the pack changes
-- its own record instead of adding a second one; NULL - made here, or by a plain settings file.
ALTER TABLE skills ADD COLUMN pack TEXT;
ALTER TABLE schedules ADD COLUMN pack TEXT;
