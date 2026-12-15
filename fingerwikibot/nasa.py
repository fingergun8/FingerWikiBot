"""Read-only ISS metadata collection and local review."""

import argparse, csv, json, sqlite3, os, re, time, hashlib, difflib
from collections import Counter
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse
from fractions import Fraction
import requests, mwparserfromhell
from .api import API, pause, check
from .report import url

ROOT = "Category:ISS Expedition 30 Crew Earth Observations (dump)"


def database(folder):
    folder.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(folder / "nasa.sqlite")
    db.executescript(
        """CREATE TABLE IF NOT EXISTS frames(n INTEGER PRIMARY KEY,p TEXT,s TEXT,stamp TEXT);
 CREATE TABLE IF NOT EXISTS cache(k TEXT PRIMARY KEY,v TEXT);
 CREATE TABLE IF NOT EXISTS review(n INTEGER,version TEXT,decision TEXT,PRIMARY KEY(n,version));"""
    )
    return db


def put(db, k, v):
    with db:
        db.execute("replace into cache values(?,?)", (k, json.dumps(v)))


def get(db, k, default=None):
    r = db.execute("select v from cache where k=?", (k,)).fetchone()
    return json.loads(r[0]) if r else default


def read(api, action, host="commons.wikimedia.org", **params):
    assert action in ("wbgetentities", "query")
    for attempt in range(5):
        pause(1.5)
        try:
            r = api.session.get(
                "https://" + host + "/w/api.php",
                params=dict(action=action, format="json", maxlag=5, **params),
                timeout=60,
            )
            if r.status_code == 429:
                pause(int(r.headers.get("Retry-After", "15")))
            r.raise_for_status()
            data = r.json()
            if "error" not in data:
                return data
        except (requests.RequestException, ValueError):
            pass
        pause(5 * 2**attempt)
    raise RuntimeError("metadata query failed")


def collect(db, api, start, end, refresh=False):
    pending = [
        n
        for n in range(start, end + 1)
        if refresh or not db.execute("select 1 from frames where n=?", (n,)).fetchone()
    ]
    for i in range(0, len(pending), 25):
        nums = pending[i : i + 25]
        names = {f"File:ISS030-E-{n} - View of Earth.jpg": n for n in nums}
        pages = {}
        cursor = {}
        while True:
            res = api.call(
                titles="|".join(names),
                prop="pageprops|categories|imageinfo|revisions",
                cllimit=500,
                iiprop="metadata|size|sha1|url",
                iiurlwidth=320,
                rvslots="main",
                rvprop="content|ids",
                **cursor,
            )
            for p in res["query"]["pages"]:
                b = pages.setdefault(p["title"], dict(p, categories=[]))
                b["categories"].extend(c["title"] for c in p.get("categories", []))
            if "continue" not in res:
                break
            cursor = res["continue"]
        ids = ["M" + str(p["pageid"]) for p in pages.values() if "pageid" in p]
        sdc = read(api, "wbgetentities", ids="|".join(ids))["entities"] if ids else {}
        with db:
            for title, n in names.items():
                p = pages[title]
                if "missing" in p:
                    results = api.call(
                        list="search",
                        srsearch=f'intitle:"ISS030-E-{n}" OR intitle:"ISS030-E-0{n}"',
                        srnamespace=6,
                    )["query"]["search"]
                    p["alternatives"] = [x["title"] for x in results]
                db.execute(
                    "replace into frames values(?,?,?,?)",
                    (
                        n,
                        json.dumps(p),
                        json.dumps(sdc.get("M" + str(p.get("pageid")), {})),
                        datetime.now(timezone.utc).isoformat(),
                    ),
                )
        print(nums[-1], len(ids), flush=True)


TABLES = dict(
    frames="pdate ptime lat lon nlat nlon geon feat camera fclt",
    nadir="pdate ptime lat lon elev azi",
    images="directory filename width height annotated cropped",
    captions="caption",
    mlfeat="feat",
    mlcoord="lat lon orientation",
    publicfeatures="features",
)


def merge(table, rows):
    result = {}
    for raw in rows:
        row = {k.split(".")[-1]: v for k, v in raw.items()}
        if (
            row.get("mission") == "ISS030"
            and row.get("roll") == "E"
            and str(row.get("frame")).isdigit()
        ):
            result.setdefault(int(row["frame"]), []).append(row)
    return result


def gateway(db, a, lo, hi, refresh):
    key = os.getenv("NASA_PHOTOS_API_KEY")
    if not key:
        return
    for table, fields in TABLES.items():
        for first in range(lo, hi + 1, 25):
            last = min(hi, first + 24)
            if not refresh and all(
                get(db, f"{table}:{n}") is not None for n in range(first, last + 1)
            ):
                continue
            data = dict(
                key=key,
                query=f"{table}|mission|eq|ISS030|{table}|roll|eq|E|{table}|frame|ge|{first}|{table}|frame|le|{last}",
            )
            data["return"] = "|".join(
                table + "|" + f for f in ("mission roll frame " + fields).split()
            )
            for i in range(4):
                pause(2**i)
                try:
                    r = a.session.post(
                        "https://eol.jsc.nasa.gov/SearchPhotos/PhotosDatabaseAPI/PhotosDatabaseAPI.pl",
                        data=data,
                        allow_redirects=False,
                        timeout=45,
                    )
                    if r.status_code == 429:
                        pause(int(r.headers.get("Retry-After", "30")))
                    if r.status_code != 200 or key in r.text:
                        continue
                    rows = r.json()
                    if not isinstance(rows, list) or any(
                        not isinstance(x, dict) or table + ".frame" not in x
                        for x in rows
                    ):
                        continue
                    groups = merge(table, rows)
                    break
                except Exception:
                    continue
            else:
                put(db, "error:" + table, "NASA request failed")
                print("NASA unavailable", table)
                return
            for n in range(first, last + 1):
                put(db, f"{table}:{n}", groups.get(n, []))


RULES = json.loads(
    Path(__file__).with_name("nasa_rules.json").read_text(encoding="utf8")
)


def context(db, a, refresh=False):
    from .categories import status

    if refresh or not get(db, "categories"):
        cats = [r["category"] for r in RULES["rules"]]
        put(db, "categories", status(a, cats))
        put(db, "parents", {k: p["categories"] for k, p in a.pages(cats).items()})
        put(
            db,
            "videos",
            a.call(
                list="search",
                srnamespace=6,
                srsearch='"ISS030" "850 Night" filetype:video',
            )["query"]["search"],
        )
    if refresh or not get(db, "wd"):
        ids = "P180 P571 P170 P793 P528 P1071 P7108 P1259 P4082 P2151 P6757 P6789 P6790 P7482 P6216 Q2 Q25271 Q17225 Q114612388 Q8074 Q217941 Q23548 Q1351406"
        put(
            db,
            "wd",
            read(
                a,
                "wbgetentities",
                "www.wikidata.org",
                ids=ids.replace(" ", "|"),
                props="labels|claims",
                languages="en",
            )["entities"],
        )


def ident(s):
    return [
        f"ISS{int(m):03}-{r.upper()}-{int(f)}"
        for m, r, f in re.findall(
            r"\bISS(\d+)[-_ ]([a-z]+)[-_ ](\d+)(?![a-z0-9])", str(s), re.I
        )
    ]


def value(t, k):
    return (
        next(
            (
                str(x.value).strip()
                for x in t.params
                if str(x.name).strip().lower() == k
            ),
            "",
        )
        if t
        else ""
    )


def extract(text, title, s):
    code = mwparserfromhell.parse(text)
    ts = code.filter_templates()
    name = lambda t: str(t.name).strip().lower().replace("_", " ")
    es = next((x for x in ts if name(x) == "esrs-image"), None)
    raw = [title]
    for t in ts:
        if name(t) == "esrs-image":
            raw.append("-".join(value(t, k) for k in ("mission", "roll", "frame")))
        if name(t) == "nasa-image":
            raw.append(value(t, "id") or value(t, "1"))
    for link in code.filter_external_links():
        u = urlparse(str(link.url))
        if u.hostname == "eol.jsc.nasa.gov":
            q = parse_qs(u.query)
            raw.extend(
                [
                    u.path,
                    "-".join(q.get(k, [""])[0] for k in ("mission", "roll", "frame")),
                ]
            )
    raw.extend(
        x["mainsnak"].get("datavalue", {}).get("value", "") for x in s.get("P528", [])
    )
    return es, raw, sorted(set(i for x in raw for i in ident(x))), [name(x) for x in ts]


def classify(n, p, s, nasa, manual, ctx):
    text = (
        p.get("revisions", [{}])[0].get("slots", {}).get("main", {}).get("content", "")
    )
    st = s.get("statements", {})
    es, raw, ids, templates = extract(text, p["title"], st)
    expected = f"ISS030-E-{n}"
    info = p.get("imageinfo", [{}])[0]
    meta = {x["name"]: x.get("value") for x in info.get("metadata", [])}
    cats = p.get("categories", [])
    date = value(es, "date")
    desc = value(es, "description")
    link = f"https://eol.jsc.nasa.gov/SearchPhotos/photo.pl?mission=ISS030&roll=E&frame={n}"
    issues = []
    if not text:
        issues.append("missing_page")
    if ids != [expected]:
        issues.append("identifier_conflict")
    if not es or "nasa-image" not in templates:
        issues.append("source_review")
    if (
        "pd-usgov-nasa" not in templates
        or re.search(r"©|copyright|all rights reserved", text, re.I)
        or value(es, "permission")
    ):
        issues.append("license_review")
    if not s or "missing" in s:
        issues.append("missing_sdc")
    if date[:10] != "2012-02-05" or (
        meta.get("DateTimeOriginal")
        and date != meta["DateTimeOriginal"].replace(":", "-", 2)
    ):
        issues.append("time_conflict")
    if any(
        x.get("pdate") and str(x["pdate"]) != date[:10].replace("-", "")
        for t in ["frames", "nadir"]
        for x in nasa.get(t, [])
    ):
        issues.append("nasa_date_conflict")
    if any(
        int(x.get("width") or 0) > info.get("width", 0)
        and int(x.get("height") or 0) > info.get("height", 0)
        for x in nasa.get("images", [])
    ):
        issues.append("larger_image")
    features = sorted({x.get("feat", "") for x in nasa.get("mlfeat", [])})
    if {"aurora borealis", "aurora australis"} <= set(manual) or {
        "night",
        "day",
    } <= set(manual):
        issues.append("operator_conflict")
    measures = {
        "P2151": ("FocalLength", "mm"),
        "P6757": ("ExposureTime", "s"),
        "P6789": ("ISOSpeedRatings", "ISO"),
        "P6790": ("FNumber", "f-number"),
    }
    for prop, (key, unit) in measures.items():
        for item in st.get(prop, []):
            amount = (
                item["mainsnak"].get("datavalue", {}).get("value", {}).get("amount")
            )
            if key in meta and amount:
                try:
                    if abs(float(Fraction(str(meta[key]))) - float(amount)) > 0.00001:
                        issues.append(prop + "_conflict")
                except (ValueError, ZeroDivisionError):
                    issues.append(prop + "_review")
    proposed = []
    decisions = []
    claims = []
    new = ""
    caption = ""

    def suggest(prop, val, reason):
        if (
            val
            and prop in ctx["wd"]
            and (not str(val).startswith("Q") or val in ctx["wd"])
        ):
            if prop == "P180":
                if any(
                    x["mainsnak"].get("datavalue", {}).get("value", {}).get("id") == val
                    for x in st.get(prop, [])
                ):
                    return
            elif prop in st:
                return
            claims.append(
                dict(
                    property=prop,
                    value=val,
                    status="review_required",
                    reason=reason,
                    source=url(p["title"]),
                )
            )

    if not issues:
        for rule in RULES["rules"]:
            c = rule["category"]
            if rule["condition"] not in (
                features if rule["source"] == "mlfeat" else manual
            ):
                continue
            state = rule["confidence"]
            if c in cats:
                state = "already_present"
            elif rule["id"] == "aurora" and (
                set(manual) & {"aurora borealis", "aurora australis"}
                or any(
                    "aurora borealis" in k.lower() or "aurora australis" in k.lower()
                    for k in cats
                )
            ):
                state = "rejected"
            elif ctx["categories"].get(c) != "exists" or any(
                c in ctx["parents"].get(x, []) for x in cats
            ):
                state = "review_required"
            else:
                proposed.append(c)
            decisions.append(
                dict(
                    rule=rule["id"],
                    status=state,
                    source=rule["source"],
                    reason=rule["reason"],
                    link=link,
                )
            )
            if rule["source"] == "operator":
                suggest("P180", rule["item"], "Operator visual review")
        if "PAN-" in features:
            decisions.append(
                dict(
                    rule="horizon",
                    status="review_required",
                    reason="Horizon detected. Curvature needs visual confirmation.",
                    link=link,
                )
            )
        suggest("P528", expected, "NASA-image and ESRS-image")
        suggest("P571", date, "ESRS-image")
        if (
            str(meta.get("Model", "")).upper() == "NIKON D3S"
            and "D3S" in value(es, "camera").upper()
        ):
            suggest("P4082", "Q1351406", "EXIF and ESRS-image")
        for prop, (key, unit) in measures.items():
            if meta.get(key):
                suggest(prop, str(meta[key]) + " " + unit, "EXIF " + key)
        if "earth" in manual:
            suggest("P180", "Q2", "Operator visual review")
        if "clouds" in manual:
            suggest("P180", "Q8074", "Operator visual review")
        if "aurora borealis" in manual and "earth" in manual:
            base = "Aurora borealis above " + (
                "the cloud-covered Earth" if "clouds" in manual else "Earth"
            )
            if (
                "View of Earth taken during ISS Expedition 30." in desc
                and len(desc) < 65
            ):
                new = (
                    base
                    + ", photographed from the International Space Station during Expedition 30."
                    + (
                        " Part of an ISS solar array is visible."
                        if "solar array" in manual
                        else ""
                    )
                )
            if not s.get("labels", {}).get("en"):
                caption = base + " from the International Space Station"
        if not features and not manual:
            issues.append("insufficient_data")
    after = (
        text.replace("View of Earth taken during ISS Expedition 30.", new, 1)
        if new
        else text
    )
    for c in proposed:
        after = after.rstrip("\n") + "\n[[" + c + "]]\n"
    diff = "\n".join(
        difflib.unified_diff(text.splitlines(), after.splitlines(), n=1, lineterm="")
    )
    return dict(
        n=n,
        id=expected,
        raw=raw,
        ids=ids,
        title=p["title"],
        commons=url(p["title"]),
        nasa=link,
        thumbnail=info.get("thumburl"),
        sha1=info.get("sha1"),
        size=[info.get("width"), info.get("height")],
        date=date,
        camera=value(es, "camera"),
        focal=value(es, "focal"),
        sun=value(es, "sunelev"),
        description=desc,
        categories=cats,
        existing_sdc=list(st),
        author=value(es, "author") or st.get("P170", []),
        coordinates=st.get("P1259", []),
        exif={
            k: meta.get(k)
            for k in [
                "Model",
                "SerialNumber",
                "FNumber",
                "ExposureTime",
                "FocalLength",
                "ISOSpeedRatings",
                "DateTimeOriginal",
            ]
        },
        revision=p.get("revisions", [{}])[0].get("revid"),
        pageid=p.get("pageid"),
        features=features,
        operator=manual,
        decisions=decisions,
        add=proposed,
        sdc=claims,
        new=new,
        caption=caption,
        diff=diff,
        issues=issues,
        status=(
            "conflict"
            if any("conflict" in i for i in issues)
            else (
                "review_required"
                if proposed
                or claims
                or new
                or issues
                and issues != ["insufficient_data"]
                else "insufficient_data"
            )
        ),
        tables=[k for k, v in nasa.items() if v],
        nasa_data=nasa,
    )


def analyze(db, lo, hi):
    ctx = {k: get(db, k, {}) for k in ["wd", "parents", "categories"]}
    data = []
    for n, p, s, stamp in db.execute(
        "select * from frames where n between ? and ? order by n", (lo, hi)
    ):
        check()
        tables = {k: get(db, f"{k}:{n}", []) for k in TABLES}
        row = classify(
            n, json.loads(p), json.loads(s), tables, get(db, f"manual:{n}", []), ctx
        )
        version = hashlib.sha256(
            json.dumps([RULES, row], sort_keys=True).encode()
        ).hexdigest()
        old = db.execute(
            "select decision from review where n=? and version=?", (n, version)
        ).fetchone()
        row.update(
            version=version, review=json.loads(old[0]) if old else None, stamp=stamp
        )
        put(db, "plan:" + str(n), row)
        data.append(row)
    return data


def export(db, data, out, lo, hi):
    out.mkdir(exist_ok=True, parents=True)
    save = lambda f, v: (out / f).write_text(
        json.dumps(v, ensure_ascii=False, indent=1), encoding="utf8"
    )
    sha = Counter(x["sha1"] for x in data if x["sha1"])
    missing = sorted(
        set(range(lo, hi + 1))
        - {x["n"] for x in data if "missing_page" not in x["issues"]}
    )
    changes = []
    for x, y in zip(data, data[1:]):
        diff = [k for k in ["camera", "focal", "features"] if x[k] != y[k]]
        try:
            gap = (
                datetime.fromisoformat(y["date"]) - datetime.fromisoformat(x["date"])
            ).total_seconds()
        except ValueError:
            gap = None
        if diff or gap != 1:
            changes.append([y["n"], gap, diff])
    summary = dict(
        requested=hi - lo + 1,
        found=hi - lo + 1 - len(missing),
        missing=missing,
        nasa_frames=sum(bool(x["tables"]) for x in data),
        features=Counter(f for x in data for f in x["features"]),
        categories=Counter(c for x in data for c in x["categories"]),
        suggested=Counter(c for x in data for c in x["add"]),
        descriptions=sum(bool(x["new"]) for x in data),
        sdc=sum(len(x["sdc"]) for x in data),
        statuses=Counter(x["status"] for x in data),
        confidence=Counter(d["status"] for x in data for d in x["decisions"]),
        issues=Counter(i for x in data for i in x["issues"]),
        duplicates=[x["n"] for x in data if sha[x["sha1"]] > 1],
        rules=RULES["version"],
        video_search=get(db, "videos", "unavailable"),
    )
    save("summary.json", summary)
    save("frames.json", data)
    save("sequence.json", changes)
    save(
        "licenses.json",
        [
            {k: x[k] for k in ["id", "commons", "issues"]}
            for x in data
            if set(x["issues"])
            & {"source_review", "license_review", "identifier_conflict"}
        ],
    )
    save(
        "rules.json",
        [
            {
                **r,
                "examples": [
                    x["n"]
                    for x in data
                    if any(d["rule"] == r["id"] for d in x["decisions"])
                ],
            }
            for r in RULES["rules"]
        ],
    )
    (out / "report.md").write_text(
        "# ISS030-E\n\n" + "\n".join(f"- **{k}** {v}" for k, v in summary.items()),
        encoding="utf8",
    )
    with (out / "frames.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        if data:
            w.writerow(data[0])
        for x in data:
            w.writerow(
                [
                    (
                        ("'" + str(v))
                        if str(v).startswith(("-", "=", "@", "+"))
                        else str(v)
                    )
                    for v in x.values()
                ]
            )
    payload = json.dumps(data, ensure_ascii=False).replace("<", r"\u003c")
    (out / "review.html").write_text(
        Path(__file__)
        .with_name("review.html")
        .read_text(encoding="utf8")
        .replace("__DATA__", payload),
        encoding="utf8",
    )
    print(summary["found"], summary["statuses"], summary["issues"])


def main(args):
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action", choices="scan resume analyze inspect report review export".split()
    )
    parser.add_argument("--output", type=Path, default=Path("local/nasa"))
    parser.add_argument("--mission", choices=["ISS030"], default="ISS030")
    parser.add_argument("--roll", choices=["E"], default="E")
    parser.add_argument("--category", choices=[ROOT], default=ROOT)
    parser.add_argument("--date", choices=["2012-02-05"])
    parser.add_argument("--from-frame", type=int, default=80678)
    parser.add_argument("--to-frame", type=int, default=81527)
    parser.add_argument("--id")
    parser.add_argument("--observations", type=Path)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--import-review", type=Path)
    for flag in ["offline", "dry-run", "refresh", "resume"]:
        parser.add_argument("--" + flag, action="store_true")
    a = parser.parse_args(args)
    lo, hi = a.from_frame, a.to_frame
    if a.id:
        if not re.fullmatch("ISS030-E-0*[0-9]+", a.id):
            parser.error("invalid ID")
        lo = hi = int(a.id.split("-")[-1])
    if a.limit is not None:
        hi = min(hi, lo + a.limit - 1)
    if not 80678 <= lo <= hi <= 81527:
        parser.error("outside pilot")
    db = database(a.output)
    if a.observations:
        allowed = {"earth", "clouds"} | {
            r["condition"] for r in RULES["rules"] if r["source"] == "operator"
        }
        for key, labels in json.loads(
            a.observations.read_text(encoding="utf-8-sig")
        ).items():
            if (
                not re.fullmatch("ISS030-E-[0-9]+", key)
                or not isinstance(labels, list)
                or set(labels) - allowed
            ):
                parser.error("invalid observation")
            n = int(key.split("-")[-1])
            if not lo <= n <= hi:
                parser.error("observation outside range")
            put(db, f"manual:{n}", labels)
    if a.import_review:
        with db:
            for x in json.loads(a.import_review.read_text(encoding="utf8")):
                if x["version"] != get(db, "plan:" + str(x["n"]), {}).get("version"):
                    raise ValueError("stale review")
                db.execute(
                    "replace into review values(?,?,?)",
                    (x["n"], x["version"], json.dumps(x)),
                )
    if a.action in ["scan", "resume"] and not a.offline:
        api = API(dict(maxlag=5, retries=4, request_seconds=1.5))
        collect(db, api, lo, hi, a.refresh)
        context(db, api, a.refresh)
        if lo == hi and not os.getenv("NASA_PHOTOS_API_KEY"):
            check()
            r = api.session.get(
                "https://eol.jsc.nasa.gov/SearchPhotos/photo.pl",
                params=dict(mission="ISS030", roll="E", frame=lo),
                timeout=30,
            )
            found = re.search(
                r"Features Found Using Machine Learning:</b></em></td><td>([^<]+)",
                r.text,
            )
            if r.ok and found and re.fullmatch(r"[A-Z0-9 ,+-]+", found[1]):
                put(
                    db,
                    f"mlfeat:{lo}",
                    [
                        dict(feat=v.strip(), source="NASA public photo page")
                        for v in found[1].split(",")
                    ],
                )
        gateway(db, api, lo, hi, a.refresh)
    rows = analyze(db, lo, hi)
    if a.action == "inspect":
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        export(
            db,
            rows,
            a.output if (lo, hi) == (80678, 81527) else a.output / f"{lo}-{hi}",
            lo,
            hi,
        )
    db.close()
