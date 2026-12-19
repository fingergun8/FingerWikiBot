import json
from datetime import datetime, timezone
from .api import BOT, check, pause
from .wiki import revision
from .report import diff, overview
from .categories import children


def prepare(db, api, task, r, op, counts):
    title = r["title"]
    page = api.pages([title])[title]
    rev, text, user = revision(page)
    if not text or not rev or r["reason"]:
        raise ValueError("unavailable or skipped")
    if op == "rollback":
        entry = db.execute(
            "SELECT new FROM journal WHERE id=? AND op='apply'", (r["id"],)
        ).fetchone()
        if not entry or entry[0] != rev or user != BOT or text != r["after"]:
            raise ValueError("not our latest edit")
        return rev, r["before"], f"Revert own categorization (revision {rev})"
    if rev != r["rev"] or text != r["before"]:
        raise ValueError("revision changed")
    if any(counts[k] > 1 for k in r["ids"]):
        raise ValueError("duplicate")
    fresh = task.plan(page, r["root"], children(api, r["root"]))
    if fresh["after"] != r["after"] or not fresh["after"]:
        raise ValueError("plan changed")
    cats = api.pages([r["parent"], r["target"]])
    for child, parent in [(r["target"], r["parent"]), (r["parent"], r["root"])]:
        p = cats[child]
        body = revision(p)[1]
        if (
            not body
            or "redirect" in p
            or "redirect" in body.lower()
            or parent not in p["categories"]
        ):
            raise ValueError("category tree not ready")
    # Match Commons HotCat's single-category replacement summary.
    return rev, r["after"], f"±[[{fresh['root']}]]→[[{fresh['target']}]]"


def run(db, api, task, op, ids, write):
    counts = overview(db)[1]
    errors = 0
    logged = False
    for i in ids:
        check()
        if db.execute("SELECT 1 FROM journal WHERE id=? AND op=?", (i, op)).fetchone():
            print(i, "already recorded, check journal")
            continue
        try:
            item = db.execute("SELECT data FROM plans WHERE id=?", (i,)).fetchone()
            if not item:
                raise ValueError("unknown ID")
            r = dict(id=i, **json.loads(item[0]))
            print(
                i,
                r["title"],
                diff(
                    r
                    if op == "apply"
                    else dict(r, before=r["after"], after=r["before"])
                ),
            )
            if write:
                if input(f"Confirm {op} {i} by typing {op} {i}: ") != f"{op} {i}":
                    raise SystemExit("Cancelled")
                if not logged:
                    api.login()
                    logged = True
                last = db.execute("SELECT max(stamp) FROM journal").fetchone()[0]
                if last:
                    pause(
                        api.cfg["edit_seconds"]
                        + 1
                        - (
                            datetime.now(timezone.utc).replace(tzinfo=None)
                            - datetime.fromisoformat(last)
                        ).total_seconds()
                    )
            rev, text, summary = prepare(db, api, task, r, op, counts)
            if write:
                with db:
                    db.execute(
                        "INSERT INTO journal(id,op,old) VALUES(?,?,?)", (i, op, rev)
                    )
                check()
                new = api.edit(r["title"], text, rev, summary)
                with db:
                    db.execute(
                        "UPDATE journal SET new=?,stamp=CURRENT_TIMESTAMP WHERE id=? AND op=?",
                        (new, i, op),
                    )
                print(i, rev, new)
            else:
                print(i, "dry-run")
            errors = 0
        except (ValueError, KeyError, RuntimeError) as exc:
            print(i, exc)
            errors += 1
            if (
                errors >= api.cfg["error_limit"]
                or db.execute("SELECT 1 FROM journal WHERE new IS NULL").fetchone()
            ):
                raise SystemExit("Stopped for review")
