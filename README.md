# FingerWikiBot

**English** · [Русский](README.ru.md)

FingerWikiBot helps Wikimedia Commons contributors review proposed changes to file categories. Its first task is to group European legislation by the year in each document's legal identifier.

[Bot account](https://commons.wikimedia.org/wiki/User:FingerWikiBot) · [Contact FingerWiki](https://commons.wikimedia.org/wiki/User_talk:FingerWiki) · [Community discussion](https://commons.wikimedia.org/wiki/Commons:Village_pump#Organising_EU_legal_documents_by_identifier_year) · [MIT license](LICENSE)

**Read-only by default.** The category names below are proposals. The bot does not create categories or run unattended. Login, editing and rollback have only been tested with simulated API responses.

## What would change?

For a PDF identified as EUR 1974-728, the proposed edit changes one category link and keeps its sort key.

```diff
-[[Category:European Union Regulations|EUR 1974-728]]
+[[Category:European Union Regulations of 1974|EUR 1974-728]]
```

The year comes from the identifier. Upload dates, scan dates and PDF timestamps play no part. The bot leaves descriptions, attribution, licenses, DEFAULTSORT and other categories intact. It does not edit Structured Data.

## Install on Windows 11

Use Git and Python 3.11 or later. In PowerShell, replace 3.13 with your installed version if necessary.

```powershell
git clone https://github.com/fingergun8/FingerWikiBot.git
Set-Location FingerWikiBot
py -3.13 -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -e ".[test]"
& $python -m pytest -q
& $python -m fingerwikibot --help
```

Run commands from the repository root. Set $python again in each new shell. No activation or Commons account is needed for reading. The client identifies FingerWiki as the operator. If you fork the bot for your own use, update the contact and account name in api.py.

## Review a small batch

```powershell
& $python -m fingerwikibot scan --limit 25 --dry-run
Start-Process .\local\eu\plan.html
& $python -m fingerwikibot report
& $python -m fingerwikibot journal
```

Each scan retrieves up to 25 more direct file entries **per category** in this example. It skips subcategories. The next run resumes from the last committed batch. An empty API response with a continuation token does not end the scan.

| File in local/eu | Contents |
| --- | --- |
| plan.html | Searchable diffs, category status, identifiers and links to Commons pages and revisions |
| plan.json | Summary and individual file records |
| plan.csv | One row per file, with checked and year_count totals. Diff cells start with an apostrophe for spreadsheet safety. |
| state.sqlite | Cursors, plans, original and proposed text for candidates, revision IDs and the edit journal |

The report command refreshes category availability and overwrites the reports. File contents remain a snapshot. A candidate still needs review. A missing category needs creation, an existing category may have the wrong parent, and review indicates an uncertain status. Year counts include skipped files with a resolved year.

The database commits each batch and cursor together. Completed categories stay complete. Files moved during a scan may be missed. Use a new folder such as --folder review2 for a fresh snapshot. Keep backups, use the same folder for review and rollback, and run one instance at a time. A full wikitext scan of 150,000 files has not been tested. Large HTML reports may strain a browser.

## Inventory and year coverage

```powershell
& $python -m fingerwikibot inventory --folder audit
& $python -m fingerwikibot sample --folder audit
```

Both commands are read-only and use the full inventory. The --limit option applies to scan, apply and rollback.

1. **inventory** fetches up to 500 titles per request. Run it again to resume. The audit/eu/inventory.sqlite database stores category names, page IDs, titles, cursors and update times. A completed inventory can be exported again offline. Use a new folder to refresh it.
2. Open inventory.html for year counts and exceptions. inventory.csv lists every entry. inventory.json contains summary counts and repeated identifiers. A single_id is unique in this inventory. A duplicate_id can indicate translations or different editions. Year totals include repeated IDs.
3. **sample** reads one file description per document type and year, choosing the lowest page ID among unique identifiers, plus all exceptions. This checks coverage and cannot estimate collection-wide accuracy. Reports appear in audit/eu/sample as plan.html, plan.json and plan.csv. The sample uses an in-memory database. Its row numbers cannot be used for edits.
4. Run scan and apply with the same --folder audit to include inventory-wide duplicate checks. Keep inventory.json next to state.sqlite. Without it, only repeated identifiers within the current plan are blocked. The inventory can become stale.

## How the bot decides

The source categories are [Regulations](https://commons.wikimedia.org/wiki/Category:European_Union_Regulations), [Decisions](https://commons.wikimedia.org/wiki/Category:European_Union_Decisions) and [Directives](https://commons.wikimedia.org/wiki/Category:European_Union_Directives). Many PDFs come from the [UK legislation project](https://commons.wikimedia.org/wiki/Commons:UK_legislation_project).

1. The title must contain one distinct EUR, EUD or EUDR identifier matching the category, a year from 1952 through the current year and a positive number. Long titles, language suffixes, underscores and several dash variants are supported.
2. The parser compares identifiers in visible wikitext, including DEFAULTSORT and recognised legislation.gov.uk URLs. The /id/ segment is optional and eudn maps to EUD. It does not fetch the source website, inspect PDFs or run OCR. An unambiguous title can suffice without a source link. Unsupported URL patterns may go undetected.
3. Missing, ambiguous or invalid identifiers, conflicting evidence and malformed recognised source paths trigger review. Specialised and unfamiliar categories also block changes. The SAFE allowlist covers a few maintenance categories. Recognised bots and nobots templates cause a skip. Complex templates and aliases need manual inspection.
4. The bot changes only the title of a single direct, top-level category link. It skips files already in the target category and rechecks the plan immediately before editing.

The proposed tree places European Union Regulations of 1974 under European Union Regulations by year. The shorter naming pattern in [United Kingdom Acts of Parliament 1974](https://commons.wikimedia.org/wiki/Category:United_Kingdom_Acts_of_Parliament_1974), treatment of earlier EEC and ECSC acts and links to annual law categories are open questions. See [Commons category guidance](https://commons.wikimedia.org/wiki/Commons:Categories).

## Supervised edits and rollback

Read [Commons:Bots](https://commons.wikimedia.org/wiki/Commons:Bots) and the [request instructions](https://commons.wikimedia.org/wiki/Commons:Bots/Requests). Use a separate account, identify the operator on its user page and seek approval for each task. Agree on the category tree before testing. The request process calls for 5–20 supervised test edits. Obtain explicit operator permission before any write.

Preview selected local plan IDs with

```powershell
& $python -m fingerwikibot apply --ids 1 2 --limit 2 --dry-run
& $python -m fingerwikibot rollback --ids 1 --dry-run
```

Only after authorisation, replace --dry-run with --write. Confirm each ID individually. Enter a BotPassword username such as FingerWikiBot@name and use the hidden password prompt. Grant minimal rights. Never pass secrets on the command line. The client keeps credentials, tokens and cookies in memory. Each command accepts up to 10 IDs by default and at most 20. The bot verifies both parent links and uses nocreate to prevent page creation.

**Stop** with Ctrl+C or create a STOP file in the working directory using `New-Item -ItemType File STOP`. The client checks between requests and during delays. An in-flight request may still finish. Inspect the journal before removing the stop signal with `Rename-Item STOP STOP.old`.

The journal lists plan ID, operation, previous revision, new revision and UTC time. An unknown result (None) blocks further writes. Back up the database, compare page history with the bot's contributions and reconcile the journal manually. Never blindly retry an uncertain write.

Rollback restores the previous text in a new revision only if the latest revision ID, author and full text match the bot's recorded edit. Any intervening edit blocks rollback. Use only a trusted local database.

## Development

- api.py handles sequential [category queries](https://www.mediawiki.org/wiki/API:Categorymembers), [continuation](https://www.mediawiki.org/wiki/API:Continue) and [edits](https://www.mediawiki.org/wiki/API:Edit) with baserevid. [Pywikibot](https://www.mediawiki.org/wiki/Manual:Pywikibot) excludes disabled text and mwparserfromhell parses links.
- settings.toml defaults to 1.5 seconds between requests, at least 15 seconds between edits, [maxlag](https://www.mediawiki.org/wiki/Manual:Maxlag_parameter) 5 and batches of 20. Transient read failures and HTTP 429 trigger up to four retries with increasing delays. Numeric Retry-After values are respected. Three consecutive preflight failures stop execution. An uncertain write stops it immediately. See [API etiquette](https://www.mediawiki.org/wiki/API:Etiquette).
- state.py handles snapshots and cursors, categories.py checks the tree, wiki.py edits links, inventory.py builds the title index, report.py exports plans and execution.py controls writes and rollback.
- Add related tasks under fingerwikibot/tasks with ROOTS and plan(page, root, subcats), register them in TASKS and select them with --task. See tasks/eu.py and [development guidelines](AGENTS.md). Inventory and sampling use the EU identifier helpers. OCR, Structured Data and content-based deduplication would require separate planners or executors.
- Tests use synthetic pages and mocked API responses. Keep local reports and databases out of Git. The MIT license covers the code. Commons content retains its own licensing terms.

## NASA Earth Observations · read-only pilot

Use the installation above on Windows or Python 3.11+ on Linux. Run the following from the repository root.

```powershell
& $python -m fingerwikibot nasa scan --id ISS030-E-80942
& $python -m fingerwikibot nasa scan --from-frame 80932 --to-frame 80952
& $python -m fingerwikibot nasa resume
& $python -m fingerwikibot nasa analyze --offline
& $python -m fingerwikibot nasa inspect --id ISS030-E-80942 --offline
Start-Process .\local\nasa\review.html
& $python -m fingerwikibot nasa report --offline --import-review "$HOME\Downloads\decisions.json"
```

The pilot covers ISS030-E-80678 through 81527 on 5 February 2012. Mission, roll, category and date are fixed. Use --limit or frame bounds for smaller runs. The --output folder defaults to local/nasa. Partial reports use range subfolders. The SQLite cache stores Commons snapshots in frames, plans and reference data in cache, and imported decisions in review. Resume skips completed batches. Use --refresh for new snapshots. Dry runs may read the network. Offline analysis uses the cache.

Request a free [NASA Photos Database key](https://eol.jsc.nasa.gov/SearchPhotos/PhotosDatabaseAPI/) from jsc-earthweb@mail.nasa.gov. In PowerShell 7 use `$env:NASA_PHOTOS_API_KEY = Read-Host -MaskInput`. No .env file is read. Run resume again to request seven tables independently. Without a key, single-frame scans also look for features on the public NASA page. Range scans use Commons and cached evidence. The authenticated client awaits live testing.

Analyze, review, report and export produce CSV, JSON, Markdown and a Russian operator interface. Thumbnails require internet access. Browser decisions stay local. Download decisions.json and import it as above. Only mark reviewed suggestions for batch confirmation. No publishing path exists. See rules.json for examples, licenses.json for diagnostic flags and sequence.json for changes including gaps in metadata coverage.

Extend fingerwikibot/nasa_rules.json with documented mlfeat codes or visual operator evidence, bump version, test and refresh reference data. Other expeditions require a separate database and changes to title matching, identifiers, date checks, query bounds and tests. Alternative titles need review. Source availability, licensing and Wikidata constraint checks are partial. The pilot does not infer countries from nadir, identify arbitrary series or generalise visual evidence across frames. Synthetic fixtures are separate from live records.

Import individual visual observations with --observations path.json. Map full ISS identifiers to arrays of verified operator conditions, earth or clouds. Use an empty array to clear a frame. Never copy observations to neighbouring frames.
