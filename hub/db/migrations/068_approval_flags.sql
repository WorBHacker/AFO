-- The audit of internal errors, ВО45: whether a request is destructive, and whether it runs what its line does not
-- name, is worked out once - when it is asked or refused - and kept with its row (1 or 0): the lists of the queue
-- read the row instead of reading the command again for every row of every list. NULL: a request kept before this;
-- it is read from its command, as it was.
ALTER TABLE approvals ADD COLUMN destructive INTEGER;
ALTER TABLE approvals ADD COLUMN opaque INTEGER;
