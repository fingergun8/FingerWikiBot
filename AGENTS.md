# Working on FingerWikiBot

- FingerWiki operates this bot on Wikimedia Commons. Default to read-only access. Obtain separate, explicit operator permission before registering accounts, publishing text on Commons, editing or reverting. Check community approval for each new task.
- Keep local data, reports, drafts, user configuration, tokens, cookies, passwords and logs out of Git. Inspect git diff --cached before publishing. Check the .gitignore allowlist for new source files.
- Isolate each task in fingerwikibot/tasks and register it in TASKS. Use the API client for network access. Keep planners pure and record uncertainty as a reason to skip.
- Preserve all text outside the intended change. Maintain revision checks, per-edit confirmation, rate limits and protection against retrying writes with unknown outcomes.
- Run python -m pytest -q. Tests use synthetic pages offline. Check diffs, repeat runs and rollback after another contributor edits the page. Back up databases before migration.
- Document CLI and SQLite changes in both README.md (English) and README.ru.md (Russian). Keep the two guides in sync. Use English for code and report labels.
