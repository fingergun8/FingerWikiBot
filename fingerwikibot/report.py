import csv, json
from pathlib import Path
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
    database = db.execute("PRAGMA database_list").fetchone()[2]
    if database:
        index = Path(database).with_name("inventory.json")
        if index.exists():
            duplicates = json.loads(index.read_text(encoding="utf8"))["duplicates"]
            for key in counts.keys() & duplicates.keys():
                counts[key] = max(counts[key], duplicates[key])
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
            """<!doctype html><html lang=en><meta charset=utf-8><title>FingerWikiBot · Plan</title>
  <style>body{font:16px/1.5 system-ui;margin:3em auto;padding:0 4%;max-width:1050px;color:#173754;background:#f4f7fa}article{background:white;border-left:5px solid #068675;padding:1em;margin:1em 0}article.skip{border-color:#c55931}a{color:#095b91}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#edf3f6;padding:1em}summary{cursor:pointer}</style>
  <h1>FingerWikiBot · Proposed edits</h1><p>The category tree needs community agreement. A missing category would need to be created. Review flagged categories manually. Repeated identifiers may indicate translations.</p>"""
        )
        h.write(
            f"<p>Files checked {summary['checked']} · Candidates before duplicate checks {summary['results']['candidate']} · <a href='#files'>Jump to files</a></p><details><summary>Year counts and category status</summary>"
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
        h.write(
            "</details><h2 id='files'>Files</h2><label>Search by title or identifier <input type=search id=filter></label> <label><input type=checkbox id=skips> Show only skipped files and duplicates</label> <output id=found></output>"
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
   <p>ID {escape(str(r['ids']))} · URL {escape(str(r['sources']))} · Metadata {escape(str(r['metadata']))}</p>
   <details><summary>Categories</summary>{escape(' · '.join(r['categories']))}</details><pre>{escape(d)}</pre></article>"""
            )
        j.write("]}")
        h.write("""<script>
const query=document.getElementById("filter"), skips=document.getElementById("skips");
const rows=Array.from(document.querySelectorAll("article"), a=>[a,a.textContent.toLowerCase()]);
function update(){
 const q=query.value.toLowerCase().trim();
 let n=0;
 for(const [row,s] of rows){
  row.hidden=(skips.checked&&!row.classList.contains("skip"))||!s.includes(q);
  if(!row.hidden)n++;
 }
 document.getElementById("found").textContent="Showing "+n;
}
query.oninput=skips.onchange=update;
update();
</script></html>""")
