import csv, json
from collections import Counter
from difflib import unified_diff
from html import escape
from urllib.parse import quote
from .state import rows
from .categories import status


def diff(row):
    return "".join(
        unified_diff(
            row["before"].splitlines(True),
            row["after"].splitlines(True),
            "before",
            "after",
            n=2,
        )
    )


def url(title):
    return "https://commons.wikimedia.org/wiki/" + quote(title.replace(" ", "_"))


def overview(db):
    years = Counter()
    reasons = Counter()
    counts = Counter()
    names = set()
    for r in rows(db):
        reasons[r["reason"] or "candidate"] += 1
        if r["year"]:
            years[r["year"]] += 1
        counts.update(r["ids"])
        if not r["reason"]:
            names.update([r["parent"], r["target"]])
    return (
        dict(
            checked=reasons.total(), years=dict(sorted(years.items())), results=reasons
        ),
        counts,
        sorted(names),
    )


def report(db, api, folder):
    summary, counts, names = overview(db)
    categories = status(api, names)
    summary.update(
        categories=categories,
        possible_duplicates=[k for k, v in counts.items() if v > 1],
    )
    folder.mkdir(parents=True, exist_ok=True)
    print(json.dumps(summary, ensure_ascii=False))
    with (
        (folder / "plan.json").open("w", encoding="utf8") as j,
        (folder / "plan.csv").open("w", encoding="utf-8-sig", newline="") as c,
        (folder / "plan.html").open("w", encoding="utf8") as h,
    ):
        j.write('{"summary":' + json.dumps(summary, ensure_ascii=False) + ',"files":[')
        h.write(
            """<!doctype html><html lang=ru><meta charset=utf-8><title>FingerWikiBot · План</title>
  <style>body{font:16px/1.5 system-ui;margin:3em auto;padding:0 4%;max-width:1050px;color:#173754;background:#f4f7fa}article{background:white;border-left:5px solid #068675;padding:1em;margin:1em 0}article.skip{border-color:#c55931}a{color:#095b91}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#edf3f6;padding:1em}summary{cursor:pointer}</style>
  <h1>FingerWikiBot · Предварительный план</h1><p>Схема требует согласования. missing — требуется создание, review — проверить вручную. Повтор идентификатора может означать другой язык.</p>"""
        )
        h.write(
            "<pre>"
            + escape(json.dumps(summary, ensure_ascii=False, indent=2))
            + "</pre>"
        )
        for name in names:
            h.write(
                f'<a href="{url(name)}">{escape(name)}</a> · {categories[name]}<br>'
            )
        writer = csv.writer(c)

        for i, r in enumerate(rows(db)):
            d = diff(r)
            del r["before"], r["after"]
            dup = any(counts[k] > 1 for k in r["ids"])
            r.update(
                checked=summary["checked"],
                year_count=summary["years"].get(r["year"], 0),
                duplicate=dup,
                diff=d,
                url=url(r["title"]),
                target_status=categories.get(r["target"], ""),
                parent_status=categories.get(r["parent"], ""),
            )
            if i:
                j.write(",")
            else:
                writer.writerow(r.keys())
            j.write(json.dumps(r, ensure_ascii=False))
            writer.writerow(
                [
                    (
                        str(v)
                        if not str(v).startswith(("=", "+", "-", "@"))
                        else "'" + str(v)
                    )
                    for v in r.values()
                ]
            )
            label = r["reason"] or ("duplicate" if dup else "candidate")
            h.write(
                f"""<article class="{'skip' if label!='candidate' else ''}"><b>№ {r['id']} · {escape(label)} · {escape(r['target'])}</b><br>
   <a href="{r['url']}">{escape(r['title'])}</a> · <a href="https://commons.wikimedia.org/w/index.php?oldid={r['rev']}">rev {r['rev']}</a>
   <p>ID {escape(str(r['ids']))} · URL {escape(str(r['sources']))} · Метаданные {escape(str(r['metadata']))}</p>
   <details><summary>Категории</summary>{escape(' · '.join(r['categories']))}</details><pre>{escape(d)}</pre></article>"""
            )
        j.write("]}")
        h.write("</html>")
