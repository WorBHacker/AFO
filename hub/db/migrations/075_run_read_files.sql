-- «План по рекомендациям К4–Н4» Л4: the files a run may read beyond the folders of «Папки и сайты для агента» - JSON,
-- a list of full paths: the new file a schedule's run was started by (hub/schedule.py `_start`), for reading only and
-- not by a cloud model (hub/agent_tools.py `allowed_path`). Kept with the run, so the hub restarted in the middle of
-- it still lets it read the file. '[]' - none.
ALTER TABLE agent_runs ADD COLUMN read_files TEXT NOT NULL DEFAULT '[]';
