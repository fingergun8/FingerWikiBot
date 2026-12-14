import json, sqlite3
from .categories import children
from .api import check


def connect(path):
    db = sqlite3.connect(path)
    db.executescript("""
 CREATE TABLE IF NOT EXISTS scans(root TEXT PRIMARY KEY,cursor TEXT);
 CREATE TABLE IF NOT EXISTS plans(id INTEGER PRIMARY KEY,root TEXT,title TEXT,data TEXT,UNIQUE(root,title));
 CREATE TABLE IF NOT EXISTS journal(id INTEGER,op TEXT,old INTEGER,new INTEGER,stamp TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(id,op));
 """)
    return db


def save(db, row):
    db.execute(
        "INSERT OR IGNORE INTO plans(root,title,data) VALUES(?,?,?)",
        (row["root"], row["title"], json.dumps(row, ensure_ascii=False)),
    )


def rows(db):
    for i, data in db.execute("SELECT id,data FROM plans ORDER BY id"):
        yield dict(id=i, **json.loads(data))


def scan(db, api, task, limit):
    for root in task.ROOTS:
        saved = db.execute("select cursor from scans where root=?", (root,)).fetchone()
        cursor = json.loads(saved[0]) if saved else {}
        if cursor is None:
            continue
        subcats = children(api, root)
        count = 0
        while cursor is not None and count < limit:
            check()
            data = api.members(
                root, "file", min(api.cfg["batch"], limit - count), cursor
            )
            members = data["query"]["categorymembers"]
            pages = api.pages([p["title"] for p in members]) if members else {}
            cursor = data.get("continue")
            with db:
                for m in members:
                    p = pages.get(m["title"], m)
                    if p.get("pageid") != m.get("pageid"):
                        p = m
                    save(db, task.plan(p, root, subcats))
                db.execute(
                    "INSERT OR REPLACE INTO scans VALUES(?,?)",
                    (root, json.dumps(cursor)),
                )
            count += len(members)
            print(root, count, flush=True)
