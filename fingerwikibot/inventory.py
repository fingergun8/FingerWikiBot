"""Read-only inventory. No plans or edit permissions."""

import csv
import json
import sqlite3
from collections import Counter
from html import escape

from .api import check
from .categories import children
from .report import url, report
from .state import connect, save

LABELS = {
    "missing_id": "В названии нет стандартного идентификатора",
    "ambiguous_id": "Несколько идентификаторов",
    "invalid_id": "Не совпадает тип или некорректны год и номер",
    "duplicate_id": "Один идентификатор у нескольких файлов",
}


def collect(api, roots, path):
    db = sqlite3.connect(path)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS files(root TEXT, pageid INTEGER, title TEXT, PRIMARY KEY(root,pageid));
    CREATE TABLE IF NOT EXISTS progress(root TEXT PRIMARY KEY, cursor TEXT, updated TEXT);
    """)
    for root in roots:
        entry = db.execute(
            "SELECT cursor FROM progress WHERE root=?", (root,)
        ).fetchone()
        cursor = json.loads(entry[0]) if entry else {}
        while cursor is not None:
            check()
            result = api.members(root, "file", 500, cursor)
            cursor = result.get("continue")
            with db:
                db.executemany(
                    "INSERT OR REPLACE INTO files VALUES(?,?,?)",
                    (
                        (root, p["pageid"], p["title"])
                        for p in result["query"]["categorymembers"]
                    ),
                )
                db.execute(
                    "INSERT OR REPLACE INTO progress VALUES(?,?,CURRENT_TIMESTAMP)",
                    (root, json.dumps(cursor)),
                )
            print(
                root,
                db.execute(
                    "SELECT count(*) FROM files WHERE root=?", (root,)
                ).fetchone()[0],
                flush=True,
            )
    db.close()


def summarize(path, folder, task):
    db = sqlite3.connect(path)
    done = dict(db.execute("SELECT root,cursor FROM progress"))
    if any(done.get(root) != "null" for root in task.ROOTS):
        db.close()
        raise RuntimeError("inventory incomplete")

    def records():
        for root, pid, title in db.execute(
            "SELECT root,pageid,title FROM files ORDER BY root,pageid"
        ):
            names = task.ids(task.ID, title)
            year, reason = task.classify(root, names)
            yield root, pid, title, names, year, reason

    frequency = Counter()
    for _, _, _, names, _, _ in records():
        frequency.update(names)
    unique = db.execute("SELECT count(distinct pageid) FROM files").fetchone()[0]
    years = {root: Counter() for root in task.ROOTS}
    totals = Counter()
    reasons = Counter()
    exceptions = []
    with (folder / "inventory.csv").open(
        "w", newline="", encoding="utf-8-sig"
    ) as output:
        writer = csv.writer(output)
        writer.writerow(
            ["root", "pageid", "title", "identifiers", "year", "review", "url"]
        )
        for root, pid, title, names, year, reason in records():
            totals[root] += 1
            if year:
                years[root][year] += 1
            if not reason and frequency[names[0]] > 1:
                reason = "duplicate_id"
            reasons[reason or "single_id"] += 1
            if reason:
                exceptions.append((title, reason, ", ".join(names)))
            writer.writerow(
                [root, pid, title, ", ".join(names), year, reason, url(title)]
            )
    db.close()
    summary = dict(
        entries=totals.total(),
        unique=unique,
        totals=totals,
        results=reasons,
        years=years,
        duplicates={k: v for k, v in frequency.items() if v > 1},
    )
    (folder / "inventory.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf8"
    )
    with (folder / "inventory.html").open("w", encoding="utf8") as h:
        h.write(
            """<!doctype html><html lang=ru><meta charset=utf-8><title>FingerWikiBot · Реестр</title>
<style>body{max-width:960px;margin:3em auto;padding:0 4%;font:16px/1.55 system-ui;color:#15314b}a{color:#075e83}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}td,th{text-align:right;padding:.3em .7em;border-bottom:1px solid #d9e2ea}tr:nth-child(even){background:#f2f6fa}tr:hover{background:#dbf3ee}thead{position:sticky;top:0;background:#16465d;color:white}strong{color:#037056}</style>
<h1>Европейское законодательство</h1><p>Проверка названий файлов в трёх категориях Wikimedia Commons. Источники и викитекст на этом этапе не проверяются. Повторы могут быть разными языковыми версиями.</p>"""
        )
        h.write(
            f"<p><strong>{totals.total():,}</strong> вхождений · {unique:,} уникальных страниц · <a href='#review'>{len(exceptions)} на проверку</a></p>".replace(
                ",", " "
            )
        )
        h.write(
            "<table><thead><tr><th>Год</th><th>Регламенты</th><th>Решения</th><th>Директивы</th><th>Всего</th></tr></thead><tbody>"
        )

        def line(label, values):
            h.write(
                f"<tr><th>{label}</th>"
                + "".join(f"<td>{n or '—'}</td>" for n in values + [sum(values)])
                + "</tr>"
            )

        for year in sorted(set().union(*years.values())):
            line(year, [c[year] for c in years.values()])
        line("Без года", [totals[k] - v.total() for k, v in years.items()])
        line("Всего", [totals[k] for k in years])
        h.write("</tbody></table><h2 id='review'>Ручная проверка</h2>")
        previous = None
        for title, reason, ident in sorted(exceptions, key=lambda e: e[1:]):
            if reason != previous:
                h.write(
                    f"<h3>{escape(LABELS.get(reason,reason))} ({reasons[reason]})</h3>"
                )
                previous = reason
            h.write(
                f'<p><b>{escape(ident)}</b> <a href="{url(title)}">{escape(title)}</a></p>'
            )
        h.write("</html>")
    print(totals, reasons)
    return summary


def sample(api, folder, task):
    """Inspect one unique identifier per family/year and all exceptions."""
    path = folder / "inventory.sqlite"
    if not path.exists():
        raise SystemExit("Run inventory first")
    summary = summarize(path, folder, task)
    source = sqlite3.connect(path)
    selected = {}
    review = []
    for root, pid, title in source.execute(
        "SELECT root,pageid,title FROM files ORDER BY root,pageid"
    ):
        names = task.ids(task.ID, title)
        year, reason = task.classify(root, names)
        if reason or names[0] in summary["duplicates"]:
            review.append((root, pid, title))
        else:
            selected.setdefault((root, year), (root, pid, title))
    source.close()
    items = list(selected.values()) + review
    db = connect(":memory:")
    subcats = {root: children(api, root) for root in task.ROOTS}
    batch = api.cfg["batch"]
    for start in range(0, len(items), batch):
        part = items[start : start + batch]
        pages = api.pages([title for _, _, title in part])
        for root, pid, title in part:
            page = pages[title]
            if page.get("pageid") != pid:
                page = {"title": title}
            row = task.plan(page, root, subcats[root])
            if any(k in summary["duplicates"] for k in row["ids"]):
                row.update(reason="duplicate_id", before="", after="")
            save(db, row)
    report(db, api, folder / "sample")
    db.close()
